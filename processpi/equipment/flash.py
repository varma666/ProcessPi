"""
FlashDrum: a two-phase flash at a given pressure and either a given
temperature (isothermal) or a given duty (adiabatic when the duty is zero).

    from processpi.components import Benzene, Mixture, Toluene
    from processpi.equipment import FlashDrum
    from processpi.streams import MaterialStream
    from processpi.units import MolarFlowRate, Pressure, Temperature

    feed = MaterialStream(
        "feed",
        component=Mixture({Benzene: 0.5, Toluene: 0.5}, temperature=Temperature(95, "C"),
                          pressure=Pressure(1, "atm"), phase="liquid"),
        temperature=Temperature(95, "C"), pressure=Pressure(1, "atm"),
        molar_flow=MolarFlowRate(100, "mol/s"), phase="liquid",
    )
    vapor, liquid = MaterialStream("V"), MaterialStream("L")

    drum = FlashDrum("D1")          # drum T and P default to the feed's
    drum.connect_inlet("in", feed)
    drum.connect_outlet("vapor", vapor)
    drum.connect_outlet("liquid", liquid)
    drum.simulate()                 # vapour fraction, x, y, duty

    FlashDrum("D2", pressure=Pressure(1, "atm"), adiabatic=True)   # finds T
    FlashDrum("D3", pressure=Pressure(1, "atm"), duty_w=5.0e5)     # 500 kW added

Equilibrium is Raoult's law, K_i = Psat_i(T) / P, the ideal model the
distillation column uses (``IdealVLE``, ``Mixture``). A component above its
critical temperature has no vapour pressure and goes to the vapour.

The vapour fraction V/F solves the Rachford-Rice equation, Perry's Chemical
Engineers' Handbook, 8th ed., Eqs. (13-12) to (13-14), p. 13-15:

    sum_i z_i (K_i - 1) / (1 + (V/F)(K_i - 1)) = 0
    x_i = z_i / (1 + (V/F)(K_i - 1)),   y_i = K_i x_i

A feed below its bubble point at the drum's T and P leaves as liquid only
(V/F = 0), one above its dew point as vapour only (V/F = 1); the other outlet
then carries zero flow with the feed's composition.

The duty is the heat added to reach the drum's state from the feed's (Perry's
"required heat duty ... from an energy balance", p. 13-16), negative when heat
is removed. Ideal mixing and pressure-independent enthalpies are assumed, as
in ``Mixer``: each species is heated or cooled in its feed phase to the drum
temperature, by its own heat capacity, and the moles that change phase take up
or give off their heat of vaporisation at the drum temperature.

With a duty given instead of a temperature, the drum temperature is the one at
which that same energy balance returns the given duty. A duty of zero is
Perry's adiabatic flash (8th ed., p. 13-16, "Adiabatic Flash": given P2 and the
feed, find T2, V, L, y and x from Eqs. (13-12) to (13-14) and the energy
balance H_F F = H_V V + H_L L, Eq. (13-17)); another duty is one of the "other
flash specifications" on the same page. The duty rises with the drum
temperature (away from the critical points, where the heat of vaporisation
falls to zero), so it is bracketed from the feed temperature outwards, in steps
of at most 50 K, and solved by regula falsi (Illinois variant). A pure
component boils at one temperature, so a duty between "all liquid" and "all
vapour" at its boiling point leaves it at the boiling point, with the vapour
share that the duty pays for.
"""

import warnings
from math import inf, isfinite
from typing import Dict, Mapping, Optional

from ..units import HeatFlow, MassFlowRate, MolarFlowRate, Pressure, Temperature
from .base import Equipment
from .mixing import _SIMPSON_INTERVALS, _mass_flow_kg_s, _phase_name, _species, _state, _write_state


def critical_temperature_k(cls: type) -> float:
    """Critical temperature in K. ``Steam`` sets it per instance (from CoolProp), the others on the class."""
    tc = getattr(cls, "_critical_temperature", None)
    if tc is None:
        tc = cls()._critical_temperature
    return tc.to("K").value


def k_value(cls: type, t_k: float, p_pa: float) -> float:
    """Raoult's-law K = Psat(T) / P; infinite at or above the critical temperature."""
    if t_k >= critical_temperature_k(cls):
        return inf
    psat = cls(temperature=Temperature(t_k, "K"), pressure=Pressure(p_pa, "Pa")).vapor_pressure().to("Pa").value
    if not (isfinite(psat) and psat >= 0):
        raise ValueError(f"{cls.name}: vapour pressure at {t_k:.2f} K is {psat!r} Pa.")
    return psat / p_pa


