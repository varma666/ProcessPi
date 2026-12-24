"""
Heater: a one-stream heater or cooler fixed by its outlet temperature, its
duty or its outlet vapour fraction.

The duty is the stream's enthalpy gain (Perry's 8th ed., Eq. (4-155), p. 4-15,
with no shaft work and no kinetic or potential energy change: Q = dH), worked
out with FlashDrum's energy balance. So the checks are: hand integrations of
the components' own heat capacities, the three specifications inverting each
other, a Heater followed by a FlashDrum against one FlashDrum with the same
duty, and water against IAPWS-95 (CoolProp).

The unit is reached as ``equipment.Heater`` so that each test fails on its own
where it does not exist.
"""

import math

import pytest

import processpi.equipment as equipment
from processpi.components import Benzene, Methane, Mixture, Toluene, Water
from processpi.equipment import FlashDrum, Mixer, Splitter
from processpi.equipment.flash import temperature_at_vapor_fraction
from processpi.integration.flowsheet import Flowsheet
from processpi.streams import MaterialStream
from processpi.units import HeatFlow, MassFlowRate, MolarFlowRate, Pressure, Temperature

ATM = 101325.0
BTX_HALF = {Benzene: 0.5, Toluene: 0.5}


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------
def feed_stream(composition, t_c, p_atm=1.0, mol_s=100.0, phase="liquid", name="feed"):
    t, p = Temperature(t_c, "C"), Pressure(p_atm, "atm")
    if len(composition) == 1:
        (cls,) = composition
        component = cls(temperature=t, pressure=p, phase=phase)
    else:
        component = Mixture(composition, temperature=t, pressure=p, phase=phase)
    return MaterialStream(name, component=component, temperature=t, pressure=p,
                          molar_flow=MolarFlowRate(mol_s, "mol/s"), phase=phase)


def water_stream(t_c, phase="liquid", kg_s=1.0):
    t, p = Temperature(t_c, "C"), Pressure(1, "atm")
    return MaterialStream("water", component=Water(temperature=t, pressure=p, phase=phase),
                          temperature=t, pressure=p, mass_flow=MassFlowRate(kg_s, "kg/s"), phase=phase)


def heat(feed, **kwargs):
    heater = equipment.Heater("E-1", **kwargs)
    out = MaterialStream("out")
    heater.connect_inlet("in", feed)
    heater.connect_outlet("out", out)
    return heater.simulate(), out


def drum_after(stream, **kwargs):
    drum = FlashDrum("D-1", **kwargs)
    vapor, liquid = MaterialStream("V"), MaterialStream("L")
    drum.connect_inlet("in", stream)
    drum.connect_outlet("vapor", vapor)
    drum.connect_outlet("liquid", liquid)
    return drum.simulate(), vapor, liquid


def feed_kg_s(composition, mol_s=100.0):
    return sum(mol_s * x * float(cls.molecular_weight) for cls, x in composition.items()) / 1000.0


def molar_cp(cls, t_k, phase):
    """J/mol-K of a pure component, straight from the component."""
    cp = cls(temperature=Temperature(t_k, "K"), pressure=Pressure(1, "atm"), phase=phase).specific_heat()
    return cp.to("J/kgK").value * float(cls.molecular_weight) / 1000.0


def sensible(cls, t_from, t_to, phase, steps=2000):
    """integral(cp dT), J/mol, by a trapezoid of the component's cp (not the unit's Simpson rule)."""
    h = (t_to - t_from) / steps
    total = 0.5 * (molar_cp(cls, t_from, phase) + molar_cp(cls, t_to, phase))
    total += sum(molar_cp(cls, t_from + j * h, phase) for j in range(1, steps))
    return total * h


def latent(cls, t_k):
    """Heat of vaporisation, J/mol, straight from the component."""
    return cls(temperature=Temperature(t_k, "K")).enthalpy().to("J/kg").value * float(cls.molecular_weight) / 1000.0


def psat(cls, t_k):
    return cls(temperature=Temperature(t_k, "K"), pressure=Pressure(1, "atm")).vapor_pressure().to("Pa").value


# ---------------------------------------------------------------------------
# Outlet temperature given
# ---------------------------------------------------------------------------
def test_heating_a_liquid_is_its_heat_capacity_integrated():
    # 100 mol/s of 50/50 benzene/toluene liquid, 25 C to 60 C (below the 92.2 C
    # bubble point): Q = sum_i n_i integral(cp_i dT), ideal mixing.
    data, out = heat(feed_stream(BTX_HALF, 25), temperature=Temperature(60, "C"))
    expected = sum(50.0 * sensible(cls, 298.15, 333.15, "liquid") for cls in BTX_HALF)
    assert data["duty_w"] == pytest.approx(expected, rel=1e-6)
    assert data["duty_w"] > 0
    assert data["specification"] == "temperature"
    assert data["phase"] == "liquid" and out.phase == "liquid"
    assert data["vapor_fraction"] == 0.0
    assert out.temperature.to("K").value == pytest.approx(333.15, abs=1e-4)
    assert out.pressure.to("Pa").value == pytest.approx(ATM)
    assert out.density is not None and out.specific_heat is not None


