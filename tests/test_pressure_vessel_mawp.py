"""Maximum allowable working pressure (MAWP) of the thickness provided.

Definition (46 CFR 54.10-5, "reproduces UG-98"): the MAWP of a vessel is
the least of the values found for its parts, and the pressure of a part is
found by the design formulas with the corrosion allowance left out.

Each part's pressure is the module's own thickness formula solved for P.
The same pressure forms are printed in Couper, Penney, Fair and Walas,
"Chemical Process Equipment: Selection and Design", 2nd ed. (2005),
Table 18.4, p. 658 (column "Pressure p"):

    cylindrical shell            S E t / (R + 0.6 t)
    torispherical, r/L = 0.06    S E t / (0.885 L + 0.1 t)
    ellipsoidal, h = D/4         2 S E t / (D + 0.2 t)
    hemispherical head or shell  2 S E t / (R + 0.2 t)
    conical, a <= 30 deg         2 S E t cos a / (D + 1.2 t cos a)

Reference case (as in the other vessel tests): ID 2000 mm, 6 m straight
length, 10 bar, 150 C, SA516-70, E = 0.85, corrosion allowance 3 mm.
S = 20.0 ksi (150 C = 302 F, the 400 F column), so
S E = 20000 psi x 6894.757293168 Pa/psi x 0.85 = 117.210874 MPa.
"""

from math import cos, radians

import pytest

from processpi.equipment import PressureVessel, PressureVesselEngine
from processpi.units import Length, Pressure, Temperature

PSI = 6894.757293168
SE = 20000.0 * PSI * 0.85          # 117 210 874 Pa
R = 1.0                            # inside radius, m
D = 2.0                            # inside diameter, m


def _inputs(**overrides):
    values = {
        "design_pressure": Pressure(10, "bar"),
        "design_temperature": Temperature(150, "C"),
        "diameter": Length(2, "m"),
        "length": Length(6, "m"),
        "material": "SA516-70",
        "joint_efficiency": 0.85,
        "corrosion_allowance": Length(3, "mm"),
    }
    values.update(overrides)
    return values


def _vessel(**overrides):
    return PressureVessel(**_inputs(**overrides))


def _bar(pressure):
    return pressure.to("bar").original_value


def _mm(length):
    return length.to("mm").original_value


# ----------------------------------------------------------------------------
# Hand numbers, the reference case with its selected 12 mm plate
# ----------------------------------------------------------------------------

def test_reference_case_hot_and_corroded():
    # Required: shell 11.5755 mm, head 11.5389 mm -> 12 mm plate selected.
    # Corroded thickness t = 12 - 3 = 9 mm.
    # shell: 117.210874e6 x 0.009 / (1.0 + 0.6 x 0.009)
    #        = 1 054 897.9 / 1.0054 = 1 049 232 Pa = 10.4923 bar
    # head : 2 x 117.210874e6 x 0.009 / (2.0 + 0.2 x 0.009)
    #        = 2 109 795.7 / 2.0018 = 1 053 949 Pa = 10.5395 bar
    result = _vessel().design()
    assert _mm(result["selected_thickness"]) == pytest.approx(12.0)
    assert _mm(result["mawp_thickness"]) == pytest.approx(12.0)
    assert result["mawp_thickness_basis"] == "selected standard thickness"
    assert _bar(result["mawp_shell"]) == pytest.approx(10.4923, abs=5e-5)
    assert _bar(result["mawp_head"]) == pytest.approx(10.5395, abs=5e-5)
    assert _bar(result["mawp"]) == pytest.approx(10.4923, abs=5e-5)
    assert result["mawp_bar"] == pytest.approx(10.4923, abs=5e-5)
    assert result["mawp_psi"] == pytest.approx(1049232.0 / PSI, rel=1e-6)
    assert result["mawp_limiting_component"] == "shell"


