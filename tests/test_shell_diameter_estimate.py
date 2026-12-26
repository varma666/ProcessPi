"""ShellDiameterEstimate: the constant in D = c * pitch * sqrt(tube count).

On a square pitch each tube takes a cell of pitch^2 of the tube sheet.
N tubes need N * pitch^2. Set equal to the circle pi D^2 / 4:

    D = 2 / sqrt(pi) * pitch * sqrt(N) = 1.128379 * pitch * sqrt(N)

The class had c = 0.637, which is 2 / pi. That is the constant of the same
estimate written with the heat transfer area A = pi d_o L N instead of the
tube count: D = (2 / pi) * pitch * sqrt(A / (d_o L)). With sqrt(N) it gave a
circle of 0.637^2 * pi / 4 = 0.319 of the area the tube cells need, which is
less than the cross-section of the tubes themselves at the usual pitch of
1.25 diameters (pi / 4 / 1.25^2 = 0.503 of the cells).

Independent numbers: Perry's Chemical Engineers' Handbook, 8th ed.,
p. 11-43, tube counts against the bundle outside diameter D for tubes of
outside diameter d on a pitch of 1.25 d (range of accuracy -24 <= C <= 24):

    square,     C = D/d - 36,        one pass   (11-75a)
        Nt = 593.6 + 33.52 C + 0.3782 C^2 - 0.0012 C^3 + 0.0001 C^4
    square,     four passes                     (11-75c)
        Nt = 562.0 + 33.04 C + 0.3661 C^2 - 0.0016 C^3 + 0.0002 C^4
    triangular, C = 0.75 D/d - 36,   one pass   (11-74a)
        Nt = 1298 + 74.86 C + 1.283 C^2 - 0.0078 C^3 - 0.0006 C^4
"""

import math

import pytest

from processpi.calculations.heat_transfer import ShellDiameterEstimate, TubeCountFromArea
from processpi.units import Dimensionless, Length


def _diameter(tube_count, tube_pitch):
    return ShellDiameterEstimate(tube_count=tube_count, tube_pitch=tube_pitch).calculate()


def _perry_square_one_pass(c):
    return 593.6 + 33.52 * c + 0.3782 * c**2 - 0.0012 * c**3 + 0.0001 * c**4


def _perry_square_four_pass(c):
    return 562.0 + 33.04 * c + 0.3661 * c**2 - 0.0016 * c**3 + 0.0002 * c**4


def _perry_triangular_one_pass(c):
    return 1298.0 + 74.86 * c + 1.283 * c**2 - 0.0078 * c**3 - 0.0006 * c**4


# ---------------------------------------------------------------------------
# Hand calculation and the geometry behind it
# ---------------------------------------------------------------------------

def test_hand_calculation_100_tubes_on_25_mm_pitch():
    # D = 1.128379 * 0.025 * sqrt(100) = 1.128379 * 0.25 = 0.282095 m.
    # The class used to return 0.637 * 0.25 = 0.15925 m.
    assert _diameter(100, 0.025) == pytest.approx(0.282095, abs=1e-6)


def test_circle_area_equals_the_area_of_the_tube_cells():
    # 100 cells of 0.025^2 = 0.0625 m2; the circle has the same area.
    d = _diameter(100, 0.025)
    assert math.pi * d**2 / 4.0 == pytest.approx(100 * 0.025**2, rel=1e-12)


def test_the_tubes_themselves_fit_in_the_circle():
    # 3/4 in tubes (19.05 mm) on a 1 in square pitch (25.4 mm), 81 tubes.
    # Tube cross-sections: 81 * pi/4 * 0.01905^2 = 0.023087 m2.
    # Circle: D = 1.128379 * 0.0254 * 9 = 0.257947 m, area 0.052258 m2.
    # With 0.637 the circle was 0.145618 m, area 0.016654 m2: less than the
    # tubes it is meant to hold.
    tubes = 81 * math.pi / 4.0 * 0.01905**2
    assert tubes == pytest.approx(0.023087, abs=1e-6)
    d = _diameter(81, 0.0254)
    assert d == pytest.approx(0.257947, abs=1e-6)
    assert math.pi * d**2 / 4.0 > tubes