def test_cooling_a_gas_gives_a_negative_duty():
    # Benzene/toluene vapour, 150 C to 120 C (above the 98.8 C dew point).
    data, out = heat(feed_stream(BTX_HALF, 150, phase="gas"), temperature=Temperature(120, "C"))
    expected = sum(50.0 * sensible(cls, 423.15, 393.15, "gas") for cls in BTX_HALF)
    assert expected < 0
    assert data["duty_w"] == pytest.approx(expected, rel=1e-6)
    assert data["phase"] == "gas" and data["vapor_fraction"] == 1.0


def test_heating_into_the_two_phase_region_adds_the_latent_heat():
    # 25 C liquid to 95 C, between the bubble and dew points: each species is
    # heated as a liquid to 95 C and its vaporised moles take their heat of
    # vaporisation at 95 C (the FlashDrum energy balance).
    data, out = heat(feed_stream(BTX_HALF, 25), temperature=Temperature(95, "C"))
    psi = data["vapor_fraction"]
    k = {cls: psat(cls, 368.15) / ATM for cls in BTX_HALF}
    # Rachford-Rice, Perry's 8th ed. Eq. (13-14), holds at the outlet.
    assert sum(0.5 * (kv - 1.0) / (1.0 + psi * (kv - 1.0)) for kv in k.values()) == pytest.approx(0.0, abs=1e-9)
    expected = 0.0
    for cls in BTX_HALF:
        vapor = 50.0 * psi * k[cls] / (1.0 + psi * (k[cls] - 1.0))     # Eq. (13-13): V y_i
        expected += 50.0 * sensible(cls, 298.15, 368.15, "liquid") + vapor * latent(cls, 368.15)
    # Benzene's liquid heat capacity switches correlation constants at 353.24 K
    # (a 1.7 % step). The balance's 8-interval Simpson rule and this fine
    # trapezoid cross that step differently: 33 W in 2427 kW here, and up to
    # 2.4e-4 of the duty in the bubble-point test below.
    assert data["duty_w"] == pytest.approx(expected, rel=5e-4)
    assert data["phase"] == "two-phase" and out.phase == "two-phase"
    assert out.vapor_fraction == pytest.approx(psi)
    assert 0.0 < psi < 1.0
    # One density or heat capacity does not describe a two-phase stream.
    assert out.density is None and out.specific_heat is None


def test_the_same_drum_temperature_gives_the_same_duty_as_a_flash_drum():
    data, _ = heat(feed_stream(BTX_HALF, 25), temperature=Temperature(95, "C"))
    drum, _, _ = drum_after(feed_stream(BTX_HALF, 25), temperature=Temperature(95, "C"))
    assert data["duty_w"] == pytest.approx(drum["duty_w"], rel=1e-12)
    assert data["vapor_fraction"] == pytest.approx(drum["vapor_fraction"], abs=1e-12)


# ---------------------------------------------------------------------------
# The energy balance closes: a duty given returns the outlet it came from
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("composition, t_in, phase, t_out", [
    (BTX_HALF, 25, "liquid", 60),       # liquid to liquid
    (BTX_HALF, 25, "liquid", 95),       # liquid to two-phase
    (BTX_HALF, 25, "liquid", 150),      # liquid to vapour
    (BTX_HALF, 150, "gas", 95),         # vapour to two-phase
    (BTX_HALF, 150, "gas", 60),         # vapour to liquid
    ({Water: 1.0}, 20, "liquid", 80),
    ({Water: 1.0}, 150, "gas", 60),
])
def test_the_duty_fed_back_returns_the_outlet(composition, t_in, phase, t_out):
    by_temperature, _ = heat(feed_stream(composition, t_in, phase=phase), temperature=Temperature(t_out, "C"))
    by_duty, out = heat(feed_stream(composition, t_in, phase=phase), duty_w=by_temperature["duty_w"])
    assert by_duty["specification"] == "duty_w"
    # Temperature keeps 1e-4 K.
    assert by_duty["temperature"].to("K").value == pytest.approx(t_out + 273.15, abs=2e-4)
    assert by_duty["phase"] == by_temperature["phase"]
    assert by_duty["vapor_fraction"] == pytest.approx(by_temperature["vapor_fraction"], abs=1e-5)
    # The duty reported is the balance at the outlet found: the one given, to
    # one 1e-4 K step of the outlet temperature.
    assert by_duty["duty_w"] == pytest.approx(by_temperature["duty_w"], rel=1e-4)