def test_reference_case_new_and_cold():
    # Full 12 mm, S at the 20 C test temperature = 20.0 ksi (same S E).
    # shell: 117.210874e6 x 0.012 / (1.0 + 0.6 x 0.012)
    #        = 1 406 530.5 / 1.0072 = 1 396 476 Pa = 13.9648 bar
    # head : 2 x 117.210874e6 x 0.012 / (2.0 + 0.2 x 0.012)
    #        = 2 813 061.0 / 2.0024 = 1 404 845 Pa = 14.0484 bar
    result = _vessel().design()
    assert _bar(result["mawp_new_cold_shell"]) == pytest.approx(13.9648, abs=5e-5)
    assert _bar(result["mawp_new_cold_head"]) == pytest.approx(14.0484, abs=5e-5)
    assert _bar(result["mawp_new_cold"]) == pytest.approx(13.9648, abs=5e-5)
    assert result["mawp_new_cold_bar"] == pytest.approx(13.9648, abs=5e-5)
    assert result["mawp_new_cold_limiting_component"] == "shell"


def test_hot_stress_lowers_the_hot_figure_only():
    # 400 C = 752 F -> 800 F column, 12.0 ksi; the cold figure keeps 20.0 ksi.
    # Give the 12 mm plate so both conditions are on the same thickness.
    # hot shell: 12000 x 6894.757293168 x 0.85 x 0.009 / 1.0054
    #            = 632 938.7 / 1.0054 = 629 539 Pa = 6.2954 bar
    result = _vessel(
        design_temperature=Temperature(400, "C"),
        provided_thickness=Length(12, "mm"),
    ).design()
    assert _bar(result["mawp"]) == pytest.approx(6.2954, abs=5e-5)
    assert _bar(result["mawp_new_cold"]) == pytest.approx(13.9648, abs=5e-5)
    details = result["mawp_details"]
    assert details["hot_corroded"]["allowable_stress"].to("psi").original_value == (
        pytest.approx(12000.0)
    )
    assert details["new_cold"]["allowable_stress"].to("psi").original_value == (
        pytest.approx(20000.0)
    )


# ----------------------------------------------------------------------------
# Each part against the pressure column of Couper Table 18.4 (p. 658)
# ----------------------------------------------------------------------------

# Provided 12 mm plate, corroded t = 0.009 m, new t = 0.012 m.
T_HOT = 0.009
T_NEW = 0.012


def _couper_pressure(head, t, crown=D, alpha=None):
    if head == "shell":
        return SE * t / (R + 0.6 * t)
    if head == "torispherical":
        return SE * t / (0.885 * crown + 0.1 * t)
    if head == "ellipsoidal":
        return 2.0 * SE * t / (D + 0.2 * t)
    if head == "hemispherical":
        return 2.0 * SE * t / (R + 0.2 * t)
    if head == "conical":
        c = cos(radians(alpha))
        return 2.0 * SE * t * c / (D + 1.2 * t * c)
    raise AssertionError(head)


