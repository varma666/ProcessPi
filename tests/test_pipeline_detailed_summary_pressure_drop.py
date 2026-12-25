# tests/test_pipeline_detailed_summary_pressure_drop.py
"""
The "Pressure Drop" column of `PipelineResults.detailed_summary()` for a
single pipe of a given size.

`PipelineEngine` reports the drop of a rated single pipe under the key
`total_dp`. `detailed_summary()` looked for `pressure_drop`,
`pressure_drop_Pa` and `dp_Pa` only, found none and printed 0, while
`summary()` of the same result printed the right total. A sized pipe (key
`pressure_drop`) and the pipes of a network (key `pressure_drop_Pa`) were
printed correctly.

The case is laminar, so the drop has an exact hand calculation: the
Hagen-Poiseuille equation, Perry's Chemical Engineers' Handbook, 8th ed.,
Eq. (6-36), p. 6-10, Q = pi dP D^4 / (128 mu L) for Re <= 2100. With
Q = v pi D^2 / 4 it reads dP = 32 mu L v / D^2.

    oil, 900 kg/m3, 100 cP, 10 m3/h in 100 m of NPS 4 STD pipe (bore 102.26 mm)
    v  = (10 / 3600) / (pi / 4 * 0.10226^2)   = 0.33822 m/s
    Re = 900 * 0.33822 * 0.10226 / 0.1        = 311.3     (laminar)
    dp = 32 * mu * L * v / D^2
       = 32 * 0.1 * 100 * 0.33822 / 0.10226^2 = 10 349.9 Pa
"""

import math

import pytest

from processpi.components import Water
from processpi.pipelines.engine import PipelineEngine
from processpi.pipelines.fittings import Fitting
from processpi.pipelines.network import PipelineNetwork
from processpi.pipelines.pipes import Pipe
from processpi.units import (
    Density,
    Diameter,
    Length,
    Pressure,
    Viscosity,
    VolumetricFlowRate,
)

BORE_M = 0.10226          # NPS 4 STD in the library's pipe table: 114.3 - 2 * 6.02 mm
VELOCITY = (10 / 3600) / (math.pi / 4 * BORE_M**2)
HAGEN_POISEUILLE_PA = 32 * 0.1 * 100 * VELOCITY / BORE_M**2


def _fit(**kwargs):
    return PipelineEngine().fit(
        density=Density(900, "kg/m3"),
        viscosity=Viscosity(100, "cP"),
        flowrate=VolumetricFlowRate(10, "m3/h"),
        **kwargs,
    )


def _pressure_drop_column(text):
    """{component name: the number in the "Pressure Drop" column} of the table."""
    rows = [
        [cell.strip() for cell in line.strip().strip("|").split("|")]
        for line in text.splitlines()
        if line.startswith("|")
    ]
    header = rows[0]
    column = header.index("Pressure Drop")
    return {row[0]: float(row[column]) for row in rows[1:]}


def test_hand_calculation():
    assert VELOCITY == pytest.approx(0.33822, rel=1e-4)
    assert HAGEN_POISEUILLE_PA == pytest.approx(10349.9, rel=1e-5)


def test_rated_single_pipe_shows_its_pressure_drop(capsys):
    results = _fit(length=Length(100, "m"), nominal_diameter=Diameter(4, "in")).run()
    capsys.readouterr()

    results.detailed_summary()
    drops = _pressure_drop_column(capsys.readouterr().out)

    # Was 0.
    assert drops == {"Main Pipe": pytest.approx(HAGEN_POISEUILLE_PA, rel=1e-4)}
    # The same number summary() reports for the pipe.
    total = results.results["summary"]["total_pressure_drop_Pa"]
    assert total == pytest.approx(HAGEN_POISEUILLE_PA, rel=1e-6)
    assert drops["Main Pipe"] == pytest.approx(total, rel=1e-4)


def test_rated_pipe_object_shows_its_pressure_drop(capsys):
    pipe = Pipe("L-101", nominal_diameter=Diameter(4, "in"), length=Length(100, "m"))
    results = _fit(pipe=pipe).run()
    capsys.readouterr()

    results.detailed_summary()
    drops = _pressure_drop_column(capsys.readouterr().out)

    assert drops == {"L-101": pytest.approx(HAGEN_POISEUILLE_PA, rel=1e-4)}


def test_the_drop_shown_includes_the_fittings(capsys):
    results = _fit(
        length=Length(100, "m"),
        nominal_diameter=Diameter(4, "in"),
        fittings=[Fitting("standard_elbow_90_deg", quantity=2)],
    ).run()
    capsys.readouterr()

    results.detailed_summary()
    drops = _pressure_drop_column(capsys.readouterr().out)

    # The pipe's total: friction (the hand calculation) plus its two elbows.
    component = results.results["components"][0]
    major = component["major_dp"].to("Pa").value
    minor = component["minor_dp"].to("Pa").value
    assert major == pytest.approx(HAGEN_POISEUILLE_PA, rel=1e-6)
    assert minor > 0
    assert drops["Main Pipe"] == pytest.approx(major + minor, rel=1e-4)
    assert drops["Main Pipe"] == pytest.approx(
        results.results["summary"]["total_pressure_drop_Pa"], rel=1e-4
    )


def test_network_pipes_are_shown_as_before(capsys):
    """A network reports `pressure_drop_Pa` beside `total_dp`; nothing changes."""
    net = PipelineNetwork.series(
        "N",
        Pipe("A", nominal_diameter=Diameter(4, "in"), length=Length(100, "m")),
        Pipe("B", nominal_diameter=Diameter(4, "in"), length=Length(50, "m")),
    )
    results = _fit(network=net).run()
    capsys.readouterr()

    results.detailed_summary()
    drops = _pressure_drop_column(capsys.readouterr().out)

    assert drops == {
        "A": pytest.approx(HAGEN_POISEUILLE_PA, rel=1e-4),
        "B": pytest.approx(HAGEN_POISEUILLE_PA / 2, rel=1e-4),
    }


def test_sized_pipe_is_shown_as_before(capsys):
    """A sized pipe reports `pressure_drop`, which was already read."""
    results = PipelineEngine().fit(
        fluid=Water(),
        flowrate=VolumetricFlowRate(50, "m3/h"),
        length=Length(100, "m"),
        available_dp=Pressure(0.5, "bar"),
    ).run()
    capsys.readouterr()

    results.detailed_summary()
    drops = _pressure_drop_column(capsys.readouterr().out)

    component = results.results["components"][0]
    shown = component["pressure_drop"].to("Pa").value
    assert 0 < shown <= 50000.0
    assert drops == {"Main Pipe": pytest.approx(shown, rel=1e-4)}
