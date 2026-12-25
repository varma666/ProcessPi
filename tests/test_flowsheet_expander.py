"""
Expander flowsheet unit: power and outlet temperatures against CoolProp, an
independent integration, Perry's constant-k formula and the GPSA worked
example; the Compressor round trip; the dew-point warning; limits; argument
checks; the unit in a Flowsheet.

The unit is reached as ``equipment.Expander`` so that each test fails on its
own where it does not exist.
"""

import warnings
from math import log

import pytest

import processpi.equipment as equipment
from processpi.components import (
    Benzene, Ethane, Gas, Hydrogen, Methane, Mixture, Nitrogen, Oxygen, Propane, Water,
)
from processpi.constants import R_UNIVERSAL
from processpi.integration.flowsheet import Flowsheet
from processpi.streams import MaterialStream
from processpi.units import MassFlowRate, MolarFlowRate, Pressure, Temperature

CP = pytest.importorskip("CoolProp.CoolProp")

NATURAL_GAS = {Methane: 0.85, Ethane: 0.10, Propane: 0.05}


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------
def stream(composition, t_k, pressure, kg_s=1.0, phase="gas", name="feed"):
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


def gas_cp(cls, t_k):
    """Ideal-gas cp of a pure component, J/kg-K."""
    return cls(temperature=Temperature(t_k, "K"), phase="gas").specific_heat().value


def mixture_cp(y):
    """cp(T), J/kg-K, of an ideal-gas mixture: sum y_i Cp_i (molar) over the mean molar mass."""
    mean_mw = sum(x * cls.molecular_weight for cls, x in y.items())
    return lambda t: sum(x * gas_cp(cls, t) * cls.molecular_weight for cls, x in y.items()) / mean_mw


def enthalpy_change(cp, t_from, t_to, steps=4000):
    """integral(cp dT, t_from, t_to), J/kg, by a trapezoid of cp(T)."""
    h = (t_to - t_from) / steps
    values = [cp(t_from + j * h) for j in range(steps + 1)]
    return h * (sum(values) - 0.5 * (values[0] + values[-1]))


def expansion_by_trapezoid(cp, r, t1, p2_over_p1, eta, step=0.02):
    """
    (T2s, T2, isentropic enthalpy drop J/kg) of an ideal gas of heat capacity
    cp(T) and gas constant r (both per kg), solved without the unit's
    routines: a trapezoid of cp on a fine grid going down from t1 (not the
    unit's 8-interval Simpson rule), inverted by linear interpolation (not
    Newton's method).
        integral(cp/T dT, T1, T2s) = r ln(P2/P1)
        dHs = integral(cp dT, T2s, T1);  integral(cp dT, T2, T1) = eta dHs
    """
    target = -r * log(p2_over_p1)           # entropy to shed along the grid, positive
    t, c = [t1], [cp(t1)]
    entropy, enthalpy = [0.0], [0.0]
    while entropy[-1] < target:
        t.append(t[-1] - step)
        c.append(cp(t[-1]))
        entropy.append(entropy[-1] + 0.5 * (c[-2] / t[-2] + c[-1] / t[-1]) * step)
        enthalpy.append(enthalpy[-1] + 0.5 * (c[-2] + c[-1]) * step)
    w = (target - entropy[-2]) / (entropy[-1] - entropy[-2])
    t2s = t[-2] - w * step
    dh_s = enthalpy[-2] + w * (enthalpy[-1] - enthalpy[-2])
    j = next(i for i in range(1, len(t)) if enthalpy[i] >= eta * dh_s)
    w = (eta * dh_s - enthalpy[j - 1]) / (enthalpy[j] - enthalpy[j - 1])
    return t2s, t[j - 1] - w * step, dh_s


def coolprop_expansion(fluid, t1, p1, p2, eta):
    """
    (T2s, T2, isentropic work, actual work, outlet vapour quality) of the
    real gas, work in J/kg produced: the isentropic outlet state at p2, then
    the enthalpy drop times the efficiency (Perry's 8th ed., Eq. (4-166);
    the route of GPSA's Fig. 13-71).
    """
    h1 = CP.PropsSI("Hmass", "T", t1, "P", p1, fluid)
    s1 = CP.PropsSI("Smass", "T", t1, "P", p1, fluid)
    t2s = CP.PropsSI("T", "P", p2, "Smass", s1, fluid)
    h2s = CP.PropsSI("Hmass", "P", p2, "Smass", s1, fluid)
    h2 = h1 - eta * (h1 - h2s)
    return (t2s, CP.PropsSI("T", "P", p2, "Hmass", h2, fluid), h1 - h2s, h1 - h2,
            CP.PropsSI("Q", "P", p2, "Hmass", h2, fluid))


# ---------------------------------------------------------------------------
# Against independent numbers
# ---------------------------------------------------------------------------
def test_expander_nitrogen_against_coolprop():
    # Nitrogen, 300 K, 4 -> 1 bar, eta 0.8, 1 kg/s. CoolProp's full equation
    # of state (real nitrogen, Z = 0.9993 at the inlet): T2s 201.732 K,
    # T2 221.240 K, 101.726 kJ/kg isentropic, 81.381 kJ/kg actual. The unit
    # (ideal gas, the component's ideal-gas Cp): T2s 201.917 K, T2 221.537 K,
    # 101.934 and 81.547 kJ/kg. The real-gas departure is 0.19 K, 0.30 K and
    # 0.20 %: 0.4 K and 0.4 % allowed.
    t1, p1, p2, eta = 300.0, 4e5, 1e5, 0.8
    data, out = run(equipment.Expander("EX-101", pressure_ratio=4, efficiency=eta),
                    stream({Nitrogen: 1.0}, t1, Pressure(p1, "Pa")))
    t2s, t2, work_s, work, _ = coolprop_expansion("Nitrogen", t1, p1, p2, eta)
    assert data["isentropic_outlet_temperature"].value == pytest.approx(t2s, abs=0.4)
    assert data["outlet_temperature"].value == pytest.approx(t2, abs=0.4)
    assert data["isentropic_head_j_kg"] == pytest.approx(work_s, rel=4e-3)
    assert data["shaft_power_output_w"] == pytest.approx(1.0 * work, rel=4e-3)
    assert data["shaft_power_output_w"] == pytest.approx(81547.0, rel=1e-4)
    assert out.temperature.value == data["outlet_temperature"].value
    assert out.pressure.value == pytest.approx(p2)
    assert out.phase == "gas"


