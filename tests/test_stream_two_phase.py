"""
MaterialStream for a two-phase state: a mixture between its bubble and dew
points, or a stream given phase "two-phase".

Such a stream has no single density or heat capacity (the Valve writes its
two-phase outlet the same way), but it is the natural feed of a FlashDrum.
"""

import pytest

from processpi.components import Benzene, Methane, Mixture, Toluene, Water
from processpi.equipment import FlashDrum, Valve
from processpi.equipment.heatexchangers import HeatExchanger
from processpi.streams import MaterialStream
from processpi.units import Density, MassFlowRate, MolarFlowRate, Pressure, SpecificHeat, Temperature
from processpi.units.heat_flow import HeatFlow

ATM = Pressure(1, "atm")
T95 = Temperature(95, "C")
BT = {Benzene: 0.5, Toluene: 0.5}


def psat(cls, temperature):
    return cls(temperature=temperature, pressure=ATM).vapor_pressure().to("Pa").value


def two_phase_mixture():
    return Mixture(BT, temperature=T95, pressure=ATM)


def flash(feed, **kwargs):
    drum, vapor, liquid = FlashDrum("D1", **kwargs), MaterialStream("V"), MaterialStream("L")
    drum.connect_inlet("in", feed)
    drum.connect_outlet("vapor", vapor)
    drum.connect_outlet("liquid", liquid)
    return drum.simulate(), vapor, liquid


def test_the_state_used_here_is_between_bubble_and_dew_point():
    # Raoult's law by hand: bubble pressure sum x Psat, dew pressure 1 / sum (y / Psat).
    p_b, p_t = psat(Benzene, T95), psat(Toluene, T95)
    bubble = 0.5 * p_b + 0.5 * p_t
    dew = 1.0 / (0.5 / p_b + 0.5 / p_t)
    assert dew < ATM.to("Pa").value < bubble
    assert two_phase_mixture().phase() == "two-phase"


def test_a_mixture_between_bubble_and_dew_point_makes_a_stream():
    feed = MaterialStream("feed", component=two_phase_mixture(), temperature=T95, pressure=ATM,
                          molar_flow=MolarFlowRate(100, "mol/s"))
    assert feed.component.phase() == "two-phase"
    assert feed.density is None
    assert feed.specific_heat is None
    assert feed.components == pytest.approx({"Benzene": 0.5, "Toluene": 0.5})
    assert feed.molar_flow().to("mol/s").value == 100.0
    assert feed.temperature.to("K").value == pytest.approx(368.15)


def test_a_flash_drum_splits_that_stream():
    feed = MaterialStream("feed", component=two_phase_mixture(), temperature=T95, pressure=ATM,
                          molar_flow=MolarFlowRate(100, "mol/s"))
    data, vapor, liquid = flash(feed)
    # Perry's 8th ed., p. 13-16, binary closed form:
    # V/F = [z1 (K1 - K2)/(1 - K2) - 1]/(K1 - 1), K = Psat/P.
    k1 = psat(Benzene, T95) / ATM.to("Pa").value
    k2 = psat(Toluene, T95) / ATM.to("Pa").value
    expected = (0.5 * (k1 - k2) / (1.0 - k2) - 1.0) / (k1 - 1.0)
    assert 0.0 < expected < 1.0
    assert data["vapor_fraction"] == pytest.approx(expected, abs=1e-9)
    assert vapor.molar_flow().value + liquid.molar_flow().value == pytest.approx(100.0, abs=1e-9)
    # The feed is already at equilibrium at the drum's state: no heat is needed.
    assert abs(data["duty_w"]) < 1e-6 * 1e6


def test_a_valve_takes_that_stream():
    feed = MaterialStream("feed", component=two_phase_mixture(), temperature=T95, pressure=ATM,
                          molar_flow=MolarFlowRate(100, "mol/s"))
    valve, out = Valve("V1", pressure=Pressure(0.5, "atm")), MaterialStream("out")
    valve.connect_inlet("in", feed)
    valve.connect_outlet("out", out)
    data = valve.simulate()
    assert data["temperature"].to("K").value < 368.15      # more of it flashes, so it cools
    assert out.molar_flow().value == pytest.approx(100.0, abs=1e-9)


