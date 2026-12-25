"""
MaterialStream.copy(): the copy behaves like the original.

copy() hands the original's density and heat capacity to the new stream. When
those came from the component (nothing was given), the copy used to count them
as given, and a heat exchanger design then kept them instead of re-evaluating
the fluid at its mean temperature, as it does for the original.
"""

import contextlib
import io

import pytest

from processpi.components import Benzene, Water
from processpi.equipment.heatexchangers import HeatExchangerEngine
from processpi.streams import MaterialStream
from processpi.units import Density, MassFlowRate, Pressure, SpecificHeat, Temperature


def cooler_streams():
    """docs/examples benzene cooler: benzene 21 000 kg/h from 90 to 30 C, water 60 500 kg/h from 15 C."""
    return dict(
        hot_in=MaterialStream("hot_in", component=Benzene(), temperature=Temperature(90, "C"),
                              mass_flow=MassFlowRate(21000, "kg/h")),
        hot_out=MaterialStream("hot_out", component=Benzene(), temperature=Temperature(30, "C")),
        cold_in=MaterialStream("cold_in", component=Water(), temperature=Temperature(15, "C"),
                               mass_flow=MassFlowRate(60500, "kg/h")),
        cold_out=MaterialStream("cold_out", component=Water()),
    )


def design(streams):
    engine = HeatExchangerEngine(method="kern").fit(
        **streams, shell_dp=Pressure(1, "bar"), tube_dp=Pressure(1, "bar"), mode="design",
    )
    with contextlib.redirect_stdout(io.StringIO()):
        return engine.run().data


def test_a_copy_of_a_component_stream_has_no_given_properties():
    stream = MaterialStream("S1", component=Water(), temperature=Temperature(60, "C"),
                            mass_flow=MassFlowRate(2, "kg/s"))
    assert stream.given_density is None and stream.given_specific_heat is None
    twin = stream.copy("S2")
    assert twin.given_density is None
    assert twin.given_specific_heat is None
    assert twin.density.to("kg/m3").value == stream.density.to("kg/m3").value
    assert twin.specific_heat.to("J/kgK").value == stream.specific_heat.to("J/kgK").value


def test_a_copy_keeps_the_properties_that_were_given():
    stream = MaterialStream("S1", component=Water(), temperature=Temperature(60, "C"),
                            mass_flow=MassFlowRate(2, "kg/s"),
                            density=Density(990, "kg/m3"), specific_heat=SpecificHeat(4200, "J/kgK"))
    twin = stream.copy("S2")
    assert twin.given_density.to("kg/m3").value == 990
    assert twin.given_specific_heat.to("J/kgK").value == 4200
    assert twin.density.to("kg/m3").value == 990
    manual = MaterialStream("M1", temperature=Temperature(350, "K"), pressure=Pressure(2, "bar"),
                            density=Density(1000, "kg/m3"), specific_heat=SpecificHeat(4200, "J/kgK"),
                            mass_flow=MassFlowRate(1, "kg/s"))
    twin = manual.copy("M2")
    assert twin.given_density.to("kg/m3").value == 1000
    assert twin.given_specific_heat.to("J/kgK").value == 4200


def test_a_heat_exchanger_designs_the_same_on_copies_of_its_streams():
    original = design(cooler_streams())
    streams = cooler_streams()
    streams["hot_in"] = streams["hot_in"].copy("hot_in")
    streams["cold_in"] = streams["cold_in"].copy("cold_in")
    copied = design(streams)

    # Q = m cp (T_in - T_out), cp of liquid benzene at the mean temperature, 60 C:
    # 21000/3600 kg/s * 1854.6 J/kgK * 60 K = 649.1 kW.
    cp = Benzene(temperature=Temperature(60, "C"), phase="liquid").specific_heat().to("J/kgK").value
    assert cp == pytest.approx(1854.6, abs=0.1)
    q_hand = 21000.0 / 3600.0 * cp * 60.0
    assert original["Q"].to("W").value == pytest.approx(q_hand, rel=1e-9)
    # Before: 460.4 kW on the copies. Benzene at 90 C and 1 atm is a vapour by
    # the component's own phase test, and the copy held on to that state's
    # heat capacity (1315 J/kgK) and density (2.62 kg/m3).
    assert copied["Q"].to("W").value == pytest.approx(q_hand, rel=1e-9)
    assert copied["property_basis"]["hot"] == pytest.approx(original["property_basis"]["hot"])
    assert copied["property_basis"]["hot"]["density_kg_m3"] > 800.0
    assert copied["Area"].to("m2").value == pytest.approx(original["Area"].to("m2").value, rel=1e-9)