def rachford_rice(z: Mapping, k: Mapping) -> float:
    """
    Molar vapour fraction V/F of feed z with K values k (same keys), from
    Perry's 8th ed. Eq. (13-14). Returns 0 for a feed at or below its bubble
    point and 1 for one at or above its dew point. An infinite K (a
    supercritical component) contributes z_i / (V/F), the limit of its term
    for K -> infinity. A K of zero (a component with no vapour pressure to
    speak of: a wax, a salt, a heavy oil) contributes -z_i / (1 - V/F), which
    falls without bound as V/F -> 1: such a feed is never all vapour. A
    component with z_i = 0 is not in the feed and is left out.
    """
    present = [i for i, zi in z.items() if zi > 0.0]

    def f(psi: float) -> float:
        total = 0.0
        for i in present:
            if k[i] == inf:
                total += z[i] / psi
                continue
            denominator = 1.0 + psi * (k[i] - 1.0)
            if denominator <= 0.0:
                # psi = 1 and K = 0, or a K so far below 1e-16 that "K - 1"
                # is exactly -1: the term's limit from below.
                return -inf
            total += z[i] * (k[i] - 1.0) / denominator
        return total

    if all(k[i] != inf for i in present) and f(0.0) <= 0.0:
        return 0.0
    if f(1.0) >= 0.0:
        return 1.0
    # f falls steadily from + at 0 to - at 1 (its poles lie outside [0, 1]).
    lo, hi = 0.0, 1.0
    for _ in range(200):
        mid = 0.5 * (lo + hi)
        if f(mid) > 0.0:
            lo = mid
        else:
            hi = mid
        if hi - lo < 1e-15:
            break
    return 0.5 * (lo + hi)


def split_moles(n: Mapping, k: Mapping, psi: float):
    """Species mol/s in (vapour, liquid) for species flows n, K values k and vapour fraction psi."""
    vapor, liquid = {}, {}
    for i, ni in n.items():
        if psi <= 0.0:
            v = 0.0
        elif psi >= 1.0 or k[i] == inf:
            v = ni
        else:
            v = ni * psi * k[i] / (1.0 + psi * (k[i] - 1.0))
        vapor[i] = v
        liquid[i] = ni - v
    return vapor, liquid


def _molar_cp(cls: type, t_k: float, pressure: Pressure, phase: str) -> float:
    """Pure-component heat capacity, J/mol-K, in the given phase."""
    cp = cls(temperature=Temperature(t_k, "K"), pressure=pressure, phase=phase).specific_heat().to("J/kgK").value
    return cp * float(cls.molecular_weight) / 1000.0


def _sensible_heat(cls: type, t_from: float, t_to: float, pressure: Pressure, phase: str) -> float:
    """integral(cp dT) from t_from to t_to, J/mol, composite Simpson as in Mixer."""
    if t_to == t_from:
        return 0.0
    h = (t_to - t_from) / _SIMPSON_INTERVALS
    s = 0.0
    for j in range(_SIMPSON_INTERVALS + 1):
        w = 1 if j in (0, _SIMPSON_INTERVALS) else (4 if j % 2 else 2)
        s += w * _molar_cp(cls, t_from + j * h, pressure, phase)
    return s * h / 3.0


def _latent_heat(cls: type, t_k: float) -> float:
    """Heat of vaporisation, J/mol, at t_k."""
    dh = cls(temperature=Temperature(t_k, "K")).enthalpy().to("J/kg").value
    if not (isfinite(dh) and dh > 0):
        raise ValueError(f"{cls.name}: heat of vaporisation at {t_k:.2f} K is {dh!r} J/kg.")
    return dh * float(cls.molecular_weight) / 1000.0


