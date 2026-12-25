"""
Kremser shortcut for gas absorbers and strippers: the book examples, an
independent stage-by-stage balance, the limits, and AbsorptionEngine.

Reference values:
- Perry 8: Perry's Chemical Engineers' Handbook, 8th ed., Section 14,
  "Design of Gas Absorption Systems", pp. 14-12 to 14-20 (Examples 4, 6, 7, 8).
- Perry 9: the same section of the 9th ed. (Example 14-3, corrected there).
- Couper: Couper, Penney, Fair and Walas, Chemical Process Equipment:
  Selection and Design, 2nd ed., pp. 423-424 (Example 13.11).
"""

import contextlib
import io
import math
import pathlib
import re

import numpy as np
import pytest

from processpi.equipment import AbsorptionEngine, AbsorptionResults
from processpi.equipment.absorption import kremser
from processpi.units import Length, MassFlowRate, MolarFlowRate


# ----------------------------------------------------------------------
# Independent models used as references
# ----------------------------------------------------------------------
def stage_by_stage(n, liquid, gas, m, x_in, y_in):
    """
    N ideal stages solved as a linear system, with none of the Kremser algebra.

    Stage 1 is the top. On stage i the liquid from above and the gas from
    below meet and leave in equilibrium, y_i = m x_i:
        L x_(i-1) + G m x_(i+1) = (L + G m) x_i,   x_0 = x_in,   m x_(N+1) = y_in.
    Returns (y_out, x_out): the gas leaving stage 1 and the liquid leaving stage N.
    """
    a = np.zeros((n, n))
    b = np.zeros(n)
    for i in range(n):
        a[i, i] = liquid + gas * m
        if i > 0:
            a[i, i - 1] = -liquid
        else:
            b[i] += liquid * x_in
        if i < n - 1:
            a[i, i + 1] = -gas * m
        else:
            b[i] += gas * y_in
    x = np.linalg.solve(a, b)
    return m * x[0], x[-1]


def exact_stage_by_stage(n, liquid, gas, m, x_in, y_in):
    """
    N ideal stages with nothing taken as dilute: the inert gas and the
    solute-free liquid are constant, the total flows change with the solute
    they carry, and each stage is at y = m x in mole fractions. Newton's method
    on the mole ratios X_i. Returns (y_out, x_out).
    """
    g_inert, l_inert = gas * (1.0 - y_in), liquid * (1.0 - x_in)
    y_ratio_in, x_ratio_in = y_in / (1.0 - y_in), x_in / (1.0 - x_in)

    def gas_ratio(x_ratio):
        y = m * x_ratio / (1.0 + x_ratio)
        return y / (1.0 - y)

    def residual(x_ratio):
        r = np.zeros(n)
        for i in range(n):
            above = x_ratio_in if i == 0 else x_ratio[i - 1]
            below = y_ratio_in if i == n - 1 else gas_ratio(x_ratio[i + 1])
            r[i] = l_inert * above + g_inert * below - l_inert * x_ratio[i] - g_inert * gas_ratio(x_ratio[i])
        return r

    hi = max(y_ratio_in / m, x_ratio_in)
    x_ratio = np.linspace(0.5 * (x_ratio_in + hi) if y_in > m * x_in else 0.9 * x_ratio_in, 0.5 * hi, n)
    for _ in range(500):
        r = residual(x_ratio)
        jac = np.zeros((n, n))
        for j in range(n):
            step = 1e-7 * max(x_ratio[j], 1e-12)
            shifted = x_ratio.copy()
            shifted[j] += step
            jac[:, j] = (residual(shifted) - r) / step
        change = np.linalg.solve(jac, -r)
        x_ratio = np.maximum(x_ratio + change, 1e-15)
        if np.max(np.abs(change)) < 1e-16:
            break
    assert np.max(np.abs(residual(x_ratio))) < 1e-12 * max(gas, liquid)
    y_ratio_out = gas_ratio(x_ratio[0])
    return y_ratio_out / (1.0 + y_ratio_out), x_ratio[-1] / (1.0 + x_ratio[-1])


# ----------------------------------------------------------------------
# Book examples
# ----------------------------------------------------------------------
def test_perry_example_4_steam_stripper_stages():
    # Perry 8, Example 4, p. 14-15: acetone stripped from water with steam,
    # 99.9 % recovery, S = m G / L = 1.4, pure steam.
    # N = ln[(1 - 0.714)(1000) + 0.714] / ln(1.4) = 16.8 theoretical trays.
    assert kremser.kremser_stages(1.4, 0.999) == pytest.approx(16.8, abs=0.05)
    # The same line written out, Eq. (14-40), with A = 1 / S not rounded to 0.714:
    assert kremser.kremser_stages(1.4, 0.999) == pytest.approx(
        math.log((1 - 1 / 1.4) * 1000 + 1 / 1.4) / math.log(1.4), rel=1e-12)


def test_perry_example_4_through_the_engine():
    # K = y/x = 33, feed 0.573 mole % acetone, overall tray efficiency 30 %.
    result = AbsorptionEngine(name="Steam stripper").fit(
        operation="stripper", m=33, x_in=0.00573, recovery=0.999, stripping_factor=1.4, tray_efficiency=0.30).run()
    assert result["stages"] == pytest.approx(16.8, abs=0.05)
    assert result["x_out"] == pytest.approx(0.00573 * 0.001, rel=1e-12)
    # The book divides the rounded 16.8 by 0.3 and gets 56 trays. Unrounded,
    # 16.81 / 0.30 = 56.05, and the engine rounds trays up, as DistillationColumn does.
    assert result["stages"] / 0.30 == pytest.approx(56, abs=0.1)
    assert result["actual_trays"] == 57


def test_perry_example_7_recovery_limit_of_a_volatile_component():
    # Perry 8, Example 7, p. 14-18: acetaldehyde, y/x = 8.2 at 31.5 C, L/G = 3.1.
    # S = 8.2 / 3.1 = 2.64, y1 / y2 = S / (S - 1) = 1.61 with many stages,
    # "38 percent recovery".
    a = kremser.absorption_factor(3.1, 1.0, 8.2)
    assert 1.0 / a == pytest.approx(2.64, abs=0.01)
    assert kremser.limiting_fraction(a) == pytest.approx(0.38, abs=0.005)
    assert 1.0 / (1.0 - kremser.limiting_fraction(a)) == pytest.approx(1.61, abs=0.005)
    # The Kremser equation tends to that limit as the stages grow.
    assert kremser.kremser_fraction(a, 200) == pytest.approx(a, rel=1e-12)


PERRY_EXAMPLE_8 = [
    # component, mole % in the feed gas, K, A0, Y2 (mol per 100 mol feed), exit gas mole %
    ("Methane", 68.0, 74.137, 0.010, 67.3, 79.1),
    ("Ethane", 10.0, 12.000, 0.062, 9.4, 11.1),
    ("Propane", 8.0, 3.429, 0.216, 6.3, 7.4),
    ("Butane", 8.0, 0.833, 0.890, 2.0, 2.4),
    ("Pentane", 4.0, 0.233, 3.182, 0.027, 0.03),
]


def test_perry_example_8_absorption_factor_by_trial():
    # Perry 8, Example 8, pp. 14-19, 14-20: four theoretical trays, 75 %
    # recovery of butane: "A0 for butane is found to be equal to 0.89 ... by
    # using a trial-and-error method", and L/G = A0 K = 0.89 x 0.833 = 0.74.
    a_butane = kremser.kremser_factor(0.75, 4)
    assert a_butane == pytest.approx(0.89, abs=0.005)
    assert kremser.kremser_fraction(a_butane, 4) == pytest.approx(0.75, rel=1e-12)
    assert a_butane * 0.833 == pytest.approx(0.74, abs=0.005)


