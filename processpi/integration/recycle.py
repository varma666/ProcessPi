"""
Recycle loops in a Flowsheet: tear streams, solved by direct substitution or
Wegstein's method (the sequential-modular approach of Aspen Plus and other
simulators).

Perry's Chemical Engineers' Handbook, 8th ed., p. 3-89: when a process has a
recycle, "the flow rates, temperature, and pressure of the unknown recycle
stream are guessed, and the calculations proceed as before. When one reaches
the end of the process, where the recycle stream is formed ... it is necessary
to check to see if the recycle stream is the same as assumed." That stream is
the tear stream.

The units are grouped into loops (strongly connected parts of the unit graph,
Tarjan's algorithm). In each loop the tear streams are the streams that close
a cycle in a depth-first walk from the loop's entry units, unless the user
names them. One pass runs the loop's units once in order; the tear stream's
species molar flows, temperature and pressure before the pass (x) are compared
with those the pass produced (g = F(x)).

Wegstein's update, Perry's 8th ed., p. 3-44, applied to each variable:

    x_{k+1} = q x_k + (1 - q) F(x_k),   q = s / (s - 1),
    s = (F(x_k) - F(x_{k-1})) / (x_k - x_{k-1})

q < 0 accelerates a monotonic approach, 0 < q < 1 damps an oscillating one;
q = 0 is direct substitution. q is bounded to [q_min, q_max], by default
[-5, 0], the usual bounded-Wegstein defaults.
"""

import warnings
from math import inf, isfinite
from typing import Dict, List, Optional, Sequence, Tuple

from ..components.base import Component
from ..components.mixture import Mixture
from ..equipment.mixing import _state, _write_state

_T = "__temperature_K__"
_P = "__pressure_Pa__"


# ----------------------------------------------------------------------
# Loops and tear streams
# ----------------------------------------------------------------------
def _edges(units, connections):
    """(source unit, destination unit, connection) for every unit-to-unit connection."""
    out = []
    for conn in connections:
        src, dst = conn.get("from_unit"), conn.get("to_unit")
        if src is not None and dst is not None and src in units and dst in units:
            out.append((src, dst, conn))
    return out


def _strongly_connected(units, edges) -> List[List]:
    """Tarjan's algorithm; returns the components in topological order of the condensed graph."""
    index = {u: i for i, u in enumerate(units)}
    succ = {i: [] for i in range(len(units))}
    for src, dst, _ in edges:
        succ[index[src]].append(index[dst])
    counter, stack, on_stack = [0], [], set()
    low, num, result = {}, {}, []

    def visit(v):
        num[v] = low[v] = counter[0]
        counter[0] += 1
        stack.append(v)
        on_stack.add(v)
        for w in succ[v]:
            if w not in num:
                visit(w)
                low[v] = min(low[v], low[w])
            elif w in on_stack:
                low[v] = min(low[v], num[w])
        if low[v] == num[v]:
            comp = []
            while True:
                w = stack.pop()
                on_stack.discard(w)
                comp.append(w)
                if w == v:
                    break
            result.append(sorted(comp))

    for v in range(len(units)):
        if v not in num:
            visit(v)
    # Tarjan emits a component after everything downstream of it.
    return [[units[i] for i in comp] for comp in reversed(result)]


def _order(units, edges) -> Optional[List]:
    """Kahn's topological order of units over edges, ties in registration order; None if cyclic."""
    indeg = {u: 0 for u in units}
    succ = {u: [] for u in units}
    for src, dst, _ in edges:
        succ[src].append(dst)
        indeg[dst] += 1
    ready = [u for u in units if indeg[u] == 0]
    order = []
    while ready:
        u = ready.pop(0)
        order.append(u)
        for v in succ[u]:
            indeg[v] -= 1
            if indeg[v] == 0:
                ready.append(v)
                ready.sort(key=units.index)
    return order if len(order) == len(units) else None


