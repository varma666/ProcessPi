"""
Fit/run interface for a whole flowsheet, the same pattern as PipelineEngine,
HeatExchangerEngine and DistillationEngine:

    model = FlowsheetEngine("Flash with liquid recycle")
    model.fit(connections=[
        (feed, mixer, "in1"),                       # a feed into a unit
        (mixed, mixer, "out", drum, "in"),          # unit to unit
        (liquid, drum, "liquid", split, "in"),
        (recycle, split, "recycle", mixer, "in2"),  # closes the recycle loop
        (vapor, drum, "vapor"),                     # a product out of a unit
        (product, split, "product"),
    ])
    results = model.run()
    print(results.summary())

`fit()` checks the whole layout (types, ports, names, tear streams, loops)
before anything runs, and returns the engine. `run()` builds a Flowsheet,
solves it (recycle loops on tear streams, see processpi.integration.recycle)
and returns FlowsheetResults. A Flowsheet built by hand can be run the same
way with `fit(flowsheet=fs)`.
"""

from __future__ import annotations

import warnings
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Sequence, Union

from ..equipment.base import Equipment
from ..streams.energy import EnergyStream
from ..streams.material import MaterialStream
from .flowsheet import Flowsheet
from .recycle import plan

_METHODS = ("wegstein", "direct")

# Display unit of each kind of quantity in summary().
_DISPLAY = {
    "Temperature": ("C", ".2f"),
    "Pressure": ("bar", ".4f"),
    "HeatFlow": ("kW", ".2f"),
    "Power": ("kW", ".2f"),
    "MassFlowRate": ("kg/s", ".5g"),
    "MolarFlowRate": ("mol/s", ".5g"),
}


def _fmt(key: str, value: Any) -> str:
    """One value of a unit's data, in the units of the stream table."""
    kind = type(value).__name__
    if kind in _DISPLAY and hasattr(value, "to"):
        unit, spec = _DISPLAY[kind]
        return f"{format(value.to(unit).original_value, spec)} {unit}"
    if isinstance(value, bool) or value is None:
        return str(value)
    if isinstance(value, (int, float)):
        if key.endswith("_w"):  # a heat duty in W, such as FlashDrum's duty_w
            return f"{value / 1000.0:.2f} kW"
        return format(value, ".4g")
    if isinstance(value, dict):
        if all(isinstance(v, float) for v in value.values()):
            return ", ".join(f"{k} {v:.4f}" for k, v in value.items())
        if all(type(v).__name__ in _DISPLAY or isinstance(v, (int, float)) for v in value.values()):
            return ", ".join(f"{k} {_fmt(key, v)}" for k, v in value.items())
        return f"{len(value)} entries"
    if isinstance(value, (list, tuple)):
        if len(value) <= 3 and all(isinstance(v, (str, int, float)) for v in value):
            return ", ".join(str(v) for v in value)
        return f"{len(value)} items"
    return str(value)


