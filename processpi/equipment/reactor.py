"""
ConversionReactor: a stoichiometric reactor for flowsheets. Each reaction is
given by its stoichiometry, the fraction of a key reactant that reacts and its
heat of reaction. No kinetics and no equilibrium: what reacts is an input.

    from processpi.equipment import ConversionReactor, Reaction
    from processpi.units import Temperature

    hda = Reaction(
        {"Toluene": -1, "Hydrogen": -1, "Benzene": 1, "Methane": 1},   # - reactants, + products
        key="Toluene", conversion=0.75,
        heat_of_reaction_j_mol=-41.81e3,       # per mole of reaction, at 25 C, all gases
    )
    reactor = ConversionReactor("R-101", hda, duty_w=0.0)             # adiabatic
    # or ConversionReactor("R-101", [hda, side], temperature=Temperature(650, "C"))
    reactor.connect_inlet("in", feed)
    reactor.connect_outlet("out", outlet)
    reactor.simulate()

Mole balance. The stoichiometric numbers nu_i are negative for a reactant and
positive for a product, and every reaction j has a reaction coordinate (extent)
xi_j, in mol/s here: Perry's Chemical Engineers' Handbook, 8th ed., p. 4-35,
Eqs. (4-357) to (4-361),

    n_i = n_i0 + sum_j nu_ij xi_j                                   (4-361)

The extent follows from the conversion X of the key reactant, the moles of it
converted per mole of it fed (Perry's p. 7-7, Eqs. (7-20) and (7-23)):

    xi = X n_key / |nu_key|

Several reactions run IN SERIES, in the order given: the conversion of each
one applies to the amount of its key that the reactions before it have left
(or made). Two reactions that share a key, A -> B taking 70 % of the feed's A
and A -> C taking 20 % of it, are therefore given as X1 = 0.7 and
X2 = 0.2 / (1 - 0.7). Perry's p. 7-7: with reactants that take part in more
than one reaction "it is necessary to calculate the concentration as the
reactions proceed to determine which reactant is consumed first". A reaction
that would need more of another reactant than the stream has at that point is
refused, and the message names that limiting reactant (Perry's Eq. (7-21)).
Products that are not in the feed are added to the outlet.

Mass balance. Components carry no formulas here, so the elements cannot be
counted. The mass can: sum_i nu_i M_i must be zero. The molecular weights are
rounded to three decimals, which leaves up to about 4e-5 of the reacting mass
in a balanced reaction (2.1e-5 for the reaction above); a missing hydrogen
atom is 1e-3 of it even when a kilogram reacts per mole of reaction. A
``Reaction`` whose stoichiometry is off by more than ``MASS_BALANCE_TOLERANCE``
(1e-3 of the mass of its reactants) is refused. The outlet's mass flow is the
sum of its species' molar flows times their molecular weights, so it differs
from the inlet's by that rounding: ``data["mass_imbalance_kg_s"]``.

Heat of reaction: THE CONVENTION. ``heat_of_reaction_j_mol`` is the standard
heat of reaction, Perry's Eq. (4-366), p. 4-36 (also Eq. (7-10), p. 7-6),

    dH_j = sum_i nu_ij H_i

in J PER MOLE OF REACTION AS WRITTEN (Perry's "mole of reaction": a change of
the reaction coordinate of 1 mol, in which nu_i mol of every species react),
negative for an exothermic reaction. It is per mole of the key only when the
key's stoichiometric number is -1, and doubling every stoichiometric number
doubles it. It must be given AT THE REACTOR'S ``reference_temperature``
(default 25 C) WITH EVERY SPECIES IN ITS ``reference_phase`` (default: every
species an ideal gas, the state of the "ideal gas enthalpy of formation" of
Perry's Table 2-179). Perry's p. 7-6: the heat of reaction "depends upon
temperature and the phases of the reactants and product". Components carry no
enthalpies of formation, so the unit cannot work it out.

Energy balance. With no shaft work and no change of kinetic or potential
energy, Perry's steady-flow balance, Eq. (4-150), p. 4-14, leaves the duty as
the enthalpy of the outlet less that of the inlet, enthalpies of formation
included. Take H_i0 as the enthalpy of species i in its reference phase at
the reference temperature, add and subtract it, and use Eqs. (4-361) and
(4-366):

    Q = sum_i n_out,i H_i(out) - sum_i n_in,i H_i(in)
      = sum_i n_in,i [H_i0 - H_i(in)]            feed to the reference state
        + sum_j xi_j dH_j                        reaction at the reference state
        + sum_i n_out,i [H_i(out) - H_i0]        products to the outlet state

The moles of a species that go through unreacted, u_i = min(n_in,i, n_out,i),
appear in the first and the third sum, and their H_i0 cancels. With
c_i = n_in,i - u_i (net consumed) and g_i = n_out,i - u_i (net formed):

    Q = sum_i c_i [H_i0 - H_i(in)]               (1) what reacts, to the reference state
        + sum_j xi_j dH_j                        (2)
        + sum_i u_i [H_i(out) - H_i(in)]         (3) what does not react, inlet to outlet
        + sum_i g_i [H_i(out) - H_i0]            (4) what is formed, reference to outlet

For exact enthalpies the two forms are the same number. The unit evaluates
the second, with ``FlashDrum``'s energy balance (``heat_of_feeds``) for the
three enthalpy differences:

* (1) is ``heat_of_feeds`` for the consumed moles, from the inlet temperature
  and their inlet phase to the reference temperature and reference phase;
* (3) + (4) is one ``heat_of_feeds`` call with two "feeds" that end at the
  outlet state: the unreacted moles at the inlet temperature in their inlet
  phase, and the moles formed at the reference temperature in their reference
  phase.

``heat_of_feeds`` heats each species in the phase it starts in and changes its
phase at the temperature it ends at, with ideal mixing and enthalpies that do
not depend on pressure. Its heat capacities and heats of vaporisation are
separate correlations, so a detour through a phase change does not cancel
exactly. That is why the second form is used: material that does not react is
not taken through the reference state. A reactor in which nothing reacts
(conversion 0) is then exactly a ``Heater``, and for a gas-phase reaction with
gas reference phases both forms are the same integrals of the heat
capacities. The heat of reaction at another temperature that this implies is
Perry's Eq. (7-11), p. 7-7: dH(T) = dH(T0) + integral of sum_i nu_i cp_i dT.

One of two specifications closes the balance, as in ``Heater``:

* ``temperature``: the outlet temperature. The duty follows.
* ``duty_w``: the heat added, W (negative when heat is removed, 0 for an
  adiabatic reactor). The outlet temperature follows: terms (1) and (2) do
  not depend on it, so ``solve_flash`` finds the temperature at which (3) +
  (4) equals the duty less (1) and (2).

The outlet is flashed at its temperature and pressure (Raoult's law and the
Rachford-Rice equation, Perry's Eqs. (13-12) to (13-14), p. 13-15) and written
as ``Valve`` writes its outlet: it may be liquid, gas or two-phase, and then
its molar vapour fraction is kept as ``stream.vapor_fraction``.
"""

