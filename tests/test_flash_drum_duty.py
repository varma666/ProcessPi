"""FlashDrum with a duty (adiabatic when zero) instead of a temperature.

Perry's 8th ed., p. 13-16, "Adiabatic Flash": with P2 and the feed known,
T2, V, L, y and x follow from Eqs. (13-12) to (13-14) and the energy balance
H_F F = H_V V + H_L L, Eq. (13-17). The checks: the duty mode inverts the
isothermal mode, the energy balance closes when integrated independently
here (fine trapezoid, not the module's Simpson rule), and a pure-water flash
matches the IAPWS-95 steam tables (CoolProp) to the accuracy of the
component data.
"""

import math

import pytest

from processpi.components import Benzene, Mixture, Toluene, Water
from processpi.equipment import FlashDrum
from processpi.equipment.flash import temperature_at_vapor_fraction
from processpi.integration.flowsheet import Flowsheet
from processpi.streams import MaterialStream
from processpi.units import HeatFlow, MolarFlowRate, Pressure, Temperature

ATM = 101325.0
BTX_HALF = {Benzene: 0.5, Toluene: 0.5}


def feed_stream(composition, t_c, p_atm=1.0, mol_s=100.0, phase="liquid"):
    t, p = Temperature(t_c, "C"), Pressure(p_atm, "atm")
    if len(composition) == 1:
        (cls,) = composition
        component = cls(temperature=t, pressure=p, phase=phase)
    else:
        component = Mixture(composition, temperature=t, pressure=p, phase=phase)
    return MaterialStream("feed", component=component, temperature=t, pressure=p,
                          molar_flow=MolarFlowRate(mol_s, "mol/s"), phase=phase)


def flash(feed, **kwargs):
    drum = FlashDrum("D1", **kwargs)
    vapor, liquid = MaterialStream("V"), MaterialStream("L")
    drum.connect_inlet("in", feed)
    drum.connect_outlet("vapor", vapor)
    drum.connect_outlet("liquid", liquid)
    return drum, vapor, liquid


def t_k(data):
    return data["temperature"].to("K").value


def molar_cp(cls, t, phase):
    c = cls(temperature=Temperature(t, "K"), pressure=Pressure(ATM, "Pa"), phase=phase)
    return c.specific_heat().to("J/kgK").value * float(cls.molecular_weight) / 1000.0


def molar_latent(cls, t):
    return cls(temperature=Temperature(t, "K")).enthalpy().to("J/kg").value * float(cls.molecular_weight) / 1000.0


def trapezoid_heat(cls, t1, t2, phase, intervals=400):
    h = (t2 - t1) / intervals
    total = 0.5 * (molar_cp(cls, t1, phase) + molar_cp(cls, t2, phase))
    total += sum(molar_cp(cls, t1 + j * h, phase) for j in range(1, intervals))
    return total * h


def liquid_feed_heat_balance(composition, mol_s, t_feed, data):
    """Heat added, W, for an all-liquid feed: liquid cp to T, then latent heat at T."""
    t = t_k(data)
    vapor_mol = data["vapor_molar_flow"].to("mol/s").value
    y = {Benzene: data["vapor_composition"].get("Benzene", 0.0),
         Toluene: data["vapor_composition"].get("Toluene", 0.0)}
    duty = 0.0
    for cls, z in composition.items():
        duty += mol_s * z * trapezoid_heat(cls, t_feed, t, "liquid")
        duty += vapor_mol * y[cls] * molar_latent(cls, t)
    return duty


# --- the duty mode inverts the isothermal mode -----------------------------

def test_duty_of_an_isothermal_flash_gives_back_its_temperature():
    drum, *_ = flash(feed_stream(BTX_HALF, 25), temperature=Temperature(95, "C"))
    iso = drum.simulate()
    drum2, vapor, liquid = flash(feed_stream(BTX_HALF, 25), duty_w=iso["duty_w"])
    back = drum2.simulate()
    assert t_k(back) == pytest.approx(368.15, abs=1e-3)
    assert back["vapor_fraction"] == pytest.approx(iso["vapor_fraction"], abs=1e-5)
    assert back["duty_w"] == pytest.approx(iso["duty_w"], rel=1e-5)
    assert vapor.components["Benzene"] == pytest.approx(iso["vapor_composition"]["Benzene"], abs=1e-5)


