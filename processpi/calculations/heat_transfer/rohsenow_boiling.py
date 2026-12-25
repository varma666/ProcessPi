import math
from ..base import CalculationBase
from ...units import *

class RohsenowBoiling(CalculationBase):
    """
    Rohsenow correlation for **pool boiling heat transfer**.

    **Formula:**
        q'' = μ_l * h_fg * [ (g * (ρ_l - ρ_v) / σ)^(1/2) ] * [ Cp_l * ΔT / (C_sf * h_fg * Pr_l^n) ]^3

    **Where:**
        * q'' = Heat flux [W/m²]
        * μ_l = Liquid viscosity [Pa·s]
        * h_fg = Latent heat of vaporization [J/kg]
        * g = Gravity [m/s²]
        * ρ_l, ρ_v = Liquid and vapor densities [kg/m³]
        * σ = Surface tension [N/m]
        * Cp_l = Specific heat of liquid [J/kg·K]
        * ΔT = (T_wall - T_sat) [K]
        * Pr_l = Prandtl number of liquid
        * n = empirical constant (usually 1.0 for water, 1.7 for other fluids)
        * C_sf = constant of the liquid and surface pair (dimensionless)

    **The constant C_sf:**
        The correlation is fitted per liquid and surface. Perry's Chemical
        Engineers' Handbook, 9th ed., Table 5-4 (its C_nb) gives:

            water on scored copper                          0.0068
            water on polished copper                        0.013
            water on mechanically polished stainless steel  0.013
            ethanol on chromium                             0.0027
            n-pentane on chromium                           0.015

        The heat flux goes with 1 / C_sf^3, so the constant matters: 0.0068
        gives 7 times the flux of 0.013. The default is 0.013 (water on
        polished copper or mechanically polished stainless steel), which
        goes with the default n = 1.0 for water.

    **Source:**
        Perry 9th ed., Section 5, Eq. (5-96) to (5-98) and Table 5-4:
        Nu = h L_c / k_l = Ja^2 / (C_nb^3 Pr_l^m), with
        L_c = [σ / ((ρ_l - ρ_v) g)]^(1/2), Ja = Cp_l ΔT / h_fg and q'' = h ΔT.
        With k_l = μ_l Cp_l / Pr_l this is the formula above, C_sf = C_nb and
        n = (m + 1) / 3 (m = 2.0 for water, 4.1 for the other liquids of the
        table). The same form with C_sf is Eq. [9.3.5] of the Wolverine
        Engineering Data Book III, chapter 9. Perry notes that errors of
        100 percent in q'' are possible, and the correlation holds only in
        the nucleate regime, below the peak heat flux.

    **Inputs:**
        * mu_l
        * h_fg
        * g
        * rho_l
        * rho_v
        * sigma
        * Cp_l
        * dT
        * Pr_l
        * n  (default: 1.0)
        * C_sf  (default: 0.013)

    **Output:**
        * HeatFlux [W/m²]
    """

    def validate_inputs(self):
        required = ["mu_l", "h_fg", "g", "rho_l", "rho_v", "sigma", "Cp_l", "dT", "Pr_l"]
        for key in required:
            if key not in self.inputs:
                raise ValueError(f"Missing required input: {key}")

    def calculate(self):
        mu_l  = self._get_value(self.inputs["mu_l"], "dynamic_viscosity")
        h_fg  = self._get_value(self.inputs["h_fg"], "specific_energy")
        g     = self._get_value(self.inputs["g"], "acceleration")
        rho_l = self._get_value(self.inputs["rho_l"], "density")
        rho_v = self._get_value(self.inputs["rho_v"], "density")
        sigma = self._get_value(self.inputs["sigma"], "surface_tension")
        Cp_l  = self._get_value(self.inputs["Cp_l"], "specific_heat")
        dT    = self._get_value(self.inputs["dT"], "temperature")
        Pr_l  = self._get_value(self.inputs["Pr_l"], "dimensionless")
        n     = self.inputs.get("n", 1.0)
        C_sf  = self._get_value(self.inputs.get("C_sf", 0.013), "dimensionless")
        if C_sf <= 0:
            raise ValueError(f"C_sf must be positive, got {C_sf}")

        term1 = mu_l * h_fg * math.sqrt(g * (rho_l - rho_v) / sigma)
        term2 = (Cp_l * dT / (C_sf * h_fg * (Pr_l ** n))) ** 3
        q_flux = term1 * term2

        return HeatFlux(q_flux)