def test_a_heatflow_duty_is_accepted():
    by_number, _ = heat(feed_stream(BTX_HALF, 25), duty_w=1.0e6)
    by_heatflow, _ = heat(feed_stream(BTX_HALF, 25), duty_w=HeatFlow(1000, "kW"))
    assert by_heatflow["temperature"].to("K").value == pytest.approx(by_number["temperature"].to("K").value, abs=1e-9)
    assert by_heatflow["vapor_fraction"] == pytest.approx(by_number["vapor_fraction"], abs=1e-12)


def test_a_zero_duty_changes_nothing():
    data, out = heat(feed_stream(BTX_HALF, 25), duty_w=0.0)
    assert data["duty_w"] == 0.0
    assert out.temperature.to("K").value == pytest.approx(298.15, abs=1e-4)
    assert out.phase == "liquid"


# ---------------------------------------------------------------------------
# Outlet vapour fraction given
# ---------------------------------------------------------------------------
def test_vapour_fraction_zero_and_one_are_the_bubble_and_dew_points():
    # Perry's 8th ed., p. 13-15: the temperature at V/F = 0 is the bubble point
    # (Eq. (13-15): sum K_i z_i = 1), the one at V/F = 1 the dew point
    # (Eq. (13-16): sum z_i / K_i = 1).
    bubble, out_l = heat(feed_stream(BTX_HALF, 25), vapor_fraction=0)
    dew, out_v = heat(feed_stream(BTX_HALF, 25), vapor_fraction=1)
    t_b, t_d = bubble["temperature"].to("K").value, dew["temperature"].to("K").value
    assert sum(0.5 * psat(cls, t_b) / ATM for cls in BTX_HALF) == pytest.approx(1.0, abs=1e-5)
    assert sum(0.5 * ATM / psat(cls, t_d) for cls in BTX_HALF) == pytest.approx(1.0, abs=1e-5)
    assert t_b < t_d
    assert (bubble["phase"], out_l.phase, out_l.vapor_fraction) == ("liquid", "liquid", 0.0)
    assert (dew["phase"], out_v.phase, out_v.vapor_fraction) == ("gas", "gas", 1.0)
    assert bubble["specification"] == "vapor_fraction"
    # Saturated liquid: only sensible heat. Saturated vapour: every mole vaporised at the dew point.
    # (5e-4: the step in benzene's liquid heat capacity at 353.24 K, see above;
    # 246 W in 1043 kW for the saturated liquid.)
    assert bubble["duty_w"] == pytest.approx(sum(50.0 * sensible(cls, 298.15, t_b, "liquid") for cls in BTX_HALF),
                                             rel=5e-4)
    assert dew["duty_w"] == pytest.approx(
        sum(50.0 * (sensible(cls, 298.15, t_d, "liquid") + latent(cls, t_d)) for cls in BTX_HALF), rel=5e-4)


def test_a_partial_vaporisation_lies_between_the_bubble_and_dew_points():
    data, out = heat(feed_stream(BTX_HALF, 25), vapor_fraction=0.4)
    t = data["temperature"].to("K").value
    assert temperature_at_vapor_fraction(BTX_HALF, ATM, 0.0) < t < temperature_at_vapor_fraction(BTX_HALF, ATM, 1.0)
    assert data["phase"] == "two-phase" and out.phase == "two-phase"
    # The outlet temperature is kept to 1e-4 K, which moves V/F by a few 1e-6.
    assert data["vapor_fraction"] == pytest.approx(0.4, abs=1e-5)
    assert out.vapor_fraction == pytest.approx(data["vapor_fraction"])
    assert data["vapor_molar_flow"].to("mol/s").value == pytest.approx(40.0, rel=1e-4)


def test_a_condenser_takes_a_vapour_to_a_given_vapour_fraction():
    data, out = heat(feed_stream(BTX_HALF, 150, phase="gas"), vapor_fraction=0.0)
    t_b = temperature_at_vapor_fraction(BTX_HALF, ATM, 0.0)
    assert data["temperature"].to("K").value == pytest.approx(t_b, abs=1e-4)
    # Cooled as a vapour to the bubble point and condensed there.
    expected = sum(50.0 * (sensible(cls, 423.15, t_b, "gas") - latent(cls, t_b)) for cls in BTX_HALF)
    assert data["duty_w"] == pytest.approx(expected, rel=1e-6)
    assert data["duty_w"] < 0 and out.phase == "liquid"


