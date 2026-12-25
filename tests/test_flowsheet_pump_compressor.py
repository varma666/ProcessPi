"""
Pump and Compressor flowsheet units: powers and outlet temperatures against
hand calculations, an independent integration and CoolProp; balances; limits;
argument checks; both units in a Flowsheet.

The units are reached as ``equipment.Pump`` and ``equipment.Compressor`` so
that each test fails on its own where they do not exist.
"""

import warnings
from math import log

import pytest

import processpi.equipment as equipment
from processpi.components import (
    Benzene, Carbondioxide, Decane, Gas, Methane, Mixture, Nitrogen, Oxygen, Propane, Toluene, Water,
)
from processpi.constants import R_UNIVERSAL
from processpi.integration.flowsheet import Flowsheet
from processpi.streams import MaterialStream
from processpi.units import MassFlowRate, MolarFlowRate, Pressure, Temperature

CP = pytest.importorskip("CoolProp.CoolProp")

G0 = 9.80665                  # standard gravity, m/s2 (Perry's 8th ed., Table 1-14, p. 1-20)
BTX_HALF = {Benzene: 0.5, Toluene: 0.5}


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------
def stream(composition, t_k, pressure, phase, kg_s=10.0, name="feed"):
    t = Temperature(t_k, "K")
    if len(composition) == 1:
        (cls,) = composition
        component = cls(temperature=t, pressure=pressure, phase=phase)
    else:
        component = Mixture(composition, temperature=t, pressure=pressure, phase=phase)
    return MaterialStream(name, component=component, temperature=t, pressure=pressure,
                          mass_flow=MassFlowRate(kg_s, "kg/s"), phase=phase)


def run(unit, feed):
    out = MaterialStream("out")
    unit.connect_inlet("in", feed)
    unit.connect_outlet("out", out)
    return unit.simulate(), out


def liquid_props(cls, t_k, p_pa):
    """rho (kg/m3), cp (J/kg-K) and beta (1/K) of a pure liquid straight from the component."""
    def state(t):
        return cls(temperature=Temperature(t, "K"), pressure=Pressure(p_pa, "Pa"), phase="liquid")
    rho = state(t_k).density().value
    cp = state(t_k).specific_heat().value
    # beta = -(1/rho) d(rho)/dT (Perry's 8th ed., Eq. (4-127)), with a wider
    # step than the pump's own (1 K instead of 0.5 K).
    beta = -(state(t_k + 1.0).density().value - state(t_k - 1.0).density().value) / (2.0 * rho)
    return rho, cp, beta


def gas_cp(cls, t_k):
    """Ideal-gas cp of a pure component, J/kg-K."""
    return cls(temperature=Temperature(t_k, "K"), phase="gas").specific_heat().value


class Cumulative:
    """
    integral(f, a, x) for every x of a fine grid from a, by the trapezoidal
    rule (not the unit's Simpson rule), and its inverse by linear
    interpolation. f must be positive, so the integral rises with x.
    """

    def __init__(self, f, a, b, step=0.025):
        n = int(round((b - a) / step))
        self.x = [a + j * (b - a) / n for j in range(n + 1)]
        y = [f(x) for x in self.x]
        self.total = [0.0]
        for j in range(1, n + 1):
            self.total.append(self.total[-1] + 0.5 * (y[j - 1] + y[j]) * (self.x[j] - self.x[j - 1]))

    def at(self, x):
        j = next(i for i in range(1, len(self.x)) if self.x[i] >= x)
        w = (x - self.x[j - 1]) / (self.x[j] - self.x[j - 1])
        return self.total[j - 1] + w * (self.total[j] - self.total[j - 1])

    def solve(self, target):
        """x at which the integral reaches target."""
        j = next(i for i in range(1, len(self.x)) if self.total[i] >= target)
        w = (target - self.total[j - 1]) / (self.total[j] - self.total[j - 1])
        return self.x[j - 1] + w * (self.x[j] - self.x[j - 1])