import warnings
from functools import lru_cache
from math import isfinite
from typing import Dict, List, Mapping, Optional, Sequence, Union

from ..components.base import Component
from ..components.mixture import Mixture, _component_class, _normalise
from ..units import HeatFlow, MassFlowRate, MolarFlowRate, Pressure, Temperature
from .base import Equipment
from .flash import (
    FlashDrum, critical_temperature_k, feed_vapor_moles, heat_of_feeds, k_value, rachford_rice,
    solve_flash, split_moles, write_flashed_outlet,
)
from .mixing import _GAS_PHASES, _mass_flow_kg_s, _species

# A stoichiometry is refused when sum(nu_i M_i) exceeds this fraction of the
# mass of its reactants. The molecular weights carry three decimals: balanced
# reactions among the package's components close to 4e-5 or better (benzene to
# cyclohexane 3.6e-5, ammonia synthesis 2.9e-5, toluene hydrodealkylation
# 2.1e-5), and a single missing hydrogen atom (1.008 g/mol) is 1e-3 of a
# kilogram of reactants.
MASS_BALANCE_TOLERANCE = 1e-3

# A reactant may be short by this fraction of what a reaction needs (rounding
# of the stoichiometric ratios) before the conversion is refused.
_SHORTFALL = 1e-12


@lru_cache(maxsize=None)
def _library() -> Dict[str, tuple]:
    """{normalised name or class name: component classes} for the components of the package."""
    from .. import components

    found: Dict[str, list] = {}
    for attribute in dir(components):
        cls = getattr(components, attribute)
        if not (isinstance(cls, type) and issubclass(cls, Component)) or cls is Component \
                or issubclass(cls, Mixture) or not isinstance(getattr(cls, "name", None), str):
            continue
        for token in {_normalise(cls.name), _normalise(cls.__name__)}:
            if token and cls not in found.setdefault(token, []):
                found[token].append(cls)
    library = {}
    for token, classes in found.items():
        # A deprecated alias is a subclass of the component it stands for.
        library[token] = tuple(c for c in classes
                               if not any(c is not other and issubclass(c, other) for other in classes))
    return library


