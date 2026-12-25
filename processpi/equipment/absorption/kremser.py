"""
Kremser (Kremser-Brown-Souders) shortcut for countercurrent gas absorbers and
strippers with a dilute solute: straight operating line, straight equilibrium
line y = m x, no heat effects, no chemical reaction.

One pair of equations serves both operations, because the stripping equations
are the absorption equations with S in place of A:

    absorber   factor A = L / (m G)   fraction (y_in - y_out) / (y_in - m x_in)
    stripper   factor S = m G / L     fraction (x_in - x_out) / (x_in - y_in / m)

The "fraction" is the change in the stream being treated over the change it
would show if it left in equilibrium with the entering solvent (absorber) or
the entering stripping gas (stripper). With a solute-free solvent or gas it is
the fraction of the solute removed.

Sources (Perry's Chemical Engineers' Handbook, 8th ed., Section 14, "Design of
Gas Absorption Systems"; the 9th ed. prints the same equations under the same
numbers):
- absorption factor A = L_M / (m G_M), p. 14-14; stripping factor
  S = m G_M / L_M = 1 / A, p. 14-15.
- fraction from the stages, Eq. (14-31) (Souders and Brown), its A = 1 case
  Eq. (14-32), and the stripping form Eq. (14-39): pp. 14-14, 14-15.
- stages from the fraction, Eq. (14-33) (Colburn) and the stripping form
  Eq. (14-40): pp. 14-14, 14-15.
- limit for many stages and a factor below one, Eqs. (14-50) and (14-56):
  pp. 14-18, 14-19.
- transfer units of a packed tower, Eq. (14-23) (Colburn, N_OG) and
  Eq. (14-28) (N_OL): pp. 14-12, 14-13. Curved equilibrium line, Eq. (14-46),
  p. 14-17.
- transfer units per theoretical stage, Eq. (14-34), and
  h_T = H_OG N_OG = (HETP) N, Eq. (14-35): p. 14-14. HETP, Eq. (14-29).
- Edmister effective factors, Eqs. (14-37) and (14-42): pp. 14-14, 14-15.
The same Kremser-Brown formula is Eq. (13.143) and (13.144) of Couper et al.,
Chemical Process Equipment: Selection and Design, 2nd ed., p. 423, and
Eq. (8-195) of Ludwig, Applied Process Design for Chemical and Petrochemical
Plants, vol. 2, 3rd ed., p. 108. Minimum liquid rate: Ludwig, vol. 2, p. 109,
(L_0 / V_N+1)_min = K E_a, and Perry, p. 14-9.

The worked examples of these pages are reproduced in
tests/test_absorber_kremser.py.
"""

from __future__ import annotations

import math

# exp() and expm1() overflow just above this argument.
_EXP_LIMIT = 700.0


def _check_factor(factor: float, allow_infinite: bool = False) -> None:
    if not (factor > 0):
        raise ValueError(f"The absorption or stripping factor must be positive, got {factor}.")
    if math.isinf(factor) and not allow_infinite:
        raise ValueError("The absorption or stripping factor must be finite.")


def _check_fraction(fraction: float) -> None:
    if not (0.0 <= fraction < 1.0):
        raise ValueError(
            f"The fraction absorbed or stripped must be in [0, 1), got {fraction}; "
            "a fraction of 1 needs infinite stages."
        )


def _check_reachable(factor: float, fraction: float) -> None:
    limit = limiting_fraction(factor)
    if factor < 1.0 and fraction >= limit:
        raise ValueError(
            f"A fraction of {fraction:.4g} cannot be reached with a factor of {factor:.4g}: "
            f"infinite stages give {limit:.4g}. Raise the solvent (or stripping gas) rate."
        )


def _check_minimum_rate(m: float, fraction: float) -> None:
    if m <= 0:
        raise ValueError(f"The equilibrium slope m must be positive, got {m}.")
    if not (0.0 <= fraction <= 1.0):
        raise ValueError(f"The fraction absorbed or stripped must be in [0, 1], got {fraction}.")


def absorption_factor(liquid: float, gas: float, m: float) -> float:
    """A = L / (m G), with L and G in the same molar units and y = m x."""
    if liquid <= 0 or gas <= 0 or m <= 0:
        raise ValueError("Liquid rate, gas rate and equilibrium slope m must be positive.")
    return liquid / (m * gas)