def test_a_stream_given_as_two_phase_has_no_single_density_or_heat_capacity():
    liquid = Mixture(BT, temperature=T95, pressure=ATM, phase="liquid")
    feed = MaterialStream("feed", component=liquid, temperature=T95, pressure=ATM,
                          molar_flow=MolarFlowRate(100, "mol/s"), phase="two-phase")
    assert feed.phase == "two-phase"
    # Before, the stream carried the all-liquid values (about 797 kg/m3).
    assert liquid.density().to("kg/m3").value == pytest.approx(797.3, abs=0.5)
    assert feed.density is None
    assert feed.specific_heat is None
    wet_steam = MaterialStream("wet", component=Water(), temperature=Temperature(100, "C"), pressure=ATM,
                               mass_flow=MassFlowRate(1, "kg/s"), phase="two-phase")
    assert wet_steam.density is None
    assert wet_steam.specific_heat is None


def test_values_given_to_a_two_phase_stream_are_kept():
    feed = MaterialStream("feed", component=two_phase_mixture(), temperature=T95, pressure=ATM,
                          molar_flow=MolarFlowRate(100, "mol/s"),
                          density=Density(6.6, "kg/m3"), specific_heat=SpecificHeat(1700, "J/kgK"))
    assert feed.density.to("kg/m3").value == 6.6
    assert feed.specific_heat.to("J/kgK").value == 1700
    assert feed.given_density is feed.density


def test_a_two_phase_stream_can_be_copied():
    feed = MaterialStream("feed", component=two_phase_mixture(), temperature=T95, pressure=ATM,
                          molar_flow=MolarFlowRate(100, "mol/s"))
    twin = feed.copy("twin")
    assert twin.density is None and twin.specific_heat is None
    assert twin.component.phase() == "two-phase"
    assert twin.molar_flow().value == 100.0


def test_a_heat_exchanger_refuses_a_two_phase_stream_instead_of_heating_it_as_a_liquid():
    # 50 kW into 1 kg/s of the two-phase mixture boils more of it. Taken as a
    # liquid (cp about 1939 J/kgK) it came out at 95 + 50000/1939 = 120.8 C,
    # above the dew point (98.8 C) and still called two-phase.
    cold = MaterialStream("cold", component=two_phase_mixture(), temperature=T95, pressure=ATM,
                          mass_flow=MassFlowRate(1, "kg/s"), phase="two-phase")
    hot = MaterialStream("hot", component=Water(), temperature=Temperature(150, "C"), pressure=Pressure(10, "bar"),
                         mass_flow=MassFlowRate(1, "kg/s"))
    hx = HeatExchanger(name="E1", Q=HeatFlow(50, "kW"))
    hx.connect_inlet("hot_in", hot)
    hx.connect_inlet("cold_in", cold)
    hx.connect_outlet("hot_out", MaterialStream("hot_out"))
    hx.connect_outlet("cold_out", MaterialStream("cold_out"))
    with pytest.raises(ValueError, match="specific heat"):
        hx.simulate()


# ----------------------------------------------------------------------
# Unchanged behaviour
# ----------------------------------------------------------------------
def test_a_single_phase_stream_still_takes_its_properties_from_the_component():
    t = Temperature(80, "C")
    liquid = Mixture(BT, temperature=t, pressure=ATM)
    assert liquid.phase() == "liquid"
    feed = MaterialStream("feed", component=liquid, temperature=t, pressure=ATM, molar_flow=MolarFlowRate(100, "mol/s"))
    assert feed.density.to("kg/m3").value == pytest.approx(liquid.density().to("kg/m3").value)
    assert feed.specific_heat.to("J/kgK").value == pytest.approx(liquid.specific_heat().to("J/kgK").value)
    water = MaterialStream("w", component=Water(), temperature=t, pressure=ATM, mass_flow=MassFlowRate(1, "kg/s"),
                           phase="liquid")
    assert water.density.to("kg/m3").value == pytest.approx(Water(temperature=t, pressure=ATM).density().value)


def test_a_property_refused_for_another_reason_is_still_refused():
    # Methane is above its critical temperature at 300 K: no liquid to mix.
    t = Temperature(300, "K")
    liquid = Mixture({Methane: 0.2, Benzene: 0.8}, temperature=t, pressure=ATM, phase="liquid")
    with pytest.raises(ValueError, match="critical temperature"):
        MaterialStream("feed", component=liquid, temperature=t, pressure=ATM,
                       molar_flow=MolarFlowRate(100, "mol/s"), phase="liquid")
