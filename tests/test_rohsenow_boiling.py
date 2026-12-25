"""RohsenowBoiling: the constant of the liquid and surface pair, C_sf.

The Rohsenow pool boiling correlation is

    q = mu_l h_fg [g (rho_l - rho_v) / sigma]^(1/2) [Cp_l dT / (C_sf h_fg Pr_l^n)]^3

The class had no C_sf: it computed the formula with C_sf = 1. C_sf is of the
order of 0.01 and enters to the third power, so the heat flux came out about
455 000 times too small (1 / 0.013^3): 0.31 W/m2 for water boiling at 1 atm
with a 10 K wall superheat, where the correlation gives 140 kW/m2.

Sources, both read tonight:

- Perry's Chemical Engineers' Handbook, 9th ed., Section 5, Eq. (5-96) to
  (5-98) and Table 5-4:
      q = h dT,  Nu = h Lc / k_l = Ja^2 / (Cnb^3 Pr_l^m),
      Lc = [sigma / ((rho_l - rho_v) g)]^(1/2),  Ja = Cp_l dT / h_fg
  Table 5-4: water on polished copper or mechanically polished stainless
  steel Cnb = 0.013, on scored copper 0.0068, m = 2.0; n-pentane on chromium
  Cnb = 0.015, m = 4.1.
- Wolverine Engineering Data Book III, chapter 9, Eq. [9.3.5] (p. 9-7):
      Cp_l dT / h_fg = Csf [ q / (mu_l h_fg) (sigma / (g (rho_l - rho_v)))^(1/2) ]^n' Pr_l^(m'+1)
  with n' = 0.33, m' = 0.7 for all liquids but water (m' = 0).

With k_l = mu_l Cp_l / Pr_l the Perry form is the formula at the top with
C_sf = Cnb and n = (m + 1) / 3: n = 1.0 for water, 1.7 for the others.

The expected numbers below are worked by hand from the Perry form, which is
written differently from the class (Nusselt number and Jakob number), so the
two only agree if C_sf sits where it should.
"""

import math

import pytest

from processpi.calculations.heat_transfer import RohsenowBoiling
from processpi.units import Dimensionless

G = 9.81

# Saturated water at 1 atm (CoolProp at 101 325 Pa, rounded): 99.97 C
WATER = dict(rho_l=958.4, rho_v=0.5977, mu_l=2.817e-4, k_l=0.6772, Cp_l=4216.0,
             h_fg=2.2565e6, sigma=0.05893)
# Saturated n-pentane at 1 atm (CoolProp at 101 325 Pa, rounded): 36.06 C
PENTANE = dict(rho_l=610.0, rho_v=2.975, mu_l=1.609e-4, k_l=0.1079, Cp_l=2368.0,
               h_fg=3.577e5, sigma=0.01424)


def _prandtl(fluid):
    return fluid["Cp_l"] * fluid["mu_l"] / fluid["k_l"]


def _class_flux(fluid, dT, **extra):
    inputs = dict(mu_l=fluid["mu_l"], h_fg=fluid["h_fg"], g=G, rho_l=fluid["rho_l"],
                  rho_v=fluid["rho_v"], sigma=fluid["sigma"], Cp_l=fluid["Cp_l"],
                  dT=dT, Pr_l=_prandtl(fluid))
    inputs.update(extra)
    return RohsenowBoiling(**inputs).calculate().value


def _perry_flux(fluid, dT, cnb, m):
    """Perry 9th Eq. (5-96) to (5-98): q = h dT, h Lc / k = Ja^2 / (Cnb^3 Pr^m)."""
    lc = math.sqrt(fluid["sigma"] / ((fluid["rho_l"] - fluid["rho_v"]) * G))
    ja = fluid["Cp_l"] * dT / fluid["h_fg"]
    nusselt = ja ** 2 / (cnb ** 3 * _prandtl(fluid) ** m)
    return nusselt * fluid["k_l"] / lc * dT


