"""PressureVessel: liquid volume at a level.

Reference vessel: inside diameter 2 m (R = 1 m), straight length 6 m.
The cylinder alone holds pi x 1^2 x 6 = 18.849556 m3.

Head shapes, as the thickness formulas of the module assume them:
    hemispherical   depth R
    2:1 ellipsoidal depth R/2
    conical         half apex angle a, depth R / tan(a)
    torispherical   crown radius L (default the diameter), knuckle 0.06 L
    flat            no depth

The volume of the whole heads is tested in
test_pressure_vessel_head_volumes.py. Here every liquid volume is checked
against a numerical integration of the head meridian written in this file,
independent of the formulas in the module:
    vertical    V = Int pi p(x)^2 dx
    horizontal  V = Int A(x) dx, with the wetted area A of each circular
                slice itself integrated numerically across the slice
"""

from math import acos, asin, cos, pi, radians, sqrt, tan

import pytest

from processpi.equipment import PressureVessel, PressureVesselEngine
from processpi.units import Length, Pressure, Temperature

R = 1.0
D = 2.0
LENGTH = 6.0
CYLINDER = pi * R ** 2 * LENGTH          # 18.849556 m3

HEADS = [
    ("flat", {}),
    ("ellipsoidal", {}),
    ("hemispherical", {}),
    ("torispherical", {}),
    ("torispherical", {"crown_radius": Length(1.6, "m")}),
    ("conical", {"cone_half_angle": 30}),
    ("conical", {"cone_half_angle": 12}),
]


def _vessel(**overrides):
    values = {
        "design_pressure": Pressure(10, "bar"),
        "design_temperature": Temperature(150, "C"),
        "diameter": Length(D, "m"),
        "length": Length(LENGTH, "m"),
        "material": "SA516-70",
        "joint_efficiency": 0.85,
    }
    values.update(overrides)
    return PressureVessel(**values)


def _m3(vessel, level=None, **kwargs):
    if level is None:
        return vessel.volume().value
    return vessel.volume(Length(level, "m") if level > 0 else 0.0, **kwargs).value


# ----------------------------------------------------------------------------
# Independent head meridian: inside radius p at a distance x from the tangent
# line, towards the apex of the head
# ----------------------------------------------------------------------------

def _torispherical(extra):
    crown = extra["crown_radius"].value if "crown_radius" in extra else D
    knuckle = 0.06 * crown
    # The knuckle centre is (R - knuckle) from the axis on the tangent line.
    # The crown centre is on the axis, (crown - knuckle) from the knuckle
    # centre, so it lies this far behind the tangent line (Pythagoras):
    behind = sqrt((crown - knuckle) ** 2 - (R - knuckle) ** 2)
    depth = crown - behind
    # The two arcs meet on the line through both centres.
    junction = knuckle * behind / (crown - knuckle)
    return crown, knuckle, behind, depth, junction


def _depth(head, extra):
    if head == "flat":
        return 0.0
    if head == "hemispherical":
        return R
    if head == "ellipsoidal":
        return R / 2.0
    if head == "conical":
        return R / tan(radians(extra["cone_half_angle"]))
    return _torispherical(extra)[3]


def _radius_at(head, extra, x):
    if head == "hemispherical":
        return sqrt(max(0.0, R ** 2 - x ** 2))
    if head == "ellipsoidal":
        return R * sqrt(max(0.0, 1.0 - (x / (R / 2.0)) ** 2))
    if head == "conical":
        return max(0.0, R - x * tan(radians(extra["cone_half_angle"])))
    crown, knuckle, behind, depth, junction = _torispherical(extra)
    if x <= junction:
        return (R - knuckle) + sqrt(max(0.0, knuckle ** 2 - x ** 2))
    return sqrt(max(0.0, crown ** 2 - (x + behind) ** 2))


def _breaks(head, extra):
    depth = _depth(head, extra)
    if head == "torispherical":
        return [0.0, _torispherical(extra)[4], depth]
    return [0.0, depth]


def _simpson(f, a, b, n):
    if b <= a:
        return 0.0
    h = (b - a) / n
    total = f(a) + f(b)
    for i in range(1, n):
        total += (4 if i % 2 else 2) * f(a + i * h)
    return total * h / 3.0


def _head_between(head, extra, x_from, x_to, n=2000):
    """Numerical volume of one head between two planes across the axis."""
    if head == "flat":
        return 0.0
    total = 0.0
    points = _breaks(head, extra)
    for lo, hi in zip(points[:-1], points[1:]):
        a, b = max(lo, x_from), min(hi, x_to)
        total += _simpson(lambda x: pi * _radius_at(head, extra, x) ** 2, a, b, n)
    return total


