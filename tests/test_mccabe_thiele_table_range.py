"""DistillationStageCount, McCabe-Thiele mode: a tabulated equilibrium curve
that does not cover the column.

Outside a table the curve is not known. The stepping used to take "no
equilibrium point found for this vapour" for "the bottoms composition is
reached":

* a table whose highest y is below xD returned ONE stage, because the very
  first step found no liquid in equilibrium with y = xD;
* a table whose lowest x is above xB ended on the first vapour leaner than
  the first tabulated y, whether or not that liquid was down to xB.

Both now raise a ValueError that says which end is missing. Completing the
table with the pure-component end points (0, 0) and (1, 1) gives the count.

The measured table is acetone (A) and water (B) at 101.3 kPa from Perry's
Chemical Engineers' Handbook, 8th ed., Table 13-1, p. 13-7 (mole fraction of
acetone in the liquid and in the vapour). It runs from x = 0.05 to x = 0.95
and has no end points.
"""

import pytest

from processpi.calculations.mass_transfer import DistillationStageCount


# Perry 8th ed., Table 13-1, p. 13-7: acetone-water, 101.3 kPa.
ACETONE_WATER = [
    (0.0500, 0.6381),
    (0.1000, 0.7301),
    (0.1500, 0.7716),
    (0.2000, 0.7916),
    (0.3000, 0.8124),
    (0.4000, 0.8269),
    (0.5000, 0.8387),
    (0.6000, 0.8532),
    (0.7000, 0.8712),
    (0.8000, 0.8950),
    (0.9000, 0.9335),
    (0.9500, 0.9627),
]


def _alpha_curve(alpha):
    return lambda x: alpha * x / (1 + (alpha - 1) * x)


# Constant relative volatility 2.5, tabulated from x = 0.1 to 0.9.
ALPHA_TABLE = [(i / 10, _alpha_curve(2.5)(i / 10)) for i in range(1, 10)]


def _stages(eq_curve, **kwargs):
    return DistillationStageCount(mode="mccabe_thiele", eq_curve=eq_curve, **kwargs).calculate()


def _x_on_table(table, y):
    """Liquid in equilibrium with vapour y, by straight lines between points.

    A vapour leaner than the first point has a liquid no richer than the
    first tabulated x; that x is returned (the tests keep it at or below xB).
    """
    if y <= table[0][1]:
        return table[0][0]
    for (x0, y0), (x1, y1) in zip(table, table[1:]):
        if y0 <= y <= y1:
            return x0 + (x1 - x0) * (y - y0) / (y1 - y0)
    raise AssertionError(f"y = {y} is outside the table")


def _independent_count(table, xD, xB, zF, R):
    """McCabe-Thiele for a saturated liquid feed (q = 1), stepped directly.

    Not the class's method: the liquid composition comes from inverse
    interpolation of the table, where the class bisects y(x).
    """
    slope = R / (R + 1.0)
    intercept = xD / (R + 1.0)
    y_feed = slope * zF + intercept
    strip_slope = (y_feed - xB) / (zF - xB)
    y, n = xD, 0
    while n < 400:
        x = _x_on_table(table, y)
        n += 1
        if x <= xB:
            return n
        y = slope * x + intercept if x >= zF else xB + strip_slope * (x - xB)
    raise AssertionError("did not reach xB")


# ---------------------------------------------------------------------------
# A table that stops below the distillate composition
# ---------------------------------------------------------------------------

def test_table_ending_below_xD_is_refused_not_one_stage():
    # The table's highest y is 0.9627 and the first step needs the liquid in
    # equilibrium with y = xD = 0.97. It used to return N_theoretical = 1.
    with pytest.raises(ValueError, match="xD"):
        _stages(ACETONE_WATER, xD=0.97, xB=0.05, zF=0.5, R=2, q=1)


def test_message_names_the_missing_end_and_the_remedy():
    with pytest.raises(ValueError) as error:
        _stages(ACETONE_WATER, xD=0.97, xB=0.05, zF=0.5, R=2, q=1)
    message = str(error.value)
    assert "0.9627" in message
    assert "0.97" in message
    assert "(1, 1)" in message


