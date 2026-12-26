"""`density` and `viscosity` given to PipelineEngine.fit() as bare numbers.

fit() reads other bare numbers in a unit it names, with a UserWarning: a
diameter in millimetres, a length in metres. `density` and `viscosity` had no
such rule:

    density=930.0      AttributeError: 'float' object has no attribute 'value'
    (with mass flow)   AttributeError: 'float' object has no attribute 'to'
    viscosity=9.1e-4   ran, read as Pa s by ReynoldsNumber, without a word

and an object of another unit class could slip through: a Pressure(930, "Pa")
given as the density was read as 930 kg/m3 and the head came out infinite.

fit() now reads a bare density in kg/m3 and a bare viscosity as a dynamic
viscosity in Pa s, the SI units, each with a UserWarning that names the unit,
and refuses anything that is neither the unit class nor a number.
"""

import contextlib
import io
import math
import warnings

import numpy as np
import pytest

from processpi.components import OrganicLiquid
from processpi.pipelines.engine import PipelineEngine
from processpi.pipelines.pipes import Pipe
from processpi.units import (
    Density, Diameter, Length, MassFlowRate, Pressure, Viscosity, VolumetricFlowRate
)

RHO = 930.0          # kg/m3
MU = 0.91e-3         # Pa s
BORE_2IN = 0.05248   # m, NPS 2 STD (ASME B36.10M)
Q_M3S = 5.4 / 3600.0


def _density():
    return Density(RHO, "kg/m3")


def _viscosity():
    return Viscosity(0.91, "cP")


def _flow():
    return VolumetricFlowRate(5.4, "m3/h")


def _pipe():
    return Pipe(name="P", length=Length(50, "m"), nominal_diameter=Diameter(2, "in"))


def _fit(**kwargs):
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        return PipelineEngine().fit(**kwargs)


def _run(**kwargs):
    with contextlib.redirect_stdout(io.StringIO()):
        return _fit(**kwargs).run().results


NUMBERS = [930.0, 930, np.float64(930.0)]
NUMBER_IDS = ["float", "int", "numpy"]


def _fit_recording(**kwargs):
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        engine = PipelineEngine().fit(**kwargs)
    return engine, [str(w.message) for w in caught if issubclass(w.category, UserWarning)]


def _summary(engine):
    with contextlib.redirect_stdout(io.StringIO()):
        return engine.run().results["summary"]


def _reference():
    return _run(density=_density(), viscosity=_viscosity(), flowrate=_flow(), pipe=_pipe())["summary"]


# ----------------------------------------------------------------------
# A bare number is read in the SI unit
# ----------------------------------------------------------------------
@pytest.mark.parametrize("bare", NUMBERS, ids=NUMBER_IDS)
def test_bare_density_is_read_in_kg_per_m3(bare):
    # Used to pass fit() and raise AttributeError in run().
    engine, _ = _fit_recording(density=bare, viscosity=_viscosity(), flowrate=_flow(), pipe=_pipe())
    assert isinstance(engine.data["density"], Density)
    assert engine.data["density"].to("kg/m3").value == pytest.approx(RHO, rel=1e-15)
    summary, reference = _summary(engine), _reference()
    for key in ("total_pressure_drop_Pa", "total_head_m"):
        assert summary[key] == pytest.approx(reference[key], rel=1e-12)


@pytest.mark.parametrize("bare", [0.00091, np.float64(0.00091)], ids=["float", "numpy"])
def test_bare_viscosity_is_read_in_pa_s(bare):
    engine, _ = _fit_recording(density=_density(), viscosity=bare, flowrate=_flow(), pipe=_pipe())
    assert isinstance(engine.data["viscosity"], Viscosity)
    assert engine.data["viscosity"].viscosity_type == "dynamic"
    assert engine.data["viscosity"].original_unit == "Pa·s"
    assert engine.data["viscosity"].value == pytest.approx(MU, rel=1e-15)          # .value is in Pa s
    assert engine.data["viscosity"].to("cP").original_value == pytest.approx(0.91, rel=1e-12)
    summary, reference = _summary(engine), _reference()
    for key in ("total_pressure_drop_Pa", "total_head_m"):
        assert summary[key] == pytest.approx(reference[key], rel=1e-12)