@pytest.mark.parametrize("ratio", [3, 5])
def test_expander_nitrogen_other_ratios_against_coolprop(ratio):
    # 300 K, eta 0.8, to 1 bar from 3 and from 5 bar: the unit is 0.14 % and
    # 0.27 % above the real gas.
    t1, p2, eta = 300.0, 1e5, 0.8
    data, _ = run(equipment.Expander("EX", outlet_pressure=Pressure(1, "bar"), efficiency=eta),
                  stream({Nitrogen: 1.0}, t1, Pressure(ratio, "bar")))
    t2s, t2, _, work, _ = coolprop_expansion("Nitrogen", t1, ratio * p2, p2, eta)
    assert data["isentropic_outlet_temperature"].value == pytest.approx(t2s, abs=0.4)
    assert data["outlet_temperature"].value == pytest.approx(t2, abs=0.5)
    assert data["shaft_power_output_w"] == pytest.approx(work, rel=4e-3)


def test_expander_methane_against_coolprop_and_the_ideal_gas_limit():
    # Methane, 300 K, ratio 4, eta 0.8, 1 kg/s. The ideal gas does not know
    # the pressure level, the real gas does:
    #   4 -> 1 bar   (Z = 0.993 at the inlet): unit 146.80, real 145.79 kJ/kg, 0.70 % high
    #   40 -> 10 bar (Z = 0.935):               unit 146.80, real 136.43 kJ/kg, 7.6 % high
    t1, eta = 300.0, 0.8
    low, _ = run(equipment.Expander("EX", pressure_ratio=4, efficiency=eta),
                 stream({Methane: 1.0}, t1, Pressure(4, "bar")))
    high, _ = run(equipment.Expander("EX", pressure_ratio=4, efficiency=eta),
                  stream({Methane: 1.0}, t1, Pressure(40, "bar")))
    assert high["shaft_power_output_w"] == pytest.approx(low["shaft_power_output_w"], rel=1e-12)
    assert low["shaft_power_output_w"] == pytest.approx(146803.0, rel=1e-4)
    _, t2, _, work, _ = coolprop_expansion("Methane", t1, 4e5, 1e5, eta)
    assert low["shaft_power_output_w"] == pytest.approx(work, rel=1e-2)
    assert low["outlet_temperature"].value == pytest.approx(t2, abs=0.8)
    _, _, _, work_at_40_bar, _ = coolprop_expansion("Methane", t1, 40e5, 10e5, eta)
    assert high["shaft_power_output_w"] / work_at_40_bar == pytest.approx(1.076, abs=0.005)


def test_expander_gpsa_worked_example_shows_the_high_pressure_limit():
    # GPSA Engineering Data Book, 12th ed. (SI), Fig. 13-71, p. 13-50:
    # 70 000 Sm3/h of methane (13.16 kg/s) at -50 C and 6000 kPa expanded to
    # 2000 kPa. From its enthalpy-entropy chart: T2 ideal about -108 C,
    # dh ideal 80 kJ/kg; at 80 % efficiency dh actual 64 kJ/kg, T2 actual
    # about -105 C, work produced 842 kW.
    t1, p1, p2, eta, kg_s = 223.15, 6000e3, 2000e3, 0.8, 13.16
    # CoolProp's equation of state agrees with the chart to its reading
    # precision: -107.3 C, 74.6 kJ/kg, -105.2 C.
    t2s, t2, work_s, work, _ = coolprop_expansion("Methane", t1, p1, p2, eta)
    assert t2s - 273.15 == pytest.approx(-108.0, abs=1.0)
    assert t2 - 273.15 == pytest.approx(-105.0, abs=1.0)
    assert work_s == pytest.approx(80e3, rel=0.08)
    assert 13.16 * 0.80 * 80.0 == pytest.approx(842.0, abs=0.5)        # the book's own arithmetic
    # The unit follows the same route (isentropic drop times the efficiency,
    # times the mass flow) with ideal-gas enthalpies. At 60 bar and -50 C
    # methane is far from an ideal gas (Z = 0.68), and the unit gives
    # 1171 kW: 39 % above the book and 49 % above CoolProp. This test holds
    # that documented limit in place.
    data, _ = run(equipment.Expander("EX", outlet_pressure=Pressure(2000, "kPa"), efficiency=eta),
                  stream({Methane: 1.0}, t1, Pressure(6000, "kPa"), kg_s=kg_s))
    assert CP.PropsSI("Z", "T", t1, "P", p1, "Methane") == pytest.approx(0.68, abs=0.005)
    assert data["shaft_power_output_w"] == pytest.approx(kg_s * eta * data["isentropic_head_j_kg"], rel=1e-12)
    assert data["shaft_power_output_w"] / 842e3 == pytest.approx(1.39, abs=0.01)
    assert data["shaft_power_output_w"] / (kg_s * work) == pytest.approx(1.49, abs=0.01)


def test_expander_against_an_independent_integration():
    # The same ideal-gas model solved independently (see expansion_by_trapezoid).
    # Nitrogen, 300 K, ratio 4, eta 0.8: T2s 201.9167 K, T2 221.5374 K,
    # 101.934 kJ/kg isentropic.
    t1, ratio, eta = 300.0, 4.0, 0.8
    r = R_UNIVERSAL * 1000.0 / Nitrogen.molecular_weight
    data, _ = run(equipment.Expander("EX", pressure_ratio=ratio, efficiency=eta),
                  stream({Nitrogen: 1.0}, t1, Pressure(4, "bar"), kg_s=2.0))
    t2s, t2, dh_s = expansion_by_trapezoid(lambda t: gas_cp(Nitrogen, t), r, t1, 1.0 / ratio, eta)
    assert data["isentropic_outlet_temperature"].value == pytest.approx(t2s, abs=2e-4)
    assert data["outlet_temperature"].value == pytest.approx(t2, abs=2e-4)
    assert data["isentropic_head_j_kg"] == pytest.approx(dh_s, rel=1e-5)
    assert data["isentropic_power_output_w"] == pytest.approx(2.0 * dh_s, rel=1e-5)
    assert data["shaft_power_output_w"] == pytest.approx(2.0 * eta * dh_s, rel=1e-5)
    assert data["isentropic_outlet_temperature"].value == pytest.approx(201.9167, abs=2e-3)
    assert data["outlet_temperature"].value == pytest.approx(221.5374, abs=2e-3)