@dataclass
class FlowsheetResults:
    """
    Results of FlowsheetEngine.run(). `data` holds every value:

    - ``name``: the flowsheet's name
    - ``converged``: True when every recycle loop converged (also True with no loop)
    - ``run_order``: one entry per step, ``{"unit": name}`` or, for a recycle
      loop, its report: ``{"loop": [unit names], "tear_streams", "method",
      "iterations", "error", "history", "converged"}``
    - ``units``: ``{name: {"type": class name, "data": the unit's simulate() result}}``
    - ``streams``: the stream table, one row per material stream (see Flowsheet.stream_table)
    - ``stream_table_text``: the stream table as text
    - ``warnings``: the warnings given while the flowsheet ran
    """

    data: Dict[str, Any]
    flowsheet: Optional[Flowsheet] = field(default=None, repr=False)

    def __getitem__(self, key: str) -> Any:
        return self.data[key]

    def get(self, key: str, default: Any = None) -> Any:
        return self.data.get(key, default)

    @property
    def converged(self) -> bool:
        return self.data["converged"]

    def unit(self, name: str) -> Dict[str, Any]:
        """The simulate() result of the unit called `name`."""
        units = self.data["units"]
        if name not in units:
            raise KeyError(f"No unit '{name}' in flowsheet '{self.data['name']}'; units: {', '.join(units)}.")
        return units[name]["data"]

    def stream(self, name: str) -> Dict[str, Any]:
        """The stream table row of the stream called `name`."""
        for row in self.data["streams"]:
            if row["stream"] == name:
                return row
        names = ", ".join(row["stream"] for row in self.data["streams"])
        raise KeyError(f"No stream '{name}' in flowsheet '{self.data['name']}'; streams: {names}.")

    def stream_table(self) -> List[Dict[str, Any]]:
        return self.data["streams"]

    def summary(self) -> str:
        d = self.data
        lines: List[str] = []
        title = f"FLOWSHEET: {d['name']}"
        lines += ["=" * len(title), title, "=" * len(title)]
        loops = [step for step in d["run_order"] if "loop" in step]
        if not loops:
            status = "solved (no recycle loop)"
        elif d["converged"]:
            status = "converged"
        else:
            status = "NOT converged"
        lines.append(f"Status   : {status}")
        lines.append(f"Units    : {len(d['units'])}")
        lines.append(f"Streams  : {len(d['streams'])}")

        def section(name):
            lines.extend(["", name, "-" * len(name)])

        section("Run order")
        for i, step in enumerate(d["run_order"], 1):
            if "unit" in step:
                lines.append(f"{i}. {step['unit']} ({d['units'][step['unit']]['type']})")
                continue
            state = "converged" if step["converged"] else "NOT converged"
            lines.append(f"{i}. Recycle loop {' -> '.join(step['loop'])}")
            lines.append(f"   tear stream {', '.join(step['tear_streams'])}, {step['method']}: "
                         f"{state} in {step['iterations']} passes (error {step['error']:.2g})")

        section("Units")
        for name, unit in d["units"].items():
            lines.append(f"{name} ({unit['type']})")
            items = list((unit["data"] or {}).items())
            width = max((len(k) for k, _ in items), default=0)
            for key, value in items:
                lines.append(f"  {key:<{width}} : {_fmt(key, value)}")

        section("Streams")
        lines.extend(d["stream_table_text"].splitlines()[1:])

        if d["warnings"]:
            section("Warnings")
            lines.extend(f"- {w}" for w in d["warnings"])
        return "\n".join(lines)


