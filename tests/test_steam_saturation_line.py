"""Steam exactly on the saturation line.

When the pressure is the saturation pressure at the temperature, T and P do
not say whether the water is liquid or vapour. CoolProp refuses the pair:

    ValueError: Saturation pressure [733669 Pa] corresponding to T [440 K] is
    within 1e-4 % of given p [733669 Pa]

so density(), specific_heat(), viscosity() and thermal_conductivity() raised.
The component does carry a phase (the `phase` argument, reported by phase()),
and that is what tells the two apart: the properties are now those of the
saturated liquid or of the saturated vapour at the temperature.

Independent numbers: Perry's Chemical Engineers' Handbook, 8th ed.,
Table 2-305 "Thermodynamic Properties of Water", Saturated Properties,
p. 2-413, the rows for 440 K (0.73367 MPa):

                 density    Cp           therm. cond.  viscosity
                 mol/dm3    kJ/(mol K)   mW/(m K)      uPa s
    liquid       49.994     0.078495     678.05        162.77
    vapour        0.21276   0.046114      34.230        14.573

With M = 18.015 g/mol: 900.64 and 3.8329 kg/m3, 4357.2 and 2559.8 J/(kg K).
"""

import pytest

CP = pytest.importorskip("CoolProp.CoolProp")

from processpi.components import Steam
from processpi.units import Pressure, Temperature

M_WATER = 18.015e-3   # kg/mol, Steam.molecular_weight

# CoolProp key of each Steam method
KEYS = {
    "density": "D",
    "specific_heat": "CPMASS",
    "viscosity": "V",
    "thermal_conductivity": "L",
}


def _psat(t_k):
    return CP.PropsSI("P", "T", t_k, "Q", 0, "Water")


def _saturated(t_k, phase):
    """Steam at t_k and exactly its saturation pressure."""
    return Steam(temperature=Temperature(t_k, "K"), pressure=Pressure(_psat(t_k), "Pa"), phase=phase)


def _quality(phase):
    return 0 if phase == "liquid" else 1


@pytest.mark.parametrize("t_k", [300.0, 373.15, 440.0, 453.03, 600.0])
@pytest.mark.parametrize("phase", ["liquid", "vapor"])
@pytest.mark.parametrize("method", sorted(KEYS))
def test_property_on_the_line_is_the_saturated_one_of_the_phase(t_k, phase, method):
    # Used to raise ValueError: Saturation pressure ... is within 1e-4 % of given p.
    steam = _saturated(t_k, phase)
    value = getattr(steam, method)().value
    # Saturated liquid (Q = 0) or vapour (Q = 1) at the temperature ...
    assert value == pytest.approx(CP.PropsSI(KEYS[method], "T", t_k, "Q", _quality(phase), "Water"), rel=1e-12)
    # ... which is the same state as the one at the pressure.
    p_pa = steam.pressure.value
    assert value == pytest.approx(CP.PropsSI(KEYS[method], "P", p_pa, "Q", _quality(phase), "Water"), rel=1e-6)


def test_saturated_water_at_440_k_against_perry():
    # Perry's 8th ed., Table 2-305, p. 2-413, 440 K: see the module docstring.
    assert _psat(440.0) == pytest.approx(0.73367e6, rel=1e-4)

    liquid = _saturated(440.0, "liquid")
    assert liquid.density().value == pytest.approx(49.994e3 * M_WATER, rel=1e-4)          # 900.64 kg/m3
    assert liquid.specific_heat().value == pytest.approx(0.078495e3 / M_WATER, rel=1e-4)  # 4357.2 J/(kg K)

    vapor = _saturated(440.0, "vapor")
    assert vapor.density().value == pytest.approx(0.21276e3 * M_WATER, rel=1e-4)          # 3.8329 kg/m3
    assert vapor.specific_heat().value == pytest.approx(0.046114e3 / M_WATER, rel=1e-4)   # 2559.8 J/(kg K)

    # CoolProp's transport correlations are not the ones of Perry's table:
    # they differ from it by +0.13 % and -0.24 % (viscosity), -0.21 % and
    # -4.4 % (thermal conductivity) here, as they do right next to the line.
    assert liquid.viscosity().value == pytest.approx(162.77e-6, rel=5e-3)
    assert vapor.viscosity().value == pytest.approx(14.573e-6, rel=5e-3)
    assert liquid.thermal_conductivity().value == pytest.approx(678.05e-3, rel=5e-3)
    assert vapor.thermal_conductivity().value == pytest.approx(34.230e-3, rel=5e-2)


