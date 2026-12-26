"""Mixer that flashes: inlets in different phases, two-phase inlets, outlets that boil.

The outlet is found from the same energy balance as an adiabatic FlashDrum
(Perry's 8th ed., p. 13-16, Eq. 13-17, with every inlet as a feed): the
inlets' enthalpy, each in its own phase, equals the outlet's at the outlet
temperature, with Raoult's-law equilibrium between its phases. Water cases are
checked against IAPWS-95 (CoolProp).
"""

import pytest

from processpi.components import Benzene, Mixture, Nitrogen, Toluene, Water
from processpi.equipment import FlashDrum, Mixer, Valve
from processpi.equipment.flash import heat_of_feeds, k_value, rachford_rice, temperature_at_vapor_fraction
from processpi.streams import MaterialStream
from processpi.units import MassFlowRate, MolarFlowRate, Pressure, Temperature

ATM = 101325.0


def stream(name, cls, t_c, kg_s, phase="liquid", p_atm=1.0):
    t, p = Temperature(t_c, "C"), Pressure(p_atm, "atm")
    return MaterialStream(name, component=cls(temperature=t, pressure=p, phase=phase), temperature=t,
                          pressure=p, mass_flow=MassFlowRate(kg_s, "kg/s"), phase=phase)


def mix(*inlets, **kwargs):
    unit = Mixer("M", n_inlets=len(inlets), **kwargs)
    for i, s in enumerate(inlets):
        unit.connect_inlet(f"in{i + 1}", s)
    out = MaterialStream("out")
    unit.connect_outlet("out", out)
    return unit, out, unit.simulate()


def iapws_h(t_k=None, q=None, p=ATM):
    CP = pytest.importorskip("CoolProp.CoolProp")
    if q is None:
        return CP.PropsSI("H", "T", t_k, "P", p, "Water")
    return CP.PropsSI("H", "P", p, "Q", q, "Water")


# --- water and steam --------------------------------------------------------

def test_a_little_steam_into_cold_water_condenses_and_heats_it():
    _, out, data = mix(stream("w", Water, 20, 1.0), stream("s", Water, 150, 0.1, "gas"))
    # IAPWS-95: the steam condenses and the water ends at 78.50 C.
    CP = pytest.importorskip("CoolProp.CoolProp")
    h = (iapws_h(293.15) + 0.1 * iapws_h(423.15)) / 1.1
    t_iapws = CP.PropsSI("T", "H", h, "P", ATM, "Water")
    assert data["phase"] == "liquid" and out.phase == "liquid"
    assert data["vapor_fraction"] == 0.0
    assert data["outlet_temperature"].to("K").value == pytest.approx(t_iapws, abs=0.5)
    assert out.mass_flow().value == pytest.approx(1.1, rel=1e-12)


def test_equal_steam_and_water_give_a_wet_steam_outlet():
    _, out, data = mix(stream("w", Water, 20, 1.0), stream("s", Water, 150, 1.0, "gas"))
    h = (iapws_h(293.15) + iapws_h(423.15)) / 2.0
    quality = (h - iapws_h(q=0)) / (iapws_h(q=1) - iapws_h(q=0))       # 0.4481
    t_sat = temperature_at_vapor_fraction({Water: 1.0}, ATM, 0.0)
    assert data["phase"] == "two-phase" and out.phase == "two-phase"
    assert data["outlet_temperature"].to("K").value == pytest.approx(t_sat, abs=1e-3)
    assert data["vapor_fraction"] == pytest.approx(quality, rel=0.01)
    assert out.vapor_fraction == pytest.approx(data["vapor_fraction"])
    assert out.density is None and out.specific_heat is None


def test_a_drum_after_the_mixer_keeps_the_wet_steam_split():
    _, out, data = mix(stream("w", Water, 20, 1.0), stream("s", Water, 150, 1.0, "gas"))
    drum = FlashDrum("D")
    vapor, liquid = MaterialStream("V"), MaterialStream("L")
    drum.connect_inlet("in", out)
    drum.connect_outlet("vapor", vapor)
    drum.connect_outlet("liquid", liquid)
    result = drum.simulate()
    assert result["vapor_fraction"] == pytest.approx(data["vapor_fraction"], abs=1e-12)
    assert vapor.mass_flow().value == pytest.approx(2.0 * data["vapor_fraction"], rel=1e-9)
    assert abs(result["duty_w"]) < 1.0


