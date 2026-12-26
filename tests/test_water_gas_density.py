"""Water.density() follows the phase: the ideal gas law for the vapour.

Water overrides `density` with its own liquid correlation, and the override
never looked at the phase. Water vapour therefore carried a liquid density:

    Water(temperature=Temperature(120, "C"), pressure=Pressure(1, "atm"),
          phase="gas").density()            # 942.630662 kg/m3

while every component that uses `Component.density` (benzene, for one) gets
the ideal gas law in the gas phase. Water's viscosity, specific heat and
thermal conductivity already came from the base class and were the vapour's,
so the same object mixed a vapour viscosity with a liquid density.

`Water.density` now hands the gas phase to `Component.density`. The liquid
correlation is untouched, and so is every liquid value.
"""

import contextlib
import io

import pytest

from processpi.components import Benzene, Water
from processpi.components.base import Component
from processpi.constants import R_UNIVERSAL
from processpi.equipment import FlashDrum
from processpi.equipment.heatexchangers import HeatExchangerEngine
from processpi.streams import MaterialStream
from processpi.units import (
    Density, MassFlowRate, MolarFlowRate, Pressure, Temperature, Viscosity, VolumetricFlowRate,
)

M_WATER = 18.015e-3     # kg/mol, Water.molecular_weight
ATM = 101325.0          # Pa


def ideal_gas_density(p_pa, t_k):
    """rho = P M / (R T), kg/m3."""
    return p_pa * M_WATER / (R_UNIVERSAL * t_k)


def _quiet(fn, *args, **kwargs):
    with contextlib.redirect_stdout(io.StringIO()):
        return fn(*args, **kwargs)


# ----------------------------------------------------------------------------
# The gas phase
# ----------------------------------------------------------------------------

def test_water_vapour_at_120_c_and_1_atm_has_the_ideal_gas_density():
    water = Water(temperature=Temperature(120, "C"), pressure=Pressure(1, "atm"), phase="gas")
    rho = water.density().to("kg/m3").value
    # By hand: 101325 Pa * 0.018015 kg/mol / (8.314462618 J/(mol K) * 393.15 K)
    #        = 1825.3699 / 3268.8310 = 0.558417 kg/m3.
    assert R_UNIVERSAL == 8.314462618
    assert rho == pytest.approx(0.558417, rel=1e-6)
    assert rho == pytest.approx(ideal_gas_density(ATM, 393.15), rel=1e-12)
    # Before: 942.630662 kg/m3, the saturated liquid.


def test_the_phase_found_from_the_vapour_pressure_gives_the_same_density():
    # No phase given: 1 atm is below the vapour pressure at 120 C, so phase()
    # is "gas" and the density follows it.
    water = Water(temperature=Temperature(120, "C"), pressure=Pressure(1, "atm"))
    assert water.phase() == "gas"
    assert water.density().to("kg/m3").value == pytest.approx(ideal_gas_density(ATM, 393.15), rel=1e-12)


def test_the_gas_density_is_the_base_class_one():
    # The same rule benzene gets from Component.density, with water's
    # molecular weight.
    state = dict(temperature=Temperature(160, "C"), pressure=Pressure(3, "bar"), phase="vapor")
    water, benzene = Water(**state), Benzene(**state)
    assert water.density().value == Component.density.func(water).value
    assert water.density().value / benzene.density().value == pytest.approx(
        Water.molecular_weight / Benzene.molecular_weight, rel=1e-12)


@pytest.mark.parametrize(
    "t_c, p_pa, tolerance",
    [
        # The ideal gas law is low by 1.19 %, 0.52 % and 2.34 % at these
        # states (compressibility 0.988, 0.995 and 0.977 in IAPWS-95).
        (120.0, ATM, 0.015),
        (200.0, ATM, 0.010),
        (160.0, 3.0e5, 0.030),
    ],
)
def test_the_gas_density_against_coolprop(t_c, p_pa, tolerance):
    CoolProp = pytest.importorskip("CoolProp.CoolProp")
    t_k = t_c + 273.15
    reference = CoolProp.PropsSI("D", "T", t_k, "P", p_pa, "Water")
    rho = Water(temperature=Temperature(t_c, "C"), pressure=Pressure(p_pa, "Pa"), phase="gas").density().value
    assert rho == pytest.approx(reference, rel=tolerance)
    # An ideal gas is lighter than the real vapour, never heavier.
    assert rho < reference


