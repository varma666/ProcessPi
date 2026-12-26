"""
Heater: a one-stream heater or cooler for flowsheets.

    from processpi.equipment import Heater
    from processpi.units import Pressure, Temperature

    heater = Heater("E-101", temperature=Temperature(80, "C"))    # outlet temperature
    # or Heater("E-101", duty_w=5.0e5)                            # 500 kW added
    # or Heater("E-101", vapor_fraction=0.4)                      # 40 % (mole) vaporised
    # or Heater("E-102", duty_w=-2.0e5, pressure_drop=Pressure(0.2, "bar"))   # a cooler
    heater.connect_inlet("in", feed)
    heater.connect_outlet("out", outlet)
    heater.simulate()

The heat exchangers of the package need two process streams and a geometry or
an overall coefficient. This unit is the utility heater or cooler of a
flowsheet: one process stream, and the heat it takes up or gives off. What
supplies or removes the heat (steam, cooling water, a furnace) is not modelled.

One specification fixes the outlet, at the outlet pressure:

* ``temperature``: the outlet temperature. The duty follows.
* ``duty_w``: the heat added, W (negative for a cooler). The outlet temperature
  follows.
* ``vapor_fraction``: the molar vapour fraction V/F of the outlet. 0 is the
  saturated liquid at its bubble point and 1 the saturated vapour at its dew
  point (Perry's Chemical Engineers' Handbook, 8th ed., p. 13-15: the
  temperature at V/F = 0 is the bubble point, the one at V/F = 1 the dew
  point); a value in between is a partial vaporisation or condensation. The
  outlet temperature and the duty follow.

With one stream in and one out, no shaft work and no change of kinetic or
potential energy, the steady-flow energy balance of Perry's 8th ed.,
Eq. (4-155), p. 4-15 (dH + du^2/2 + g dz = Q + Ws) leaves Q = dH: the duty is
the enthalpy the stream gains. Perry's p. 13-16 says the same of a flash: "a
heat exchanger must be added before, after, or in place of the valve with the
required heat duty being calculated from an energy balance".

That enthalpy change is ``FlashDrum``'s energy balance (``heat_of_feeds``):
ideal mixing, enthalpies that do not depend on pressure, each species heated
or cooled in its inlet phase by its own heat capacity, and the moles that
change phase taking up or giving off their heat of vaporisation at the outlet
temperature. The equilibrium is Raoult's law with the Rachford-Rice equation
(Perry's Eqs. (13-12) to (13-14)), and a given duty is solved with
``solve_flash``. So a ``Heater`` followed by a ``FlashDrum`` at the heater
outlet's state gives the split of one ``FlashDrum`` with the heater's duty,
and that second drum needs no heat.

The outlet is one stream, written as ``Valve`` writes its outlet. When it is
two-phase its ``phase`` is "two-phase" and its molar vapour fraction is kept
on it as ``stream.vapor_fraction``.

A pure component boils at one temperature, where every vapour fraction is in
equilibrium. With a duty given it stays at its boiling point while the duty
lies between "all liquid" and "all vapour" there (``solve_flash``). With its
boiling point given as the outlet temperature (to 1e-3 K) it keeps the vapour
fraction it arrives with, as an isothermal ``FlashDrum`` does: give
``vapor_fraction`` to set it.

The pressure only moves the equilibrium: the enthalpies do not depend on it,
so a pressure drop by itself changes the duty only through the bubble and dew
points.
"""

from math import isfinite
from typing import Dict, Optional

from ..units import HeatFlow, MolarFlowRate, Pressure, Temperature
from .base import Equipment
from .flash import (
    FlashDrum, critical_temperature_k, feed_vapor_moles, heat_of_feeds, k_value, rachford_rice,
    solve_flash, split_moles, temperature_at_vapor_fraction, write_flashed_outlet,
)
from .mixing import _mass_flow_kg_s, _species