def coolprop_compression(fluid, t1, p1, p2, eta):
    """(T2s, T2, actual work J/kg) for an adiabatic machine of isentropic efficiency eta."""
    h1 = CP.PropsSI("H", "T", t1, "P", p1, fluid)
    s1 = CP.PropsSI("S", "T", t1, "P", p1, fluid)
    t2s = CP.PropsSI("T", "P", p2, "S", s1, fluid)
    h2s = CP.PropsSI("H", "P", p2, "S", s1, fluid)
    h2 = h1 + (h2s - h1) / eta
    return t2s, CP.PropsSI("T", "P", p2, "H", h2, fluid), h2 - h1


# ---------------------------------------------------------------------------
# Pump
# ---------------------------------------------------------------------------
def test_pump_hydraulic_power_is_flow_times_pressure_rise():
    # Water, 25 C, 10 kg/s, 1 -> 11 bar, eta 0.7.
    #   Q = m / rho, hydraulic power = Q dP (Perry's 8th ed., Eq. (10-52)),
    #   shaft power = hydraulic / eta (Eq. (10-55)), head = dP / (rho g0).
    t1, p1, p2 = 298.15, 1e5, 11e5
    rho, _, _ = liquid_props(Water, t1, p1)
    data, _ = run(equipment.Pump("P-101", outlet_pressure=Pressure(11, "bar"), efficiency=0.7),
                  stream({Water: 1.0}, t1, Pressure(1, "bar"), "liquid"))
    q = 10.0 / rho
    assert data["volumetric_flow"].value == pytest.approx(q, rel=1e-12)
    assert data["hydraulic_power_w"] == pytest.approx(q * (p2 - p1), rel=1e-12)
    assert data["shaft_power_w"] == pytest.approx(q * (p2 - p1) / 0.7, rel=1e-12)
    assert data["head_m"] == pytest.approx((p2 - p1) / (rho * G0), rel=1e-12)
    assert data["pressure_rise"].value == pytest.approx(p2 - p1)
    # About 10.05 kW to the water and 14.36 kW at the shaft; about 102.5 m of water.
    assert data["hydraulic_power_w"] == pytest.approx(10053.5, abs=0.5)
    assert data["head_m"] == pytest.approx(102.52, abs=0.01)


def test_pump_outlet_temperature_by_hand():
    # Perry's 8th ed., p. 4-17: dH = V dP / eta (Eqs. (4-167), (4-168)) and
    # dH = Cp dT + V (1 - beta T1) dP (Eq. (4-169)), so
    #   dT = V dP (1/eta - 1 + beta T1) / Cp.
    # Benzene, 25 C, 1 -> 11 bar, eta 0.7: about 0.505 K.
    t1, p1, dp, eta = 298.15, 1e5, 10e5, 0.7
    rho, cp, beta = liquid_props(Benzene, t1, p1)
    expected = (dp / rho) * (1.0 / eta - 1.0 + beta * t1) / cp
    data, out = run(equipment.Pump("P-101", outlet_pressure=Pressure(11, "bar"), efficiency=eta),
                    stream({Benzene: 1.0}, t1, Pressure(1, "bar"), "liquid"))
    assert data["temperature_rise_k"] == pytest.approx(expected, rel=1e-3)
    assert data["expansivity_per_k"] == pytest.approx(beta, rel=1e-3)
    assert data["temperature_rise_k"] == pytest.approx(0.505, abs=0.002)
    # Temperature keeps its base value to 1e-4 K.
    assert out.temperature.value == pytest.approx(t1 + expected, abs=2e-4)
    assert data["outlet_temperature"].value == pytest.approx(t1 + expected, abs=2e-4)


@pytest.mark.parametrize("cls, fluid, t_c, tolerance", [
    (Benzene, "Benzene", 25.0, 0.05),
    (Toluene, "Toluene", 60.0, 0.05),
    (Water, "Water", 50.0, 0.03),
])
def test_pump_outlet_temperature_against_coolprop(cls, fluid, t_c, tolerance):
    # 1 -> 11 bar, eta 0.7. CoolProp's equation of state (IAPWS-95 for water)
    # gives T2 from h2 = h1 + (h2s - h1) / eta at 11 bar. The unit uses the
    # component's liquid density, its slope (beta) and Cp, so it is held to a
    # few per cent: the model is within 3.2 % for benzene, 0.7 % for toluene
    # and 0.8 % for water at 50 C. Leaving out the beta T term (all the lost
    # work as heat, dT = (1 - eta) W_shaft / (m Cp)) would be 46 %, 47 % and
    # 25 % low.
    t1, p1, p2, eta = t_c + 273.15, 1e5, 11e5, 0.7
    data, _ = run(equipment.Pump("P", outlet_pressure=Pressure(p2, "Pa"), efficiency=eta),
                  stream({cls: 1.0}, t1, Pressure(p1, "Pa"), "liquid"))
    _, t2, _ = coolprop_compression(fluid, t1, p1, p2, eta)
    assert data["temperature_rise_k"] == pytest.approx(t2 - t1, rel=tolerance)
    rho, cp, _ = liquid_props(cls, t1, p1)
    without_beta = (p2 - p1) / rho * (1.0 / eta - 1.0) / cp
    assert abs(without_beta - (t2 - t1)) > 0.2 * (t2 - t1)


