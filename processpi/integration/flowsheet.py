# processpi/flowsheet.py

from collections import defaultdict, deque
from typing import Dict, List, Optional, Union

from ..equipment.base import Equipment
from ..streams.energy import EnergyStream
from ..streams.material import MaterialStream
from ..units import MassFlowRate
from .recycle import plan, solve_loop


class Flowsheet:
    """
    A flowsheet manager for sequential simulation.

    Responsibilities:
    - Hold equipment + streams
    - Define explicit connections
    - Auto-build execution order from connections
    - Run equipment automatically
    - Collect results for summary

    Args:
        name: flowsheet name.
        verbose: print each unit as it runs, and how each recycle loop
            converged (default False: run quietly).
    """

    def __init__(self, name: str, verbose: bool = False):
        self.name = name
        self.verbose = verbose
        self.equipment: List[Equipment] = []
        self.material_streams: List[MaterialStream] = []
        self.energy_streams: List[EnergyStream] = []
        self.connections: List[Dict[str, Union[Equipment, MaterialStream, EnergyStream]]] = []

    # --------------------------
    # Add units + streams
    # --------------------------
    def add_equipment(self, unit: Equipment):
        self.equipment.append(unit)
        # Auto-register EnergyStream if present
        if hasattr(unit, "energy_stream") and unit.energy_stream is not None:
            if unit.energy_stream not in self.energy_streams:
                self.energy_streams.append(unit.energy_stream)

    def add_material_stream(self, stream: MaterialStream):
        self.material_streams.append(stream)

    def add_energy_stream(self, stream: EnergyStream):
        self.energy_streams.append(stream)

    def _ensure_unit_registered(self, unit: Equipment) -> None:
        if unit not in self.equipment:
            self.add_equipment(unit)

    def _ensure_stream_registered(self, stream: Union[MaterialStream, EnergyStream]) -> None:
        if isinstance(stream, MaterialStream) and stream not in self.material_streams:
            self.add_material_stream(stream)
        if isinstance(stream, EnergyStream) and stream not in self.energy_streams:
            self.add_energy_stream(stream)

    # --------------------------
    # Connections
    # --------------------------
    def connect(self, *args):
        """
        Connect stream between units using named ports.

        Preferred signature:
            connect(stream, from_unit, from_port, to_unit, to_port)

        Backward-compatible signature:
            connect(stream, to_unit, to_port)
        """
        if len(args) == 5:
            stream, from_unit, from_port, to_unit, to_port = args
        elif len(args) == 3:
            stream, to_unit, to_port = args
            from_unit = None
            from_port = None
        else:
            raise TypeError("connect expects either 3 args or 5 args.")

        if not isinstance(stream, (MaterialStream, EnergyStream)):
            raise TypeError("First argument must be MaterialStream or EnergyStream.")
        if not isinstance(to_unit, Equipment):
            raise TypeError("Destination unit must be an Equipment instance.")
        if from_unit is not None and not isinstance(from_unit, Equipment):
            raise TypeError("Source unit must be an Equipment instance.")

        self._ensure_stream_registered(stream)
        self._ensure_unit_registered(to_unit)
        if from_unit is not None:
            self._ensure_unit_registered(from_unit)

        # Validate destination inlet
        if to_port not in to_unit.inlets:
            raise ValueError(f"{to_unit.name}: inlet port '{to_port}' does not exist.")
        if to_unit.inlets[to_port] is not None and to_unit.inlets[to_port] is not stream:
            raise ValueError(f"{to_unit.name}: inlet port '{to_port}' already has a stream.")

        if from_unit is not None:
            # Validate source outlet
            if from_port not in from_unit.outlets:
                raise ValueError(f"{from_unit.name}: outlet port '{from_port}' does not exist.")
            if from_unit.outlets[from_port] is not None and from_unit.outlets[from_port] is not stream:
                raise ValueError(f"{from_unit.name}: outlet port '{from_port}' already has a stream.")

            from_unit.connect_outlet(from_port, stream) if from_unit.outlets[from_port] is None else None

        to_unit.connect_inlet(to_port, stream) if to_unit.inlets[to_port] is None else None

        conn = {
            "stream": stream,
            "from_unit": from_unit,
            "from_port": from_port,
            "to_unit": to_unit,
            "to_port": to_port,
        }
        if conn not in self.connections:
            self.connections.append(conn)

    # --------------------------
    # Dependency graph
    # --------------------------
    def _build_dependency_graph(self):
        """Build graph of unit dependencies based on connections"""
        graph = defaultdict(list)
        indegree = {u.name: 0 for u in self.equipment}

        for conn in self.connections:
            src: Optional[Equipment] = conn.get("from_unit")  # type: ignore[assignment]
            dst: Equipment = conn["to_unit"]  # type: ignore[assignment]
            if src is not None and src is not dst:
                graph[src.name].append(dst.name)
                indegree[dst.name] += 1

        return graph, indegree

    def _topological_order(self):
        """Return equipment execution order"""
        graph, indegree = self._build_dependency_graph()
        queue = deque([u.name for u in self.equipment if indegree[u.name] == 0])
        order = []

        while queue:
            u = queue.popleft()
            order.append(u)
            for v in graph[u]:
                indegree[v] -= 1
                if indegree[v] == 0:
                    queue.append(v)

        if len(order) != len(self.equipment):
            raise RuntimeError("Cyclic dependency detected!")

        return order

    # --------------------------
    # Simulation
    # --------------------------
    def run(
        self,
        tear_streams: Optional[List[Union[MaterialStream, str]]] = None,
        method: str = "wegstein",
        max_iterations: int = 100,
        tolerance: float = 1e-6,
        q_min: float = -5.0,
        q_max: float = 0.0,
    ):
        """
        Topologically sorted flowsheet solve, with recycle loops converged on
        tear streams (see ``processpi.integration.recycle``).

        Args:
            tear_streams: streams (or their names) to tear; by default one is
                chosen in every loop.
            method: "wegstein" (default) or "direct" (successive substitution).
            max_iterations: passes allowed per loop.
            tolerance: largest relative change of a tear stream's species molar
                flows (relative to its total), temperature and pressure.
            q_min, q_max: bounds on Wegstein's q.

        Returns the convergence report, also kept as ``self.convergence``:
        ``{"converged": bool, "loops": [one report per loop]}``.
        """
        if method not in ("wegstein", "direct"):
            raise ValueError(f"method must be 'wegstein' or 'direct', not {method!r}.")
        blocks = plan(self.equipment, self.connections, tear_streams)
        loops = []
        # The order the units ran in: {"unit": name}, or
        # {"loop": [names in pass order], "tear_streams": [names]} for a recycle loop.
        self.run_order: List[Dict] = []
        if not any(kind == "loop" for kind, *_ in blocks):
            # No recycle: the order flowsheets have always run in.
            name_to_unit = {u.name: u for u in self.equipment}
            for uname in self._topological_order():
                unit = name_to_unit[uname]
                self._announce(unit)
                unit.data = unit.simulate()
                self.run_order.append({"unit": unit.name})
        else:
            for kind, *rest in blocks:
                if kind == "unit":
                    self._announce(rest[0])
                    rest[0].data = rest[0].simulate()
                    self.run_order.append({"unit": rest[0].name})
                else:
                    order, tears = rest
                    self.run_order.append({"loop": [u.name for u in order],
                                           "tear_streams": [c["stream"].name for c in tears]})
                    report = solve_loop(order, tears, max_iterations, tolerance, method,
                                        q_min, q_max, self._announce)
                    loops.append(report)
                    if self.verbose:
                        state = "converged" if report["converged"] else "NOT converged"
                        print(f"Loop {', '.join(report['units'])}: {state} in {report['iterations']} passes "
                              f"(tear: {', '.join(report['tear_streams'])}, error {report['error']:.3g})")
        self.convergence = {"converged": all(r["converged"] for r in loops), "loops": loops}
        return self.convergence

    def _announce(self, unit):
        if self.verbose:
            print(f"Running {unit.name} ({unit.__class__.__name__})")

    def solve_sequential(self):
        """Simple sequential solve in registration order."""
        for unit in self.equipment:
            self._announce(unit)
            unit.data = unit.simulate()

    # --------------------------
    # Stream table
    # --------------------------
    def _all_streams(self) -> List[MaterialStream]:
        """Registered material streams, then any other stream on a unit port, in unit order."""
        streams = list(self.material_streams)
        seen = {id(s) for s in streams}
        for unit in self.equipment:
            for ports in (unit.inlets, unit.outlets):
                for stream in ports.values_ordered():
                    if isinstance(stream, MaterialStream) and id(stream) not in seen:
                        streams.append(stream)
                        seen.add(id(stream))
        return streams

    def stream_table(self) -> List[Dict]:
        """
        One row per material stream: ``stream``, ``from`` and ``to``
        ("unit:port", or None at the flowsheet boundary), ``phase``,
        ``temperature``, ``pressure``, ``mass_flow``, ``molar_flow``,
        ``composition`` ({name: fraction}) and its ``basis``.
        """
        sources, destinations = {}, {}
        for unit in self.equipment:
            for port, stream in zip(unit.outlets._order, unit.outlets.values_ordered()):
                if stream is not None:
                    sources[id(stream)] = f"{unit.name}:{port}"
            for port, stream in zip(unit.inlets._order, unit.inlets.values_ordered()):
                if stream is not None:
                    destinations[id(stream)] = f"{unit.name}:{port}"
        rows = []
        for s in self._all_streams():
            molar = s.molar_flow()
            mass = s.mass_flow()
            if mass is None and molar is not None and s.avg_mw():
                mass = MassFlowRate(molar.to("mol/s").value * s.avg_mw(), "kg/s")
            rows.append({
                "stream": s.name,
                "from": sources.get(id(s)),
                "to": destinations.get(id(s)),
                "phase": s.phase,
                "temperature": s.temperature,
                "pressure": s.pressure,
                "mass_flow": mass,
                "molar_flow": molar,
                "composition": dict(s.components),
                "basis": s.basis,
            })
        return rows

    def print_stream_table(self) -> None:
        """Print the stream table: T in C, P in bar, flows in kg/s and mol/s, mole or mass fractions."""
        print(self.format_stream_table())

    def format_stream_table(self) -> str:
        """The stream table as text, as print_stream_table() prints it."""
        def num(value, unit, fmt):
            # .value is always in the base unit; the converted number is original_value.
            return "-" if value is None else format(value.to(unit).original_value, fmt)

        titles = ["Stream", "From", "To", "Phase", "T, C", "P, bar", "kg/s", "mol/s"]
        widths = [14, 16, 16, 8, 9, 9, 11, 11]  # the minimum width of each column
        text_columns = 4                         # left-aligned; the numbers are right-aligned
        rows = []
        for row in self.stream_table():
            comp = ", ".join(f"{n} {x:.4f}" for n, x in row["composition"].items())
            if comp and row["basis"] == "mass":
                comp += " (mass)"
            rows.append((
                [row["stream"], row["from"] or "-", row["to"] or "-", row["phase"] or "-",
                 num(row["temperature"], "C", ".2f"), num(row["pressure"], "bar", ".4f"),
                 num(row["mass_flow"], "kg/s", ".5g"), num(row["molar_flow"], "mol/s", ".5g")],
                comp,
            ))
        # A long name or number widens its column, so neighbours never run together.
        for cells, _ in rows:
            for i, cell in enumerate(cells):
                widths[i] = max(widths[i], len(cell) + (2 if i < text_columns else 1))

        def line(cells):
            return "".join(
                cell.ljust(widths[i]) if i < text_columns else cell.rjust(widths[i]) for i, cell in enumerate(cells)
            )

        header = line(titles) + "  Composition"
        lines = [f"Flowsheet: {self.name}", header, "-" * len(header)]
        lines += [f"{line(cells)}  {comp}" for cells, comp in rows]
        return "\n".join(lines)

    def summary(self):
        print(f"\nFlowsheet: {self.name}")
        print("=" * 40)
        for unit in self.equipment:
            print(f"{unit.name} ({unit.__class__.__name__})")
            if hasattr(unit, "data"):
                for k, v in unit.data.items():
                    print(f"  {k}: {v}")
            print("-" * 30)
