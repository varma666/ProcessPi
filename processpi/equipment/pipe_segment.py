"""
PipeSegment: a line between two flowsheet units, with its pressure drop.

    from processpi.equipment import PipeSegment
    from processpi.pipelines import Fitting
    from processpi.units import Diameter, Length

    line = PipeSegment("L-101", nominal_diameter=Diameter(4, "in"), schedule="40",
                       length=Length(100, "m"),
                       fittings=[Fitting("standard_elbow_90_deg", quantity=4)])
    line.connect_inlet("in", feed)
    line.connect_outlet("out", outlet)
    line.simulate()         # outlet: the feed at a lower pressure

A ``Flowsheet`` runs ``Equipment`` units, and the pipes of the library are
``processpi.pipelines`` objects, so a flowsheet had no way to put a line
between two units. This unit is that line. It does no hydraulics of its own:
``simulate()`` hands the line and the inlet stream's flow, density and
viscosity to ``PipelineEngine`` (``fit(...).run()``, single pipe) and reads
the result back. The friction factor (Colebrook-White), the fitting losses
(the higher of the K and Le/D methods) and the static head are the pipeline
module's, so a ``PipeSegment`` and a ``PipelineEngine`` run of the same line
with the same fluid give the same pressure drop.

It is called ``PipeSegment`` and not ``Pipe`` because it takes a
``processpi.pipelines.Pipe`` as its description of the line; two classes of
that name would meet in the same script.

What the unit does with the result:

- Outlet: the inlet's flow and composition at the inlet pressure less the
  drop. The package's enthalpies do not depend on pressure (ideal gas, and
  liquids taken as incompressible, as in ``Valve``) and the line exchanges no
  heat, so the stream leaves at its inlet temperature.
- Single phase only. A two-phase inlet raises ``ValueError``.
- A gas is rated the way the pipeline engine rates everything: at constant
  density, here the density at the inlet. Crane Technical Paper No. 410M
  ("Flow of Fluids through Valves, Fittings, and Pipe", metric edition),
  p. 1-7, allows the Darcy formula with the upstream or the downstream
  specific volume when the calculated drop is "less than about 10% of the
  inlet pressure"; Perry's Chemical Engineers' Handbook, 8th ed., p. 6-22,
  puts the limit at a density change of "5 to 10 percent", which for an ideal
  gas at constant temperature is the same ratio. Above 10 % the unit warns.
  The drop it gives is then too low: the friction gradient at a fixed mass
  flow goes as 1/density, and the density falls along the line.
- A liquid whose outlet pressure is below its bubble pressure at the stream
  temperature would flash in the line. The unit does not model that: it warns
  and leaves the outlet a liquid at the single-phase pressure drop.
- A drop as large as the inlet pressure raises ``ValueError``.

Elevation. ``elevation_change`` (outlet above inlet, metres) is given to the
engine as the elevations of the pipe's two nodes, and the static head is the
engine's. The engine counts a rise as rho g dz and gives a falling line no
credit for the head it gains (the term is clamped at zero; how to report a
pressure gain is an open question on varma666/ProcessPi#108). The unit follows
the engine and warns for a falling line.

A stream with no flow is rated the way the engine rates it, at 1e-12 m3/s,
which leaves a friction drop of practically zero.
"""

import copy
import numbers
import warnings
from math import isfinite
from typing import Any, Dict, List, Optional, Sequence, Union

from ..units import Length, MassFlowRate, Pressure, Velocity, VolumetricFlowRate
from .base import Equipment
from .mixing import _phase_name, _state, _write_state
from .pressure_change import _inlet, _outlet_pressure

# Above this pressure drop over inlet pressure a gas gets a warning: Crane
# TP-410M, p. 1-7 ("less than about 10% of the inlet pressure").
INCOMPRESSIBLE_PRESSURE_DROP_RATIO = 0.10

# Engine warnings are recorded for ``data["warnings"]`` and shown again from
# here; the registry keeps Python's once-per-line behaviour for them.
_ENGINE_WARNING_REGISTRY: Dict = {}