# ---------------------------------------------------------------------------
# Heater + FlashDrum = one FlashDrum with the same duty
# ---------------------------------------------------------------------------
def test_a_heater_and_a_drum_give_the_split_of_one_drum_with_the_same_duty():
    heater, mid = heat(feed_stream(BTX_HALF, 25), vapor_fraction=0.4)
    after, vapor, liquid = drum_after(mid)                       # drum T and P: the heater outlet's
    one, one_vapor, one_liquid = drum_after(feed_stream(BTX_HALF, 25), duty_w=heater["duty_w"])
    assert after["temperature"].to("K").value == pytest.approx(one["temperature"].to("K").value, abs=2e-4)
    assert after["vapor_fraction"] == pytest.approx(one["vapor_fraction"], abs=1e-5)
    assert after["vapor_fraction"] == pytest.approx(0.4, abs=1e-5)
    assert vapor.mass_flow().value == pytest.approx(one_vapor.mass_flow().value, rel=1e-5)
    assert liquid.mass_flow().value == pytest.approx(one_liquid.mass_flow().value, rel=1e-5)
    for name in ("Benzene", "Toluene"):
        assert after["vapor_composition"][name] == pytest.approx(one["vapor_composition"][name], abs=1e-5)
        assert after["liquid_composition"][name] == pytest.approx(one["liquid_composition"][name], abs=1e-5)
    # The drum after the heater needs no heat, and the two units together take
    # the duty of the one drum (one 1e-4 K step of Temperature is about 13 W here).
    assert abs(after["duty_w"]) < 1.0
    assert heater["duty_w"] + after["duty_w"] == pytest.approx(one["duty_w"], rel=2e-5)
    assert vapor.mass_flow().value + liquid.mass_flow().value == pytest.approx(feed_kg_s(BTX_HALF), rel=1e-9)


def test_a_heater_by_duty_and_a_drum_match_one_drum_with_that_duty():
    heater, mid = heat(feed_stream(BTX_HALF, 25), duty_w=2.0e6)
    after, _, _ = drum_after(mid)
    one, _, _ = drum_after(feed_stream(BTX_HALF, 25), duty_w=2.0e6)
    assert heater["temperature"].to("K").value == pytest.approx(one["temperature"].to("K").value, abs=1e-9)
    assert heater["vapor_fraction"] == pytest.approx(one["vapor_fraction"], abs=1e-12)
    assert after["vapor_fraction"] == pytest.approx(one["vapor_fraction"], abs=1e-9)
    assert abs(after["duty_w"]) < 1.0


# ---------------------------------------------------------------------------
# Water against IAPWS-95 (CoolProp)
# ---------------------------------------------------------------------------
def test_water_sensible_heat_matches_the_steam_tables():
    CP = pytest.importorskip("CoolProp.CoolProp")
    # 1 kg/s of liquid water at 1 atm, 20 C to 80 C. IAPWS-95: 251.05 kW; here 250.92 kW (0.05 % low).
    data, _ = heat(water_stream(20), temperature=Temperature(80, "C"))
    reference = CP.PropsSI("H", "T", 353.15, "P", ATM, "Water") - CP.PropsSI("H", "T", 293.15, "P", ATM, "Water")
    assert data["duty_w"] == pytest.approx(reference, rel=2e-3)


def test_water_boiling_matches_the_steam_tables():
    CP = pytest.importorskip("CoolProp.CoolProp")
    h_in = CP.PropsSI("H", "T", 293.15, "P", ATM, "Water")
    h_l = CP.PropsSI("H", "P", ATM, "Q", 0, "Water")
    h_v = CP.PropsSI("H", "P", ATM, "Q", 1, "Water")
    # 1 kg/s at 20 C and 1 atm, half vaporised. IAPWS-95: 1463.3 kW; here 1467.5 kW (0.29 % high).
    half, out = heat(water_stream(20), vapor_fraction=0.5)
    assert half["duty_w"] == pytest.approx(0.5 * (h_l + h_v) - h_in, rel=5e-3)
    assert half["phase"] == "two-phase" and out.vapor_fraction == pytest.approx(0.5)
    # The boiling point of the component's vapour-pressure correlation is 0.044 K above IAPWS-95's.
    assert half["temperature"].to("K").value == pytest.approx(CP.PropsSI("T", "P", ATM, "Q", 0, "Water"), abs=0.06)
    # All of it vaporised. IAPWS-95: 2591.5 kW; here 2599.8 kW (0.32 % high).
    full, _ = heat(water_stream(20), vapor_fraction=1.0)
    assert full["duty_w"] == pytest.approx(h_v - h_in, rel=5e-3)
    # The other way round: 1500 kW given. IAPWS-95 vaporises 51.63 % of it; here 51.44 %.
    by_duty, _ = heat(water_stream(20), duty_w=1.5e6)
    assert by_duty["vapor_fraction"] == pytest.approx((h_in + 1.5e6 - h_l) / (h_v - h_l), rel=5e-3)


