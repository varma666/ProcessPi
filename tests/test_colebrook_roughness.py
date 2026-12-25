"""ColebrookWhite: the roughness input, and a non-positive Reynolds number.

The class divided a roughness given as a `Length` by 1000, as if it were a
bare number in millimetres. A `Length` already stores metres in `.value`, so
the pipe was treated as 1000 times smoother than specified. All four
friction-factor examples in docs/examples/calculations pass a `Length`, so
their printed friction factors were the smooth-pipe ones (14 to 16% low).

It also divided by zero at Re = 0 and returned a negative friction factor
for a negative Re.

The friction factor is checked against the Colebrook formula and Churchill's
explicit form as printed in Perry's Chemical Engineers' Handbook, 8th ed.,
Eqs. (6-38) and (6-39), p. 6-11.
"""

import math

import pytest

from processpi.calculations import CalculationEngine
from processpi.calculations.fluids import ColebrookWhite
from processpi.pipelines.standards import get_roughness
from processpi.units import (
    Density,
    Diameter,
    Dimensionless,
    Length,
    Variable,
    Viscosity,
    VolumetricFlowRate,
)


# ---------------------------------------------------------------------------
# ColebrookWhite: roughness given as a Length
# ---------------------------------------------------------------------------
# Commercial steel, eps = 0.045 mm, in a 0.1 m bore at Re = 224 045:
# eps/D = 0.00045.

RE, BORE_M, EPS_MM = 224045.0, 0.1, 0.045


def _friction(roughness, reynolds=RE, bore_m=BORE_M):
    return ColebrookWhite(
        reynolds_number=Dimensionless(reynolds),
        roughness=roughness,
        diameter=Diameter(bore_m, "m"),
    ).calculate().value


def _perry_6_38_residual(f_darcy, reynolds, relative_roughness):
    """Left side minus right side of the Colebrook formula as Perry prints it.

    Perry's Chemical Engineers' Handbook, 8th ed., Eq. (6-38), p. 6-11, for
    the Fanning friction factor f (Re > 4000):

        1/sqrt(f) = -4 log10[ eps/(3.7 D) + 1.256/(Re sqrt(f)) ]

    The Darcy factor the class returns is four times the Fanning one.
    """
    f_fanning = f_darcy / 4.0
    lhs = 1.0 / math.sqrt(f_fanning)
    rhs = -4.0 * math.log10(relative_roughness / 3.7 + 1.256 / (reynolds * math.sqrt(f_fanning)))
    return lhs - rhs


def _churchill_6_39_darcy(reynolds, relative_roughness):
    """Churchill's explicit approximation of Colebrook, Perry 8th Eq. (6-39), p. 6-11:

        1/sqrt(f) = -4 log10[ 0.27 eps/D + (7/Re)^0.9 ]     (f Fanning, Re > 4000)
    """
    inv_sqrt_f = -4.0 * math.log10(0.27 * relative_roughness + (7.0 / reynolds) ** 0.9)
    return 4.0 / inv_sqrt_f**2


@pytest.mark.parametrize(
    "roughness",
    [
        Length(EPS_MM, "mm"),
        Length(EPS_MM / 1000.0, "m"),
        Length(EPS_MM / 25.4, "in"),
        Diameter(EPS_MM, "mm"),
    ],
    ids=["Length_mm", "Length_m", "Length_in", "Diameter_mm"],
)
def test_roughness_as_a_length_is_read_in_its_unit(roughness):
    # Was 0.015299 for every one of these: the smooth-pipe value, 17% low.
    assert _friction(roughness) == pytest.approx(_friction(EPS_MM), rel=1e-9)
    assert _friction(roughness) == pytest.approx(0.018363, abs=2e-6)


def test_friction_factor_satisfies_the_colebrook_formula_in_perry():
    f = _friction(Length(EPS_MM, "mm"))
    # The class stops when f changes by less than 1e-6, so the two sides of
    # Eq. (6-38) agree to about 1e-3 on 1/sqrt(f) = 14.76.
    assert abs(_perry_6_38_residual(f, RE, EPS_MM / 1000.0 / BORE_M)) < 2e-3
    # The old reading (roughness 1000 times too small) does not satisfy it.
    assert abs(_perry_6_38_residual(0.015299, RE, EPS_MM / 1000.0 / BORE_M)) > 1.0


