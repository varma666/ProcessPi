"""Fitting loss methods the user can choose: Crane TP-410M, Darby 3-K, Hooper 2-K.

`PipelineEngine.fit(fitting_method=...)` picks how the loss of each fitting is
calculated. The default, "max", is the rule of varma666/ProcessPi#108 (the
higher of the K-factor and equivalent-length losses) and must not change.

Sources of the numbers used below:

- Crane Technical Paper No. 410M, "Flow of Fluids Through Valves, Fittings,
  and Pipe", Metric Edition - SI Units, Crane Co., 1999: the fT table on page
  A-26, the "K" Factor Table on pages A-27 to A-29, Example 4-6 on page 4-3
  and Example 4-8 on page 4-4.
- Darby 3-K: K = K1/Re + Ki (1 + Kd/Dn^0.3), Dn the nominal size in inches.
  The constants are those of standards.DARBY_3K_TABLE (see the note there on
  where they were read); no worked example of the source was available, so
  the method is checked by hand calculation and against Crane.
- Hooper 2-K: K = K1/Re + Kinf (1 + 1/ID), ID in inches; Perry's Chemical
  Engineers' Handbook, 9th ed., Eq. (6-96) and Table 6-6 (the same constants
  in Couper, Penney, Fair and Walas, Chemical Process Equipment, 2nd ed.,
  Table 6.5, page 96). Neither book works an example; checked by hand.

Hand calculation used for the water cases (4 in STD, water at 25 C, 50 m3/h),
the same as in test_pipeline_fitting_losses.py:

    D   = 0.10226 m                     (4 in STD bore)
    v   = (50/3600) / (pi/4 D^2) = 1.69109 m/s
    rho = 994.679 kg/m3, rho v^2 / 2 = 1422.28 Pa
    Re  = 188 498, f = 0.0186171
"""

import contextlib
import io
import math
import warnings

import pytest

from processpi.components import Water
from processpi.pipelines import standards
from processpi.pipelines.engine import PipelineEngine
from processpi.pipelines.fittings import Fitting
from processpi.pipelines.network import PipelineNetwork
from processpi.pipelines.pipes import Pipe
from processpi.units import (
    Density, Diameter, Length, Pressure, Viscosity, VolumetricFlowRate,
)

Q = VolumetricFlowRate(50, "m3/h")
D_4IN_STD = 0.10226


def _engine(**specs):
    return PipelineEngine().fit(fluid=Water(), flowrate=Q, length=Length(100, "m"), **specs)


def _quiet(fn, *args, **kwargs):
    with contextlib.redirect_stdout(io.StringIO()):
        return fn(*args, **kwargs)


def _pipe(name="P", length=100.0, fittings=(), nominal_in=4, **kwargs):
    pipe = Pipe(name, nominal_diameter=Diameter(nominal_in, "in"),
                length=Length(length, "m"), **kwargs)
    pipe.fittings = list(fittings)
    return pipe


def _dynamic_pressure(d_m=D_4IN_STD):
    """rho v^2 / 2 at 50 m3/h of water, worked out here, not by the engine."""
    rho = Water().density().to("kg/m3").value
    v = Q.to("m3/s").value / (math.pi / 4.0 * d_m ** 2)
    return 0.5 * rho * v * v


def _reynolds(d_m=D_4IN_STD):
    """Re = rho v D / mu at 50 m3/h of water, worked out here."""
    water = Water()
    rho = water.density().to("kg/m3").value
    mu = water.viscosity().to("Pa·s").value
    v = Q.to("m3/s").value / (math.pi / 4.0 * d_m ** 2)
    return rho * v * d_m / mu


def _loss(method, fitting_type, quantity=1, **pipe_kwargs):
    """The fitting-loss record of one fitting in the 4 in water line."""
    pipe = _pipe(fittings=[Fitting(fitting_type, quantity=quantity)], **pipe_kwargs)
    calc = _engine(fitting_method=method)._pipe_calculation(pipe, Q)
    return calc["fitting_losses"][0], calc


# ----------------------------------------------------------------------------
# The default is unchanged
# ----------------------------------------------------------------------------

def test_default_method_is_max_and_gives_the_numbers_of_master():
    # The #108 elbow: K = 0.9 -> 1280.05 Pa, Le/D = 30 -> 794.36 Pa, K governs.
    # 1280.051862458821 and 794.3628870755871 are what master (56b0a5a) returns.
    pipe = _pipe(fittings=[Fitting("standard_elbow_90_deg")])
    loss = _engine()._pipe_calculation(pipe, Q)["fitting_losses"][0]

    assert loss["requested_method"] == "max"
    assert loss["fitting_method"] == "K"
    assert loss["dp_k_Pa"] == pytest.approx(1280.051862458821, rel=1e-12)
    assert loss["dp_le_Pa"] == pytest.approx(794.3628870755871, rel=1e-12)
    assert loss["dp_Pa"] == loss["dp_k_Pa"]
    assert loss["k_factor"] == 0.9
    assert loss["le_over_d"] == 30
    assert loss["data_source"] == "standards"
    assert loss["fallback"] is None
    assert loss["table_row"] is None
    assert loss["nominal_size_in"] is None