def temperature_at_vapor_fraction(z: Mapping, p_pa: float, psi: float) -> float:
    """
    Temperature (K) at which feed z (mole fractions keyed by component class)
    has molar vapour fraction psi at p_pa: the bubble point for psi = 0, the dew
    point for psi = 1. Solves the Rachford-Rice equation of ``rachford_rice``
    for T at fixed psi; its left side rises with T because every K_i does.
    """
    if not 0.0 <= psi <= 1.0:
        raise ValueError(f"vapour fraction must be between 0 and 1, not {psi!r}.")
    if not (isfinite(p_pa) and p_pa > 0):
        raise ValueError(f"pressure must be positive, not {p_pa!r} Pa.")

    def g(t_k: float) -> float:
        total = 0.0
        for cls, zi in z.items():
            kv = k_value(cls, t_k, p_pa)
            if kv == inf:
                if psi == 0.0:
                    return inf
                total += zi / psi
            else:
                denominator = 1.0 + psi * (kv - 1.0)
                if denominator <= 0.0:
                    # psi = 1 and a vapour pressure of zero: no dew point this cold.
                    return -inf
                total += zi * (kv - 1.0) / denominator
        return total

    tc = [critical_temperature_k(cls) for cls in z]
    hi = max(tc)
    # The lower end of the search: the first of these fractions of the lowest
    # Tc where every vapour pressure can be evaluated (CoolProp's water, for
    # Steam, stops at the triple point, 0.42 Tc).
    for share in (0.25, 0.3, 0.35, 0.4, 0.45, 0.5):
        lo = share * min(tc)
        try:
            g_lo = g(lo)
        except ValueError:
            continue
        break
    else:
        raise ValueError(f"the vapour pressures cannot be evaluated at or below {lo:.1f} K.")
    if g_lo > 0.0:
        raise ValueError(f"the stream boils below {lo:.1f} K at {p_pa:.6g} Pa, outside the vapour-pressure correlations.")
    if g(hi) < 0.0:
        raise ValueError(f"{p_pa:.6g} Pa is above the critical pressures; the stream cannot reach vapour fraction {psi}.")
    for _ in range(200):
        mid = 0.5 * (lo + hi)
        if g(mid) < 0.0:
            lo = mid
        else:
            hi = mid
        if hi - lo < 1e-9:
            break
    t_k = 0.5 * (lo + hi)
    if psi == 0.0:
        light = [cls.name for cls in z if t_k >= critical_temperature_k(cls) - 1e-6]
        if light:
            raise ValueError(
                f"{', '.join(light)} is above its critical temperature at the bubble point, "
                "so the stream cannot be all liquid."
            )
    return t_k


def feed_vapor_moles(feed, z: Mapping, n: Mapping) -> Dict[type, float]:
    """Species mol/s in a stream's vapour, from its phase (flashed at its own state if two-phase)."""
    phase = _phase_name(feed.phase or feed.component.phase())
    if phase == "liquid":
        return {cls: 0.0 for cls in n}
    if phase == "gas":
        return dict(n)
    # A unit that leaves a pure component two-phase (a Valve) keeps the split on
    # the stream: K is 1 at the boiling point, so a flash cannot recover it.
    fraction = getattr(feed, "vapor_fraction", None)
    if fraction is not None and len(z) == 1:
        return {cls: ni * fraction for cls, ni in n.items()}
    t_feed = feed.temperature.to("K").value
    p_feed = feed.pressure.to("Pa").value
    k_feed = {cls: k_value(cls, t_feed, p_feed) for cls in z}
    vapor, _ = split_moles(n, k_feed, rachford_rice(z, k_feed))
    return vapor


def heat_of_feeds(feeds, vapor_out: Mapping, t_out: float) -> float:
    """
    Heat added, W (J/s), to bring feeds to one state at t_out with vapor_out
    (species mol/s) in the vapour. Each feed is (n, vapor_in, t_in, pressure):
    its species flows (mol/s), how many of them are in its vapour, its
    temperature (K) and pressure. Each species of each feed is heated or cooled
    in its feed phase to t_out by its own heat capacity, and the net moles that
    change phase take up or give off their heat of vaporisation at t_out (ideal
    mixing, enthalpies independent of pressure). With one feed this is
    ``heat_to_state``.
    """
    species = []
    for n, _, _, _ in feeds:
        for cls in n:
            if cls not in species:
                species.append(cls)
    scale = sum(sum(n.values()) for n, _, _, _ in feeds)
    duty = 0.0
    for cls in species:
        v_total = 0.0
        for n, vapor_in, t_in, pressure in feeds:
            ni = n.get(cls, 0.0)
            v_in = vapor_in.get(cls, 0.0)
            l_in = ni - v_in
            if l_in > 0:
                duty += l_in * _sensible_heat(cls, t_in, t_out, pressure, "liquid")
            if v_in > 0:
                duty += v_in * _sensible_heat(cls, t_in, t_out, pressure, "gas")
            v_total += v_in
        change = vapor_out[cls] - v_total
        if abs(change) > 1e-12 * scale:
            duty += change * _latent_heat(cls, t_out)
    return duty