# ---------------------------------------------------------------------------
# Hand calculations
# ---------------------------------------------------------------------------

def test_water_at_1_atm_with_a_10_k_superheat():
    # Pr  = 4216 * 2.817e-4 / 0.6772                 = 1.7538
    # Lc  = sqrt(0.05893 / ((958.4 - 0.5977) * 9.81)) = 2.5044e-3 m
    # Ja  = 4216 * 10 / 2.2565e6                      = 0.018684
    # Nu  = Ja^2 / (Cnb^3 Pr^m)
    #     = 3.49084e-4 / (0.013^3 * 1.7538^2)
    #     = 3.49084e-4 / (2.1970e-6 * 3.0757)          = 51.661
    # h   = Nu k / Lc = 51.661 * 0.6772 / 2.5044e-3    = 13 969.5 W/m2.K
    # q   = h dT                                       = 139 695 W/m2
    assert _prandtl(WATER) == pytest.approx(1.7538, rel=1e-4)
    q = _class_flux(WATER, 10.0, C_sf=0.013, n=1.0)
    assert q == pytest.approx(139695.0, rel=1e-4)
    assert q / 10.0 == pytest.approx(13969.5, rel=1e-4)
    # It was 0.30691 W/m2: the same formula with C_sf = 1.
    assert q != pytest.approx(0.30691, rel=1e-2)


def test_default_constant_is_water_on_a_polished_surface():
    """C_sf defaults to 0.013, the pair that goes with the default n = 1.0 (water)."""
    assert _class_flux(WATER, 10.0) == pytest.approx(139695.0, rel=1e-4)
    assert _class_flux(WATER, 10.0) == pytest.approx(_class_flux(WATER, 10.0, C_sf=0.013, n=1.0))


def test_water_on_scored_copper():
    # Same case with Cnb = 0.0068 (Perry 9th Table 5-4):
    # Nu = 3.49084e-4 / (0.0068^3 * 3.0757) = 3.49084e-4 / (3.1443e-7 * 3.0757) = 360.96
    # h  = 360.96 * 0.6772 / 2.5044e-3 = 97 608 W/m2.K,  q = 976 077 W/m2
    q = _class_flux(WATER, 10.0, C_sf=0.0068)
    assert q == pytest.approx(976077.0, rel=1e-4)
    # (0.013 / 0.0068)^3 = 6.987 times the polished surface
    assert q / _class_flux(WATER, 10.0, C_sf=0.013) == pytest.approx((0.013 / 0.0068) ** 3)


def test_n_pentane_on_chromium():
    # Perry 9th Table 5-4: Cnb = 0.015, m = 4.1, so n = (4.1 + 1) / 3 = 1.7
    # Pr  = 2368 * 1.609e-4 / 0.1079                 = 3.5312
    # Lc  = sqrt(0.01424 / ((610.0 - 2.975) * 9.81))  = 1.5464e-3 m
    # Ja  = 2368 * 20 / 3.577e5                       = 0.132401
    # Nu  = 1.75301e-2 / (0.015^3 * 3.5312^4.1)
    #     = 1.75301e-2 / (3.3750e-6 * 176.383)         = 29.448
    # h   = 29.448 * 0.1079 / 1.5464e-3                = 2 054.8 W/m2.K
    # q   = h * 20                                     = 41 095 W/m2
    q = _class_flux(PENTANE, 20.0, C_sf=0.015, n=1.7)
    assert q == pytest.approx(41095.0, rel=1e-4)
    assert q / 20.0 == pytest.approx(2054.8, rel=1e-4)


# ---------------------------------------------------------------------------
# The class against the two published forms
# ---------------------------------------------------------------------------

