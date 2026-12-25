"""PipelineEngine with `density` and `viscosity` given to fit() and no `fluid`.

The pressure drop of a single pipe was calculated from the density and the
viscosity given to fit(), and then the head loss read `fluid.density()`:
AttributeError: 'NoneType' object has no attribute 'density'. A network with
its pipes sized already ran, because its head uses the same density as its
pressure drop.

The head loss is now calculated with the density the pressure drop was
calculated with, in rating and in sizing: a `density` given to fit(), else the
fluid's.

Hand numbers for the rating case (NPS 2 STD, bore 52.48 mm, ASME B36.10M):
    Q  = 5.4 m3/h = 0.0015 m3/s
    A  = pi * 0.05248^2 / 4 = 2.16311e-3 m2
    v  = Q / A = 0.693448 m/s
    Re = rho v D / mu = 930 * 0.693448 * 0.05248 / 0.00091 = 37192
    head = dp / (rho g), g = 9.80665 m/s2
"""

import contextlib
import io
import math
import warnings

import pytest

from processpi.components import OrganicLiquid, Water
from processpi.pipelines.engine import PipelineEngine
from processpi.pipelines.fittings import Fitting
from processpi.pipelines.network import PipelineNetwork
from processpi.pipelines.pipes import Pipe
from processpi.units import (
    Density, Diameter, Length, MassFlowRate, Pressure, Viscosity, VolumetricFlowRate
)

G = 9.80665
RHO = 930.0          # kg/m3
MU = 0.91e-3         # Pa s
BORE_2IN = 0.05248   # m, NPS 2 STD
Q_M3S = 5.4 / 3600.0


def _density():
    return Density(RHO, "kg/m3")


def _viscosity():
    return Viscosity(0.91, "cP")


def _flow():
    return VolumetricFlowRate(5.4, "m3/h")


def _sized_pipe():
    return Pipe(name="P", length=Length(50, "m"), nominal_diameter=Diameter(2, "in"))


def _fittings():
    return [Fitting("standard_elbow_90_deg", quantity=6), Fitting("gate_valve", quantity=2)]


def _run(**kwargs):
    """fit() and run() without the progress printing; returns the results dict."""
    with contextlib.redirect_stdout(io.StringIO()), warnings.catch_warnings():
        warnings.simplefilter("ignore")
        return PipelineEngine().fit(**kwargs).run().results


def _number(x):
    """A float from a float or a unit object."""
    return float(getattr(x, "value", x))


def _summary_numbers(results):
    return {key: _number(value) for key, value in results["summary"].items() if value is not None}


# ----------------------------------------------------------------------
# No fluid: the call runs and equals the call with a fluid of that density
# and viscosity
# ----------------------------------------------------------------------
def test_single_pipe_with_density_and_viscosity_runs_without_a_fluid():
    # Used to raise AttributeError: 'NoneType' object has no attribute 'density'.
    summary = _summary_numbers(_run(density=_density(), viscosity=_viscosity(), flowrate=_flow(), pipe=_sized_pipe()))

    velocity = Q_M3S / (math.pi * BORE_2IN ** 2 / 4.0)
    assert summary["velocity"] == pytest.approx(velocity, rel=1e-9)
    assert summary["velocity"] == pytest.approx(0.693448, rel=1e-5)
    assert summary["reynolds"] == pytest.approx(RHO * velocity * BORE_2IN / MU, rel=1e-9)
    assert summary["reynolds"] == pytest.approx(37192, rel=1e-4)
    assert summary["total_pressure_drop_Pa"] > 0
    assert summary["total_head_m"] == pytest.approx(summary["total_pressure_drop_Pa"] / (RHO * G), rel=1e-12)


@pytest.mark.parametrize(
    "flow",
    [
        {"flowrate": VolumetricFlowRate(5.4, "m3/h")},
        {"mass_flowrate": MassFlowRate(5000, "kg/h")},   # volumetric flow from the given density
    ],
    ids=["flowrate", "mass_flowrate"],
)
@pytest.mark.parametrize("with_fittings", [False, True], ids=["bare", "fittings"])
def test_no_fluid_equals_a_fluid_with_the_same_density_and_viscosity(flow, with_fittings):
    extra = {"fittings": _fittings()} if with_fittings else {}
    no_fluid = _run(density=_density(), viscosity=_viscosity(), pipe=_sized_pipe(), **flow, **extra)
    fluid = _run(fluid=OrganicLiquid(density=_density(), viscosity=_viscosity()), pipe=_sized_pipe(), **flow, **extra)

    assert no_fluid["mode"] == fluid["mode"] == "single_pipe"
    assert _summary_numbers(no_fluid) == _summary_numbers(fluid)
    for key in ("major_dp", "minor_dp", "elevation_dp", "total_dp", "velocity", "reynolds", "friction_factor"):
        assert _number(no_fluid["components"][0][key]) == _number(fluid["components"][0][key])


def test_no_fluid_with_the_diameter_and_length_given_to_fit():
    common = dict(flowrate=_flow(), internal_diameter=Diameter(52.48, "mm"), length=Length(50, "m"))
    no_fluid = _run(density=_density(), viscosity=_viscosity(), **common)
    fluid = _run(fluid=OrganicLiquid(density=_density(), viscosity=_viscosity()), **common)
    assert _summary_numbers(no_fluid) == _summary_numbers(fluid)