def test_perry_example_8_exit_gas_table():
    # A0 of each component = 0.89 (0.833 / K), then Eq. (14-55) with N = 4.
    exit_moles = {}
    for name, feed, k_value, a_book, y2_book, _ in PERRY_EXAMPLE_8:
        a0 = 0.89 * 0.833 / k_value
        assert a0 == pytest.approx(a_book, abs=0.0005)
        exit_moles[name] = feed * (1.0 - kremser.kremser_fraction(a0, 4))
        # To the digits the book prints (one decimal; three for pentane).
        assert exit_moles[name] == pytest.approx(y2_book, abs=0.0005 if name == "Pentane" else 0.05)

    # C6 plus (2.0 mole %, K = 0.065, A0 = 11.406): both editions print
    # Y2 = 0.0012. Eq. (14-55) with N = 4 gives 0.00011, ten times less; 0.0012
    # is what the equation gives with N = 3. The row is kept out of the
    # comparison above and the code value is pinned here.
    a_c6 = 0.89 * 0.833 / 0.065
    assert a_c6 == pytest.approx(11.406, abs=0.0005)
    exit_moles["C6 plus"] = 2.0 * (1.0 - kremser.kremser_fraction(a_c6, 4))
    assert exit_moles["C6 plus"] == pytest.approx(0.000108, abs=5e-7)
    assert 2.0 * (1.0 - kremser.kremser_fraction(a_c6, 3)) == pytest.approx(0.0012, abs=5e-5)

    # Exit gas composition. The book divides its rounded Y2 column
    # (67.3 / 85.03 = 79.15, printed 79.1), so it is matched to 0.1.
    total = sum(exit_moles.values())
    for name, _, _, _, _, percent_book in PERRY_EXAMPLE_8:
        assert 100.0 * exit_moles[name] / total == pytest.approx(percent_book, abs=0.11)


COUPER_EXAMPLE_13_11 = [
    # component, z_f, K, A_e, fraction absorbed, b (mol absorbed per 100 mol feed)
    ("C1", 0.253, 54.0, 0.00728, 0.00728, 0.18),
    ("C2", 0.179, 14.0, 0.02776, 0.02776, 0.50),
    ("C3", 0.222, 3.5, 0.1068, 0.1068, 2.37),
    ("nC4", 0.240, 0.5, 0.644, 0.600, 14.40),
    ("nC5", 0.105, 0.2, 1.4766, 0.9208, 9.67),
]


def test_couper_example_13_11_absorber_by_the_absorption_factor_method():
    # Couper, Example 13.11, p. 424: 60 % of the n-butane removed in a 4-tray
    # tower. "phi = (Ae^5 - Ae) / (Ae^5 - 1) = 0.6, Ae = 0.644, by trial."
    assert kremser.kremser_factor(0.6, 4) == pytest.approx(0.644, abs=0.0005)

    # Lean oil 12.46 mol and 27 mol absorbed per 100 mol of feed gas:
    # A at the top tray = L_d / (K 73), at the bottom tray = (L_d + 27) / (K 100),
    # A_e from Edmister's formula, then the Kremser-Brown fraction with N = 4.
    lean_oil, absorbed = 12.46, 27.0
    total = 0.0
    for name, z, k_value, ae_book, phi_book, b_book in COUPER_EXAMPLE_13_11:
        a_top = lean_oil / (k_value * (100.0 - absorbed))
        a_bottom = (lean_oil + absorbed) / (k_value * 100.0)
        ae = kremser.effective_absorption_factor(a_bottom, a_top)
        phi = kremser.kremser_fraction(ae, 4)
        b = 100.0 * z * phi
        total += b
        assert ae == pytest.approx(ae_book, rel=1e-3), name
        assert phi == pytest.approx(phi_book, rel=1e-3), name
        # The book's 14.40 for n-butane is 0.600 x 24; unrounded it is 14.39.
        assert b == pytest.approx(b_book, abs=0.011), name
    assert total == pytest.approx(27.12, abs=0.011)


def test_perry_example_6_transfer_units_with_a_curved_equilibrium_line():
    # Perry 8, Example 6, p. 14-18: acetone into water, adiabatic.
    # m2 G / L = 0.599, K1 G / L = 0.799, exit gas at 1/400 of the inlet:
    # N_OG = 1 / (1 - 0.599) ln[(1 - 0.599)^2 / (1 - 0.799) (400) + 0.599] = 14.4,
    # and h_T = (14.4)(0.7)(1.5) = 15.1 m.
    n_og = kremser.transfer_units_curved_equilibrium(1 / 0.599, 1 / 0.799, 1 - 1 / 400)
    assert n_og == pytest.approx(14.4, abs=0.05)
    assert n_og * 0.7 * 1.5 == pytest.approx(15.1, abs=0.05)


def test_curved_equilibrium_line_reduces_to_colburn_when_it_is_straight():
    for a, fraction in ((1.3, 0.9), (2.5, 0.999), (10.0, 0.5)):
        assert kremser.transfer_units_curved_equilibrium(a, a, fraction) == pytest.approx(
            kremser.transfer_units(a, fraction), rel=1e-12)
    # A steeper line at the rich end (smaller factor at the bottom) needs more transfer units.
    assert kremser.transfer_units_curved_equilibrium(1.6, 1.3, 0.99) > kremser.transfer_units(1.6, 0.99)
    with pytest.raises(ValueError):
        kremser.transfer_units_curved_equilibrium(1.6, 1.0, 0.99)


def test_perry_9th_example_14_3_air_stripping_of_tce():
    # Perry 9, Example 14-3: 3.0 m of packing, H_OL = 0.8 m, N_OL = 3.75;
    # water in at 38 ppmw. "N_OL = ln(38 / ppm_exit) = 3.75. Solving,
    # ppm_exit = 0.9"; at twice the height, "0.021 ... a concentration
    # reduction by a factor of 43". ln(x_in / x_out) is Eq. (14-28) with
    # L / (m G) = 0, an infinite stripping factor.
    exit_3m = 38.0 * (1.0 - kremser.transfer_units_fraction(math.inf, 3.0 / 0.8))
    exit_6m = 38.0 * (1.0 - kremser.transfer_units_fraction(math.inf, 6.0 / 0.8))
    assert exit_3m == pytest.approx(0.9, abs=0.05)
    assert exit_6m == pytest.approx(0.021, abs=0.0005)
    assert exit_3m / exit_6m == pytest.approx(43, abs=0.5)
    assert kremser.transfer_units(math.inf, 1.0 - exit_3m / 38.0) == pytest.approx(3.75, rel=1e-12)

    # With the example's own data, m = 417 and L / G = 23.7 mol/mol, the
    # stripping factor is 17.6 and Eq. (14-28) gives 1.04 ppmw, not 0.9: the
    # book's ln form leaves out the solute carried by the air.
    # (The 8th ed. prints 0.00151 ppmw for this example, from an expression
    # that is not Eq. 14-28; the 9th ed. replaced it.)
    s = kremser.stripping_factor(23.7, 1.0, 417.0)
    assert s == pytest.approx(17.6, abs=0.05)
    assert 38.0 * (1.0 - kremser.transfer_units_fraction(s, 3.75)) == pytest.approx(1.045, abs=0.001)
    result = AbsorptionEngine().fit(operation="stripper", m=417.0, liquid=23.7, gas=1.0, x_in=5e-6,
                                    packed_height=Length(3.0, "m"), htu=Length(0.8, "m")).run()
    assert result["transfer_units"] == pytest.approx(3.75)
    assert result["x_out"] / 5e-6 == pytest.approx(1.045 / 38.0, rel=1e-3)


