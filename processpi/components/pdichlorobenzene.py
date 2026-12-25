from .base import Component
from processpi.units import *

class Pdichlorobenzene(Component):
    """
    Represents the properties and constants for pDichlorobenzene(C6H4Cl2).

    This class provides a comprehensive set of physical and thermodynamic properties
    for pDichlorobenzene, which are essential for various process engineering calculations.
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
    name = "pDichlorobenzene"
    formula = "C6H4Cl2"
    molecular_weight = 147.002
    # Heat exchanger data, read by Component.hx_data() and httype()
    _hx_family = "organic"
    _hx_liquid_type = "organic"
    _hx_fouling_key = "hydrocarbons"
    _hx_corrosion_key = "hydrocarbon"

    # Critical properties
    _critical_temperature = Temperature(684.75, "K")
    _critical_pressure = Pressure(4.07, "MPa")
    _critical_volume = Volume(0.351, "m3")
    _critical_zc = 0.251
    _critical_acentric_factor = 0.2846

    _density_constants = [0.74858, 0.26276, 684.75, 0.30788]
    _specific_heat_constants = [133950, -24.84, 0.48191, 0.0, 0.0]
    # Ideal-gas Cp, DIPPR Eq. 107, J/(kmol K), 200-1500 K:
    # Table 2-156, p. 2-177 (cmpd. no. 87, p-Dichlorobenzene).
    _ideal_gas_heat_capacity_constants = [0.6978E5, 2.078E5, 1.3635E3, 1.5965E5, 619.37]
    _viscosity_constants = [31.63, -1080.0, -6.114, 0.0, 0.0]
    _thermal_conductivity_constants = [0.16977, -0.0001799, 0.0, 0.0, 0.0]
    # Vapour thermal conductivity, DIPPR Eq. 102, W/(m K), 447.21-1000 K:
    # Table 2-314, p. 2-434 (cmpd. no. 87, p-Dichlorobenzene).
    _vapor_thermal_conductivity_constants = [-1520.8, 0.754, -4.3328E+09, 0]
    # Vapour pressure, Pa: Perry's 8th ed., Table 2-8, p. 2-56 (cmpd. no. 87).
    # C2 was -8463.50 and C4 was cut to 4.58e-06.
    _vapor_pressure_constants = [88.31, -8463.40, -9.6308, 4.5833e-06, 2.0]
    _enthalpy_constants = [5.9765e-7, 0.38559, 0.0, 0.0, 0.0]
    # Vapour viscosity, DIPPR Eq. 102, Pa s, 326.14-1000 K:
    # Table 2-312, p. 2-422 (cmpd. no. 87, p-Dichlorobenzene).
    _vapor_viscosity_constants = [1.5913E-07, 0.7639, 193.14, 0]
