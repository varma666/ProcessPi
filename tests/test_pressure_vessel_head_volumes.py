"""PressureVessel: volume of the conical and torispherical heads.

Reference vessel: inside diameter D = 2 m (R = 1 m), straight length 6 m.
The cylinder alone holds pi x 1^2 x 6 = 18.849556 m3. `_head_volume`
returns BOTH heads, without a straight flange, so every head volume below
is (vessel volume - cylinder) / 2.

Head shapes, the same ones `head_thickness` and `_head_surface_area` use:
    conical         half apex angle a (cone_half_angle), depth R / tan(a)
    torispherical   crown radius L (default the inside diameter),
                    knuckle radius 0.06 L

Checks:
    1. a numerical integration of the head meridian written here,
       V = Int pi p(x)^2 dx, independent of the formulas in the module
    2. hand calculations written out in the comments
    3. published figures:
       - Perry's Chemical Engineers' Handbook, 8th ed., Table 10-60
         "Volumes of Heads", p. 10-145: torispherical or ASME head with
         knuckle radius 0.06 L and L = Di, 0.0809 Di^3 (error 0.1%);
         conical, pi h (Di^2 + Di d + d^2) / 12
       - Crookston and Crookston, "Calculate Liquid Volumes in Tanks with
         Dished Heads", Chemical Engineering, September 2011, Table 3,
         p. 57: ASME F&D head 0.0809990 D^3 and 0.169338 D deep
         https://chemengonline.com/wp-content/uploads/2017/05/sept11_ep_sas2.pdf
"""

from math import asin, atan, cos, degrees, pi, radians, sqrt, tan

import pytest

from processpi.equipment import PressureVessel, PressureVesselEngine
from processpi.units import Length, Pressure, Temperature, Volume

R = 1.0
D = 2.0
LENGTH = 6.0
CYLINDER = pi * R ** 2 * LENGTH          # 18.849556 m3

CHANGED_HEADS = [
    ("torispherical", {}),
    ("torispherical", {"crown_radius": Length(1.0, "m")}),
    ("torispherical", {"crown_radius": Length(1.6, "m")}),
    ("torispherical", {"crown_radius": Length(3.0, "m")}),
    ("conical", {"cone_half_angle": 10}),
    ("conical", {"cone_half_angle": 12}),
    ("conical", {"cone_half_angle": 20}),
    ("conical", {"cone_half_angle": 30}),
]