def test_explicit_max_is_the_default():
    fittings = [Fitting("standard_elbow_90_deg", quantity=4), Fitting("lift_check_valve"),
                Fitting("exit")]
    default = _engine()._pipe_calculation(_pipe(fittings=fittings), Q)
    explicit = _engine(fitting_method="MAX")._pipe_calculation(_pipe(fittings=fittings), Q)

    assert explicit["fitting_losses"] == default["fitting_losses"]
    assert explicit["pressure_drop"].value == default["pressure_drop"].value
    assert [x["fitting_method"] for x in default["fitting_losses"]] == ["K", "Le/D", "K"]


def test_default_method_does_not_warn():
    fittings = [Fitting("standard_elbow_90_deg"), Fitting("sudden_contraction"), Fitting("exit")]
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        _engine()._pipe_calculation(_pipe(fittings=fittings), Q)


# ----------------------------------------------------------------------------
# The option itself
# ----------------------------------------------------------------------------

@pytest.mark.parametrize("given, expected", [
    ("max", "max"), ("Max", "max"),
    ("crane", "crane"), ("Crane", "crane"), (" CRANE ", "crane"),
    ("3k", "3k"), ("3K", "3k"), ("3-K", "3k"), ("3_k", "3k"), ("Darby", "3k"),
    ("2k", "2k"), ("2-K", "2k"), ("Hooper", "2k"),
])
def test_method_names_are_case_insensitive(given, expected):
    engine = _engine(fitting_method=given)
    assert engine.data["fitting_method"] == expected
    assert standards.normalize_fitting_method(given) == expected


def test_no_method_given_is_max():
    assert _engine().data["fitting_method"] == "max"
    assert _engine(fitting_method=None).data["fitting_method"] == "max"


@pytest.mark.parametrize("bad", ["k", "le/d", "crane410", "4k", "", 3])
def test_bad_method_name_lists_the_valid_values(bad):
    if bad == "":
        # An empty value is "not given": the default.
        assert _engine(fitting_method=bad).data["fitting_method"] == "max"
        return
    with pytest.raises(ValueError) as err:
        _engine(fitting_method=bad)
    message = str(err.value)
    assert repr(bad) in message
    for valid in ("'max'", "'crane'", "'3k'", "'2k'"):
        assert valid in message


def test_valid_methods_constant():
    assert standards.FITTING_METHODS == ("max", "crane", "3k", "2k")


# ----------------------------------------------------------------------------
# Crane TP-410M
# ----------------------------------------------------------------------------

# Page A-26, "Pipe friction data for clean commercial steel pipe with flow in
# zone of complete turbulence", read from the page again for this test:
#   nominal size, in:  1/2   3/4   1     1 1/4  1 1/2  2     2 1/2, 3  4
#   fT:                .027  .025  .023  .022   .021   .019  .018      .017
#   nominal size, in:  5     6     8, 10  12-16  18-24
#   fT:                .016  .015  .014   .013   .012
CRANE_FT_PAGE_A26 = [
    (0.5, 0.027), (0.75, 0.025), (1, 0.023), (1.25, 0.022), (1.5, 0.021),
    (2, 0.019), (2.5, 0.018), (3, 0.018), (4, 0.017), (5, 0.016), (6, 0.015),
    (8, 0.014), (10, 0.014), (12, 0.013), (14, 0.013), (16, 0.013),
    (18, 0.012), (20, 0.012), (22, 0.012), (24, 0.012),
]


@pytest.mark.parametrize("nps, ft", CRANE_FT_PAGE_A26)
def test_crane_friction_factor_table(nps, ft):
    assert standards.get_crane_friction_factor(Diameter(nps, "in")) == ft


def test_crane_friction_factor_by_dn_and_outside_the_table():
    # DN 100 is NPS 4; DN 80 is NPS 3.
    assert standards.get_crane_friction_factor(Diameter(100, "mm")) == 0.017
    assert standards.get_crane_friction_factor(Diameter(80, "mm")) == 0.018
    # The table runs from 1/2 in to 24 in and has no 3 1/2 in column.
    for nps in (0.125, 0.25, 0.375, 3.5, 26, 48):
        assert standards.get_crane_friction_factor(Diameter(nps, "in")) is None
    # Not a nominal size at all.
    assert standards.get_crane_friction_factor(Diameter(102.26, "mm")) is None
    assert set(standards.CRANE_FRICTION_FACTORS) == {nps for nps, _ in CRANE_FT_PAGE_A26}


# The multiples of fT on pages A-27 to A-29, written out again here.
CRANE_MULTIPLES = [
    ("gate_valve", 8),                      # A-27 gate valves, beta = 1
    ("globe_valve", 340),                   # A-27 globe valves, beta = 1
    ("angle_valve", 150),                   # A-27 angle valves (the conventional one)
    ("ball_valve", 3),                      # A-28 ball valves, beta = 1
    ("plug_valve_straightway", 18),         # A-29 plug valves, straight-way
    ("plug_valve_3_way_through_flow", 30),  # A-29 plug valves, 3-way, straight through
    ("plug_valve_branch_flow", 90),         # A-29 plug valves, 3-way, through branch
    ("swing_check_valve", 100),             # A-27 swing check valves
    ("lift_check_valve", 600),              # A-27 lift check valves, beta = 1
    ("standard_elbow_90_deg", 30),          # A-29 standard elbows 90 deg
    ("standard_elbow_45_deg", 16),          # A-29 standard elbows 45 deg
    ("long_radius_90_deg", 14),             # A-29 90 deg bends and elbows, r/d = 1.5
    ("standard_tee_through_flow", 20),      # A-29 standard tees, flow thru run
    ("standard_tee_through_branch", 60),    # A-29 standard tees, flow thru branch
    ("miter_bends_alpha_0", 2),             # A-29 mitre bends
    ("miter_bends_alpha_30", 8),
    ("miter_bends_alpha_60", 25),
    ("miter_bends_alpha_90", 60),
]