def _slice_wetted_area(p, y, m=48):
    """Area of a circle of radius p below a height y above its centre,
    integrated numerically: Int 2 sqrt(p^2 - z^2) dz with z = p sin(t)."""
    if p <= 0.0 or y <= -p:
        return 0.0
    top = pi / 2.0 if y >= p else asin(y / p)
    return _simpson(lambda t: 2.0 * p * p * cos(t) ** 2, -pi / 2.0, top, m)


def _horizontal_heads(head, extra, level, n=600):
    """Numerical liquid volume of BOTH heads of a horizontal vessel."""
    if head == "flat":
        return 0.0
    y = level - R
    total = 0.0
    points = _breaks(head, extra)
    # The slices start (or stop) being cut by the liquid surface where the
    # head radius equals |y|. Split there, found by bisection, so that
    # Simpson's rule does not straddle the kink.
    lo, hi = 0.0, points[-1]
    if 0.0 < abs(y) < R:
        for _ in range(200):
            mid = (lo + hi) / 2.0
            if _radius_at(head, extra, mid) > abs(y):
                lo = mid
            else:
                hi = mid
        points = sorted(set(points + [lo]))
    for lo, hi in zip(points[:-1], points[1:]):
        total += _simpson(
            lambda x: _slice_wetted_area(_radius_at(head, extra, x), y), lo, hi, n
        )
    return 2.0 * total


# ----------------------------------------------------------------------------
# Inside height and the full vessel
# ----------------------------------------------------------------------------

@pytest.mark.parametrize("head, extra", HEADS)
def test_internal_height(head, extra):
    depth = _depth(head, extra)
    # Horizontal: the liquid level runs over the inside diameter.
    assert _vessel(head_type=head, **extra).internal_height().value == pytest.approx(D)
    # Vertical: bottom head, straight length, top head.
    upright = _vessel(head_type=head, vessel_type="vertical", **extra)
    assert upright.internal_height().value == pytest.approx(LENGTH + 2.0 * depth, rel=1e-12)


def test_internal_height_by_hand():
    # Vertical, R = 1 m, 6 m straight:
    #   flat            6 m
    #   ellipsoidal     6 + 2 x 0.5 = 7 m
    #   hemispherical   6 + 2 x 1.0 = 8 m
    #   conical 30      6 + 2 x 1 / tan(30) = 6 + 2 x 1.732051 = 9.464102 m
    #   torispherical   6 + 2 x 0.338675 = 6.677350 m
    #                   (0.169338 D deep: Crookston and Crookston, Chemical
    #                   Engineering, September 2011, Table 3)
    expected = [
        ("flat", {}, 6.0),
        ("ellipsoidal", {}, 7.0),
        ("hemispherical", {}, 8.0),
        ("conical", {"cone_half_angle": 30}, 9.464102),
        ("torispherical", {}, 6.677350),
    ]
    for head, extra, height in expected:
        upright = _vessel(head_type=head, vessel_type="vertical", **extra)
        assert upright.internal_height().value == pytest.approx(height, abs=1e-6)
    torispherical = _vessel(head_type="torispherical", vessel_type="vertical")
    assert (torispherical.internal_height().value - LENGTH) / 2.0 / D == pytest.approx(
        0.169338, abs=5e-7
    )


@pytest.mark.parametrize("head, extra", HEADS)
@pytest.mark.parametrize("vessel_type", ["horizontal", "vertical"])
def test_full_level_is_the_integrated_vessel(head, extra, vessel_type):
    # Filled to the top, the liquid is the whole vessel: the cylinder plus
    # both heads integrated numerically over their meridian.
    vessel = _vessel(head_type=head, vessel_type=vessel_type, **extra)
    numeric = CYLINDER + 2.0 * _head_between(head, extra, 0.0, _depth(head, extra))
    assert vessel.volume(vessel.internal_height()).value == pytest.approx(numeric, rel=1e-9)
    assert _m3(vessel) == pytest.approx(numeric, rel=1e-9)


# ----------------------------------------------------------------------------
# Limits
# ----------------------------------------------------------------------------

@pytest.mark.parametrize("head, extra", HEADS)
@pytest.mark.parametrize("vessel_type", ["horizontal", "vertical"])
def test_empty_and_full(head, extra, vessel_type):
    vessel = _vessel(head_type=head, vessel_type=vessel_type, **extra)
    top = vessel.internal_height()
    assert vessel.volume(0.0).value == 0.0
    assert vessel.volume(top).value == vessel.volume().value
    # Just under the top it is just under the total.
    nearly = vessel.volume(Length(top.value * (1 - 1e-3), "m")).value
    assert nearly < vessel.volume().value
    assert nearly == pytest.approx(vessel.volume().value, rel=2e-3)