def test_expander_methane_cp_changes_along_the_path():
    # Methane's Cp falls by 15 % from 400 K (2533 J/kg-K) to 268 K (2162), so
    # a constant k is not good enough here; the unit integrates. 400 K,
    # ratio 6, eta 0.75, against the independent integration (T2s 267.84 K)
    # and against the constant-k formula with k at the inlet, whose T2s
    # (277.22 K) is 9.4 K too high.
    t1, ratio, eta = 400.0, 6.0, 0.75
    r = R_UNIVERSAL * 1000.0 / Methane.molecular_weight
    data, _ = run(equipment.Expander("EX", pressure_ratio=ratio, efficiency=eta),
                  stream({Methane: 1.0}, t1, Pressure(6, "bar")))
    t2s, t2, dh_s = expansion_by_trapezoid(lambda t: gas_cp(Methane, t), r, t1, 1.0 / ratio, eta)
    assert data["isentropic_outlet_temperature"].value == pytest.approx(t2s, abs=2e-4)
    assert data["outlet_temperature"].value == pytest.approx(t2, abs=2e-4)
    assert data["shaft_power_output_w"] == pytest.approx(eta * dh_s, rel=1e-5)
    k = data["heat_capacity_ratio"]
    constant_k = t1 * (1.0 / ratio) ** ((k - 1.0) / k)
    assert gas_cp(Methane, t2s) / gas_cp(Methane, t1) == pytest.approx(0.854, abs=0.002)
    assert constant_k - t2s == pytest.approx(9.38, abs=0.05)


def test_expander_small_ratio_is_perry_constant_k_formula():
    # Over a small temperature drop Cp is constant, and the unit must give
    # the constant-Cp isentropic relation that Perry's 8th ed. prints for
    # compressors, Eq. (10-76), p. 10-45: T2s = T1 (P2/P1)^((k-1)/k), with
    # k = Cp/(Cp - R) at the inlet. The efficiency is then the temperature
    # drop over the isentropic one: (T1 - T2)/(T1 - T2s) = eta (Eq. (4-166)
    # with dH = Cp dT). Nitrogen, 300 K, ratio 1.01.
    t1, ratio, eta = 300.0, 1.01, 0.8
    data, _ = run(equipment.Expander("EX", pressure_ratio=ratio, efficiency=eta),
                  stream({Nitrogen: 1.0}, t1, Pressure(1.01, "bar")))
    cp1 = gas_cp(Nitrogen, t1)
    r = R_UNIVERSAL * 1000.0 / Nitrogen.molecular_weight
    k = cp1 / (cp1 - r)
    assert data["heat_capacity_ratio"] == pytest.approx(k, rel=1e-12)
    assert data["heat_capacity_ratio"] == pytest.approx(1.3995, abs=1e-4)
    t2s = data["isentropic_outlet_temperature"].value
    t2 = data["outlet_temperature"].value
    assert t2s == pytest.approx(t1 * (1.0 / ratio) ** ((k - 1.0) / k), abs=3e-4)
    assert t2s < t2 < t1
    assert (t1 - t2) / (t1 - t2s) == pytest.approx(eta, rel=1e-3)
    assert data["isentropic_head_j_kg"] == pytest.approx(cp1 * (t1 - t2s), rel=1e-4)


# ---------------------------------------------------------------------------
# The efficiency, and the Compressor the other way
# ---------------------------------------------------------------------------
def test_expander_efficiency_is_actual_work_over_isentropic_work():
    # Perry's 8th ed., Eq. (4-166), p. 4-16: eta = Ws / Ws(isentropic) for a
    # turbine (the inverse of the compressor's Eq. (4-167)). A less efficient
    # machine makes less power and leaves the gas warmer.
    results = {}
    for eta in (1.0, 0.8, 0.5):
        results[eta], _ = run(equipment.Expander("EX", outlet_pressure=Pressure(1, "bar"), efficiency=eta),
                              stream({Nitrogen: 1.0}, 300.0, Pressure(4, "bar"), kg_s=3.0))
    for eta, data in results.items():
        assert data["efficiency"] == eta
        assert data["shaft_power_output_w"] == pytest.approx(eta * data["isentropic_power_output_w"], rel=1e-12)
        assert data["isentropic_power_output_w"] == pytest.approx(3.0 * data["isentropic_head_j_kg"], rel=1e-12)
        assert data["isentropic_power_output_w"] == pytest.approx(results[1.0]["isentropic_power_output_w"], rel=1e-12)
        assert data["pressure_ratio"] == pytest.approx(4.0)
    ideal = results[1.0]
    assert ideal["outlet_temperature"].value == pytest.approx(ideal["isentropic_outlet_temperature"].value, abs=1e-4)
    assert (ideal["outlet_temperature"].value < results[0.8]["outlet_temperature"].value
            < results[0.5]["outlet_temperature"].value < 300.0)
    assert ideal["shaft_power_output_w"] > results[0.8]["shaft_power_output_w"] > results[0.5]["shaft_power_output_w"] > 0