@pytest.mark.parametrize("fitting_type, multiple", CRANE_MULTIPLES)
def test_crane_k_is_a_multiple_of_ft(fitting_type, multiple):
    # 4 in: fT = 0.017, so K = n * 0.017 and dp = K * 1422.28 Pa.
    loss, calc = _loss("crane", fitting_type)

    assert loss["fitting_method"] == "Crane"
    assert loss["requested_method"] == "crane"
    assert loss["fallback"] is None
    assert loss["nominal_size_in"] == 4
    assert loss["k_factor"] == pytest.approx(multiple * 0.017, rel=1e-12)
    assert loss["le_over_d"] is None and loss["dp_le_Pa"] is None
    assert loss["dp_Pa"] == pytest.approx(multiple * 0.017 * _dynamic_pressure(), rel=1e-4)
    assert calc["minor_dp_pa"] == pytest.approx(loss["dp_Pa"], rel=1e-12)
    assert loss["table_row"] == standards.CRANE_K_TABLE[fitting_type][2]


@pytest.mark.parametrize("fitting_type, k", [
    ("entrance_sharp", 0.5),     # A-29 pipe entrance, flush, r/d = 0.00
    ("entrance_rounded", 0.04),  # A-29 pipe entrance, flush, r/d = 0.15 and up
    ("exit", 1.0),               # A-29 pipe exit
])
def test_crane_entrance_and_exit_do_not_depend_on_size(fitting_type, k):
    for nominal_in in (1, 4, 30):  # 30 in is outside the fT table: not needed here
        pipe = _pipe(fittings=[Fitting(fitting_type)], nominal_in=nominal_in)
        loss = _engine(fitting_method="crane")._pipe_calculation(pipe, Q)["fitting_losses"][0]
        assert loss["fitting_method"] == "Crane"
        assert loss["k_factor"] == k
        assert loss["nominal_size_in"] is None


def test_crane_elbow_of_issue_108_by_hand():
    # One 90 deg standard elbow, 4 in STD, water 50 m3/h:
    #   K  = 30 fT = 30 * 0.017 = 0.51
    #   dp = 0.51 * 1422.28 = 725.36 Pa
    # (default rule: K = 0.9 -> 1280.05 Pa; Le/D = 30 with f = 0.018617 -> 794.36 Pa)
    loss, _ = _loss("crane", "standard_elbow_90_deg")
    assert loss["k_factor"] == pytest.approx(0.51, rel=1e-12)
    assert loss["dp_Pa"] == pytest.approx(725.36, rel=1e-4)


def test_crane_example_4_6_elbows_entrance_and_exit():
    # Crane TP-410M Example 4-6 (page 4-3): 3 in Schedule 40 pipe, six standard
    # 90 deg threaded elbows, a sharp-edged entrance and an exit:
    #   fT = 0.018 (page A-26)
    #   K  = 6 x 30 fT = 180 x 0.018 = 3.24   (6 elbows, page A-29)
    #   K  = 0.5 entrance, K = 1.0 exit       (page A-29)
    pipe = _pipe(nominal_in=3, schedule="40", fittings=[
        Fitting("standard_elbow_90_deg", quantity=6),
        Fitting("entrance_sharp"),
        Fitting("exit"),
    ])
    calc = _engine(fitting_method="crane")._pipe_calculation(pipe, Q)
    elbows, entrance, pipe_exit = calc["fitting_losses"]

    assert elbows["k_factor"] * elbows["quantity"] == pytest.approx(3.24, rel=1e-12)
    assert entrance["k_factor"] == 0.5
    assert pipe_exit["k_factor"] == 1.0
    # 3 in Schedule 40: 88.9 - 2 x 5.49 = 77.92 mm (Crane uses 77.9).
    dyn = _dynamic_pressure(0.07792)
    assert calc["minor_dp_pa"] == pytest.approx((3.24 + 0.5 + 1.0) * dyn, rel=1e-4)


def _example_4_8(method):
    # Crane TP-410M Example 4-8 (page 4-4): S.A.E. 70 lube oil at 40 C,
    # 600 barrels per hour, 60 m of 8 in Schedule 40 pipe with one 8 in
    # conventional globe valve with full area seat.
    #   rho = 899 kg/m3, mu = 450 cP, d = 202.7 mm, fT = 0.014
    q = VolumetricFlowRate(600 * 0.158987294928 / 3600.0, "m3/s")  # 1 bbl = 158.987 L
    engine = PipelineEngine().fit(
        density=Density(899, "kg/m3"), viscosity=Viscosity(450, "cP"),
        flowrate=q, fitting_method=method,
    )
    pipe = Pipe("P", nominal_diameter=Diameter(8, "in"), schedule="40", length=Length(60, "m"))
    pipe.fittings = [Fitting("globe_valve")]
    return engine._pipe_calculation(pipe, q)


