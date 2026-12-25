from .base import Component
from processpi.units import *

class PropylMercaptan(Component):
    """
    Represents the properties and constants for Propyl mercaptan(C3H8S).

    This class provides a comprehensive set of physical and thermodynamic properties
    for Propyl mercaptan, which are essential for various process engineering calculations.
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
    name = "Propyl mercaptan"
    formula = "C3H8S"
    molecular_weight = 76.161
    # Heat exchanger data, read by Component.hx_data() and httype()
    _hx_family = "organic"
    _hx_liquid_type = "organic"
    _hx_fouling_key = "hydrocarbons"
    _hx_corrosion_key = "hydrocarbon"

    # Critical properties
    _critical_temperature = Temperature(536.6, "K")
    _critical_pressure = Pressure(4.63, "MPa")
    _critical_volume = Volume(0.254, "m3")
    _critical_zc = 0.264
    _critical_acentric_factor = 0.2318

    _density_constants = [1.0714, 0.27214, 536.6, 0.29481]
    # Liquid Cp, J/(kmol K): Perry's 8th ed., Table 2-153, p. 2-170 (cmpd. no. 308).
    # C1 was 167300.
    _specific_heat_constants = [167330, -319.1, 0.8127, 0.0, 0.0]
    # Ideal-gas Cp, DIPPR Eq. 107, J/(kmol K), 200-1500 K:
    # Table 2-156, p. 2-181 (cmpd. no. 308, Propyl mercaptan).
    _ideal_gas_heat_capacity_constants = [0.7474E5, 1.9523E5, 1.631E3, 1.2112E5, 750.92]
    _viscosity_constants = [-10.153, 840.71, -0.093763, 0.0, 0.0]
    _thermal_conductivity_constants = [0.2202, -0.00028535, 0.0, 0.0, 0.0]
    # Vapour thermal conductivity, DIPPR Eq. 102, W/(m K), 340.87-1000 K:
    # Table 2-314, p. 2-438 (cmpd. no. 308, Propyl mercaptan).
    _vapor_thermal_conductivity_constants = [0.0087425, 0.51733, 2358.1, 334590]
    _vapor_pressure_constants = [62.165, -5624, -5.8595, 2.06e-17, 6.0]
    _enthalpy_constants = [4.4782e-7, 0.41073, 0.0, 0.0, 0.0]
    # Vapour viscosity, DIPPR Eq. 102, Pa s, 159.95-1000 K:
    # Table 2-312, p. 2-426 (cmpd. no. 308, Propyl mercaptan).
    _vapor_viscosity_constants = [7.9457E-08, 0.84656, 65.878, 0]
