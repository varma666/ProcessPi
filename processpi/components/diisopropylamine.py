from .base import Component
from processpi.units import *

class DiisopropylAmine(Component):
    """
    Represents the properties and constants for Diisopropyl amine(C6H15N).

    This class provides a comprehensive set of physical and thermodynamic properties
    for Diisopropyl amine, which are essential for various process engineering calculations.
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
    name = "Diisopropyl amine"
    formula = "C6H15N"
    molecular_weight = 101.19
    # Heat exchanger data, read by Component.hx_data() and httype()
    _hx_family = "organic"
    _hx_liquid_type = "organic"
    _hx_fouling_key = "hydrocarbons"
    _hx_corrosion_key = "amine"

    # Critical properties
    _critical_temperature = Temperature(523.1, "K")
    _critical_pressure = Pressure(3.2, "MPa")
    _critical_volume = Volume(0.418, "m3")
    _critical_zc = 0.308
    _critical_acentric_factor = 0.3883

    _density_constants = [0.6181, 0.25786, 523.1, 0.271]
    # Liquid Cp, J/(kmol K): Perry's 8th ed., Table 2-153, p. 2-166 (cmpd. no. 100).
    # C2 was 429.40 (a zero dropped).
    _specific_heat_constants = [98434,429.04,0,0,0]
    # Ideal-gas Cp, DIPPR Eq. 107, J/(kmol K), 300-1500 K:
    # Table 2-156, p. 2-177 (cmpd. no. 100, Di-isopropyl amine).
    _ideal_gas_heat_capacity_constants = [1.1384E5, 2.5747E5, 0.7384E3, 1.62E5, 2143]
    _viscosity_constants = [-1.7366, 599.8, -1.4237,0,0]
    _thermal_conductivity_constants = [0.1844, -0.000239,0,0,0]
    # Vapour thermal conductivity, DIPPR Eq. 102, W/(m K), 357.05-1000 K:
    # Table 2-314, p. 2-434 (cmpd. no. 100, Di-isopropyl amine).
    _vapor_thermal_conductivity_constants = [0.00051305, 0.8076, 360.19, 154510]
    _vapor_pressure_constants = [462.84, -18227, -73.734, 0.0928, 1.0]
    _enthalpy_constants = [5.007e-7, 0.4362,0,0,0]
    # Vapour viscosity, DIPPR Eq. 102, Pa s, 357.05-1000 K:
    # Table 2-312, p. 2-422 (cmpd. no. 100, Di-isopropyl amine).
    _vapor_viscosity_constants = [4.138E-07, 0.5999, 269.5, 0]