@pytest.mark.parametrize("composition, t1, ratio", [
    ({Nitrogen: 1.0}, 300.0, 4.0),
    ({Methane: 1.0}, 280.0, 12.0),
    ({Nitrogen: 0.79, Oxygen: 0.21}, 300.0, 1.5),
    ({Hydrogen: 0.7, Methane: 0.25, Benzene: 0.05}, 400.0, 4.0),
])
def test_compressor_then_expander_at_efficiency_one_returns_the_inlet(composition, t1, ratio):
    # Both isentropic: the expander undoes the compressor. The temperature
    # comes back to what Temperature keeps (1e-4 K) and the power to 1e-6.
    feed = stream(composition, t1, Pressure(1, "bar"), kg_s=2.0)
    compressed, middle = run(equipment.Compressor("K", pressure_ratio=ratio, efficiency=1.0), feed)
    expanded, back = run(equipment.Expander("EX", pressure_ratio=ratio, efficiency=1.0), middle)
    assert middle.temperature.value > t1 + 20.0
    assert back.temperature.value == pytest.approx(t1, abs=2e-4)
    assert back.pressure.value == pytest.approx(1e5, rel=1e-12)
    assert expanded["shaft_power_output_w"] == pytest.approx(compressed["shaft_power_w"], rel=1e-6)
    assert expanded["isentropic_outlet_temperature"].value == pytest.approx(t1, abs=2e-4)


def test_real_machines_do_not_give_the_work_back():
    # Compressor and expander both at 80 %: the gas comes back hotter than it
    # started and the expander returns less than the compressor took. Its
    # power over the compressor's is above 0.8 x 0.8, because the expander
    # starts from the hotter gas the compressor's losses left.
    feed = stream({Nitrogen: 1.0}, 300.0, Pressure(1, "bar"), kg_s=1.0)
    compressed, middle = run(equipment.Compressor("K", pressure_ratio=4, efficiency=0.8), feed)
    expanded, back = run(equipment.Expander("EX", pressure_ratio=4, efficiency=0.8), middle)
    assert back.temperature.value > 300.0 + 10.0
    assert 0.64 < expanded["shaft_power_output_w"] / compressed["shaft_power_w"] < 0.80
    # Energy: the work that went in and did not come out is in the gas,
    # integral(Cp dT) from 300 K to the temperature it comes back at.
    kept = enthalpy_change(lambda t: gas_cp(Nitrogen, t), 300.0, back.temperature.value)
    assert compressed["shaft_power_w"] - expanded["shaft_power_output_w"] == pytest.approx(1.0 * kept, rel=1e-5)


# ---------------------------------------------------------------------------
# Streams, mixtures, pressures
# ---------------------------------------------------------------------------
def test_expander_mixture_conserves_species_and_mixes_cp_by_moles():
    # 79 % N2 / 21 % O2 (mole), 500 K, 6 -> 1.5 bar, eta 0.85. For the
    # ideal-gas mixture the molar Cp is sum y_i Cp_i (Perry p. 4-7,
    # Eq. (4-37)).
    y = {Nitrogen: 0.79, Oxygen: 0.21}
    t1, eta = 500.0, 0.85
    feed = stream(y, t1, Pressure(6, "bar"), kg_s=1.5)
    data, out = run(equipment.Expander("EX", outlet_pressure=Pressure(1.5, "bar"), efficiency=eta), feed)
    mean_mw = sum(x * cls.molecular_weight for cls, x in y.items())
    t2s, t2, dh_s = expansion_by_trapezoid(mixture_cp(y), R_UNIVERSAL * 1000.0 / mean_mw, t1, 0.25, eta, step=0.05)
    assert data["isentropic_outlet_temperature"].value == pytest.approx(t2s, abs=1e-3)
    assert data["outlet_temperature"].value == pytest.approx(t2, abs=1e-3)
    assert data["shaft_power_output_w"] == pytest.approx(1.5 * eta * dh_s, rel=1e-5)
    assert out.components == pytest.approx({"Nitrogen": 0.79, "Oxygen": 0.21})
    assert out.mass_flow().value == pytest.approx(1.5, rel=1e-12)
    assert out.molar_flow().value == pytest.approx(feed.molar_flow().value, rel=1e-12)
    assert data["molar_flow"].value == pytest.approx(feed.molar_flow().value, rel=1e-12)
    assert data["mass_flow"].value == pytest.approx(1.5, rel=1e-12)
    assert out.phase == "gas" and out.density is not None


def test_expander_outlet_pressure_and_pressure_ratio_agree():
    feed_bar = Pressure(6, "bar")
    by_pressure, out = run(equipment.Expander("EX", outlet_pressure=Pressure(150, "kPa"), efficiency=0.8),
                           stream({Nitrogen: 1.0}, 350.0, feed_bar))
    by_ratio, _ = run(equipment.Expander("EX", pressure_ratio=4, efficiency=0.8),
                      stream({Nitrogen: 1.0}, 350.0, feed_bar))
    assert by_pressure["pressure_ratio"] == pytest.approx(4.0, rel=1e-12)
    assert by_pressure["shaft_power_output_w"] == pytest.approx(by_ratio["shaft_power_output_w"], rel=1e-12)
    assert by_pressure["outlet_temperature"].value == pytest.approx(by_ratio["outlet_temperature"].value, abs=1e-9)
    assert out.pressure.value == pytest.approx(1.5e5, rel=1e-12)
    assert by_ratio["outlet_pressure"].value == pytest.approx(1.5e5, rel=1e-12)
    # The outlet pressure is given in the inlet's unit, as the Compressor does.
    assert by_ratio["outlet_pressure"].original_unit == "bar"


def test_expander_ratio_of_one_and_zero_flow_do_nothing():
    data, out = run(equipment.Expander("EX", pressure_ratio=1, efficiency=0.8),
                    stream({Nitrogen: 1.0}, 300.0, Pressure(3, "bar")))
    assert data["shaft_power_output_w"] == 0.0
    assert out.temperature.value == pytest.approx(300.0)
    assert out.pressure.value == pytest.approx(3e5)
    same, _ = run(equipment.Expander("EX", outlet_pressure=Pressure(3, "bar"), efficiency=0.8),
                  stream({Nitrogen: 1.0}, 300.0, Pressure(3, "bar")))
    assert same["shaft_power_output_w"] == 0.0
    idle, out = run(equipment.Expander("EX", pressure_ratio=3, efficiency=0.8),
                    stream({Nitrogen: 1.0}, 300.0, Pressure(3, "bar"), kg_s=0.0))
    assert idle["shaft_power_output_w"] == 0.0 and idle["isentropic_power_output_w"] == 0.0
    assert out.mass_flow().value == 0.0
    assert out.temperature.value < 300.0            # the state a flow would have


