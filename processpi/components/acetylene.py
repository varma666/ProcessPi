from .base import Component
from processpi.units import *

class Acetylene(Component):
    """
    Represents the properties and constants for Acetylene(C2H2).

    This class provides a comprehensive set of physical and thermodynamic properties
    for Acetylene, which are essential for various process engineering calculations.
    These properties are stored as class attributes and are available for use by other
    calculation modules within the ProcessPI library.

    **Properties:**
    - `name`: The common name of the compound.
    - `formula`: The chemical formula.
    - `molecular_weight`: The molar mass in g/mol.
    - `_critical_temperature`: The critical temperature, above which a substance
      cannot exist as a liquid, regardless of pressure.
    - `_critical_pressure`: The critical pressure, the vapor pressure at the
      critical temperature.
    - `_critical_volume`: The critical volume per kmole.
    - `_critical_zc`: The critical compressibility factor.
    - `_critical_acentric_factor`: The acentric factor, a measure of the
      non-sphericity of the molecule.
    - `_density_constants`: Constants for calculating density as a function of temperature.
    - `_specific_heat_constants`: Constants for calculating specific heat capacity as a
      function of temperature.
    - `_viscosity_constants`: Constants for calculating viscosity as a function of
      temperature.
    - `_thermal_conductivity_constants`: Constants for calculating thermal conductivity
      as a function of temperature.
    - `_vapor_pressure_constants`: Constants for calculating vapor pressure as a
      function of temperature using the Antoine equation or similar models.
    - `_enthalpy_constants`: Constants for calculating enthalpy as a function of temperature.
    """
    name = "Acetylene"
    formula = "C2H2"
    molecular_weight = 26.037
    # Heat exchanger data, read by Component.hx_data() and httype()
    _hx_family = "organic"
    _hx_liquid_type = "organic"
    _hx_fouling_key = "hydrocarbons"
    _hx_corrosion_key = "hydrocarbon"

    # Critical properties
    _critical_temperature = Temperature(308.3, "K")
    _critical_pressure = Pressure(6.138, "MPa")
    _critical_volume = Volume(0.112, "m3")
    _critical_zc = 0.268
    _critical_acentric_factor = 0.1912

    _density_constants = [2.4507, 0.27448, 308.3, 0.28752]
    # Liquid Cp, J/(kmol K): Perry's 8th ed., Table 2-153, p. 2-165 (cmpd. no. 7).
    # C3 was -15.894 and C4 was cut to 0.02773.
    _specific_heat_constants = [-122020,3082.70,-15.895,0.027732,0]
    # Ideal-gas Cp, DIPPR Eq. 107, J/(kmol K), 200-1500 K:
    # Table 2-156, p. 2-176 (cmpd. no. 7, Acetylene).
    _ideal_gas_heat_capacity_constants = [0.3199E5, 0.5424E5, 1.594E3, 0.4325E5, 607.1]
    _viscosity_constants = [6.224, -151.8, -2.6554,0,0]
    _thermal_conductivity_constants = [0.33363, -0.00083655,0,0,0]
    # Vapour thermal conductivity, DIPPR Eq. 102, W/(m K), 189.35-1000 K:
    # Table 2-314, p. 2-433 (cmpd. no. 7, Acetylene).
    _vapor_thermal_conductivity_constants = [0.000075782, 1.0327, -36.227, 31432]
    _vapor_pressure_constants = [39.63,-2552.20,-2.78, 2.39e-16, 6.0]
    _enthalpy_constants = [2.3214e-07, 0.35938,0,0,0]
    # Vapour viscosity, DIPPR Eq. 102, Pa s, 192.40-600 K:
    # Table 2-312, p. 2-421 (cmpd. no. 7, Acetylene).
    _vapor_viscosity_constants = [1.2025E-06, 0.4952, 291.4, 0]