def test_pump_hydraulic_power_equals_isentropic_work_of_water():
    # The hydraulic power is the isentropic work m (h2s - h1) (Perry's Eq.
    # (4-168), V constant). IAPWS-95 for water at 25 C, 1 -> 11 bar: within the
    # 0.24 % by which the component's density differs from IAPWS-95 at 25 C.
    t1, p1, p2 = 298.15, 1e5, 11e5
    data, _ = run(equipment.Pump("P", outlet_pressure=Pressure(p2, "Pa"), efficiency=0.7),
                  stream({Water: 1.0}, t1, Pressure(p1, "Pa"), "liquid"))
    h1 = CP.PropsSI("H", "T", t1, "P", p1, "Water")
    h2s = CP.PropsSI("H", "P", p2, "S", CP.PropsSI("S", "T", t1, "P", p1, "Water"), "Water")
    assert data["hydraulic_power_w"] == pytest.approx(10.0 * (h2s - h1), rel=5e-3)


def test_pump_efficiency_one_is_isentropic():
    # eta = 1: shaft power = hydraulic power and dT = V beta T1 dP / Cp, the
    # isentropic temperature rise of Perry's Eq. (4-133) with dS = 0.
    t1, p1, dp = 298.15, 1e5, 10e5
    rho, cp, beta = liquid_props(Toluene, t1, p1)
    data, _ = run(equipment.Pump("P", pressure_rise=Pressure(10, "bar"), efficiency=1.0),
                  stream({Toluene: 1.0}, t1, Pressure(1, "bar"), "liquid"))
    assert data["shaft_power_w"] == data["hydraulic_power_w"]
    assert data["temperature_rise_k"] == pytest.approx(dp / rho * beta * t1 / cp, rel=1e-3)


def test_pump_pressure_rise_and_outlet_pressure_agree():
    feed_a = stream({Water: 1.0}, 313.15, Pressure(2, "bar"), "liquid")
    feed_b = stream({Water: 1.0}, 313.15, Pressure(2, "bar"), "liquid")
    a, out_a = run(equipment.Pump("A", outlet_pressure=Pressure(7, "bar"), efficiency=0.65), feed_a)
    b, out_b = run(equipment.Pump("B", pressure_rise=Pressure(5, "bar"), efficiency=0.65), feed_b)
    assert out_a.pressure.value == pytest.approx(7e5)
    assert out_b.pressure.value == pytest.approx(7e5)
    assert a["shaft_power_w"] == pytest.approx(b["shaft_power_w"], rel=1e-12)
    assert a["temperature_rise_k"] == pytest.approx(b["temperature_rise_k"], rel=1e-12)
    # The outlet pressure is given in the inlet's unit.
    assert out_b.pressure.original_unit == "bar"


def test_pump_conserves_mass_and_species_of_a_mixture():
    feed = stream(BTX_HALF, 298.15, Pressure(1, "atm"), "liquid", kg_s=8.5)
    data, out = run(equipment.Pump("P", outlet_pressure=Pressure(3, "atm"), efficiency=0.6), feed)
    assert out.mass_flow().value == pytest.approx(8.5, rel=1e-12)
    assert out.molar_flow().value == pytest.approx(feed.molar_flow().value, rel=1e-12)
    assert out.components == pytest.approx({"Benzene": 0.5, "Toluene": 0.5})
    assert out.phase == "liquid"
    assert out.pressure.value == pytest.approx(3 * 101325)
    assert data["mass_flow"].value == pytest.approx(8.5)
    assert data["temperature_rise_k"] > 0