@pytest.mark.parametrize(
    "head, extra, hot_bar, cold_bar",
    [
        # Numbers from the Couper forms, evaluated by hand (bar).
        ("ellipsoidal", {}, 10.5395, 14.0484),
        ("hemispherical", {}, 21.0600, 28.0633),
        ("torispherical", {}, 5.9568, 7.9411),
        ("torispherical", {"crown_radius": Length(1.6, "m")}, 7.4451, 9.9247),
        ("conical", {"cone_half_angle": 10}, 10.3338, 13.7541),
        ("conical", {"cone_half_angle": 20}, 9.8628, 13.1282),
        ("conical", {"cone_half_angle": 30}, 9.0932, 12.1054),
    ],
)
def test_head_pressures_match_the_couper_table(head, extra, hot_bar, cold_bar):
    details = _vessel(
        head_type=head, provided_thickness=Length(12, "mm"), **extra
    ).mawp()
    crown = 1.6 if "crown_radius" in extra else D
    alpha = extra.get("cone_half_angle")
    hot = details["hot_corroded"]
    cold = details["new_cold"]
    assert _bar(hot["head"]) == pytest.approx(hot_bar, abs=5e-5)
    assert _bar(cold["head"]) == pytest.approx(cold_bar, abs=5e-5)
    assert hot["head"].value == pytest.approx(
        _couper_pressure(head, T_HOT, crown, alpha), rel=1e-12
    )
    assert cold["head"].value == pytest.approx(
        _couper_pressure(head, T_NEW, crown, alpha), rel=1e-12
    )
    # The shell is the same in every case.
    assert hot["shell"].value == pytest.approx(_couper_pressure("shell", T_HOT), rel=1e-12)
    assert _bar(hot["shell"]) == pytest.approx(10.4923, abs=5e-5)
    assert _mm(hot["shell_pressure_thickness"]) == pytest.approx(9.0)
    assert _mm(cold["shell_pressure_thickness"]) == pytest.approx(12.0)


def test_flat_head_is_the_inverse_of_the_screening_expression():
    # t = 0.55 D sqrt(P / (S E))  ->  P = S E (t / (0.55 D))^2
    # 117.210874e6 x (0.009 / 1.1)^2 = 7846.3 Pa = 0.078463 bar
    details = _vessel(head_type="flat", provided_thickness=Length(12, "mm")).mawp()
    assert _bar(details["hot_corroded"]["head"]) == pytest.approx(0.078463, abs=5e-7)
    assert details["hot_corroded"]["limiting_component"] == "head"


def test_spherical_vessel_has_one_part():
    # Sphere: 2 S E t / (R + 0.2 t) = 2 x 117.210874e6 x 0.009 / 1.0018
    #         = 2 106 004.9 Pa = 21.0600 bar
    vessel = PressureVessel(
        **{k: v for k, v in _inputs(vessel_type="spherical",
                                    provided_thickness=Length(12, "mm")).items()
           if k != "length"}
    )
    result = vessel.design()
    assert _bar(result["mawp"]) == pytest.approx(21.0600, abs=5e-5)
    assert result["mawp_head"] is None
    assert result["mawp_head_thickness"] is None
    assert result["mawp_limiting_component"] == "shell"
    assert result["mawp_details"]["hot_corroded"]["shell_within_ug27_range"] is None


# ----------------------------------------------------------------------------
# Couper Example 18.5 (p. 660), a worked drum
# ----------------------------------------------------------------------------

def test_couper_example_18_5_drum():
    # 350 psig, 500 F, SA285A with S = 11 200 psi, E = 0.9, D = 6.5 ft
    # (78 in, R = 39 in), torispherical heads with L = D, no corrosion
    # allowance. The book gets t_shell = 1.38 in and t_head = 2.41 in.
    # The module's "SA256-A" row carries the same 11.2 ksi up to 600 F.
    # Back from the printed thicknesses:
    #   shell 0.9 x 11200 x 1.38 / (39 + 0.6 x 1.38) = 13910.4 / 39.828
    #         = 349.26 psi
    #   head  0.9 x 11200 x 2.41 / (0.885 x 78 + 0.1 x 2.41)
    #         = 24292.8 / 69.271 = 350.69 psi
    # Both are 350 psi within the rounding of the printed thicknesses.
    inch = 0.0254
    vessel = PressureVessel(
        design_pressure=Pressure(350, "psi"),
        design_temperature=Temperature(500, "F"),
        diameter=Length(78 * inch, "m"),
        length=Length(22 * 12 * inch, "m"),
        material="SA256-A",
        joint_efficiency=0.9,
        head_type="torispherical",
    )
    assert vessel.shell_thickness().value / inch == pytest.approx(1.38, abs=0.005)
    assert vessel.head_thickness().value / inch == pytest.approx(2.41, abs=0.005)

    details = vessel.mawp(
        thickness=Length(1.38 * inch, "m"),
        head_thickness=Length(2.41 * inch, "m"),
    )
    hot = details["hot_corroded"]
    assert hot["shell"].value / PSI == pytest.approx(349.26, abs=0.005)
    assert hot["head"].value / PSI == pytest.approx(350.69, abs=0.005)
    assert hot["mawp"].value / PSI == pytest.approx(350.0, rel=0.003)
    assert hot["limiting_component"] == "shell"

    # With the unrounded thicknesses the design pressure comes back.
    exact = vessel.mawp(
        thickness=vessel.shell_thickness(),
        head_thickness=vessel.head_thickness(),
    )["hot_corroded"]
    design_pa = Pressure(350, "psi").value
    assert exact["shell"].value == pytest.approx(design_pa, rel=1e-12)
    assert exact["head"].value == pytest.approx(design_pa, rel=1e-12)


