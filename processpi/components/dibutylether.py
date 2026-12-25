from .base import Component
from processpi.units import *

class DibutylEther(Component):
    """
    Represents the properties and constants for Dibutyl ether(C8H18O).

    This class provides a comprehensive set of physical and thermodynamic properties
    for Dibutyl ether, which are essential for various process engineering calculations.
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
    name = "Dibutyl ether"
    formula = "C8H18O"
    molecular_weight = 130.228
    # Heat exchanger data, read by Component.hx_data() and httype()
    _hx_family = "organic"
    _hx_liquid_type = "organic"
    _hx_fouling_key = "hydrocarbons"
    _hx_corrosion_key = "hydrocarbon"

    # Critical properties
    _critical_temperature = Temperature(584.1, "K")
    _critical_pressure = Pressure(2.46, "MPa")
    _critical_volume = Volume(0.487, "m3")
    _critical_zc = 0.247
    _critical_acentric_factor = 0.4476

    _density_constants = [0.55941, 0.27243, 584.1, 0.29932]
    # Liquid Cp, J/(kmol K): Perry's 8th ed., Table 2-153, p. 2-166 (cmpd. no. 84).
    # C3 was 0.95247 (two digits swapped).
    _specific_heat_constants = [270720,-259.83,0.95427,0,0]
    # Ideal-gas Cp, DIPPR Eq. 107, J/(kmol K), 200-1500 K:
    # Table 2-156, p. 2-177 (cmpd. no. 84, Dibutyl ether).
    _ideal_gas_heat_capacity_constants = [1.6122E5, 4.4777E5, 1.6831E3, 2.918E5, 781.6]
    _viscosity_constants = [10.027, 206.0, -3.1607,0,0]
    _thermal_conductivity_constants = [0.19418, -0.00022246,0,0,0]
    # Vapour thermal conductivity, DIPPR Eq. 102, W/(m K), 323.15-1000 K:
    # Table 2-314, p. 2-434 (cmpd. no. 84, Dibutyl ether).
    _vapor_thermal_conductivity_constants = [0.0032694, 0.58633, 1259.9, 300890]
    _vapor_pressure_constants = [72.227, -7537.60, -7.0596, 9.14e-18, 6.0]
    _enthalpy_constants = [5.9616e-7, 0.38833,0,0,0]
    # Vapour viscosity, DIPPR Eq. 102, Pa s, 175.30-1000 K:
    # Table 2-312, p. 2-422 (cmpd. no. 84, Dibutyl ether).
    _vapor_viscosity_constants = [7.7147E-08, 0.79906, 80.765, 0]