@pytest.mark.parametrize(
    "fluid, cnb, m",
    [(WATER, 0.013, 2.0), (WATER, 0.0068, 2.0), (PENTANE, 0.015, 4.1)],
    ids=["water_polished", "water_scored_copper", "n_pentane_chromium"],
)
@pytest.mark.parametrize("dT", [2.0, 5.0, 10.0, 20.0])
def test_matches_the_perry_nusselt_form(fluid, cnb, m, dT):
    q = _class_flux(fluid, dT, C_sf=cnb, n=(m + 1) / 3)
    assert q == pytest.approx(_perry_flux(fluid, dT, cnb, m), rel=1e-12)


@pytest.mark.parametrize(
    "fluid, csf, n",
    [(WATER, 0.013, 1.0), (PENTANE, 0.015, 1.7)],
    ids=["water", "n_pentane"],
)
def test_superheat_recovered_from_the_wolverine_form(fluid, csf, n):
    """Eq. [9.3.5] gives dT from q; fed the class's q it must give the dT back."""
    dT = 8.0
    q = _class_flux(fluid, dT, C_sf=csf, n=n)
    bubble_length = math.sqrt(fluid["sigma"] / (G * (fluid["rho_l"] - fluid["rho_v"])))
    reynolds_group = q / (fluid["mu_l"] * fluid["h_fg"]) * bubble_length
    dT_back = fluid["h_fg"] / fluid["Cp_l"] * csf * reynolds_group ** (1 / 3) * _prandtl(fluid) ** n
    assert dT_back == pytest.approx(dT, rel=1e-12)


def test_coefficient_is_close_to_mostinski_for_water():
    """An independent correlation: Mostinski, Perry 8th ed. Eq. (5-92), p. 5-15.

        h = 3.75e-5 Pc^0.69 q^0.7 [1.8 pr^0.17 + 4 pr^1.2 + 10 pr^10]   (SI, Pc in Pa)

    Water at 1 atm, Pc = 22.064 MPa, pr = 0.004592, at the flux of the first
    test, q = 139 695 W/m2:
        h = 3.75e-5 * 116 719 * 3 996.0 * 0.72706 = 12 717 W/m2.K
    Rohsenow gives 13 970 W/m2.K there, 10 percent higher. Boiling correlations
    differ by more than that; the old result was 0.31 / 10 = 0.03 W/m2.K.
    """
    q = _class_flux(WATER, 10.0)
    pc, p = 22.064e6, 101325.0
    pr = p / pc
    h_mostinski = 3.75e-5 * pc ** 0.69 * q ** 0.7 * (1.8 * pr ** 0.17 + 4 * pr ** 1.2 + 10 * pr ** 10)
    assert h_mostinski == pytest.approx(12717.0, rel=1e-3)
    assert q / 10.0 == pytest.approx(h_mostinski, rel=0.25)


# ---------------------------------------------------------------------------
# Behaviour of the correlation
# ---------------------------------------------------------------------------

def test_flux_goes_with_the_cube_of_the_superheat():
    assert _class_flux(WATER, 10.0) / _class_flux(WATER, 5.0) == pytest.approx(8.0)


def test_flux_goes_with_the_inverse_cube_of_the_constant():
    assert _class_flux(WATER, 10.0, C_sf=0.026) == pytest.approx(_class_flux(WATER, 10.0, C_sf=0.013) / 8.0)


def test_old_result_is_the_formula_with_a_constant_of_one():
    """What the class returned before, kept reachable for anyone who wants it."""
    assert _class_flux(WATER, 10.0, C_sf=1.0) == pytest.approx(0.30691, rel=1e-4)
    assert _class_flux(WATER, 10.0, C_sf=1.0) == pytest.approx(139695.0 * 0.013 ** 3, rel=1e-4)


def test_constant_may_be_a_unit_object():
    assert _class_flux(WATER, 10.0, C_sf=Dimensionless(0.0068)) == pytest.approx(
        _class_flux(WATER, 10.0, C_sf=0.0068)
    )


@pytest.mark.parametrize("bad", [0.0, -0.013])
def test_constant_must_be_positive(bad):
    with pytest.raises(ValueError, match="C_sf must be positive"):
        _class_flux(WATER, 10.0, C_sf=bad)