# ----------------------------------------------------------------------
# Independent check: stage-by-stage balance against the closed form
# ----------------------------------------------------------------------
FACTORS = (0.3, 0.9, 1 - 1e-6, 1 - 1e-9, 1.0, 1 + 1e-9, 1 + 1e-6, 1.4, 5.0, 50.0)
STAGES = (1, 2, 3, 5, 12, 30)


@pytest.mark.parametrize("a", FACTORS)
@pytest.mark.parametrize("n", STAGES)
def test_absorber_closed_form_matches_the_stage_by_stage_balance(a, n):
    m, gas = 0.8, 100.0
    liquid = a * m * gas
    for x_in, y_in in ((0.0, 0.02), (0.001, 0.02)):   # solute-free solvent, and a solvent that brings solute
        y_ref, x_ref = stage_by_stage(n, liquid, gas, m, x_in, y_in)
        fraction = kremser.kremser_fraction(a, n)
        y_out = y_in - fraction * (y_in - m * x_in)
        x_out = x_in + gas * (y_in - y_out) / liquid
        assert abs(y_out - y_ref) <= 1e-10 * y_in
        assert abs(x_out - x_ref) <= 1e-10 * y_in


@pytest.mark.parametrize("s", FACTORS)
@pytest.mark.parametrize("n", STAGES)
def test_stripper_closed_form_matches_the_stage_by_stage_balance(s, n):
    m, gas = 0.8, 100.0
    liquid = m * gas / s
    for x_in, y_in in ((0.01, 0.0), (0.01, 0.002)):   # solute-free gas, and a gas that brings solute
        y_ref, x_ref = stage_by_stage(n, liquid, gas, m, x_in, y_in)
        fraction = kremser.kremser_fraction(s, n)
        x_out = x_in - fraction * (x_in - y_in / m)
        y_out = y_in + liquid * (x_in - x_out) / gas
        assert abs(x_out - x_ref) <= 1e-10 * x_in
        assert abs(y_out - y_ref) <= 1e-10 * x_in


@pytest.mark.parametrize("operation, x_in, y_in", [("absorber", 0.0005, 0.02), ("stripper", 0.01, 0.001)])
@pytest.mark.parametrize("ratio", (0.4, 1.0, 1.7))
def test_engine_rating_matches_the_stage_by_stage_balance(operation, x_in, y_in, ratio):
    m, gas, n = 1.5, 40.0, 7
    liquid = ratio * m * gas          # A = ratio, S = 1 / ratio
    result = AbsorptionEngine().fit(operation=operation, m=m, gas=MolarFlowRate(gas, "mol/s"),
                                    liquid=MolarFlowRate(liquid, "mol/s"), x_in=x_in, y_in=y_in, stages=n).run()
    y_ref, x_ref = stage_by_stage(n, liquid, gas, m, x_in, y_in)
    assert result["y_out"] == pytest.approx(y_ref, rel=1e-10)
    assert result["x_out"] == pytest.approx(x_ref, rel=1e-10)
    assert result["absorption_factor"] == pytest.approx(ratio)
    assert result["stripping_factor"] == pytest.approx(1 / ratio)


# ----------------------------------------------------------------------
# A = 1 and the neighbourhood of 1
# ----------------------------------------------------------------------
def test_factor_of_exactly_one_is_handled_analytically():
    for n in (1, 4, 10.5):
        assert kremser.kremser_fraction(1.0, n) == n / (n + 1)                 # Perry Eq. (14-32)
    assert kremser.kremser_stages(1.0, 0.9) == pytest.approx(9.0, rel=1e-14)   # 0.9 = N / (N + 1)
    assert kremser.transfer_units(1.0, 0.9) == pytest.approx(9.0, rel=1e-14)
    assert kremser.transfer_units_fraction(1.0, 9.0) == pytest.approx(0.9, rel=1e-14)
    assert kremser.transfer_units_per_stage(1.0) == 1.0


@pytest.mark.parametrize("delta", (1e-3, 1e-6, 1e-9, 1e-12, 1e-15))
def test_no_loss_of_accuracy_close_to_a_factor_of_one(delta):
    # First-order expansions about F = 1 (d = F - 1):
    #   fraction(N)  = N/(N+1) [1 + d/2 + ...]          (derivative of the closed form at F = 1)
    #   stages(E)    = q [1 - d (q + 1)/2 + ...],  q = E / (1 - E)
    n, e = 6.0, 0.9
    q = e / (1 - e)
    for d in (delta, -delta):
        f = 1.0 + d
        assert kremser.kremser_fraction(f, n) == pytest.approx(n / (n + 1) * (1 + d / 2), abs=10 * d * d + 1e-15)
        assert kremser.kremser_stages(f, e) == pytest.approx(q * (1 - d * (q + 1) / 2), abs=2000 * d * d + 1e-13)
        # Round trips keep their digits.
        assert kremser.kremser_stages(f, kremser.kremser_fraction(f, n)) == pytest.approx(n, rel=1e-12)
        assert kremser.transfer_units_fraction(f, kremser.transfer_units(f, e)) == pytest.approx(e, rel=1e-13)


# ----------------------------------------------------------------------
# Inverses and identities
# ----------------------------------------------------------------------
@pytest.mark.parametrize("f", (0.2, 0.8, 1.0, 1.25, 3.0, 40.0))
def test_stages_and_fraction_are_inverses(f):
    for n in (0.5, 1, 3, 8.3, 25):
        fraction = kremser.kremser_fraction(f, n)
        if min(f, 1.0) - fraction < 1e-6:
            continue    # at the limit a double no longer holds the distance to it, so N is not recoverable
        assert kremser.kremser_stages(f, fraction) == pytest.approx(n, rel=1e-9)
        assert kremser.kremser_factor(fraction, n) == pytest.approx(f, rel=1e-9)


@pytest.mark.parametrize("f", (0.5, 1.0, 1.4, 6.0, math.inf))
def test_transfer_units_and_fraction_are_inverses(f):
    for units in (0.3, 1.0, 4.0, 12.0):
        fraction = kremser.transfer_units_fraction(f, units)
        if min(f, 1.0) - fraction < 1e-6:
            continue
        assert kremser.transfer_units(f, fraction) == pytest.approx(units, rel=1e-9)


def test_colburn_equation_as_printed():
    # Perry Eq. (14-23) written out with u = m G / L, for one case.
    u, y1, y2, mx2 = 0.7, 0.03, 0.0006, 0.0001
    printed = 1 / (1 - u) * math.log((1 - u) * (y1 - mx2) / (y2 - mx2) + u)
    fraction = (y1 - y2) / (y1 - mx2)
    assert kremser.transfer_units(1 / u, fraction) == pytest.approx(printed, rel=1e-12)
    # Perry Eq. (14-33) the same way, with A = 1 / u.
    a = 1 / u
    printed = math.log((1 - 1 / a) * (y1 - mx2) / (y2 - mx2) + 1 / a) / math.log(a)
    assert kremser.kremser_stages(a, fraction) == pytest.approx(printed, rel=1e-12)
    # And Eq. (14-31).
    n = 5
    assert kremser.kremser_fraction(a, n) == pytest.approx((a ** (n + 1) - a) / (a ** (n + 1) - 1), rel=1e-12)


