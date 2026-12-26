from .base import Component
from processpi.units import *


class _LazyCoolProp:
    """CoolProp, imported on first use. Importing it takes about 4.6 s, and
    every `import processpi` paid that through this module even when Steam
    was never used."""

    def __getattr__(self, name):
        import CoolProp.CoolProp as module

        return getattr(module, name)


CP = _LazyCoolProp()
from typing import Literal

class Steam(Component):
    name = "Steam"
    hx_type = "steam"
    formula = "H2O"
    molecular_weight = 18.015
    # Heat exchanger data, read by Component.hx_data() and httype()
    _hx_family = "inorganic"
    _hx_liquid_type = "water"
    _hx_fouling_key = "steam"
    _hx_corrosion_key = "steam_condensate"
    _hx_vapor_type = "steam"

    def __init__(
        self,
        temperature: Temperature = None,
        pressure: Pressure = None,
        phase: Literal["liquid", "vapor"] = "vapor",
    ):
        # The phase goes to Component, so phase() still works: an instance
        # attribute named `phase` hid the phase() method ('str' object is not
        # callable).
        super().__init__(temperature, pressure, phase=phase)
        # Move critical properties to init to avoid module-level CP calls
        self._critical_temperature = Temperature(CP.PropsSI('Tcrit', 'Water'), "K")
        self._critical_pressure = Pressure(CP.PropsSI('Pcrit', 'Water'), "Pa")

    # Relative pressure band in which a (T, P) pair counts as on the saturation
    # line. It is only looked at after CoolProp has refused the pair, which it
    # does within 1e-6 (HelmholtzEOSMixtureBackend.cpp, CoolProp 8.0.0:
    # `std::abs(psat / value - 1) < 1e-6`), so it is a little wider than that.
    _SATURATION_BAND = 1e-5

    def _on_saturation_line(self) -> bool:
        """True when the pressure is the saturation pressure at the temperature."""
        try:
            p_sat = CP.PropsSI('P', 'T', self.temperature.value, 'Q', 0, 'Water')
        except ValueError:
            # No saturation pressure: above the critical or below the triple point.
            return False
        return abs(self.pressure.value - p_sat) < self._SATURATION_BAND * p_sat

    def _property(self, key: str) -> float:
        """
        CoolProp property `key` of water at the steam's temperature and pressure.

        On the saturation line the temperature and the pressure do not say
        whether the water is liquid or vapour, and CoolProp refuses the pair
        ("Saturation pressure ... is within 1e-4 % of given p"). The phase
        does: the property is then the saturated liquid's or the saturated
        vapour's at the temperature, as phase() says. Away from the line the
        temperature and the pressure decide, as before.
        """
        t_k = self.temperature.value
        try:
            return CP.PropsSI(key, 'T', t_k, 'P', self.pressure.value, 'Water')
        except ValueError:
            if not self._on_saturation_line():
                raise
        quality = 1 if self.phase() == "gas" else 0
        return CP.PropsSI(key, 'T', t_k, 'Q', quality, 'Water')

    def density(self) -> Density:
        return Density(self._property('D'), "kg/m3")

    def specific_heat(self) -> SpecificHeat:
        return SpecificHeat(self._property('CPMASS'), "J/kgK")

    def viscosity(self) -> Viscosity:
        return Viscosity(self._property('V'), "Pa·s")

    def thermal_conductivity(self) -> ThermalConductivity:
        return ThermalConductivity(self._property('L'), "W/mK")

    def vapor_pressure(self) -> Pressure:
        vp = CP.PropsSI('P', 'T', self.temperature.value, 'Q', 0, 'Water')
        return Pressure(vp, "Pa")

    def enthalpy(self) -> HeatOfVaporization:
        """
        Heat of vaporisation, J/kg, at the steam's temperature: saturated
        vapour minus saturated liquid enthalpy (CoolProp, IAPWS-95). Zero at
        and above the critical temperature, as in Component.enthalpy.
        """
        if self.temperature.value >= self._critical_temperature.value:
            return HeatOfVaporization(0.0, "J/kg")
        h_liquid = CP.PropsSI('H', 'T', self.temperature.value, 'Q', 0, 'Water')
        h_vapor = CP.PropsSI('H', 'T', self.temperature.value, 'Q', 1, 'Water')
        hv = h_vapor - h_liquid
        return HeatOfVaporization(hv, "J/kg")

    # Component.latent_heat is bound to Component.enthalpy (the DIPPR
    # correlation, which needs _enthalpy_constants), not to the override
    # above, so Steam().latent_heat() raised AttributeError.
    latent_heat = enthalpy
