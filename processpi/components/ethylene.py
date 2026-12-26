import warnings

from .base import Component
from processpi.units import *
class Ethylene(Component):
    name = "Ethylene"
    formula = "C2H4"
    molecular_weight = 28.053
    # Heat exchanger data, read by Component.hx_data() and httype()
    _hx_family = "organic"
    _hx_liquid_type = "organic"
    _hx_fouling_key = "hydrocarbons"
    _hx_corrosion_key = "hydrocarbon"
    _hx_velocity_key = "ethylene"
    _critical_temperature = Temperature(282.34, "K")
    # Perry's 8th ed., Table 2-141, p. 2-139 (cmpd. no. 135): 5.041 MPa.
    # It was 5.41 (two digits swapped), which did not agree with the Tc, Vc
    # and Zc beside it: Pc Vc / (R Tc) = 0.302 against Zc = 0.281.
    _critical_pressure = Pressure(5.041, "MPa")
    _critical_volume = Volume(0.131, "m3")  # Placeholder for critical volume per Kmole
    _critical_zc = 0.281  # Placeholder for critical compressibility factor
    _critical_acentric_factor = 0.0862  # Placeholder for critical acentric factor
    # Liquid density, DIPPR Eq. 105, Table 2-32, p. 2-100 (cmpd. no. 135).
    # C4 was 0.29174 (two digits swapped).
    _density_constants = [2.0961,0.27657,282.34,0.29147]
    _specific_heat_constants = [247390,-4428,40.936,-0.1697,0.00026816]
    # Ideal-gas Cp, DIPPR Eq. 107, J/(kmol K), 60-1500 K:
    # Table 2-156, p. 2-178 (cmpd. no. 135, Ethylene).
    _ideal_gas_heat_capacity_constants = [0.3338E5, 0.9479E5, 1.596E3, 0.551E5, 740.8]
    _viscosity_constants = [1.8878,78.865,-2.1554,0,0] 
    _thermal_conductivity_constants = [0.4194,-0.001591,0.000001306,0,0]
    # Vapour thermal conductivity, DIPPR Eq. 102, W/(m K), 170.00-590.92 K:
    # Table 2-314, p. 2-435 (cmpd. no. 135, Ethylene).
    _vapor_thermal_conductivity_constants = [8.6806E-06, 1.4559, 299.72, -29403]
    _vapor_pressure_constants = [53.963,-2443,-5.5643,0.000019079,2] 
    _enthalpy_constants = [1.8844E-7,0.36485, 0,0, 0]  # Placeholder for enthalpy constants
    # Vapour viscosity, DIPPR Eq. 102, Pa s, 169.41-1000 K:
    # Table 2-312, p. 2-423 (cmpd. no. 135, Ethylene).
    _vapor_viscosity_constants = [2.0789E-06, 0.4163, 352.7, 0]


class Ethlylene(Ethylene):
    """Misspelt old name of `Ethylene`, kept so existing code still runs."""

    def __init__(self, *args, **kwargs):
        warnings.warn(
            "Ethlylene is deprecated; use Ethylene.",
            DeprecationWarning,
            stacklevel=2,
        )
        super().__init__(*args, **kwargs)