def test_pump_refuses_gas_two_phase_and_a_pressure_drop():
    with pytest.raises(ValueError, match="Compressor"):
        run(equipment.Pump("P", outlet_pressure=Pressure(3, "bar"), efficiency=0.7),
            stream({Nitrogen: 1.0}, 300.0, Pressure(1, "bar"), "gas"))
    # A 50/50 benzene/toluene stream at 95 C and 1 atm, between its bubble and
    # dew points, labelled two-phase as an upstream unit would label it.
    two_phase = stream(BTX_HALF, 368.15, Pressure(1, "atm"), "liquid")
    two_phase.phase = "two-phase"
    with pytest.raises(ValueError, match="two-phase"):
        run(equipment.Pump("P", outlet_pressure=Pressure(3, "atm"), efficiency=0.7), two_phase)
    with pytest.raises(ValueError, match="cannot lower the pressure"):
        run(equipment.Pump("P", outlet_pressure=Pressure(0.5, "bar"), efficiency=0.7),
            stream({Water: 1.0}, 300.0, Pressure(1, "bar"), "liquid"))


def test_pump_argument_checks():
    with pytest.raises(ValueError, match="either outlet_pressure or pressure_rise"):
        equipment.Pump("P", efficiency=0.7)
    with pytest.raises(ValueError, match="either outlet_pressure or pressure_rise"):
        equipment.Pump("P", outlet_pressure=Pressure(5, "bar"), pressure_rise=Pressure(4, "bar"), efficiency=0.7)
    with pytest.raises(TypeError, match="must be a Pressure"):
        equipment.Pump("P", outlet_pressure=5e5, efficiency=0.7)
    with pytest.raises(ValueError, match="give the efficiency"):
        equipment.Pump("P", outlet_pressure=Pressure(5, "bar"))
    for bad in (0, -0.1, 1.2, float("nan"), True, "0.7"):
        with pytest.raises(ValueError, match="efficiency must be"):
            equipment.Pump("P", outlet_pressure=Pressure(5, "bar"), efficiency=bad)
    pump = equipment.Pump("P", outlet_pressure=Pressure(5, "bar"), efficiency=0.7)
    with pytest.raises(ValueError, match="inlet port 'in' is not connected"):
        pump.simulate()
    pump.connect_inlet("in", stream({Water: 1.0}, 300.0, Pressure(1, "bar"), "liquid"))
    with pytest.raises(ValueError, match="outlet port 'out' is not connected"):
        pump.simulate()


# ---------------------------------------------------------------------------
# Compressor
# ---------------------------------------------------------------------------
def test_compressor_nitrogen_against_coolprop():
    # Nitrogen, 300 K, 1 -> 3 bar, eta 0.75, 1 kg/s. Ideal gas with the
    # component's ideal-gas Cp (Perry's Table 2-156) against CoolProp:
    #  - CoolProp's ideal-gas Cp0 alone, integral(Cp0/T dT) = R ln 3: T2s
    #    410.280 K. The two Cp data sets differ by 0.011 K here: 0.05 K allowed.
    #  - CoolProp's full equation of state (real nitrogen, Z about 0.9995 at
    #    3 bar): T2s 410.394 K, T2 446.920 K, 153.24 kJ/kg. The real-gas
    #    departure adds about 0.11 K: 0.3 K and 0.2 % allowed.
    t1, p1, p2, eta = 300.0, 1e5, 3e5, 0.75
    data, out = run(equipment.Compressor("K-101", pressure_ratio=3, efficiency=eta),
                    stream({Nitrogen: 1.0}, t1, Pressure(p1, "Pa"), "gas", kg_s=1.0))
    r0 = CP.PropsSI("gas_constant", "Nitrogen") / CP.PropsSI("M", "Nitrogen")
    entropy = Cumulative(lambda x: CP.PropsSI("Cp0mass", "T", x, "P", p1, "Nitrogen") / x, t1, 450.0, step=0.1)
    t2s_ideal = entropy.solve(r0 * log(3.0))
    t2s, t2, work = coolprop_compression("Nitrogen", t1, p1, p2, eta)
    assert data["isentropic_outlet_temperature"].value == pytest.approx(t2s_ideal, abs=0.05)
    assert data["isentropic_outlet_temperature"].value == pytest.approx(t2s, abs=0.3)
    assert data["outlet_temperature"].value == pytest.approx(t2, abs=0.3)
    assert data["shaft_power_w"] == pytest.approx(1.0 * work, rel=2e-3)
    assert out.temperature.value == data["outlet_temperature"].value
    assert out.pressure.value == pytest.approx(p2)
    assert out.phase == "gas"