def test_series_network_without_a_fluid_equals_the_single_pipe():
    # A sized network already ran without a fluid. Two 25 m pipes in series
    # are the 50 m pipe.
    net = PipelineNetwork.series(
        "S",
        Pipe(name="P0", length=Length(25, "m"), nominal_diameter=Diameter(2, "in")),
        Pipe(name="P1", length=Length(25, "m"), nominal_diameter=Diameter(2, "in")),
    )
    network = _run(density=_density(), viscosity=_viscosity(), flowrate=_flow(), network=net)["summary"]
    single = _run(density=_density(), viscosity=_viscosity(), flowrate=_flow(), pipe=_sized_pipe())["summary"]
    assert network["total_pressure_drop_Pa"] == pytest.approx(single["total_pressure_drop_Pa"], rel=1e-12)
    assert network["total_head_m"] == pytest.approx(single["total_head_m"], rel=1e-12)


# ----------------------------------------------------------------------
# A fluid alone: nothing changes
# ----------------------------------------------------------------------
def test_fluid_alone_gives_the_numbers_it_gave_before():
    # Values from master 56b0a5a for this call.
    summary = _run(
        fluid=OrganicLiquid(density=_density(), viscosity=_viscosity()), flowrate=_flow(), pipe=_sized_pipe()
    )["summary"]
    assert summary["total_pressure_drop_Pa"] == pytest.approx(5267.305539109568, rel=1e-12)
    assert summary["total_head_m"] == pytest.approx(0.5775437480579003, rel=1e-12)
    assert summary["pump_shaft_power_kW"] == pytest.approx(0.011287083298091931, rel=1e-12)


# ----------------------------------------------------------------------
# A fluid and a density: the head uses the density the pressure drop used
# ----------------------------------------------------------------------
def test_rating_head_uses_the_given_density_when_a_fluid_is_given_too():
    # The pressure drop used the given 930 kg/m3 and the head Water()'s
    # 994.7 kg/m3: 0.5400 m instead of 5267.3 / (930 * 9.80665) = 0.5775 m.
    both = _run(fluid=Water(), density=_density(), viscosity=_viscosity(), flowrate=_flow(), pipe=_sized_pipe())["summary"]
    no_fluid = _run(density=_density(), viscosity=_viscosity(), flowrate=_flow(), pipe=_sized_pipe())["summary"]
    assert both["total_pressure_drop_Pa"] == no_fluid["total_pressure_drop_Pa"]
    assert both["total_head_m"] == pytest.approx(both["total_pressure_drop_Pa"] / (RHO * G), rel=1e-12)
    assert both["total_head_m"] == no_fluid["total_head_m"]


def test_sizing_head_uses_the_given_density_when_a_fluid_is_given_too():
    # Sizing needs the fluid for its recommended velocity range. Its head
    # read the fluid's density too, whatever density the pressure drop used.
    summary = _run(
        fluid=Water(), density=_density(), viscosity=_viscosity(), flowrate=_flow(),
        pipe=Pipe(name="P", length=Length(50, "m")),
    )["summary"]
    assert summary["total_pressure_drop_Pa"] > 0
    assert summary["total_head_m"] == pytest.approx(summary["total_pressure_drop_Pa"] / (RHO * G), rel=1e-12)


def test_network_sizing_head_uses_the_given_density_when_a_fluid_is_given_too():
    pipe = Pipe(name="U", length=Length(50, "m"))
    net = PipelineNetwork.series("SU", pipe)
    engine = PipelineEngine().fit(
        fluid=Water(), density=_density(), viscosity=_viscosity(), flowrate=_flow(), network=net
    )
    with contextlib.redirect_stdout(io.StringIO()):
        sizing = engine._solve_for_diameter_network(net, fluid=Water())
    sized = sizing.results["all_simulation_results"][0]["summary"]
    assert sized["total_pressure_drop_Pa"] > 0
    assert sized["total_head_m"] == pytest.approx(sized["total_pressure_drop_Pa"] / (RHO * G), rel=1e-12)


# ----------------------------------------------------------------------
# What is still refused, with the message it had
# ----------------------------------------------------------------------
def test_no_fluid_and_no_density_is_refused():
    with pytest.raises(ValueError, match="Provide 'density' or a 'fluid'"):
        _run(flowrate=_flow(), pipe=_sized_pipe())


def test_density_without_viscosity_is_refused():
    with pytest.raises(ValueError, match="Provide 'viscosity' or a 'fluid'"):
        _run(density=_density(), flowrate=_flow(), pipe=_sized_pipe())


def test_sizing_still_needs_a_fluid():
    # The recommended velocity range is looked up by the fluid's name.
    with pytest.raises(ValueError, match="fluid"):
        _run(density=_density(), viscosity=_viscosity(), flowrate=_flow(), pipe=Pipe(name="P", length=Length(50, "m")))
    with pytest.raises(ValueError, match="Fluid must be provided"):
        _run(
            density=_density(), viscosity=_viscosity(), flowrate=_flow(),
            network=PipelineNetwork.series("S", Pipe(name="P0", length=Length(25, "m"))),
        )
