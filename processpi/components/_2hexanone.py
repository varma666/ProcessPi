from .base import Component
from processpi.units import *

class _2Hexanone(Component):
    """
    Represents the properties and constants for 2Hexanone(C6H12O).

    This class provides a comprehensive set of physical and thermodynamic properties
    for 2Hexanone, which are essential for various process engineering calculations.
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
    name = "2Hexanone"
    formula = "C6H12O"
    molecular_weight = 100.159
    # Heat exchanger data, read by Component.hx_data() and httype()
    _hx_family = "organic"
    _hx_liquid_type = "organic"
    _hx_fouling_key = "hydrocarbons"
    _hx_corrosion_key = "hydrocarbon"

    # Critical properties
    _critical_temperature = Temperature(587.61, "K")
    _critical_pressure = Pressure(3.287, "MPa")
    _critical_volume = Volume(0.378, "m3")
    _critical_zc = 0.254
    _critical_acentric_factor = 0.3846

    _density_constants = [0.67816, 0.25634, 587.61, 0.28365]
    # Liquid Cp, J/(kmol K): Perry's 8th ed., Table 2-153, p. 2-167 (cmpd. no. 175).
    # C1 was 208205 (two digits swapped).
    _specific_heat_constants = [208250, -107.47, 0.2062, 0.00070293, 0.0]
    # Ideal-gas Cp, DIPPR Eq. 107, J/(kmol K), 200-1200 K:
    # Table 2-156, p. 2-178 (cmpd. no. 175, 2-Hexanone).
    _ideal_gas_heat_capacity_constants = [1.094E5, 1.807E5, 0.689E3, 1.474E5, 1772]
    _viscosity_constants = [-11.445, 1187.2, 0.0029076, 0.0, 0.0]
    _thermal_conductivity_constants = [0.21076, -0.00024, 0.0, 0.0, 0.0]
    # Vapour thermal conductivity, DIPPR Eq. 102, W/(m K), 273.00-1000 K:
    # Table 2-314, p. 2-435 (cmpd. no. 175, 2-Hexanone).
    _vapor_thermal_conductivity_constants = [-1.2158, 0.026637, -1711.6, -13176000]
    _vapor_pressure_constants = [107.44, -8528.6, -12.679, 8.4606E-06, 2]  # Perry's 8th ed., Table 2-8, no. 175
    _enthalpy_constants = [5.6231e-7, 0.38207, 0.0, 0.0, 0.0]
    # Vapour viscosity, DIPPR Eq. 102, Pa s, 217.35-1000 K:
    # Table 2-312, p. 2-423 (cmpd. no. 175, 2-Hexanone).
    _vapor_viscosity_constants = [9.782E-08, 0.7772, 99.53, 0]