def test_compressor_against_an_independent_integration():
    # The same ideal-gas model solved independently: a trapezoid of the
    # component's own Cp on a 0.025 K grid, inverted by interpolation, against
    # the unit's 8-interval Simpson rule and Newton's method.
    #   integral(Cp/T dT, T1, T2s) = (R/M) ln(P2/P1)
    #   dHs = integral(Cp dT, T1, T2s);  integral(Cp dT, T1, T2) = dHs / eta
    # Nitrogen, 300 K, ratio 3, eta 0.75: T2s 410.2686 K, T2 446.8476 K,
    # 153.17 kW per kg/s.
    t1, ratio, eta = 300.0, 3.0, 0.75
    r = R_UNIVERSAL * 1000.0 / Nitrogen.molecular_weight
    data, _ = run(equipment.Compressor("K", pressure_ratio=ratio, efficiency=eta),
                  stream({Nitrogen: 1.0}, t1, Pressure(1, "bar"), "gas", kg_s=2.0))
    entropy = Cumulative(lambda x: gas_cp(Nitrogen, x) / x, t1, 500.0)
    enthalpy = Cumulative(lambda x: gas_cp(Nitrogen, x), t1, 500.0)
    t2s = entropy.solve(r * log(ratio))
    dh_s = enthalpy.at(t2s)
    t2 = enthalpy.solve(dh_s / eta)
    assert data["isentropic_outlet_temperature"].value == pytest.approx(t2s, abs=2e-4)
    assert data["outlet_temperature"].value == pytest.approx(t2, abs=2e-4)
    assert data["isentropic_head_j_kg"] == pytest.approx(dh_s, rel=1e-5)
    assert data["isentropic_power_w"] == pytest.approx(2.0 * dh_s, rel=1e-5)
    assert data["shaft_power_w"] == pytest.approx(2.0 * dh_s / eta, rel=1e-5)
    assert data["outlet_temperature"].value == pytest.approx(446.8476, abs=2e-3)


@pytest.mark.parametrize("cls, t1, ratio, eta, grid_top, t_tol, rel_tol", [
    (Methane, 300.0, 30.0, 0.85, 700.0, 1e-2, 1e-4),
    (Propane, 250.0, 2.5, 0.72, 320.0, 2e-4, 1e-5),
    (Carbondioxide, 600.0, 30.0, 0.85, 1250.0, 1e-2, 1e-4),
])
def test_compressor_converges_where_newton_cycles_within_the_temperature_resolution(
        cls, t1, ratio, eta, grid_top, t_tol, rel_tol):
    # Cp is evaluated through Temperature, which keeps 1e-4 K, so the function
    # Newton solves is a fine staircase. In these cases a riser straddles the
    # root: the iteration steps back and forth by about 5e-6 K and never takes
    # a step below 1e-9 K, which used to end in "did not converge". The answer
    # it circles is checked here against the independent trapezoid integration
    # of the test above (0.025 K grid, inverted by interpolation).
    #
    # Tolerances: at a ratio of 2.5 the two agree as in the test above
    # (2e-4 K). At a ratio of 30 the unit's 8-interval Simpson rule spans
    # about 300 K and differs from the fine trapezoid by 3.7e-3 K (methane,
    # T2 625.9009 against 625.9046 K) and 1.1e-3 K (carbon dioxide), 1.2e-5
    # and 2.5e-6 of the power; that is the integration rule, not the
    # iteration, so those two rows use 1e-2 K and 1e-4.
    r = R_UNIVERSAL * 1000.0 / cls.molecular_weight
    data, out = run(equipment.Compressor("K", pressure_ratio=ratio, efficiency=eta),
                    stream({cls: 1.0}, t1, Pressure(1, "bar"), "gas", kg_s=1.0))
    entropy = Cumulative(lambda x: gas_cp(cls, x) / x, t1, grid_top)
    enthalpy = Cumulative(lambda x: gas_cp(cls, x), t1, grid_top)
    t2s = entropy.solve(r * log(ratio))
    dh_s = enthalpy.at(t2s)
    t2 = enthalpy.solve(dh_s / eta)
    assert data["isentropic_outlet_temperature"].value == pytest.approx(t2s, abs=t_tol)
    assert data["outlet_temperature"].value == pytest.approx(t2, abs=t_tol)
    assert data["shaft_power_w"] == pytest.approx(dh_s / eta, rel=rel_tol)
    assert out.temperature.value == pytest.approx(t2, abs=t_tol)


