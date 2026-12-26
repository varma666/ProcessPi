"""A design reports one tube count, and every number in it belongs to that count.

`_check_velocities` moves the tube passes when the tube velocity is outside its
band. The count that comes in is a multiple of the passes that come in, not
always of the passes the check moves to: 404 tubes are 50.5 tubes per pass in
8 passes. Since 1003354 the count was rounded up to the new passes only after
the check had returned, so the pass went on with the tube velocity, the shell
diameter and the shell velocity of the count before rounding (and the Reynolds
numbers, film coefficients, U and pressure drops worked out from them) while
the design reported the count after it.

A result showed it whenever the loop stopped on a pass that had moved the
passes. Hot water heating benzene, Bell-Delaware, U specified at 575 W/m2K
reported 408 tubes in 8 passes with the numbers of 404 tubes:

                          reported     of the reported 408 tubes
    tube velocity         1.12605      1.11501   m/s
    shell diameter        0.64826      0.65066   m
    shell velocity        0.57686      0.57263   m/s
    tube Reynolds number  46062        45611
    h_tube                6652.4       6600.2    W/m2K

The count is now rounded inside the check, so these tests recompute the
reported numbers by hand from the reported count, passes and tube and compare.
"""

import contextlib
import io
import math

import pytest

from processpi.components import Benzene, Toluene, Water
from processpi.equipment.heatexchangers import HeatExchangerEngine
from processpi.equipment.heatexchangers.shell_and_tube import (
    _BUNDLE_CONSTANTS,
    ShellAndTubeHX,
)
from processpi.streams import MaterialStream
from processpi.units import (
    HeatTransferCoefficient,
    MassFlowRate,
    Pressure,
    Temperature,
)


def _value(x):
    return float(getattr(x, "value", x))


def _streams(hot, cold, hot_kg_h, cold_kg_h, hot_t, hot_out_t, cold_t, cold_out_k=None):
    cold_out = {} if cold_out_k is None else {"temperature": Temperature(cold_out_k, "K")}
    return dict(
        hot_in=MaterialStream("hot_in", component=hot(), temperature=Temperature(hot_t, "C"),
                              mass_flow=MassFlowRate(hot_kg_h, "kg/h")),
        hot_out=MaterialStream("hot_out", component=hot(), temperature=Temperature(hot_out_t, "C")),
        cold_in=MaterialStream("cold_in", component=cold(), temperature=Temperature(cold_t, "C"),
                               mass_flow=MassFlowRate(cold_kg_h, "kg/h")),
        cold_out=MaterialStream("cold_out", component=cold(), **cold_out),
    )


def _u(value):
    return HeatTransferCoefficient(value, "W/m2K")


# name: (streams, method, specs, tube count, tube passes).
# In each of these designs the velocity check moves the tube passes to a pass
# count the tubes do not divide into, on the pass the loop stopped on while
# the count was still rounded after the check.
CASES = {
    # 404 tubes sized for 4 passes; too slow, so 8 passes, which 404 does not
    # divide into: 408. The loop stops on this first pass (U within 1% of 575).
    "water heats benzene, Bell, U specified": (
        (Water, Benzene, 40000.0, 60000.0, 90, 60, 15), "bell_delaware",
        dict(specified_U=_u(575), hot_corrosion_level="high"), 408, 8),
    # The benzene cooler of docs/examples started from 1100 W/m2K. Its last
    # pass sizes 174 tubes for 2 passes, moves to 4 passes: 176.
    "benzene cooler, Kern, U assumed 1100": (
        (Benzene, Water, 21000.0, 60500.0, 90, 30, 15), "kern",
        dict(assumed_U=_u(1100)), 176, 4),
    # 274 tubes for 2 passes, moved to 4 passes: 276. One pass.
    "water cools water, Kern": (
        (Water, Water, 60000.0, 90000.0, 80, 50, 20), "kern", {}, 276, 4),
    # 410 tubes for 2 passes, moved to 8 passes: 416. That was the only pass
    # (U 402.84, within 1% of 400, with the velocity of 410 tubes); with the
    # velocity of 416 tubes U is 393.56, 1.6% off, and a second pass confirms
    # the geometry.
    "toluene cooler, Bell, U specified": (
        (Toluene, Water, 30000.0, 45000.0, 100, 40, 20), "bell_delaware",
        dict(specified_U=_u(400)), 416, 8),
}