# ---------------------------------------------------------------------------
# The outlet and its dew point
# ---------------------------------------------------------------------------
def test_expander_warns_when_the_outlet_is_below_its_dew_point():
    # A natural gas (85 % C1, 10 % C2, 5 % C3) at 250 K and 20 bar, expanded
    # to 5 bar at 80 %: the outlet (195.34 K) is below the dew point at 5 bar
    # (206.88 K with the components' vapour pressures and Raoult's law).
    feed = stream(NATURAL_GAS, 250.0, Pressure(20, "bar"))
    with pytest.warns(UserWarning, match="below its dew point") as caught:
        data, out = run(equipment.Expander("EX-101", outlet_pressure=Pressure(5, "bar"), efficiency=0.8), feed)
    assert "EX-101" in str(caught[0].message) and "would condense" in str(caught[0].message)
    assert data["below_dew_point"] is True
    assert data["outlet_temperature"].value == pytest.approx(195.335, abs=2e-3)
    assert data["outlet_temperature"].value < data["dew_point_temperature"].value
    assert out.phase == "gas"                       # written as a gas all the same
    # The dew point by hand: Perry's 8th ed., Eq. (13-16), p. 13-16,
    # sum y_i / K_i = 1 with K_i = Psat_i / P (Raoult's law).
    t_dew = data["dew_point_temperature"].value
    assert t_dew == pytest.approx(206.88, abs=0.01)

    def psat(cls):
        return cls(temperature=Temperature(t_dew, "K")).vapor_pressure().to("Pa").value

    # Methane is above its critical temperature (190.56 K) at the dew point:
    # it does not condense in the model and has no term in the sum.
    assert sum(NATURAL_GAS[cls] * 5e5 / psat(cls) for cls in (Ethane, Propane)) == pytest.approx(1.0, abs=1e-5)


def test_expander_does_not_warn_when_the_outlet_stays_dry():
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        data, _ = run(equipment.Expander("EX", pressure_ratio=4, efficiency=0.8),
                      stream({Nitrogen: 1.0}, 300.0, Pressure(4, "bar")))
        # The same natural gas from a warmer inlet stays above its dew point.
        warm, _ = run(equipment.Expander("EX", outlet_pressure=Pressure(5, "bar"), efficiency=0.8),
                      stream(NATURAL_GAS, 320.0, Pressure(20, "bar")))
    assert data["below_dew_point"] is False
    # Pure nitrogen at 1 bar: the dew point is its boiling point there, 77.24 K
    # with the component's vapour pressure (77.35 K at 1 atm in the tables).
    assert data["dew_point_temperature"].value == pytest.approx(77.24, abs=0.01)
    assert warm["below_dew_point"] is False
    assert warm["outlet_temperature"].value > warm["dew_point_temperature"].value


def test_expander_pure_gas_below_its_boiling_point_warns():
    # Nitrogen from 150 K and 30 bar to 1 bar at 90 %: the ideal gas would
    # leave at 66 K, below nitrogen's boiling point at 1 bar (77.24 K).
    with pytest.warns(UserWarning, match="below its dew point"):
        data, _ = run(equipment.Expander("EX", pressure_ratio=30, efficiency=0.9),
                      stream({Nitrogen: 1.0}, 150.0, Pressure(30, "bar")))
    assert data["below_dew_point"] is True
    assert data["outlet_temperature"].value < 77.24


def test_expander_a_gas_with_no_dew_point_in_range_is_dry():
    # Hydrogen at 2 bar: the dew point is reported where the vapour-pressure
    # correlation puts it (about 23 K) and the outlet is far above it.
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        data, _ = run(equipment.Expander("EX", pressure_ratio=5, efficiency=0.8),
                      stream({Hydrogen: 1.0}, 300.0, Pressure(10, "bar")))
    assert data["below_dew_point"] is False
    assert data["dew_point_temperature"] is None or data["dew_point_temperature"].value < 35.0


def test_expander_very_cold_outlet_with_a_heavy_component_warns_instead_of_failing():
    # Hydrogen, methane and 5 % benzene from 281 K through a ratio of 80:
    # at the outlet (about 100 K) benzene's vapour pressure is numerically
    # zero. The unit says the outlet is below its dew point.
    with pytest.warns(UserWarning, match="below its dew point"):
        data, _ = run(equipment.Expander("EX", pressure_ratio=80, efficiency=1.0),
                      stream({Hydrogen: 0.7, Methane: 0.25, Benzene: 0.05}, 281.28, Pressure(80, "bar")))
    assert data["below_dew_point"] is True
    assert data["shaft_power_output_w"] > 0


