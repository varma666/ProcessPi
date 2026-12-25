from .base import Component
from processpi.units import *

class Pcresol(Component):
    """
    Represents the properties and constants for pCresol(C7H8O).

    This class provides a comprehensive set of physical and thermodynamic properties
    for pCresol, which are essential for various process engineering calculations.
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
    name = "pCresol"
    formula = "C7H8O"
    molecular_weight = 108.138
    # Heat exchanger data, read by Component.hx_data() and httype()
    _hx_family = "organic"
    _hx_liquid_type = "organic"
    _hx_fouling_key = "hydrocarbons"
    _hx_corrosion_key = "hydrocarbon"

    # Critical properties
    _critical_temperature = Temperature(704.65, "K")
    _critical_pressure = Pressure(5.15, "MPa")
    _critical_volume = Volume(0.277, "m3")
    _critical_zc = 0.244
    _critical_acentric_factor = 0.5072

    _density_constants = [1.1503, 0.31861, 704.65, 0.30104]
    # Liquid Cp, J/(kmol K): Perry's 8th ed., Table 2-153, p. 2-166 (cmpd. no. 61).
    # C4 was -0.0054376 (two digits swapped).
    _specific_heat_constants = [259980,-1112.30,4.9427,-0.0054367,0]
    # Ideal-gas Cp, DIPPR Eq. 107, J/(kmol K), 200-1500 K:
    # Table 2-156, p. 2-177 (cmpd. no. 61, p-Cresol).
    _ideal_gas_heat_capacity_constants = [0.7384E5, 2.908E5, 1.4559E3, 2.091E5, 650.42]
    _viscosity_constants = [-1.6355, 1052.9, -1.3891, 3.68e+17, -7.0]
    _thermal_conductivity_constants = [0.17971, -0.00012037,0,0,0]
    # Vapour thermal conductivity, DIPPR Eq. 102, W/(m K), 475.13-1000 K:
    # Table 2-314, p. 2-434 (cmpd. no. 61, p-Cresol).
    _vapor_thermal_conductivity_constants = [0.00019063, 0.9282, 716.91, 0]
    _vapor_pressure_constants = [118.53, -11957, -13.293, 8.7e-18, 6.0]
    _enthalpy_constants = [8.4942e-7, 0.50234,0,0,0]
    # Vapour viscosity, DIPPR Eq. 102, Pa s, 307.93-1000 K:
    # Table 2-312, p. 2-422 (cmpd. no. 61, p-Cresol).
    _vapor_viscosity_constants = [1.4305E-07, 0.7451, 159.8, 0]