def test_above_the_critical_temperature_water_is_a_gas_with_a_density():
    # phase() is "gas" above Tc (647.096 K). The liquid correlation raised
    # there: (1 - T/Tc)**0.35 of a negative number is complex.
    water = Water(temperature=Temperature(700, "K"), pressure=Pressure(1, "atm"))
    assert water.phase() == "gas"
    assert water.density().value == pytest.approx(ideal_gas_density(ATM, 700.0), rel=1e-12)


# ----------------------------------------------------------------------------
# The liquid is unchanged
# ----------------------------------------------------------------------------

@pytest.mark.parametrize(
    "t_c, p_pa, phase, expected",
    [
        # Values of master 56b0a5a, kg/m3.
        (0.01, ATM, None, 1002.687751034206),
        (25.0, ATM, None, 994.6790278351896),
        (60.0, ATM, None, 979.6658621811991),
        (90.0, ATM, None, 963.0298742202145),
        (150.0, 250e5, None, 918.1290679802569),
        (250.0, 250e5, None, 799.8936235352982),
        (370.0, 250e5, None, 462.27284088425375),
        # A liquid stated above its boiling point at the pressure given.
        (120.0, ATM, "liquid", 942.6306616360723),
        (200.0, ATM, "liquid", 866.9263780155363),
    ],
)
def test_liquid_density_is_unchanged(t_c, p_pa, phase, expected):
    water = Water(temperature=Temperature(t_c, "C"), pressure=Pressure(p_pa, "Pa"), phase=phase)
    assert water.phase() == "liquid"
    assert water.density().to("kg/m3").value == pytest.approx(expected, rel=1e-13)


def test_the_default_water_is_the_liquid_at_25_c():
    assert Water().density().value == pytest.approx(994.6790278351896, rel=1e-13)


def test_a_temperature_passed_to_density_still_gives_the_liquid_correlation():
    # density(temperature) asks for the liquid at that temperature, whatever
    # the state of the component. Values of master 56b0a5a.
    water = Water(temperature=Temperature(120, "C"))
    assert water.density(Temperature(60, "C")).value == pytest.approx(979.6658621811991, rel=1e-13)
    assert water.density(temperature=Temperature(25, "C")).value == pytest.approx(994.6790278351896, rel=1e-13)


# ----------------------------------------------------------------------------
# Where the vapour density is read
# ----------------------------------------------------------------------------

def test_a_water_vapour_stream_carries_a_gas_density():
    stream = MaterialStream("steam", component=Water(), phase="vapor",
                            temperature=Temperature(160, "C"), pressure=Pressure(3, "bar"),
                            mass_flow=MassFlowRate(2, "kg/s"))
    # 3e5 * 0.018015 / (8.314462618 * 433.15) = 1.500662 kg/m3. Before: 908.978462.
    assert stream.density.to("kg/m3").value == pytest.approx(1.500662, rel=1e-6)


def test_a_volumetric_flow_of_water_vapour_is_a_vapour_mass_flow():
    # 10 m3/h of water at 120 C and the default 1 atm is vapour: 10/3600 m3/s
    # * 0.558417 kg/m3 = 1.551158e-3 kg/s. Before: 2.618419 kg/s, the liquid's.
    vapour = MaterialStream("vapour", component=Water(), temperature=Temperature(120, "C"),
                            flow_rate=VolumetricFlowRate(10, "m3/h"))
    assert vapour.mass_flow().to("kg/s").value == pytest.approx(1.551158e-3, rel=1e-6)
    # Stated as a liquid (hot water under pressure) it is the liquid's, as before.
    liquid = MaterialStream("hot water", component=Water(), temperature=Temperature(120, "C"),
                            flow_rate=VolumetricFlowRate(10, "m3/h"), phase="liquid")
    assert liquid.mass_flow().to("kg/s").value == pytest.approx(10 / 3600 * 942.6306616360723, rel=1e-12)