@pytest.mark.parametrize("head, extra", HEADS)
def test_horizontal_half_level_is_half_the_volume(head, extra):
    vessel = _vessel(head_type=head, **extra)
    # Closed forms to rounding; the torispherical heads are integrated.
    tolerance = 1e-9 if head == "torispherical" else 1e-13
    assert _m3(vessel, R) == pytest.approx(_m3(vessel) / 2.0, rel=tolerance)
    for level in (0.1, 0.45, 0.8):
        assert _m3(vessel, level) + _m3(vessel, D - level) == pytest.approx(
            _m3(vessel), rel=1e-13
        )


@pytest.mark.parametrize("head, extra", HEADS)
def test_vertical_half_height_is_half_the_volume(head, extra):
    vessel = _vessel(head_type=head, vessel_type="vertical", **extra)
    half = vessel.internal_height().value / 2.0
    assert _m3(vessel, half) == pytest.approx(_m3(vessel) / 2.0, rel=1e-13)


@pytest.mark.parametrize("head, extra", HEADS)
@pytest.mark.parametrize("vessel_type", ["horizontal", "vertical"])
def test_volume_rises_with_the_level(head, extra, vessel_type):
    vessel = _vessel(head_type=head, vessel_type=vessel_type, **extra)
    top = vessel.internal_height().value
    volumes = [_m3(vessel, top * i / 40.0) for i in range(41)]
    assert all(b > a for a, b in zip(volumes[:-1], volumes[1:]))


# ----------------------------------------------------------------------------
# Vertical vessel against the integrated meridian
# ----------------------------------------------------------------------------

@pytest.mark.parametrize("head, extra", HEADS[1:])
@pytest.mark.parametrize("fraction", [0.02, 0.3, 0.75, 1.0])
def test_vertical_bottom_head(head, extra, fraction):
    vessel = _vessel(head_type=head, vessel_type="vertical", **extra)
    depth = _depth(head, extra)
    level = fraction * depth
    # Liquid to a height `level` above the apex of the bottom head.
    numeric = _head_between(head, extra, depth - level, depth)
    assert _m3(vessel, level) == pytest.approx(numeric, rel=1e-8)


@pytest.mark.parametrize("head, extra", HEADS)
@pytest.mark.parametrize("above_bottom_tangent", [0.0, 1.7, 6.0])
def test_vertical_cylinder_part(head, extra, above_bottom_tangent):
    vessel = _vessel(head_type=head, vessel_type="vertical", **extra)
    depth = _depth(head, extra)
    numeric = _head_between(head, extra, 0.0, depth) + pi * R ** 2 * above_bottom_tangent
    assert _m3(vessel, depth + above_bottom_tangent) == pytest.approx(numeric, rel=1e-9)
    # The same level given from the bottom tangent line.
    if above_bottom_tangent > 0:
        from_tangent = vessel.volume(Length(above_bottom_tangent, "m"), datum="tangent")
        assert from_tangent.value == pytest.approx(numeric, rel=1e-9)


@pytest.mark.parametrize("head, extra", HEADS[1:])
@pytest.mark.parametrize("fraction", [0.25, 0.6, 0.98])
def test_vertical_top_head(head, extra, fraction):
    vessel = _vessel(head_type=head, vessel_type="vertical", **extra)
    depth = _depth(head, extra)
    into_top = fraction * depth
    numeric = (
        _head_between(head, extra, 0.0, depth)
        + CYLINDER
        + _head_between(head, extra, 0.0, into_top)
    )
    assert _m3(vessel, depth + LENGTH + into_top) == pytest.approx(numeric, rel=1e-9)