def test_same_estimate_written_with_the_heat_transfer_area():
    # A = pi d_o L N, so 2/sqrt(pi) * pitch * sqrt(N)
    #                  = (2/pi) * pitch * sqrt(A / (d_o L)).
    # This is where 0.637 = 2/pi belongs.
    d_o, length, pitch = 0.01905, 4.88, 0.0254
    n = TubeCountFromArea(area=50.0, tube_od=d_o, tube_length=length).calculate()
    # 50 / (pi * 0.01905 * 4.88) = 171.2, rounded up to 172 tubes.
    assert n == 172
    area_of_n_tubes = math.pi * d_o * length * n
    from_area = (2.0 / math.pi) * pitch * math.sqrt(area_of_n_tubes / (d_o * length))
    assert _diameter(n, pitch) == pytest.approx(from_area, rel=1e-12)


# ---------------------------------------------------------------------------
# Perry 8th ed., p. 11-43, Eq. (11-74) and (11-75)
# ---------------------------------------------------------------------------

@pytest.mark.parametrize(
    "c,expected_ratio",
    [
        # C, estimate / Perry bundle diameter. D/d = C + 36.
        # C = 0:  Nt = 593.6, estimate 1.128379 * 1.25 * sqrt(593.6) = 34.36 d,
        #         Perry D = 36 d, ratio 0.955.
        (-12, 0.929),   # D = 24 d, Nt = 250.0,  estimate 22.30 d
        (0, 0.955),     # D = 36 d, Nt = 593.6,  estimate 34.36 d
        (12, 0.952),    # D = 48 d, Nt = 1050.3, estimate 45.71 d
        (24, 0.950),    # D = 60 d, Nt = 1632.5, estimate 56.99 d
    ],
)
def test_square_pitch_against_perry_one_pass(c, expected_ratio):
    d_tube = 0.01905
    bundle = (c + 36.0) * d_tube
    estimate = _diameter(_perry_square_one_pass(c), 1.25 * d_tube)
    # A little under Perry's bundle diameter (his count leaves out the tubes
    # at the shell nozzle), never above it, and within 8 percent.
    assert estimate / bundle == pytest.approx(expected_ratio, abs=0.001)
    assert 0.92 < estimate / bundle < 1.0


def test_square_pitch_against_perry_four_passes():
    # C = 0: Nt = 562.0, estimate 1.128379 * 1.25 * sqrt(562.0) = 33.44 d,
    # Perry D = 36 d, ratio 0.929 (the pass partition lanes take the rest).
    d_tube = 0.0254
    estimate = _diameter(_perry_square_four_pass(0.0), 1.25 * d_tube)
    assert estimate / (36.0 * d_tube) == pytest.approx(0.929, abs=0.001)


@pytest.mark.parametrize(
    "c,expected_ratio",
    [
        # Triangular pitch: the docstring factor (sqrt(3)/2)^0.5 = 0.9306.
        # D/d = (C + 36) / 0.75.
        (-12, 0.993),   # D = 32 d, Nt = 585.5
        (0, 0.985),     # D = 48 d, Nt = 1298.0
        (12, 0.995),    # D = 64 d, Nt = 2355.2
        (24, 0.974),    # D = 80 d, Nt = 3526.8
    ],
)
def test_triangular_pitch_factor_against_perry_one_pass(c, expected_ratio):
    d_tube = 0.01905
    bundle = (c + 36.0) / 0.75 * d_tube
    square = _diameter(_perry_triangular_one_pass(c), 1.25 * d_tube)
    triangular = square * math.sqrt(math.sqrt(3.0) / 2.0)
    assert triangular / bundle == pytest.approx(expected_ratio, abs=0.001)


# ---------------------------------------------------------------------------
# Inputs and scaling
# ---------------------------------------------------------------------------

def test_unit_objects_give_metres():
    d = _diameter(Dimensionless(100), Length(25, "mm"))
    assert d == pytest.approx(0.282095, abs=1e-6)
    assert _diameter(100, Length(0.984252, "in")) == pytest.approx(0.282095, abs=1e-6)


def test_four_times_the_tubes_doubles_the_diameter():
    assert _diameter(400, 0.025) == pytest.approx(2.0 * _diameter(100, 0.025), rel=1e-12)


def test_diameter_is_proportional_to_the_pitch():
    assert _diameter(100, 0.05) == pytest.approx(2.0 * _diameter(100, 0.025), rel=1e-12)


def test_missing_input_is_refused():
    with pytest.raises(ValueError, match="tube_pitch"):
        ShellDiameterEstimate(tube_count=100)