def test_water_superheated_in_one_step_and_in_two():
    CP = pytest.importorskip("CoolProp.CoolProp")
    reference = CP.PropsSI("H", "T", 473.15, "P", ATM, "Water") - CP.PropsSI("H", "T", 293.15, "P", ATM, "Water")
    # 20 C liquid to 200 C steam at 1 atm. IAPWS-95: 2791.4 kW.
    # One Heater: 2708.5 kW, 3.0 % low. The energy balance vaporises at the
    # outlet temperature, and the heat of vaporisation at 200 C belongs to
    # steam at its 15.5 bar saturation pressure, which is not an ideal gas.
    one, _ = heat(water_stream(20), temperature=Temperature(200, "C"))
    assert one["duty_w"] == pytest.approx(reference, rel=0.035)
    # Two Heaters, vaporising at the boiling point and then superheating: 2791.1 kW, 0.01 % low.
    boil, saturated = heat(water_stream(20), vapor_fraction=1.0)
    superheat, out = heat(saturated, temperature=Temperature(200, "C"))
    assert boil["duty_w"] + superheat["duty_w"] == pytest.approx(reference, rel=2e-3)
    assert out.phase == "gas"


# ---------------------------------------------------------------------------
# A pure component at its boiling point
# ---------------------------------------------------------------------------
def test_a_pure_component_stays_at_its_boiling_point_while_it_boils():
    t_sat = temperature_at_vapor_fraction({Water: 1.0}, ATM, 0.0)
    to_liquid, _ = heat(water_stream(20), vapor_fraction=0.0)
    to_vapor, _ = heat(water_stream(20), vapor_fraction=1.0)
    # The latent part is the component's heat of vaporisation at the boiling point (1 kg/s).
    dhv = Water(temperature=Temperature(t_sat, "K")).enthalpy().to("J/kg").value
    assert to_vapor["duty_w"] - to_liquid["duty_w"] == pytest.approx(dhv, rel=1e-9)
    # A duty between the two leaves it at the boiling point; the share vaporised is linear in the duty.
    duty = to_liquid["duty_w"] + 0.3 * dhv
    data, out = heat(water_stream(20), duty_w=duty)
    assert data["temperature"].to("K").value == pytest.approx(t_sat, abs=1e-4)
    assert data["vapor_fraction"] == pytest.approx(0.3, abs=1e-12)
    assert out.phase == "two-phase" and out.vapor_fraction == pytest.approx(0.3, abs=1e-12)
    # Wet steam keeps its vapour fraction on the stream, so a second heater starts from it.
    # (1e-6: the stream holds the boiling point to the 1e-4 K a Temperature keeps.)
    more, out2 = heat(out, duty_w=0.2 * dhv)
    assert more["vapor_fraction"] == pytest.approx(0.5, abs=1e-6)
    assert more["temperature"].to("K").value == pytest.approx(t_sat, abs=1e-4)
    back, out3 = heat(out2, vapor_fraction=0.0)
    assert back["duty_w"] == pytest.approx(-0.5 * dhv, rel=1e-6)
    assert out3.phase == "liquid"


def test_a_pure_component_given_its_boiling_point_keeps_the_split_it_arrives_with():
    # K = 1 there, so the temperature does not fix the split (as in an isothermal FlashDrum).
    t_sat = Temperature(temperature_at_vapor_fraction({Water: 1.0}, ATM, 0.0), "K")
    liquid, _ = heat(water_stream(20), temperature=t_sat)
    steam, _ = heat(water_stream(150, phase="gas"), temperature=t_sat)
    assert (liquid["phase"], liquid["vapor_fraction"]) == ("liquid", 0.0)
    assert (steam["phase"], steam["vapor_fraction"]) == ("gas", 1.0)
    _, wet = heat(water_stream(20), vapor_fraction=0.3)
    same, out = heat(wet, temperature=t_sat)
    assert same["vapor_fraction"] == pytest.approx(0.3, abs=1e-12)
    assert abs(same["duty_w"]) < 1e-6
    assert out.phase == "two-phase"


# ---------------------------------------------------------------------------
# Pressure
# ---------------------------------------------------------------------------
def test_the_outlet_pressure_defaults_to_the_inlet_pressure():
    data, out = heat(feed_stream(BTX_HALF, 25, p_atm=2.0), temperature=Temperature(60, "C"))
    assert out.pressure.to("Pa").value == pytest.approx(2 * ATM)
    assert data["pressure_drop"].to("Pa").value == pytest.approx(0.0, abs=1e-9)
    assert data["inlet_pressure"].to("Pa").value == pytest.approx(2 * ATM)