def _run(streams, method, mode="design", cold_out_k=None, **specs):
    engine = HeatExchangerEngine(method=method).fit(
        **_streams(*streams, cold_out_k=cold_out_k),
        shell_dp=Pressure(1, "bar"), tube_dp=Pressure(1, "bar"), mode=mode, **specs)
    with contextlib.redirect_stdout(io.StringIO()):
        return engine.run().data


def _design(name):
    streams, method, specs, tube_count, tube_passes = CASES[name]
    data = _run(streams, method, **specs)
    # The designs these cases were chosen for.
    assert (data["tube_count"], data["tube_passes"]) == (tube_count, tube_passes)
    return data


def _sides(name, data):
    """(tube side, shell side) as dicts of mass flow [kg/s], density and viscosity,
    from the inputs and the reported property basis."""
    streams = CASES[name][0]
    flow = {"hot": streams[2] / 3600.0, "cold": streams[3] / 3600.0}
    tube_side = data["assignment"]["tube_side"]
    shell_side = "cold" if tube_side == "hot" else "hot"

    def side(key):
        basis = data["property_basis"][key]
        return {"m_dot": flow[key], "density": basis["density_kg_m3"],
                "viscosity": basis["viscosity_Pa_s"]}

    return side(tube_side), side(shell_side)


def _tube_velocity_by_hand(data, tube):
    """v = m / (rho (N / Np) pi di^2 / 4): the flow through the tubes of one pass."""
    tubes_per_pass = data["tube_count"] / data["tube_passes"]
    flow_area = tubes_per_pass * math.pi * _value(data["tube_id"]) ** 2 / 4.0
    return tube["m_dot"] / (tube["density"] * flow_area)


def _smallest_shell_by_hand(data):
    """The smallest shell that holds the reported bundle.

    Bundle diameter Db = do (N / K1)^(1/n1) with the library's own table
    (`_BUNDLE_CONSTANTS`, Sinnott Table 12.4, triangular pitch) for the
    reported passes, plus the library's default bundle to shell clearance,
    the larger of 20 mm and 5% of Db. The table is not checked here; what is
    checked is that it was entered with the reported count and passes.
    """
    k1, n1 = _BUNDLE_CONSTANTS["triangular"][data["tube_passes"]]
    bundle = _value(data["tube_od"]) * (data["tube_count"] / k1) ** (1.0 / n1)
    return bundle + max(0.02, 0.05 * bundle)


def _kern_crossflow_area(shell_diameter, baffle_spacing, pitch, tube_od):
    """Kern: As = (Pt - do) Ds B / Pt."""
    return (pitch - tube_od) * shell_diameter * baffle_spacing / pitch


@pytest.mark.parametrize("name", CASES)
def test_reported_tube_velocity_is_that_of_the_reported_count_and_passes(name):
    data = _design(name)
    tube, _ = _sides(name, data)

    assert data["tube_count"] % data["tube_passes"] == 0
    assert _value(data["tube_velocity"]) == pytest.approx(
        _tube_velocity_by_hand(data, tube), rel=1e-9)


def test_tube_velocity_of_the_408_tubes_written_out():
    """The first case with its numbers written out.

    Water in the tubes: 40000 kg/h = 11.1111 kg/s at 971.800 kg/m3 (75 C mean).
    One 16 mm tube: pi 0.016^2 / 4 = 2.010619e-4 m2.
    408 tubes in 8 passes = 51 tubes per pass:
        v = 11.1111 / (971.800 x 51 x 2.010619e-4) = 1.11501 m/s
    The 404 tubes of before the rounding are 50.5 tubes per pass:
        v = 11.1111 / (971.800 x 50.5 x 2.010619e-4) = 1.12605 m/s
    which is what the design reported for its 408 tubes.
    """
    data = _design("water heats benzene, Bell, U specified")
    assert _value(data["tube_id"]) == pytest.approx(0.016)
    assert data["property_basis"]["hot"]["density_kg_m3"] == pytest.approx(971.800, abs=1e-3)

    assert _value(data["tube_velocity"]) == pytest.approx(1.11501, abs=1e-5)
    # Before: 1.1260544698457537 (the velocity of 404 tubes).
    assert _value(data["tube_velocity"]) != pytest.approx(1.12605, abs=1e-5)