def test_vertical_by_hand():
    # 2:1 ellipsoidal heads, R = 1 m, depth c = 0.5 m, head pi/3 = 1.047198 m3.
    vessel = _vessel(head_type="ellipsoidal", vessel_type="vertical")
    assert vessel.internal_height().value == pytest.approx(7.0)
    # 0.25 m, inside the bottom head: pi R^2 u^2 (3 c - u) / (3 c^2)
    #   = pi x 0.0625 x 1.25 / 0.75 = 0.327249 m3
    assert _m3(vessel, 0.25) == pytest.approx(0.327249, abs=1e-6)
    # 3.5 m = 3.0 m of cylinder: 1.047198 + pi x 3.0 = 10.471976 m3
    assert _m3(vessel, 3.5) == pytest.approx(10.471976, abs=1e-6)
    assert vessel.volume(Length(3.0, "m"), datum="tangent").value == pytest.approx(
        10.471976, abs=1e-6
    )
    # 6.75 m, 0.25 m under the top: 20.943951 - 0.327249 = 20.616702 m3
    assert _m3(vessel, 6.75) == pytest.approx(20.616702, abs=1e-6)
    # Conical bottom, 30 degrees, 1 m of liquid: pi tan(30)^2 x 1^3 / 3
    #   = pi / 9 = 0.349066 m3
    cone = _vessel(head_type="conical", cone_half_angle=30, vessel_type="vertical")
    assert _m3(cone, 1.0) == pytest.approx(0.349066, abs=1e-6)
    # Hemispherical bottom, 0.5 m: pi u^2 (3 R - u) / 3
    #   = pi x 0.25 x 2.5 / 3 = 0.654498 m3
    hemi = _vessel(head_type="hemispherical", vessel_type="vertical")
    assert _m3(hemi, 0.5) == pytest.approx(0.654498, abs=1e-6)


def test_vertical_vessel_no_longer_uses_the_horizontal_segment():
    # Flat heads, 1 m of liquid in a 2 m diameter vertical vessel is a
    # 1 m tall cylinder: pi x 1^2 x 1 = 3.141593 m3.
    # Was 9.424778 m3: the horizontal circular segment at mid-diameter
    # (half the vessel), three times too much.
    vessel = _vessel(head_type="flat", vessel_type="vertical")
    assert _m3(vessel, 1.0) == pytest.approx(3.141593, abs=1e-6)
    # A level above the diameter is valid in a vertical vessel.
    assert _m3(vessel, 4.5) == pytest.approx(pi * 4.5, rel=1e-12)


# ----------------------------------------------------------------------------
# Horizontal vessel against the integrated head slices
# ----------------------------------------------------------------------------

def _segment(level):
    # Area of the circle of radius R under a chord `level` above its bottom.
    return R ** 2 * acos((R - level) / R) - (R - level) * sqrt(2 * R * level - level ** 2)


@pytest.mark.parametrize("head, extra", HEADS)
@pytest.mark.parametrize("level", [0.04, 0.3, 0.75, 1.0, 1.2, 1.63, 1.97])
def test_horizontal_against_integrated_slices(head, extra, level):
    vessel = _vessel(head_type=head, **extra)
    heads = _m3(vessel, level) - _segment(level) * LENGTH
    numeric = _horizontal_heads(head, extra, level)
    assert heads == pytest.approx(numeric, rel=2e-6, abs=1e-9)


def test_horizontal_by_hand():
    # Level 0.5 m in the 2 m shell: R^2 acos(0.5) - 0.5 sqrt(0.75)
    #   = 1.047198 - 0.433013 = 0.614185 m2, x 6 m = 3.685110 m3
    assert _m3(_vessel(head_type="flat"), 0.5) == pytest.approx(3.685110, abs=1e-6)
    # Two hemispherical heads are a sphere: cap pi h^2 (3 R - h) / 3
    #   = pi x 0.25 x 2.5 / 3 = 0.654498 m3 -> 4.339608 m3
    # (Couper Table 18.6, p. 659: V = (pi/3) H^2 (1.5 D - H) for the pair)
    assert _m3(_vessel(head_type="hemispherical"), 0.5) == pytest.approx(4.339608, abs=1e-6)
    assert _m3(_vessel(head_type="hemispherical"), 0.5) - 3.685110 == pytest.approx(
        pi / 3.0 * 0.5 ** 2 * (1.5 * D - 0.5), abs=1e-6
    )
    # 2:1 ellipsoidal heads hold half of that: 0.327249 m3 -> 4.012359 m3
    assert _m3(_vessel(head_type="ellipsoidal"), 0.5) == pytest.approx(4.012359, abs=1e-6)
    # Conical heads, 30 degrees (H = 1.732051 m), a = R - h = 0.5 m,
    # s = sqrt(0.75) = 0.866025:
    #   (H / R) [acos(0.5) / 3 - (2/3)(0.5)(0.866025) + (0.125 / 3) ln(1.866025 / 0.5)]
    #   = 1.732051 x [0.349066 - 0.288675 + 0.054873] = 0.199643 m3 per head
    #   -> 3.685110 + 2 x 0.199643 = 4.084396 m3
    cone = _vessel(head_type="conical", cone_half_angle=30)
    assert _m3(cone, 0.5) == pytest.approx(4.084396, abs=2e-6)