# --- liquid and gas of different species ------------------------------------

def test_water_into_dry_nitrogen_saturates_the_gas_and_cools():
    # Adiabatic saturation: water evaporates into the nitrogen until its
    # partial pressure is its vapour pressure, and the heat comes from both
    # streams. Nitrogen is above its critical point, so none dissolves.
    _, out, data = mix(stream("w", Water, 20, 1.0), stream("n", Nitrogen, 20, 1.0, "gas"))
    t = data["outlet_temperature"].to("K").value
    assert data["phase"] == "two-phase"
    assert t < 293.15
    n_w, n_n = 1000.0 / float(Water.molecular_weight), 1000.0 / float(Nitrogen.molecular_weight)
    n_v = data["vapor_fraction"] * (n_w + n_n)
    y_water = (n_v - n_n) / n_v
    assert y_water == pytest.approx(k_value(Water, t, ATM), rel=1e-6)


# --- mixtures ---------------------------------------------------------------

def test_hot_liquids_that_boil_when_mixed_are_flashed():
    _, out, data = mix(stream("b", Benzene, 79, 1.0), stream("t", Toluene, 110, 1.0))
    t = data["outlet_temperature"].to("K").value
    z = {Benzene: out.components["Benzene"], Toluene: out.components["Toluene"]}
    assert temperature_at_vapor_fraction(z, ATM, 0.0) < t < temperature_at_vapor_fraction(z, ATM, 1.0)
    k = {cls: k_value(cls, t, ATM) for cls in z}
    assert data["vapor_fraction"] == pytest.approx(rachford_rice(z, k), abs=1e-12)
    assert data["k_values"]["Benzene"] > 1.0 > data["k_values"]["Toluene"]


def test_the_flashed_outlet_closes_the_energy_balance():
    b, t = stream("b", Benzene, 79, 1.0), stream("t", Toluene, 110, 1.0)
    _, out, data = mix(b, t)
    t_out = data["outlet_temperature"].to("K").value
    feeds = []
    for s, cls in ((b, Benzene), (t, Toluene)):
        n = {cls: 1000.0 / float(cls.molecular_weight)}
        feeds.append((n, {cls: 0.0}, s.temperature.to("K").value, s.pressure))
    z = {Benzene: out.components["Benzene"], Toluene: out.components["Toluene"]}
    k = {cls: k_value(cls, t_out, ATM) for cls in z}
    psi = rachford_rice(z, k)
    n_tot = sum(next(iter(f[0].values())) for f in feeds)
    vapor = {cls: n_tot * z[cls] * psi * k[cls] / (1 + psi * (k[cls] - 1)) for cls in z}
    # The outlet temperature is kept to 1e-4 K; one such step moves this by about 13 W.
    assert abs(heat_of_feeds(feeds, vapor, t_out)) < 20.0


def test_a_valve_outlet_can_be_mixed():
    # A two-phase inlet (a Valve's outlet) joins a subcooled liquid.
    t, p = Temperature(125, "C"), Pressure(3, "atm")
    hot = MaterialStream("hot", component=Mixture({Benzene: 0.5, Toluene: 0.5}, temperature=t, pressure=p,
                                                  phase="liquid"),
                         temperature=t, pressure=p, molar_flow=MolarFlowRate(100, "mol/s"), phase="liquid")
    letdown = MaterialStream("letdown")
    valve = Valve("PV", pressure=Pressure(1, "atm"))
    valve.connect_inlet("in", hot)
    valve.connect_outlet("out", letdown)
    valve.simulate()
    cold = stream("cold", Toluene, 25, 5.0)
    _, out, data = mix(letdown, cold)
    assert data["outlet_temperature"].to("K").value < valve.data["temperature"].to("K").value
    assert data["vapor_fraction"] < valve.data["vapor_fraction"]
    hot_kg = 100 * (0.5 * float(Benzene.molecular_weight) + 0.5 * float(Toluene.molecular_weight)) / 1000.0
    assert out.mass_flow().value == pytest.approx(hot_kg + 5.0, rel=1e-12)


def test_single_phase_mixing_is_unchanged():
    # Subcooled liquids: the plain liquid energy balance, no flash and no flash keys.
    _, out, data = mix(stream("b", Benzene, 25, 1.0), stream("t", Toluene, 40, 1.0))
    assert data["phase"] == "liquid" and "vapor_fraction" not in data
    assert out.vapor_fraction is None