def heat_to_state(n: Mapping, vapor_in: Mapping, t_in: float, pressure: Pressure,
                  vapor_out: Mapping, t_out: float) -> float:
    """
    Heat added, W (J/s), to take species flows n (mol/s), vapour_in of them in
    the vapour, from t_in to t_out with vapor_out in the vapour. Each species is
    heated or cooled in its inlet phase to t_out by its own heat capacity, and
    the moles that change phase take up or give off their heat of vaporisation
    at t_out (ideal mixing, enthalpies independent of pressure).
    """
    return heat_of_feeds([(n, vapor_in, t_in, pressure)], vapor_out, t_out)


def solve_flash(unit: str, z: Mapping, n: Mapping, feeds, p_pa: float, duty_w: float,
                t_start: float):
    """
    Temperature (K), K values and species mol/s in (vapour, liquid) at which
    the feeds (see ``heat_of_feeds``), brought together at p_pa, take up the
    heat duty_w (W). z and n are the combined mole fractions and species mol/s.
    The duty rises with the temperature, so it is bracketed from t_start
    outwards (steps of at most 50 K) and solved by regula falsi, Illinois
    variant. A pure component stays at its boiling point while the duty lies
    between "all liquid" and "all vapour" there.
    """
    q = duty_w

    def state(t_k: float):
        k = {cls: k_value(cls, t_k, p_pa) for cls in z}
        vapor, liquid = split_moles(n, k, rachford_rice(z, k))
        return k, vapor, liquid

    def excess(t_k: float) -> float:
        _, vapor, _ = state(t_k)
        return heat_of_feeds(feeds, vapor, t_k) - q

    if len(z) == 1:
        # A pure component: every vapour fraction sits at its boiling point.
        (cls,) = z
        try:
            t_sat = temperature_at_vapor_fraction(z, p_pa, 0.0)
        except ValueError:
            t_sat = None
        if t_sat is not None:
            q_liquid = heat_of_feeds(feeds, {cls: 0.0}, t_sat)
            q_vapor = heat_of_feeds(feeds, dict(n), t_sat)
            if q_liquid <= q <= q_vapor:
                share = (q - q_liquid) / (q_vapor - q_liquid) if q_vapor > q_liquid else 0.0
                vapor = {cls: n[cls] * share}
                liquid = {cls: n[cls] - vapor[cls]}
                return t_sat, {cls: k_value(cls, t_sat, p_pa)}, vapor, liquid

    def fail(reason: str):
        return ValueError(
            f"{unit}: no temperature gives a duty of {q:.6g} W at {p_pa:.6g} Pa ({reason})."
        )

    try:
        f_feed = excess(t_start)
    except (ValueError, OverflowError, ZeroDivisionError) as exc:
        raise fail(str(exc)) from exc
    if f_feed == 0.0:
        return (t_start,) + state(t_start)

    # Bracket: step away from t_start, doubling, towards the
    # side where the duty would match (the duty rises with temperature).
    direction = -1.0 if f_feed > 0.0 else 1.0
    a, fa = t_start, f_feed
    step = 5.0
    for _ in range(80):
        b = a + direction * step
        if b <= 1.0:
            raise fail("the temperature would fall below 1 K")
        try:
            fb = excess(b)
        except (ValueError, OverflowError, ZeroDivisionError) as exc:
            if step < 0.01:
                raise fail(str(exc)) from exc
            step /= 4.0
            continue
        if fb == 0.0:
            return (b,) + state(b)
        if (fb > 0.0) != (fa > 0.0):
            break
        a, fa = b, fb
        step = min(2.0 * step, 50.0)
    else:
        raise fail("no bracket found")

    # Regula falsi, Illinois variant, on [a, b] where the sign changes.
    tolerance = 1e-9 * max(1.0, abs(q), abs(f_feed))
    side = 0
    best = min((a, fa), (b, fb), key=lambda pair: abs(pair[1]))
    for _ in range(200):
        c = (a * fb - b * fa) / (fb - fa)
        fc = excess(c)
        if abs(fc) < abs(best[1]):
            best = (c, fc)
        # Temperature keeps 1e-4 K, so the duty cannot be resolved finer than that.
        if abs(fc) <= tolerance or abs(b - a) <= 1e-6:
            break
        if (fc > 0.0) == (fb > 0.0):
            b, fb = c, fc
            if side == -1:
                fa /= 2.0
            side = -1
        else:
            a, fa = c, fc
            if side == 1:
                fb /= 2.0
            side = 1
    return (best[0],) + state(best[0])