def test_crane_example_4_8_laminar_flow_through_a_globe_valve():
    # The book's solution:
    #   Re = 332 (laminar), f = 64 / 332 = 0.193
    #   K1 = 340 fT = 340 x 0.014 = 4.76                  valve
    #   K  = f L / D = 0.193 x 60 x 1000 / 202.7 = 57.13  pipe
    #   K  = 61.89 total, dp = 0.188 bar
    calc = _example_4_8("crane")
    valve = calc["fitting_losses"][0]

    assert calc["reynolds"].value == pytest.approx(332, rel=2e-3)
    assert calc["friction_factor"].value == pytest.approx(0.193, rel=3e-3)
    assert valve["fitting_method"] == "Crane"
    assert valve["nominal_size_in"] == 8
    assert valve["k_factor"] == pytest.approx(4.76, rel=1e-12)
    # The book rounds Re and f; its own figures give 0.1875 bar, printed 0.188.
    assert calc["pressure_drop"].value / 1.0e5 == pytest.approx(0.188, rel=1e-2)

    # By hand with the unrounded numbers: d = 219.1 - 2 x 8.18 = 202.74 mm.
    d = 0.20274
    v = 600 * 0.158987294928 / 3600.0 / (math.pi / 4.0 * d * d)
    dyn = 0.5 * 899 * v * v
    re = 899 * v * d / 0.45
    assert valve["dp_Pa"] == pytest.approx(4.76 * dyn, rel=1e-6)
    assert calc["pressure_drop"].value == pytest.approx(
        (64.0 / re * 60.0 / d + 4.76) * dyn, rel=1e-5)


def test_crane_k_does_not_change_with_the_reynolds_number():
    # Page 2-11: h_L = K v^2 / 2g with K of the "K" Factor Table holds for all
    # conditions of flow, laminar included. In Example 4-8 the default rule
    # takes the equivalent length with the laminar f: 340 x 0.1925 = 65.5
    # velocity heads against Crane's 4.76.
    crane = _example_4_8("crane")["fitting_losses"][0]
    default = _example_4_8("max")["fitting_losses"][0]

    assert crane["k_factor"] == pytest.approx(340 * 0.014, rel=1e-12)
    assert default["fitting_method"] == "Le/D"
    assert default["dp_Pa"] / crane["dp_Pa"] == pytest.approx(340 * (64 / 332.45) / 4.76, rel=1e-3)

    turbulent, _ = _loss("crane", "globe_valve", nominal_in=8, schedule="40")
    assert turbulent["k_factor"] == crane["k_factor"]


def test_crane_uses_the_ft_of_each_size():
    for nominal_in, ft in ((1, 0.023), (2, 0.019), (6, 0.015), (12, 0.013), (24, 0.012)):
        loss, _ = _loss("crane", "standard_elbow_90_deg", nominal_in=nominal_in)
        assert loss["k_factor"] == pytest.approx(30 * ft, rel=1e-12)
        assert loss["nominal_size_in"] == nominal_in


# ----------------------------------------------------------------------------
# Darby 3-K
# ----------------------------------------------------------------------------

def test_3k_elbow_by_hand():
    # 90 deg standard (threaded, r/D = 1) elbow: K1 = 800, Ki = 0.14, Kd = 4.0
    #   Dn = 4 in, Dn^0.3 = 1.51572
    #   K  = 800 / 188498 + 0.14 * (1 + 4.0 / 1.51572)
    #      = 0.004244 + 0.509467 = 0.51371
    #   dp = 0.51371 * 1422.28 = 730.63 Pa
    loss, calc = _loss("3k", "standard_elbow_90_deg")
    expected_k = 800.0 / _reynolds() + 0.14 * (1.0 + 4.0 / 4.0 ** 0.3)

    assert loss["fitting_method"] == "3-K"
    assert loss["nominal_size_in"] == 4
    assert loss["k_factor"] == pytest.approx(expected_k, rel=1e-5)
    assert loss["k_factor"] == pytest.approx(0.51371, rel=1e-4)
    assert loss["dp_Pa"] == pytest.approx(730.63, rel=1e-4)
    assert calc["minor_dp_pa"] == pytest.approx(loss["dp_Pa"], rel=1e-12)


@pytest.mark.parametrize("fitting_type, k1, ki, kd", [
    ("standard_elbow_90_deg", 800, 0.14, 4.0),
    ("standard_elbow_45_deg", 500, 0.071, 4.2),
    ("long_radius_90_deg", 800, 0.071, 4.2),
    ("miter_bends_alpha_90", 1000, 0.27, 4.0),
    ("standard_tee_through_flow", 200, 0.091, 4.0),
    ("standard_tee_through_branch", 500, 0.274, 4.0),
    ("angle_valve", 1000, 0.69, 4.0),
    ("globe_valve", 1500, 1.70, 3.6),
    ("plug_valve_branch_flow", 500, 0.41, 4.0),
    ("plug_valve_straightway", 300, 0.084, 3.9),
    ("plug_valve_3_way_through_flow", 300, 0.14, 4.0),
    ("gate_valve", 300, 0.037, 3.9),
    ("ball_valve", 300, 0.017, 3.5),
    ("swing_check_valve", 1500, 0.46, 4.0),
    ("lift_check_valve", 2000, 2.85, 3.8),
])
def test_3k_constants_and_formula(fitting_type, k1, ki, kd):
    assert standards.DARBY_3K_TABLE[fitting_type][:3] == (k1, ki, kd)
    for nps, re in ((0.5, 150.0), (2, 1.0e4), (12, 2.5e6)):
        expected = k1 / re + ki * (1.0 + kd / nps ** 0.3)
        assert standards.get_3k_factor(fitting_type, re, Diameter(nps, "in")) == pytest.approx(
            expected, rel=1e-12)