@pytest.mark.parametrize("name", CASES)
def test_reported_shell_holds_the_bundle_of_the_reported_count(name):
    """The shell was the smallest one for the count before rounding, so it was
    too small for the bundle the design reported."""
    data = _design(name)
    smallest = _smallest_shell_by_hand(data)

    assert _value(data["shell_diameter"]) >= smallest * (1.0 - 1e-12)
    # In these four the shell velocity is not above its band in the smallest
    # shell, so the solver keeps that shell: the reported shell is exactly it.
    _, v_max = data["shell_velocity_band"]
    assert _value(data["shell_velocity"]) <= v_max
    assert _value(data["shell_diameter"]) == pytest.approx(smallest, rel=1e-9)


@pytest.mark.parametrize("name", CASES)
def test_reported_shell_velocity_is_that_of_the_shell_of_the_reported_bundle(name):
    data = _design(name)
    _, shell = _sides(name, data)
    tube_od = _value(data["tube_od"])
    pitch = 1.25 * tube_od
    shell_diameter = _smallest_shell_by_hand(data)
    baffle_spacing = 0.4 * shell_diameter

    assert _value(data["baffle_spacing"]) == pytest.approx(baffle_spacing, rel=1e-9)
    area = _kern_crossflow_area(shell_diameter, baffle_spacing, pitch, tube_od)
    assert _value(data["shell_velocity"]) == pytest.approx(
        shell["m_dot"] / (shell["density"] * area), rel=1e-9)


@pytest.mark.parametrize("name", CASES)
def test_tube_reynolds_number_is_that_of_the_reported_velocity(name):
    """Re = rho v di / mu with the velocity of the reported count. The film
    coefficient and the pressure drop are worked out from this number."""
    data = _design(name)
    tube, _ = _sides(name, data)
    reynolds = (tube["density"] * _tube_velocity_by_hand(data, tube)
                * _value(data["tube_id"]) / tube["viscosity"])

    traced = [step["value"] for step in data["calculation_trace"] if step["name"] == "Re_tube"]
    assert traced[-1] == pytest.approx(reynolds, rel=1e-9)


def _rate_reported_geometry(name, data):
    """rate() of the geometry a design reports. It needs a cold outlet; 25 C is
    feasible in all four cases, and the flow through the tubes does not depend
    on it."""
    streams, method, specs, _, _ = CASES[name]
    return _run(
        streams, method, mode="rate", cold_out_k=298.15,
        tube_od=_value(data["tube_od"]), tube_id=_value(data["tube_id"]),
        tube_length=_value(data["tube_length"]), tube_count=data["tube_count"],
        tube_passes=data["tube_passes"], shell_passes=data["shell_passes"],
        shell_diameter=_value(data["shell_diameter"]),
        baffle_spacing=_value(data["baffle_spacing"]),
        **{key: value for key, value in specs.items() if key == "hot_corrosion_level"})


@pytest.mark.parametrize("name", CASES)
def test_rating_the_reported_geometry_gives_the_reported_mass_velocity(name):
    """rate() is the other route to the tube side of a given geometry: it takes
    the count, the passes and the tube as inputs and never rounds anything.
    Fed the geometry the design reports, it must find the same mass velocity
    in the tubes, G = rho v = m / ((N / Np) pi di^2 / 4), whatever temperature
    each of the two evaluates the density at."""
    data = _design(name)
    rated = _rate_reported_geometry(name, data)
    side = data["assignment"]["tube_side"]
    assert rated["assignment"]["tube_side"] == side

    def mass_velocity(result):
        return _value(result["tube_velocity"]) * result["property_basis"][side]["density_kg_m3"]

    assert mass_velocity(rated) == pytest.approx(mass_velocity(data), rel=1e-9)