def test_the_two_phases_differ_on_the_line():
    liquid, vapor = _saturated(440.0, "liquid"), _saturated(440.0, "vapor")
    assert liquid.phase() == "liquid" and vapor.phase() == "gas"
    assert liquid.density().value > 200 * vapor.density().value
    assert liquid.viscosity().value > 10 * vapor.viscosity().value
    assert liquid.thermal_conductivity().value > 10 * vapor.thermal_conductivity().value


@pytest.mark.parametrize("phase, side", [("liquid", +1), ("vapor", -1)])
@pytest.mark.parametrize("method", sorted(KEYS))
def test_property_on_the_line_continues_the_one_next_to_it(phase, side, method):
    # Just above the saturation pressure CoolProp answers with the compressed
    # liquid, just below it with the superheated vapour. 2e-6 is outside the
    # band CoolProp refuses (1e-6) and changes the property by far less than
    # the 1e-5 allowed here.
    t_k = 440.0
    on_line = getattr(_saturated(t_k, phase), method)().value
    next_to = CP.PropsSI(KEYS[method], "T", t_k, "P", _psat(t_k) * (1 + side * 2e-6), "Water")
    assert on_line == pytest.approx(next_to, rel=1e-5)


@pytest.mark.parametrize("gap, expected", [(+5e-7, "liquid"), (-5e-7, "gas")])
def test_without_a_phase_the_property_follows_phase(gap, expected):
    # phase=None: phase() compares the pressure with the vapour pressure. The
    # property is the saturated one of the phase it reports.
    t_k = 440.0
    steam = Steam(temperature=Temperature(t_k, "K"), pressure=Pressure(_psat(t_k) * (1 + gap), "Pa"), phase=None)
    assert steam.phase() == expected
    quality = 0 if expected == "liquid" else 1
    assert steam.density().value == pytest.approx(CP.PropsSI("D", "T", t_k, "Q", quality, "Water"), rel=1e-12)


# ----------------------------------------------------------------------
# Away from the line nothing changes
# ----------------------------------------------------------------------
@pytest.mark.parametrize(
    "t_c, p_pa, phase",
    [(150.0, 101325.0, "vapor"), (25.0, 101325.0, "liquid"), (200.0, 5.0e5, "vapor"), (300.0, 100.0e5, "liquid")],
)
@pytest.mark.parametrize("method", sorted(KEYS))
def test_away_from_the_line_the_temperature_and_pressure_decide(t_c, p_pa, phase, method):
    steam = Steam(temperature=Temperature(t_c, "C"), pressure=Pressure(p_pa, "Pa"), phase=phase)
    t_k = steam.temperature.value
    assert getattr(steam, method)().value == CP.PropsSI(KEYS[method], "T", t_k, "P", p_pa, "Water")


def test_the_phase_argument_does_not_override_a_state_away_from_the_line():
    # 150 C at 1 atm is vapour whatever phase is given; only on the line,
    # where T and P cannot tell, does the phase decide.
    steam = Steam(temperature=Temperature(150, "C"), pressure=Pressure(101325, "Pa"), phase="liquid")
    assert steam.density().value == CP.PropsSI("D", "T", 423.15, "P", 101325.0, "Water")