# ----------------------------------------------------------------------------
# Round trip: the thickness required at P = MAWP is the thickness provided
# ----------------------------------------------------------------------------

HEAD_CASES = [
    ("flat", {}),
    ("ellipsoidal", {}),
    ("hemispherical", {}),
    ("torispherical", {}),
    ("torispherical", {"crown_radius": Length(1.6, "m")}),
    ("conical", {"cone_half_angle": 5}),
    ("conical", {"cone_half_angle": 17.5}),
    ("conical", {"cone_half_angle": 30}),
]


@pytest.mark.parametrize("head, extra", HEAD_CASES)
@pytest.mark.parametrize("thickness_mm, corrosion_mm", [(8, 0), (12, 3), (25, 1.5), (40, 6)])
@pytest.mark.parametrize("design_c", [150, 400])
def test_round_trip_hot_and_corroded(head, extra, thickness_mm, corrosion_mm, design_c):
    common = dict(
        head_type=head,
        design_temperature=Temperature(design_c, "C"),
        corrosion_allowance=Length(corrosion_mm, "mm"),
        **extra,
    )
    hot = _vessel(**common).mawp(thickness=Length(thickness_mm, "mm"))["hot_corroded"]

    at_shell = _vessel(design_pressure=hot["shell"], **common)
    assert _mm(at_shell.shell_thickness()) == pytest.approx(thickness_mm, rel=1e-10)

    at_head = _vessel(design_pressure=hot["head"], **common)
    assert _mm(at_head.head_thickness()) == pytest.approx(thickness_mm, rel=1e-10)

    # The vessel MAWP is the lower one, and the limiting part is named.
    assert hot["mawp"].value == pytest.approx(min(hot["shell"].value, hot["head"].value))
    expected = "shell" if hot["shell"].value <= hot["head"].value else "head"
    assert hot["limiting_component"] == expected


@pytest.mark.parametrize("head, extra", HEAD_CASES)
@pytest.mark.parametrize("thickness_mm", [8, 12, 40])
def test_round_trip_new_and_cold(head, extra, thickness_mm):
    # New and cold: the full thickness and the stress at the test
    # temperature (20 C). A vessel designed at 20 C with no corrosion
    # allowance needs exactly that thickness at that pressure.
    hot_design = dict(
        head_type=head,
        design_temperature=Temperature(400, "C"),
        corrosion_allowance=Length(3, "mm"),
        **extra,
    )
    cold = _vessel(**hot_design).mawp(thickness=Length(thickness_mm, "mm"))["new_cold"]

    cold_design = dict(
        head_type=head,
        design_temperature=Temperature(20, "C"),
        corrosion_allowance=Length(0, "mm"),
        **extra,
    )
    at_shell = _vessel(design_pressure=cold["shell"], **cold_design)
    assert _mm(at_shell.shell_thickness()) == pytest.approx(thickness_mm, rel=1e-10)
    at_head = _vessel(design_pressure=cold["head"], **cold_design)
    assert _mm(at_head.head_thickness()) == pytest.approx(thickness_mm, rel=1e-10)