def test_rating_the_reported_geometry_gives_the_reported_tube_side_coefficient():
    """With the hot water in the tubes both of its temperatures are given, so
    the rating evaluates the tube-side properties where the design did, and
    the tube velocity and the tube-side film coefficient must be the same
    numbers. The design reported 1.12605 m/s and 6652.4 W/m2K for a geometry
    that rates at 1.11501 m/s and 6600.2 W/m2K."""
    name = "water heats benzene, Bell, U specified"
    data = _design(name)
    rated = _rate_reported_geometry(name, data)
    assert rated["property_basis"]["hot"] == data["property_basis"]["hot"]

    assert _value(rated["tube_velocity"]) == pytest.approx(_value(data["tube_velocity"]), rel=1e-12)
    assert _value(rated["h_tube"]) == pytest.approx(_value(data["h_tube"]), rel=1e-12)
    assert _value(data["h_tube"]) == pytest.approx(6600.2, abs=0.05)


def test_every_pass_of_the_iteration_has_the_velocity_of_its_own_count():
    """Not only the pass the loop stops on. The benzene cooler of docs/examples
    sizes 234 tubes for 2 passes on its first pass and moves to 4 passes: 236
    tubes. That pass went on with the velocity of 234 tubes, and its U set the
    area of the pass after it."""
    name = "benzene cooler, Kern, U assumed 1100"
    data = _run(CASES[name][0], "kern")
    tube, _ = _sides(name, data)
    tube_id = _value(data["tube_id"])

    history = data["geometry_history"]
    assert [key[0] for key in history] == [236, 208, 188, 180, 176, 176]
    assert [key[3] for key in history] == [4, 4, 4, 4, 4, 4]
    velocities = [step["value"] for step in data["calculation_trace"]
                  if step["name"] == "Tube velocity"]
    assert len(velocities) == len(history)
    for (tube_count, _, _, tube_passes), velocity in zip(history, velocities):
        flow_area = tube_count / tube_passes * math.pi * tube_id ** 2 / 4.0
        assert velocity == pytest.approx(tube["m_dot"] / (tube["density"] * flow_area), rel=1e-9)


# ----------------------------------------------------------------------------
# The velocity check itself
# ----------------------------------------------------------------------------

TUBE_OD = 0.019
TUBE_ID = 0.015
TUBE_PITCH = 1.25 * TUBE_OD


def _hx(cold_kg_h):
    """The benzene cooler of docs/examples with an adjustable water flow."""
    streams = _streams(Benzene, Water, 21000.0, cold_kg_h, 90, 30, 15)
    return ShellAndTubeHX(method="kern", specified_U=_u(575), shell_dp=Pressure(1, "bar"),
                          tube_dp=Pressure(1, "bar"), mode="design", **streams)


def _check(hx, tube_count, tube_passes):
    geometry = {"tube_od": TUBE_OD, "tube_id": TUBE_ID, "tube_pitch": TUBE_PITCH,
                "tube_count": tube_count, "tube_length": 3.0}
    hot, cold = hx._stream_props(hx.hot_in), hx._stream_props(hx.cold_in)
    with contextlib.redirect_stdout(io.StringIO()):
        out = hx._check_velocities(geometry, hot, cold, tube_passes, 1, 0.5)
    return out, hot, geometry