def test_couper_example_18_5_shell_fraction():
    # Couper et al., Example 18.5 (p. 660): at H/D = 0.8,
    # theta = 2 arccos(1 - 1.6) = 4.4286 rad and the shell holds
    # V = (pi/4) D^2 L (1 / 2 pi)(theta - sin theta) = 0.6736 D^2 L.
    vessel = _vessel(head_type="flat")
    assert _m3(vessel, 0.8 * D) / (D ** 2 * LENGTH) == pytest.approx(0.6736, abs=5e-5)
    assert vessel.design()["internal_height"].value == pytest.approx(D)


def test_spherical_vessel_cap():
    # R = 1 m, level 0.5 m: pi h^2 (3 R - h) / 3 = 0.654498 m3.
    sphere = PressureVessel(
        design_pressure=Pressure(10, "bar"),
        diameter=Length(D, "m"),
        vessel_type="spherical",
    )
    assert sphere.internal_height().value == pytest.approx(D)
    assert _m3(sphere, 0.5) == pytest.approx(0.654498, abs=1e-6)
    assert _m3(sphere, R) == pytest.approx(_m3(sphere) / 2.0, rel=1e-13)
    assert sphere.volume(Length(D, "m")).value == _m3(sphere)


# ----------------------------------------------------------------------------
# Inputs
# ----------------------------------------------------------------------------

def test_level_range_and_datum():
    horizontal = _vessel(head_type="ellipsoidal")
    upright = _vessel(head_type="ellipsoidal", vessel_type="vertical")
    with pytest.raises(ValueError, match="vessel diameter"):
        horizontal.volume(Length(2.01, "m"))
    with pytest.raises(ValueError, match="between zero"):
        horizontal.volume(-0.01)
    # 7.0 m is the top of a vertical vessel with 0.5 m deep heads.
    assert upright.volume(Length(7.0, "m")).value == _m3(upright)
    with pytest.raises(ValueError, match="inside height"):
        upright.volume(Length(7.01, "m"))
    with pytest.raises(ValueError, match="inside height"):
        upright.volume(Length(6.6, "m"), datum="tangent")
    with pytest.raises(ValueError, match="datum"):
        upright.volume(Length(1, "m"), datum="top")
    with pytest.raises(ValueError, match="vertical"):
        horizontal.volume(Length(1, "m"), datum="tangent")


def test_design_reports_the_liquid_volume():
    # Docs vessel: ID 1.2 m, 4 m, ellipsoidal heads, half full.
    inputs = dict(
        design_pressure=Pressure(10, "bar"),
        design_temperature=Temperature(150, "C"),
        diameter=Length(1.2, "m"),
        length=Length(4, "m"),
        material="SA516-70",
        joint_efficiency=0.85,
        head_type="ellipsoidal",
    )
    plain = PressureVesselEngine().fit(**inputs).run()
    assert plain["liquid_volume"] is None
    assert plain["liquid_level"] is None
    assert plain["liquid_fill_fraction"] is None
    assert "Liquid volume" not in plain.summary()

    results = PressureVesselEngine().fit(liquid_level=Length(0.6, "m"), **inputs).run()
    # Total: pi x 0.36 x 4 + (2/3) pi x 0.216 = 4.523893 + 0.452389 = 4.976283 m3
    assert results["internal_volume"].value == pytest.approx(4.976283, abs=1e-6)
    assert results["liquid_volume"].value == pytest.approx(4.976283 / 2.0, abs=1e-6)
    assert results["liquid_fill_fraction"] == pytest.approx(0.5, rel=1e-12)
    assert results["liquid_level"].value == pytest.approx(0.6)
    assert results["liquid_level_datum"] == "bottom"
    assert "Liquid volume       : 2.488 m3 at a level of 0.6 m (50% full)" in results.summary()

    with pytest.raises(ValueError, match="vessel diameter"):
        PressureVesselEngine().fit(liquid_level=Length(1.3, "m"), **inputs).run()

    upright = PressureVesselEngine().fit(
        vessel_type="vertical",
        liquid_level=Length(2.0, "m"),
        liquid_level_datum="tangent",
        **inputs,
    ).run()
    # Bottom head pi R^3 / 3 = 0.226195 m3, plus pi x 0.36 x 2.0 = 2.261947 m3.
    assert upright["liquid_volume"].value == pytest.approx(2.488141, abs=1e-6)
    assert upright["internal_height"].value == pytest.approx(4.6)
    assert upright["liquid_level_datum"] == "tangent"
