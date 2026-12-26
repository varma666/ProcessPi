from __future__ import annotations

import math

from ..base import CalculationBase
from ...units import HeatFlow, HeatTransferCoefficient, Pressure


class SensibleDuty(CalculationBase):
    """Q = m * Cp * |Tin - Tout|. Replaces the deprecated ``SensibleHeatDuty``."""

    def validate_inputs(self):
        for key in ("m_dot", "cp", "t_in", "t_out"):
            if key not in self.inputs:
                raise ValueError(f"Missing required input: {key}")

    def calculate(self):
        m = self._get_value(self.inputs["m_dot"], "m_dot")
        cp = self._get_value(self.inputs["cp"], "cp")
        t_in = self._get_value(self.inputs["t_in"], "t_in")
        t_out = self._get_value(self.inputs["t_out"], "t_out")
        return HeatFlow(abs(m * cp * (t_in - t_out)), "W")


class LatentDuty(CalculationBase):
    """Q = m * lambda. Replaces the deprecated ``LatentHeatDuty``."""

    def validate_inputs(self):
        for key in ("m_dot", "latent_heat"):
            if key not in self.inputs:
                raise ValueError(f"Missing required input: {key}")

    def calculate(self):
        m = self._get_value(self.inputs["m_dot"], "m_dot")
        latent = self._get_value(self.inputs["latent_heat"], "latent_heat")
        return HeatFlow(abs(m * latent), "W")


class Reynolds(CalculationBase):
    """Re = rho * v * D / mu. Replaces the deprecated ``ReynoldsFromProperties``."""

    def validate_inputs(self):
        for key in ("density", "velocity", "diameter", "viscosity"):
            if key not in self.inputs:
                raise ValueError(f"Missing required input: {key}")

    def calculate(self):
        rho = self._get_value(self.inputs["density"], "density")
        v = self._get_value(self.inputs["velocity"], "velocity")
        d = self._get_value(self.inputs["diameter"], "diameter")
        mu = self._get_value(self.inputs["viscosity"], "viscosity")
        return (rho * v * d) / mu


class DittusBoelter(CalculationBase):
    """Dittus-Boelter: Nu = 0.023 * Re^0.8 * Pr^n, n = 0.4 heating (default), 0.3 cooling.

    Replaces the deprecated ``KernNusselt``, which was this same formula.
    """

    def validate_inputs(self):
        for key in ("reynolds", "prandtl"):
            if key not in self.inputs:
                raise ValueError(f"Missing required input: {key}")

    def calculate(self):
        re = self._get_value(self.inputs["reynolds"], "reynolds")
        pr = self._get_value(self.inputs["prandtl"], "prandtl")
        n = self.inputs.get("n", 0.4)
        return 0.023 * re**0.8 * pr**n

class KernShellNu(CalculationBase):
    def validate_inputs(self):
        for key in ("reynolds", "prandtl"):
            if key not in self.inputs:
                raise ValueError(f"Missing required input: {key}")

    def calculate(self):
        re = self._get_value(self.inputs["reynolds"], "reynolds")
        pr = self._get_value(self.inputs["prandtl"], "prandtl")
        return 0.36 * re**0.55 * pr**(1 / 3)


class ConvectiveH(CalculationBase):
    """h = Nu * k / D. Replaces the deprecated ``ConvectiveCoefficient``."""

    def validate_inputs(self):
        for key in ("nusselt", "k", "diameter"):
            if key not in self.inputs:
                raise ValueError(f"Missing required input: {key}")

    def calculate(self):
        nu = self._get_value(self.inputs["nusselt"], "nusselt")
        k = self._get_value(self.inputs["k"], "k")
        d = self._get_value(self.inputs["diameter"], "diameter")
        return HeatTransferCoefficient((nu * k) / d, "W/m2K")


class TubeCountFromArea(CalculationBase):
    def validate_inputs(self):
        for key in ("area", "tube_od", "tube_length"):
            if key not in self.inputs:
                raise ValueError(f"Missing required input: {key}")

    def calculate(self):
        area = self._get_value(self.inputs["area"], "area")
        d_o = self._get_value(self.inputs["tube_od"], "tube_od")
        l_t = self._get_value(self.inputs["tube_length"], "tube_length")
        return max(1, math.ceil(area / (math.pi * d_o * l_t)))