UNCHANGED_HEADS = [
    ("flat", {}),
    ("ellipsoidal", {}),
    ("hemispherical", {}),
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


def _one_head(vessel):
    return (vessel.volume().value - CYLINDER) / 2.0


# ----------------------------------------------------------------------------
# Independent head meridian: inside radius p at a distance x from the tangent
# line, towards the apex of the head
# ----------------------------------------------------------------------------

def _torispherical(crown, knuckle, radius=R):
    # The knuckle centre is (radius - knuckle) from the axis, on the tangent
    # line. The crown centre is on the axis, (crown - knuckle) from the
    # knuckle centre, so it lies this far behind the tangent line
    # (Pythagoras):
    behind = sqrt((crown - knuckle) ** 2 - (radius - knuckle) ** 2)
    depth = crown - behind
    # The two arcs meet on the line through both centres.
    junction = knuckle * behind / (crown - knuckle)
    return behind, depth, junction


def _crown_of(extra):
    return extra["crown_radius"].value if "crown_radius" in extra else D


def _depth(head, extra):
    if head == "flat":
        return 0.0
    if head == "hemispherical":
        return R
    if head == "ellipsoidal":
        return R / 2.0
    if head == "conical":
        return R / tan(radians(extra["cone_half_angle"]))
    crown = _crown_of(extra)
    return _torispherical(crown, 0.06 * crown)[1]


def _radius_at(head, extra, x):
    if head == "hemispherical":
        return sqrt(max(0.0, R ** 2 - x ** 2))
    if head == "ellipsoidal":
        return R * sqrt(max(0.0, 1.0 - (x / (R / 2.0)) ** 2))
    if head == "conical":
        return max(0.0, R - x * tan(radians(extra["cone_half_angle"])))
    crown = _crown_of(extra)
    knuckle = 0.06 * crown
    behind, depth, junction = _torispherical(crown, knuckle)
    if x <= junction:
        return (R - knuckle) + sqrt(max(0.0, knuckle ** 2 - x ** 2))
    return sqrt(max(0.0, crown ** 2 - (x + behind) ** 2))


def _simpson(f, a, b, n=2000):
    if b <= a:
        return 0.0
    h = (b - a) / n
    total = f(a) + f(b)
    for i in range(1, n):
        total += (4 if i % 2 else 2) * f(a + i * h)
    return total * h / 3.0


def _integrated_head(head, extra):
    """Numerical volume of one head: Int pi p(x)^2 dx over its depth."""
    if head == "flat":
        return 0.0
    depth = _depth(head, extra)
    points = [0.0, depth]
    if head == "torispherical":
        # Split at the junction of the knuckle and the crown, where the
        # meridian changes from one arc to the other.
        crown = _crown_of(extra)
        points = [0.0, _torispherical(crown, 0.06 * crown)[2], depth]
    return sum(
        _simpson(lambda x: pi * _radius_at(head, extra, x) ** 2, lo, hi)
        for lo, hi in zip(points[:-1], points[1:])
    )


# ----------------------------------------------------------------------------
# Against the integrated meridian
# ----------------------------------------------------------------------------

@pytest.mark.parametrize("head, extra", CHANGED_HEADS + UNCHANGED_HEADS)
@pytest.mark.parametrize("vessel_type", ["horizontal", "vertical"])
def test_head_volume_is_the_integral_of_its_meridian(head, extra, vessel_type):
    vessel = _vessel(head_type=head, vessel_type=vessel_type, **extra)
    numeric = _integrated_head(head, extra)
    assert _one_head(vessel) == pytest.approx(numeric, rel=1e-9, abs=1e-12)
    assert vessel.volume().value == pytest.approx(CYLINDER + 2.0 * numeric, rel=1e-10)


@pytest.mark.parametrize("fraction", [0.1, 0.45, 0.8, 1.0])
def test_knuckle_volume_against_integration(fraction):
    # Knuckle of the default head: r = 0.12 m, centre 0.88 m from the axis.
    knuckle = 0.12
    w = fraction * knuckle
    numeric = _simpson(
        lambda x: pi * ((R - knuckle) + sqrt(max(0.0, knuckle ** 2 - x ** 2))) ** 2,
        0.0,
        w,
        n=20000,
    )
    # Simpson converges slowly at w = r, where the slope of the arc is
    # infinite, hence the looser tolerance there.
    tolerance = 1e-6 if fraction == 1.0 else 1e-10
    assert PressureVessel._knuckle_volume(R, knuckle, w) == pytest.approx(
        numeric, rel=tolerance
    )


def test_full_knuckle_by_pappus():
    # At w = r the knuckle is a cylinder of radius (R - r) and height r plus
    # a quarter disc of radius r turned around the axis. Pappus: the quarter
    # disc has an area pi r^2 / 4 and its centroid is 4 r / (3 pi) from its
    # corner, so
    #   V = pi (R - r)^2 r + 2 pi [(R - r) + 4 r / (3 pi)] pi r^2 / 4
    #     = pi 0.88^2 0.12 + pi^2 0.12^2 0.88 / 2 + 2 pi 0.12^3 / 3
    #     = 0.291940 + 0.062535 + 0.003619 = 0.358095 m3
    r = 0.12
    pappus = pi * (R - r) ** 2 * r + pi ** 2 * r ** 2 * (R - r) / 2.0 + 2.0 * pi * r ** 3 / 3.0
    assert pappus == pytest.approx(0.358095, abs=1e-6)
    assert PressureVessel._knuckle_volume(R, r, r) == pytest.approx(pappus, rel=1e-12)
    assert PressureVessel._knuckle_volume(R, r, 0.0) == 0.0


# ----------------------------------------------------------------------------
# Conical head
# ----------------------------------------------------------------------------

def test_conical_head_volumes_by_hand():
    # One head, R = 1 m: pi R^3 / (3 tan a)
    #   10 degrees  pi / (3 x 0.176327) = 5.938952 m3
    #   20 degrees  pi / (3 x 0.363970) = 2.877152 m3
    #   30 degrees  pi / (3 x 0.577350) = 1.813799 m3
    # Vessel = 18.849556 + 2 heads.
    # Was 19.896753 m3 at every cone angle: pi R^3 / 6 = 0.523599 m3 per
    # head, a cone only R / 2 deep (half apex angle atan(2) = 63.4 degrees).
    expected = {10: 30.727461, 20: 24.603859, 30: 22.477155}
    per_head = {10: 5.938952, 20: 2.877152, 30: 1.813799}
    for angle, total in expected.items():
        vessel = _vessel(head_type="conical", cone_half_angle=angle)
        assert _one_head(vessel) == pytest.approx(per_head[angle], abs=1e-6)
        assert vessel.volume().value == pytest.approx(total, abs=2e-6)
        assert vessel.design()["internal_volume"].value == pytest.approx(total, abs=2e-6)


def test_conical_head_volume_depends_on_the_cone_angle():
    volumes = [
        _vessel(head_type="conical", cone_half_angle=angle).volume().value
        for angle in (10, 20, 30)
    ]
    # A sharper cone is deeper and holds more.
    assert volumes[0] > volumes[1] > volumes[2]
    # Halving tan(a) doubles the depth and the head volume.
    sharp = _one_head(_vessel(head_type="conical", cone_half_angle=14.0))
    blunt_angle = degrees(atan(2.0 * tan(radians(14.0))))    # 26.5034 degrees
    assert blunt_angle == pytest.approx(26.5034, abs=1e-4)
    blunt = _one_head(_vessel(head_type="conical", cone_half_angle=blunt_angle))
    assert sharp == pytest.approx(2.0 * blunt, rel=1e-9)


@pytest.mark.parametrize("angle", [10, 20, 30])
def test_conical_head_matches_perry_table_10_60(angle):
    # Perry 8th ed., Table 10-60, p. 10-145, conical (truncated cone):
    #   V = pi h (Di^2 + Di d + d^2) / 12, h the height, d the small end.
    # A head that closes the vessel has d = 0 and h = R / tan(a).
    h = R / tan(radians(angle))
    d = 0.0
    perry = pi * h * (D ** 2 + D * d + d ** 2) / 12.0
    vessel = _vessel(head_type="conical", cone_half_angle=angle)
    assert _one_head(vessel) == pytest.approx(perry, rel=1e-12)


# ----------------------------------------------------------------------------
# Torispherical head
# ----------------------------------------------------------------------------

def test_torispherical_head_volume_by_hand():
    # L = D = 2 m, knuckle r = 0.06 L = 0.12 m, R = 1 m.
    # sin b = (R - r) / (L - r) = 0.88 / 1.88 = 0.468085 -> cos b = 0.883683
    # crown cap height h = L (1 - cos b) = 0.232633 m
    # knuckle depth    w = r cos b       = 0.106042 m, head 0.338675 m deep
    # crown cap  pi h^2 (3 L - h) / 3 = 0.326851 m3
    # knuckle    pi {(0.88^2 + 0.12^2) w - w^3 / 3
    #                + 0.88 [w sqrt(r^2 - w^2) + r^2 asin(w / r)]}
    #          = pi {0.083646 - 0.000397 + 0.018974} = 0.321141 m3
    # head 0.647992 m3, vessel 18.849556 + 2 x 0.647992 = 20.145540 m3.
    # Was pi R^3 / 4 = 0.785398 m3 per head (0.0982 D^3), 20.420352 m3.
    vessel = _vessel(head_type="torispherical")
    assert _one_head(vessel) == pytest.approx(0.647992, abs=1e-6)
    assert vessel.volume().value == pytest.approx(20.145540, abs=2e-6)
    assert vessel.design()["internal_volume"].value == pytest.approx(20.145540, abs=2e-6)


@pytest.mark.parametrize("diameter", [0.5, 2.0, 3.2])
def test_torispherical_head_matches_the_published_coefficient(diameter):
    vessel = _vessel(head_type="torispherical", diameter=Length(diameter, "m"))
    cylinder = pi * (diameter / 2.0) ** 2 * LENGTH
    coefficient = (vessel.volume().value - cylinder) / 2.0 / diameter ** 3
    # Crookston and Crookston (2011), Table 3: ASME F&D head (crown radius
    # D, knuckle radius 0.06 D), C = 0.0809990.
    assert coefficient == pytest.approx(0.0809990, abs=5e-8)
    # Perry 8th ed., Table 10-60: 0.0809 Di^3, printed to four decimals.
    assert coefficient == pytest.approx(0.0809, abs=1e-4)
    # The old factor, pi R^3 / 4 per head, is pi / 32 = 0.0982 D^3.
    assert coefficient < 0.9 * pi / 32.0


def test_integrated_meridian_is_the_published_head():
    # The meridian integrated in this file is the published one: Crookston
    # and Crookston (2011), Table 2 and Table 3, ASME F&D head, depth
    # 0.1693376137 D, of which the crown is 0.1163166103 D.
    behind, depth, junction = _torispherical(D, 0.06 * D)
    assert depth / D == pytest.approx(0.1693376137, abs=1e-10)
    assert (depth - junction) / D == pytest.approx(0.1163166103, abs=1e-10)
    assert _integrated_head("torispherical", {}) / D ** 3 == pytest.approx(
        0.0809990, abs=5e-8
    )


@pytest.mark.parametrize(
    "dish, knuckle, published",
    [
        (1.000, 0.06, 0.0809990),    # ASME F&D
        (0.800, 0.10, 0.1098840),    # ASME 80/10 F&D
        (0.800, 0.06, 0.0945365),    # ASME 80/6 F&D
    ],
)
def test_cap_plus_knuckle_reproduces_published_heads(dish, knuckle, published):
    # Crookston and Crookston (2011), Table 3: head volume / D^3 for a crown
    # radius dish x D and a knuckle radius knuckle x D. The module fixes the
    # knuckle at 0.06 L, so the other rows are built here from the same two
    # pieces `_head_volume` adds: the crown cap and `_knuckle_volume`.
    crown = dish * D
    r = knuckle * D
    beta = asin((R - r) / (crown - r))
    h = crown * (1.0 - cos(beta))
    cap = pi * h ** 2 * (3.0 * crown - h) / 3.0
    head = cap + PressureVessel._knuckle_volume(R, r, r * cos(beta))
    assert head / D ** 3 == pytest.approx(published, abs=5e-8)


def test_torispherical_head_with_a_crown_radius():
    # crown_radius = R makes the knuckle angle zero: a hemisphere.
    as_hemisphere = _vessel(head_type="torispherical", crown_radius=Length(R, "m"))
    assert _one_head(as_hemisphere) == pytest.approx(2.0 * pi * R ** 3 / 3.0, rel=1e-12)
    # L = 1.6 m (r = 0.096 m): 0.719645 m3 per head, from the integration.
    tighter = _vessel(head_type="torispherical", crown_radius=Length(1.6, "m"))
    assert _one_head(tighter) == pytest.approx(0.719645, abs=1e-6)
    assert _one_head(tighter) > _one_head(_vessel(head_type="torispherical"))
    # Was the same 20.420352 m3 for every crown radius.
    assert tighter.volume().value != pytest.approx(
        _vessel(head_type="torispherical").volume().value, rel=1e-3
    )


@pytest.mark.parametrize("crown", [0.9, 20.0])
def test_impossible_crown_radius_is_refused(crown):
    # 0.9 m: a sphere smaller than the vessel cannot close it.
    # 20 m: the knuckle, 0.06 x 20 = 1.2 m, would be larger than the 1 m
    # radius of the vessel.
    vessel = _vessel(head_type="torispherical", crown_radius=Length(crown, "m"))
    with pytest.raises(ValueError, match="crown_radius"):
        vessel.volume()


# ----------------------------------------------------------------------------
# What follows the head volume
# ----------------------------------------------------------------------------

def test_volume_check_uses_the_corrected_volume():
    # 21 m3 required. A 30 degree cone gives 22.477155 m3, enough; the old
    # 19.896753 m3 failed the check.
    vessel = _vessel(head_type="conical", cone_half_angle=30, volume=Volume(21, "m3"))
    result = vessel.design()
    assert result["volume_check"] is True
    assert result["volume_margin"].value == pytest.approx(1.477155, abs=2e-6)
    assert result["volume_margin_percent"] == pytest.approx(7.034070, abs=1e-5)


def test_engine_reports_the_corrected_volume():
    engine = PressureVesselEngine().fit(
        design_pressure=Pressure(10, "bar"),
        design_temperature=Temperature(150, "C"),
        diameter=Length(D, "m"),
        length=Length(LENGTH, "m"),
        material="SA516-70",
        joint_efficiency=0.85,
        head_type="torispherical",
    )
    results = engine.run()
    assert results["internal_volume"].value == pytest.approx(20.145540, abs=2e-6)
    # Was "Internal volume     : 20.42 m3".
    assert "Internal volume     : 20.15 m3" in results.summary()


# ----------------------------------------------------------------------------
# Heads that do not change
# ----------------------------------------------------------------------------

def test_other_heads_and_the_sphere_are_bit_identical():
    # The exact expressions of the module before the change, compared with
    # == and not with a tolerance.
    assert _vessel(head_type="flat").volume().value == pi * R ** 2 * LENGTH + 0.0 * pi * R ** 3
    assert _vessel(head_type="ellipsoidal").volume().value == (
        pi * R ** 2 * LENGTH + 2.0 / 3.0 * pi * R ** 3
    )
    assert _vessel(head_type="2:1 ellipsoidal").volume().value == (
        pi * R ** 2 * LENGTH + 2.0 / 3.0 * pi * R ** 3
    )
    assert _vessel(head_type="hemispherical").volume().value == (
        pi * R ** 2 * LENGTH + 4.0 / 3.0 * pi * R ** 3
    )
    assert _vessel().volume().value == pi * R ** 2 * LENGTH + 2.0 / 3.0 * pi * R ** 3
    assert _vessel(vessel_type="spherical").volume().value == 4.0 / 3.0 * pi * R ** 3


@pytest.mark.parametrize("head, extra", UNCHANGED_HEADS)
@pytest.mark.parametrize("diameter, length", [(0.8, 2.5), (2.0, 6.0), (3.7, 11.3)])
def test_unchanged_heads_at_other_sizes(head, extra, diameter, length):
    factor = {"flat": 0.0, "ellipsoidal": 2.0 / 3.0, "hemispherical": 4.0 / 3.0}[head]
    radius = diameter / 2.0
    vessel = _vessel(
        head_type=head,
        diameter=Length(diameter, "m"),
        length=Length(length, "m"),
        **extra,
    )
    assert vessel.volume().value == (
        pi * radius ** 2 * length + factor * pi * radius ** 3
    )
    assert vessel.design()["internal_volume"].value == vessel.volume().value