def test_pressure_drop_and_outlet_pressure_give_the_same_outlet():
    by_drop, out = heat(feed_stream(BTX_HALF, 25, p_atm=2.0), vapor_fraction=0.4,
                        pressure_drop=Pressure(ATM, "Pa"))
    by_pressure, _ = heat(feed_stream(BTX_HALF, 25, p_atm=2.0), vapor_fraction=0.4, pressure=Pressure(1, "atm"))
    at_one_atm, _ = heat(feed_stream(BTX_HALF, 25, p_atm=1.0), vapor_fraction=0.4)
    assert out.pressure.to("Pa").value == pytest.approx(ATM)
    assert by_drop["pressure_drop"].to("Pa").value == pytest.approx(ATM)
    assert by_drop["temperature"].to("K").value == pytest.approx(by_pressure["temperature"].to("K").value, abs=1e-9)
    # Enthalpies do not depend on pressure in the model: only the outlet pressure matters.
    assert by_drop["temperature"].to("K").value == pytest.approx(at_one_atm["temperature"].to("K").value, abs=1e-9)
    assert by_drop["duty_w"] == pytest.approx(at_one_atm["duty_w"], rel=1e-12)


def test_a_pressure_drop_moves_the_boiling_range_not_the_sensible_heat():
    plain, _ = heat(feed_stream(BTX_HALF, 25, p_atm=2.0), temperature=Temperature(60, "C"))
    with_drop, _ = heat(feed_stream(BTX_HALF, 25, p_atm=2.0), temperature=Temperature(60, "C"),
                        pressure_drop=Pressure(0.5, "atm"))
    assert with_drop["duty_w"] == pytest.approx(plain["duty_w"], rel=1e-12)
    # At a lower pressure the same vapour fraction is reached at a lower temperature.
    high, _ = heat(feed_stream(BTX_HALF, 25, p_atm=2.0), vapor_fraction=0.4)
    low, _ = heat(feed_stream(BTX_HALF, 25, p_atm=2.0), vapor_fraction=0.4, pressure_drop=Pressure(1, "atm"))
    assert low["temperature"].to("K").value < high["temperature"].to("K").value


# ---------------------------------------------------------------------------
# Balances and streams
# ---------------------------------------------------------------------------
def test_mass_and_species_are_kept():
    _, out = heat(feed_stream(BTX_HALF, 25), vapor_fraction=0.4)
    assert out.mass_flow().value == pytest.approx(feed_kg_s(BTX_HALF), rel=1e-12)
    assert out.molar_flow().to("mol/s").value == pytest.approx(100.0, rel=1e-12)
    assert out.components["Benzene"] == pytest.approx(0.5, abs=1e-12)
    assert out.components["Toluene"] == pytest.approx(0.5, abs=1e-12)


def test_a_gas_above_its_critical_temperature_is_heated_as_a_gas():
    data, out = heat(feed_stream({Methane: 1.0}, 25, p_atm=10.0, phase="gas"), temperature=Temperature(200, "C"))
    assert data["duty_w"] == pytest.approx(100.0 * sensible(Methane, 298.15, 473.15, "gas"), rel=1e-6)
    assert out.phase == "gas" and data["k_values"]["Methane"] == math.inf


def test_a_stream_with_no_flow_gets_its_outlet_state_and_no_duty():
    data, out = heat(feed_stream(BTX_HALF, 25, mol_s=0.0), temperature=Temperature(60, "C"))
    assert data["duty_w"] == 0.0
    assert out.mass_flow().value == 0.0
    assert out.temperature.to("K").value == pytest.approx(333.15, abs=1e-4)
    assert out.phase == "liquid"
    with pytest.raises(ValueError, match="has no flow"):
        heat(feed_stream(BTX_HALF, 25, mol_s=0.0), duty_w=1000.0)


# ---------------------------------------------------------------------------
# In a flowsheet
# ---------------------------------------------------------------------------
def test_heater_in_a_flowsheet():
    feed = feed_stream(BTX_HALF, 25)
    hot, vapor, liquid = MaterialStream("hot"), MaterialStream("vapor"), MaterialStream("liquid")
    heater = equipment.Heater("E-101", temperature=Temperature(95, "C"))
    drum = FlashDrum("V-101")
    fs = Flowsheet("Preheat and flash")
    fs.connect(feed, heater, "in")
    fs.connect(hot, heater, "out", drum, "in")
    drum.connect_outlet("vapor", vapor)
    drum.connect_outlet("liquid", liquid)
    fs.run()
    # The docs' first example: one drum at 95 C takes 2426.9 kW and vaporises 42.38 %.
    assert heater.data["duty_w"] == pytest.approx(2426.9e3, rel=1e-4)
    assert drum.data["vapor_fraction"] == pytest.approx(0.4238, abs=1e-4)
    assert abs(drum.data["duty_w"]) < 1.0
    rows = {row["stream"]: row for row in fs.stream_table()}
    assert rows["hot"]["phase"] == "two-phase"
    assert rows["hot"]["from"] == "E-101:out" and rows["hot"]["to"] == "V-101:in"