def _auto_tears(units, internal, entries) -> List:
    """Edges that close a cycle in a depth-first walk from the entry units (back edges)."""
    succ = {u: [] for u in units}
    for edge in internal:
        succ[edge[0]].append(edge)
    state, tears = {}, []

    def walk(u):
        state[u] = "open"
        for edge in succ[u]:
            v = edge[1]
            if state.get(v) == "open":
                tears.append(edge)
            elif v not in state:
                walk(v)
        state[u] = "done"

    for u in list(entries) + list(units):
        if u not in state:
            walk(u)
    return tears


def plan(equipment, connections, tear_streams: Optional[Sequence] = None) -> List[Tuple]:
    """
    The run plan: ("unit", unit) for a unit outside any loop, or
    ("loop", [units in pass order], [tear connections]) for a recycle loop,
    in an order where every block's feeds come from blocks before it.
    """
    units = list(equipment)
    edges = _edges(units, connections)
    named = None
    if tear_streams is not None:
        named = {s if isinstance(s, str) else s.name for s in tear_streams}
    blocks = []
    for comp in _strongly_connected(units, edges):
        members = set(comp)
        internal = [e for e in edges if e[0] in members and e[1] in members]
        if len(comp) == 1 and not internal:
            blocks.append(("unit", comp[0]))
            continue
        if named is not None:
            tears = [e for e in internal if e[2]["stream"].name in named]
        else:
            fed_from_outside = {e[1] for e in edges if e[1] in members and e[0] not in members}
            entries = [u for u in comp if u in fed_from_outside] or comp[:1]
            tears = _auto_tears(comp, internal, entries)
        kept = [e for e in internal if e not in tears]
        order = _order(comp, kept)
        if order is None:
            names = ", ".join(u.name for u in comp)
            raise ValueError(
                f"The tear streams given do not break every loop through {names}; "
                "name a stream in each loop."
            )
        blocks.append(("loop", order, [e[2] for e in tears]))
    return blocks


# ----------------------------------------------------------------------
# Tear stream state
# ----------------------------------------------------------------------
def _species_classes(component) -> Dict[str, type]:
    if isinstance(component, Mixture):
        return {n: component.component_class(n) for n in component.component_names}
    if isinstance(component, Component):
        return {component.name: type(component)}
    return {}


def read_state(stream):
    """
    ({variable: value}, {species name: class}, phase) of a tear stream, or
    None when it has no state yet (no component, flow, temperature or pressure).
    Variables are the species molar flows (mol/s), the temperature (K) and the
    pressure (Pa).
    """
    if stream.component is None or stream.temperature is None or stream.pressure is None:
        return None
    molar = stream.molar_flow()
    if molar is None:
        return None
    n = molar.to("mol/s").value
    fractions = dict(stream.components)
    if stream.basis == "mass":
        moles = {c: w / stream.molecular_weights[c] for c, w in fractions.items()}
        total = sum(moles.values())
        fractions = {c: v / total for c, v in moles.items()}
    vector = {name: n * x for name, x in fractions.items()}
    vector[_T] = stream.temperature.to("K").value
    vector[_P] = stream.pressure.to("Pa").value
    return vector, _species_classes(stream.component), stream.phase


def write_state(stream, vector, classes, phase) -> None:
    """Put a tear-stream estimate into the stream, the way the units write their outlets."""
    from ..units import Pressure, Temperature

    flows = {name: max(0.0, v) for name, v in vector.items() if name not in (_T, _P)}
    total = sum(flows.values())
    if total <= 0:
        flows = {name: 1.0 for name in flows}
    species = {classes[name]: v / sum(flows.values()) for name, v in flows.items() if v > 0}
    temperature = Temperature(vector[_T], "K")
    pressure = Pressure(vector[_P], "Pa")
    component = _state(species, temperature, pressure, phase)
    mass = sum(max(0.0, vector[name]) * float(classes[name].molecular_weight) for name in flows) / 1000.0
    _write_state(stream, component, temperature, pressure, phase, mass if total > 0 else 0.0)