class ShellDiameterEstimate(CalculationBase):
    """Diameter of the circle that holds ``tube_count`` tubes on a square pitch.

    On a square pitch each tube takes a cell of ``tube_pitch**2`` of the tube
    sheet, so the tubes need ``tube_count * tube_pitch**2``. Set equal to the
    circle ``pi * D**2 / 4``::

        D = 2 / sqrt(pi) * tube_pitch * sqrt(tube_count)
          = 1.128 * tube_pitch * sqrt(tube_count)

    The result is in the unit of ``tube_pitch`` (metres for a ``Length``).

    It is the circle of the tube field, so a lower bound for the shell inside
    diameter: the clearance between bundle and shell, the pass partition
    lanes and the tubes left out at the nozzles are not included. On a
    triangular pitch a tube takes ``sqrt(3) / 2`` of the square cell, so
    multiply the result by ``(sqrt(3) / 2) ** 0.5 = 0.931``.

    The constant used to be 0.637, which is ``2 / pi``. That is the constant
    of this same estimate written with the heat transfer area
    ``A = pi * d_o * L * tube_count`` instead of the tube count,
    ``D = (2 / pi) * tube_pitch * sqrt(A / (d_o * L))``. Used with
    ``sqrt(tube_count)`` it gave a shell 44 percent too small: at the usual
    pitch of 1.25 tube diameters, less cross-section than the tubes
    themselves.

    Check: Perry's Chemical Engineers' Handbook, 8th ed., p. 11-43,
    Eq. (11-75a), tube count of a one-pass bundle on a square pitch of 1.25
    tube diameters: ``Nt = 593.6 + 33.52 C + 0.3782 C**2 - 0.0012 C**3 +
    0.0001 C**4`` with ``C = D / d - 36`` and D the bundle outside diameter.
    At C = 0, D = 36 d holds 593.6 tubes; this estimate gives
    ``1.128 * 1.25 d * sqrt(593.6) = 34.4 d``, 4.5 percent under (Perry's
    count leaves out tubes at the shell nozzle).
    """

    def validate_inputs(self):
        for key in ("tube_count", "tube_pitch"):
            if key not in self.inputs:
                raise ValueError(f"Missing required input: {key}")

    def calculate(self):
        n_t = self._get_value(self.inputs["tube_count"], "tube_count")
        p_t = self._get_value(self.inputs["tube_pitch"], "tube_pitch")
        return 2.0 / math.sqrt(math.pi) * p_t * (n_t ** 0.5)


class DarcyDrop(CalculationBase):
    """Darcy-Weisbach: dP = f * (L / D) * rho * v^2 / 2.

    ``f`` is the Darcy friction factor (4 times the Fanning factor).
    Replaces the deprecated ``DarcyPressureDrop``.
    """

    def validate_inputs(self):
        for key in ("f", "length", "diameter", "density", "velocity"):
            if key not in self.inputs:
                raise ValueError(f"Missing required input: {key}")

    def calculate(self):
        f = self._get_value(self.inputs["f"], "f")
        l = self._get_value(self.inputs["length"], "length")
        d = self._get_value(self.inputs["diameter"], "diameter")
        rho = self._get_value(self.inputs["density"], "density")
        v = self._get_value(self.inputs["velocity"], "velocity")
        return Pressure(f * (l / d) * rho * v * v / 2.0, "Pa")


class CondensationHTC(CalculationBase):
    """
    Nusselt film condensation correlation
    for vertical tube condensation.

    Preliminary engineering approximation.
    """

    def validate_inputs(self):

        required = (
            "rho_l",
            "rho_v",
            "mu_l",
            "k_l",
            "h_fg",
            "delta_t",
            "length",
        )

        for key in required:

            if key not in self.inputs:

                raise ValueError(
                    f"Missing required input: {key}"
                )

    def calculate(self):

        rho_l = self._get_value(
            self.inputs["rho_l"],
            "rho_l",
        )

        rho_v = self._get_value(
            self.inputs["rho_v"],
            "rho_v",
        )

        mu_l = self._get_value(
            self.inputs["mu_l"],
            "mu_l",
        )

        k_l = self._get_value(
            self.inputs["k_l"],
            "k_l",
        )

        h_fg = self._get_value(
            self.inputs["h_fg"],
            "h_fg",
        )

        delta_t = self._get_value(
            self.inputs["delta_t"],
            "delta_t",
        )

        length = self._get_value(
            self.inputs["length"],
            "length",
        )

        g = 9.81

        h = 0.943 * (
            (
                rho_l
                * (rho_l - rho_v)
                * g
                * h_fg
                * (k_l ** 3)
            )
            / (
                mu_l
                * length
                * delta_t
            )
        ) ** 0.25

        return HeatTransferCoefficient(
            h,
            "W/m2K",
        )

class BoilingHTC(CalculationBase):
    """
    Simplified boiling heat-transfer coefficient.

    Preliminary engineering approximation.
    """

    def validate_inputs(self):

        required = (
            "heat_flux",
            "pressure",
        )

        for key in required:

            if key not in self.inputs:

                raise ValueError(
                    f"Missing required input: {key}"
                )

    def calculate(self):

        q_flux = self._get_value(
            self.inputs["heat_flux"],
            "heat_flux",
        )

        pressure = self._get_value(
            self.inputs["pressure"],
            "pressure",
        )

        # ======================================================
        # SIMPLE ENGINEERING APPROXIMATION
        # ======================================================

        h = (
            55.0
            * (q_flux ** 0.67)
            * (pressure ** 0.12)
        )

        # prevent unrealistic values
        h = max(
            1500.0,
            min(h, 15000.0),
        )

        return HeatTransferCoefficient(
            h,
            "W/m2K",
        )