class FlowsheetEngine:
    """
    Flowsheet simulation engine.

    Usage:
        1. Instantiate the engine: `model = FlowsheetEngine("Plant")`
        2. Describe the flowsheet with `.fit(connections=[...])`
        3. Run it: `results = model.run()`
        4. Read the results: `results.summary()`, `results.unit("V-101")`,
           `results.stream("vapor")`, `results.converged`

    A connection is a tuple:

    - ``(stream, from_unit, from_port, to_unit, to_port)``: unit to unit
    - ``(stream, unit, port)``: a feed when `port` is an inlet of `unit`,
      a product when it is an outlet

    The units are the ones the connections name. Streams appear in the stream
    table in the order the connections give them.
    """

    def __init__(self, name: Optional[str] = None, verbose: bool = False, **kwargs: Any) -> None:
        self.name = name or "Flowsheet"
        self.verbose = verbose
        self.data: Dict[str, Any] = {}
        self.flowsheet: Optional[Flowsheet] = None
        self._results: Optional[FlowsheetResults] = None
        if kwargs:
            self.fit(**kwargs)

    # ------------------------------------------------------------------
    # fit
    # ------------------------------------------------------------------
    def fit(
        self,
        connections: Optional[Sequence[Sequence[Any]]] = None,
        flowsheet: Optional[Flowsheet] = None,
        tear_streams: Optional[Sequence[Union[MaterialStream, str]]] = None,
        method: str = "wegstein",
        max_iterations: int = 100,
        tolerance: float = 1e-6,
        q_min: float = -5.0,
        q_max: float = 0.0,
    ) -> "FlowsheetEngine":
        """
        Check and store the flowsheet for the next run().

        Args:
            connections: the connection tuples (see the class docstring).
            flowsheet: a Flowsheet already connected by hand, instead of
                `connections`.
            tear_streams, method, max_iterations, tolerance, q_min, q_max:
                as Flowsheet.run().

        Raises:
            TypeError: a connection that is not a tuple of 3 or 5, or a
                stream or unit of the wrong type.
            ValueError: an unknown port, a port or stream used twice, two
                units or two streams with the same name, a tear stream that
                is not between two units of a loop, tear streams that leave
                a loop unbroken, or a bad solver setting.
        """
        if (connections is None) == (flowsheet is None):
            raise ValueError("fit() needs either connections or a flowsheet, not both.")
        if method not in _METHODS:
            raise ValueError(f"method must be 'wegstein' or 'direct', not {method!r}.")
        if isinstance(max_iterations, bool) or not isinstance(max_iterations, int) or max_iterations < 1:
            raise ValueError(f"max_iterations must be a whole number of at least 1, not {max_iterations!r}.")
        if not tolerance > 0:
            raise ValueError(f"tolerance must be positive, not {tolerance!r}.")
        if not q_min <= q_max < 1:
            raise ValueError(f"Wegstein bounds need q_min <= q_max < 1, got q_min={q_min}, q_max={q_max}.")

        if flowsheet is not None:
            if not isinstance(flowsheet, Flowsheet):
                raise TypeError(f"flowsheet must be a Flowsheet, got {type(flowsheet).__name__}.")
            units, links, products = list(flowsheet.equipment), list(flowsheet.connections), []
            if self.name == "Flowsheet":
                self.name = flowsheet.name
        else:
            units, links, products = self._read_connections(connections)
        self._check_names(units, links, products)
        tears = self._check_tears(units, links, tear_streams)

        self.data = {
            "units": units,
            "connections": links,
            "products": products,
            "flowsheet": flowsheet,
            "solver": {
                "tear_streams": tears,
                "method": method,
                "max_iterations": max_iterations,
                "tolerance": tolerance,
                "q_min": q_min,
                "q_max": q_max,
            },
        }
        self.flowsheet = None
        self._results = None
        return self

    @staticmethod
    def _read_connections(connections):
        """Turn the tuples into Flowsheet-style connections, checking every port; nothing is connected yet."""
        if isinstance(connections, (str, bytes)) or not isinstance(connections, Sequence) or not connections:
            raise TypeError("connections must be a non-empty list of tuples.")
        units: List[Equipment] = []
        links: List[Dict[str, Any]] = []      # feeds and unit-to-unit, the Flowsheet.connect forms
        products: List[Dict[str, Any]] = []   # (stream, unit, outlet port)
        inlet_used: Dict[tuple, Any] = {}
        outlet_used: Dict[tuple, Any] = {}
        stream_to: Dict[int, str] = {}
        stream_from: Dict[int, str] = {}

        def add_unit(unit):
            if not isinstance(unit, Equipment):
                raise TypeError(f"{unit!r} is not an Equipment unit.")
            if unit not in units:
                units.append(unit)

        def use(ports, used, unit, port, stream, side):
            key = (id(unit), port)
            if key in used and used[key] is not stream:
                raise ValueError(f"{unit.name}: {side} port '{port}' is given two streams, "
                                 f"'{used[key].name}' and '{stream.name}'.")
            held = ports[port]
            if held is not None and held is not stream:
                raise ValueError(f"{unit.name}: {side} port '{port}' already holds stream '{held.name}'.")
            used[key] = stream

        def at_inlet(stream, unit, port):
            if port not in unit.inlets:
                raise ValueError(f"{unit.name}: no inlet port '{port}'; inlets: {', '.join(unit.inlets._order)}.")
            use(unit.inlets, inlet_used, unit, port, stream, "inlet")
            where = f"{unit.name}:{port}"
            if stream_to.setdefault(id(stream), where) != where:
                raise ValueError(f"Stream '{stream.name}' goes to two inlets, {stream_to[id(stream)]} and {where}; "
                                 "use a Splitter to divide a stream.")

        def at_outlet(stream, unit, port):
            if port not in unit.outlets:
                raise ValueError(f"{unit.name}: no outlet port '{port}'; outlets: {', '.join(unit.outlets._order)}.")
            use(unit.outlets, outlet_used, unit, port, stream, "outlet")
            where = f"{unit.name}:{port}"
            if stream_from.setdefault(id(stream), where) != where:
                raise ValueError(f"Stream '{stream.name}' comes from two outlets, {stream_from[id(stream)]} and "
                                 f"{where}; use a Mixer to combine streams.")

        for i, conn in enumerate(connections, 1):
            if not isinstance(conn, (tuple, list)) or len(conn) not in (3, 5):
                raise TypeError(f"Connection {i} must be a tuple (stream, unit, port) or "
                                f"(stream, from_unit, from_port, to_unit, to_port), got {conn!r}.")
            stream = conn[0]
            if not isinstance(stream, (MaterialStream, EnergyStream)):
                raise TypeError(f"Connection {i}: the first item must be a MaterialStream or EnergyStream, "
                                f"got {type(stream).__name__}.")
            if len(conn) == 5:
                _, src, src_port, dst, dst_port = conn
                add_unit(src)
                add_unit(dst)
                at_outlet(stream, src, src_port)
                at_inlet(stream, dst, dst_port)
                links.append({"stream": stream, "from_unit": src, "from_port": src_port,
                              "to_unit": dst, "to_port": dst_port})
                continue
            _, unit, port = conn
            add_unit(unit)
            is_in, is_out = port in unit.inlets, port in unit.outlets
            if is_in and is_out:
                raise ValueError(f"{unit.name}: '{port}' is both an inlet and an outlet; "
                                 "give the connection as (stream, from_unit, from_port, to_unit, to_port).")
            if is_in:
                at_inlet(stream, unit, port)
                links.append({"stream": stream, "from_unit": None, "from_port": None,
                              "to_unit": unit, "to_port": port})
            elif is_out:
                at_outlet(stream, unit, port)
                products.append({"stream": stream, "unit": unit, "port": port})
            else:
                raise ValueError(f"{unit.name}: no port '{port}'; inlets: {', '.join(unit.inlets._order)}; "
                                 f"outlets: {', '.join(unit.outlets._order)}.")
        # A product that is also a feed somewhere is a unit-to-unit stream given in two halves.
        for prod in products:
            for link in links:
                if link["stream"] is prod["stream"] and link["from_unit"] is None:
                    raise ValueError(f"Stream '{prod['stream'].name}' is given as a product of {prod['unit'].name} "
                                     f"and a feed of {link['to_unit'].name}; give it as one connection "
                                     "(stream, from_unit, from_port, to_unit, to_port).")
        return units, links, products

    @staticmethod
    def _check_names(units, links, products) -> None:
        """Units are told apart by name (the flowsheet's graph), and streams too (stream table, tear streams)."""
        seen: Dict[str, Any] = {}
        for unit in units:
            if seen.setdefault(unit.name, unit) is not unit:
                raise ValueError(f"Two units are called '{unit.name}'; give each unit its own name.")
        seen = {}
        for stream in [c["stream"] for c in links] + [p["stream"] for p in products]:
            if isinstance(stream, MaterialStream) and seen.setdefault(stream.name, stream) is not stream:
                raise ValueError(f"Two streams are called '{stream.name}'; give each stream its own name.")

    @staticmethod
    def _check_tears(units, links, tear_streams) -> Optional[List[str]]:
        """Named tear streams must run between two units of the same loop; plan() checks they break every loop."""
        names = None
        if tear_streams is not None:
            if isinstance(tear_streams, (str, MaterialStream)):
                tear_streams = [tear_streams]
            names = []
            for tear in tear_streams:
                if not isinstance(tear, (str, MaterialStream)):
                    raise TypeError(f"A tear stream is a MaterialStream or its name, got {type(tear).__name__}.")
                names.append(tear if isinstance(tear, str) else tear.name)
            internal = {c["stream"].name for c in links if c["from_unit"] is not None}
            for name in names:
                if name not in internal:
                    raise ValueError(f"Tear stream '{name}' is not a stream between two units of the flowsheet.")
        blocks = plan(units, links, names)  # raises if the tear streams leave a loop unbroken
        if names is not None:
            torn = {c["stream"].name for kind, *rest in blocks if kind == "loop" for c in rest[1]}
            for name in names:
                if name not in torn:
                    raise ValueError(f"Tear stream '{name}' is not in a recycle loop.")
        return names

    # ------------------------------------------------------------------
    # run
    # ------------------------------------------------------------------
    def _build(self) -> Flowsheet:
        if self.data["flowsheet"] is not None:
            fs = self.data["flowsheet"]
            fs.verbose = fs.verbose or self.verbose
            return fs
        fs = Flowsheet(self.name, verbose=self.verbose)
        for unit in self.data["units"]:
            fs.add_equipment(unit)
        for link in self.data["connections"]:
            if link["from_unit"] is None:
                fs.connect(link["stream"], link["to_unit"], link["to_port"])
            else:
                fs.connect(link["stream"], link["from_unit"], link["from_port"], link["to_unit"], link["to_port"])
        for prod in self.data["products"]:
            stream, unit, port = prod["stream"], prod["unit"], prod["port"]
            if unit.outlets[port] is None:
                unit.connect_outlet(port, stream)
            fs._ensure_stream_registered(stream)
        return fs

    def run(self) -> FlowsheetResults:
        """Solve the fitted flowsheet and return the results."""
        if not self.data:
            raise RuntimeError("Configure the model first using model.fit(...).")
        fs = self._build()
        solver = self.data["solver"]
        with warnings.catch_warnings(record=True) as caught:
            warnings.simplefilter("always")
            report = fs.run(
                tear_streams=solver["tear_streams"],
                method=solver["method"],
                max_iterations=solver["max_iterations"],
                tolerance=solver["tolerance"],
                q_min=solver["q_min"],
                q_max=solver["q_max"],
            )
        # Give the warnings back to the caller's filters, and keep their text.
        messages: List[str] = []
        for w in caught:
            warnings.warn_explicit(w.message, w.category, w.filename, w.lineno)
            text = str(w.message)
            if text not in messages:
                messages.append(text)

        loop_reports = iter(report["loops"])
        run_order = []
        for step in fs.run_order:
            if "unit" in step:
                run_order.append({"unit": step["unit"]})
            else:
                loop = next(loop_reports)
                run_order.append({"loop": loop["units"], **{k: v for k, v in loop.items() if k != "units"}})

        results = FlowsheetResults(
            data={
                "name": fs.name,
                "converged": report["converged"],
                "run_order": run_order,
                "units": {u.name: {"type": u.__class__.__name__, "data": getattr(u, "data", None)}
                          for u in fs.equipment},
                "streams": fs.stream_table(),
                "stream_table_text": fs.format_stream_table(),
                "warnings": messages,
            },
            flowsheet=fs,
        )
        self.flowsheet = fs
        self._results = results
        return results

    def summary(self) -> Optional[str]:
        if self._results is None:
            return None
        return self._results.summary()

    def results(self) -> FlowsheetResults:
        if self._results is None:
            raise RuntimeError("Run the model first using model.run().")
        return self._results