def write_flashed_outlet(stream, z: Mapping, n_total: float, vapor: Mapping, liquid: Mapping,
                         temperature: Temperature, pressure: Pressure, mass_kg_s: float):
    """
    Write one outlet stream that may be two-phase (a Valve, a Mixer that
    flashes). Returns (phase, molar vapour fraction). A two-phase outlet gets
    phase "two-phase", its vapour fraction in ``stream.vapor_fraction`` and no
    single density or heat capacity.
    """
    n_v = sum(vapor.values())
    n_l = sum(liquid.values())
    if n_total <= 0.0 or n_v <= 1e-12 * n_total:
        phase, psi = "liquid", 0.0
    elif n_l <= 1e-12 * n_total:
        phase, psi = "gas", 1.0
    else:
        phase, psi = "two-phase", n_v / n_total
    if phase == "two-phase" and len(z) > 1:
        component = _state(z, temperature, pressure, "two-phase")
    elif phase == "two-phase":
        # A pure component at its boiling point: its own phase test cannot say
        # "two-phase", so it is given no phase; the stream says it.
        component = _state(z, temperature, pressure, None)
    else:
        component = _state(z, temperature, pressure, phase)
    _write_state(stream, component, temperature, pressure, phase, mass_kg_s)
    stream.vapor_fraction = psi
    if phase == "two-phase":
        # One density or heat capacity does not describe a two-phase stream.
        stream.density = None
        stream.specific_heat = None
    return phase, psi


