"""
Valve: an adiabatic pressure letdown (throttling valve) for flowsheets.

    from processpi.equipment import Valve
    from processpi.units import Pressure

    valve = Valve("PV-101", pressure=Pressure(1, "atm"))      # outlet pressure
    # or Valve("PV-101", pressure_drop=Pressure(2, "bar"))
    valve.connect_inlet("in", feed)
    valve.connect_outlet("out", outlet)
    valve.simulate()

No heat and no work cross a valve, so the outlet carries the inlet's enthalpy.
Perry's Chemical Engineers' Handbook, 8th ed., p. 13-16 ("Adiabatic Flash")
writes the energy balance of Eq. (13-17) around a valve and the flash drum
after it combined; with no heat added in the drum, the valve outlet is already
that equilibrium state. The outlet is found with ``FlashDrum``'s energy balance
and solver (``solve_flash``) at a duty of zero: a liquid let down below its
bubble point partly vaporises and cools.

The model's enthalpies do not depend on pressure (ideal gas, and liquids taken
as incompressible, as in ``Mixer`` and ``FlashDrum``). A stream that stays
single-phase therefore leaves at its inlet temperature: the Joule-Thomson
cooling of a real gas is not modelled.

The outlet is one stream. When it is two-phase its ``phase`` is "two-phase"
and its molar vapour fraction is kept on it as ``stream.vapor_fraction``, so a
``FlashDrum`` after the valve splits it as the valve left it. That matters for
a pure component, whose K value is exactly 1 at its boiling point, so flashing
it again at its own temperature and pressure cannot recover the split.
"""

from math import isfinite
from typing import Dict, Optional

from ..units import MolarFlowRate, Pressure, Temperature
from .base import Equipment
from .flash import feed_vapor_moles, solve_flash, write_flashed_outlet
from .mixing import _mass_flow_kg_s, _species


class Valve(Equipment):
    """
    Adiabatic pressure letdown: the outlet has the inlet's enthalpy at the
    lower pressure, flashed if it crosses its bubble point.

    Args:
        name: unit name.
        pressure: outlet pressure.
        pressure_drop: pressure drop across the valve. Give this or
            ``pressure``, not both.

    Ports: inlet ``in``, outlet ``out``. The inlet needs a component (a pure
    component or a ``Mixture``), a temperature, a pressure and a flow.
    """

    def __init__(self, name: str, pressure: Optional[Pressure] = None,
                 pressure_drop: Optional[Pressure] = None):
        super().__init__(name, inlet_names=["in"], outlet_names=["out"])
        if (pressure is None) == (pressure_drop is None):
            raise ValueError(f"{name}: give the outlet pressure or the pressure drop (one of them).")
        for value, label in ((pressure, "pressure"), (pressure_drop, "pressure_drop")):
            if value is not None and not isinstance(value, Pressure):
                raise TypeError(f"{name}: {label} must be a Pressure, not {type(value).__name__}.")
        self.pressure = pressure
        self.pressure_drop = pressure_drop
        self.data: Dict = {}

    def simulate(self) -> Dict:
        feed = self.inlets["in"]
        if feed is None:
            raise ValueError(f"{self.name}: inlet port 'in' is not connected.")
        if self.outlets["out"] is None:
            raise ValueError(f"{self.name}: outlet port 'out' is not connected.")
        z = _species(feed, self.name)
        if feed.temperature is None or feed.pressure is None:
            raise ValueError(f"{self.name}: stream '{feed.name}' needs a temperature and a pressure.")

        p_in = feed.pressure.to("Pa").value
        if self.pressure is not None:
            p_out = self.pressure.to("Pa").value
        else:
            p_out = p_in - self.pressure_drop.to("Pa").value
        if not (isfinite(p_out) and p_out > 0):
            raise ValueError(f"{self.name}: the outlet pressure must be positive, not {p_out!r} Pa.")
        if p_out > p_in * (1.0 + 1e-12):
            raise ValueError(
                f"{self.name}: the outlet pressure {p_out:.6g} Pa is above the inlet's {p_in:.6g} Pa; "
                "a valve cannot raise the pressure."
            )
        p_drum = Pressure(p_out, "Pa")

        mw_feed = float(feed.component.molecular_weight)
        mass = _mass_flow_kg_s(feed, mw_feed, self.name)
        if not isfinite(mass) or mass < 0:
            raise ValueError(f"{self.name}: stream '{feed.name}' has mass flow {mass} kg/s.")
        n_total = mass * 1000.0 / mw_feed
        n = {cls: n_total * x for cls, x in z.items()}

        t_in = feed.temperature.to("K").value
        feeds = [(n, feed_vapor_moles(feed, z, n), t_in, feed.pressure)]
        t_out, k, vapor, liquid = solve_flash(self.name, z, n, feeds, p_out, 0.0, t_in)

        temperature = Temperature(t_out, "K")
        phase, psi = write_flashed_outlet(self.outlets["out"], z, n_total, vapor, liquid,
                                          temperature, p_drum, mass)
        n_v = sum(vapor.values())

        self.data = {
            "inlet_pressure": feed.pressure,
            "pressure": p_drum,
            "pressure_drop": Pressure(p_in - p_out, "Pa"),
            "inlet_temperature": feed.temperature,
            "temperature": temperature,
            "phase": phase,
            "vapor_fraction": psi,
            "vapor_molar_flow": MolarFlowRate(n_v, "mol/s"),
            "k_values": {cls.name: kv for cls, kv in k.items()},
        }
        return self.data