def test_velocity_check_rounds_the_count_to_the_passes_it_moves_to():
    """146 tubes in 2 passes are 73 tubes per pass: the 0.0072549 m3/s of benzene
    go through them at 0.0072549 / (73 x 1.767146e-4) = 0.562 m/s, below the
    1.0 to 2.5 m/s band, so the check moves to 4 passes. 146 is 36.5 tubes per
    pass in 4 passes: the count it returns is 148 (37 per pass), and the
    velocity and the shell it returns are those of 148 tubes."""
    hx = _hx(60500.0)
    (v_tube, v_shell, tube_count, shell_diameter, tube_passes), hot, geometry = _check(hx, 146, 2)
    q_vol = hot["m_dot"] / hot["density"]
    one_tube = math.pi * TUBE_ID ** 2 / 4.0
    assert q_vol == pytest.approx(0.0072549, rel=1e-5)
    assert one_tube == pytest.approx(1.767146e-4, rel=1e-6)

    assert tube_passes == 4
    # Before: 146 came back, and the caller rounded it to 148 afterwards.
    assert tube_count == 148
    assert geometry["tube_count"] == 146  # the caller's geometry is not touched
    assert v_tube == pytest.approx(q_vol / (37 * one_tube), rel=1e-12)
    assert v_tube == pytest.approx(1.1096, abs=1e-4)
    # Before: the velocity of 36.5 tubes per pass, 1.1248 m/s.
    assert v_tube != pytest.approx(q_vol / (36.5 * one_tube), rel=1e-6)

    # The shell velocity is inside its band in the smallest shell that holds
    # the bundle, so that shell is returned: the shell of 148 tubes, not 146.
    k1, n1 = _BUNDLE_CONSTANTS["triangular"][4]
    bundle = TUBE_OD * (148 / k1) ** (1.0 / n1)
    assert shell_diameter == pytest.approx(bundle + max(0.02, 0.05 * bundle), rel=1e-12)
    cold = hx._stream_props(hx.cold_in)
    area = _kern_crossflow_area(shell_diameter, 0.4 * shell_diameter, TUBE_PITCH, TUBE_OD)
    assert v_shell == pytest.approx(cold["m_dot"] / cold["density"] / area, rel=1e-12)
    assert 0.5 <= v_shell <= 1.5


def test_velocity_check_rounds_from_the_count_that_came_in():
    """Every move rounds the count that came in, not the count of the move
    before it, so the result does not depend on the pass counts tried on the
    way: the count reported for N tubes and Np passes is the smallest multiple
    of Np that is not below N, as it was before."""
    hx = _hx(60500.0)
    hot = hx._stream_props(hx.hot_in)
    one_tube = math.pi * TUBE_ID ** 2 / 4.0

    def velocity(tube_count, tube_passes):
        return hot["m_dot"] / hot["density"] / (tube_count / tube_passes * one_tube)

    # 186 tubes: 0.44 m/s in 2 passes, 0.87 in 4 (188 tubes), 1.32 in 6. 186
    # divides into 6 passes, so 186 it stays; rounding the 188 would give 192.
    (v_tube, _, tube_count, _, tube_passes), _, _ = _check(hx, 186, 2)
    assert velocity(186, 2) < velocity(188, 4) < 1.0
    assert (tube_count, tube_passes) == (186, 6)
    assert v_tube == pytest.approx(velocity(186, 6), rel=1e-12)

    # 254 tubes: 0.32 m/s in 2 passes, 0.64 in 4 (256 tubes), 0.95 in 6 (258),
    # 1.28 in 8: 256 tubes, not the 264 that rounding 256, then 258 would give.
    (v_tube, _, tube_count, _, tube_passes), _, _ = _check(hx, 254, 2)
    assert velocity(256, 4) < velocity(258, 6) < 1.0
    assert (tube_count, tube_passes) == (256, 8)
    assert v_tube == pytest.approx(velocity(256, 8), rel=1e-12)
    assert 1.0 <= v_tube <= 2.5


def test_velocity_check_leaves_a_count_that_fits_its_passes_alone():
    """Nothing to round when the passes do not move, or move to a pass count
    the tubes divide into."""
    hx = _hx(60500.0)
    for tube_count, tube_passes, expected_passes in ((64, 2, 2), (136, 2, 4), (240, 2, 6)):
        (v_tube, _, count_out, _, passes_out), hot, _ = _check(hx, tube_count, tube_passes)
        assert (count_out, passes_out) == (tube_count, expected_passes)
        flow_area = tube_count / passes_out * math.pi * TUBE_ID ** 2 / 4.0
        assert v_tube == pytest.approx(hot["m_dot"] / hot["density"] / flow_area, rel=1e-12)
        assert 1.0 <= v_tube <= 2.5
