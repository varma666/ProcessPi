"""
ComponentSeparator: a "black box" separator for flowsheets. Each component of
the inlet is split between two outlets by a given fraction.

    from processpi.equipment import ComponentSeparator
    from processpi.units import Temperature

    sep = ComponentSeparator("S-101", {"Benzene": 0.95, "Toluene": 0.05})
    # or, with outlet names, a default for the components not named and
    # outlet temperatures:
    sep = ComponentSeparator(
        "S-101", {"Hydrogen": 0.98}, default_split=0.01,
        outlet_names=("light", "heavy"),
        temperature={"light": Temperature(40, "C")},
    )
    sep.connect_inlet("in", feed)
    sep.connect_outlet("out1", top)        # the fractions go to the first outlet
    sep.connect_outlet("out2", bottom)
    sep.simulate()

It stands for a separation whose result is known or wanted (a recovery, a
purity) before the equipment that achieves it is designed: a membrane, an
absorber, a dryer, a column still to be sized. It is a mass and energy
balance only. How the separation is done is not modelled.

Mass balance. With s_i the split fraction of component i, the first outlet
takes s_i n_i of its molar flow n_i and the second the rest, n_i - s_i n_i,
so every species balances exactly.

State of the outlets. Each outlet has the inlet's temperature and pressure
unless one is given for it. Its phase is found at that state with
``FlashDrum``'s equilibrium (Raoult's law, Rachford-Rice: Perry's Chemical
Engineers' Handbook, 8th ed., Eqs. (13-12) to (13-14), p. 13-15), so an
outlet may be liquid, gas or two-phase; it is written as ``Valve`` writes its
outlet (a two-phase outlet has ``phase`` "two-phase" and its molar vapour
fraction in ``stream.vapor_fraction``). An outlet that receives nothing is
written with zero flow and the inlet's composition, as ``FlashDrum`` writes
an empty outlet.

Energy balance. With several streams, no shaft work and no change of kinetic
or potential energy, the steady-flow energy balance of Perry's 8th ed.,
Eq. (4-150), p. 4-14, leaves the duty as the enthalpy of the outlets less the
enthalpy of the inlet. It is worked out with ``FlashDrum``'s energy balance
(``heat_of_feeds``): ideal mixing and enthalpies that do not depend on
pressure, so the enthalpy of a stream is the sum of its species' enthalpies.
The inlet is therefore taken as two parts, the moles that go to each outlet
(with the inlet's vapour share of each species), and each part is brought to
its outlet's state:

    duty = Q(part 1 -> outlet 1) + Q(part 2 -> outlet 2)

In this model a split into two outlets at the inlet's temperature and in the
inlet's phase takes no heat (there is no heat of mixing to undo). The inlet's
phase is taken as the stream states it, and the outlets' phases are
equilibrium phases: an inlet that is not at equilibrium in its stated phase
(a "gas" below its dew point) shows up in the duty.
"""

import warnings
from math import isfinite
from typing import Dict, Mapping, Optional, Sequence, Union

from ..components.base import Component
from ..components.mixture import Mixture, _component_class, _normalise
from ..units import MassFlowRate, MolarFlowRate, Pressure, Temperature
from .base import Equipment
from .flash import (
    FlashDrum, feed_vapor_moles, heat_of_feeds, k_value, rachford_rice, split_moles,
    write_flashed_outlet,
)
from .mixing import _mass_flow_kg_s, _species


def _fraction(unit: str, label: str, value) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not 0.0 <= value <= 1.0:
        raise ValueError(f"{unit}: {label} must be a number between 0 and 1, not {value!r}.")
    return float(value)