def test_compressor_still_refuses_an_iteration_that_does_not_settle():
    # The acceptance is for a cycle inside the 1e-4 K that Temperature keeps,
    # not for any iteration that runs out of steps: a function whose Newton
    # steps stay at 1e-3 K is still an error.
    unit = equipment.Compressor("K", pressure_ratio=2, efficiency=0.8)
    sign = [1.0]

    def f(t):
        sign[0] = -sign[0]
        return sign[0] * 1e-3

    with pytest.raises(RuntimeError, match="did not converge"):
        unit._solve(f, lambda t: 1.0, 400.0)
    # ... and one that cycles by 5e-6 K is accepted, within that of where it started.
    assert unit._solve(lambda t: -f(t) * 5e-3, lambda t: 1.0, 400.0) == pytest.approx(400.0, abs=1e-5)


def test_compressor_small_ratio_is_perry_constant_k_formula():
    # Over a small temperature rise Cp is constant, and the unit must give
    # Perry's 8th ed. Eq. (10-76), p. 10-45, T2s = T1 (P2/P1)^((k-1)/k), with
    # k = Cp/(Cp - R) at the inlet (ideal gas: Cp - Cv = R), and Eq. (10-78),
    # eta = (T2s - T1)/(T2 - T1). Nitrogen, 300 K, ratio 1.01: T2s 300.8533 K.
    t1, ratio, eta = 300.0, 1.01, 0.75
    data, _ = run(equipment.Compressor("K", pressure_ratio=ratio, efficiency=eta),
                  stream({Nitrogen: 1.0}, t1, Pressure(1, "bar"), "gas", kg_s=1.0))
    cp1 = gas_cp(Nitrogen, t1)
    k = cp1 / (cp1 - R_UNIVERSAL * 1000.0 / Nitrogen.molecular_weight)
    assert data["heat_capacity_ratio"] == pytest.approx(k, rel=1e-12)
    assert data["heat_capacity_ratio"] == pytest.approx(1.3995, abs=1e-4)
    t2s = data["isentropic_outlet_temperature"].value
    t2 = data["outlet_temperature"].value
    assert t2s == pytest.approx(t1 * ratio ** ((k - 1) / k), abs=3e-4)
    assert (t2s - t1) / (t2 - t1) == pytest.approx(eta, rel=1e-3)


def test_compressor_efficiency_one_is_isentropic():
    data, _ = run(equipment.Compressor("K", outlet_pressure=Pressure(4, "bar"), efficiency=1.0),
                  stream({Nitrogen: 1.0}, 300.0, Pressure(1, "bar"), "gas", kg_s=1.0))
    assert data["outlet_temperature"].value == pytest.approx(data["isentropic_outlet_temperature"].value, abs=1e-4)
    assert data["shaft_power_w"] == pytest.approx(data["isentropic_power_w"], rel=1e-12)
    assert data["pressure_ratio"] == pytest.approx(4.0)


def test_compressor_ratio_of_one_does_nothing():
    data, out = run(equipment.Compressor("K", pressure_ratio=1, efficiency=0.8),
                    stream({Nitrogen: 1.0}, 300.0, Pressure(1, "bar"), "gas", kg_s=1.0))
    assert data["shaft_power_w"] == 0.0
    assert out.temperature.value == pytest.approx(300.0)