def test_same_column_with_the_end_point_added():
    # First step by hand, between (0.95, 0.9627) and (1, 1):
    #   x1 = 0.95 + 0.05 * (0.97 - 0.9627) / (1 - 0.9627) = 0.959786
    #   y2 = (2/3) * 0.959786 + 0.97 / 3 = 0.963191
    # and so on down to xB: 11 stages, 9 of them above the feed.
    table = ACETONE_WATER + [(1.0, 1.0)]
    assert _x_on_table(table, 0.97) == pytest.approx(0.959786, abs=1e-6)
    out = _stages(table, xD=0.97, xB=0.05, zF=0.5, R=2, q=1)
    assert out["N_theoretical"] == _independent_count(table, 0.97, 0.05, 0.5, 2.0) == 11
    assert out["rectifying_stages"] == 9


def test_highest_tabulated_y_equal_to_xD_is_refused():
    # y = xD is met only at the last point; beyond it the curve is unknown.
    with pytest.raises(ValueError, match="xD"):
        _stages(ACETONE_WATER, xD=0.9627, xB=0.05, zF=0.5, R=2, q=1)


# ---------------------------------------------------------------------------
# A table that starts above the bottoms composition
# ---------------------------------------------------------------------------

def test_table_starting_above_xB_is_refused_not_a_short_count():
    # alpha = 2.5, xD 0.95, xB 0.05, zF 0.5, R 2: 11 stages (next test).
    # With the table starting at x = 0.1 it used to return 10.
    with pytest.raises(ValueError, match="xB"):
        _stages(ALPHA_TABLE, xD=0.95, xB=0.05, zF=0.5, R=2, q=1)


def test_same_column_with_both_end_points_matches_the_exact_curve():
    table = [(0.0, 0.0)] + ALPHA_TABLE + [(1.0, 1.0)]
    from_table = _stages(table, xD=0.95, xB=0.05, zF=0.5, R=2, q=1)
    from_curve = _stages(_alpha_curve(2.5), xD=0.95, xB=0.05, zF=0.5, R=2, q=1)
    assert from_table["N_theoretical"] == from_curve["N_theoretical"] == 11
    assert from_table["N_theoretical"] == _independent_count(table, 0.95, 0.05, 0.5, 2.0)


def test_perry_table_starting_above_xB_is_refused():
    with pytest.raises(ValueError) as error:
        _stages(ACETONE_WATER, xD=0.95, xB=0.02, zF=0.5, R=2, q=1)
    message = str(error.value)
    assert "0.05" in message
    assert "0.02" in message
    assert "(0, 0)" in message


def test_perry_table_with_the_lower_end_point_added():
    table = [(0.0, 0.0)] + ACETONE_WATER
    out = _stages(table, xD=0.95, xB=0.02, zF=0.5, R=2, q=1)
    assert out["N_theoretical"] == _independent_count(table, 0.95, 0.02, 0.5, 2.0) == 7


# ---------------------------------------------------------------------------
# A callable curve that tops out below the vapour it is asked for
# ---------------------------------------------------------------------------

def test_callable_that_stops_below_xD_is_refused_not_one_stage():
    # A fitted curve with y(1) = 0.96 and xD = 0.97: used to return 1 stage.
    curve = lambda x: 0.96 * _alpha_curve(2.5)(x)
    with pytest.raises(ValueError, match="0.96"):
        _stages(curve, xD=0.97, xB=0.05, zF=0.5, R=3, q=1)


# ---------------------------------------------------------------------------
# What must not change
# ---------------------------------------------------------------------------

def test_table_that_covers_the_column_is_unchanged():
    # Lowest x = 0.05 = xB and highest y = 0.9627 > xD = 0.95.
    out = _stages(ACETONE_WATER, xD=0.95, xB=0.05, zF=0.5, R=2, q=1)
    assert out["N_theoretical"] == 7
    assert out["rectifying_stages"] == 5
    assert out["stripping_stages"] == 2


def test_alpha_table_inside_its_range_is_unchanged():
    # xB = 0.1 is the first tabulated x and y(0.9) = 0.9574 > xD = 0.9.
    from_table = _stages(ALPHA_TABLE, xD=0.9, xB=0.1, zF=0.5, R=2, q=1)
    from_curve = _stages(_alpha_curve(2.5), xD=0.9, xB=0.1, zF=0.5, R=2, q=1)
    assert from_table["N_theoretical"] == from_curve["N_theoretical"] == 8


def test_callable_that_reaches_above_xD_is_unchanged():
    curve = lambda x: 0.96 * _alpha_curve(2.5)(x)
    assert _stages(curve, xD=0.9, xB=0.05, zF=0.5, R=3, q=1)["N_theoretical"] == 10
