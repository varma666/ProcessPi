from ..base import CalculationBase
from ...units import *

import math


class ColebrookWhite(CalculationBase):
    """
    A class to calculate the Darcy friction factor using the Colebrook–White equation.

    The Colebrook-White equation is an empirical formula used to determine the Darcy
    friction factor (f) for fluid flow in pipes, particularly for turbulent flow.
    Because the equation is implicit, the friction factor must be solved for iteratively.

    **Formula (Implicit):**
        $ \frac{1}{\sqrt{f}} = -2.0 \cdot \log_{10} \left( \frac{\epsilon/D}{3.7} + \frac{2.51}{Re \cdot \sqrt{f}} \right) $

    **Inputs:**
        * `reynolds_number` (Re): A dimensionless quantity.
        * `diameter` (D): The internal diameter of the pipe.
        * `roughness` (ε): The absolute roughness of the pipe surface, as a
          `Length` in any unit (`Length(0.045, "mm")`, `Length(0.002, "in")`).
          A bare number is read in millimetres.

    **Output:**
        * A `Dimensionless` object containing the calculated friction factor (f).
    """

    def validate_inputs(self):
        """
        Validates the required inputs for the calculation.

        Ensures that 'reynolds_number', 'diameter', and 'roughness' are
        present in the inputs dictionary. Raises a ValueError if any key is missing.
        """
        required = ["reynolds_number", "diameter", "roughness"]
        for key in required:
            if key not in self.inputs:
                raise ValueError(f"Missing required input: {key}")

    def _roughness_m(self):
        """
        The absolute roughness in metres.

        A `Length` stores metres in `.value`, whatever unit it was given in.
        It used to be divided by 1000 like a bare number in millimetres, so a
        roughness passed as a `Length` came out 1000 times too small and the
        pipe was treated as almost smooth.

        A generic `Variable(value, unit)` with a length unit is read in that
        unit; `pipelines.standards.get_roughness()` returns one in "mm". A bare
        number is in millimetres, as before.
        """
        roughness = self.inputs["roughness"]
        value = self._get_value(roughness, "roughness")
        units = getattr(roughness, "units", None)
        if units in Length._conversion and units != "mm":
            return value * Length._conversion[units]
        return value / 1000

    def calculate(self):
        """
        Calculates the Darcy friction factor.
        """
        # Retrieve Reynolds number and diameter using _get_value
        Re = self._get_value(self.inputs["reynolds_number"], "reynolds_number")
        D = self._get_value(self.inputs["diameter"], "diameter")
        eps_m = self._roughness_m()

        # 64/Re is negative for a negative Re and divides by zero at Re = 0.
        if Re <= 0:
            raise ValueError(f"reynolds_number must be positive, got {Re}")

        # Handle the special case of laminar flow.
        if Re < 2000:
            f = 64.0 / Re
            return Dimensionless(f)

        # For turbulent flow, solve the Colebrook-White equation iteratively.
        f = 0.02
        tol = 1e-6
        max_iter = 100

        for _ in range(max_iter):
            rhs = -2.0 * math.log10((eps_m / (3.7 * D)) + (2.51 / (Re * math.sqrt(f))))
            new_f = 1.0 / (rhs**2)

            if abs(new_f - f) < tol:
                return Dimensionless(new_f)

            f = new_f

        return Dimensionless(f)