@pytest.mark.parametrize("fitting_type, multiple", [
    row for row in CRANE_MULTIPLES
    if row[0] not in (
        # Not in the 3-K table.
        "miter_bends_alpha_0", "miter_bends_alpha_30", "miter_bends_alpha_60",
        # In it, but further from Crane: see the comment below.
        "ball_valve", "long_radius_90_deg",
    )
])
def test_3k_at_high_reynolds_number_agrees_with_crane(fitting_type, multiple):
    # An independent check of the Ki and Kd used: with Re large the 3-K
    # coefficient, Ki (1 + Kd / Dn^0.3), reproduces Crane's n fT of the same
    # fitting to within 5.2 % at every size of the Crane table (the ratio runs
    # from 0.949 to 1.048 over the 13 fittings). (The ball valve
    # sits 9 to 17 % above 3 fT; the long radius elbow is a different row in
    # the two tables.)
    for nps, ft in CRANE_FT_PAGE_A26:
        k = standards.get_3k_factor(fitting_type, 1.0e12, Diameter(nps, "in"))
        assert k == pytest.approx(multiple * ft, rel=0.055)


def test_3k_laminar_flow_adds_the_k1_term():
    # Example 4-8 conditions (Re = 332.45, 8 in), globe valve K1 = 1500,
    # Ki = 1.70, Kd = 3.6:
    #   K = 1500 / 332.45 + 1.70 * (1 + 3.6 / 8^0.3)
    #     = 4.5119 + 1.70 * 2.92919 = 9.4915
    valve = _example_4_8("3k")["fitting_losses"][0]
    assert valve["fitting_method"] == "3-K"
    assert valve["k_factor"] == pytest.approx(9.4915, rel=1e-4)


def test_3k_reads_the_nominal_size_not_the_bore():
    # Same nominal size, heavier wall: Dn is 4 in for both, only Re differs.
    std, _ = _loss("3k", "gate_valve")
    xs, _ = _loss("3k", "gate_valve", schedule="XS")  # bore 97.18 mm
    size_term = 0.037 * (1.0 + 3.9 / 4.0 ** 0.3)
    assert std["k_factor"] == pytest.approx(300.0 / _reynolds() + size_term, rel=1e-5)
    assert xs["k_factor"] == pytest.approx(300.0 / _reynolds(0.09718) + size_term, rel=1e-5)
    assert std["nominal_size_in"] == xs["nominal_size_in"] == 4


# ----------------------------------------------------------------------------
# Hooper 2-K
# ----------------------------------------------------------------------------

def test_2k_formula_by_hand():
    # Perry's 9th ed., Eq. (6-96), with the Table 6-6 row "Elbows, 90 deg,
    # standard (R/D = 1), flanged or welded": K1 = 800, Kinf = 0.25.
    # Water (rho = 1000 kg/m3, mu = 0.001 Pa s) at 2 m/s in a 0.0525 m bore
    # (2 in Schedule 40, 2.067 in):
    #   Re = 1000 * 2 * 0.0525 / 0.001 = 105 000
    #   K  = 800 / 105000 + 0.25 * (1 + 1 / 2.067)
    #      = 0.00762 + 0.25 * 1.48381 = 0.00762 + 0.37095 = 0.37857
    k = standards.k_2k(800, 0.25, 105000.0, 0.0525 / 0.0254)
    assert k == pytest.approx(0.37857, rel=1e-4)
    # Laminar flow, Re = 100: the K1 / Re term governs, 8 + 0.37095.
    assert standards.k_2k(800, 0.25, 100.0, 2.067) == pytest.approx(8.37095, rel=1e-5)
    # No flow: the K1 / Re term is left out.
    assert standards.k_2k(800, 0.25, 0.0, 2.067) == pytest.approx(0.37095, rel=1e-5)


def test_formulas_against_the_examples_of_the_fluids_library():
    # An independent implementation of the same two formulas: the examples in
    # the docstrings of `Hooper2K` and `Darby3K` of the open-source `fluids`
    # library (fluids/fittings.py).
    #   Hooper2K(Di=2., Re=10000., name='Valve, Globe, Standard')  ->  6.15
    #   Hooper2K(Di=2., Re=10000., K1=900, Kinfty=4)               ->  6.09
    #   Darby3K(NPS=12., Re=10000., K1=950, Ki=0.25, Kd=4)         ->  0.819510280626355
    assert standards.get_2k_factor("globe_valve", 10000.0, Diameter(2, "in")) == pytest.approx(
        6.15, rel=1e-12)
    assert standards.k_2k(900, 4, 10000.0, 2.0) == pytest.approx(6.09, rel=1e-12)
    assert standards.k_3k(950, 0.25, 4, 10000.0, 12.0) == pytest.approx(
        0.819510280626355, rel=1e-12)


def test_3k_formula_by_hand():
    # K1 = 800, Ki = 0.14, Kd = 4.0 at Re = 105 000, Dn = 2 in:
    #   2^0.3 = 1.23114
    #   K = 800 / 105000 + 0.14 * (1 + 4.0 / 1.23114)
    #     = 0.00762 + 0.14 * 4.24901 = 0.00762 + 0.59486 = 0.60248
    assert standards.k_3k(800, 0.14, 4.0, 105000.0, 2) == pytest.approx(0.60248, rel=1e-4)
    assert standards.k_3k(800, 0.14, 4.0, 100.0, 2) == pytest.approx(8.59486, rel=1e-5)
    assert standards.k_3k(800, 0.14, 4.0, 0.0, 2) == pytest.approx(0.59486, rel=1e-5)


