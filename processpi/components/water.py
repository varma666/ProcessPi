from .base import Component
from processpi.units import *
from math import *

class Water(Component):
    name = "Water"
    hx_type = "water"
    formula = "H2O"
    molecular_weight = 18.015
    _critical_temperature = Temperature(647.096, "K")
    _critical_pressure = Pressure(22.06, "MPa")
    _density_constants = [-13.851, 0.654, -0.00191, 0.000002]
    _specific_heat_constants = [276370,-2090.10,8.125,-0.014116,9.37e-6]
    # Ideal-gas Cp, DIPPR Eq. 107, J/(kmol K), 100-2273.15 K:
    # Table 2-156, p. 2-181 (cmpd. no. 342, Water).
    _ideal_gas_heat_capacity_constants = [0.33363E5, 0.2679E5, 2.6105E3, 0.08896E5, 1169]
    _viscosity_constants = [-52.843, 3703.6, 5.866, -5.879e-29, 10] 
    _thermal_conductivity_constants = [-0.432, 0.0057255, -0.000008078,1.861E-09,0]
    # Vapour thermal conductivity, DIPPR Eq. 102, W/(m K), 273.16-1073.15 K:
    # Table 2-314, p. 2-438 (cmpd. no. 342, Water).
    _vapor_thermal_conductivity_constants = [6.2041E-06, 1.3973, 0, 0]
    _vapor_pressure_constants = [73.649, -7258.2, -7.3037, 4.1653E-06, 2] 
    _enthalpy_constants = [5.2053E-7, 0.3199, -0.212, 0.25795, 0]
    # Vapour viscosity, DIPPR Eq. 102, Pa s, 273.16-1073.15 K:
    # Table 2-312, p. 2-426 (cmpd. no. 342, Water).
    _vapor_viscosity_constants = [1.7096E-08, 1.1146, 0, 0]

    def density(self, temperature: Temperature = None) -> Density:
        # The correlation below is the liquid's. In the gas phase the density
        # is Component.density's (ideal gas law), as for every other
        # component: water vapour at 120 C and 1 atm came out at 942.6 kg/m3
        # here, where the ideal gas law gives 0.558. A density given to the
        # component is Component.density's too: Water(density=...) ignored it.
        if temperature is None and (self._density is not None or self.phase() == "gas"):
            return super().density()
        temperature = temperature or self.temperature
        Tr = temperature.value / self._critical_temperature.value
        tou = 1 - Tr
        den = 17.863 + (58.606 * (tou**0.35)) -  (95.396 * (tou**(2/3))) + (213.89 * tou) - (141.26 * (tou**(4/3)))
        den = den * self.molecular_weight
        return Density(den, "kg/m3")

    def hx_data(self):
        p = 101325 if self.pressure is None else self.pressure.to("Pa").value
        pvap = self.vapor_pressure().to("Pa").value
        # A known phase (set by the stream or the exchanger) overrides the
        # vapour pressure test, as in Component.phase().
        phase = "vapor" if self.phase() == "gas" else "liquid"
        velocity_key = "vapor" if phase == "vapor" else "water"
        u_key = "steam" if phase == "vapor" else "water"
        return {"family": "inorganic", "phase": phase, "velocity_key": velocity_key, "u_key": u_key, "fouling_key": "treated_water", "corrosion_key": "treated_water"}

    def httype(self):
        if self.pressure is None:
            # assume atmospheric if not provided
            P = 101325
        else:
            P = self.pressure.to("Pa").value
    
        Pvap = self.vapor_pressure().to("Pa").value
    
        if P < Pvap:
            return "steam"
        else:
            return "water"
