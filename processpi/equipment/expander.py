"""
Expander: a flowsheet unit that takes shaft work out of a gas as its pressure falls.

    from processpi.components import Nitrogen
    from processpi.equipment import Expander
    from processpi.streams import MaterialStream
    from processpi.units import MassFlowRate, Pressure, Temperature

    gas = MaterialStream("gas", component=Nitrogen(), temperature=Temperature(300, "K"),
                         pressure=Pressure(4, "bar"), mass_flow=MassFlowRate(10, "kg/s"),
                         phase="gas")
    exhaust = MaterialStream("exhaust")
    expander = Expander("EX-101", outlet_pressure=Pressure(1, "bar"), efficiency=0.8)
    expander.connect_inlet("in", gas)
    expander.connect_outlet("out", exhaust)
    expander.simulate()     # shaft power produced, outlet and isentropic outlet temperatures

An adiabatic turbine (turboexpander) with one inlet, ``in``, and one outlet,
``out``: the ``Compressor`` run the other way, with the same ideal-gas model
and the same routines (``pressure_change.py``).

Energy balance and efficiency: Perry's Chemical Engineers' Handbook, 8th ed.,
p. 4-16, "Turbines (Expanders)". With no heat transfer and negligible
kinetic and potential energy changes the shaft work is the enthalpy change,
Ws = dH = H2 - H1 (Eq. (4-163); rate form m dH, Eq. (4-164)). It is negative
for a turbine: the fluid does work. The most that an adiabatic turbine can
produce between given inlet conditions and a given discharge pressure is the
isentropic work, Ws(isentropic) = (dH)_S (Eq. (4-165)), and the turbine
efficiency is the actual work over that,

    eta = Ws / Ws(isentropic) = dH / (dH)_S                         (4-166)

This is the inverse of the compressor's ratio (Eq. (4-167), (dH)_S / dH): an
expander produces less than the isentropic work, a compressor needs more.
Perry gives a range, not one value ("Values of eta usually range from 0.7 to
0.8", p. 4-16), so the efficiency has no default. Losses outside the fluid
(bearings, seals, the driven machine) are not part of it.

Isentropic outlet temperature (ideal gas). For the ideal gas
dH = Cp dT and dS = Cp dT / T - R dP / P (Perry p. 4-7), so dS = 0 gives,
with the components' temperature-dependent ideal-gas Cp,

    integral(Cp / T dT, T1, T2s) = R ln(P2 / P1)

which is negative here, so T2s is below T1. With a constant Cp this is
T2s = T1 (P2/P1)^((k-1)/k), k = Cp / (Cp - R), the relation Perry prints for
compressors as Eq. (10-76), p. 10-45. The isentropic enthalpy change is
integral(Cp dT, T1, T2s); the actual one is eta times that (Eq. (4-166)),
which fixes the outlet temperature T2 (above T2s), and the power produced
is -m dH.

The same route (isentropic outlet state at the outlet pressure, then the
enthalpy drop times the efficiency, then the work as mass flow times that)
is the worked example of the GPSA Engineering Data Book, 12th ed. (SI),
Fig. 13-71, p. 13-50, there with real-gas enthalpies and entropies read
from a chart.

The outlet is written as a gas. An expander cools the gas and can take it
below its dew point (GPSA p. 13-48: "the expander lowers the bulk stream
temperature which can result in partial liquefaction of the bulk stream").
Condensation inside the machine is not modelled: when the outlet
temperature is below the dew point at the outlet pressure (Raoult's law,
as in ``FlashDrum``) a warning says so, and the power and the outlet
temperature are those of a gas that stays dry.
"""

import warnings
from math import isfinite
from typing import Dict, Optional

from ..constants import R_UNIVERSAL
from ..units import MassFlowRate, MolarFlowRate, Pressure, Temperature
from .base import Equipment
from .flash import k_value, rachford_rice, temperature_at_vapor_fraction
from .mixing import _state, _write_state
from .pressure_change import (
    _TEMPERATURE_RESOLUTION_K, _check_efficiency, _ideal_gas_cp, _inlet, _isentropic_change, _newton,
    _outlet_pressure, _temperature_at_enthalpy, _without_ideal_gas_cp,
)


