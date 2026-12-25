from .base import Component
from processpi.units import *

class _2Butanol(Component):
    """
    Represents the properties and constants for 2Butanol(C4H10O).

    This class provides a comprehensive set of physical and thermodynamic properties
    for 2Butanol, which are essential for various process engineering calculations.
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
    name = "2Butanol"
    formula = "C4H10O"
    molecular_weight = 74.122
    # Heat exchanger data, read by Component.hx_data() and httype()
    _hx_family = "organic"
    _hx_liquid_type = "organic"
    _hx_fouling_key = "hydrocarbons"
    _hx_corrosion_key = "hydrocarbon"

    # Critical properties
    _critical_temperature = Temperature(535.9, "K")
    _critical_pressure = Pressure(4.188, "MPa")
    _critical_volume = Volume(0.27, "m3")
    _critical_zc = 0.254
    _critical_acentric_factor = 0.5692

    _density_constants = [0.9682, 0.26244, 535.9, 0.26749]
    # Liquid Cp, J/(kmol K): Perry's 8th ed., Table 2-153, p. 2-165 (cmpd. no. 35).
    # C2 was -3694.30.
    _specific_heat_constants = [426790,-3694.60,13.828,-0.0135,0]
    # Ideal-gas Cp, DIPPR Eq. 107, J/(kmol K), 298.15-1500 K:
    # Table 2-156, p. 2-176 (cmpd. no. 35, 2-Butanol).
    _ideal_gas_heat_capacity_constants = [0.90878E5, 2.5508E5, 1.893E3, 1.852E5, 832.13]
    _viscosity_constants = [-16.323, 3141.7,0,0,0]
    _thermal_conductivity_constants = [0.22787, -0.00030727,0,0,0]
    # Vapour thermal conductivity, DIPPR Eq. 102, W/(m K), 372.90-1000 K:
    # Table 2-314, p. 2-433 (cmpd. no. 35, 2-Butanol).
    _vapor_thermal_conductivity_constants = [4.5894E-06, 1.4484, 0, 0]
    _vapor_pressure_constants = [114.68, -9850.20, -12.963, 1.87e-17, 6.0]
    _enthalpy_constants = [7.9227e-7, 0.58361, 0.02016, -0.08654,0]
    # Vapour viscosity, DIPPR Eq. 102, Pa s, 158.45-1000 K:
    # Table 2-312, p. 2-421 (cmpd. no. 35, 2-Butanol).
    _vapor_viscosity_constants = [1.2114E-07, 0.76972, 92.661, 0]