def test_stripping_equations_as_printed():
    # Perry Eqs. (14-39), (14-40) and (14-28), with a stripping gas that brings some solute.
    m, liquid, gas, x2, y1, x1 = 12.0, 30.0, 4.0, 0.004, 0.0024, 0.0005
    a, s = liquid / (m * gas), m * gas / liquid
    x1_eq = y1 / m
    fraction = (x2 - x1) / (x2 - x1_eq)
    printed = math.log((1 - a) * (x2 - x1_eq) / (x1 - x1_eq) + a) / math.log(s)                # (14-40)
    assert kremser.kremser_stages(s, fraction) == pytest.approx(printed, rel=1e-12)
    n = 4
    assert kremser.kremser_fraction(s, n) == pytest.approx((s ** (n + 1) - s) / (s ** (n + 1) - 1), rel=1e-12)   # (14-39)
    printed = 1 / (1 - a) * math.log((1 - a) * (x2 - y1 / m) / (x1 - y1 / m) + a)              # (14-28)
    assert kremser.transfer_units(s, fraction) == pytest.approx(printed, rel=1e-12)
    # The engine takes the same column in its own words and returns the same numbers.
    result = AbsorptionEngine().fit(operation="stripper", m=m, liquid=liquid, gas=gas, x_in=x2, y_in=y1, x_out=x1).run()
    assert result["stages"] == pytest.approx(kremser.kremser_stages(s, fraction), rel=1e-12)
    assert result["transfer_units"] == pytest.approx(printed, rel=1e-12)
    assert result["kremser_fraction"] == pytest.approx(fraction, rel=1e-12)
    assert result["y_out"] == pytest.approx(y1 + liquid * (x2 - x1) / gas, rel=1e-12)


def test_transfer_units_equal_the_log_mean_driving_force_form():
    # Perry, p. 14-12: Eq. (14-23) is "equivalent to the use of a logarithmic
    # mean of terminal driving forces": N_OG = (y_in - y_out) / (y - y*)_lm.
    m, gas, liquid, y_in, x_in, y_out = 1.1, 50.0, 90.0, 0.04, 0.002, 0.004
    x_out = x_in + gas * (y_in - y_out) / liquid
    bottom, top = y_in - m * x_out, y_out - m * x_in
    log_mean = (bottom - top) / math.log(bottom / top)
    a = kremser.absorption_factor(liquid, gas, m)
    fraction = (y_in - y_out) / (y_in - m * x_in)
    assert kremser.transfer_units(a, fraction) == pytest.approx((y_in - y_out) / log_mean, rel=1e-12)
    # And the integral of dy / (y - y*) along the operating line, by the trapezoid rule.
    y = np.linspace(y_out, y_in, 200001)
    y_star = m * (x_in + gas * (y - y_out) / liquid)
    g = 1.0 / (y - y_star)
    integral = float(np.sum(0.5 * (g[1:] + g[:-1]) * np.diff(y)))
    assert kremser.transfer_units(a, fraction) == pytest.approx(integral, rel=1e-8)


def test_transfer_units_per_stage_and_hetp():
    # Perry Eq. (14-34): N_OG / N = ln(A) / (1 - 1/A); Eq. (14-35): H_OG N_OG = HETP N.
    for a in (0.6, 1.4, 4.0):
        fraction = 0.5
        ratio = kremser.transfer_units(a, fraction) / kremser.kremser_stages(a, fraction)
        assert ratio == pytest.approx(math.log(a) / (1 - 1 / a), rel=1e-12)
        assert kremser.transfer_units_per_stage(a) == pytest.approx(ratio, rel=1e-12)
        # Eq. (14-29): HETP = H_OG ln(m G / L) / (m G / L - 1).
        u = 1 / a
        assert kremser.transfer_units_per_stage(a) == pytest.approx(math.log(u) / (u - 1), rel=1e-12)


def test_edmister_effective_factors():
    # Perry Eqs. (14-37), (14-42): bottom times (top + 1) for absorption,
    # top times (bottom + 1) for stripping.
    assert kremser.effective_absorption_factor(1.973, 0.8534) == pytest.approx(
        math.sqrt(1.973 * 1.8534 + 0.25) - 0.5, rel=1e-12)
    assert kremser.effective_stripping_factor(2.0, 1.5) == pytest.approx(math.sqrt(1.5 * 3.0 + 0.25) - 0.5, rel=1e-12)
    # A constant factor is its own effective factor.
    for f in (0.3, 1.0, 2.7):
        assert kremser.effective_absorption_factor(f, f) == pytest.approx(f, rel=1e-12)
        assert kremser.effective_stripping_factor(f, f) == pytest.approx(f, rel=1e-12)


# ----------------------------------------------------------------------
# Limits and monotonic behaviour
# ----------------------------------------------------------------------
def test_infinite_stages_give_the_equilibrium_limited_recovery():
    # Factor below 1: the solvent saturates and the fraction tends to the factor (Perry Eq. 14-56).
    for f in (0.2, 0.75, 0.999):
        assert kremser.kremser_fraction(f, 1e5) == pytest.approx(f, rel=1e-12)
        assert kremser.limiting_fraction(f) == f
    # Factor of 1 or above: the gas leaves in equilibrium with the entering solvent.
    for f in (1.0, 1.01, 3.0):
        assert kremser.kremser_fraction(f, 1e7) == pytest.approx(1.0, abs=2e-7)
        assert kremser.limiting_fraction(f) == 1.0
    assert kremser.transfer_units_fraction(0.6, 1e4) == pytest.approx(0.6, rel=1e-12)
    assert kremser.transfer_units_fraction(2.0, 1e4) == 1.0


def test_infinite_factor_gives_full_recovery():
    for n in (1, 3, 10):
        previous = 0.0
        for f in (10.0, 1e3, 1e6, 1e12, 1e200, 1e300):
            fraction = kremser.kremser_fraction(f, n)
            assert previous <= fraction <= 1.0
            previous = fraction
        assert previous == pytest.approx(1.0, abs=1e-15)
        assert kremser.kremser_fraction(math.inf, n) == 1.0
    # One stage: fraction = F / (F + 1).
    assert kremser.kremser_fraction(1e6, 1) == pytest.approx(1e6 / (1e6 + 1), rel=1e-12)


def test_fraction_rises_with_the_stages_and_with_the_factor():
    factors = (0.1, 0.5, 0.9, 1.0, 1.1, 2.0, 10.0)
    stages = (0, 0.5, 1, 2, 5, 10, 40)
    for f in factors:
        values = [kremser.kremser_fraction(f, n) for n in stages]
        assert values[0] == 0.0
        assert all(b > a for a, b in zip(values, values[1:]))
    for n in stages[1:]:
        values = [kremser.kremser_fraction(f, n) for f in factors]
        assert all(b > a for a, b in zip(values, values[1:]))
    # More transfer units, more removed; and stages needed fall as the factor rises.
    assert kremser.transfer_units_fraction(1.4, 5) > kremser.transfer_units_fraction(1.4, 4)
    needed = [kremser.kremser_stages(f, 0.95) for f in (1.0, 1.2, 1.5, 3.0, 20.0)]
    assert all(b < a for a, b in zip(needed, needed[1:]))