def test_expander_then_adiabatic_flash_drum_conserves_energy():
    # The documented way to a wet outlet: the expander's dry outlet into an
    # adiabatic FlashDrum. The drum needs no heat, and the heat of what
    # condenses is what warms the stream: with gas heat capacities and the
    # heats of vaporisation of the components at the drum temperature,
    #   sum n_i integral(Cp_i dT, T2, Td) = sum l_i dHv_i(Td)
    t, p = Temperature(250.0, "K"), Pressure(20, "bar")
    feed = MaterialStream("gas", component=Mixture(NATURAL_GAS, temperature=t, pressure=p, phase="gas"),
                          temperature=t, pressure=p, molar_flow=MolarFlowRate(100, "mol/s"), phase="gas")
    cold, vapor, liquid = MaterialStream("cold"), MaterialStream("vapor"), MaterialStream("liquid")
    expander = equipment.Expander("EX-101", outlet_pressure=Pressure(5, "bar"), efficiency=0.8)
    drum = equipment.FlashDrum("V-101", adiabatic=True)
    expander.connect_inlet("in", feed)
    expander.connect_outlet("out", cold)
    drum.connect_inlet("in", cold)
    drum.connect_outlet("vapor", vapor)
    drum.connect_outlet("liquid", liquid)
    with pytest.warns(UserWarning, match="below its dew point"):
        expander.simulate()
    drum.simulate()
    t2, td = cold.temperature.value, drum.data["temperature"].value
    assert drum.data["duty_w"] == pytest.approx(0.0, abs=1.0)
    assert drum.data["pressure"].value == pytest.approx(5e5)
    assert td == pytest.approx(203.087, abs=5e-3) and td > t2
    assert drum.data["vapor_fraction"] == pytest.approx(0.98533, abs=1e-4)
    assert vapor.mass_flow().value + liquid.mass_flow().value == pytest.approx(cold.mass_flow().value, rel=1e-9)

    def warm_up(cls, steps=400):                    # J/mol, trapezoid
        h = (td - t2) / steps
        cp = [gas_cp(cls, t2 + j * h) * cls.molecular_weight / 1000.0 for j in range(steps + 1)]
        return h * (sum(cp) - 0.5 * (cp[0] + cp[-1]))

    def latent(cls):                                # J/mol, at the drum temperature
        return cls(temperature=Temperature(td, "K")).enthalpy().to("J/kg").value * cls.molecular_weight / 1000.0

    n_liquid = liquid.molar_flow().value
    sensible = sum(100.0 * y * warm_up(cls) for cls, y in NATURAL_GAS.items())
    released = sum(n_liquid * liquid.components[cls.name] * latent(cls) for cls in (Ethane, Propane))
    assert "Methane" not in liquid.components       # above its critical temperature: it stays in the gas
    assert sensible == pytest.approx(released, rel=1e-4)


# ---------------------------------------------------------------------------
# Refusals and arguments
# ---------------------------------------------------------------------------
def test_expander_refuses_a_pressure_rise_and_points_to_the_compressor():
    with pytest.raises(ValueError, match="above the inlet pressure.*cannot raise the pressure.*Compressor"):
        run(equipment.Expander("EX", outlet_pressure=Pressure(5, "bar"), efficiency=0.8),
            stream({Nitrogen: 1.0}, 300.0, Pressure(3, "bar")))
    with pytest.raises(ValueError, match="outlet pressure must be positive"):
        run(equipment.Expander("EX", outlet_pressure=Pressure(0, "bar"), efficiency=0.8),
            stream({Nitrogen: 1.0}, 300.0, Pressure(3, "bar")))


def test_expander_refuses_liquid_two_phase_and_missing_cp_data():
    with pytest.raises(ValueError, match="is a liquid. An expander takes a gas.*Valve"):
        run(equipment.Expander("EX", pressure_ratio=2, efficiency=0.8),
            stream({Water: 1.0}, 300.0, Pressure(3, "bar"), phase="liquid"))
    # A two-phase stream, made by a Heater.
    wet = MaterialStream("wet")
    heater = equipment.Heater("E", vapor_fraction=0.5)
    heater.connect_inlet("in", stream({Water: 1.0}, 300.0, Pressure(3, "bar"), phase="liquid"))
    heater.connect_outlet("out", wet)
    heater.simulate()
    assert wet.phase == "two-phase"
    with pytest.raises(ValueError, match="two-phase; an expander takes a single-phase gas"):
        run(equipment.Expander("EX", pressure_ratio=2, efficiency=0.8), wet)
    t, p = Temperature(300, "K"), Pressure(3, "bar")
    placeholder = MaterialStream("g", component=Gas(temperature=t, pressure=p), temperature=t, pressure=p,
                                 mass_flow=MassFlowRate(1, "kg/s"))
    with pytest.raises(ValueError, match="no ideal-gas heat capacity data, which the expander needs"):
        run(equipment.Expander("EX", pressure_ratio=2, efficiency=0.8), placeholder)


def test_expander_unconnected_ports_are_refused():
    unit = equipment.Expander("EX", pressure_ratio=2, efficiency=0.8)
    with pytest.raises(ValueError, match="inlet port 'in' is not connected"):
        unit.simulate()
    unit.connect_inlet("in", stream({Nitrogen: 1.0}, 300.0, Pressure(3, "bar")))
    with pytest.raises(ValueError, match="outlet port 'out' is not connected"):
        unit.simulate()


def test_expander_argument_checks():
    with pytest.raises(ValueError, match="either outlet_pressure or pressure_ratio"):
        equipment.Expander("EX", efficiency=0.8)
    with pytest.raises(ValueError, match="either outlet_pressure or pressure_ratio"):
        equipment.Expander("EX", outlet_pressure=Pressure(1, "bar"), pressure_ratio=3, efficiency=0.8)
    with pytest.raises(TypeError, match="must be a Pressure"):
        equipment.Expander("EX", outlet_pressure=1e5, efficiency=0.8)
    # The ratio is inlet over outlet, so a number below 1 is refused (it is
    # not read as outlet over inlet).
    for bad in (0.25, 0, -2, float("inf"), float("nan"), True, "3"):
        with pytest.raises(ValueError, match="pressure_ratio is the inlet pressure over the outlet pressure"):
            equipment.Expander("EX", pressure_ratio=bad, efficiency=0.8)
    with pytest.raises(ValueError, match="give the efficiency.*turbines"):
        equipment.Expander("EX", pressure_ratio=3)
    for bad in (1.01, 0, -0.5, float("nan"), True, "0.8"):
        with pytest.raises(ValueError, match="efficiency must be"):
            equipment.Expander("EX", pressure_ratio=3, efficiency=bad)
    unit = equipment.Expander("EX", pressure_ratio=3, efficiency=1)
    assert unit.efficiency == 1.0 and unit.pressure_ratio == 3.0