def test_heater_in_a_recycle_loop():
    # The docs' recycle example (mixer, drum at 95 C, half the liquid recycled)
    # with the heating moved out of the drum into a Heater in front of it.
    def loop(with_heater):
        feed = feed_stream(BTX_HALF, 25)
        s = {k: MaterialStream(k) for k in ("mixed", "hot", "vapor", "liquid", "product", "recycle")}
        mixer = Mixer("M-101")
        split = Splitter("S-101", {"product": 0.5, "recycle": 0.5})
        fs = Flowsheet("loop")
        fs.connect(feed, mixer, "in1")
        if with_heater:
            heater = equipment.Heater("E-101", temperature=Temperature(95, "C"))
            drum = FlashDrum("V-101")
            fs.connect(s["mixed"], mixer, "out", heater, "in")
            fs.connect(s["hot"], heater, "out", drum, "in")
        else:
            heater = None
            drum = FlashDrum("V-101", temperature=Temperature(95, "C"))
            fs.connect(s["mixed"], mixer, "out", drum, "in")
        fs.connect(s["liquid"], drum, "liquid", split, "in")
        fs.connect(s["recycle"], split, "recycle", mixer, "in2")
        drum.connect_outlet("vapor", s["vapor"])
        split.connect_outlet("product", s["product"])
        report = fs.run(tolerance=1e-9)
        return report, heater, drum, s

    report, heater, drum, s = loop(with_heater=True)
    reference, _, reference_drum, r = loop(with_heater=False)
    assert report["converged"] and reference["converged"]
    assert report["loops"][0]["units"] == ["M-101", "E-101", "V-101", "S-101"]
    assert heater.data["duty_w"] == pytest.approx(reference_drum.data["duty_w"], rel=1e-6)
    assert abs(drum.data["duty_w"]) < 1.0
    assert s["vapor"].molar_flow().to("mol/s").value == pytest.approx(r["vapor"].molar_flow().to("mol/s").value,
                                                                     rel=1e-6)
    assert s["vapor"].molar_flow().to("mol/s").value == pytest.approx(42.378, abs=1e-3)
    assert s["vapor"].mass_flow().value + s["product"].mass_flow().value == pytest.approx(feed_kg_s(BTX_HALF),
                                                                                         rel=1e-6)


def test_heater_docs_example_output():
    # docs/user-guide/equipment/flowsheet_units.md, "Heater": the example and the numbers quoted with it.
    import contextlib
    import io
    import pathlib
    import re

    page = pathlib.Path(__file__).resolve().parents[1] / "docs/user-guide/equipment/flowsheet_units.md"
    section = page.read_text(encoding="utf-8").split("\n## Heater\n", 1)[1].split("\n## Recycle loops\n", 1)[0]
    code = re.search(r"```python\n(.*?)```", section, re.S).group(1)
    shown = re.search(r"```\n(Flowsheet: .*?)```", section, re.S).group(1)
    out = io.StringIO()
    scope = {}
    with contextlib.redirect_stdout(out):
        exec(compile(code, str(page), "exec"), scope)
    assert out.getvalue() == shown
    heater, drum, condenser = scope["heater"], scope["drum"], scope["condenser"]
    assert heater.data["temperature"].to("K").value - 273.15 == pytest.approx(94.83, abs=0.005)
    assert heater.data["vapor_fraction"] == pytest.approx(0.4000, abs=5e-5)
    assert heater.data["duty_w"] == pytest.approx(2348.6e3, abs=50.0)
    assert condenser.data["temperature"].to("K").value - 273.15 == pytest.approx(88.49, abs=0.005)
    assert condenser.data["duty_w"] == pytest.approx(-1305.1e3, abs=50.0)
    assert (condenser.data["phase"], condenser.data["vapor_fraction"]) == ("liquid", 0.0)
    assert drum.data["duty_w"] == pytest.approx(0.0, abs=1.0)
    # The other specifications quoted for the same feed.
    for kwargs, kw, t_c in ((dict(temperature=Temperature(60, "C")), 528.4, 60.0),
                            (dict(duty_w=1.0e6), 1000.0, 89.56), (dict(duty_w=-2.0e5), -200.0, 11.20)):
        data, out_stream = heat(feed_stream(BTX_HALF, 25), **kwargs)
        assert data["duty_w"] / 1000.0 == pytest.approx(kw, abs=0.05)
        assert data["temperature"].to("K").value - 273.15 == pytest.approx(t_c, abs=0.005)
        assert out_stream.phase == "liquid"