def _resolve(owner: str, what: str, key) -> type:
    """The component class a key stands for: a class, an instance, or a name of a component of the package."""
    if isinstance(key, str):
        token = _normalise(key)
        classes = _library().get(token, ()) if token else ()
        if len(classes) == 1:
            return classes[0]
        if not classes:
            raise ValueError(
                f"{owner}: {what} {key!r} is not the name of a component of the package. "
                "Give its name as the other units take it (ignoring case, spaces and punctuation), "
                "or the component class."
            )
        raise ValueError(
            f"{owner}: {what} {key!r} names more than one component "
            f"({', '.join(c.__name__ for c in classes)}); give the component class."
        )
    cls = _component_class(key)
    if not (isinstance(cls, type) and issubclass(cls, Component)) or issubclass(cls, Mixture) \
            or cls is Component:
        raise TypeError(f"{owner}: {what} must be a component name, class or instance, not {key!r}.")
    return cls


def _number(owner: str, label: str, value) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not isfinite(value):
        raise ValueError(f"{owner}: {label} must be a finite number, not {value!r}.")
    return float(value)


def _phase(owner: str, label: str, value) -> str:
    """'gas' or 'liquid' from a phase name."""
    if isinstance(value, str):
        name = value.strip().lower()
        if name in _GAS_PHASES:
            return "gas"
        if name == "liquid":
            return "liquid"
    raise ValueError(f"{owner}: {label} must be 'gas' or 'liquid', not {value!r}.")


