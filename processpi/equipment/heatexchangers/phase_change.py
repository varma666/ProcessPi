"""
Condensing and boiling in ``HeatExchanger.simulate()``.

Each side of the exchanger either changes phase or stays in its phase.

A side that changes phase leaves at a given molar vapour fraction (0 =
saturated liquid, 1 = saturated vapour) at its inlet pressure, so its outlet
temperature is the bubble point, the dew point or a temperature in between
(``flash.temperature_at_vapor_fraction``, Raoult's law). The heat per kg is the
enthalpy change from its inlet state to that outlet state
(``flash.heat_to_state``: sensible heat in the inlet phase, then the heat of
vaporisation of the moles that change phase). A condensing process vapour, a
boiling process liquid and a steam utility (``Steam``, CoolProp, or ``Water``)
are all such sides.

A side that stays in its phase (cooling water, a heating oil, a process liquid
heated by steam) takes the duty as sensible heat, Q = m cp (T_out - T_in), with
the cp of its inlet.

The two sides share one energy balance, so exactly one quantity may be left
unknown: the flow of one side (its inlet has no flow), or the outlet
temperature of a side that stays in its phase (no ``<side>_out_temperature``).
For example:

* condenser, cooling-water flow given: the water outlet temperature is solved;
* condenser, cooling-water outlet temperature given: its flow is solved;
* reboiler heated by steam: the steam flow is solved;
* steam heater on a liquid with its outlet temperature given: the steam flow is solved.

A solved flow is written to the outlet stream only. The inlet is left as given,
so a recycle pass solves it again instead of finding it over-specified.

Specs (on the exchanger, like ``Q`` or ``hot_out_temperature``):

* ``hot_out_vapor_fraction`` / ``cold_out_vapor_fraction``. ``hot_out_phase="liquid"``
  is the same as ``hot_out_vapor_fraction=0`` and ``cold_out_phase="gas"`` the
  same as ``cold_out_vapor_fraction=1``. A ``CondenserHX`` with
  ``condensation_mode="total"`` condenses its hot side to 0 by default; a
  ``ReboilerHX`` or ``EvaporatorHX`` needs ``cold_out_vapor_fraction``.
* ``hot_out_temperature`` / ``cold_out_temperature`` for a side that stays in its phase.

Not modelled: subcooling or superheating at the outlet, pressure drop, and a
pinch inside the exchanger (only the two ends are checked for a temperature cross).
"""

from __future__ import annotations

import warnings
from math import isfinite
from typing import Any, Dict, Optional

_GAS = {"gas", "vapor", "vapour", "steam"}
_SIDES = ("hot", "cold")


def _normal_phase(phase: Any) -> Optional[str]:
    if phase is None:
        return None
    phase = str(phase).lower()
    if phase in _GAS:
        return "gas"
    if phase == "liquid":
        return "liquid"
    return phase


def phase_change_targets(exchanger) -> Dict[str, float]:
    """{side: outlet vapour fraction} for the sides that change phase; empty when neither does."""
    specs = exchanger.specs
    targets: Dict[str, float] = {}
    for side in _SIDES:
        fraction = specs.get(f"{side}_out_vapor_fraction")
        if fraction is not None:
            targets[side] = float(fraction)
            continue
        out_phase = _normal_phase(specs.get(f"{side}_out_phase"))
        if out_phase is None:
            continue
        inlet = exchanger.inlets[f"{side}_in"]
        if out_phase == _normal_phase(getattr(inlet, "phase", None)):
            continue
        if out_phase == "liquid":
            targets[side] = 0.0
        elif out_phase == "gas":
            targets[side] = 1.0
        else:
            raise ValueError(
                f"{exchanger.name}: {side}_out_phase must be 'liquid' or 'gas', not {specs.get(f'{side}_out_phase')!r}; "
                f"give {side}_out_vapor_fraction for a two-phase outlet."
            )

    service = str(specs.get("service") or getattr(exchanger, "service_type", "") or "").lower()
    if service == "condenser" and "hot" not in targets:
        if str(getattr(exchanger, "condensation_mode", "total")).lower() == "total":
            targets["hot"] = 0.0
        else:
            raise ValueError(f"{exchanger.name}: a partial condenser needs hot_out_vapor_fraction for simulate().")
    if service in {"reboiler", "evaporator"} and "cold" not in targets:
        raise ValueError(
            f"{exchanger.name}: simulate() needs cold_out_vapor_fraction (or cold_out_phase='gas') "
            f"for the boiling side of a {service}."
        )

    for side, fraction in targets.items():
        if not 0.0 <= fraction <= 1.0:
            raise ValueError(f"{exchanger.name}: {side}_out_vapor_fraction must be between 0 and 1, not {fraction!r}.")
    return targets