@pytest.mark.parametrize("thickness_mm, corrosion_mm", [(8, 0), (12, 3), (40, 6)])
def test_round_trip_sphere(thickness_mm, corrosion_mm):
    base = {
        k: v for k, v in _inputs(
            vessel_type="spherical",
            corrosion_allowance=Length(corrosion_mm, "mm"),
        ).items() if k != "length"
    }
    hot = PressureVessel(**base).mawp(thickness=Length(thickness_mm, "mm"))["hot_corroded"]
    again = PressureVessel(**{**base, "design_pressure": hot["mawp"]})
    assert _mm(again.spherical_shell_thickness()) == pytest.approx(thickness_mm, rel=1e-10)


def test_required_thickness_provided_gives_back_the_design_pressure():
    vessel = _vessel(head_type="torispherical")
    details = vessel.mawp(
        thickness=vessel.shell_thickness(),
        head_thickness=vessel.head_thickness(),
    )
    assert _bar(details["hot_corroded"]["shell"]) == pytest.approx(10.0, rel=1e-12)
    assert _bar(details["hot_corroded"]["head"]) == pytest.approx(10.0, rel=1e-12)


# ----------------------------------------------------------------------------
# The vessel figure and the thickness it is based on
# ----------------------------------------------------------------------------

@pytest.mark.parametrize("head, extra", HEAD_CASES)
@pytest.mark.parametrize("vessel_type", ["horizontal", "vertical"])
def test_selected_thickness_never_gives_less_than_the_design_pressure(head, extra, vessel_type):
    result = _vessel(head_type=head, vessel_type=vessel_type, **extra).design()
    assert _bar(result["mawp"]) >= 10.0 * (1 - 1e-12)
    assert not any("below the design pressure" in w for w in result["warnings"])
    # The part that needs the thicker plate is the one that governs.
    shell_req = _mm(result["shell_required_thickness"])
    head_req = _mm(result["head_required_thickness"])
    assert result["mawp_limiting_component"] == ("shell" if shell_req >= head_req else "head")


def test_head_governs_with_torispherical_heads():
    # Head needs 18.114 mm, shell 11.576 mm -> 20 mm plate, t = 17 mm.
    # head : 117.210874e6 x 0.017 / (0.885 x 2.0 + 0.1 x 0.017)
    #        = 1 992 584.9 / 1.7717 = 1 124 674 Pa = 11.2467 bar
    # shell: 117.210874e6 x 0.017 / (1.0 + 0.6 x 0.017)
    #        = 1 992 584.9 / 1.0102 = 1 972 466 Pa = 19.7247 bar
    result = _vessel(head_type="torispherical").design()
    assert _mm(result["selected_thickness"]) == pytest.approx(20.0)
    assert result["mawp_limiting_component"] == "head"
    assert _bar(result["mawp"]) == pytest.approx(11.2467, abs=5e-5)
    assert _bar(result["mawp_shell"]) == pytest.approx(19.7247, abs=5e-5)


def test_separate_head_thickness():
    # Shell 12 mm, torispherical heads 20 mm: each part on its own plate.
    result = _vessel(
        head_type="torispherical",
        provided_thickness=Length(12, "mm"),
        provided_head_thickness=Length(20, "mm"),
    ).design()
    assert result["mawp_thickness_basis"] == "provided thickness"
    assert _mm(result["provided_thickness"]) == pytest.approx(12.0)
    assert _mm(result["provided_head_thickness"]) == pytest.approx(20.0)
    assert _mm(result["mawp_head_thickness"]) == pytest.approx(20.0)
    assert _bar(result["mawp_shell"]) == pytest.approx(10.4923, abs=5e-5)
    assert _bar(result["mawp_head"]) == pytest.approx(11.2467, abs=5e-5)
    assert result["mawp_limiting_component"] == "shell"
    # The design itself is not changed by the thickness provided.
    assert _mm(result["selected_thickness"]) == pytest.approx(20.0)