def test_minimum_rates_put_the_leaving_stream_at_equilibrium():
    # Absorber: at (L/G)_min the liquid leaves in equilibrium with the entering gas.
    m, y_in, x_in, y_out = 1.3, 0.05, 0.004, 0.006
    fraction = (y_in - y_out) / (y_in - m * x_in)
    l_over_g = kremser.minimum_liquid_to_gas(m, fraction)
    assert x_in + (y_in - y_out) / l_over_g == pytest.approx(y_in / m, rel=1e-12)
    # It is the rate at which the absorption factor equals the fraction, where the stages go to infinity.
    assert kremser.absorption_factor(l_over_g, 1.0, m) == pytest.approx(fraction, rel=1e-12)
    with pytest.raises(ValueError, match="infinite stages"):
        kremser.kremser_stages(fraction, fraction)
    assert kremser.kremser_stages(1.0001 * fraction, fraction) > 20
    # Ludwig, vol. 2, p. 109: (L0 / V)min = K Ea with a solute-free oil.
    assert kremser.minimum_liquid_to_gas(0.5, 0.6) == pytest.approx(0.3)

    # Stripper: at (G/L)_min the gas leaves in equilibrium with the entering liquid.
    m, x_in, y_in, x_out = 20.0, 0.002, 0.0004, 0.0001
    fraction = (x_in - x_out) / (x_in - y_in / m)
    g_over_l = kremser.minimum_gas_to_liquid(m, fraction)
    assert y_in + (x_in - x_out) / g_over_l == pytest.approx(m * x_in, rel=1e-12)
    assert kremser.stripping_factor(1.0, g_over_l, m) == pytest.approx(fraction, rel=1e-12)


def test_plain_functions_reject_bad_input():
    with pytest.raises(ValueError):
        kremser.kremser_fraction(0.0, 3)
    with pytest.raises(ValueError):
        kremser.kremser_fraction(-1.0, 3)
    with pytest.raises(ValueError):
        kremser.kremser_fraction(1.2, -1)
    with pytest.raises(ValueError):
        kremser.kremser_stages(1.2, 1.0)            # complete removal: infinite stages
    with pytest.raises(ValueError, match="infinite stages"):
        kremser.kremser_stages(0.7, 0.8)            # beyond the limit of a factor below 1
    with pytest.raises(ValueError, match="infinite stages"):
        kremser.transfer_units(0.7, 0.7)
    with pytest.raises(ValueError):
        kremser.kremser_stages(math.inf, 0.5)
    with pytest.raises(ValueError):
        kremser.kremser_factor(0.5, 0)
    with pytest.raises(ValueError):
        kremser.absorption_factor(10.0, 0.0, 1.0)
    with pytest.raises(ValueError):
        kremser.minimum_liquid_to_gas(-1.0, 0.5)
    assert kremser.kremser_stages(1.2, 0.0) == 0.0
    assert kremser.transfer_units(1.2, 0.0) == 0.0


# ----------------------------------------------------------------------
# Mole-fraction and mole-ratio bases
# ----------------------------------------------------------------------
def _both_bases(y_in, **spec):
    out = {}
    for basis in ("mole_fraction", "mole_ratio"):
        out[basis] = AbsorptionEngine().fit(m=1.2, gas=MolarFlowRate(100, "kmol/h"), liquid=MolarFlowRate(180, "kmol/h"),
                                            y_in=y_in, basis=basis, **spec).run()
    return out["mole_fraction"], out["mole_ratio"]


def test_the_two_bases_agree_in_the_dilute_limit_and_part_as_the_gas_gets_richer():
    # Same column (m = 1.2, L/G = 1.8, 99 % recovery), richer and richer feed gas.
    # Difference in the stages: 0.02 % at 100 ppm, 1.9 % at 1 mole %, 8.9 % at 5 %, 29 % at 20 %.
    differences = []
    for y_in in (1e-6, 1e-4, 0.01, 0.05, 0.20):
        fraction_basis, ratio_basis = _both_bases(y_in, recovery=0.99)
        differences.append(abs(ratio_basis["stages"] / fraction_basis["stages"] - 1.0))
        # The mole-fraction result does not depend on the concentration at all.
        assert fraction_basis["stages"] == pytest.approx(8.697075, rel=1e-6)
    assert differences[0] < 1e-5
    assert differences[1] == pytest.approx(0.00019, abs=0.00002)
    assert differences[2] == pytest.approx(0.019, abs=0.001)
    assert differences[3] == pytest.approx(0.089, abs=0.001)
    assert differences[4] == pytest.approx(0.295, abs=0.001)
    assert differences == sorted(differences)


def test_factor_at_both_ends_of_a_dilute_column_and_the_warning_for_a_rich_one():
    dilute, _ = _both_bases(0.01, recovery=0.99)
    # A = 180 / (1.2 x 100) = 1.5. Top: the gas has lost 0.99 kmol/h; bottom: the liquid has gained it.
    assert dilute["absorption_factor"] == pytest.approx(1.5)
    assert dilute["factor_top"] == pytest.approx(180 / (1.2 * 99.01), rel=1e-12)
    assert dilute["factor_bottom"] == pytest.approx(180.99 / (1.2 * 100), rel=1e-12)
    assert abs(dilute["factor_top"] / 1.5 - 1) < 0.011 and abs(dilute["factor_bottom"] / 1.5 - 1) < 0.011
    assert dilute["warnings"] == []
    rich, _ = _both_bases(0.20, recovery=0.99)
    assert any("changes by 13.7 %" in w for w in rich["warnings"])


def test_mole_ratio_basis_closes_the_solute_balance_exactly():
    _, result = _both_bases(0.20, recovery=0.99)
    gas_in, gas_out = result["gas_in"].value, result["gas_out"].value
    liquid_in, liquid_out = result["liquid_in"].value, result["liquid_out"].value
    lost = gas_in * result["y_in"] - gas_out * result["y_out"]
    gained = liquid_out * result["x_out"] - liquid_in * result["x_in"]
    assert lost == pytest.approx(gained, rel=1e-12)
    assert lost == pytest.approx(result["solute_transferred"].value, rel=1e-12)
    assert lost == pytest.approx(0.99 * 0.20 * gas_in, rel=1e-12)     # recovery is of the solute moles
    assert gas_in - gas_out == pytest.approx(liquid_out - liquid_in, rel=1e-12)
    # Inert gas and solute-free liquid are conserved.
    assert gas_out * (1 - result["y_out"]) == pytest.approx(gas_in * 0.80, rel=1e-12)
    assert liquid_out * (1 - result["x_out"]) == pytest.approx(liquid_in, rel=1e-12)


def test_both_bases_against_stages_solved_without_the_dilute_assumption():
    # Six stages, m = 1.2, L/G = 1.8. Reference: exact_stage_by_stage (total
    # flows change, y = m x on every stage).
    for y_in, tolerance_fraction, tolerance_ratio in ((1e-4, 5e-4, 5e-5), (0.01, 0.04, 0.003)):
        y_ref, _ = exact_stage_by_stage(6, 180.0, 100.0, 1.2, 0.0, y_in)
        fraction_basis, ratio_basis = _both_bases(y_in, stages=6)
        assert fraction_basis["y_out"] == pytest.approx(y_ref, rel=tolerance_fraction)
        assert ratio_basis["y_out"] == pytest.approx(y_ref, rel=tolerance_ratio)
    # At 1 mole % the mole-fraction basis leaves 3.3 % more solute in the gas
    # than the exact stages, the mole-ratio basis 0.2 % less.
    y_ref, _ = exact_stage_by_stage(6, 180.0, 100.0, 1.2, 0.0, 0.01)
    fraction_basis, ratio_basis = _both_bases(0.01, stages=6)
    assert fraction_basis["y_out"] / y_ref == pytest.approx(1.033, abs=0.001)
    assert ratio_basis["y_out"] / y_ref == pytest.approx(0.998, abs=0.001)