class Reaction:
    """
    One reaction of a ``ConversionReactor``.

    Args:
        stoichiometry: {component: stoichiometric number}, negative for a
            reactant and positive for a product (Perry's 8th ed., Eq. (4-357)):
            ``{"Toluene": -1, "Hydrogen": -1, "Benzene": 1, "Methane": 1}``.
            A component is a name of a component of the package (ignoring
            case, spaces and punctuation, or its class name), its class or an
            instance.
        key: the reactant the conversion refers to.
        conversion: the fraction of the key that reacts, 0 to 1 (Perry's
            Eq. (7-20)), of the amount the reactor holds when this reaction
            starts.
        heat_of_reaction_j_mol: the heat of reaction in J per mole of reaction
            as written (the stoichiometric numbers above, in moles), negative
            when heat is given off, at the reactor's reference temperature and
            reference phases. Give 0.0 for a reaction without a heat effect.
        name: a label for messages. Default: the reaction as an equation.

    The stoichiometry must conserve mass: ``mass_imbalance`` (sum of nu_i M_i,
    g per mole of reaction) may not exceed ``MASS_BALANCE_TOLERANCE`` (1e-3)
    of the mass of the reactants.
    """

    def __init__(self, stoichiometry: Mapping, key, conversion: float, heat_of_reaction_j_mol: float,
                 name: Optional[str] = None):
        owner = f"Reaction {name!r}" if name else "Reaction"
        if not isinstance(stoichiometry, Mapping):
            raise TypeError(
                f"{owner}: stoichiometry must be a dict {{component: stoichiometric number}}, "
                f"not {type(stoichiometry).__name__}."
            )
        numbers: Dict[type, float] = {}
        for component, nu in stoichiometry.items():
            cls = _resolve(owner, "the component", component)
            nu = _number(owner, f"the stoichiometric number of {cls.name}", nu)
            if nu == 0.0:
                raise ValueError(
                    f"{owner}: the stoichiometric number of {cls.name} is zero; leave out a component "
                    "that does not react."
                )
            if cls in numbers:
                raise ValueError(f"{owner}: {cls.name} is given two stoichiometric numbers.")
            numbers[cls] = nu
        if not any(nu < 0 for nu in numbers.values()) or not any(nu > 0 for nu in numbers.values()):
            raise ValueError(
                f"{owner}: a reaction needs at least one reactant (a negative stoichiometric number) "
                "and one product (a positive one)."
            )
        self.stoichiometry: Dict[type, float] = numbers

        key_cls = _resolve(owner, "the key", key)
        if numbers.get(key_cls, 0.0) >= 0:
            reactants = ", ".join(cls.name for cls, nu in numbers.items() if nu < 0)
            raise ValueError(f"{owner}: the key {key_cls.name} is not a reactant of the reaction ({reactants}).")
        self.key: type = key_cls

        if isinstance(conversion, bool) or not isinstance(conversion, (int, float)) \
                or not 0.0 <= conversion <= 1.0:
            raise ValueError(f"{owner}: conversion must be a number between 0 and 1, not {conversion!r}.")
        self.conversion = float(conversion)

        if isinstance(heat_of_reaction_j_mol, bool) or not isinstance(heat_of_reaction_j_mol, (int, float)) \
                or not isfinite(heat_of_reaction_j_mol):
            raise ValueError(
                f"{owner}: heat_of_reaction_j_mol must be a finite number of J per mole of reaction, "
                f"not {heat_of_reaction_j_mol!r}."
            )
        self.heat_of_reaction_j_mol = float(heat_of_reaction_j_mol)
        self.name = name if name else self.equation

        # Mass balance of the stoichiometry, from the molecular weights.
        self.reactant_mass = sum(-nu * float(cls.molecular_weight) for cls, nu in numbers.items() if nu < 0)
        self.mass_imbalance = sum(nu * float(cls.molecular_weight) for cls, nu in numbers.items())
        if abs(self.mass_imbalance) > MASS_BALANCE_TOLERANCE * self.reactant_mass:
            product_mass = self.reactant_mass + self.mass_imbalance
            weights = ", ".join(f"{cls.name} {float(cls.molecular_weight):g}" for cls in numbers)
            raise ValueError(
                f"{owner}: {self.equation} does not conserve mass: {self.reactant_mass:.6g} g of reactants "
                f"give {product_mass:.6g} g of products per mole of reaction "
                f"({self.mass_imbalance / self.reactant_mass:+.3%}; molecular weights: {weights}). "
                "Check the stoichiometric numbers."
            )

    @property
    def equation(self) -> str:
        """The reaction as text: ``Toluene + Hydrogen -> Benzene + Methane``."""
        def side(sign: float) -> str:
            terms = []
            for cls, nu in self.stoichiometry.items():
                if nu * sign > 0:
                    terms.append(cls.name if abs(nu) == 1 else f"{abs(nu):g} {cls.name}")
            return " + ".join(terms)
        return f"{side(-1.0)} -> {side(1.0)}"

    def __repr__(self) -> str:
        return (f"<Reaction {self.equation}, {self.conversion:g} of {self.key.name}, "
                f"{self.heat_of_reaction_j_mol:g} J/mol>")