class Expander(Equipment):
    """
    Expands a gas stream adiabatically and takes shaft work from it (ideal gas).

    Args:
        name: unit name.
        outlet_pressure: discharge pressure (absolute).
        pressure_ratio: inlet over outlet pressure (at least 1), instead of
            ``outlet_pressure``. Give exactly one of the two.
        efficiency: isentropic efficiency dH / (dH)_S, the work produced over
            the isentropic work, above 0 and at most 1 (Perry's 8th ed.,
            Eq. (4-166)). Required.

    Ports: inlet ``in``, outlet ``out``. The inlet must be a gas whose
    components (pure, or in a ``Mixture``) have ideal-gas heat capacity data.
    An outlet pressure above the inlet's belongs in a ``Compressor``.

    ``simulate()`` returns (and keeps as ``self.data``) the outlet and
    isentropic outlet temperatures, the outlet pressure, the pressure ratio
    (inlet over outlet), the shaft power produced and the isentropic power in
    W (both positive), the isentropic head in J/kg, k = Cp/Cv at the inlet,
    and the dew point of the gas at the outlet pressure. A warning is given
    when the outlet temperature is below that dew point.
    """

    def __init__(self, name: str, outlet_pressure: Optional[Pressure] = None,
                 pressure_ratio: Optional[float] = None, efficiency: Optional[float] = None):
        if (outlet_pressure is None) == (pressure_ratio is None):
            raise ValueError(f"{name}: give either outlet_pressure or pressure_ratio, not both or neither.")
        if outlet_pressure is not None and not isinstance(outlet_pressure, Pressure):
            raise TypeError(f"{name}: outlet_pressure must be a Pressure, not {type(outlet_pressure).__name__}.")
        if pressure_ratio is not None and (
                isinstance(pressure_ratio, bool) or not isinstance(pressure_ratio, (int, float))
                or not isfinite(pressure_ratio) or pressure_ratio < 1.0):
            raise ValueError(
                f"{name}: pressure_ratio is the inlet pressure over the outlet pressure, "
                f"a number of at least 1, not {pressure_ratio!r}."
            )
        if efficiency is None:
            raise ValueError(
                f"{name}: give the efficiency (0 < efficiency <= 1). There is no default; "
                "Perry's gives a range, 0.7 to 0.8 for turbines (8th ed., p. 4-16)."
            )
        super().__init__(name, inlet_names=["in"], outlet_names=["out"])
        self.outlet_pressure = outlet_pressure
        self.pressure_ratio = None if pressure_ratio is None else float(pressure_ratio)
        self.efficiency = _check_efficiency(name, efficiency)
        self.data: Dict = {}

    def simulate(self) -> Dict:
        inlet, species, phase, mass = _inlet(self)
        if phase == "liquid":
            raise ValueError(
                f"{self.name}: stream '{inlet.name}' is a liquid. An expander takes a gas; "
                "let a liquid down through a Valve."
            )
        if phase != "gas":
            raise ValueError(f"{self.name}: stream '{inlet.name}' is {phase}; an expander takes a single-phase gas.")
        missing = _without_ideal_gas_cp(species)
        if missing:
            raise ValueError(
                f"{self.name}: {', '.join(missing)} has no ideal-gas heat capacity data, "
                "which the expander needs."
            )

        t1 = inlet.temperature.to("K").value
        p1 = inlet.pressure.to("Pa").value
        if not (isfinite(p1) and p1 > 0):
            raise ValueError(f"{self.name}: the inlet pressure must be positive, not {p1!r} Pa.")
        if self.outlet_pressure is not None:
            p2 = self.outlet_pressure.to("Pa").value
            if not (isfinite(p2) and p2 > 0):
                raise ValueError(f"{self.name}: the outlet pressure must be positive, not {p2!r} Pa.")
            if p2 > p1:
                raise ValueError(
                    f"{self.name}: the outlet pressure ({p2:.6g} Pa) is above the inlet pressure "
                    f"({p1:.6g} Pa). An expander cannot raise the pressure; that is a Compressor."
                )
        else:
            p2 = p1 / self.pressure_ratio
        eta = self.efficiency

        mw = float(inlet.component.molecular_weight)
        r = R_UNIVERSAL * 1000.0 / mw              # J/kg-K

        cp = _ideal_gas_cp(species, inlet.pressure)
        cp1 = cp(t1)
        k = cp1 / (cp1 - r)

        # Isentropic: integral(Cp/T dT, T1, T2s) = R ln(P2/P1) <= 0, so T2s <= T1
        # and the enthalpy change dh_s is negative or zero.
        t2s, dh_s = _isentropic_change(self._solve, cp, cp1, r, t1, p2 / p1)      # K, J/kg
        dh = eta * dh_s                            # Eq. (4-166)
        t2 = _temperature_at_enthalpy(self._solve, cp, t1, dh, t1 + (t2s - t1) * eta)
        head = max(0.0, -dh_s)                     # J/kg given up along the isentropic path
        work = max(0.0, -dh)                       # J/kg given up: the shaft work produced

        temperature = Temperature(t2, "K")
        pressure = _outlet_pressure(p2, inlet.pressure)
        component = _state(species, temperature, pressure, "gas")
        _write_state(self.outlets["out"], component, temperature, pressure, "gas", mass)
        dew_point = self._dew_point(species, p2)
        below = self._below_dew_point(species, t2, p2)
        if below:
            at = "" if dew_point is None else f" ({Temperature(dew_point, 'K').to('C')})"
            warnings.warn(
                f"{self.name}: the outlet is taken as gas, but at {temperature.to('C')} it is below "
                f"its dew point at {pressure.to('bar')}{at}. Part of it would condense; the power "
                "and the outlet temperature are those of a gas that stays dry.",
                stacklevel=2,
            )

        self.data = {
            "outlet_temperature": temperature,
            "isentropic_outlet_temperature": Temperature(t2s, "K"),
            "outlet_pressure": pressure,
            "pressure_ratio": p1 / p2,
            "mass_flow": MassFlowRate(mass, "kg/s"),
            "molar_flow": MolarFlowRate(mass * 1000.0 / mw, "mol/s"),
            "isentropic_head_j_kg": head,
            "isentropic_power_output_w": mass * head,
            "shaft_power_output_w": mass * work,
            "efficiency": eta,
            "heat_capacity_ratio": k,
            "dew_point_temperature": None if dew_point is None else Temperature(dew_point, "K"),
            "below_dew_point": below,
        }
        return self.data

    def _solve(self, f, dfdt, t: float) -> float:
        """Newton's method, to 1e-9 K or to what ``Temperature`` can resolve."""
        return _newton(self.name, f, dfdt, t, accept_below=_TEMPERATURE_RESOLUTION_K)

    @staticmethod
    def _dew_point(species, p_pa: float) -> Optional[float]:
        """Dew point in K at p_pa (Raoult's law), or None where the gas has none the model can find."""
        try:
            return temperature_at_vapor_fraction(species, p_pa, 1.0)
        except (ValueError, ArithmeticError):
            return None

    @staticmethod
    def _below_dew_point(species, t_k: float, p_pa: float) -> bool:
        """True when a flash at t_k and p_pa (``FlashDrum``'s equilibrium) leaves some liquid."""
        try:
            k = {cls: k_value(cls, t_k, p_pa) for cls in species}
        except (ValueError, ArithmeticError):
            return False
        if any(1.0 + (kv - 1.0) <= 0.0 for kv in k.values()):
            # A vapour pressure of (numerically) zero: that component cannot stay in the gas.
            return True
        return rachford_rice(species, k) < 1.0