def _water_flash(drum_t_c):
    t = Temperature(150, "C")
    p = Pressure(10, "bar")
    feed = MaterialStream("feed", component=Water(temperature=t, pressure=p, phase="liquid"),
                          temperature=t, pressure=p, molar_flow=MolarFlowRate(100, "mol/s"), phase="liquid")
    drum = FlashDrum("D1", temperature=Temperature(drum_t_c, "C"), pressure=Pressure(1, "atm"))
    vapor, liquid = MaterialStream("V"), MaterialStream("L")
    drum.connect_inlet("in", feed)
    drum.connect_outlet("vapor", vapor)
    drum.connect_outlet("liquid", liquid)
    return _quiet(drum.simulate), vapor, liquid


def test_a_flash_drum_vapour_outlet_of_water_carries_a_gas_density():
    data, vapor, _ = _water_flash(200)
    assert data["vapor_fraction"] == 1.0
    assert vapor.phase == "gas"
    # 101325 * 0.018015 / (8.314462618 * 473.15) = 0.464000 kg/m3. Before: 866.926378.
    assert vapor.density.to("kg/m3").value == pytest.approx(0.464000, rel=1e-6)
    assert vapor.density.value == pytest.approx(ideal_gas_density(ATM, 473.15), rel=1e-12)
    # The stream's own component agrees with the stream.
    assert vapor.component.density().value == vapor.density.value


def test_a_flash_drum_liquid_outlet_of_water_keeps_the_liquid_density():
    data, _, liquid = _water_flash(90)
    assert data["vapor_fraction"] == 0.0
    assert liquid.phase == "liquid"
    assert liquid.density.to("kg/m3").value == pytest.approx(963.0298742202145, rel=1e-13)


def test_the_exchanger_designs_a_steam_side_on_the_vapour_density():
    # Steam at 160 C and 3 bar heating benzene (the case of
    # test_hx_design_phase_change_service.test_steam_heater_design_is_unchanged).
    hx = HeatExchangerEngine().fit(
        hot_in=MaterialStream("steam_in", component=Water(), phase="vapor",
                              temperature=Temperature(160, "C"), pressure=Pressure(3, "bar"),
                              mass_flow=MassFlowRate(2, "kg/s")),
        hot_out=MaterialStream("steam_out", component=Water(), temperature=Temperature(140, "C")),
        cold_in=MaterialStream("benzene_in", component=Benzene(), temperature=Temperature(20, "C"),
                               mass_flow=MassFlowRate(10, "kg/s")),
        cold_out=MaterialStream("benzene_out", component=Benzene()),
        hx_type="shell_and_tube",
        mode="design",
    )
    hot = _quiet(hx.run).data["property_basis"]["hot"]
    assert hot["phase"] == "vapor"
    # The density the design used, at the temperature it says it used.
    # At the mean 150 C: 3e5 * 0.018015 / (8.314462618 * 423.15) = 1.536127 kg/m3.
    # Before: 918.129068.
    assert hot["density_kg_m3"] == pytest.approx(ideal_gas_density(3.0e5, hot["temperature_K"]), rel=1e-9)
    assert hot["density_kg_m3"] < 5.0


# ----------------------------------------------------------------------------
# A density given to the component
# ----------------------------------------------------------------------------

def test_a_density_given_to_water_is_returned():
    # Component.density returns a density given to the component, as
    # Water(density=..., viscosity=...) in processpi/pipelines/example.txt
    # expects. Water's override returned its correlation instead: 994.679028.
    water = Water(density=Density(998, "kg/m3"), viscosity=Viscosity(1.0, "cP"))
    assert water.density().to("kg/m3").value == 998.0
    assert water.viscosity().to("Pa·s").value == pytest.approx(1.0e-3)
    # In either phase, like the base class.
    vapour = Water(temperature=Temperature(120, "C"), density=Density(0.6, "kg/m3"), phase="gas")
    assert vapour.density().to("kg/m3").value == 0.6