def stripping_factor(liquid: float, gas: float, m: float) -> float:
    """S = m G / L = 1 / A."""
    return 1.0 / absorption_factor(liquid, gas, m)


def kremser_fraction(factor: float, stages: float) -> float:
    """
    Fraction absorbed (factor = A) or stripped (factor = S) in N theoretical stages:

        (F^(N+1) - F) / (F^(N+1) - 1),    and N / (N + 1) when F = 1.

    Evaluated as 1 - (F - 1) / (F^(N+1) - 1) with expm1, which is the same
    expression and keeps its accuracy when F is close to 1.
    """
    _check_factor(factor, allow_infinite=True)
    if stages < 0:
        raise ValueError(f"The number of stages cannot be negative, got {stages}.")
    if stages == 0:
        return 0.0
    if math.isinf(factor):
        return 1.0
    if factor == 1.0:
        return stages / (stages + 1.0)
    exponent = (stages + 1.0) * math.log(factor)
    if exponent > _EXP_LIMIT:
        return 1.0 - math.exp(math.log(factor - 1.0) - exponent)
    return 1.0 - (factor - 1.0) / math.expm1(exponent)


def kremser_stages(factor: float, fraction: float) -> float:
    """
    Theoretical stages N for a required fraction absorbed or stripped:

        N = ln[(1 - 1/F) / (1 - fraction) + 1/F] / ln(F),
        N = fraction / (1 - fraction) when F = 1.

    1 / (1 - fraction) is Perry's (y1 - m x2) / (y2 - m x2). The bracket is
    evaluated as 1 + (1 - 1/F) fraction / (1 - fraction), the same number.
    """
    _check_factor(factor)
    _check_fraction(fraction)
    if fraction == 0.0:
        return 0.0
    _check_reachable(factor, fraction)
    q = fraction / (1.0 - fraction)
    if factor == 1.0:
        return q
    return math.log1p((factor - 1.0) / factor * q) / math.log(factor)


def kremser_factor(fraction: float, stages: float) -> float:
    """
    The factor A (or S) that gives `fraction` in `stages` theoretical stages.

    The Kremser equation has no closed form for the factor (Perry's Example 8
    and Couper's Example 13.11 find it "by trial"); this bisects on ln(F).
    """
    _check_fraction(fraction)
    if stages <= 0:
        raise ValueError(f"The number of stages must be positive, got {stages}.")
    if fraction == 0.0:
        raise ValueError("A fraction of 0 is given by any factor in 0 stages; ask for a positive fraction.")
    # The fraction is below min(F, 1) and rises with F, so F > fraction.
    lo, hi = math.log(fraction), 0.0
    while kremser_fraction(math.exp(hi), stages) < fraction:
        hi += 1.0
    for _ in range(200):
        mid = 0.5 * (lo + hi)
        if kremser_fraction(math.exp(mid), stages) < fraction:
            lo = mid
        else:
            hi = mid
        if hi - lo < 1e-15:
            break
    return math.exp(0.5 * (lo + hi))


def limiting_fraction(factor: float) -> float:
    """
    Fraction reached with infinite stages: F when F < 1 (the stream being
    treated leaves short of equilibrium because the solvent or the stripping
    gas is saturated first), 1 otherwise.
    """
    _check_factor(factor, allow_infinite=True)
    return min(factor, 1.0)


def minimum_liquid_to_gas(m: float, fraction: float) -> float:
    """
    Absorber: (L / G)_min = m x fraction, the rate at which the liquid leaves
    in equilibrium with the entering gas (infinite stages). It is the same
    statement as "the absorption factor must exceed the fraction".
    """
    _check_minimum_rate(m, fraction)
    return m * fraction


def minimum_gas_to_liquid(m: float, fraction: float) -> float:
    """
    Stripper: (G / L)_min = fraction / m, the rate at which the gas leaves in
    equilibrium with the entering liquid. Derived as the mirror of
    minimum_liquid_to_gas: G_min (m x_in - y_in) = L (x_in - x_out).
    """
    _check_minimum_rate(m, fraction)
    return fraction / m


