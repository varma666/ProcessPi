# processpi/streams/material.py
import copy
from typing import Dict, Optional, Union
from ..units import (
    Pressure, Temperature, Density, VolumetricFlowRate,
    MassFlowRate, MolarFlowRate, SpecificHeat
)

class MaterialStream:
    """
    Represents a process material stream with thermodynamic state
    and composition information.

    Supports two initialization modes:
    -----------------------------------
    1) Component-based:
        from processpi.components import Water
        s1 = MaterialStream("Hot Water",
                            component=Water(),
                            temperature=Temperature(350, "K"),
                            mass_flow=MassFlowRate(2, "kg/s"))

    2) Manual property-based:
        s2 = MaterialStream("Custom Fluid",
                            temperature=Temperature(350, "K"),
                            pressure=Pressure(2, "bar"),
                            density=Density(1000, "kg/m3"),
                            cp=HeatCapacity(4200, "J/kg-K"),
                            flow_rate=VolumetricFlowRate(0.001, "m3/s"))
    """

    def __init__(
        self,
        name: str,
        component: Optional[object] = None,   # e.g., Water(), Air()
        pressure: Optional[Pressure] = None,
        temperature: Optional[Temperature] = None,
        density: Optional[Density] = None,
        specific_heat: Optional[SpecificHeat] = None,
        flow_rate: Optional[VolumetricFlowRate] = None,
        mass_flow: Optional[MassFlowRate] = None,
        molar_flow: Optional[MolarFlowRate] = None,
        composition: Optional[Dict[str, float]] = None,
        basis: str = "mole",
        molecular_weights: Optional[Dict[str, float]] = None,
        phase: Optional[str] = None,
    ):
        self.name = name
        self.phase = phase
        # Properties belong to the stream's state, not to the component's
        # default 25 C and 1 atm. The stream works on its own copy of the
        # component (the caller's object is left alone) set to the stream's
        # temperature, pressure and phase. A stream given no temperature keeps
        # the component's temperature object, which is how the exchangers tell
        # an unspecified outlet from a specified one.
        if component is not None:
            component = copy.copy(component)
            if temperature is not None:
                component.temperature = copy.copy(temperature)
            if pressure is not None:
                component.pressure = copy.copy(pressure)
            if phase is not None and hasattr(component, "_phase"):
                component._phase = phase
        # Values given explicitly, kept apart from the ones taken from the
        # component, so a property evaluated elsewhere does not overwrite them.
        self.given_density = density
        self.given_specific_heat = specific_heat
        self.temperature = temperature or getattr(component,"temperature", None)
        self.pressure = pressure or getattr(component,"pressure", None)
        self.flow_rate = flow_rate
        self._mass_flow = mass_flow
        self._molar_flow = molar_flow

        # --------------------
        # Component mode
        # --------------------
        self.component = component
        if component:
            # Pull props if available. A two-phase stream (one given phase
            # "two-phase", or a mixture between its bubble and dew points) has
            # no single density or heat capacity: it keeps only the ones given,
            # and is still a feed that a FlashDrum or a Valve can take.
            two_phase = phase is not None and str(phase).strip().lower() == "two-phase"
            if not two_phase:
                try:
                    self.density = density or getattr(component,"density", None)()
                    self.specific_heat = specific_heat or getattr(component,"specific_heat", None)()
                except ValueError:
                    # A Mixture refuses its properties between the bubble and
                    # dew points. Any other refusal is passed on as before.
                    own_phase = getattr(component, "phase", None)
                    if not (callable(own_phase) and own_phase() == "two-phase"):
                        raise
                    two_phase = True
            if two_phase:
                self.density = density
                self.specific_heat = specific_heat
            mole_fractions = getattr(component, "mole_fractions", None)
            if callable(mole_fractions):
                # A Mixture: its species and their molecular weights.
                self.components = dict(mole_fractions())
                self.molecular_weights = molecular_weights or {
                    n: float(component.component_class(n).molecular_weight) for n in self.components
                }
                basis = "mole"
            else:
                self.molecular_weights = molecular_weights or {component.name: getattr(component, "molecular_weight", None)}
                self.components = {component.name: 1.0}
        else:
            # --------------------
            # Manual property mode
            # --------------------
            self.density = density
            self.specific_heat = specific_heat
            self.molecular_weights = molecular_weights or {}
            self.components = composition or {}

        self.basis = basis
        self._normalize()

    # -----------------------------
    # Composition handling
    # -----------------------------
    def _normalize(self):
        if self.components:
            total = sum(self.components.values())
            if total > 0:
                for k in self.components:
                    self.components[k] /= total

    def set_composition(self, components: Dict[str, float], basis: str = "mole"):
        self.components = components
        self.basis = basis
        self._normalize()

    # -----------------------------
    # Derived flows
    # -----------------------------
    def mass_flow(self) -> Optional[MassFlowRate]:
        if self._mass_flow:
            return self._mass_flow
        if self.flow_rate and self.density:
            m_dot = self.flow_rate.to("m3/s").value * self.density.to("kg/m3").value
            return MassFlowRate(m_dot, "kg/s")
        return None

    def molar_flow(self) -> Optional[MolarFlowRate]:
        if self._molar_flow:
            return self._molar_flow
        mass = self.mass_flow()
        if mass and self.avg_mw():
            n_dot = mass.to("kg/s").value / self.avg_mw()
            return MolarFlowRate(n_dot, "mol/s")
        return None

    def avg_mw(self) -> Optional[float]:
        """Average molecular weight (kg/mol) from composition + MW dict"""
        if not self.components or not self.molecular_weights:
            return None
        mw = 0.0
        if self.basis == "mole":
            for c, x in self.components.items():
                mw += x * (self.molecular_weights.get(c, 0) / 1000.0)
            return mw
        elif self.basis == "mass":
            # Convert to mol basis first
            total_mass = sum(self.components.values())
            if total_mass <= 0:
                return None
            mole_fracs = {}
            for c, w in self.components.items():
                mw_c = self.molecular_weights.get(c, 0) / 1000.0
                if mw_c > 0:
                    mole_fracs[c] = (w / total_mass) / mw_c
            norm = sum(mole_fracs.values())
            if norm == 0:
                return None
            for c in mole_fracs:
                mole_fracs[c] /= norm
            return sum(x * (self.molecular_weights.get(c, 0) / 1000.0) for c, x in mole_fracs.items())

    # -----------------------------
    # Stream utilities
    # -----------------------------
    def copy(self, name: str):
        twin = MaterialStream(
            name=name,
            component=self.component,
            pressure=self.pressure,
            temperature=self.temperature,
            density=self.density,
            specific_heat=self.specific_heat,
            flow_rate=self.flow_rate,
            mass_flow=self._mass_flow,
            molar_flow=self._molar_flow,
            composition=self.components.copy(),
            basis=self.basis,
            molecular_weights=self.molecular_weights.copy(),
            phase=self.phase,
        )
        # The density and heat capacity above may have come from the component
        # at this stream's state. Only the ones the original was given count as
        # given on the copy; otherwise a heat exchanger would hold on to them
        # where it re-evaluates the original's at its mean temperature.
        twin.given_density = self.given_density
        twin.given_specific_heat = self.given_specific_heat
        return twin

    def __repr__(self) -> str:
        return f"<MaterialStream {self.name}, P={self.pressure}, T={self.temperature}, Q={self.flow_rate}, comps={self.components}>"