class Heater(Equipment):
    """
    One-stream heater or cooler: the outlet is fixed by its temperature, by
    the duty or by its vapour fraction, and the other two follow from the
    energy balance.

    Args:
        name: unit name.
        temperature: outlet temperature.
        duty_w: heat added to the stream, W (negative to remove heat). A
            ``HeatFlow`` (heat added) is also accepted.
        vapor_fraction: molar vapour fraction of the outlet, 0 to 1 (0: at its
            bubble point, 1: at its dew point).
        pressure: outlet pressure. Default: the inlet pressure.
        pressure_drop: pressure drop across the unit, instead of ``pressure``.

    Give exactly one of ``temperature``, ``duty_w`` and ``vapor_fraction``.

    Ports: inlet ``in``, outlet ``out``. The inlet needs a component (a pure
    component or a ``Mixture``), a temperature, a pressure and a flow.
    """

    def __init__(self, name: str, temperature: Optional[Temperature] = None, duty_w=None,
                 vapor_fraction: Optional[float] = None, pressure: Optional[Pressure] = None,
                 pressure_drop: Optional[Pressure] = None):
        super().__init__(name, inlet_names=["in"], outlet_names=["out"])
        given = [label for label, value in (("temperature", temperature), ("duty_w", duty_w),
                                            ("vapor_fraction", vapor_fraction)) if value is not None]
        if len(given) != 1:
            raise ValueError(
                f"{name}: give exactly one of temperature, duty_w and vapor_fraction "
                f"({', '.join(given) if given else 'none'} given)."
            )
        if temperature is not None and not isinstance(temperature, Temperature):
            raise TypeError(f"{name}: temperature must be a Temperature, not {type(temperature).__name__}.")
        if isinstance(duty_w, HeatFlow):
            duty_w = duty_w.to("W").value
        if duty_w is not None:
            if isinstance(duty_w, bool) or not isinstance(duty_w, (int, float)) or not isfinite(duty_w):
                raise ValueError(f"{name}: duty_w must be a finite number of watts, not {duty_w!r}.")
            duty_w = float(duty_w)
        if vapor_fraction is not None:
            if (isinstance(vapor_fraction, bool) or not isinstance(vapor_fraction, (int, float))
                    or not 0.0 <= vapor_fraction <= 1.0):
                raise ValueError(f"{name}: vapor_fraction must be a number between 0 and 1, not {vapor_fraction!r}.")
            vapor_fraction = float(vapor_fraction)
        if pressure is not None and pressure_drop is not None:
            raise ValueError(f"{name}: give the outlet pressure or the pressure drop, not both.")
        for value, label in ((pressure, "pressure"), (pressure_drop, "pressure_drop")):
            if value is not None and not isinstance(value, Pressure):
                raise TypeError(f"{name}: {label} must be a Pressure, not {type(value).__name__}.")
        self.specification = given[0]
        self.temperature = temperature
        self.duty_w = duty_w
        self.vapor_fraction = vapor_fraction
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
        elif self.pressure_drop is not None:
            p_out = p_in - self.pressure_drop.to("Pa").value
        else:
            p_out = p_in
        if not (isfinite(p_out) and p_out > 0):
            raise ValueError(f"{self.name}: the outlet pressure must be positive, not {p_out!r} Pa.")
        if p_out > p_in * (1.0 + 1e-12):
            raise ValueError(
                f"{self.name}: the outlet pressure {p_out:.6g} Pa is above the inlet's {p_in:.6g} Pa; "
                "a heater or cooler cannot raise the pressure (use a Pump or a Compressor)."
            )
        p_outlet = Pressure(p_out, "Pa")

        mw_feed = float(feed.component.molecular_weight)
        mass = _mass_flow_kg_s(feed, mw_feed, self.name)
        if not isfinite(mass) or mass < 0:
            raise ValueError(f"{self.name}: stream '{feed.name}' has mass flow {mass} kg/s.")
        n_total = mass * 1000.0 / mw_feed
        # A stream with no flow is still given its outlet state: the split is
        # then worked out for one mole of it, and the flows written are zero.
        basis = n_total if n_total > 0 else 1.0
        n = {cls: basis * x for cls, x in z.items()}

        t_in = feed.temperature.to("K").value
        vapor_in = feed_vapor_moles(feed, z, n)
        feeds = [(n, vapor_in, t_in, feed.pressure)]

        if self.specification == "duty_w" and n_total > 0:
            t_out, k, vapor, liquid = solve_flash(self.name, z, n, feeds, p_out, self.duty_w, t_in)
        elif self.specification == "vapor_fraction":
            t_out, k, vapor, liquid = self._at_vapor_fraction(z, n, p_out)
        else:
            if self.specification == "duty_w":
                if self.duty_w != 0.0:
                    raise ValueError(
                        f"{self.name}: stream '{feed.name}' has no flow, so it cannot take up "
                        f"a duty of {self.duty_w:.6g} W."
                    )
                t_out = t_in
            else:
                t_out = self.temperature.to("K").value
            k, vapor, liquid = self._at_temperature(z, n, vapor_in, t_out, p_out)

        try:
            duty = heat_of_feeds(feeds, vapor, t_out) if n_total > 0 else 0.0
        except (ValueError, OverflowError, ZeroDivisionError) as exc:
            message = f"{self.name}: the duty to reach {t_out:.2f} K cannot be evaluated ({exc})"
            # The balance heats a species that arrives as a liquid to the
            # outlet temperature as a liquid and vaporises it there, so that
            # temperature must be below its critical temperature.
            past = [cls.name for cls in z
                    if vapor_in[cls] < n[cls] and t_out >= critical_temperature_k(cls) - 1e-3]
            if past:
                message += (
                    f". Liquid in the feed ({', '.join(past)}) cannot be taken to or past its critical "
                    "temperature in one step: the energy balance changes a species' phase at the outlet "
                    "temperature. Vaporise it first (vapor_fraction=1) and superheat the vapour in a "
                    "second Heater."
                )
            raise ValueError(message) from exc

        temperature = Temperature(t_out, "K")
        phase, psi = write_flashed_outlet(self.outlets["out"], z, basis, vapor, liquid,
                                          temperature, p_outlet, mass)
        n_v = sum(vapor.values()) if n_total > 0 else 0.0

        self.data = {
            "specification": self.specification,
            "duty_w": duty,
            "inlet_temperature": feed.temperature,
            "temperature": temperature,
            "inlet_pressure": feed.pressure,
            "pressure": p_outlet,
            "pressure_drop": Pressure(p_in - p_out, "Pa"),
            "phase": phase,
            "vapor_fraction": psi,
            "vapor_molar_flow": MolarFlowRate(n_v, "mol/s"),
            "k_values": {cls.name: kv for cls, kv in k.items()},
        }
        return self.data

    def _at_temperature(self, z, n, vapor_in, t_out: float, p_out: float):
        """K values and species mol/s in (vapour, liquid) at a given outlet temperature."""
        if not (isfinite(t_out) and t_out > 0):
            raise ValueError(f"{self.name}: the outlet temperature must be above 0 K, not {t_out!r} K.")
        try:
            k = {cls: k_value(cls, t_out, p_out) for cls in z}
        except (ValueError, OverflowError, ZeroDivisionError) as exc:
            raise ValueError(f"{self.name}: no equilibrium at {t_out:.2f} K and {p_out:.6g} Pa ({exc}).") from exc
        vapor, liquid = split_moles(n, k, rachford_rice(z, k))
        if len(z) == 1 and FlashDrum._at_boiling_point(z, t_out, p_out):
            # At a pure component's boiling point every split is in equilibrium
            # (K = 1): the temperature does not fix it, so the stream keeps the
            # split it arrives with, as in an isothermal FlashDrum.
            vapor = dict(vapor_in)
            liquid = {cls: n[cls] - vapor[cls] for cls in n}
        return k, vapor, liquid

    def _at_vapor_fraction(self, z, n, p_out: float):
        """Outlet temperature (K), K values and species mol/s in (vapour, liquid) at a given vapour fraction."""
        psi = self.vapor_fraction
        try:
            t_out = temperature_at_vapor_fraction(z, p_out, psi)
        except ValueError as exc:
            raise ValueError(
                f"{self.name}: the stream cannot have a vapour fraction of {psi:g} at {p_out:.6g} Pa ({exc})"
            ) from exc
        k = {cls: k_value(cls, t_out, p_out) for cls in z}
        if len(z) == 1:
            # A pure component at its boiling point: K = 1, any split.
            (cls,) = z
            found = abs(k[cls] - 1.0) <= 1e-3
            vapor = {cls: n[cls] * psi}
            liquid = {cls: n[cls] - vapor[cls]}
        else:
            found = not 0.0 < psi < 1.0 or abs(rachford_rice(z, k) - psi) <= 1e-3
            vapor, liquid = split_moles(n, k, psi)
        if not found:
            # The search stopped where a K value jumps to infinity (a critical
            # temperature), not on a state with this vapour fraction.
            raise ValueError(
                f"{self.name}: the stream cannot have a vapour fraction of {psi:g} at {p_out:.6g} Pa: "
                f"the search ends at a component's critical temperature ({t_out:.2f} K), not at a "
                "two-phase state. The pressure is too high for that split."
            )
        return t_out, k, vapor, liquid