def test_other_coolprop_errors_are_still_raised():
    # 200 K is below the triple point: no saturation line there, and the
    # error is CoolProp's own.
    steam = Steam(temperature=Temperature(200, "K"), pressure=Pressure(101325, "Pa"))
    with pytest.raises(ValueError):
        steam.density()


# ----------------------------------------------------------------------
# Callers that reach the line
# ----------------------------------------------------------------------
def test_flash_drum_leaves_steam_at_its_boiling_point():
    # 1 kg/s of water at 90 C and 1 atm with 1 MW added boils partly. The
    # drum's energy balance needs cp at the boiling point, in each phase.
    # Steam tables (CoolProp):  x = (h(90 C) + 1e6 - h_f) / h_fg  at 1 atm.
    from processpi.equipment import FlashDrum
    from processpi.streams import MaterialStream
    from processpi.units import MassFlowRate

    p_pa = 101325.0
    feed = MaterialStream(
        "feed", component=Steam(temperature=Temperature(90, "C"), pressure=Pressure(p_pa, "Pa"), phase="liquid"),
        temperature=Temperature(90, "C"), pressure=Pressure(p_pa, "Pa"),
        mass_flow=MassFlowRate(1.0, "kg/s"), phase="liquid",
    )
    drum = FlashDrum("D", pressure=Pressure(p_pa, "Pa"), duty_w=1.0e6)
    drum.connect_inlet("in", feed)
    drum.connect_outlet("vapor", MaterialStream("V"))
    drum.connect_outlet("liquid", MaterialStream("L"))
    drum.simulate()

    h_f = CP.PropsSI("H", "P", p_pa, "Q", 0, "Water")
    h_g = CP.PropsSI("H", "P", p_pa, "Q", 1, "Water")
    h_in = CP.PropsSI("H", "T", 363.15, "P", p_pa, "Water")
    assert drum.data["vapor_fraction"] == pytest.approx((h_in + 1.0e6 - h_f) / (h_g - h_f), rel=1e-4)
    assert drum.data["temperature"].to("K").value == pytest.approx(CP.PropsSI("T", "P", p_pa, "Q", 0, "Water"), abs=1e-3)


def test_exchanger_condenses_exactly_saturated_steam():
    # 0.5 kg/s of saturated steam at 400 K condensed to saturated liquid
    # gives up 0.5 * h_fg(400 K).
    from processpi.equipment.heatexchangers import HeatExchanger
    from processpi.streams.material import MaterialStream
    from processpi.units import MassFlowRate, SpecificHeat

    t_k = 400.0
    p_pa = _psat(t_k)
    steam = MaterialStream(
        "S", component=Steam(temperature=Temperature(t_k, "K"), pressure=Pressure(p_pa, "Pa"), phase="gas"),
        temperature=Temperature(t_k, "K"), pressure=Pressure(p_pa, "Pa"), phase="gas",
        mass_flow=MassFlowRate(0.5, "kg/s"),
    )
    water = MaterialStream(
        "w", temperature=Temperature(25, "C"), pressure=Pressure(3, "bar"),
        specific_heat=SpecificHeat(4180, "J/kgK"), mass_flow=MassFlowRate(5.0, "kg/s"),
    )
    hx = HeatExchanger(name="E-3", hot_out_phase="liquid")
    hx.connect_inlet("hot_in", steam)
    hx.connect_inlet("cold_in", water)
    hx.connect_outlet("hot_out", MaterialStream("hot_out"))
    hx.connect_outlet("cold_out", MaterialStream("cold_out"))
    result = hx.simulate()

    h_fg = CP.PropsSI("H", "T", t_k, "Q", 1, "Water") - CP.PropsSI("H", "T", t_k, "Q", 0, "Water")
    assert result["Q"].to("W").value == pytest.approx(0.5 * h_fg, rel=1e-5)
    assert hx.hot_out.phase == "liquid"
