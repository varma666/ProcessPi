from .base import Component
from processpi.units import *

class DimethylSulfide(Component):
    """
    Represents the properties and constants for Dimethyl sulfide(C2H6S).

    This class provides a comprehensive set of physical and thermodynamic properties
    for Dimethyl sulfide, which are essential for various process engineering calculations.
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
    name = "Dimethyl sulfide"
    formula = "C2H6S"
    molecular_weight = 62.134
    # Heat exchanger data, read by Component.hx_data() and httype()
    _hx_family = "organic"
    _hx_liquid_type = "organic"
    _hx_fouling_key = "hydrocarbons"
    _hx_corrosion_key = "hydrocarbon"

    # Critical properties
    _critical_temperature = Temperature(503.04, "K")
    _critical_pressure = Pressure(5.53, "MPa")
    _critical_volume = Volume(0.201, "m3")
    _critical_zc = 0.266
    _critical_acentric_factor = 0.1943

    _density_constants = [1.4029, 0.27991, 503.04, 0.2741]
    _specific_heat_constants = [146950,-380.06,1.2035,-0.00084787,0]
    # Ideal-gas Cp, DIPPR Eq. 107, J/(kmol K), 200-1500 K:
    # Table 2-156, p. 2-177 (cmpd. no. 117, Dimethyl sulfide).
    _ideal_gas_heat_capacity_constants = [0.6037E5, 1.3747E5, 1.641E3, 0.7988E5, 743.5]
    _viscosity_constants = [-17.641, 1067.5, 1.0317, 0, 0]
    _thermal_conductivity_constants = [0.23942, -0.0003311, 0, 0, 0]
    # Vapour thermal conductivity, DIPPR Eq. 102, W/(m K), 310.48-1000 K:
    # Table 2-314, p. 2-435 (cmpd. no. 117, Dimethyl sulfide).
    _vapor_thermal_conductivity_constants = [0.00023614, 0.9204, 638, 0]
    # Vapour pressure, Pa: Perry's 8th ed., Table 2-8, p. 2-56 (cmpd. no. 117).
    # C2 was -5740.20 and C4 was cut to 1.01e-05.
    _vapor_pressure_constants = [84.39, -5740.60, -9.6454, 1.0073e-05, 2.0]
    _enthalpy_constants = [3.9022e-7, 0.37731, 0, 0, 0]
    # Vapour viscosity, DIPPR Eq. 102, Pa s, 174.88-1000 K:
    # Table 2-312, p. 2-422 (cmpd. no. 117, Dimethyl sulfide).
    _vapor_viscosity_constants = [5.2854E-07, 0.6112, 302.85, 0]