def test_both_bare_against_a_hand_calculation():
    # v = Q / (pi D^2 / 4) = 0.0015 / 2.16312e-3 = 0.69344 m/s
    # Re = rho v D / mu = 930 x 0.69344 x 0.05248 / 0.91e-3 = 37 192
    # dP = f (L / D) rho v^2 / 2, with the friction factor the engine reports.
    engine, _ = _fit_recording(density=930.0, viscosity=0.91e-3, flowrate=_flow(), pipe=_pipe())
    summary = _summary(engine)
    velocity = Q_M3S / (math.pi * BORE_2IN ** 2 / 4.0)
    assert velocity == pytest.approx(0.69344, rel=1e-4)
    assert float(summary["reynolds"].value) == pytest.approx(RHO * velocity * BORE_2IN / MU, rel=1e-9)
    assert float(summary["reynolds"].value) == pytest.approx(37192, rel=1e-4)
    friction = float(summary["friction_factor"].value)
    assert summary["total_pressure_drop_Pa"] == pytest.approx(
        friction * (50.0 / BORE_2IN) * RHO * velocity ** 2 / 2.0, rel=1e-9)
    assert summary["total_pressure_drop_Pa"] == pytest.approx(5267.305539109568, rel=1e-12)


def test_a_bare_viscosity_of_one_is_one_pa_s_and_not_one_centipoise():
    # 1 Pa s is 1000 cP: Re = 930 x 0.69344 x 0.05248 / 1 = 33.84, laminar,
    # f = 64 / Re. A reader who meant 1 cP gets a very different answer,
    # which is why the unit is named in a warning.
    engine, messages = _fit_recording(density=_density(), viscosity=1, flowrate=_flow(), pipe=_pipe())
    summary = _summary(engine)
    velocity = Q_M3S / (math.pi * BORE_2IN ** 2 / 4.0)
    reynolds = RHO * velocity * BORE_2IN / 1.0
    assert float(summary["reynolds"].value) == pytest.approx(reynolds, rel=1e-9)
    assert float(summary["friction_factor"].value) == pytest.approx(64.0 / reynolds, rel=1e-9)
    assert any("taken in Pa·s" in m for m in messages)


@pytest.mark.parametrize(
    "flow",
    [{"flowrate": VolumetricFlowRate(5.4, "m3/h")}, {"mass_flowrate": MassFlowRate(5022, "kg/h")}],
    ids=["flowrate", "mass_flowrate"],
)
def test_bare_density_with_a_fluid_given_too(flow):
    # 5022 kg/h / 930 kg/m3 = 5.4 m3/h, so both flows are the same case.
    # The mass flow path used to raise "'float' object has no attribute 'to'".
    fluid = OrganicLiquid(density=Density(800, "kg/m3"), viscosity=_viscosity())
    engine, _ = _fit_recording(fluid=fluid, density=930.0, pipe=_pipe(), **flow)
    summary, reference = _summary(engine), _reference()
    assert summary["flow_m3s"] == pytest.approx(Q_M3S, rel=1e-12)
    assert summary["total_pressure_drop_Pa"] == pytest.approx(reference["total_pressure_drop_Pa"], rel=1e-12)


def test_the_constructor_reads_it_too():
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        engine = PipelineEngine(density=930.0, viscosity=0.91e-3)
    assert engine.data["density"].to("kg/m3").value == pytest.approx(RHO, rel=1e-15)
    assert engine.data["viscosity"].to("Pa·s").value == pytest.approx(MU, rel=1e-15)


# ----------------------------------------------------------------------
# The user is told which unit was assumed
# ----------------------------------------------------------------------
def test_a_bare_density_warns_with_the_unit_it_was_read_in():
    _, messages = _fit_recording(density=930.0, viscosity=_viscosity(), flowrate=_flow(), pipe=_pipe())
    assert messages == [
        'PipelineEngine density was given as a bare number and is taken in kg/m3. '
        'Pass a Density to state the unit, e.g. Density(930, "kg/m3").'
    ]


def test_a_bare_viscosity_warns_with_the_unit_it_was_read_in():
    _, messages = _fit_recording(density=_density(), viscosity=0.00091, flowrate=_flow(), pipe=_pipe())
    assert messages == [
        'PipelineEngine viscosity was given as a bare number and is taken in Pa·s. '
        'Pass a Viscosity to state the unit, e.g. Viscosity(0.91, "cP").'
    ]


def test_the_warning_points_at_the_line_that_passed_the_number():
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        PipelineEngine().fit(density=930.0, viscosity=_viscosity(), flowrate=_flow(), pipe=_pipe())
    (warning,) = [w for w in caught if "density" in str(w.message)]
    assert warning.category is UserWarning
    assert warning.filename == __file__


def test_unit_objects_do_not_warn():
    _, messages = _fit_recording(density=_density(), viscosity=_viscosity(), flowrate=_flow(), pipe=_pipe())
    assert messages == []


