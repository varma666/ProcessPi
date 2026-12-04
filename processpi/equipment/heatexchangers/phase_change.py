"""
Condensing and boiling in ``HeatExchanger.simulate()``.

One side of the exchanger, the process side, changes phase: it leaves at a
given molar vapour fraction (0 = saturated liquid, 1 = saturated vapour) at its
inlet pressure, so its outlet temperature is the bubble point, the dew point or
a temperature in between (``flash.temperature_at_vapor_fraction``, Raoult's
law). Its duty is the enthalpy change from the inlet state to that outlet state
(``flash.heat_to_state``: sensible heat in the inlet phase, then the heat of
vaporisation of the moles that change phase).

The other side, the utility (cooling water, a heating oil), stays in its phase
and takes the duty as sensible heat, Q = m cp (T_out - T_in). Give it either a
flow, and its outlet temperature is solved, or an outlet temperature, and its
flow is solved and written to its outlet stream.

Specs (on the exchanger, like ``Q`` or ``hot_out_temperature``):

* ``hot_out_vapor_fraction`` / ``cold_out_vapor_fraction``: the process side's
  outlet vapour fraction. ``hot_out_phase="liquid"`` is the same as
  ``hot_out_vapor_fraction=0`` and ``cold_out_phase="gas"`` the same as
  ``cold_out_vapor_fraction=1``. A ``CondenserHX`` with
  ``condensation_mode="total"`` condenses its hot side to 0 by default.
* ``hot_out_temperature`` / ``cold_out_temperature`` on the utility side, when
  the utility inlet has no flow.

Steam or another utility that itself condenses or boils is not handled here.
"""

from __future__ import annotations

import warnings
from math import isfinite
from typing import Any, Dict, Optional, Tuple

_GAS = {"gas", "vapor", "vapour", "steam"}
_OTHER = {"hot": "cold", "cold": "hot"}


def _normal_phase(phase: Any) -> Optional[str]:
    if phase is None:
        return None
    phase = str(phase).lower()
    if phase in _GAS:
        return "gas"
    if phase == "liquid":
        return "liquid"
    return phase


def phase_change_target(exchanger) -> Optional[Tuple[str, float]]:
    """
    (process side, outlet vapour fraction) from the exchanger's specs, or None
    when neither side changes phase.
    """
    specs = exchanger.specs
    targets: Dict[str, float] = {}
    for side in ("hot", "cold"):
        fraction = specs.get(f"{side}_out_vapor_fraction")
        if fraction is not None:
            targets[side] = float(fraction)
            continue
        out_phase = _normal_phase(specs.get(f"{side}_out_phase"))
        if out_phase is None:
            continue
        inlet = exchanger.inlets[f"{side}_in"]
        in_phase = _normal_phase(getattr(inlet, "phase", None))
        if out_phase == in_phase:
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

    if not targets:
        service = str(specs.get("service") or getattr(exchanger, "service_type", "") or "").lower()
        if service == "condenser":
            if str(getattr(exchanger, "condensation_mode", "total")).lower() == "total":
                targets["hot"] = 0.0
            else:
                raise ValueError(
                    f"{exchanger.name}: a partial condenser needs hot_out_vapor_fraction for simulate()."
                )
        elif service in {"reboiler", "evaporator"}:
            raise ValueError(
                f"{exchanger.name}: simulate() needs cold_out_vapor_fraction (or cold_out_phase='gas') "
                f"for the boiling side of a {service}."
            )

    if not targets:
        return None
    if len(targets) == 2:
        raise NotImplementedError(
            f"{exchanger.name}: simulate() solves one side changing phase; both sides do here "
            "(a condensing utility such as steam is not supported yet)."
        )
    ((side, fraction),) = targets.items()
    if not 0.0 <= fraction <= 1.0:
        raise ValueError(f"{exchanger.name}: {side}_out_vapor_fraction must be between 0 and 1, not {fraction!r}.")
    return side, fraction


def _utility_state(exchanger, side: str) -> Dict[str, Optional[float]]:
    """Temperature [K], cp [J/kgK] and, if it has one, mass flow [kg/s] of the utility inlet."""
    port = f"{side}_in"
    stream = exchanger.inlets[port]
    missing = []
    if stream.temperature is None:
        missing.append("temperature")
    if stream.specific_heat is None:
        missing.append("specific heat")
    if missing:
        raise ValueError(f"{exchanger.name}: inlet '{port}' (stream {stream.name!r}) has no {', '.join(missing)}.")
    cp = exchanger._to_float(stream.specific_heat, "J/kgK")
    flow = stream.mass_flow()
    m_dot = exchanger._to_float(flow, "kg/s") if flow is not None else None
    if cp <= 0.0 or (m_dot is not None and m_dot <= 0.0):
        raise ValueError(f"{exchanger.name}: inlet '{port}' needs a positive mass flow and specific heat.")
    return {"t_k": exchanger._to_float(stream.temperature, "K"), "cp": cp, "m_dot": m_dot}