def test_heatflow_duty_is_accepted():
    drum, *_ = flash(feed_stream(BTX_HALF, 25), duty_w=HeatFlow(2426.9, "kW"))
    data = drum.simulate()
    assert drum.duty_w == pytest.approx(2426.9e3)
    assert t_k(data) == pytest.approx(368.15, abs=0.01)


# --- adiabatic letdown ------------------------------------------------------

@pytest.fixture(scope="module")
def letdown():
    """50/50 benzene/toluene liquid at 125 C and 3 atm, let down to 1 atm."""
    drum, vapor, liquid = flash(feed_stream(BTX_HALF, 125, p_atm=3.0),
                                pressure=Pressure(1, "atm"), adiabatic=True)
    return drum.simulate()


def test_letdown_flashes_part_of_the_feed_between_bubble_and_dew(letdown):
    bubble = temperature_at_vapor_fraction(BTX_HALF, ATM, 0.0)
    dew = temperature_at_vapor_fraction(BTX_HALF, ATM, 1.0)
    assert bubble < t_k(letdown) < dew
    assert 0.0 < letdown["vapor_fraction"] < 1.0
    assert t_k(letdown) < 125 + 273.15            # the flash cools the stream


def test_letdown_duty_is_zero(letdown):
    # Temperature keeps 1e-4 K and dH/dT here is ~5e5 W/K: one step is ~50 W.
    assert abs(letdown["duty_w"]) < 50.0
    latent = letdown["vapor_molar_flow"].to("mol/s").value * 3.2e4
    assert abs(letdown["duty_w"]) < 1e-4 * latent


def test_letdown_energy_balance_closes_by_independent_integration(letdown):
    duty = liquid_feed_heat_balance(BTX_HALF, 100.0, 125 + 273.15, letdown)
    latent = letdown["vapor_molar_flow"].to("mol/s").value * molar_latent(Benzene, t_k(letdown))
    assert abs(duty) < 1e-4 * latent


def test_isothermal_flash_at_the_adiabatic_temperature_needs_no_heat(letdown):
    drum, *_ = flash(feed_stream(BTX_HALF, 125, p_atm=3.0), pressure=Pressure(1, "atm"),
                     temperature=letdown["temperature"])
    iso = drum.simulate()
    assert iso["vapor_fraction"] == pytest.approx(letdown["vapor_fraction"], abs=1e-6)
    assert abs(iso["duty_w"]) < 50.0


# --- single phase stays put -------------------------------------------------

def test_subcooled_liquid_without_pressure_drop_keeps_its_temperature():
    drum, vapor, liquid = flash(feed_stream(BTX_HALF, 25), adiabatic=True)
    data = drum.simulate()
    assert t_k(data) == pytest.approx(298.15, abs=1e-4)
    assert data["vapor_fraction"] == 0.0
    assert data["vapor_flow"].value == 0.0


def test_superheated_vapour_without_pressure_drop_keeps_its_temperature():
    drum, *_ = flash(feed_stream(BTX_HALF, 150, phase="gas"), adiabatic=True)
    data = drum.simulate()
    assert t_k(data) == pytest.approx(423.15, abs=1e-4)
    assert data["vapor_fraction"] == pytest.approx(1.0)


def test_heat_removed_from_a_vapour_condenses_part_of_it():
    drum, *_ = flash(feed_stream(BTX_HALF, 120, phase="gas"), duty_w=-1.0e6)
    data = drum.simulate()
    assert 0.0 < data["vapor_fraction"] < 1.0
    assert data["duty_w"] == pytest.approx(-1.0e6, rel=1e-4)
    assert t_k(data) < temperature_at_vapor_fraction(BTX_HALF, ATM, 1.0)


# --- pure component ---------------------------------------------------------