def test_a_stripper_with_a_steep_equilibrium_line_is_dilute_only_when_m_x_is_small():
    # m = 33, S = 1.4, eight stages. The liquid is dilute in every case, but the
    # gas leaves at about m x_in / S, so the feed of Perry's Example 4
    # (0.573 mole %) loads it to 13 mole %: both bases then leave 34 to 38 %
    # too much solute in the liquid against the exact stages.
    m, liquid = 33.0, 100.0
    gas = 1.4 * liquid / m
    errors = {}
    for x_in in (1e-5, 0.00573):
        _, x_ref = exact_stage_by_stage(8, liquid, gas, m, x_in, 0.0)
        for basis in ("mole_fraction", "mole_ratio"):
            result = AbsorptionEngine().fit(operation="stripper", m=m, gas=gas, liquid=liquid, x_in=x_in,
                                            stages=8, basis=basis).run()
            errors[(x_in, basis)] = result["x_out"] / x_ref - 1.0
            assert bool(result["warnings"]) == (x_in > 1e-4)
    assert abs(errors[(1e-5, "mole_fraction")]) < 1e-3 and abs(errors[(1e-5, "mole_ratio")]) < 1e-3
    assert errors[(0.00573, "mole_fraction")] == pytest.approx(0.38, abs=0.01)
    assert errors[(0.00573, "mole_ratio")] == pytest.approx(0.34, abs=0.01)


# ----------------------------------------------------------------------
# AbsorptionEngine: interface
# ----------------------------------------------------------------------
ABSORBER = dict(m=1.2, gas=MolarFlowRate(100, "kmol/h"), y_in=0.02)


def test_fit_returns_the_engine_and_run_returns_results():
    model = AbsorptionEngine()
    assert model.fit(recovery=0.99, rate_factor=1.5, **ABSORBER) is model
    assert model.summary() is None
    with pytest.raises(RuntimeError):
        model.results()
    results = model.run()
    assert isinstance(results, AbsorptionResults)
    assert model.results() is results
    assert model.summary() == results.summary()
    assert results.get("no such key", 5) == 5


def test_run_before_fit_is_refused():
    with pytest.raises(RuntimeError):
        AbsorptionEngine().run()


def test_an_unnamed_engine_is_named_after_its_operation():
    assert AbsorptionEngine().fit(recovery=0.99, rate_factor=1.5, **ABSORBER).run()["name"] == "Absorber"
    model = AbsorptionEngine().fit(operation="stripper", m=20.0, x_in=0.001, recovery=0.9, stripping_factor=1.4)
    assert model.run()["name"] == "Stripper"
    assert model.fit(recovery=0.99, rate_factor=1.5, **ABSORBER).run()["name"] == "Absorber"


def test_constructor_kwargs_go_to_fit_and_name_is_kept():
    model = AbsorptionEngine(name="T-201", recovery=0.99, rate_factor=1.5, **ABSORBER)
    assert model.run()["name"] == "T-201"
    model.fit(name="T-202", recovery=0.99, rate_factor=1.5, **ABSORBER)
    assert model.run()["name"] == "T-202"


def test_refit_clears_the_previous_results():
    model = AbsorptionEngine().fit(recovery=0.99, rate_factor=1.5, **ABSORBER)
    first = model.run()["stages"]
    model.fit(recovery=0.99, rate_factor=2.0, **ABSORBER)
    assert model.summary() is None
    with pytest.raises(RuntimeError):
        model.results()
    assert model.run()["stages"] < first


def test_absorber_design_by_recovery_and_rate_factor():
    result = AbsorptionEngine(name="T-201").fit(recovery=0.99, rate_factor=1.5, **ABSORBER).run()
    # Minimum L/G = m x recovery = 1.2 x 0.99 = 1.188; operating at 1.5 times: A = 1.5 x 0.99 = 1.485.
    assert result["minimum_liquid_to_gas"] == pytest.approx(1.188)
    assert result["liquid_to_gas"] == pytest.approx(1.782)
    assert result["rate_over_minimum"] == pytest.approx(1.5)
    assert result["absorption_factor"] == pytest.approx(1.485)
    assert result["stripping_factor"] == pytest.approx(1 / 1.485)
    # Eq. (14-33) by hand: ln[(1 - 1/1.485)(100) + 1/1.485] / ln(1.485) = ln(33.333) / 0.39541 = 8.868.
    assert result["stages"] == pytest.approx(8.868, abs=0.001)
    # Eq. (14-23) by hand: ln(33.333) / (1 - 1/1.485) = 3.50656 / 0.32660 = 10.737.
    assert result["transfer_units"] == pytest.approx(10.737, abs=0.001)
    assert result["transfer_units_symbol"] == "N_OG"
    assert result["y_out"] == pytest.approx(0.0002)
    assert result["x_out"] == pytest.approx(0.02 * 0.99 / 1.782)        # solute balance
    assert result["recovery"] == pytest.approx(0.99)
    assert result["maximum_recovery"] == 1.0
    # Unit objects out.
    assert isinstance(result["liquid_in"], MolarFlowRate)
    assert result["liquid_in"].to("kmol/h").original_value == pytest.approx(178.2)
    assert result["minimum_liquid"].to("kmol/h").original_value == pytest.approx(118.8)
    assert result["solute_transferred"].to("kmol/h").original_value == pytest.approx(1.98)
    assert result["gas_in"].to("kmol/h").original_value == pytest.approx(100.0)


def test_the_same_absorber_specified_in_other_ways():
    base = AbsorptionEngine().fit(recovery=0.99, rate_factor=1.5, **ABSORBER).run()
    liquid = base["liquid_in"]
    variants = [
        dict(liquid=liquid, recovery=0.99),
        dict(liquid=liquid, y_out=0.0002),
        dict(absorption_factor=1.485, recovery=0.99),
        dict(stripping_factor=1 / 1.485, y_out=0.0002),
        dict(liquid=liquid, stages=base["stages"]),
        dict(liquid=liquid, transfer_units=base["transfer_units"]),
        dict(absorption_factor=1.485, packed_height=Length(0.6 * base["transfer_units"], "m"), htu=Length(0.6, "m")),
    ]
    for spec in variants:
        result = AbsorptionEngine().fit(**spec, **ABSORBER).run()
        for key in ("stages", "transfer_units", "y_out", "x_out", "recovery", "absorption_factor", "rate_over_minimum"):
            assert result[key] == pytest.approx(base[key], rel=1e-9), (spec, key)
        assert result["liquid_in"].value == pytest.approx(liquid.value, rel=1e-9)


def test_plain_numbers_are_si_and_flows_are_optional():
    with_units = AbsorptionEngine().fit(m=1.2, gas=MolarFlowRate(100, "kmol/h"), liquid=MolarFlowRate(180, "kmol/h"),
                                        y_in=0.02, recovery=0.95).run()
    plain = AbsorptionEngine().fit(m=1.2, gas=100e3 / 3600, liquid=180e3 / 3600, y_in=0.02, recovery=0.95).run()
    assert plain["stages"] == pytest.approx(with_units["stages"], rel=1e-12)
    assert plain["gas_in"].value == pytest.approx(with_units["gas_in"].value, rel=1e-12)
    # Without any flow the ratios and compositions are still there, the absolute rates are not.
    no_flow = AbsorptionEngine().fit(m=1.2, y_in=0.02, recovery=0.95, absorption_factor=1.5).run()
    assert no_flow["stages"] == pytest.approx(with_units["stages"], rel=1e-12)
    assert no_flow["x_out"] == pytest.approx(with_units["x_out"], rel=1e-12)
    assert no_flow["liquid_to_gas"] == pytest.approx(1.8)
    assert "gas_in" not in no_flow.data and "minimum_liquid" not in no_flow.data
    assert "L / G" in no_flow.summary()