def simulate_phase_change(exchanger, side: str, fraction: float) -> Dict[str, Any]:
    """
    Solve the exchanger with its ``side`` ("hot" or "cold") leaving at vapour
    fraction ``fraction`` and the other side as a sensible-heat utility.
    """
    from processpi.equipment.flash import (
        feed_vapor_moles,
        heat_to_state,
        k_value,
        split_moles,
        temperature_at_vapor_fraction,
    )
    from processpi.equipment.mixing import _mass_flow_kg_s, _species, _state, _write_state
    from processpi.units import MassFlowRate, Temperature

    name = exchanger.name
    utility = _OTHER[side]
    specs = exchanger.specs
    if specs.get("latent_heat") is not None:
        warnings.warn(
            f"{name}: simulate() takes the heat of vaporisation from the {side} stream's components; "
            "the latent_heat spec is used by design() and rate() only.",
            stacklevel=3,
        )
    for key in ("Q", f"{side}_out_temperature"):
        if specs.get(key) is not None:
            raise ValueError(
                f"{name}: with the {side} side changing phase, its outlet follows from "
                f"{side}_out_vapor_fraction; remove {key}."
            )

    # Process side: the outlet state and the heat it takes up (+) or gives off (-).
    process = exchanger.inlets[f"{side}_in"]
    if process.temperature is None or process.pressure is None:
        raise ValueError(f"{name}: inlet '{side}_in' (stream {process.name!r}) needs a temperature and a pressure.")
    z = _species(process, name)
    if len(z) == 1 and 0.0 < fraction < 1.0:
        raise ValueError(
            f"{name}: a pure component boils at one temperature, so its outlet cannot be held at "
            f"vapour fraction {fraction}; use a Mixture, or 0 or 1."
        )
    mw = float(process.component.molecular_weight)
    mass = _mass_flow_kg_s(process, mw, name)
    if not (isfinite(mass) and mass > 0.0):
        raise ValueError(f"{name}: inlet '{side}_in' needs a positive flow, not {mass} kg/s.")
    n_total = mass * 1000.0 / mw
    n = {cls: n_total * x for cls, x in z.items()}
    p_pa = process.pressure.to("Pa").value
    t_in = process.temperature.to("K").value
    t_out = temperature_at_vapor_fraction(z, p_pa, fraction)
    k_out = {cls: k_value(cls, t_out, p_pa) for cls in z}
    vapor_out, _ = split_moles(n, k_out, fraction)
    q_process = heat_to_state(n, feed_vapor_moles(process, z, n), t_in, process.pressure, vapor_out, t_out)

    if side == "hot" and q_process >= 0.0:
        raise ValueError(
            f"{name}: the hot side would have to be heated ({q_process:.6g} W) to reach vapour fraction "
            f"{fraction} at {t_out:.2f} K; it is already below that state."
        )
    if side == "cold" and q_process <= 0.0:
        raise ValueError(
            f"{name}: the cold side would have to be cooled ({q_process:.6g} W) to reach vapour fraction "
            f"{fraction} at {t_out:.2f} K; it is already above that state."
        )
    q_w = abs(q_process)

    # Utility side: sensible heat, its outlet temperature or its flow solved.
    u = _utility_state(exchanger, utility)
    t_spec = specs.get(f"{utility}_out_temperature")
    sign = 1.0 if utility == "cold" else -1.0  # the cold utility heats up, the hot one cools down
    if u["m_dot"] is not None and t_spec is not None:
        raise ValueError(
            f"{name}: the {utility} side has both a flow and {utility}_out_temperature; give one, "
            "and simulate() solves the other."
        )
    if u["m_dot"] is not None:
        m_utility = u["m_dot"]
        t_u_out = u["t_k"] + sign * q_w / (m_utility * u["cp"])
    elif t_spec is not None:
        t_u_out = exchanger._to_float(t_spec, "K")
        rise = sign * (t_u_out - u["t_k"])
        if rise <= 0.0:
            raise ValueError(
                f"{name}: {utility}_out_temperature {t_u_out:.2f} K must be "
                f"{'above' if utility == 'cold' else 'below'} the {utility} inlet ({u['t_k']:.2f} K)."
            )
        m_utility = q_w / (u["cp"] * rise)
    else:
        raise ValueError(
            f"{name}: give the {utility} inlet a flow, or give {utility}_out_temperature, "
            f"so simulate() can solve the {utility} side."
        )

    # Counter-current, the two ends must not cross (an internal pinch is not checked).
    th_in, th_out = (t_in, t_out) if side == "hot" else (u["t_k"], t_u_out)
    tc_in, tc_out = (u["t_k"], t_u_out) if side == "hot" else (t_in, t_out)
    if th_in <= tc_out or th_out <= tc_in:
        raise ValueError(
            f"{name}: temperature cross: hot {th_in:.2f} -> {th_out:.2f} K against cold "
            f"{tc_in:.2f} -> {tc_out:.2f} K. Give the utility more flow or a different outlet temperature."
        )

    # Write the outlets, checked above before either is touched.
    temperature = Temperature(t_out, "K")
    phase = "liquid" if fraction == 0.0 else "gas" if fraction == 1.0 else "two-phase"
    component = _state(z, temperature, process.pressure, None if phase == "two-phase" else phase)
    _write_state(exchanger.outlets[f"{side}_out"], component, temperature, process.pressure, phase, mass)
    out = exchanger._write_outlet(f"{utility}_out", exchanger.inlets[f"{utility}_in"], t_u_out)
    if u["m_dot"] is None:
        # The solved flow goes on the outlet only: the inlet stays as given, so
        # a recycle pass solves it again instead of finding it over-specified.
        out._mass_flow = MassFlowRate(m_utility, "kg/s")
        out._molar_flow = None
    exchanger._trace_step("THERMAL", "flowsheet_duty_W", q_w)

    return {
        "Q": exchanger._wrap_heat(q_w, "W"),
        "hot_out_temperature": exchanger.hot_out.temperature,
        "cold_out_temperature": exchanger.cold_out.temperature,
        f"{side}_out_vapor_fraction": fraction,
        f"{utility}_mass_flow": MassFlowRate(m_utility, "kg/s"),
    }