class PipeSegment(Equipment):
    """
    A pipe between two units: the outlet is the inlet at a lower pressure.

    Describe the line with a ``processpi.pipelines.Pipe``, or with the same
    keywords a ``Pipe`` takes (not both):

    Args:
        name: unit name.
        pipe: a ``processpi.pipelines.Pipe`` with a nominal or an internal
            diameter. It is not changed: the engine works on a copy.
        nominal_diameter: the pipe size, an NPS (``Diameter(4, "in")``) or a DN
            in millimetres (``Diameter(100, "mm")``); the bore is looked up for
            ``schedule``.
        schedule: pipe schedule, default "STD".
        internal_diameter: the bore, used as given.
        length: pipe length. Required with the keywords.
        material: pipe material, default "CS". The roughness is the pipeline
            module's value for the material.
        fittings: ``processpi.pipelines.Fitting`` objects in the line.
        elevation_change: outlet elevation minus inlet elevation. A ``Length``
            (a rise) or a number in metres (negative for a falling line).
            Default: the elevations of the pipe's own nodes, or level.

    Ports: inlet ``in``, outlet ``out``. The inlet must be a single-phase
    liquid or gas with a component (pure or a ``Mixture``), a temperature, a
    pressure and a flow.

    ``simulate()`` returns (and keeps as ``self.data``) the pressures, the
    pressure drop and its friction, fittings and elevation parts, the velocity,
    Reynolds number and Darcy friction factor, the bore and nominal size, the
    density and viscosity used, the engine's loss for each fitting, and the
    warnings of the run. The engine's ``PipelineResults`` is kept as
    ``self.pipeline_results``.
    """

    def __init__(
        self,
        name: str,
        pipe: Optional[Any] = None,
        *,
        nominal_diameter: Optional[Any] = None,
        schedule: Optional[str] = None,
        internal_diameter: Optional[Any] = None,
        length: Optional[Any] = None,
        material: Optional[str] = None,
        fittings: Optional[Sequence[Any]] = None,
        elevation_change: Union[Length, float, None] = None,
    ):
        # The pipelines package is imported where it is used, not at module
        # level: processpi.equipment is first loaded from inside the import of
        # processpi.calculations, which the pipeline engine imports in turn,
        # and a module-level import here would make that order matter.
        from ..pipelines.fittings import Fitting
        from ..pipelines.pipes import Pipe

        super().__init__(name, inlet_names=["in"], outlet_names=["out"])
        keywords = {
            "nominal_diameter": nominal_diameter, "schedule": schedule,
            "internal_diameter": internal_diameter, "length": length, "material": material,
        }
        given = [key for key, value in keywords.items() if value is not None]

        if pipe is not None:
            if not isinstance(pipe, Pipe):
                raise TypeError(
                    f"{name}: pipe must be a processpi.pipelines.Pipe, not {type(pipe).__name__}. "
                    "Give the size with nominal_diameter or internal_diameter."
                )
            if given:
                raise ValueError(
                    f"{name}: give the line as a Pipe or with keywords, not both "
                    f"(got a Pipe and {', '.join(given)})."
                )
            if pipe.nominal_diameter is None and pipe.internal_diameter is None:
                raise ValueError(
                    f"{name}: pipe '{pipe.name}' has no diameter. This unit rates a line of a "
                    "given size; size a line with PipelineEngine first."
                )
        else:
            if nominal_diameter is None and internal_diameter is None:
                raise ValueError(
                    f"{name}: give a Pipe, a nominal_diameter or an internal_diameter. This unit "
                    "rates a line of a given size; size a line with PipelineEngine first."
                )
            if length is None:
                raise ValueError(f"{name}: give the pipe length.")
            pipe = Pipe(
                name,
                nominal_diameter=nominal_diameter,
                schedule=schedule or "STD",
                material=material or "CS",
                length=length,
                internal_diameter=internal_diameter,
            )

        if fittings is None:
            fittings = getattr(pipe, "fittings", None) or []
        elif isinstance(fittings, Fitting):
            fittings = [fittings]
        fittings = list(fittings)
        for fitting in fittings:
            if not isinstance(fitting, Fitting):
                raise TypeError(
                    f"{name}: fittings must be processpi.pipelines.Fitting objects, "
                    f"not {type(fitting).__name__}."
                )

        if elevation_change is None or isinstance(elevation_change, Length):
            rise = None if elevation_change is None else float(elevation_change.to("m").value)
        elif isinstance(elevation_change, numbers.Real) and not isinstance(elevation_change, bool) \
                and isfinite(elevation_change):
            rise = float(elevation_change)
        else:
            raise TypeError(
                f"{name}: elevation_change must be a Length or a number in metres, "
                f"not {elevation_change!r}."
            )

        self.pipe = pipe
        self.fittings: List[Any] = fittings
        self.elevation_change_m: Optional[float] = rise
        self.pipeline_results = None
        self.data: Dict = {}

    def simulate(self) -> Dict:
        from ..pipelines.engine import PipelineEngine, _elevation_m
        from ..pipelines.network import Node

        inlet, species, phase, mass = _inlet(self)
        if phase not in ("liquid", "gas"):
            raise ValueError(
                f"{self.name}: stream '{inlet.name}' is {phase}; this unit rates a single-phase "
                "liquid or gas. Separate the phases first (FlashDrum)."
            )
        p_in = inlet.pressure.to("Pa").value
        if not (isfinite(p_in) and p_in > 0):
            raise ValueError(f"{self.name}: the inlet pressure must be positive, not {p_in!r} Pa.")

        # The stream's own properties, at its temperature, pressure and phase.
        state = _state(species, inlet.temperature, inlet.pressure, phase)
        try:
            density = state.density()
            viscosity = state.viscosity()
        except (ValueError, TypeError, AttributeError, NotImplementedError) as err:
            raise ValueError(
                f"{self.name}: the density and viscosity of stream '{inlet.name}' are needed "
                f"and could not be evaluated ({err})."
            ) from err

        # The engine writes the size and the fittings to the pipe it is given
        # and the bore to each fitting, so it gets copies.
        line = copy.copy(self.pipe)
        if self.elevation_change_m is not None:
            line.start_node = Node(f"{self.name} inlet", 0.0)
            line.end_node = Node(f"{self.name} outlet", self.elevation_change_m)
        rise = _elevation_m(line.end_node) - _elevation_m(line.start_node)

        messages: List[str] = []
        with warnings.catch_warnings(record=True) as caught:
            warnings.simplefilter("always")
            results = PipelineEngine().fit(
                fluid=state,
                density=density,
                viscosity=viscosity,
                mass_flowrate=MassFlowRate(mass, "kg/s"),
                pipe=line,
                fittings=[copy.copy(fitting) for fitting in self.fittings],
            ).run()
        for w in caught:
            messages.append(str(w.message))
            warnings.warn_explicit(w.message, w.category, w.filename, w.lineno,
                                   registry=_ENGINE_WARNING_REGISTRY)

        summary = results.results["summary"]
        report = results.results["components"][0]
        dp = float(summary["total_pressure_drop_Pa"])
        p_out = p_in - dp
        if not (isfinite(dp) and p_out > 0):
            raise ValueError(
                f"{self.name}: the pressure drop of the line ({dp:.6g} Pa) is not below the inlet "
                f"pressure ({p_in:.6g} Pa). The line cannot pass this flow from that pressure."
            )
        ratio = dp / p_in

        temperature = copy.copy(inlet.temperature)
        pressure = _outlet_pressure(p_out, inlet.pressure)
        component = _state(species, temperature, pressure, phase)
        _write_state(self.outlets["out"], component, temperature, pressure, phase, mass)

        def own_warning(text: str) -> None:
            messages.append(text)
            warnings.warn(text, UserWarning, stacklevel=3)

        if rise < 0:
            own_warning(
                f"{self.name}: the line falls {-rise:g} m. The pipeline engine gives a falling "
                "line no credit for the static head it gains (the elevation term is zero), so "
                "the outlet pressure is lower than the real one."
            )
        if phase == "gas" and ratio > INCOMPRESSIBLE_PRESSURE_DROP_RATIO:
            own_warning(
                f"{self.name}: the pressure drop is {100.0 * ratio:.1f} % of the inlet pressure. "
                "The line is rated at constant density (the inlet's); above about 10 % that is "
                "no longer a good approximation for a gas, and the real drop is larger."
            )
        if phase == "liquid":
            try:
                free = _phase_name(_state(species, temperature, pressure, None).phase())
            except (ValueError, OverflowError):
                free = "liquid"
            if free != "liquid":
                own_warning(
                    f"{self.name}: the outlet is taken as liquid, but at {temperature.to('C')} and "
                    f"{pressure.to('bar')} it would be {free}: the liquid would flash in the line. "
                    "That is not modelled; the pressure drop is the single-phase one."
                )

        def number(value) -> float:
            return float(getattr(value, "value", value))

        self.pipeline_results = results
        self.data = {
            "inlet_pressure": inlet.pressure,
            "pressure": pressure,
            "pressure_drop": Pressure(dp, "Pa"),
            "friction_pressure_drop": report["major_dp"],
            "fittings_pressure_drop": report["minor_dp"],
            "elevation_pressure_drop": report["elevation_dp"],
            "pressure_drop_ratio": ratio,
            "head_loss_m": float(summary["total_head_m"]),
            "temperature": temperature,
            "phase": phase,
            "mass_flow": MassFlowRate(mass, "kg/s"),
            "volumetric_flow": VolumetricFlowRate(float(summary["flow_m3s"]), "m3/s"),
            "density": density,
            "viscosity": viscosity,
            "velocity": Velocity(float(summary["velocity"]), "m/s"),
            "reynolds_number": number(summary["reynolds"]),
            "friction_factor": number(summary["friction_factor"]),
            "internal_diameter": report["diameter"],
            "nominal_diameter": report["nominal_diameter"],
            "length": report["length"],
            "elevation_change_m": rise,
            "fitting_losses": report["fitting_losses"],
            "warnings": messages,
        }
        return self.data