def test_2k_elbow_by_hand():
    # 90 deg standard (R/D = 1) screwed elbow: K1 = 800, Kinf = 0.40
    #   ID = 102.26 mm = 4.02598 in
    #   K  = 800 / 188498 + 0.40 * (1 + 1 / 4.02598)
    #      = 0.004244 + 0.499355 = 0.50360
    #   dp = 0.50360 * 1422.28 = 716.26 Pa
    loss, calc = _loss("2k", "standard_elbow_90_deg")
    expected_k = 800.0 / _reynolds() + 0.40 * (1.0 + 0.0254 / D_4IN_STD)

    assert loss["fitting_method"] == "2-K"
    assert loss["nominal_size_in"] is None  # the 2-K method works on the bore
    assert loss["k_factor"] == pytest.approx(expected_k, rel=1e-5)
    assert loss["k_factor"] == pytest.approx(0.50360, rel=1e-4)
    assert loss["dp_Pa"] == pytest.approx(716.26, rel=1e-4)
    assert calc["minor_dp_pa"] == pytest.approx(loss["dp_Pa"], rel=1e-12)


@pytest.mark.parametrize("fitting_type, k1, k_inf", [
    # Perry's 9th ed. Table 6-6 (the same values in Couper et al., Table 6.5).
    ("standard_elbow_90_deg", 800, 0.40),      # 90 deg, standard (R/D = 1), screwed
    ("standard_elbow_45_deg", 500, 0.20),      # 45 deg, standard (R/D = 1)
    ("long_radius_90_deg", 800, 0.20),         # 90 deg, long radius (R/D = 1.5)
    ("miter_bends_alpha_90", 1000, 1.15),      # 90 deg, mitered, 1 weld
    ("standard_tee_through_flow", 200, 0.10),  # tees, run through, screwed
    ("standard_tee_through_branch", 500, 0.70),  # tees, used as elbows, standard, screwed
    ("gate_valve", 300, 0.10),                 # gate, ball or plug, full line size
    ("ball_valve", 300, 0.10),
    ("plug_valve_straightway", 300, 0.10),
    ("globe_valve", 1500, 4.00),               # globe, standard
    ("angle_valve", 1000, 2.00),               # globe, angle or Y-type
    ("swing_check_valve", 1500, 1.50),         # check, swing
    ("lift_check_valve", 2000, 10.0),          # check, lift
])
def test_2k_constants_and_formula(fitting_type, k1, k_inf):
    assert standards.HOOPER_2K_TABLE[fitting_type][:2] == (k1, k_inf)
    for d_in, re in ((0.622, 150.0), (2.067, 1.0e4), (11.938, 2.5e6)):
        expected = k1 / re + k_inf * (1.0 + 1.0 / d_in)
        got = standards.get_2k_factor(fitting_type, re, Diameter(d_in, "in"))
        assert got == pytest.approx(expected, rel=1e-12)
        # A number is a bore in metres.
        assert standards.get_2k_factor(fitting_type, re, d_in * 0.0254) == pytest.approx(
            expected, rel=1e-12)


def test_2k_reads_the_bore():
    std, _ = _loss("2k", "gate_valve")
    xs, _ = _loss("2k", "gate_valve", schedule="XS")  # bore 97.18 mm
    assert std["k_factor"] == pytest.approx(
        300.0 / _reynolds() + 0.10 * (1.0 + 25.4 / 102.26), rel=1e-5)
    assert xs["k_factor"] == pytest.approx(
        300.0 / _reynolds(0.09718) + 0.10 * (1.0 + 25.4 / 97.18), rel=1e-5)


# ----------------------------------------------------------------------------
# What a method does not cover falls back to the default rule
# ----------------------------------------------------------------------------

@pytest.mark.parametrize("method, fitting_type", [
    ("crane", "sudden_contraction"), ("crane", "sudden_expansion"),
    ("3k", "exit"), ("3k", "entrance_sharp"), ("3k", "miter_bends_alpha_30"),
    ("3k", "sudden_contraction"),
    ("2k", "exit"), ("2k", "plug_valve_branch_flow"), ("2k", "miter_bends_alpha_60"),
])
def test_fitting_not_in_the_method_table_falls_back_with_a_warning(method, fitting_type):
    default, _ = _loss("max", fitting_type)
    with pytest.warns(UserWarning, match="default rule") as caught:
        loss, calc = _loss(method, fitting_type)

    assert fitting_type in str(caught[0].message)
    assert loss["requested_method"] == method
    assert loss["fitting_method"] == default["fitting_method"]
    assert loss["fitting_method"] in ("K", "Le/D")
    assert fitting_type in loss["fallback"]
    assert loss["table_row"] is None and loss["nominal_size_in"] is None
    for key in ("k_factor", "le_over_d", "dp_k_Pa", "dp_le_Pa", "dp_Pa", "data_source"):
        assert loss[key] == default[key]
    assert calc["minor_dp_pa"] == pytest.approx(default["dp_Pa"], rel=1e-12)


