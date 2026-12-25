"""Steam.latent_heat(): the heat of vaporisation, as Steam.enthalpy() gives it.

Component.latent_heat is an alias of Component.enthalpy, bound in the base
class. Steam overrides enthalpy() with CoolProp but the alias still pointed at
the base correlation, which needs _enthalpy_constants, so
Steam().latent_heat() raised AttributeError.

The reference numbers come from CoolProp called directly (water, IAPWS-95):
saturated vapour enthalpy minus saturated liquid enthalpy. The library's
latent heat is taken at the component's TEMPERATURE (Component.enthalpy is a
function of T only, and FlashDrum and IdealVLE build `cls(temperature=T)` to
ask for it), so the reference is taken at the temperature too.
"""

import pytest

CP = pytest.importorskip("CoolProp.CoolProp")

from processpi.components import Steam, Water
from processpi.units import HeatOfVaporization, Pressure, Temperature

ATM = 101325.0


def _hfg_at_temperature(t_k):
    """h(saturated vapour) - h(saturated liquid) at t_k, J/kg."""
    return CP.PropsSI("H", "T", t_k, "Q", 1, "Water") - CP.PropsSI("H", "T", t_k, "Q", 0, "Water")


def _hfg_at_pressure(p_pa):
    """h(saturated vapour) - h(saturated liquid) at p_pa, J/kg."""
    return CP.PropsSI("H", "P", p_pa, "Q", 1, "Water") - CP.PropsSI("H", "P", p_pa, "Q", 0, "Water")


def test_default_steam_latent_heat_does_not_raise():
    # Used to raise AttributeError: 'Steam' object has no attribute
    # '_enthalpy_constants'. Steam() is at 25 C.
    dh = Steam().latent_heat()
    assert dh.to("J/kg").value == pytest.approx(_hfg_at_temperature(298.15), rel=1e-12)


@pytest.mark.parametrize(
    "t_c, p_pa, phase",
    [
        (150.0, ATM, "vapor"),      # superheated steam at 1 atm
        (25.0, ATM, "liquid"),      # cold water
        (100.0, ATM, "vapor"),
        (200.0, 5.0e5, "vapor"),
        (300.0, 100.0e5, "liquid"),
    ],
)
def test_latent_heat_is_coolprop_hfg_at_the_temperature(t_c, p_pa, phase):
    steam = Steam(temperature=Temperature(t_c, "C"), pressure=Pressure(p_pa, "Pa"), phase=phase)
    t_k = steam.temperature.to("K").value
    dh = steam.latent_heat()
    assert isinstance(dh, HeatOfVaporization)
    assert dh.to("J/kg").value == pytest.approx(_hfg_at_temperature(t_k), rel=1e-12)
    # The same number by a second route: both saturation enthalpies at Psat(T).
    p_sat = CP.PropsSI("P", "T", t_k, "Q", 0, "Water")
    assert dh.to("J/kg").value == pytest.approx(_hfg_at_pressure(p_sat), rel=1e-6)


def test_latent_heat_of_saturated_steam_at_10_bar():
    # On the saturation line the temperature and the pressure name the same
    # state, so hfg at T and hfg at P agree (T is stored to 1e-4 K).
    p_pa = 10.0e5
    t_sat = CP.PropsSI("T", "P", p_pa, "Q", 1, "Water")
    for phase in ("vapor", "liquid"):
        steam = Steam(temperature=Temperature(t_sat, "K"), pressure=Pressure(p_pa, "Pa"), phase=phase)
        assert steam.latent_heat().to("J/kg").value == pytest.approx(_hfg_at_pressure(p_pa), rel=1e-6)


def test_latent_heat_is_per_kilogram():
    # J/kg, like every other component: about 2257 kJ/kg at 100 C, not the
    # 40.7 kJ/mol a molar value would be.
    dh = Steam(temperature=Temperature(100, "C")).latent_heat()
    # .value is always the SI number; .original_value is the one in kJ/kg.
    assert dh.to("kJ/kg").original_value == pytest.approx(_hfg_at_temperature(373.15) / 1000.0, rel=1e-12)
    assert 2.2e6 < dh.to("J/kg").value < 2.3e6
    # DIPPR water (Perry's correlation) at the same temperature is within 1 %.
    water = Water(temperature=Temperature(100, "C")).latent_heat().to("J/kg").value
    assert dh.to("J/kg").value == pytest.approx(water, rel=0.01)


@pytest.mark.parametrize("t_c", [25.0, 100.0, 150.0, 250.0, 370.0])
def test_latent_heat_is_the_same_as_enthalpy(t_c):
    steam = Steam(temperature=Temperature(t_c, "C"))
    assert steam.latent_heat().to("J/kg").value == steam.enthalpy().to("J/kg").value


def test_no_latent_heat_at_or_above_the_critical_temperature():
    # Component.enthalpy returns 0 at and above Tc, and latent_heat() did so
    # for Steam too (the base guard runs before the missing constants).
    # enthalpy() raised CoolProp's ValueError there instead.
    t_crit = CP.PropsSI("Tcrit", "Water")
    for t_k in (t_crit, 700.0, 900.0):
        steam = Steam(temperature=Temperature(t_k, "K"), pressure=Pressure(250, "bar"))
        assert steam.latent_heat().to("J/kg").value == 0.0
        assert steam.enthalpy().to("J/kg").value == 0.0
    # Just below it the heat of vaporisation is small but not zero.
    just_below = Steam(temperature=Temperature(t_crit - 1.0, "K")).latent_heat().to("J/kg").value
    assert just_below == pytest.approx(_hfg_at_temperature(round(t_crit - 1.0, 4)), rel=1e-9)
    assert just_below > 0.0


def test_heat_exchanger_reads_the_same_latent_heat_from_a_steam_stream():
    # The condenser asks the component for latent_heat first and falls back
    # to enthalpy. It swallowed the AttributeError, so its number does not
    # change: this pins that.
    from processpi.equipment.heatexchangers import CondenserHX
    from processpi.streams.material import MaterialStream
    from processpi.units import MassFlowRate, SpecificHeat

    p_pa = 3.0e5
    t_k = CP.PropsSI("T", "P", p_pa, "Q", 1, "Water") + 10.0
    steam = MaterialStream(
        "S", component=Steam(temperature=Temperature(t_k, "K"), pressure=Pressure(p_pa, "Pa"), phase="gas"),
        temperature=Temperature(t_k, "K"), pressure=Pressure(p_pa, "Pa"), phase="gas",
        mass_flow=MassFlowRate(0.5, "kg/s"),
    )
    water = MaterialStream(
        "cw", temperature=Temperature(25, "C"), pressure=Pressure(3, "bar"),
        specific_heat=SpecificHeat(4180, "J/kgK"), mass_flow=MassFlowRate(60, "kg/s"),
    )
    hx = CondenserHX(name="E-1")
    hx.connect_inlet("hot_in", steam)
    hx.connect_inlet("cold_in", water)
    hx.connect_outlet("hot_out", MaterialStream("condensate"))
    hx.connect_outlet("cold_out", MaterialStream("cwr"))
    t_stored = steam.temperature.to("K").value
    assert hx._latent_heat_j_kg() == pytest.approx(_hfg_at_temperature(t_stored), rel=1e-12)