def test_thin_provided_plate_is_flagged():
    # 10 mm provided against 11.576 mm required: t = 7 mm.
    # shell: 117.210874e6 x 0.007 / 1.0042 = 817 044 Pa = 8.1704 bar
    result = _vessel(provided_thickness=Length(10, "mm")).design()
    assert _bar(result["mawp"]) == pytest.approx(8.1704, abs=5e-5)
    assert any(
        "below the design pressure" in w and "8.17" in w and "shell governs" in w
        for w in result["warnings"]
    )


def test_mawp_arguments_override_the_inputs():
    vessel = _vessel(provided_thickness=Length(12, "mm"))
    assert _mm(vessel.mawp()["thickness"]) == pytest.approx(12.0)
    what_if = vessel.mawp(thickness=Length(16, "mm"))
    assert _mm(what_if["thickness"]) == pytest.approx(16.0)
    assert what_if["thickness_basis"] == "provided thickness"
    # A plain number is metres, like the other dimensions of the class.
    assert vessel.mawp(thickness=0.016)["hot_corroded"]["mawp"].value == pytest.approx(
        what_if["hot_corroded"]["mawp"].value
    )


def test_thickness_must_exceed_the_corrosion_allowance():
    with pytest.raises(ValueError, match="corrosion allowance"):
        _vessel(provided_thickness=Length(3, "mm"))
    with pytest.raises(ValueError, match="corrosion allowance"):
        _vessel(provided_head_thickness=Length(2, "mm"))
    with pytest.raises(ValueError, match="corrosion allowance"):
        _vessel().mawp(thickness=Length(3, "mm"))


def test_thick_plate_outside_the_cylinder_formula_range():
    # ID 200 mm: R/2 = 50 mm. A 60 mm corroded wall is past t <= R/2.
    result = _vessel(
        diameter=Length(0.2, "m"),
        provided_thickness=Length(63, "mm"),
    ).design()
    assert result["mawp_details"]["hot_corroded"]["shell_within_ug27_range"] is False
    assert any("t <= R/2" in w and "MAWP is not valid" in w for w in result["warnings"])
    inside = _vessel(diameter=Length(0.2, "m")).design()
    assert inside["mawp_details"]["hot_corroded"]["shell_within_ug27_range"] is True
    assert not any("MAWP is not valid" in w for w in inside["warnings"])


def test_is2825_reports_the_hot_figure_only():
    # IS 2002 Grade 2A at 300 C: 9.0 kgf/mm2 = 88.2599 MPa, E = 0.85.
    # 12 mm plate, t = 9 mm:
    # shell: 88.2599e6 x 0.85 x 0.009 / 1.0054 = 671 562 Pa = 6.7156 bar
    result = _vessel(
        std="IS2825",
        material="IS 2002-1962 Grade 2A",
        design_temperature=Temperature(300, "C"),
        design_pressure=Pressure(5, "bar"),
        provided_thickness=Length(12, "mm"),
    ).design()
    assert _bar(result["mawp_shell"]) == pytest.approx(6.7156, abs=5e-5)
    assert result["mawp_new_cold"] is None
    assert result["mawp_new_cold_bar"] is None
    assert result["mawp_new_cold_limiting_component"] is None
    assert result["mawp_details"]["new_cold"] is None


# ----------------------------------------------------------------------------
# Hydrotest basis
# ----------------------------------------------------------------------------

def test_hydrotest_stays_on_the_design_pressure_by_default():
    result = _vessel().design()
    assert result["hydrotest_basis"] == "design_pressure"
    assert _bar(result["hydrotest_pressure"]) == pytest.approx(13.0)
    assert result["hydrotest_pressure_bar"] == pytest.approx(13.0)