def test_newton_accepts_a_step_below_what_temperature_keeps():
    # The functions the Expander and the Compressor solve integrate a heat
    # capacity that is evaluated through Temperature (1e-4 K), so they are
    # fine staircases. Where a riser of the staircase straddles zero, Newton
    # steps back and forth across it for ever. A staircase with one such
    # riser at 400 K (slope 1000 per K, riser 2e-3):
    from processpi.equipment.pressure_change import _newton

    def f(t):
        return 1000.0 * (t - 400.0) + (1e-3 if t >= 400.0 else -1e-3)

    def slope(t):
        return 1000.0

    with pytest.raises(RuntimeError, match="did not converge"):
        _newton("X", f, slope, 350.0)                               # without accept_below
    # With it, as the Compressor and the Expander call it:
    assert _newton("X", f, slope, 350.0, accept_below=1e-4) == pytest.approx(400.0, abs=2e-6)
    # A smooth function converges the same way with or without it.
    assert _newton("X", lambda t: 1000.0 * (t - 400.0), slope, 350.0) == \
        _newton("X", lambda t: 1000.0 * (t - 400.0), slope, 350.0, accept_below=1e-4) == 400.0
    # A step that stays large is still an error.
    with pytest.raises(RuntimeError, match="did not converge"):
        _newton("X", lambda t: 1.0 if t >= 400.0 else -1.0, slope, 350.0, accept_below=1e-4)


# ---------------------------------------------------------------------------
# In a flowsheet
# ---------------------------------------------------------------------------
def test_expander_in_a_flowsheet_with_a_compressor_and_a_cooler():
    # Nitrogen compressed from 1 to 6 bar, cooled back to 30 C, expanded to
    # 1 bar: a simple cold-gas cycle. The expander outlet is far below the
    # inlet temperature and gives back part of the compressor's power.
    t, p = Temperature(30, "C"), Pressure(1, "bar")
    feed = MaterialStream("feed", component=Nitrogen(temperature=t, pressure=p, phase="gas"),
                          temperature=t, pressure=p, mass_flow=MassFlowRate(2, "kg/s"), phase="gas")
    s = {name: MaterialStream(name) for name in ("compressed", "cooled", "cold")}
    compressor = equipment.Compressor("K-101", pressure_ratio=6, efficiency=0.8)
    cooler = equipment.Heater("E-101", temperature=Temperature(30, "C"))
    expander = equipment.Expander("EX-101", pressure_ratio=6, efficiency=0.85)
    fs = Flowsheet("Cold gas")
    fs.connect(feed, compressor, "in")
    fs.connect(s["compressed"], compressor, "out", cooler, "in")
    fs.connect(s["cooled"], cooler, "out", expander, "in")
    expander.connect_outlet("out", s["cold"])
    fs.run()
    assert [step["unit"] for step in fs.run_order] == ["K-101", "E-101", "EX-101"]
    assert s["cold"].pressure.value == pytest.approx(1e5, rel=1e-12)
    assert s["cold"].mass_flow().value == pytest.approx(2.0, rel=1e-12)
    assert s["cold"].temperature.value < 303.15 - 80.0
    assert 0 < expander.data["shaft_power_output_w"] < compressor.data["shaft_power_w"]
    # Energy over the three units: work in less work out plus the cooler's
    # duty (negative) is the enthalpy change of the gas, integral(Cp dT)
    # from 30 C to the cold outlet.
    dh = enthalpy_change(lambda x: gas_cp(Nitrogen, x), 303.15, s["cold"].temperature.value)     # J/kg, negative
    net = compressor.data["shaft_power_w"] - expander.data["shaft_power_output_w"] + cooler.data["duty_w"]
    assert cooler.data["duty_w"] < 0 and dh < 0
    assert net == pytest.approx(2.0 * dh, rel=1e-5)
    rows = {row["stream"]: row for row in fs.stream_table()}
    assert rows["cold"]["from"] == "EX-101:out" and rows["cooled"]["to"] == "EX-101:in"
    assert rows["cold"]["phase"] == "gas"


def test_expander_docs_examples_output():
    # docs/user-guide/equipment/flowsheet_units.md, "Expander": both examples
    # reproduce their printed output, and the numbers quoted with them hold.
    import contextlib
    import io
    import pathlib
    import re

    page = pathlib.Path(__file__).resolve().parents[1] / "docs/user-guide/equipment/flowsheet_units.md"
    section = page.read_text(encoding="utf-8").split("\n## Expander\n", 1)[1].split("\n## Recycle loops\n", 1)[0]
    codes = re.findall(r"```python\n(.*?)```", section, re.S)
    shown = re.findall(r"```\n(Flowsheet: .*?)```", section, re.S)
    assert len(codes) == 2 and len(shown) == 2
    scopes = []
    for code, expected in zip(codes, shown):
        out, scope = io.StringIO(), {}
        with contextlib.redirect_stdout(out), warnings.catch_warnings():
            warnings.simplefilter("ignore")         # the second example records its own
            exec(compile(code, str(page), "exec"), scope)
        assert out.getvalue() == expected
        scopes.append(scope)

    # First example: the data table.
    first = scopes[0]
    data = first["expander"].data
    assert data["isentropic_outlet_temperature"].value == pytest.approx(261.79, abs=0.005)
    assert data["outlet_temperature"].value == pytest.approx(304.21, abs=0.005)
    assert data["pressure_ratio"] == pytest.approx(8.0)
    assert data["heat_capacity_ratio"] == pytest.approx(1.3930, abs=5e-5)
    assert data["isentropic_head_j_kg"] == pytest.approx(220523.0, abs=0.5)
    assert data["isentropic_power_output_w"] == pytest.approx(1102.6e3, abs=50.0)
    assert data["shaft_power_output_w"] == pytest.approx(882.1e3, abs=50.0)
    assert data["dew_point_temperature"].value == pytest.approx(77.24, abs=0.005)
    assert data["below_dew_point"] is False
    assert first["preheater"].data["duty_w"] == pytest.approx(835.6e3, abs=50.0)
    # "Without it the same expander gives 583.0 kW and an exhaust at -72.18 C."
    alone, out = run(equipment.Expander("EX", outlet_pressure=Pressure(1, "bar"), efficiency=0.8), first["gas"])
    assert alone["shaft_power_output_w"] == pytest.approx(583.0e3, abs=50.0)
    assert out.temperature.value - 273.15 == pytest.approx(-72.18, abs=0.005)
    # Against real nitrogen (CoolProp) the example's power is 0.04 % low.
    _, _, _, work, _ = coolprop_expansion("Nitrogen", 473.15, 8e5, 1e5, 0.8)
    assert data["shaft_power_output_w"] == pytest.approx(5.0 * work, rel=1e-3)

    # Second example: the warning printed on the page, and the text after it.
    second = scopes[1]
    messages = [str(w.message) for w in second["caught"] if "EX-101" in str(w.message)]
    printed = re.search(r"The expander's warning:\n\n```\n(.*?)\n```", section, re.S).group(1)
    assert messages == [printed]
    assert second["expander"].data["shaft_power_output_w"] == pytest.approx(197.4e3, abs=50.0)
    assert abs(second["drum"].data["duty_w"]) < 0.1
    assert 1.0 - second["drum"].data["vapor_fraction"] == pytest.approx(0.0147, abs=5e-5)
    assert second["cold"].temperature.value - 273.15 == pytest.approx(-77.81, abs=0.005)
    assert second["drum"].data["temperature"].value - 273.15 == pytest.approx(-70.06, abs=0.005)


