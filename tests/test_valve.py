"""Valve: adiabatic pressure letdown, flashed when the outlet crosses its bubble point.

Perry's 8th ed., p. 13-16 ("Adiabatic Flash") writes the energy balance of
Eq. (13-17) around a valve and the flash drum after it combined. So a valve
followed by a drum that adds no heat must give the same split as one
adiabatic FlashDrum at the lower pressure, and the drum must need no duty.
Water is checked against IAPWS-95 (CoolProp).
"""

import pytest

from processpi.components import Benzene, Mixture, Toluene, Water
from processpi.equipment import FlashDrum, Valve
from processpi.equipment.flash import temperature_at_vapor_fraction
from processpi.equipment.mixing import _write_state
from processpi.integration.flowsheet import Flowsheet
from processpi.streams import MaterialStream
from processpi.units import MolarFlowRate, Pressure, Temperature

ATM = 101325.0
BTX_HALF = {Benzene: 0.5, Toluene: 0.5}


def feed_stream(composition, t_c, p_atm, mol_s=100.0, phase="liquid"):
    t, p = Temperature(t_c, "C"), Pressure(p_atm, "atm")
    if len(composition) == 1:
        (cls,) = composition
        component = cls(temperature=t, pressure=p, phase=phase)
    else:
        component = Mixture(composition, temperature=t, pressure=p, phase=phase)
    return MaterialStream("feed", component=component, temperature=t, pressure=p,
                          molar_flow=MolarFlowRate(mol_s, "mol/s"), phase=phase)


def let_down(feed, **kwargs):
    valve = Valve("PV-1", **kwargs)
    out = MaterialStream("out")
    valve.connect_inlet("in", feed)
    valve.connect_outlet("out", out)
    return valve, out, valve.simulate()


def drum_after(stream, **kwargs):
    drum = FlashDrum("D-1", **kwargs)
    vapor, liquid = MaterialStream("V"), MaterialStream("L")
    drum.connect_inlet("in", stream)
    drum.connect_outlet("vapor", vapor)
    drum.connect_outlet("liquid", liquid)
    return drum.simulate(), vapor, liquid


def feed_kg_s(composition, mol_s=100.0):
    return sum(mol_s * x * float(cls.molecular_weight) for cls, x in composition.items()) / 1000.0


# --- valve + drum = adiabatic flash -----------------------------------------

def test_hot_liquid_let_down_flashes_like_an_adiabatic_drum():
    _, out, data = let_down(feed_stream(BTX_HALF, 125, 3.0), pressure=Pressure(1, "atm"))
    adiabatic, _, _ = drum_after(feed_stream(BTX_HALF, 125, 3.0), pressure=Pressure(1, "atm"), adiabatic=True)
    assert data["phase"] == "two-phase"
    assert out.phase == "two-phase"
    assert data["temperature"].to("K").value == pytest.approx(adiabatic["temperature"].to("K").value, abs=1e-9)
    assert data["vapor_fraction"] == pytest.approx(adiabatic["vapor_fraction"], abs=1e-12)
    assert out.vapor_fraction == pytest.approx(data["vapor_fraction"])
    assert data["temperature"].to("K").value < 125 + 273.15


def test_drum_after_the_valve_needs_no_heat_and_keeps_the_split():
    _, out, data = let_down(feed_stream(BTX_HALF, 125, 3.0), pressure=Pressure(1, "atm"))
    drum, vapor, liquid = drum_after(out)               # drum T and P: the stream's
    assert drum["vapor_fraction"] == pytest.approx(data["vapor_fraction"], abs=1e-9)
    assert abs(drum["duty_w"]) < 1.0
    assert vapor.mass_flow().value + liquid.mass_flow().value == pytest.approx(feed_kg_s(BTX_HALF), rel=1e-9)


def test_pressure_drop_spec_gives_the_same_outlet():
    by_pressure = let_down(feed_stream(BTX_HALF, 125, 3.0), pressure=Pressure(1, "atm"))[2]
    by_drop = let_down(feed_stream(BTX_HALF, 125, 3.0), pressure_drop=Pressure(2 * ATM, "Pa"))[2]
    assert by_drop["pressure"].to("Pa").value == pytest.approx(ATM)
    assert by_drop["pressure_drop"].to("Pa").value == pytest.approx(2 * ATM)
    assert by_drop["vapor_fraction"] == pytest.approx(by_pressure["vapor_fraction"], abs=1e-12)


# --- pure water -------------------------------------------------------------

def test_hot_water_let_down_matches_the_steam_tables():
    CP = pytest.importorskip("CoolProp.CoolProp")
    _, out, data = let_down(feed_stream({Water: 1.0}, 150, 5.0), pressure=Pressure(1, "atm"))
    # IAPWS-95: (h_f(150 C) - h_f(1 atm)) / h_fg(1 atm) = 0.09445.
    h_feed = CP.PropsSI("H", "T", 423.15, "Q", 0, "Water")
    h_l = CP.PropsSI("H", "P", ATM, "Q", 0, "Water")
    h_v = CP.PropsSI("H", "P", ATM, "Q", 1, "Water")
    assert data["vapor_fraction"] == pytest.approx((h_feed - h_l) / (h_v - h_l), rel=0.01)
    assert data["phase"] == "two-phase"
    assert out.density is None and out.specific_heat is None