class ComponentSeparator(Equipment):
    """
    Splits each component of one stream between two outlets by a given
    fraction, and reports the duty that the outlets' states need.

    Args:
        name: unit name.
        split_fractions: {component: fraction of it that goes to the first
            outlet}. A component is named as the other units name it (the
            name, ignoring case, spaces and punctuation, or the class name),
            or given as its class or an instance.
        default_split: the fraction to the first outlet for every component
            not in ``split_fractions`` (default 0: they go to the second
            outlet).
        temperature: outlet temperature: one ``Temperature`` for both
            outlets, or {outlet name: Temperature}. Default: the inlet's.
        pressure: outlet pressure, given like ``temperature``. Default: the
            inlet's.
        outlet_names: the two outlet port names (default ``out1``, ``out2``).

    Ports: inlet ``in`` and the two outlets. The inlet needs a component (a
    pure component or a ``Mixture``), a temperature, a pressure and a flow.
    A named component that is not in the inlet is skipped, with a warning.
    """

    def __init__(self, name: str, split_fractions: Mapping, default_split: float = 0.0,
                 temperature: Union[Temperature, Mapping[str, Temperature], None] = None,
                 pressure: Union[Pressure, Mapping[str, Pressure], None] = None,
                 outlet_names: Optional[Sequence[str]] = None):
        if outlet_names is None:
            outlet_names = ("out1", "out2")
        given = outlet_names
        try:
            outlet_names = None if isinstance(given, str) else list(given)
        except TypeError:
            outlet_names = None
        if outlet_names is None or len(outlet_names) != 2 \
                or not all(isinstance(n, str) and n for n in outlet_names) \
                or outlet_names[0] == outlet_names[1]:
            raise ValueError(f"{name}: outlet_names must be two distinct names, not {given!r}.")
        super().__init__(name, inlet_names=["in"], outlet_names=outlet_names)

        if not isinstance(split_fractions, Mapping):
            raise TypeError(
                f"{name}: split_fractions must be a dict {{component: fraction to '{outlet_names[0]}'}}, "
                f"not {type(split_fractions).__name__}."
            )
        # Split fractions by normalised name and by class, with the label the
        # user gave (for messages).
        self._by_name: Dict[str, float] = {}
        self._by_class: Dict[type, float] = {}
        self._labels: Dict = {}
        for key, value in split_fractions.items():
            if isinstance(key, str):
                label, token = key, _normalise(key)
                if not token:
                    raise ValueError(f"{name}: {key!r} is not a component name.")
            else:
                cls = _component_class(key)
                if not (isinstance(cls, type) and issubclass(cls, Component)) or issubclass(cls, Mixture):
                    raise TypeError(
                        f"{name}: split_fractions keys must be component names, classes or instances, not {key!r}."
                    )
                label, token = cls.name, cls
            fraction = _fraction(name, f"the split fraction of {label}", value)
            for other in self._labels:
                if self._same(token, other):
                    raise ValueError(f"{name}: {label} is given two split fractions.")
            self._labels[token] = label
            if isinstance(token, str):
                self._by_name[token] = fraction
            else:
                self._by_class[token] = fraction
        self.default_split = _fraction(name, "default_split", default_split)
        self.temperature = self._per_outlet(name, "temperature", temperature, Temperature, outlet_names)
        self.pressure = self._per_outlet(name, "pressure", pressure, Pressure, outlet_names)
        self.outlet_names = outlet_names
        self.data: Dict = {}

    @staticmethod
    def _tokens(cls: type):
        return {_normalise(cls.name), _normalise(cls.__name__)}

    @classmethod
    def _same(cls, a, b) -> bool:
        """True when two keys (a normalised name or a class each) name the same component."""
        if isinstance(a, str) and isinstance(b, str):
            return a == b
        if isinstance(a, str):
            return a in cls._tokens(b)
        if isinstance(b, str):
            return b in cls._tokens(a)
        return a is b

    @staticmethod
    def _per_outlet(name: str, label: str, value, kind: type, outlet_names) -> Dict:
        """{outlet name: value} from None, one value for both outlets, or a dict by outlet name."""
        if value is None:
            return {}
        if isinstance(value, kind):
            return {port: value for port in outlet_names}
        if not isinstance(value, Mapping):
            raise TypeError(
                f"{name}: {label} must be a {kind.__name__} or a dict {{outlet name: {kind.__name__}}}, "
                f"not {type(value).__name__}."
            )
        for port, item in value.items():
            if port not in outlet_names:
                raise ValueError(f"{name}: {label} is given for '{port}', which is not an outlet ({', '.join(outlet_names)}).")
            if not isinstance(item, kind):
                raise TypeError(f"{name}: {label} of '{port}' must be a {kind.__name__}, not {type(item).__name__}.")
        return dict(value)

    def _split_fraction(self, cls: type) -> float:
        if cls in self._by_class:
            return self._by_class[cls]
        for token in self._tokens(cls):
            if token in self._by_name:
                return self._by_name[token]
        return self.default_split

    def simulate(self) -> Dict:
        feed = self.inlets["in"]
        if feed is None:
            raise ValueError(f"{self.name}: inlet port 'in' is not connected.")
        for port in self.outlet_names:
            if self.outlets[port] is None:
                raise ValueError(f"{self.name}: outlet port '{port}' is not connected.")
        z = _species(feed, self.name)
        if feed.temperature is None or feed.pressure is None:
            raise ValueError(f"{self.name}: stream '{feed.name}' needs a temperature and a pressure.")

        unused = [label for token, label in self._labels.items() if not any(self._same(token, cls) for cls in z)]
        if unused:
            warnings.warn(
                f"{self.name}: {', '.join(unused)} is not in stream '{feed.name}' "
                f"({', '.join(cls.name for cls in z)}); its split fraction is not used.",
                stacklevel=2,
            )

        mw_feed = float(feed.component.molecular_weight)
        mass = _mass_flow_kg_s(feed, mw_feed, self.name)
        if not isfinite(mass) or mass < 0:
            raise ValueError(f"{self.name}: stream '{feed.name}' has mass flow {mass} kg/s.")
        n_total = mass * 1000.0 / mw_feed
        n = {cls: n_total * x for cls, x in z.items()}
        t_in = feed.temperature.to("K").value
        # The inlet's vapour share of each species (per mole of it), so that a
        # stream with no flow still has one.
        vapor_share = feed_vapor_moles(feed, z, dict(z))
        vapor_share = {cls: vapor_share[cls] / z[cls] for cls in z}

        fractions = {cls: self._split_fraction(cls) for cls in z}
        first, second = self.outlet_names
        moles = {first: {cls: fractions[cls] * n[cls] for cls in z}}
        moles[second] = {cls: n[cls] - moles[first][cls] for cls in z}

        duty = 0.0
        results = {}
        for port in self.outlet_names:
            temperature = self.temperature.get(port, feed.temperature)
            pressure = self.pressure.get(port, feed.pressure)
            t_out, p_out = temperature.to("K").value, pressure.to("Pa").value
            if not (isfinite(t_out) and t_out > 0):
                raise ValueError(f"{self.name}: the temperature of '{port}' must be above 0 K, not {t_out!r} K.")
            if not (isfinite(p_out) and p_out > 0):
                raise ValueError(f"{self.name}: the pressure of '{port}' must be positive, not {p_out!r} Pa.")
            n_port = {cls: m for cls, m in moles[port].items() if m > 0}
            n_sum = sum(n_port.values())
            if n_sum > 0:
                z_port = {cls: m / n_sum for cls, m in n_port.items()}
                part, basis = n_port, n_sum
            else:
                # Nothing goes to this outlet: zero flow with the inlet's
                # composition (as FlashDrum writes an empty outlet); its phase
                # is worked out for one mole of that composition.
                z_port, part, basis = dict(z), dict(z), 1.0
            part_vapor_in = {cls: vapor_share[cls] * m for cls, m in part.items()}
            try:
                k = {cls: k_value(cls, t_out, p_out) for cls in z_port}
            except (ValueError, OverflowError, ZeroDivisionError) as exc:
                raise ValueError(
                    f"{self.name}: no equilibrium for '{port}' at {t_out:.2f} K and {p_out:.6g} Pa ({exc})."
                ) from exc
            vapor, liquid = split_moles(part, k, rachford_rice(z_port, k))
            if len(z_port) == 1 and FlashDrum._at_boiling_point(z_port, t_out, p_out):
                # A pure component at its boiling point: every split is in
                # equilibrium (K = 1), so it keeps the vapour share it had in
                # the inlet, as in an isothermal FlashDrum.
                vapor = dict(part_vapor_in)
                liquid = {cls: part[cls] - vapor[cls] for cls in part}
            if n_sum > 0:
                try:
                    duty += heat_of_feeds([(part, part_vapor_in, t_in, feed.pressure)], vapor, t_out)
                except (ValueError, OverflowError, ZeroDivisionError) as exc:
                    raise ValueError(
                        f"{self.name}: the duty to bring '{port}' to {t_out:.2f} K cannot be evaluated ({exc}). "
                        "The energy balance changes a species' phase at the outlet temperature, so a species "
                        "that arrives as a liquid must stay below its critical temperature."
                    ) from exc
            mass_port = sum(m * float(cls.molecular_weight) for cls, m in n_port.items()) / 1000.0
            stream = self.outlets[port]
            phase, psi = write_flashed_outlet(stream, z_port, basis, vapor, liquid,
                                              Temperature(t_out, "K"), Pressure(p_out, "Pa"), mass_port)
            results[port] = {
                "temperature": stream.temperature,
                "pressure": stream.pressure,
                "phase": phase,
                "vapor_fraction": psi,
                "mass_flow": MassFlowRate(mass_port, "kg/s"),
                "molar_flow": MolarFlowRate(n_sum, "mol/s"),
                "composition": dict(stream.components),
            }

        self.data = {
            "split_fractions": {cls.name: fractions[cls] for cls in z},
            "duty_w": duty,
            "temperatures": {port: results[port]["temperature"] for port in self.outlet_names},
            "pressures": {port: results[port]["pressure"] for port in self.outlet_names},
            "phases": {port: results[port]["phase"] for port in self.outlet_names},
            "vapor_fractions": {port: results[port]["vapor_fraction"] for port in self.outlet_names},
            "mass_flows": {port: results[port]["mass_flow"] for port in self.outlet_names},
            "molar_flows": {port: results[port]["molar_flow"] for port in self.outlet_names},
            "compositions": {port: results[port]["composition"] for port in self.outlet_names},
        }
        return self.data