@pytest.mark.parametrize("nominal_in", [0.375, 3.5, 30])
def test_crane_size_outside_the_ft_table_falls_back_with_a_warning(nominal_in):
    default, _ = _loss("max", "standard_elbow_90_deg", nominal_in=nominal_in)
    with pytest.warns(UserWarning, match="friction factor table has no nominal size"):
        loss, _ = _loss("crane", "standard_elbow_90_deg", nominal_in=nominal_in)

    assert loss["fitting_method"] == default["fitting_method"]
    assert loss["dp_Pa"] == default["dp_Pa"]
    assert "1/2 in to 24 in" in loss["fallback"]


def test_only_the_uncovered_fitting_falls_back():
    fittings = [Fitting("standard_elbow_90_deg", quantity=2), Fitting("sudden_contraction")]
    with pytest.warns(UserWarning, match="sudden_contraction"):
        calc = _engine(fitting_method="crane")._pipe_calculation(_pipe(fittings=fittings), Q)
    elbows, contraction = calc["fitting_losses"]
    dyn = _dynamic_pressure()

    assert elbows["fitting_method"] == "Crane" and elbows["fallback"] is None
    assert contraction["fitting_method"] == "K" and contraction["fallback"] is not None
    # 2 x 0.51 by Crane + K = 0.42 from the K_FACTORS table.
    assert calc["minor_dp_pa"] == pytest.approx((2 * 0.51 + 0.42) * dyn, rel=1e-4)


def test_unknown_fitting_still_adds_nothing():
    with pytest.warns(UserWarning):
        loss, calc = _loss("crane", "no_such_fitting")
    assert loss["fitting_method"] is None
    assert loss["dp_Pa"] == 0.0
    assert calc["minor_dp_pa"] == 0.0


def test_covered_fittings_do_not_warn():
    fittings = [Fitting("standard_elbow_90_deg"), Fitting("gate_valve"), Fitting("lift_check_valve")]
    for method in ("crane", "3k", "2k"):
        with warnings.catch_warnings():
            warnings.simplefilter("error")
            _engine(fitting_method=method)._pipe_calculation(_pipe(fittings=fittings), Q)


def test_method_tables_only_name_fittings_the_library_knows():
    known = set(standards.K_FACTORS) | set(standards.EQUIVALENT_LENGTHS)
    for table in (standards.CRANE_K_TABLE, standards.DARBY_3K_TABLE, standards.HOOPER_2K_TABLE):
        assert set(table) <= known
    # What each method leaves to the default rule.
    assert known - set(standards.CRANE_K_TABLE) == {"sudden_contraction", "sudden_expansion"}
    assert known - set(standards.DARBY_3K_TABLE) == {
        "miter_bends_alpha_0", "miter_bends_alpha_30", "miter_bends_alpha_60",
        "sudden_contraction", "sudden_expansion", "entrance_sharp", "entrance_rounded", "exit",
    }
    assert known - set(standards.HOOPER_2K_TABLE) == {
        "plug_valve_3_way_through_flow", "plug_valve_branch_flow",
        "miter_bends_alpha_0", "miter_bends_alpha_30", "miter_bends_alpha_60",
        "sudden_contraction", "sudden_expansion", "entrance_sharp", "entrance_rounded", "exit",
    }


# ----------------------------------------------------------------------------
# Quantity, user values, bore-only pipes
# ----------------------------------------------------------------------------

@pytest.mark.parametrize("method", ["crane", "3k", "2k"])
def test_quantity_multiplies_the_loss(method):
    one, _ = _loss(method, "standard_elbow_90_deg")
    four, _ = _loss(method, "standard_elbow_90_deg", quantity=4)
    assert four["k_factor"] == one["k_factor"]
    assert four["dp_Pa"] == pytest.approx(4 * one["dp_Pa"], rel=1e-12)


@pytest.mark.parametrize("method", ["crane", "3k", "2k"])
def test_a_k_set_on_the_fitting_is_used_whatever_the_method(method):
    valve = Fitting("globe_valve")
    valve.K = 6.5
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        calc = _engine(fitting_method=method)._pipe_calculation(_pipe(fittings=[valve]), Q)
    loss = calc["fitting_losses"][0]

    assert loss["data_source"] == "given"
    assert loss["fitting_method"] == "K"
    assert loss["fallback"] is None
    assert loss["dp_Pa"] == pytest.approx(6.5 * _dynamic_pressure(), rel=1e-4)


def test_pipe_given_by_its_bore_takes_the_nearest_standard_size():
    # Bore 102.26 mm with no nominal size: 4 in STD is the nearest STD bore.
    pipe = Pipe("P", internal_diameter=Diameter(102.26, "mm"), length=Length(100, "m"))
    pipe.fittings = [Fitting("standard_elbow_90_deg")]
    assert pipe.nominal_diameter is None

    crane = _engine(fitting_method="crane")._pipe_calculation(pipe, Q)["fitting_losses"][0]
    darby = _engine(fitting_method="3k")._pipe_calculation(pipe, Q)["fitting_losses"][0]
    with_size, _ = _loss("crane", "standard_elbow_90_deg")

    assert crane["nominal_size_in"] == 4 and darby["nominal_size_in"] == 4
    assert crane["k_factor"] == pytest.approx(0.51, rel=1e-12)
    assert crane["dp_Pa"] == pytest.approx(with_size["dp_Pa"], rel=1e-12)
    assert darby["fitting_method"] == "3-K"