def test_packed_height_and_actual_trays():
    result = AbsorptionEngine().fit(recovery=0.99, rate_factor=1.5, htu=Length(60, "cm"), tray_efficiency=0.4,
                                    **ABSORBER).run()
    assert isinstance(result["packed_height"], Length)
    # Perry Eq. (14-35): h_T = H_OG N_OG = HETP N.
    assert result["packed_height"].value == pytest.approx(0.6 * result["transfer_units"], rel=1e-12)
    assert result["packed_height"].value == pytest.approx(result["hetp"].value * result["stages"], rel=1e-12)
    assert result["htu"].value == pytest.approx(0.6)
    assert result["actual_trays"] == math.ceil(result["stages"] / 0.4)
    assert "Packed height" in result.summary() and "Actual trays" in result.summary()


def test_solvent_that_brings_solute_limits_the_recovery():
    # The gas cannot leave below m x_in = 1.2 x 0.001 = 0.0012: at most 94 % of 0.02 is absorbed.
    result = AbsorptionEngine().fit(x_in=0.001, liquid=MolarFlowRate(180, "kmol/h"), recovery=0.90, **ABSORBER).run()
    assert result["maximum_recovery"] == pytest.approx(1 - 0.0012 / 0.02)
    assert result["kremser_fraction"] == pytest.approx(0.90 * 0.02 / (0.02 - 0.0012))
    assert result["y_out"] == pytest.approx(0.002)
    y_ref, x_ref = stage_by_stage(40, 180.0, 100.0, 1.2, 0.001, 0.02)
    assert y_ref == pytest.approx(0.0012, rel=1e-6)      # forty stages reach the limit
    # More stages than without solute in the solvent.
    clean = AbsorptionEngine().fit(liquid=MolarFlowRate(180, "kmol/h"), recovery=0.90, **ABSORBER).run()
    assert result["stages"] > clean["stages"]
    with pytest.raises(ValueError, match="equilibrium with the entering liquid"):
        AbsorptionEngine().fit(x_in=0.001, liquid=MolarFlowRate(180, "kmol/h"), y_out=0.0012, **ABSORBER).run()
    with pytest.raises(ValueError, match="equilibrium with the entering liquid"):
        AbsorptionEngine().fit(x_in=0.001, liquid=MolarFlowRate(180, "kmol/h"), recovery=0.95, **ABSORBER).run()


def test_absorption_factor_below_one_caps_the_recovery():
    # A = 60 / (1.2 x 100) = 0.5: no column recovers more than 50 %.
    low = dict(m=1.2, gas=MolarFlowRate(100, "kmol/h"), liquid=MolarFlowRate(60, "kmol/h"), y_in=0.02)
    result = AbsorptionEngine().fit(stages=50, **low).run()
    assert result["recovery"] == pytest.approx(0.5, rel=1e-9)
    assert result["maximum_recovery"] == pytest.approx(0.5)
    assert result["x_out"] == pytest.approx(0.02 / 1.2, rel=1e-9)     # the liquid leaves saturated
    assert any("below 1" in w for w in result["warnings"])
    with pytest.raises(ValueError, match="infinite stages"):
        AbsorptionEngine().fit(recovery=0.6, **low).run()
    # A column tall enough to sit on the limit to the last digit is still rated.
    tall = AbsorptionEngine().fit(stages=5000, **low).run()
    assert tall["recovery"] == 0.5 and tall["transfer_units"] == math.inf
    tall = AbsorptionEngine().fit(transfer_units=5000, **low).run()
    assert tall["recovery"] == 0.5 and tall["stages"] == math.inf
    tall = AbsorptionEngine().fit(stages=5000, liquid=MolarFlowRate(360, "kmol/h"), **ABSORBER).run()
    assert tall["y_out"] == 0.0 and tall["recovery"] == 1.0 and tall["transfer_units"] == math.inf
    assert "Theoretical stages  : 5000.00" in tall.summary()
    # Below the cap it is an ordinary design.
    assert AbsorptionEngine().fit(recovery=0.4, **low).run()["stages"] == pytest.approx(
        kremser.kremser_stages(0.5, 0.4), rel=1e-12)


def test_stripper_design_and_rating():
    # Liquid 100 kmol/h with 0.1 mole % solute, m = 20, 98 % stripped, gas at 1.4 times the minimum.
    spec = dict(operation="stripper", m=20.0, liquid=MolarFlowRate(100, "kmol/h"), x_in=0.001)
    result = AbsorptionEngine(name="T-301").fit(recovery=0.98, rate_factor=1.4, **spec).run()
    # Minimum G/L = recovery / m = 0.049; S = 1.4 x 0.98 = 1.372.
    assert result["minimum_gas_to_liquid"] == pytest.approx(0.049)
    assert result["stripping_factor"] == pytest.approx(1.372)
    assert result["minimum_gas"].to("kmol/h").original_value == pytest.approx(4.9)
    assert result["gas_in"].to("kmol/h").original_value == pytest.approx(6.86)
    assert result["x_out"] == pytest.approx(2e-5)
    assert result["y_out"] == pytest.approx(0.001 * 0.98 * 100 / 6.86)
    assert result["transfer_units_symbol"] == "N_OL"
    # Eq. (14-40) by hand: ln[(1 - 1/1.372)(50) + 1/1.372] / ln(1.372) = ln(14.2857) / 0.31627 = 8.408.
    assert result["stages"] == pytest.approx(8.408, abs=0.001)
    rated = AbsorptionEngine().fit(gas=result["gas_in"], stages=result["stages"], **spec).run()
    assert rated["x_out"] == pytest.approx(2e-5, rel=1e-9)
    by_outlet = AbsorptionEngine().fit(gas=result["gas_in"], x_out=2e-5, **spec).run()
    assert by_outlet["stages"] == pytest.approx(result["stages"], rel=1e-9)
    text = result.summary()
    assert text.splitlines()[1] == "STRIPPER: T-301"
    assert "Stripping factor    : S = m G / L = 1.3720" in text
    assert "Minimum gas" in text


def test_summary_lists_the_design():
    text = AbsorptionEngine(name="T-201").fit(recovery=0.99, rate_factor=1.5, **ABSORBER).run().summary()
    assert text.splitlines()[1] == "ABSORBER: T-201"
    for line in (
        "Equilibrium         : y = 1.2 x",
        "Recovery            : 99.00 % of the solute in the entering gas (absorbed)",
        "Minimum liquid      : 118.800 kmol/h (infinite stages)",
        "Absorption factor   : A = L / (m G) = 1.4850",
        "Theoretical stages  : 8.87",
        "Transfer units      : N_OG = 10.74 (1.211 per theoretical stage)",
        "- The entering liquid is solute-free (x_in = 0).",
    ):
        assert line in text, line
    assert "Warnings" not in text