def relative_error(x: Dict[str, float], g: Dict[str, float]) -> float:
    """Largest change, relative to the total molar flow (species), the temperature and the pressure."""
    names = (set(x) | set(g)) - {_T, _P}
    total = max(sum(abs(g.get(n, 0.0)) for n in names), 1e-30)
    err = max((abs(g.get(n, 0.0) - x.get(n, 0.0)) / total for n in names), default=0.0)
    for key in (_T, _P):
        err = max(err, abs(g[key] - x[key]) / max(abs(g[key]), 1e-30))
    return err


def wegstein(x: Dict, g: Dict, x_prev: Optional[Dict], g_prev: Optional[Dict],
             q_min: float, q_max: float) -> Dict[str, float]:
    """Next estimate per variable; direct substitution (q = 0) where no secant is available."""
    new = {}
    for key in set(x) | set(g):
        xk, gk = x.get(key, 0.0), g.get(key, 0.0)
        q = 0.0
        if x_prev is not None and g_prev is not None:
            dx = xk - x_prev.get(key, 0.0)
            if dx != 0.0:
                s = (gk - g_prev.get(key, 0.0)) / dx
                if s != 1.0:
                    q = s / (s - 1.0)
                    q = min(max(q, q_min), q_max) if isfinite(q) else 0.0
        new[key] = q * xk + (1.0 - q) * gk
    return new


def solve_loop(order, tears, max_iterations: int, tolerance: float, method: str,
               q_min: float, q_max: float, announce) -> Dict:
    """Converge one loop; returns its report."""
    streams = [conn["stream"] for conn in tears]
    x = {id(s): read_state(s) for s in streams}
    unset = [conn for conn in tears if x[id(conn["stream"])] is None]
    prev = {id(s): None for s in streams}
    history: List[float] = []
    converged = False

    for iteration in range(1, max_iterations + 1):
        # A tear stream with no estimate yet is left out of the first pass,
        # as if it carried no flow (a mixer skips an unconnected inlet).
        detached = []
        if iteration == 1:
            for conn in unset:
                unit, port = conn["to_unit"], conn["to_port"]
                if unit.inlets[port] is conn["stream"]:
                    unit.inlets[port] = None
                    detached.append((unit, port, conn["stream"]))
        try:
            for unit in order:
                if iteration == 1:
                    announce(unit)
                unit.data = unit.simulate()
        except Exception as exc:
            if detached:
                names = ", ".join(s.name for _, _, s in detached)
                raise ValueError(
                    f"The recycle loop could not start with tear stream(s) {names} empty ({exc}). "
                    "Give each tear stream an estimate: a component, flow, temperature and pressure."
                ) from exc
            raise
        finally:
            for unit, port, stream in detached:
                unit.inlets[port] = stream

        g = {}
        for s in streams:
            state = read_state(s)
            if state is None:
                raise ValueError(f"Tear stream '{s.name}' has no flow or state after a pass of the loop.")
            g[id(s)] = state

        err = 0.0
        for s in streams:
            if x[id(s)] is None:
                err = inf
            else:
                err = max(err, relative_error(x[id(s)][0], g[id(s)][0]))
        history.append(err)
        if err <= tolerance:
            converged = True
            break

        for s in streams:
            gv, classes, phase = g[id(s)]
            xv = x[id(s)][0] if x[id(s)] is not None else None
            if method == "wegstein" and xv is not None:
                p = prev[id(s)]
                nxt = wegstein(xv, gv, p[0] if p else None, p[1] if p else None, q_min, q_max)
                prev[id(s)] = (xv, gv)
            else:
                nxt = dict(gv)
                prev[id(s)] = (xv, gv) if xv is not None else None
            write_state(s, nxt, classes, phase)
            x[id(s)] = (nxt, classes, phase)

    report = {
        "units": [u.name for u in order],
        "tear_streams": [s.name for s in streams],
        "method": method,
        "iterations": len(history),
        "error": history[-1] if history else None,
        "history": history,
        "converged": converged,
    }
    if not converged:
        warnings.warn(
            f"Recycle loop through {', '.join(report['units'])} did not converge in {max_iterations} "
            f"passes (relative error {report['error']:.3g}, tolerance {tolerance:g}).",
            stacklevel=3,
        )
    return report