def test_compressor_air_mixture_conserves_species_and_mixes_cp_by_moles():
    # 79 % N2 / 21 % O2 (mole), 300 K, 1 -> 4 bar, eta 0.8. For the ideal-gas
    # mixture the molar Cp is sum y_i Cp_i (Perry p. 4-7: the ideal-gas
    # relations hold for constant-composition mixtures):
    #   integral(sum y_i Cp_i / T dT, T1, T2s) = R ln 4.
    y = {Nitrogen: 0.79, Oxygen: 0.21}
    t1, ratio, eta = 300.0, 4.0, 0.8
    feed = stream(y, t1, Pressure(1, "bar"), "gas", kg_s=1.5)
    data, out = run(equipment.Compressor("K", pressure_ratio=ratio, efficiency=eta), feed)

    def molar_cp(t):
        return sum(x * gas_cp(cls, t) * cls.molecular_weight / 1000.0 for cls, x in y.items())

    t2s = Cumulative(lambda x: molar_cp(x) / x, t1, 500.0, step=0.05).solve(R_UNIVERSAL * log(ratio))
    assert data["isentropic_outlet_temperature"].value == pytest.approx(t2s, abs=1e-3)
    assert out.components == pytest.approx({"Nitrogen": 0.79, "Oxygen": 0.21})
    assert out.mass_flow().value == pytest.approx(1.5, rel=1e-12)
    assert out.molar_flow().value == pytest.approx(feed.molar_flow().value, rel=1e-12)
    assert data["molar_flow"].value == pytest.approx(feed.molar_flow().value, rel=1e-12)


def test_compressor_warns_when_the_outlet_would_condense():
    # Saturated decane vapour at 1 atm (normal boiling point 447.4 K with the
    # component's data), compressed isentropically to 2 atm: decane's ideal-gas
    # Cp is large, so the outlet's temperature rise is too small to keep up
    # with the vapour pressure (182.65 C, where Psat < 2 atm) and it would
    # condense. Nitrogen does not.
    with pytest.warns(UserWarning, match="would condense"):
        run(equipment.Compressor("K", pressure_ratio=2, efficiency=1.0),
            stream({Decane: 1.0}, 447.93, Pressure(1, "atm"), "gas", kg_s=1.0))
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        run(equipment.Compressor("K", pressure_ratio=2, efficiency=1.0),
            stream({Nitrogen: 1.0}, 300.0, Pressure(1, "atm"), "gas", kg_s=1.0))


def test_compressor_refuses_liquid_a_pressure_drop_and_missing_cp_data():
    with pytest.raises(ValueError, match="Pump"):
        run(equipment.Compressor("K", pressure_ratio=2, efficiency=0.75),
            stream({Water: 1.0}, 300.0, Pressure(1, "bar"), "liquid"))
    with pytest.raises(ValueError, match="cannot lower the pressure"):
        run(equipment.Compressor("K", outlet_pressure=Pressure(0.5, "bar"), efficiency=0.75),
            stream({Nitrogen: 1.0}, 300.0, Pressure(1, "bar"), "gas"))
    t, p = Temperature(300, "K"), Pressure(1, "bar")
    placeholder = MaterialStream("g", component=Gas(temperature=t, pressure=p), temperature=t, pressure=p,
                                 mass_flow=MassFlowRate(1, "kg/s"))
    with pytest.raises(ValueError, match="no ideal-gas heat capacity data"):
        run(equipment.Compressor("K", pressure_ratio=2, efficiency=0.75), placeholder)


def test_compressor_argument_checks():
    with pytest.raises(ValueError, match="either outlet_pressure or pressure_ratio"):
        equipment.Compressor("K", efficiency=0.75)
    with pytest.raises(ValueError, match="either outlet_pressure or pressure_ratio"):
        equipment.Compressor("K", outlet_pressure=Pressure(3, "bar"), pressure_ratio=3, efficiency=0.75)
    with pytest.raises(TypeError, match="must be a Pressure"):
        equipment.Compressor("K", outlet_pressure=3e5, efficiency=0.75)
    for bad in (0.5, 0, -2, float("inf"), True):
        with pytest.raises(ValueError, match="pressure_ratio must be"):
            equipment.Compressor("K", pressure_ratio=bad, efficiency=0.75)
    with pytest.raises(ValueError, match="give the efficiency"):
        equipment.Compressor("K", pressure_ratio=3)
    with pytest.raises(ValueError, match="efficiency must be"):
        equipment.Compressor("K", pressure_ratio=3, efficiency=1.01)