class FlashDrum(Equipment):
    """
    Flash drum: splits a feed into equilibrium vapour and liquid at the drum's
    pressure and either its temperature or its duty (Raoult's law,
    Rachford-Rice).

    Args:
        name: unit name.
        temperature: drum temperature. Default: the feed temperature.
        pressure: drum pressure. Default: the feed pressure.
        duty_w: heat added to the drum, W (negative to remove heat); the drum
            temperature is then solved from the energy balance. A ``HeatFlow``
            (heat added) is also accepted. Not with ``temperature``.
        adiabatic: ``True`` is ``duty_w=0``.

    Ports: one inlet, ``in``, and two outlets, ``vapor`` and ``liquid``.
    The feed needs a component (a pure component or a ``Mixture``), a
    temperature, a pressure and a flow.
    """

    def __init__(self, name: str, temperature: Optional[Temperature] = None,
                 pressure: Optional[Pressure] = None, duty_w=None, adiabatic: bool = False):
        super().__init__(name, inlet_names=["in"], outlet_names=["vapor", "liquid"])
        if isinstance(duty_w, HeatFlow):
            duty_w = duty_w.to("W").value
        if adiabatic:
            if duty_w is not None and duty_w != 0:
                raise ValueError(f"{name}: adiabatic=True means a duty of zero; give one or the other.")
            duty_w = 0.0
        if duty_w is not None:
            if temperature is not None:
                raise ValueError(f"{name}: give the drum temperature or its duty, not both.")
            if isinstance(duty_w, bool) or not isinstance(duty_w, (int, float)) or not isfinite(duty_w):
                raise ValueError(f"{name}: duty_w must be a finite number of watts, not {duty_w!r}.")
            duty_w = float(duty_w)
        self.temperature = temperature
        self.pressure = pressure
        self.duty_w = duty_w
        self.data: Dict = {}

    def simulate(self) -> Dict:
        feed = self.inlets["in"]
        if feed is None:
            raise ValueError(f"{self.name}: inlet port 'in' is not connected.")
        for port in ("vapor", "liquid"):
            if self.outlets[port] is None:
                raise ValueError(f"{self.name}: outlet port '{port}' is not connected.")
        z = _species(feed, self.name)
        if feed.temperature is None or feed.pressure is None:
            raise ValueError(f"{self.name}: stream '{feed.name}' needs a temperature and a pressure.")

        t_drum = (self.temperature or feed.temperature).to("K").value
        p_drum = self.pressure or feed.pressure
        p_pa = p_drum.to("Pa").value
        if not (isfinite(p_pa) and p_pa > 0):
            raise ValueError(f"{self.name}: drum pressure must be positive, not {p_pa!r} Pa.")

        mw_feed = float(feed.component.molecular_weight)
        mass = _mass_flow_kg_s(feed, mw_feed, self.name)
        if not isfinite(mass) or mass < 0:
            raise ValueError(f"{self.name}: stream '{feed.name}' has mass flow {mass} kg/s.")
        n_total = mass * 1000.0 / mw_feed
        n = {cls: n_total * x for cls, x in z.items()}

        if self.duty_w is None:
            k = {cls: k_value(cls, t_drum, p_pa) for cls in z}
            psi = rachford_rice(z, k)
            vapor, liquid = split_moles(n, k, psi)
            if len(z) == 1 and self._at_boiling_point(z, t_drum, p_pa):
                # At a pure component's boiling point every split is in
                # equilibrium (K = 1), so the temperature does not fix it: keep
                # the split the feed brings (a Valve's two-phase outlet, say).
                vapor = self._feed_vapor(feed, z, n)
                liquid = {cls: n[cls] - vapor[cls] for cls in n}
                psi = sum(vapor.values()) / n_total if n_total > 0 else 0.0
        else:
            t_drum, k, vapor, liquid = self._solve_duty(feed, z, n, p_drum, p_pa)
            psi = sum(vapor.values()) / n_total if n_total > 0 else 0.0
        n_v, n_l = sum(vapor.values()), sum(liquid.values())

        temperature = Temperature(t_drum, "K")
        flows = {}
        for port, moles, n_phase, phase in (("vapor", vapor, n_v, "gas"), ("liquid", liquid, n_l, "liquid")):
            if n_phase > 0:
                fractions = {cls: m / n_phase for cls, m in moles.items() if m > 0}
            else:
                fractions = dict(z)
            component = _state(fractions, temperature, p_drum, phase)
            m_phase = sum(moles[cls] * float(cls.molecular_weight) for cls in moles) / 1000.0
            _write_state(self.outlets[port], component, temperature, p_drum, phase, m_phase)
            flows[port] = m_phase

        duty = self._duty(feed, z, n, vapor, t_drum, p_drum)

        self.data = {
            "temperature": temperature,
            "pressure": p_drum,
            "vapor_fraction": n_v / n_total if n_total > 0 else psi,
            "vapor_flow": MassFlowRate(flows["vapor"], "kg/s"),
            "liquid_flow": MassFlowRate(flows["liquid"], "kg/s"),
            "vapor_molar_flow": MolarFlowRate(n_v, "mol/s"),
            "liquid_molar_flow": MolarFlowRate(n_l, "mol/s"),
            "vapor_composition": dict(self.outlets["vapor"].components),
            "liquid_composition": dict(self.outlets["liquid"].components),
            "k_values": {cls.name: kv for cls, kv in k.items()},
            "duty_w": duty,
        }
        return self.data

    def _solve_duty(self, feed, z, n, p_drum: Pressure, p_pa: float):
        """
        Drum temperature (K), K values and species mol/s in (vapour, liquid)
        at which the heat added from the feed's state equals ``self.duty_w``.
        """
        t_feed = feed.temperature.to("K").value
        feeds = [(n, self._feed_vapor(feed, z, n), t_feed, feed.pressure)]
        return solve_flash(self.name, z, n, feeds, p_pa, self.duty_w, t_feed)

    @staticmethod
    def _at_boiling_point(z, t_k: float, p_pa: float) -> bool:
        """True when a pure component's temperature is its boiling point at p_pa, to 1e-3 K."""
        try:
            t_sat = temperature_at_vapor_fraction(z, p_pa, 0.0)
        except ValueError:
            return False
        return abs(t_k - t_sat) <= 1e-3

    def _feed_vapor(self, feed, z, n) -> Dict[type, float]:
        """Species mol/s in the feed's vapour, from its phase (flashed at its own state if two-phase)."""
        return feed_vapor_moles(feed, z, n)

    def _duty(self, feed, z, n, vapor_out, t_drum: float, p_drum: Pressure) -> Optional[float]:
        """Heat added, W (J/s): sensible heat in the feed phase to t_drum, then latent heat at t_drum."""
        try:
            vapor_in = self._feed_vapor(feed, z, n)
            duty = heat_to_state(n, vapor_in, feed.temperature.to("K").value, feed.pressure, vapor_out, t_drum)
            return duty
        except (ValueError, OverflowError, ZeroDivisionError) as exc:
            warnings.warn(f"{self.name}: the duty cannot be evaluated ({exc}); it is left as None.", stacklevel=3)
            return None