def _given_mass_flow(stream) -> Optional[float]:
    mass = stream.mass_flow()
    if mass is not None:
        return mass.to("kg/s").value
    molar = stream.molar_flow()
    if molar is not None and stream.component is not None:
        return molar.to("mol/s").value * float(stream.component.molecular_weight) / 1000.0
    return None


def _phase_change_side(exchanger, side: str, fraction: float) -> Dict[str, Any]:
    """Outlet state and heat per kg (signed: + taken up, - given off) of a side that changes phase."""
    from processpi.equipment.flash import (
        feed_vapor_moles,
        heat_to_state,
        k_value,
        split_moles,
        temperature_at_vapor_fraction,
    )
    from processpi.equipment.mixing import _species

    name = exchanger.name
    stream = exchanger.inlets[f"{side}_in"]
    if exchanger.specs.get(f"{side}_out_temperature") is not None:
        raise ValueError(
            f"{name}: the {side} side changes phase, so its outlet follows from "
            f"{side}_out_vapor_fraction; remove {side}_out_temperature."
        )
    if stream.temperature is None or stream.pressure is None:
        raise ValueError(f"{name}: inlet '{side}_in' (stream {stream.name!r}) needs a temperature and a pressure.")
    z = _species(stream, name)
    if len(z) == 1 and 0.0 < fraction < 1.0:
        raise ValueError(
            f"{name}: a pure component boils at one temperature, so its outlet cannot be held at "
            f"vapour fraction {fraction}; use a Mixture, or 0 or 1."
        )
    m_dot = _given_mass_flow(stream)
    if m_dot is not None and not (isfinite(m_dot) and m_dot > 0.0):
        raise ValueError(f"{name}: inlet '{side}_in' needs a positive flow, not {m_dot} kg/s.")

    mw = float(stream.component.molecular_weight)
    n = {cls: 1000.0 / mw * x for cls, x in z.items()}  # mol per kg of stream
    p_pa = stream.pressure.to("Pa").value
    t_in = stream.temperature.to("K").value
    t_out = temperature_at_vapor_fraction(z, p_pa, fraction)
    k_out = {cls: k_value(cls, t_out, p_pa) for cls in z}
    vapor_out, _ = split_moles(n, k_out, fraction)
    q_per_kg = heat_to_state(n, feed_vapor_moles(stream, z, n), t_in, stream.pressure, vapor_out, t_out)

    if side == "hot" and q_per_kg >= 0.0:
        raise ValueError(
            f"{name}: the hot side would have to be heated ({q_per_kg:.6g} J/kg) to reach vapour fraction "
            f"{fraction} at {t_out:.2f} K; it is already below that state."
        )
    if side == "cold" and q_per_kg <= 0.0:
        raise ValueError(
            f"{name}: the cold side would have to be cooled ({q_per_kg:.6g} J/kg) to reach vapour fraction "
            f"{fraction} at {t_out:.2f} K; it is already above that state."
        )
    return {"kind": "phase", "stream": stream, "z": z, "fraction": fraction, "t_in": t_in,
            "t_out": t_out, "q_per_kg": q_per_kg, "m_dot": m_dot}


def _sensible_side(exchanger, side: str) -> Dict[str, Any]:
    """Inlet temperature, cp, flow (if given) and outlet temperature (if given) of a side that stays in its phase."""
    name = exchanger.name
    stream = exchanger.inlets[f"{side}_in"]
    missing = []
    if stream.temperature is None:
        missing.append("temperature")
    if stream.specific_heat is None:
        missing.append("specific heat")
    if missing:
        raise ValueError(f"{name}: inlet '{side}_in' (stream {stream.name!r}) has no {', '.join(missing)}.")
    cp = exchanger._to_float(stream.specific_heat, "J/kgK")
    flow = stream.mass_flow()
    m_dot = exchanger._to_float(flow, "kg/s") if flow is not None else None
    if cp <= 0.0 or (m_dot is not None and m_dot <= 0.0):
        raise ValueError(f"{name}: inlet '{side}_in' needs a positive mass flow and specific heat.")
    t_in = exchanger._to_float(stream.temperature, "K")
    t_spec = exchanger.specs.get(f"{side}_out_temperature")
    t_out = exchanger._to_float(t_spec, "K") if t_spec is not None else None
    if t_out is not None and (t_out <= t_in if side == "cold" else t_out >= t_in):
        raise ValueError(
            f"{name}: {side}_out_temperature {t_out:.2f} K must be "
            f"{'above' if side == 'cold' else 'below'} the {side} inlet ({t_in:.2f} K)."
        )
    return {"kind": "sensible", "stream": stream, "t_in": t_in, "cp": cp, "m_dot": m_dot, "t_out": t_out}


