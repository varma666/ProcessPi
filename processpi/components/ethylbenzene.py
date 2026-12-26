from .base import Component
from processpi.units import *

class Ethylbenzene(Component):
    """
    Represents the properties and constants for Ethylbenzene(C8H10).

    This class provides a comprehensive set of physical and thermodynamic properties
    for Ethylbenzene, which are essential for various process engineering calculations.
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
    name = "Ethylbenzene"
    formula = "C8H10"
    molecular_weight = 106.165
    # Heat exchanger data, read by Component.hx_data() and httype()
    _hx_family = "organic"
    _hx_liquid_type = "organic"
    _hx_fouling_key = "hydrocarbons"
    _hx_corrosion_key = "hydrocarbon"

    # Critical properties
    _critical_temperature = Temperature(617.15, "K")
    _critical_pressure = Pressure(3.609, "MPa")
    _critical_volume = Volume(0.374, "m3")
    _critical_zc = 0.263
    _critical_acentric_factor = 0.3035

    _density_constants = [0.70041, 0.26162, 617.15, 0.28454]
    _specific_heat_constants = [154040, -142.29, 0.80539, 0.0, 0.0]
    # Ideal-gas Cp, DIPPR Eq. 107, J/(kmol K), 200-1500 K:
    # Table 2-156, p. 2-178 (cmpd. no. 129, Ethylbenzene).
    _ideal_gas_heat_capacity_constants = [0.7844E5, 3.399E5, 1.559E3, 2.426E5, 702]
    _viscosity_constants = [-13.563, 1208.6, 0.377,0.0, 0.0]
    _thermal_conductivity_constants = [0.1999, -0.00023823, 0.0, 0.0, 0.0]
    # Vapour thermal conductivity, DIPPR Eq. 102, W/(m K), 409.35-1000 K:
    # Table 2-314, p. 2-435 (cmpd. no. 129, Ethylbenzene).
    _vapor_thermal_conductivity_constants = [0.000017537, 1.3144, 560.65, 0]
    # Vapour pressure, Pa: Perry's 8th ed., Table 2-8, p. 2-57 (cmpd. no. 129).
    # C2 was -7733.30 and C4 was cut to 5.99e-06.
    _vapor_pressure_constants = [89.063, -7733.70, -9.917, 5.9860e-06, 2.0]
    _enthalpy_constants = [5.4805e-7, 0.39524,0,0,0]
    # Vapour viscosity, DIPPR Eq. 102, Pa s, 178.20-1000 K:
    # Table 2-312, p. 2-423 (cmpd. no. 129, Ethylbenzene).
    _vapor_viscosity_constants = [4.2231E-07, 0.58154, 239.21, 0]