def test_nominal_size_for_bore():
    size = standards.nominal_size_for_bore
    assert size(Diameter(102.26, "mm")) == Diameter(4, "in")   # 4 in STD
    assert size(Diameter(100, "mm")) == Diameter(4, "in")
    assert size(Diameter(97.18, "mm")) == Diameter(4, "in")    # 4 in XS: 3 1/2 in STD is 90.12
    assert size(Diameter(77.92, "mm")) == Diameter(3, "in")
    assert size(Diameter(336.54, "mm")) == Diameter(14, "in")  # 355.6 - 2 x 9.53
    # Outside the STD bores of the table (6.84 mm to 1199.94 mm), or not a Diameter.
    assert size(Diameter(5, "mm")) is None
    assert size(Diameter(1.3, "m")) is None
    assert size(0.1) is None


def test_bore_outside_the_pipe_table_falls_back():
    pipe = Pipe("P", internal_diameter=Diameter(1.3, "m"), length=Length(100, "m"))
    pipe.fittings = [Fitting("standard_elbow_90_deg")]
    with pytest.warns(UserWarning, match="nominal pipe size is not known"):
        loss = _engine(fitting_method="3k")._pipe_calculation(pipe, Q)["fitting_losses"][0]
    assert loss["fitting_method"] in ("K", "Le/D")
    assert loss["fallback"] is not None


# ----------------------------------------------------------------------------
# Every route carries the chosen method
# ----------------------------------------------------------------------------

def _run(**specs):
    return _quiet(_engine(**specs).run)


@pytest.mark.parametrize("method, label, dp_elbow", [
    ("crane", "Crane", 725.36),
    ("3k", "3-K", 730.63),
    ("2k", "2-K", 716.26),
])
def test_single_pipe_run_reports_the_method(method, label, dp_elbow):
    fittings = [Fitting("standard_elbow_90_deg")]
    bare = _run(nominal_diameter=Diameter(4, "in"))
    result = _run(nominal_diameter=Diameter(4, "in"), fittings=fittings, fitting_method=method)

    component = result.results["components"][0]
    loss = component["fitting_losses"][0]
    assert loss["fitting_method"] == label
    assert loss["requested_method"] == method
    assert loss["dp_Pa"] == pytest.approx(dp_elbow, rel=1e-4)
    extra = (result.results["summary"]["total_pressure_drop_Pa"]
             - bare.results["summary"]["total_pressure_drop_Pa"])
    assert extra == pytest.approx(dp_elbow, rel=1e-4)


def test_hazen_williams_route_with_a_method():
    fittings = [Fitting("standard_elbow_90_deg")]
    result = _run(nominal_diameter=Diameter(4, "in"), fittings=fittings,
                  method="hazen_williams", fitting_method="crane")
    loss = result.results["components"][0]["fitting_losses"][0]
    assert loss["fitting_method"] == "Crane"
    assert loss["dp_Pa"] == pytest.approx(725.36, rel=1e-4)


def test_sizing_uses_the_ft_of_the_size_it_selects():
    # 2 globe valves + 6 elbows, 100 m, 50 m3/h water, 50 kPa available.
    fittings = [Fitting("globe_valve", quantity=2), Fitting("standard_elbow_90_deg", quantity=6)]
    result = _run(fittings=fittings, available_dp=Pressure(50, "kPa"), fitting_method="crane")

    component = result.results["components"][0]
    nominal_in = component["nominal_diameter"].to("in").original_value
    ft = dict(CRANE_FT_PAGE_A26)[nominal_in]
    valves, elbows = component["fitting_losses"]
    assert valves["fitting_method"] == elbows["fitting_method"] == "Crane"
    assert valves["nominal_size_in"] == elbows["nominal_size_in"] == nominal_in
    assert valves["k_factor"] == pytest.approx(340 * ft, rel=1e-12)
    assert elbows["k_factor"] == pytest.approx(30 * ft, rel=1e-12)
    assert result.results["summary"]["total_pressure_drop_Pa"] <= 50e3

    # The same line calculated at that size gives the same losses.
    check = _run(nominal_diameter=component["nominal_diameter"], fittings=fittings,
                 fitting_method="crane")
    assert check.results["summary"]["total_pressure_drop_Pa"] == pytest.approx(
        result.results["summary"]["total_pressure_drop_Pa"], rel=1e-9)


def test_series_network_uses_the_method_in_every_pipe():
    net = PipelineNetwork.series("line")
    net.add(_pipe("P1", 60.0, [Fitting("standard_elbow_90_deg", quantity=2)]))
    net.add(_pipe("P2", 40.0, [Fitting("gate_valve")], nominal_in=3))
    engine = PipelineEngine().fit(fluid=Water(), flowrate=Q, network=net, fitting_method="crane")
    result = _quiet(engine.run)

    pipes = [c for c in result.results["components"] if c.get("type") == "pipe"]
    assert len(pipes) == 2
    by_name = {c["name"]: c["fitting_losses"][0] for c in pipes}
    # 4 in: 2 x 30 x 0.017; 3 in: 8 x 0.018.
    assert by_name["P1"]["fitting_method"] == "Crane"
    assert by_name["P1"]["k_factor"] == pytest.approx(0.51, rel=1e-12)
    assert by_name["P1"]["dp_Pa"] == pytest.approx(2 * 0.51 * _dynamic_pressure(), rel=1e-4)
    assert by_name["P2"]["k_factor"] == pytest.approx(8 * 0.018, rel=1e-12)
    assert by_name["P2"]["dp_Pa"] == pytest.approx(
        8 * 0.018 * _dynamic_pressure(0.07792), rel=1e-4)