def test_hydrotest_on_the_mawp_is_opt_in():
    # UG-99(b) as restated in 46 CFR 54.10-10(b): 1.3 x MAWP x stress ratio.
    # 150 C: ratio 1, MAWP 10.4923 bar -> 13.6400 bar.
    result = _vessel(hydrotest_basis="mawp").design()
    assert result["hydrotest_basis"] == "mawp"
    assert _bar(result["hydrotest_pressure"]) == pytest.approx(1.3 * 10.4923, abs=1e-4)
    assert result["hydrotest_pressure_bar"] == pytest.approx(1.3 * 10.4923, abs=1e-4)
    assert result["hydrotest_pressure_psi"] == pytest.approx(
        1.3 * 1049232.0 / PSI, rel=1e-6
    )
    # Nothing else moves.
    default = _vessel().design()
    for key in ("selected_thickness", "mawp", "mawp_new_cold", "estimated_weight_kg"):
        assert result[key] == default[key] or result[key].value == default[key].value


def test_hydrotest_on_the_mawp_with_the_stress_ratio():
    # 400 C, 12.0 ksi hot, 20.0 ksi at the test: ratio 1.6667.
    # Required shell 16.31 mm -> 20 mm plate, t = 17 mm:
    # shell: 12000 x 6894.757293168 x 0.85 x 0.017 / 1.0102
    #        = 1 195 550.9 / 1.0102 = 1 183 479 Pa = 11.8348 bar
    # test : 1.3 x 1.6667 x 11.8348 = 25.6421 bar (21.667 bar on 10 bar)
    result = _vessel(
        design_temperature=Temperature(400, "C"), hydrotest_basis="mawp"
    ).design()
    assert _mm(result["selected_thickness"]) == pytest.approx(20.0)
    assert _bar(result["mawp"]) == pytest.approx(11.8348, abs=5e-5)
    assert result["hydrotest_stress_ratio"] == pytest.approx(20.0 / 12.0)
    assert _bar(result["hydrotest_pressure"]) == pytest.approx(25.6421, abs=5e-4)


def test_hydrotest_basis_is_validated():
    with pytest.raises(ValueError, match="hydrotest_basis"):
        _vessel(hydrotest_basis="map")
    with pytest.raises(ValueError, match="ASME"):
        _vessel(
            std="IS2825",
            material="IS 2002-1962 Grade 2A",
            design_temperature=Temperature(300, "C"),
            hydrotest_basis="mawp",
        )


# ----------------------------------------------------------------------------
# Engine and summary
# ----------------------------------------------------------------------------

def test_engine_reports_the_mawp():
    engine = PressureVesselEngine()
    results = engine.fit(**_inputs()).run()
    assert _bar(results["mawp"]) == pytest.approx(10.4923, abs=5e-5)
    summary = results.summary()
    assert "MAWP hot, corroded  : 10.49 bar (shell governs, 12 mm plate)" in summary
    assert "MAWP new, cold      : 13.96 bar (shell governs)" in summary
    assert "Provided thickness" not in summary
    assert "Hydrotest pressure  : 13 bar (stress ratio 1)" in summary
    # What-if on the fitted vessel.
    thicker = engine.vessel.mawp(thickness=Length(16, "mm"))
    assert _bar(thicker["hot_corroded"]["mawp"]) > 10.4923


def test_engine_with_a_provided_thickness_and_the_mawp_basis():
    engine = PressureVesselEngine()
    results = engine.fit(
        **_inputs(
            head_type="torispherical",
            provided_thickness=Length(12, "mm"),
            provided_head_thickness=Length(20, "mm"),
            hydrotest_basis="mawp",
        )
    ).run()
    summary = results.summary()
    assert "Provided thickness  : 12 mm (heads 20 mm)" in summary
    assert "MAWP hot, corroded  : 10.49 bar (shell governs, 12 mm plate)" in summary
    assert "Hydrotest pressure  : 13.64 bar (stress ratio 1), on the MAWP" in summary