def test_expander_docs_accuracy_table():
    # "How close it is" in the docs: every row, recomputed.
    def unit(cls, t1, p1_bar, p2_bar, kg_s=1.0):
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            data, _ = run(equipment.Expander("EX", outlet_pressure=Pressure(p2_bar, "bar"), efficiency=0.8),
                          stream({cls: 1.0}, t1, Pressure(p1_bar, "bar"), kg_s=kg_s))
        return data

    rows = [  # gas, T1, P1, P2 (bar), unit T2 and kJ/kg, CoolProp T2 and kJ/kg, per cent high
        (Nitrogen, "Nitrogen", 300.0, 4, 1, 221.54, 81.55, 221.24, 81.38, 0.20),
        (Methane, "Methane", 300.0, 4, 1, 232.13, 146.80, 231.55, 145.79, 0.70),
        (Methane, "Methane", 300.0, 40, 10, 232.13, 146.80, 226.07, 136.43, 7.60),
        (Methane, "Methane", 223.15, 60, 20, 180.58, 88.99, 167.95, 59.70, 49.07),
    ]
    for cls, fluid, t1, p1, p2, t2_unit, w_unit, t2_real, w_real, high in rows:
        data = unit(cls, t1, p1, p2)
        _, t2, _, work, _ = coolprop_expansion(fluid, t1, p1 * 1e5, p2 * 1e5, 0.8)
        assert data["outlet_temperature"].value == pytest.approx(t2_unit, abs=0.006)
        assert data["shaft_power_output_w"] / 1e3 == pytest.approx(w_unit, abs=0.006)
        assert t2 == pytest.approx(t2_real, abs=0.006)
        assert work / 1e3 == pytest.approx(w_real, abs=0.006)
        assert 100.0 * (data["shaft_power_output_w"] / work - 1.0) == pytest.approx(high, abs=0.06)
        # "Against CoolProp's ideal-gas heat capacities alone ... within 0.01 %".
        r0 = CP.PropsSI("gas_constant", fluid) / CP.PropsSI("M", fluid)
        _, _, ideal = expansion_by_trapezoid(lambda t: CP.PropsSI("Cp0mass", "T", t, "P", 1e3, fluid),
                                             r0, t1, p2 / p1, 0.8, step=0.05)
        assert data["isentropic_head_j_kg"] == pytest.approx(ideal, rel=1.2e-4)
    # GPSA's flow: 1171 kW against the book's 842 kW.
    assert unit(Methane, 223.15, 60, 20, kg_s=13.16)["shaft_power_output_w"] == pytest.approx(1171e3, abs=500.0)

    # Steam, 250 C and 10 bar to 1 bar: the power is within 0.5 % of the
    # steam tables, but the unit's outlet is a dry gas at 72.00 C where the
    # real one is wet steam at 99.61 C.
    with pytest.warns(UserWarning, match="below its dew point"):
        steam, out = run(equipment.Expander("EX", outlet_pressure=Pressure(1, "bar"), efficiency=0.8),
                         stream({Water: 1.0}, 523.15, Pressure(10, "bar")))
    _, t2, _, work, quality = coolprop_expansion("Water", 523.15, 10e5, 1e5, 0.8)
    assert steam["shaft_power_output_w"] == pytest.approx(work, rel=5.1e-3)
    assert out.temperature.value - 273.15 == pytest.approx(72.00, abs=0.005)
    assert t2 - 273.15 == pytest.approx(99.61, abs=0.005)
    assert 0.9 < quality < 1.0


def test_expander_docs_natural_gas_row_against_coolprop_mixture():
    # "How close it is", the natural gas row: CoolProp's mixture model gives
    # 183.6 kW and 2.46 % liquid at -73.47 C, against the unit's 197.4 kW
    # (7.5 % high) and the drum's 1.47 % liquid at -70.06 C (checked in
    # test_expander_docs_examples_output).
    fluid = "HEOS::Methane[0.85]&Ethane[0.10]&Propane[0.05]"
    mean_mw = sum(x * cls.molecular_weight for cls, x in NATURAL_GAS.items())
    kg_s = 100.0 * mean_mw / 1000.0
    with pytest.warns(UserWarning, match="below its dew point"):
        data, _ = run(equipment.Expander("EX", outlet_pressure=Pressure(5, "bar"), efficiency=0.8),
                      stream(NATURAL_GAS, 250.0, Pressure(20, "bar"), kg_s=kg_s))
    assert data["shaft_power_output_w"] == pytest.approx(197.4e3, abs=50.0)
    try:
        _, t2, _, work, quality = coolprop_expansion(fluid, 250.0, 20e5, 5e5, 0.8)
    except ValueError as error:                     # a CoolProp build whose mixture flash does not converge here
        pytest.skip(f"CoolProp's mixture flash failed: {error}")
    assert kg_s * work == pytest.approx(183.6e3, abs=100.0)
    assert 100.0 * (1.0 - quality) == pytest.approx(2.46, abs=0.01)
    assert t2 - 273.15 == pytest.approx(-73.47, abs=0.01)
    assert data["shaft_power_output_w"] / (kg_s * work) == pytest.approx(1.075, abs=0.001)