@pytest.mark.parametrize("bad, error", [
    (dict(operation="extractor", recovery=0.9, rate_factor=1.5), ValueError),
    (dict(basis="mass", recovery=0.9, rate_factor=1.5), ValueError),
    (dict(recovery=0.9), ValueError),                                           # no liquid rate
    (dict(rate_factor=1.5), ValueError),                                        # no separation spec
    (dict(recovery=0.9, stages=5, rate_factor=1.5), ValueError),                # two separation specs
    (dict(x_out=0.001, rate_factor=1.5), ValueError),                           # x_out is the stripper's spec
    (dict(recovery=0.9, rate_factor=1.0), ValueError),                          # the minimum itself
    (dict(stages=5, rate_factor=1.5), ValueError),                              # minimum undefined in rating
    (dict(recovery=0.9, absorption_factor=1.5, stripping_factor=0.6), ValueError),
    (dict(recovery=0.9, absorption_factor=1.5, liquid=MolarFlowRate(5, "mol/s")), ValueError),
    (dict(recovery=0.9, absorption_factor=-1.0), ValueError),
    (dict(packed_height=3.0, absorption_factor=1.5), ValueError),               # no htu
    (dict(recovery=0.9, rate_factor=1.5, tray_efficiency=1.2), ValueError),
    (dict(recovery=0.9, rate_factor=1.5, htu=0.0), ValueError),
    (dict(recovery=0.9, rate_factor=1.5, reflux=3), ValueError),                # unknown input
    (dict(recovery=0.9, liquid="180 kmol/h"), TypeError),
    (dict(recovery=0.9, liquid=MassFlowRate(3, "kg/s")), TypeError),            # a mass flow is not taken as mol/s
    (dict(recovery=0.9, rate_factor=1.5, htu=MolarFlowRate(1, "mol/s")), TypeError),
    (dict(recovery=0.9, liquid=MolarFlowRate(0, "mol/s")), ValueError),
])
def test_fit_rejects_bad_specs(bad, error):
    with pytest.raises(error):
        AbsorptionEngine().fit(**{**ABSORBER, **bad})


def test_fit_rejects_bad_compositions_and_slope():
    with pytest.raises(ValueError, match="y_in"):
        AbsorptionEngine().fit(m=1.2, gas=1.0, recovery=0.9, rate_factor=1.5)
    with pytest.raises(ValueError, match="x_in"):
        AbsorptionEngine().fit(operation="stripper", m=1.2, liquid=1.0, recovery=0.9, rate_factor=1.5)
    with pytest.raises(ValueError):
        AbsorptionEngine().fit(m=1.2, gas=1.0, y_in=1.0, recovery=0.9, rate_factor=1.5)
    with pytest.raises(ValueError):
        AbsorptionEngine().fit(m=0.0, gas=1.0, y_in=0.01, recovery=0.9, rate_factor=1.5)
    with pytest.raises(ValueError, match="y_out"):
        AbsorptionEngine().fit(operation="stripper", m=1.2, liquid=1.0, x_in=0.01, y_out=0.001, rate_factor=1.5)


def test_run_rejects_what_cannot_be_separated():
    # The gas is already leaner than equilibrium with the solvent: nothing to absorb.
    with pytest.raises(ValueError, match="nothing can be absorbed"):
        AbsorptionEngine().fit(m=2.0, gas=1.0, liquid=3.0, y_in=0.001, x_in=0.001, recovery=0.5).run()
    with pytest.raises(ValueError, match="nothing can be stripped"):
        AbsorptionEngine().fit(operation="stripper", m=2.0, gas=1.0, liquid=3.0, y_in=0.01, x_in=0.001, recovery=0.5).run()
    with pytest.raises(ValueError):
        AbsorptionEngine().fit(recovery=1.0, rate_factor=1.5, **ABSORBER).run()
    with pytest.raises(ValueError):
        AbsorptionEngine().fit(y_out=0.03, rate_factor=1.5, **ABSORBER).run()     # above the inlet
    with pytest.raises(ValueError):
        AbsorptionEngine().fit(stages=0, absorption_factor=1.5, **ABSORBER).run()
    # A solute balance that fills the liquid past pure solute is not a dilute system.
    with pytest.raises(ValueError, match="not dilute"):
        AbsorptionEngine().fit(m=0.001, gas=1000.0, liquid=1.2, y_in=0.9, recovery=0.99).run()


# ----------------------------------------------------------------------
# The user-guide page
# ----------------------------------------------------------------------
PAGE = pathlib.Path(__file__).resolve().parents[1] / "docs/user-guide/equipment/absorption_column.md"


@pytest.fixture(scope="module")
def page():
    """Every python block of the page, run in order in one namespace, with what it printed."""
    text = PAGE.read_text(encoding="utf-8")
    namespace, out = {}, io.StringIO()
    with contextlib.redirect_stdout(out):
        for code in re.findall(r"```python\n(.*?)```", text, re.S):
            exec(compile(code, str(PAGE), "exec"), namespace)
    namespace["_printed"] = out.getvalue()
    namespace["_shown"] = re.findall(r"```text\n(.*?)```", text, re.S)
    return namespace


def test_docs_page_prints_the_summary_it_shows(page):
    assert page["_printed"] == page["_shown"][0]
    # The warning block shown for the stripper is the end of that run's summary.
    assert page["stripper"].summary().endswith(page["_shown"][1].rstrip("\n"))


def test_docs_page_numbers(page):
    # The numbers the page quotes beside its code.
    assert page["rated"]["y_out"] == pytest.approx(4.78e-05, rel=2e-3)
    assert page["rated"]["recovery"] == pytest.approx(0.9976, abs=5e-5)
    assert page["packed"]["transfer_units"] == pytest.approx(11.43, abs=0.005)
    assert page["packed"]["y_out"] == pytest.approx(8.24e-05, rel=2e-3)
    assert page["result"]["stages"] == pytest.approx(16.81, abs=0.005)       # the stripper: `result` is reused
    assert page["result"]["actual_trays"] == 57
    assert page["iso"]["transfer_units"] == pytest.approx(12.67, abs=0.005)
    assert kremser.transfer_units_curved_equilibrium(a_top=1 / 0.599, a_bottom=1 / 0.799,
                                                     fraction=1 - 1 / 400) == pytest.approx(14.39, abs=0.005)
    assert 1 - 12.67 / 14.39 == pytest.approx(0.12, abs=0.005)               # "12 % fewer"
    assert kremser.kremser_stages(1.4, 0.999) == pytest.approx(16.81, abs=0.005)
    assert kremser.kremser_fraction(1.4, 16.8) == pytest.approx(0.99900, abs=5e-6)
    assert kremser.kremser_factor(0.75, 4) == pytest.approx(0.888, abs=0.0005)
    assert kremser.limiting_fraction(3.1 / 8.2) == pytest.approx(0.378, abs=0.0005)
    assert kremser.transfer_units(1.4, 0.999) == pytest.approx(19.80, abs=0.005)
    assert kremser.minimum_liquid_to_gas(2.09, 0.9975) == pytest.approx(2.085, abs=0.0005)


def test_docs_page_table_of_the_two_bases():
    # y_in, stages in mole fractions, stages in mole ratios, difference in percent, as the page lists them.
    for y_in, shown_fraction, shown_ratio, shown_percent in ((0.0001, 8.70, 8.70, 0.02), (0.01, 8.70, 8.53, 1.9),
                                                             (0.05, 8.70, 7.92, 8.9), (0.20, 8.70, 6.13, 29.0)):
        fraction_basis, ratio_basis = _both_bases(y_in, recovery=0.99)
        assert fraction_basis["stages"] == pytest.approx(shown_fraction, abs=0.005)
        assert ratio_basis["stages"] == pytest.approx(shown_ratio, abs=0.005)
        difference = 100 * (1 - ratio_basis["stages"] / fraction_basis["stages"])
        assert difference == pytest.approx(shown_percent, abs=0.5 if shown_percent > 10 else 0.05 if shown_percent > 1 else 0.005)