def _unknowns(side: str, state: Dict[str, Any]):
    found = []
    if state["m_dot"] is None:
        found.append(f"the {side} flow")
    if state["kind"] == "sensible" and state["t_out"] is None:
        found.append(f"{side}_out_temperature")
    return found


def _duty_of(state: Dict[str, Any]) -> float:
    """|Q| in W of a side whose flow and outlet are both known."""
    if state["kind"] == "phase":
        return state["m_dot"] * abs(state["q_per_kg"])
    return state["m_dot"] * state["cp"] * abs(state["t_out"] - state["t_in"])


def _close(side: str, state: Dict[str, Any], q_w: float) -> None:
    """Solve the one unknown of a side from the duty."""
    if state["m_dot"] is None:
        per_kg = abs(state["q_per_kg"]) if state["kind"] == "phase" else state["cp"] * abs(state["t_out"] - state["t_in"])
        state["m_dot"] = q_w / per_kg
        state["flow_solved"] = True
    else:
        sign = 1.0 if side == "cold" else -1.0
        state["t_out"] = state["t_in"] + sign * q_w / (state["m_dot"] * state["cp"])


def simulate_phase_change(exchanger, targets: Dict[str, float]) -> Dict[str, Any]:
    """Solve the exchanger with the sides in ``targets`` changing phase."""
    from processpi.equipment.mixing import _state, _write_state
    from processpi.units import MassFlowRate, Temperature

    name = exchanger.name
    if exchanger.specs.get("Q") is not None:
        raise ValueError(
            f"{name}: with a side changing phase, the duty follows from its vapour fraction "
            "and the flows; remove Q."
        )
    if exchanger.specs.get("latent_heat") is not None:
        warnings.warn(
            f"{name}: simulate() takes the heat of vaporisation from the streams' components; "
            "the latent_heat spec is used by design() and rate() only.",
            stacklevel=3,
        )

    sides = {
        side: _phase_change_side(exchanger, side, targets[side]) if side in targets else _sensible_side(exchanger, side)
        for side in _SIDES
    }
    unknowns = {side: _unknowns(side, state) for side, state in sides.items()}
    every = unknowns["hot"] + unknowns["cold"]
    if not every:
        raise ValueError(
            f"{name}: over-specified: both flows and both outlets are given, and the energy balance fixes one of them. "
            "Leave out one flow or one outlet temperature."
        )
    if len(every) > 1:
        raise ValueError(
            f"{name}: {' and '.join(every)} are both unknown; the energy balance solves one. "
            "Give an inlet a flow, or give an outlet temperature."
        )
    open_side = "hot" if unknowns["hot"] else "cold"
    known_side = "cold" if open_side == "hot" else "hot"
    q_w = _duty_of(sides[known_side])
    _close(open_side, sides[open_side], q_w)

    hot, cold = sides["hot"], sides["cold"]
    if hot["t_in"] <= cold["t_out"] or hot["t_out"] <= cold["t_in"]:
        raise ValueError(
            f"{name}: temperature cross: hot {hot['t_in']:.2f} -> {hot['t_out']:.2f} K against cold "
            f"{cold['t_in']:.2f} -> {cold['t_out']:.2f} K. Change a flow or an outlet temperature."
        )

    # Every check is done: write both outlets.
    result: Dict[str, Any] = {"Q": exchanger._wrap_heat(q_w, "W")}
    for side, state in sides.items():
        port = f"{side}_out"
        if state["kind"] == "phase":
            fraction = state["fraction"]
            temperature = Temperature(state["t_out"], "K")
            phase = "liquid" if fraction == 0.0 else "gas" if fraction == 1.0 else "two-phase"
            pressure = state["stream"].pressure
            component = _state(state["z"], temperature, pressure, None if phase == "two-phase" else phase)
            _write_state(exchanger.outlets[port], component, temperature, pressure, phase, state["m_dot"])
            result[f"{side}_out_vapor_fraction"] = fraction
        else:
            out = exchanger._write_outlet(port, state["stream"], state["t_out"])
            if state.get("flow_solved"):
                out._mass_flow = MassFlowRate(state["m_dot"], "kg/s")
                out._molar_flow = None
        result[f"{side}_mass_flow"] = MassFlowRate(state["m_dot"], "kg/s")
    exchanger._trace_step("THERMAL", "flowsheet_duty_W", q_w)
    result["hot_out_temperature"] = exchanger.hot_out.temperature
    result["cold_out_temperature"] = exchanger.cold_out.temperature
    return result