# ---------------------------------------------------------------------------
# In a flowsheet
# ---------------------------------------------------------------------------
def test_compressor_and_knockout_drum_in_a_flowsheet():
    # 90 % N2 / 10 % benzene (mole) at 40 C and 1 atm, compressed to 5 atm,
    # then cooled back to 40 C in a flash drum: benzene's partial pressure
    # (0.5 atm) is now above its vapour pressure at 40 C, so part condenses.
    t, p = Temperature(40, "C"), Pressure(1, "atm")
    z = {Nitrogen: 0.9, Benzene: 0.1}
    feed = MaterialStream("feed", component=Mixture(z, temperature=t, pressure=p, phase="gas"),
                          temperature=t, pressure=p, molar_flow=MolarFlowRate(100, "mol/s"), phase="gas")
    compressed, vapor, liquid = MaterialStream("compressed"), MaterialStream("vapor"), MaterialStream("liquid")
    compressor = equipment.Compressor("K-101", outlet_pressure=Pressure(5, "atm"), efficiency=0.75)
    drum = equipment.FlashDrum("V-101", temperature=Temperature(40, "C"))
    fs = Flowsheet("Compression and knock-out")
    fs.connect(feed, compressor, "in")
    fs.connect(compressed, compressor, "out", drum, "in")
    drum.connect_outlet("vapor", vapor)
    drum.connect_outlet("liquid", liquid)
    fs.run()

    assert [step["unit"] for step in fs.run_order] == ["K-101", "V-101"]
    assert compressed.pressure.value == pytest.approx(5 * 101325)
    assert compressor.data["outlet_temperature"].value > 400.0
    assert drum.data["pressure"].value == pytest.approx(5 * 101325)
    assert 0.9 < drum.data["vapor_fraction"] < 1.0
    assert liquid.components["Benzene"] == pytest.approx(1.0)
    feed_kg_s = 100.0 * Mixture(z).molecular_weight / 1000.0
    assert vapor.mass_flow().value + liquid.mass_flow().value == pytest.approx(feed_kg_s, rel=1e-9)


def test_pump_feeding_a_flash_drum_in_a_flowsheet():
    # A 50/50 benzene/toluene liquid at 25 C pumped from 1 to 3 atm, then
    # flashed at 125 C at the drum's (the pump's outlet) pressure.
    t, p = Temperature(25, "C"), Pressure(1, "atm")
    feed = MaterialStream("feed", component=Mixture(BTX_HALF, temperature=t, pressure=p, phase="liquid"),
                          temperature=t, pressure=p, molar_flow=MolarFlowRate(100, "mol/s"), phase="liquid")
    pumped, vapor, liquid = MaterialStream("pumped"), MaterialStream("vapor"), MaterialStream("liquid")
    pump = equipment.Pump("P-101", outlet_pressure=Pressure(3, "atm"), efficiency=0.6)
    drum = equipment.FlashDrum("V-101", temperature=Temperature(125, "C"))
    fs = Flowsheet("Pump and flash")
    fs.connect(feed, pump, "in")
    fs.connect(pumped, pump, "out", drum, "in")
    drum.connect_outlet("vapor", vapor)
    drum.connect_outlet("liquid", liquid)
    fs.run()

    assert [step["unit"] for step in fs.run_order] == ["P-101", "V-101"]
    assert drum.data["pressure"].value == pytest.approx(3 * 101325)
    assert pumped.temperature.value == pytest.approx(298.15 + pump.data["temperature_rise_k"], abs=2e-4)
    assert pump.data["shaft_power_w"] == pytest.approx(pump.data["hydraulic_power_w"] / 0.6)
    assert vapor.molar_flow().value + liquid.molar_flow().value == pytest.approx(100.0, rel=1e-9)


def test_flowsheet_pump_does_not_replace_the_pipeline_pump():
    from processpi.pipelines import Pump as PipelinePump
    from processpi.pipelines.base import PipelineBase
    from processpi.equipment.base import Equipment

    assert "Pump" in equipment.__all__ and "Compressor" in equipment.__all__
    assert issubclass(equipment.Pump, Equipment) and issubclass(equipment.Compressor, Equipment)
    assert issubclass(PipelinePump, PipelineBase)
    assert equipment.Pump is not PipelinePump