def test_drum_after_a_pure_water_valve_keeps_the_valves_split():
    # K = 1 at the boiling point, so the drum (at the stream's own T and P)
    # cannot tell the split from the temperature: it keeps the valve's.
    _, out, data = let_down(feed_stream({Water: 1.0}, 150, 5.0), pressure=Pressure(1, "atm"))
    drum, vapor, liquid = drum_after(out)
    assert drum["vapor_fraction"] == pytest.approx(data["vapor_fraction"], abs=1e-12)
    assert abs(drum["duty_w"]) < 1.0
    assert vapor.mass_flow().value == pytest.approx(data["vapor_fraction"] * feed_kg_s({Water: 1.0}), rel=1e-9)


def test_saturated_water_liquid_in_an_isothermal_drum_at_its_boiling_point_stays_liquid():
    t_sat = temperature_at_vapor_fraction({Water: 1.0}, ATM, 0.0)
    feed = feed_stream({Water: 1.0}, t_sat - 273.15, 1.0)
    drum, vapor, _ = drum_after(feed)
    assert drum["vapor_fraction"] == 0.0
    assert abs(drum["duty_w"]) < 1.0


# --- single phase -----------------------------------------------------------

def test_subcooled_liquid_stays_liquid_at_its_temperature():
    _, out, data = let_down(feed_stream(BTX_HALF, 25, 3.0), pressure=Pressure(1, "atm"))
    assert data["phase"] == "liquid" and out.phase == "liquid"
    assert data["temperature"].to("K").value == pytest.approx(298.15, abs=1e-4)
    assert data["vapor_fraction"] == 0.0 and out.vapor_fraction == 0.0
    assert out.pressure.to("Pa").value == pytest.approx(ATM)


def test_gas_keeps_its_temperature_no_joule_thomson():
    _, out, data = let_down(feed_stream(BTX_HALF, 150, 1.0, phase="gas"), pressure=Pressure(0.5, "atm"))
    assert data["phase"] == "gas" and out.phase == "gas"
    assert data["temperature"].to("K").value == pytest.approx(423.15, abs=1e-4)
    assert data["vapor_fraction"] == 1.0


def test_zero_pressure_drop_changes_nothing():
    _, out, data = let_down(feed_stream(BTX_HALF, 25, 1.0), pressure_drop=Pressure(0, "Pa"))
    assert data["temperature"].to("K").value == pytest.approx(298.15, abs=1e-4)
    assert data["phase"] == "liquid"


# --- balances and streams ---------------------------------------------------

def test_mass_and_species_are_kept():
    feed = feed_stream(BTX_HALF, 125, 3.0)
    _, out, _ = let_down(feed, pressure=Pressure(1, "atm"))
    assert out.mass_flow().value == pytest.approx(feed_kg_s(BTX_HALF), rel=1e-12)
    assert out.molar_flow().to("mol/s").value == pytest.approx(100.0, rel=1e-12)
    assert out.components["Benzene"] == pytest.approx(0.5, abs=1e-12)


def test_rewriting_a_stream_clears_its_vapour_fraction():
    _, out, _ = let_down(feed_stream({Water: 1.0}, 150, 5.0), pressure=Pressure(1, "atm"))
    assert out.vapor_fraction > 0
    t, p = Temperature(25, "C"), Pressure(1, "atm")
    _write_state(out, Water(temperature=t, pressure=p, phase="liquid"), t, p, "liquid", 1.0)
    assert out.vapor_fraction is None


def test_valve_in_a_flowsheet():
    feed = feed_stream(BTX_HALF, 125, 3.0)
    mid, vapor, liquid = MaterialStream("letdown"), MaterialStream("vapor"), MaterialStream("liquid")
    valve = Valve("PV-101", pressure=Pressure(1, "atm"))
    drum = FlashDrum("V-101")
    fs = Flowsheet("Letdown")
    fs.connect(feed, valve, "in")
    fs.connect(mid, valve, "out", drum, "in")
    drum.connect_outlet("vapor", vapor)
    drum.connect_outlet("liquid", liquid)
    fs.run()
    assert drum.data["vapor_fraction"] == pytest.approx(valve.data["vapor_fraction"], abs=1e-9)
    assert vapor.mass_flow().value + liquid.mass_flow().value == pytest.approx(feed_kg_s(BTX_HALF), rel=1e-9)


# --- arguments --------------------------------------------------------------

def test_one_pressure_spec_is_needed():
    with pytest.raises(ValueError, match="one of them"):
        Valve("PV-1")
    with pytest.raises(ValueError, match="one of them"):
        Valve("PV-1", pressure=Pressure(1, "atm"), pressure_drop=Pressure(1, "bar"))


def test_pressure_must_be_a_pressure():
    with pytest.raises(TypeError, match="pressure must be a Pressure"):
        Valve("PV-1", pressure=101325.0)


def test_a_valve_cannot_raise_the_pressure():
    with pytest.raises(ValueError, match="cannot raise the pressure"):
        let_down(feed_stream(BTX_HALF, 25, 1.0), pressure=Pressure(2, "atm"))


def test_a_drop_larger_than_the_inlet_pressure_is_refused():
    with pytest.raises(ValueError, match="must be positive"):
        let_down(feed_stream(BTX_HALF, 25, 1.0), pressure_drop=Pressure(2, "atm"))