def test_hot_water_letdown_matches_the_steam_tables():
    CP = pytest.importorskip("CoolProp.CoolProp")
    drum, *_ = flash(feed_stream({Water: 1.0}, 150, p_atm=5.0), pressure=Pressure(1, "atm"), adiabatic=True)
    data = drum.simulate()
    # IAPWS-95: x = (h_f(150 C) - h_f(1 atm)) / h_fg(1 atm) = 0.09445.
    h_feed = CP.PropsSI("H", "T", 423.15, "Q", 0, "Water")
    h_l = CP.PropsSI("H", "P", ATM, "Q", 0, "Water")
    h_v = CP.PropsSI("H", "P", ATM, "Q", 1, "Water")
    expected = (h_feed - h_l) / (h_v - h_l)
    assert data["vapor_fraction"] == pytest.approx(expected, rel=0.01)
    assert t_k(data) == pytest.approx(CP.PropsSI("T", "P", ATM, "Q", 0, "Water"), abs=0.2)
    assert abs(data["duty_w"]) < 1e-6 * 100.0 * 4.0e4


def test_pure_water_boils_at_its_boiling_point_with_the_share_the_duty_pays_for():
    t_sat = temperature_at_vapor_fraction({Water: 1.0}, ATM, 0.0)
    to_boil = 100.0 * trapezoid_heat(Water, 298.15, t_sat, "liquid")
    half = 0.5 * 100.0 * molar_latent(Water, t_sat)
    drum, vapor, liquid = flash(feed_stream({Water: 1.0}, 25), duty_w=to_boil + half)
    data = drum.simulate()
    assert t_k(data) == pytest.approx(t_sat, abs=1e-4)
    assert data["vapor_fraction"] == pytest.approx(0.5, abs=1e-5)
    assert vapor.mass_flow().value == pytest.approx(liquid.mass_flow().value, rel=1e-4)


def test_pure_water_heated_past_its_dew_point_is_superheated():
    t_sat = temperature_at_vapor_fraction({Water: 1.0}, ATM, 0.0)
    all_vapour = 100.0 * (trapezoid_heat(Water, 298.15, t_sat, "liquid") + molar_latent(Water, t_sat))
    drum, *_ = flash(feed_stream({Water: 1.0}, 25), duty_w=1.02 * all_vapour)
    data = drum.simulate()
    assert data["vapor_fraction"] == pytest.approx(1.0)
    assert t_k(data) > t_sat + 1.0


# --- arguments --------------------------------------------------------------

def test_temperature_and_duty_together_are_refused():
    with pytest.raises(ValueError, match="temperature or its duty"):
        FlashDrum("D1", temperature=Temperature(95, "C"), duty_w=0.0)
    with pytest.raises(ValueError, match="temperature or its duty"):
        FlashDrum("D1", temperature=Temperature(95, "C"), adiabatic=True)


def test_adiabatic_with_a_nonzero_duty_is_refused():
    with pytest.raises(ValueError, match="adiabatic=True"):
        FlashDrum("D1", adiabatic=True, duty_w=1000.0)
    assert FlashDrum("D1", adiabatic=True, duty_w=0.0).duty_w == 0.0


@pytest.mark.parametrize("bad", [math.nan, math.inf, "100", True])
def test_duty_must_be_a_finite_number(bad):
    with pytest.raises(ValueError, match="duty_w"):
        FlashDrum("D1", duty_w=bad)


def test_isothermal_drum_keeps_no_duty_spec():
    drum, *_ = flash(feed_stream(BTX_HALF, 25), temperature=Temperature(95, "C"))
    assert drum.duty_w is None
    assert t_k(drum.simulate()) == pytest.approx(368.15, abs=1e-4)


# --- in a flowsheet ---------------------------------------------------------

def test_adiabatic_drum_in_a_flowsheet():
    feed = feed_stream(BTX_HALF, 125, p_atm=3.0)
    vapor, liquid = MaterialStream("vapor"), MaterialStream("liquid")
    drum = FlashDrum("V-101", pressure=Pressure(1, "atm"), adiabatic=True)
    fs = Flowsheet("Letdown")
    fs.connect(feed, drum, "in")
    drum.connect_outlet("vapor", vapor)
    drum.connect_outlet("liquid", liquid)
    fs.run()
    assert 0.0 < drum.data["vapor_fraction"] < 1.0
    total = vapor.mass_flow().value + liquid.mass_flow().value
    feed_kg_s = 100.0 * float(feed.component.molecular_weight) / 1000.0
    assert total == pytest.approx(feed_kg_s, rel=1e-9)
    assert vapor.temperature.to("K").value == pytest.approx(t_k(drum.data))