# ---------------------------------------------------------------------------
# Arguments
# ---------------------------------------------------------------------------
def test_exactly_one_specification_is_needed():
    with pytest.raises(ValueError, match="exactly one of temperature, duty_w and vapor_fraction"):
        equipment.Heater("E-1")
    with pytest.raises(ValueError, match="exactly one"):
        equipment.Heater("E-1", temperature=Temperature(80, "C"), duty_w=1.0e5)
    with pytest.raises(ValueError, match="exactly one"):
        equipment.Heater("E-1", duty_w=0.0, vapor_fraction=0.0)
    with pytest.raises(ValueError, match="exactly one"):
        equipment.Heater("E-1", temperature=Temperature(80, "C"), duty_w=1.0e5, vapor_fraction=0.5)


@pytest.mark.parametrize("fraction", [-0.1, 1.1, math.nan, math.inf, True, "0.5"])
def test_the_vapour_fraction_must_be_between_0_and_1(fraction):
    with pytest.raises(ValueError, match="vapor_fraction must be a number between 0 and 1"):
        equipment.Heater("E-1", vapor_fraction=fraction)


@pytest.mark.parametrize("duty", [math.nan, math.inf, True, "5000"])
def test_the_duty_must_be_a_finite_number(duty):
    with pytest.raises(ValueError, match="duty_w must be a finite number of watts"):
        equipment.Heater("E-1", duty_w=duty)


def test_types_are_checked():
    with pytest.raises(TypeError, match="temperature must be a Temperature"):
        equipment.Heater("E-1", temperature=353.15)
    with pytest.raises(TypeError, match="pressure must be a Pressure"):
        equipment.Heater("E-1", duty_w=0.0, pressure=101325.0)
    with pytest.raises(TypeError, match="pressure_drop must be a Pressure"):
        equipment.Heater("E-1", duty_w=0.0, pressure_drop=5000.0)


def test_outlet_pressure_and_pressure_drop_together_are_refused():
    with pytest.raises(ValueError, match="not both"):
        equipment.Heater("E-1", duty_w=0.0, pressure=Pressure(1, "atm"), pressure_drop=Pressure(0.1, "bar"))


def test_a_drop_larger_than_the_inlet_pressure_is_refused():
    with pytest.raises(ValueError, match="must be positive"):
        heat(feed_stream(BTX_HALF, 25), temperature=Temperature(60, "C"), pressure_drop=Pressure(2, "atm"))
    with pytest.raises(ValueError, match="must be positive"):
        heat(feed_stream(BTX_HALF, 25), temperature=Temperature(60, "C"), pressure=Pressure(0, "Pa"))


def test_a_heater_cannot_raise_the_pressure():
    with pytest.raises(ValueError, match="cannot raise the pressure"):
        heat(feed_stream(BTX_HALF, 25), temperature=Temperature(60, "C"), pressure=Pressure(2, "atm"))


def test_a_vapour_fraction_above_the_critical_pressure_is_refused():
    # Water at 300 atm is above its critical pressure (220.6 bar): no boiling point.
    with pytest.raises(ValueError, match="cannot have a vapour fraction of 0.5"):
        heat(feed_stream({Water: 1.0}, 25, p_atm=300.0), vapor_fraction=0.5)
    with pytest.raises(ValueError, match="cannot have a vapour fraction of 0"):
        heat(feed_stream({Water: 1.0}, 25, p_atm=300.0), vapor_fraction=0.0)
    with pytest.raises(ValueError, match="cannot have a vapour fraction of 0.5"):
        heat(feed_stream(BTX_HALF, 25, p_atm=100.0), vapor_fraction=0.5)


def test_a_liquid_cannot_be_taken_past_its_critical_temperature_in_one_step():
    # Benzene's critical temperature is 562.1 K; the balance would vaporise it at 573.15 K.
    with pytest.raises(ValueError, match="critical temperature"):
        heat(feed_stream({Benzene: 1.0}, 25), temperature=Temperature(300, "C"))
    # In two steps it works: vaporise, then superheat the vapour.
    _, saturated = heat(feed_stream({Benzene: 1.0}, 25), vapor_fraction=1.0)
    data, out = heat(saturated, temperature=Temperature(300, "C"))
    assert out.phase == "gas" and data["duty_w"] > 0


def test_unconnected_ports_and_bad_streams_are_refused():
    heater = equipment.Heater("E-1", duty_w=0.0)
    with pytest.raises(ValueError, match="inlet port 'in' is not connected"):
        heater.simulate()
    heater.connect_inlet("in", feed_stream(BTX_HALF, 25))
    with pytest.raises(ValueError, match="outlet port 'out' is not connected"):
        heater.simulate()
    with pytest.raises(ValueError, match="has no component"):
        heat(MaterialStream("bare", temperature=Temperature(25, "C"), pressure=Pressure(1, "atm"),
                            mass_flow=MassFlowRate(1, "kg/s")), duty_w=0.0)