class ConversionReactor(Equipment):
    """
    Stoichiometric reactor: given conversions fix the outlet composition, and
    the outlet temperature or the duty closes the energy balance.

    Args:
        name: unit name.
        reactions: a ``Reaction`` or a list of them. Several reactions run in
            series, in the order given: each conversion applies to what the
            reactions before it have left of its key.
        temperature: outlet temperature. The duty follows.
        duty_w: heat added, W (negative to remove heat, 0 for an adiabatic
            reactor). A ``HeatFlow`` (heat added) is also accepted. The outlet
            temperature follows.
        pressure: outlet pressure. Default: the inlet pressure.
        pressure_drop: pressure drop across the unit, instead of ``pressure``.
        reference_temperature: the temperature at which every heat of
            reaction is given. Default 25 C.
        reference_phase: the phase each species is in at the reference
            temperature in the heats of reaction given: "gas" (default, the
            ideal gas) or "liquid" for every species, or
            ``{component: phase}`` for those that are not a gas there
            (``{"Water": "liquid"}``).

    Give exactly one of ``temperature`` and ``duty_w``.

    Ports: inlet ``in``, outlet ``out``. The inlet needs a component (a pure
    component or a ``Mixture``), a temperature, a pressure and a flow.
    """

    def __init__(self, name: str, reactions: Union[Reaction, Sequence[Reaction]],
                 temperature: Optional[Temperature] = None, duty_w=None,
                 pressure: Optional[Pressure] = None, pressure_drop: Optional[Pressure] = None,
                 reference_temperature: Optional[Temperature] = None,
                 reference_phase: Union[str, Mapping] = "gas"):
        super().__init__(name, inlet_names=["in"], outlet_names=["out"])
        if isinstance(reactions, Reaction):
            reactions = [reactions]
        try:
            reactions = None if isinstance(reactions, (str, Mapping)) else list(reactions)
        except TypeError:
            reactions = None
        if not reactions or not all(isinstance(r, Reaction) for r in reactions):
            raise TypeError(f"{name}: reactions must be a Reaction or a list of Reaction objects.")
        self.reactions: List[Reaction] = reactions

        given = [label for label, value in (("temperature", temperature), ("duty_w", duty_w))
                 if value is not None]
        if len(given) != 1:
            raise ValueError(
                f"{name}: give exactly one of temperature and duty_w "
                f"({', '.join(given) if given else 'none'} given; duty_w=0 is an adiabatic reactor)."
            )
        if temperature is not None and not isinstance(temperature, Temperature):
            raise TypeError(f"{name}: temperature must be a Temperature, not {type(temperature).__name__}.")
        if isinstance(duty_w, HeatFlow):
            duty_w = duty_w.to("W").value
        if duty_w is not None:
            if isinstance(duty_w, bool) or not isinstance(duty_w, (int, float)) or not isfinite(duty_w):
                raise ValueError(f"{name}: duty_w must be a finite number of watts, not {duty_w!r}.")
            duty_w = float(duty_w)
        if pressure is not None and pressure_drop is not None:
            raise ValueError(f"{name}: give the outlet pressure or the pressure drop, not both.")
        for value, label in ((pressure, "pressure"), (pressure_drop, "pressure_drop")):
            if value is not None and not isinstance(value, Pressure):
                raise TypeError(f"{name}: {label} must be a Pressure, not {type(value).__name__}.")

        if reference_temperature is None:
            reference_temperature = Temperature(25, "C")
        elif not isinstance(reference_temperature, Temperature):
            raise TypeError(
                f"{name}: reference_temperature must be a Temperature, not {type(reference_temperature).__name__}."
            )
        t_ref = reference_temperature.to("K").value
        if not (isfinite(t_ref) and t_ref > 0):
            raise ValueError(f"{name}: the reference temperature must be above 0 K, not {t_ref!r} K.")

        # Reference phase of each species: one phase for all, or by component
        # with "gas" for those not named.
        self._reference_default = "gas"
        self._reference_by_class: Dict[type, str] = {}
        if isinstance(reference_phase, Mapping):
            for component, phase in reference_phase.items():
                cls = _resolve(name, "the reference_phase component", component)
                if cls in self._reference_by_class:
                    raise ValueError(f"{name}: {cls.name} is given two reference phases.")
                self._reference_by_class[cls] = _phase(name, f"the reference phase of {cls.name}", phase)
        else:
            self._reference_default = _phase(name, "reference_phase", reference_phase)
        reacting = []
        for reaction in self.reactions:
            for cls in reaction.stoichiometry:
                if cls not in reacting:
                    reacting.append(cls)
        stray = [cls.name for cls in self._reference_by_class if cls not in reacting]
        if stray:
            raise ValueError(
                f"{name}: reference_phase names {', '.join(stray)}, which takes part in no reaction "
                f"({', '.join(cls.name for cls in reacting)})."
            )
        # A liquid reference state needs a liquid: not above the critical temperature.
        above = [cls.name for cls in reacting
                 if self._reference(cls) == "liquid" and t_ref >= critical_temperature_k(cls)]
        if above:
            raise ValueError(
                f"{name}: {', '.join(above)} cannot be a liquid at the reference temperature "
                f"({t_ref:.2f} K is at or above its critical temperature). Give its reference phase as "
                "\"gas\" and the heats of reaction for that state."
            )

        self.specification = given[0]
        self.temperature = temperature
        self.duty_w = duty_w
        self.pressure = pressure
        self.pressure_drop = pressure_drop
        self.reference_temperature = reference_temperature
        self.reference_phase = {cls.name: self._reference(cls) for cls in reacting}
        self.data: Dict = {}

    def _reference(self, cls: type) -> str:
        return self._reference_by_class.get(cls, self._reference_default)

    # ------------------------------------------------------------------
    # Mole balance
    # ------------------------------------------------------------------
    def _react(self, n_in: Mapping, feed_name: str, flowing: bool):
        """
        Species mol/s after the reactions, run in series, and their extents
        (mol/s): Perry's Eqs. (4-361) and (7-23).
        """
        amount = "mol/s" if flowing else "mol per mol of feed"
        n = dict(n_in)
        for reaction in self.reactions:
            for cls in reaction.stoichiometry:
                n.setdefault(cls, 0.0)
        extents = []
        for number, reaction in enumerate(self.reactions, start=1):
            key = reaction.key
            available = n[key]
            extent = reaction.conversion * available / -reaction.stoichiometry[key]
            if extent > 0.0:
                # The reactant that runs out first, if one does (Perry's Eq. (7-21)).
                short, cover = None, 1.0
                for cls, nu in reaction.stoichiometry.items():
                    if nu < 0 and cls is not key:
                        share = n[cls] / (-nu * extent)
                        if share < cover:
                            short, cover = cls, share
                if short is not None and cover < 1.0 - _SHORTFALL:
                    raise ValueError(
                        f"{self.name}: reaction {number} ({reaction.name}) cannot convert "
                        f"{reaction.conversion:g} of the {key.name}: that takes "
                        f"{-reaction.stoichiometry[short] * extent:.6g} {amount} of {short.name} and the "
                        f"stream has {n[short]:.6g}. {short.name} is the limiting reactant; it allows a "
                        f"conversion of {key.name} of at most {reaction.conversion * cover:.6g}."
                    )
            elif reaction.conversion > 0.0 and flowing:
                warnings.warn(
                    f"{self.name}: reaction {number} ({reaction.name}) does not run: there is no "
                    f"{key.name} in stream '{feed_name}' when it starts.",
                    stacklevel=3,
                )
            for cls, nu in reaction.stoichiometry.items():
                if cls is key:
                    n[cls] = available * (1.0 - reaction.conversion)
                else:
                    after = n[cls] + nu * extent
                    if nu < 0 and after <= _SHORTFALL * n[cls]:
                        after = 0.0
                    n[cls] = after
            extents.append(extent)
        return n, extents

    # ------------------------------------------------------------------
    # Simulation
    # ------------------------------------------------------------------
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
                "a reactor cannot raise the pressure (use a Pump or a Compressor)."
            )
        p_outlet = Pressure(p_out, "Pa")

        mw_feed = float(feed.component.molecular_weight)
        mass_in = _mass_flow_kg_s(feed, mw_feed, self.name)
        if not isfinite(mass_in) or mass_in < 0:
            raise ValueError(f"{self.name}: stream '{feed.name}' has mass flow {mass_in} kg/s.")
        n_total = mass_in * 1000.0 / mw_feed
        flowing = n_total > 0
        # A stream with no flow is still given its outlet state: the reactions
        # and the split are worked out for one mole of it, and the flows
        # written are zero.
        basis = n_total if flowing else 1.0
        n_in = {cls: basis * x for cls, x in z.items()}

        # Mole balance.
        n_after, extents = self._react(n_in, feed.name, flowing)
        n_out = {cls: n for cls, n in n_after.items() if n > 0.0}
        total_out = sum(n_out.values())
        z_out = {cls: n / total_out for cls, n in n_out.items()}
        mass_out = sum(n * float(cls.molecular_weight) for cls, n in n_out.items()) / 1000.0 if flowing else 0.0

        # Energy balance: the terms that do not depend on the outlet state,
        # (1) and (2) of the module text, and the two "feeds" of (3) + (4).
        t_in = feed.temperature.to("K").value
        t_ref = self.reference_temperature.to("K").value
        vapor_in = feed_vapor_moles(feed, z, n_in)
        share_in = {cls: vapor_in[cls] / n_in[cls] for cls in n_in}
        reference_share = {cls: 1.0 if self._reference(cls) == "gas" else 0.0 for cls in n_after}
        through, consumed, formed = {}, {}, {}
        for cls, n in n_after.items():
            unreacted = min(n_in.get(cls, 0.0), n)
            if unreacted > 0.0:
                through[cls] = unreacted
            if n_in.get(cls, 0.0) > unreacted:
                consumed[cls] = n_in[cls] - unreacted
            if n > unreacted:
                formed[cls] = n - unreacted
        heat_of_reaction = sum(extent * reaction.heat_of_reaction_j_mol
                               for extent, reaction in zip(extents, self.reactions))
        try:
            to_reference = heat_of_feeds(
                [(consumed, {cls: c * share_in[cls] for cls, c in consumed.items()}, t_in, feed.pressure)],
                {cls: c * reference_share[cls] for cls, c in consumed.items()}, t_ref,
            ) if consumed else 0.0
        except (ValueError, OverflowError, ZeroDivisionError) as exc:
            raise ValueError(
                f"{self.name}: the heat to bring the reacting {', '.join(cls.name for cls in consumed)} "
                f"from {t_in:.2f} K to the reference state at {t_ref:.2f} K cannot be evaluated ({exc})."
            ) from exc
        outlet_feeds = []
        if through:
            outlet_feeds.append(
                (through, {cls: u * share_in[cls] for cls, u in through.items()}, t_in, feed.pressure))
        if formed:
            outlet_feeds.append(
                (formed, {cls: g * reference_share[cls] for cls, g in formed.items()}, t_ref, feed.pressure))
        fixed = to_reference + heat_of_reaction

        if self.specification == "duty_w" and flowing:
            try:
                t_out, k, vapor, liquid = solve_flash(self.name, z_out, n_out, outlet_feeds, p_out,
                                                      self.duty_w - fixed, t_in)
            except ValueError as exc:
                raise ValueError(
                    f"{self.name}: no outlet temperature closes the energy balance with a duty of "
                    f"{self.duty_w:.6g} W (heat of reaction {heat_of_reaction:.6g} W). {exc}"
                ) from exc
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
            k, vapor, liquid = self._at_temperature(z_out, n_out, outlet_feeds, t_out, p_out)

        if flowing:
            try:
                duty = fixed + heat_of_feeds(outlet_feeds, vapor, t_out)
            except (ValueError, OverflowError, ZeroDivisionError) as exc:
                raise ValueError(
                    f"{self.name}: the duty to reach {t_out:.2f} K cannot be evaluated ({exc}). The energy "
                    "balance changes a species' phase at the temperature it ends at, so a species that "
                    "starts as a liquid (in the inlet, or in its reference phase) must stay below its "
                    "critical temperature. Vaporise the feed before the reactor, or give the heat of "
                    "reaction with that species as a gas."
                ) from exc
        else:
            duty, heat_of_reaction = 0.0, 0.0

        temperature = Temperature(t_out, "K")
        phase, psi = write_flashed_outlet(self.outlets["out"], z_out, total_out, vapor, liquid,
                                          temperature, p_outlet, mass_out)
        scale = 1.0 if flowing else 0.0
        conversions = {cls.name: (n - n_after[cls]) / n for cls, n in n_in.items() if n_after[cls] < n}

        self.data = {
            "specification": self.specification,
            "duty_w": duty,
            "heat_of_reaction_w": heat_of_reaction,
            "extents": [MolarFlowRate(extent * scale, "mol/s") for extent in extents],
            "conversions": conversions,
            "inlet_molar_flows": {cls.name: MolarFlowRate(n * scale, "mol/s") for cls, n in n_in.items()},
            "outlet_molar_flows": {cls.name: MolarFlowRate(n * scale, "mol/s") for cls, n in n_out.items()},
            "composition": dict(self.outlets["out"].components),
            "inlet_mass_flow": MassFlowRate(mass_in, "kg/s"),
            "mass_flow": MassFlowRate(mass_out, "kg/s"),
            "mass_imbalance_kg_s": mass_out - mass_in,
            "inlet_temperature": feed.temperature,
            "temperature": temperature,
            "inlet_pressure": feed.pressure,
            "pressure": p_outlet,
            "pressure_drop": Pressure(p_in - p_out, "Pa"),
            "reference_temperature": self.reference_temperature,
            "phase": phase,
            "vapor_fraction": psi,
            "vapor_molar_flow": MolarFlowRate(sum(vapor.values()) * scale, "mol/s"),
            "k_values": {cls.name: kv for cls, kv in k.items()},
        }
        return self.data

    def _at_temperature(self, z_out, n_out, outlet_feeds, t_out: float, p_out: float):
        """K values and species mol/s in (vapour, liquid) of the outlet at a given temperature."""
        if not (isfinite(t_out) and t_out > 0):
            raise ValueError(f"{self.name}: the outlet temperature must be above 0 K, not {t_out!r} K.")
        try:
            k = {cls: k_value(cls, t_out, p_out) for cls in z_out}
        except (ValueError, OverflowError, ZeroDivisionError) as exc:
            raise ValueError(f"{self.name}: no equilibrium at {t_out:.2f} K and {p_out:.6g} Pa ({exc}).") from exc
        vapor, liquid = split_moles(n_out, k, rachford_rice(z_out, k))
        if len(z_out) == 1 and FlashDrum._at_boiling_point(z_out, t_out, p_out):
            # A pure component at its boiling point: every split is in
            # equilibrium (K = 1), so it keeps the vapour it arrives with (in
            # the inlet, or in its reference phase), as in a Heater.
            (cls,) = z_out
            vapor = {cls: sum(vapor_in.get(cls, 0.0) for _, vapor_in, _, _ in outlet_feeds)}
            liquid = {cls: n_out[cls] - vapor[cls]}
        return k, vapor, liquid