# ----------------------------------------------------------------------
# Neither the unit class nor a number: refused by fit()
# ----------------------------------------------------------------------
def test_a_pressure_given_as_the_density_is_refused():
    # Used to run: 930 Pa was read as 930 kg/m3 for the pressure drop
    # (5267.3 Pa) and the head was inf.
    with pytest.raises(TypeError, match=r"density must be a Density .* not Pressure"):
        _fit(density=Pressure(930, "Pa"), viscosity=_viscosity(), flowrate=_flow(), pipe=_pipe())


def test_a_density_given_as_the_viscosity_is_refused():
    with pytest.raises(TypeError, match=r"viscosity must be a Viscosity .* not Density"):
        _fit(density=_density(), viscosity=Density(1, "kg/m3"), flowrate=_flow(), pipe=_pipe())


@pytest.mark.parametrize("value", ["930 kg/m3", True, [930.0]], ids=["str", "bool", "list"])
def test_a_density_that_is_not_a_number_is_refused(value):
    with pytest.raises(TypeError, match=r"density must be a Density .* or a number in kg/m3"):
        _fit(density=value, viscosity=_viscosity(), flowrate=_flow(), pipe=_pipe())


@pytest.mark.parametrize("value", ["0.91 cP", False], ids=["str", "bool"])
def test_a_viscosity_that_is_not_a_number_is_refused(value):
    with pytest.raises(TypeError, match=r"viscosity must be a Viscosity .* or a number in Pa·s"):
        _fit(density=_density(), viscosity=value, flowrate=_flow(), pipe=_pipe())


def test_the_message_says_what_to_pass_and_what_was_given():
    with pytest.raises(TypeError) as density_error:
        _fit(density="930 kg/m3", viscosity=_viscosity(), flowrate=_flow(), pipe=_pipe())
    message = str(density_error.value)
    assert 'Density(930, "kg/m3")' in message
    assert "not str ('930 kg/m3')" in message


def test_a_negative_bare_number_is_refused_by_the_unit_class():
    with pytest.raises(ValueError, match="Density must be a non-negative value"):
        _fit(density=-930.0, viscosity=_viscosity(), flowrate=_flow(), pipe=_pipe())
    with pytest.raises(ValueError, match="Viscosity must be a non-negative value"):
        _fit(density=_density(), viscosity=-0.00091, flowrate=_flow(), pipe=_pipe())


# ----------------------------------------------------------------------
# What is accepted, unchanged
# ----------------------------------------------------------------------
def test_density_and_viscosity_objects_run_as_before():
    # Values of the base branch for this call.
    summary = _run(density=_density(), viscosity=_viscosity(), flowrate=_flow(), pipe=_pipe())["summary"]
    assert summary["total_pressure_drop_Pa"] == pytest.approx(5267.305539109568, rel=1e-12)
    assert summary["total_head_m"] == pytest.approx(0.5775437480579003, rel=1e-12)


def test_any_unit_of_density_and_a_kinematic_viscosity_are_accepted():
    # 930 kg/m3 = 0.93 g/cm3, and nu = mu / rho = 0.91e-3 / 930
    # = 9.78495e-7 m2/s. Re = v D / nu.
    velocity = Q_M3S / (math.pi * BORE_2IN ** 2 / 4.0)
    reference = _run(density=_density(), viscosity=_viscosity(), flowrate=_flow(), pipe=_pipe())["summary"]
    summary = _run(
        density=Density(0.93, "g/cm3"), viscosity=Viscosity(MU / RHO, "m2/s"),
        flowrate=_flow(), pipe=_pipe(),
    )["summary"]
    assert float(summary["reynolds"].value) == pytest.approx(velocity * BORE_2IN / (MU / RHO), rel=1e-9)
    assert summary["total_pressure_drop_Pa"] == pytest.approx(reference["total_pressure_drop_Pa"], rel=1e-9)
    assert summary["total_head_m"] == pytest.approx(reference["total_head_m"], rel=1e-9)


def test_none_means_not_given():
    fluid = OrganicLiquid(density=_density(), viscosity=_viscosity())
    summary = _run(fluid=fluid, density=None, viscosity=None, flowrate=_flow(), pipe=_pipe())["summary"]
    assert summary["total_pressure_drop_Pa"] == pytest.approx(5267.305539109568, rel=1e-12)


def test_a_bare_flow_rate_is_still_read_in_m3_per_s():
    # The class docstring shows fit(fluid=water, flowrate=1.0): a bare flow
    # rate has a documented unit, and is not part of this change.
    summary = _run(density=_density(), viscosity=_viscosity(), flowrate=0.0015, pipe=_pipe())["summary"]
    assert summary["flow_m3s"] == pytest.approx(0.0015, rel=1e-12)
    assert summary["total_pressure_drop_Pa"] == pytest.approx(5267.305539109568, rel=1e-9)