def transfer_units(factor: float, fraction: float) -> float:
    """
    Overall transfer units of a packed tower for a required fraction:
    N_OG of an absorber (factor = A) or N_OL of a stripper (factor = S),

        N_T = ln[(1 - 1/F) / (1 - fraction) + 1/F] / (1 - 1/F),
        N_T = fraction / (1 - fraction) when F = 1 (the limit of the line above).

    An infinite factor (math.inf) gives ln[1 / (1 - fraction)]: the other
    phase carries so little solute that its equilibrium back-pressure is zero.
    """
    _check_factor(factor, allow_infinite=True)
    _check_fraction(fraction)
    if fraction == 0.0:
        return 0.0
    _check_reachable(factor, fraction)
    q = fraction / (1.0 - fraction)
    d = 1.0 if math.isinf(factor) else (factor - 1.0) / factor
    if d == 0.0:
        return q
    return math.log1p(d * q) / d


def transfer_units_fraction(factor: float, units: float) -> float:
    """Fraction absorbed or stripped in `units` overall transfer units (transfer_units inverted)."""
    _check_factor(factor, allow_infinite=True)
    if units < 0:
        raise ValueError(f"The number of transfer units cannot be negative, got {units}.")
    d = 1.0 if math.isinf(factor) else (factor - 1.0) / factor
    if d == 0.0:
        q = units
    elif d * units > _EXP_LIMIT:
        return 1.0
    else:
        q = math.expm1(d * units) / d
    return q / (1.0 + q)


def transfer_units_per_stage(factor: float) -> float:
    """
    N_OG / N = ln(A) / (1 - 1/A) for an absorber; with S for a stripper it is
    N_OL / N (the same step from Eqs. 14-28 and 14-40). It is 1 when F = 1.
    Since h_T = HTU x N_T = HETP x N, HETP = HTU x this ratio.
    """
    _check_factor(factor)
    if factor == 1.0:
        return 1.0
    return factor * math.log(factor) / (factor - 1.0)


def effective_absorption_factor(a_bottom: float, a_top: float) -> float:
    """
    Edmister's effective absorption factor for a tower along which A changes:
    A_e = [A_bottom (A_top + 1) + 0.25]^0.5 - 0.5.
    """
    _check_factor(a_bottom)
    _check_factor(a_top)
    return math.sqrt(a_bottom * (a_top + 1.0) + 0.25) - 0.5


def effective_stripping_factor(s_bottom: float, s_top: float) -> float:
    """
    Edmister's effective stripping factor: S_e = [S_top (S_bottom + 1) + 0.25]^0.5 - 0.5.
    The ends swap places against the absorption form, as Perry prints them.
    """
    _check_factor(s_bottom)
    _check_factor(s_top)
    return math.sqrt(s_top * (s_bottom + 1.0) + 0.25) - 0.5


def transfer_units_curved_equilibrium(a_top: float, a_bottom: float, fraction: float) -> float:
    """
    N_OG of an absorber whose equilibrium line is straight near the origin and
    curves slightly at the rich end (Colburn; Perry's "classical adiabatic"
    method), taken as a parabola of slope m2 at the origin through the point
    (x1, K1 x1) at the bottom:

        N_OG = 1 / (1 - u2) ln[(1 - u2)^2 / (1 - u1) / (1 - fraction) + u2],
        u2 = m2 G / L = 1 / a_top,   u1 = K1 G / L = 1 / a_bottom.

    With a_bottom = a_top it is transfer_units(). Both factors must exceed 1:
    at a_bottom = 1 the equilibrium line touches the operating line at the
    bottom of the tower.
    """
    _check_factor(a_top)
    _check_factor(a_bottom)
    _check_fraction(fraction)
    if a_top <= 1.0 or a_bottom <= 1.0:
        raise ValueError(
            f"Both absorption factors must be above 1 (got {a_top:.4g} at the top, {a_bottom:.4g} at the bottom): "
            "at 1 the equilibrium line meets the operating line."
        )
    if fraction == 0.0:
        return 0.0
    u2, u1 = 1.0 / a_top, 1.0 / a_bottom
    return math.log((1.0 - u2) ** 2 / (1.0 - u1) / (1.0 - fraction) + u2) / (1.0 - u2)