def test_friction_factor_agrees_with_churchill_explicit_form():
    # (7/Re)^0.9 = 8.816e-5, 0.27 eps/D = 1.215e-4, sum 2.0966e-4,
    # 1/sqrt(f) = -4 log10(2.0966e-4) = 14.714, f Fanning = 0.004619, Darcy = 0.018476.
    churchill = _churchill_6_39_darcy(RE, EPS_MM / 1000.0 / BORE_M)
    assert churchill == pytest.approx(0.018476, abs=1e-6)
    assert _friction(Length(EPS_MM, "mm")) == pytest.approx(churchill, rel=0.01)


def test_docs_example_3000_gpm_in_a_15_25_inch_pipe():
    """docs/examples/calculations/friction_factor_cw.md: roughness = Length(0.002, "in")."""
    reynolds = 620897.6684685505  # as the example prints it
    relative_roughness = 0.002 / 15.25  # both in inches: 1.3115e-4
    f = ColebrookWhite(
        reynolds_number=Dimensionless(reynolds),
        roughness=Length(0.002, "in"),
        diameter=Diameter(15.25, "in"),
    ).calculate().value
    # The page printed 0.012658, the smooth-pipe value.
    assert f == pytest.approx(0.014442, abs=2e-6)
    assert abs(_perry_6_38_residual(f, reynolds, relative_roughness)) < 2e-3
    assert f == pytest.approx(_churchill_6_39_darcy(reynolds, relative_roughness), rel=0.01)


def test_docs_example_pressure_drop_through_the_engine():
    """docs/examples/calculations/pressure_drop_dracy.md, end to end."""
    engine = CalculationEngine()
    flow = VolumetricFlowRate(3000, "gal/min")
    diameter = Diameter(15.25, "in")
    density = Density(998, "kg/m3")
    velocity = engine.calculate("fluid_velocity", volumetric_flow_rate=flow, diameter=diameter)
    reynolds = engine.calculate("reynolds_number", density=density, velocity=velocity,
                                diameter=diameter, viscosity=Viscosity(1.0, "cP"))
    friction = engine.calculate("friction_factor_colebrookwhite", diameter=diameter,
                                roughness=Length(0.002, "in"), reynolds_number=reynolds)
    drop = engine.calculate("pressure_drop_darcy", friction_factor=friction,
                            length=Length(1000, "ft"), diameter=diameter,
                            density=density, velocity=velocity)
    # dP = f (L/D) rho v^2 / 2
    #    = 0.014442 * (304.8 / 0.38735) * 998 * 1.606149^2 / 2
    #    = 0.014442 * 786.89 * 1287.3 = 14 629 Pa = 2.1217 psi   (the page printed 1.8597)
    assert drop.value == pytest.approx(14629, rel=1e-3)
    assert drop.to("psi").original_value == pytest.approx(2.1217, abs=1e-3)


def test_bare_number_is_still_millimetres():
    assert _friction(EPS_MM) == pytest.approx(0.018363185746050826, rel=1e-12)
    assert _friction(0.0) == pytest.approx(0.015294837876614538, rel=1e-12)


@pytest.mark.parametrize(
    "roughness",
    [Variable(EPS_MM, "mm"), get_roughness("CS"), Dimensionless(EPS_MM)],
    ids=["Variable_mm", "get_roughness_CS", "Dimensionless"],
)
def test_what_the_pipeline_passes_is_read_as_before(roughness):
    """PipelineEngine passes get_roughness(material), a generic Variable in "mm"."""
    assert _friction(roughness) == _friction(EPS_MM)


def test_generic_variable_in_another_length_unit_is_converted():
    assert _friction(Variable(EPS_MM / 25.4, "in")) == pytest.approx(_friction(EPS_MM), rel=1e-9)


@pytest.mark.parametrize("reynolds", [0, 0.0, -5, Dimensionless(0)])
def test_non_positive_reynolds_number_is_refused(reynolds):
    # Re = 0 raised ZeroDivisionError; Re = -5 returned f = 64/Re = -12.8.
    with pytest.raises(ValueError, match="reynolds_number must be positive"):
        ColebrookWhite(reynolds_number=reynolds, roughness=EPS_MM, diameter=BORE_M).calculate()


def test_laminar_branch_is_unchanged():
    # f = 64/Re = 64/1000
    assert _friction(Length(EPS_MM, "mm"), reynolds=1000.0) == pytest.approx(0.064)
