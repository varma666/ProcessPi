from .base import Component
from processpi.units import *

class Fluoroethane(Component):
    """
    Represents the properties and constants for Fluoroethane(C2H5F).

    This class provides a comprehensive set of physical and thermodynamic properties
    for Fluoroethane, which are essential for various process engineering calculations.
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
    name = "Fluoroethane"
    formula = "C2H5F"
    molecular_weight = 48.06
    # Heat exchanger data, read by Component.hx_data() and httype()
    _hx_family = "organic"
    _hx_liquid_type = "organic"
    _hx_fouling_key = "hydrocarbons"
    _hx_corrosion_key = "hydrocarbon"

    # Critical properties
    _critical_temperature = Temperature(375.31, "K")
    _critical_pressure = Pressure(5.028, "MPa")
    _critical_volume = Volume(0.164, "m3")
    _critical_zc = 0.264
    _critical_acentric_factor = 0.22

    _density_constants = [1.6525, 0.27099, 375.31, 0.2442]
    _specific_heat_constants = [85663, -118.56, 0.55459, 0.0, 0.0]
    # Ideal-gas Cp, DIPPR Eq. 107, J/(kmol K), 200-1500 K:
    # Table 2-156, p. 2-178 (cmpd. no. 151, Fluoroethane).
    _ideal_gas_heat_capacity_constants = [0.44373E5, 1.3119E5, 1.6422E3, 0.85441E5, 738.77]
    _viscosity_constants = [-10.758, 558.81, -0.016459, 0.0, 0.0]
    _thermal_conductivity_constants = [0.2595, -0.0005008, 0.0, 0.0, 0.0]
    # Vapour thermal conductivity, DIPPR Eq. 102, W/(m K), 235.45-1000 K:
    # Table 2-314, p. 2-435 (cmpd. no. 151, Fluoroethane).
    _vapor_thermal_conductivity_constants = [0.0004104, 0.8333, 723, 0]
    # Vapour pressure, Pa: Perry's 8th ed., Table 2-8, p. 2-57 (cmpd. no. 151).
    # C2 was -3576.70 and C4 was cut to 9.9e-06.
    _vapor_pressure_constants = [56.639, -3576.50, -5.5801, 9.8969e-06, 2.0]
    _enthalpy_constants = [2.7617e-7, 0.32162, 0.0, 0.0, 0.0]
    # Vapour viscosity, DIPPR Eq. 102, Pa s, 129.95-1000 K:
    # Table 2-312, p. 2-423 (cmpd. no. 151, Fluoroethane).
    _vapor_viscosity_constants = [8.8742E-07, 0.5404, 251.82, 0]
