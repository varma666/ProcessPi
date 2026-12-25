# processpi/pipelines/engine.py
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Tuple, Union
import math
import warnings

# Local package imports (assumed to exist in your project)
from ..units import (
    Diameter, Length, Pressure, Density, Viscosity, VolumetricFlowRate, Velocity, MassFlowRate, Variable, Dimensionless
)
from .pipelineresults import PipelineResults
from .nozzle import Nozzle
from ..components import Component
from .standards import (
    get_k_factor, get_roughness, list_available_pipe_diameters, get_standard_pipe_data,
    get_recommended_velocity, get_next_standard_nominal, get_next_next_standard_nominal, get_previous_standard_nominal,get_equivalent_length,get_internal_diameter,get_nominal_dia_from_internal_dia,
    normalize_schedule, find_nominal_size, nominal_size_for_bore, normalize_fitting_method,
    get_crane_k_factor, get_3k_factor, get_2k_factor,
    CRANE_K_TABLE, DARBY_3K_TABLE, HOOPER_2K_TABLE,
)
from .pipes import (
    Pipe, as_density, as_diameter, as_length, as_viscosity, resolve_diameters, _warn_at_caller
)
from .pumps import Pump
from .vessel import Vessel
from .fittings import Fitting
from .equipment import Equipment
from .network import PipelineNetwork
from .piping_costs import PipeCostModel
from .gas_flow import check_gas_flow_inputs, gas_flow_calculation, report_gas_flow
from ..calculations.fluids import (
    FluidVelocity, ReynoldsNumber, PressureDropDarcy, OptimumPipeDiameter, PressureDropFanning, ColebrookWhite, PressureDropHazenWilliams
)
from processpi.pipelines import network


# ------------------------------- Constants ---------------------------------
G = 9.80665  # m/s^2, Standard gravity
DEFAULT_PUMP_EFFICIENCY = 0.70
DEFAULT_FLOW_TOL = 1e-6  # m3/s, Absolute flow tolerance for solvers
# Element types that can sit inline in a branch and be evaluated by the engine.
INLINE_ELEMENTS = (Pipe, Pump, Equipment, Vessel, Fitting)
# A network built with add_edge that cannot be solved from its nodes is run as
# before. Fixed texts, so Python shows the warning once for the calling line.
_GRAPH_NOT_SOLVED = (
    "{} It is evaluated as a series chain of its elements, in the order they "
    "were added, as before."
)
_GRAPH_MIXED = (
    "The network mixes edges added with add_edge and elements that are not "
    "edges (a subnetwork, or a component without nodes), so its flows cannot "
    "be found from its nodes."
)
_GRAPH_NO_INLET = (
    "The network built with add_edge does not have exactly one inlet (a node "
    "that no edge enters), so its flows cannot be found from its nodes."
)
_GRAPH_NO_OUTLET = (
    "The network built with add_edge has no outlet (a node that no edge "
    "leaves, or a node with a demand), so its flows cannot be found from its "
    "nodes. A closed circuit is solved by opening it at its tank: the tank "
    "outlet as the inlet node, the tank return as the outlet node."
)
_GRAPH_DISCONNECTED = (
    "The network built with add_edge is not connected, so its flows cannot be "
    "found from its nodes."
)
_GRAPH_NOT_CONVERGED = (
    "The flows in the loops of the network did not converge; the last "
    "iteration is reported."
)
_GRAPH_LOOP_WITHOUT_PIPE = (
    "A loop of the network has no pipe in it (only pumps, equipment, vessels "
    "or outlets without a demand), so how the flow splits around it is not "
    "defined. Put the pipe that connects each item in the loop."
)
# Graph solver: relative loop residual (a loop's pressure imbalance over its
# total loss) at which the flows count as converged, and the iteration limit.
GRAPH_LOOP_TOL = 1e-6
GRAPH_MAX_ITER = 100
# Sizing a looped graph network: the split depends on the sizes, so sizing and
# solving alternate until the sizes no longer change, at most this many times.
GRAPH_MAX_SIZING_PASSES = 10
_GRAPH_SIZES_NOT_SETTLED = (
    "The pipe sizes of the looped network did not settle: sizing a pipe for "
    "its flow changes the split that set that flow. The last sizes are used."
)
_GRAPH_REVERSE_FLOW = (
    "A pump or equipment item of the network carries flow against its "
    "direction; its fixed head or pressure drop is applied as given."
)

# Fitting loss methods other than the default: the name reported for a fitting
# calculated by the method, and the table that maps the fitting names to it.
_FITTING_METHOD_LABELS = {"crane": "Crane", "3k": "3-K", "2k": "2-K"}
_FITTING_METHOD_TABLES = {"crane": CRANE_K_TABLE, "3k": DARBY_3K_TABLE, "2k": HOOPER_2K_TABLE}

# ------------------------------- Helpers -----------------------------------


def _solve_linear(matrix: List[List[float]], rhs: List[float]) -> Optional[List[float]]:
    """
    Solves matrix x = rhs by Gaussian elimination with partial pivoting, for
    the small systems of the loop solver. Returns None for a singular matrix.
    """
    n = len(rhs)
    a = [list(row) + [b] for row, b in zip(matrix, rhs)]
    scale = max((abs(x) for row in matrix for x in row), default=0.0)
    if scale == 0.0:
        return None
    for col in range(n):
        pivot = max(range(col, n), key=lambda r: abs(a[r][col]))
        if abs(a[pivot][col]) <= 1e-12 * scale:
            return None
        a[col], a[pivot] = a[pivot], a[col]
        for r in range(col + 1, n):
            factor = a[r][col] / a[col][col]
            if factor:
                for k in range(col, n + 1):
                    a[r][k] -= factor * a[col][k]
    x = [0.0] * n
    for r in reversed(range(n)):
        x[r] = (a[r][n] - sum(a[r][k] * x[k] for k in range(r + 1, n))) / a[r][r]
    return x


def _elevation_m(node: Any) -> float:
    """
    Elevation of a network node in metres.

    A node without an elevation counts as 0 m. A Length is taken in metres; any
    other value must be a plain number. Anything else raises, because treating
    it as 0 m would silently drop the static head from the pressure balance.
    """
    elevation = getattr(node, "elevation", None)
    if elevation is None:
        return 0.0
    if isinstance(elevation, Variable):
        # Units objects hold their SI base value (metres for a Length).
        return float(elevation.value)
    try:
        return float(elevation)
    except (TypeError, ValueError):
        raise TypeError(
            f"Node elevation must be a number in metres or a Length, got {elevation!r}"
        ) from None


def _ensure_diameter_obj(d: Any, assume_mm: bool = True) -> Diameter:
    """
    Ensures the input is a Diameter object.

    If the input `d` is not a Diameter object, it attempts to convert it to one.
    The `assume_mm` flag determines if a raw number is treated as millimeters.

    Args:
        d (Any): The diameter value or object.
        assume_mm (bool): If True, a numeric input is assumed to be in millimeters.

    Returns:
        Diameter: The validated or converted Diameter object.
    """
    if isinstance(d, Diameter):
        return d
    val = float(d)
    unit = "mm" if assume_mm else "m"
    return Diameter(val, unit)


@dataclass
class ElementReport:
    """
    A data class to store the results of a single pipeline element calculation.
    """
    name: str
    type: str
    diameter_m: Optional[float] = None
    flow_m3s: Optional[float] = None
    velocity_m_s: Optional[float] = None
    reynolds: Optional[float] = None
    friction_factor: Optional[float] = None
    dp_pa: Optional[float] = None
    elevation_dp_pa: Optional[float] = None
    head_m: Optional[float] = None
    warnings: List[str] = field(default_factory=list)

    def as_dict(self) -> Dict[str, Any]:
        """Convert the dataclass to a dictionary."""
        return {
            "name": self.name,
            "type": self.type,
            "diameter_m": self.diameter_m,
            "flow_m3s": self.flow_m3s,
            "velocity_m_s": self.velocity_m_s,
            "reynolds": self.reynolds,
            "friction_factor": self.friction_factor,
            "pressure_drop_Pa": self.dp_pa,
            "elevation_loss_Pa": self.elevation_dp_pa,
            "head_loss_m": self.head_m,
            "warnings": self.warnings,
        }


# ----------------------------- Pipeline Engine -----------------------------
class PipelineEngine:
    """
    Pipeline simulation and sizing engine.

    This class provides a comprehensive set of tools for modeling fluid flow
    in pipelines. It can handle single pipes, series networks, and parallel
    networks, calculating pressure drop, velocity, Reynolds number, and other
    key fluid properties.

    Usage:
        1. Instantiate the engine: `engine = PipelineEngine()`
        2. Configure inputs with `.fit()`: `engine.fit(fluid=water, flowrate=1.0)`
        3. Run the simulation: `results = engine.run()`
        4. Access results: `results.summary()`

    The object stores the last results in `self._results` (PipelineResults).
    """

    def __init__(self, **kwargs: Any) -> None:
        """
        Initializes the PipelineEngine.

        Args:
            **kwargs: Initial configuration parameters passed to `fit()`.
        """
        self.data: Dict[str, Any] = {}
        self._results: Optional[PipelineResults] = None
        if kwargs:
            self.fit(**kwargs)

    # ---------------------- Configuration / Fit ----------------------------
    def fit(self, **kwargs: Any) -> "PipelineEngine":
        """
        Configures engine inputs with unit-aware conversions and normalized keys.

        Fluid properties: a `fluid` component, or `density` and `viscosity`
        given as a Density and a Viscosity (used over the fluid's when both
        are given). A bare number is read in the SI unit, a density in kg/m3
        and a dynamic viscosity in Pa·s, with a UserWarning naming that unit.
        An object of another unit class, or a string, raises TypeError.

        Gas flow, `gas_flow` (case-insensitive):

        - None (default): one density, the inlet's, for the whole pipe. With a
          gas whose drop comes out above 10 % of its inlet pressure a
          UserWarning says the result is low (Crane TP-410M, p. 1-7).
        - "isothermal": a single pipe of given size is rated by the isothermal
          compressible equation, Perry 8th ed. Eq. (6-114); see
          `processpi.pipelines.gas_flow`. It needs the inlet pressure:
          `inlet_pressure`, or the pressure of the `fluid`. Any other value,
          a network, a pipe to be sized or the Hazen-Williams method raises
          ValueError.

        Pipe size inputs (varma666/ProcessPi#108):

        - `nominal_diameter`: the pipe size, an NPS (Diameter(4, "in")) or a DN in
          millimetres (Diameter(100, "mm")), looked up with `schedule` (default
          "STD") in the ASME B36.10M / B36.19M table for the internal diameter.
        - `internal_diameter`: the bore, used as given.
        - Both: the internal diameter is used and must fit inside the nominal
          size's outside diameter (ValueError otherwise).
        - `diameter` (and `dia`, `D`): the internal diameter, as before, with a
          DeprecationWarning; it used to take `nominal_diameter` and
          `internal_diameter` as aliases, so a nominal 4 in was used as a
          101.6 mm bore instead of 102.26 mm.
        - None of these, with a `pipe` that has a nominal or internal diameter:
          that pipe's size is used. It used to be ignored and the pipe sized.
          A fit() diameter is used over the pipe's, as before, with a
          UserWarning when the two differ.

        A bare number for a diameter is read in millimetres
        (`assume_mm_for_numbers=False`: metres), a bare length in metres, as
        before, each with a UserWarning naming the unit.

        Fitting losses, `fitting_method` (case-insensitive):

        - "max" (default): the higher of the K-factor and equivalent-length
          losses, per fitting (varma666/ProcessPi#108).
        - "crane": Crane Technical Paper No. 410M, K = n fT.
        - "3k" (or "darby"): the Darby 3-K method.
        - "2k" (or "hooper"): the Hooper 2-K method.

        A fitting the chosen method has no data for is calculated by the
        default rule, with a UserWarning; see `_fitting_loss`.

        Args:
            **kwargs: Input parameters (e.g., flowrate, internal_diameter, network).

        Returns:
            PipelineEngine: The configured engine instance.

        Raises:
            TypeError: If the provided network is not a PipelineNetwork.
            ValueError: If the diameter inputs contradict each other, the
                schedule is not tabulated for the nominal size, or
                `fitting_method` is not one of the valid values.
        """
        self.data = dict(kwargs)

        # Map aliases to canonical keys
        alias_map = {
            "flowrate": ["flow_rate", "q", "Q", "flowrate"],
            "mass_flowrate": ["mass_flow", "m_dot", "mdot"],
            "velocity": ["v"],
            "length": ["len", "L"],
            "inlet_pressure": ["in_pressure", "pin", "p_in"],
            "outlet_pressure": ["out_pressure", "pout", "p_out"],
        }

        for canonical, aliases in alias_map.items():
            if canonical not in self.data:
                for a in aliases:
                    if a in self.data:
                        self.data[canonical] = self.data[a]
                        break

        # Default values
        self.data.setdefault("assume_mm_for_numbers", True)
        self.data.setdefault("flow_split", {})
        self.data.setdefault("tolerance_m3s", DEFAULT_FLOW_TOL)
        self.data.setdefault("pump_efficiency", DEFAULT_PUMP_EFFICIENCY)
        self.data.setdefault("method", "darcy_weisbach")
        self.data.setdefault("hw_coefficient", 130.0)
        self.data.setdefault("solver", "auto")
        self.data["fitting_method"] = normalize_fitting_method(
            self.data.get("fitting_method") or "max"
        )

        # Validate network
        net = self.data.get("network")
        if net is not None and not isinstance(net, PipelineNetwork):
            raise TypeError("`network` must be a PipelineNetwork instance.")

        # `density` and `viscosity`: a bare number is read in the SI unit, with
        # a warning that names it. A bare density raised AttributeError in
        # run(), and a Pressure given as the density was read as kg/m3.
        if self.data.get("density") is not None:
            self.data["density"] = as_density(self.data["density"], "PipelineEngine density")
        if self.data.get("viscosity") is not None:
            self.data["viscosity"] = as_viscosity(self.data["viscosity"], "PipelineEngine viscosity")

        self._fit_diameters()
        if self.data.get("length") is not None:
            self.data["length"] = as_length(self.data["length"], "m", "PipelineEngine length")
        if self.data.get("gas_flow") is not None:
            self.data["gas_flow"] = check_gas_flow_inputs(self.data)

        # Bind normalized attributes
        self.flowrate = self.data.get("flowrate")
        self.mass_flowrate = self.data.get("mass_flowrate")
        self.velocity = self.data.get("velocity")
        self.nominal_diameter = self.data.get("nominal_diameter")
        self.internal_diameter = self.data.get("internal_diameter")
        # The bore; every calculation reads this one.
        self.diameter = self.data.get("diameter")

        return self

    def _fit_diameters(self) -> None:
        """
        Resolves the diameter inputs of `fit()` into `data["nominal_diameter"]`
        (the pipe size, or None), `data["internal_diameter"]` (the bore, or None)
        and `data["diameter"]`, the same bore, which the calculations read.
        """
        bare_unit = "mm" if self.data.get("assume_mm_for_numbers", True) else "m"
        internal = as_diameter(
            self.data.get("internal_diameter"), bare_unit, "PipelineEngine internal_diameter"
        )
        nominal = as_diameter(
            self.data.get("nominal_diameter"), bare_unit, "PipelineEngine nominal_diameter"
        )

        legacy_key = next(
            (k for k in ("diameter", "dia", "D") if self.data.get(k) is not None), None
        )
        if legacy_key is not None:
            # `diameter` has always been the bore here; the name says neither.
            _warn_at_caller(
                "PipelineEngine `diameter` (or `dia`, `D`) is taken as the internal "
                "diameter (the bore), as before. Pass internal_diameter for the "
                "bore, or nominal_diameter with schedule for a standard pipe size.",
                DeprecationWarning,
            )
            legacy = as_diameter(
                self.data[legacy_key], bare_unit, f"PipelineEngine {legacy_key}"
            )
            if internal is None:
                internal = legacy
            elif abs(internal.to_base() - legacy.to_base()) > 1e-12:
                raise ValueError(
                    f"`{legacy_key}` ({legacy}) and `internal_diameter` ({internal}) "
                    "disagree; `diameter` is the internal diameter, pass only one."
                )

        schedule = normalize_schedule(self.data.get("schedule") or "STD")
        nominal, internal = resolve_diameters(nominal, internal, schedule, "PipelineEngine")

        # A `pipe` that has its own size is calculated on it; only fit()
        # diameters used to be read, so such a pipe was sized all over again.
        pipe = self.data.get("pipe")
        pipe_bore = self._pipe_bore(pipe) if isinstance(pipe, Pipe) else None
        if pipe_bore is not None:
            if internal is None:
                nominal, internal = pipe.nominal_diameter, pipe_bore
                schedule = pipe.schedule
            elif abs(internal.to_base() - pipe_bore.to_base()) > 1e-12:
                # fit() diameters have always been the ones used (and written
                # to the pipe by run()), so a Pipe reused with several fit()
                # diameters keeps working.
                _warn_at_caller(
                    "The diameter given to fit() differs from the diameter of "
                    "the `pipe` given to fit(); the fit() diameter is used and "
                    "written to the pipe. Give the diameter in one place."
                )

        self.data["schedule"] = schedule
        self.data["nominal_diameter"] = nominal
        self.data["internal_diameter"] = internal
        self.data["diameter"] = internal

    def _pipe_bore(self, pipe: Pipe) -> Optional[Diameter]:
        """The bore of a pipe that has a size (nominal or internal), else None."""
        if getattr(pipe, "internal_diameter", None) is not None:
            return pipe.internal_diameter
        if getattr(pipe, "nominal_diameter", None) is not None:
            return self._resolve_internal_diameter(pipe)
        return None


    # ---------------------- Fluid properties --------------------------------
    def _get_density(self) -> Density:
        """
        Retrieves the fluid's density.

        Returns:
            Density: The fluid density object.

        Raises:
            ValueError: If density is not provided or cannot be inferred from the fluid component.
        """
        if "density" in self.data and self.data["density"] is not None:
            return self.data["density"]
        fluid = self.data.get("fluid")
        if isinstance(fluid, Component):
            return fluid.density()
        raise ValueError("Provide 'density' or a 'fluid' Component with density().")

    def _get_viscosity(self) -> Viscosity:
        """
        Retrieves the fluid's dynamic viscosity.

        Returns:
            Viscosity: The fluid viscosity object.

        Raises:
            ValueError: If viscosity is not provided or cannot be inferred from the fluid component.
        """
        if "viscosity" in self.data and self.data["viscosity"] is not None:
            return self.data["viscosity"]
        fluid = self.data.get("fluid")
        if isinstance(fluid, Component):
            return fluid.viscosity()
        raise ValueError("Provide 'viscosity' or a 'fluid' Component with viscosity().")

    # ---------------------- Flow inference ----------------------------------
    def _infer_flowrate(self) -> VolumetricFlowRate:
        """
        Infers the volumetric flow rate from available data.

        Priority:
        1. Volumetric flow provided directly.
        2. Mass flow provided → convert using density.
        3. Velocity + diameter → calculate volumetric flow.

        Returns:
            VolumetricFlowRate: The calculated volumetric flow rate.

        Raises:
            ValueError: If flow rate cannot be inferred.
        """
        # 1️⃣ Use volumetric flow if provided
        if "flowrate" in self.data and self.data["flowrate"] is not None:
            fr = self.data["flowrate"]
            if not isinstance(fr, VolumetricFlowRate):
                fr = VolumetricFlowRate(float(fr), "m3/s")
            self.data["flowrate"] = fr
            return fr

        # 2️⃣ Convert mass flow to volumetric flow
        if "mass_flowrate" in self.data and self.data["mass_flowrate"] is not None:
            m: MassFlowRate = self.data["mass_flowrate"]
            rho: Density = self._get_density()

            # Convert mass flow to kg/s and density to kg/m3
            m_kg_s = m.to("kg/s").value
            rho_kg_m3 = rho.to("kg/m3").value

            q_val = m_kg_s / rho_kg_m3
            q = VolumetricFlowRate(q_val, "m3/s")
            self.data["flowrate"] = q
            return q

        # 3️⃣ Compute from velocity + diameter
        v = self.data.get("velocity")
        d = self.data.get("diameter")
        if v is not None and d is not None:
            if not isinstance(v, Velocity):
                v = Velocity(float(v), "m/s")
            d_obj = _ensure_diameter_obj(d, self.data.get("assume_mm_for_numbers", True))
            area_m2 = math.pi * (d_obj.to("m").value ** 2) / 4.0
            q = VolumetricFlowRate(v.to("m/s").value * area_m2, "m3/s")
            self.data["flowrate"] = q
            return q

        # If none of the above, raise an error
        raise ValueError(
            "Unable to infer flowrate. Provide 'flowrate', 'mass_flowrate', "
            "or both 'velocity' and 'diameter'."
        )

    


    # ---------------------- Primitive calculators ---------------------------
    def _velocity(self, q: VolumetricFlowRate, d: Diameter) -> Velocity:
        """
        Calculates the fluid velocity given flow rate and diameter.
        """
        return FluidVelocity(volumetric_flow_rate=q, diameter=d).calculate()

    def _reynolds(self, v: Velocity, d: Diameter) -> float:
        """
        Calculates the Reynolds number.
        """
        return ReynoldsNumber(density=self._get_density(), velocity=v, diameter=d, viscosity=self._get_viscosity()).calculate()

    def _friction_factor(self, Re: float, d: Diameter, material: Optional[str] = None) -> float:
        """
        Calculates the friction factor using the Colebrook-White equation.
        """
        eps = get_roughness(material) if material else 0.0
        return ColebrookWhite(reynolds_number=Re, roughness=eps, diameter=d).calculate()

    def _major_dp_pa(self, f: float, L: Length, d: Diameter, v: Velocity) -> Pressure:
        """
        Calculates the major pressure drop (friction loss) using the Darcy-Weisbach equation.
        """
        return PressureDropDarcy(
            friction_factor=f,
            length=L,
            diameter=d,
            density=self._get_density(),
            velocity=v
        ).calculate()

    @staticmethod
    def _given_value(fitting: Any, names: Tuple[str, ...]) -> Any:
        """First of `names` set on the fitting as a value (methods are skipped)."""
        for name in names:
            val = getattr(fitting, name, None)
            if val is not None and not callable(val):
                return val
        return None

    def _selected_fitting_k(
        self, method: str, fitting_type: str, d: Diameter, nominal: Any, reynolds: Any
    ) -> Tuple[Optional[float], Optional[float], Optional[str], Optional[str]]:
        """
        K of one fitting unit by the fitting method chosen in `fit()` ("crane",
        "3k" or "2k").

        The Crane and 3-K methods work on the nominal size: the pipe's own
        when it is a standard size, otherwise the standard size whose STD bore
        is nearest to the bore. The 2-K method works on the bore.

        Returns:
            (K, nominal size in inches or None, table row, reason). K is None
            when the method has no data for this fitting or this size; the
            reason then says why and the caller uses the default rule.
        """
        label = _FITTING_METHOD_LABELS[method]
        row = _FITTING_METHOD_TABLES[method].get(str(fitting_type).lower())
        if row is None:
            return None, None, None, f"'{fitting_type}' is not in the {label} table"
        if method == "2k":
            return get_2k_factor(fitting_type, reynolds, d), None, row[-1], None

        size = find_nominal_size(nominal) or nominal_size_for_bore(d)
        if size is None:
            return None, None, None, "the nominal pipe size is not known"
        nps = size.original_value
        if method == "crane":
            k = get_crane_k_factor(fitting_type, size)
            if k is None:
                return None, nps, None, (
                    f"the Crane friction factor table has no nominal size {nps:g} in "
                    "(it covers 1/2 in to 24 in, without 3 1/2 in)"
                )
            return k, (nps if row[0] == "fT" else None), row[-1], None
        return get_3k_factor(fitting_type, reynolds, size), nps, row[-1], None

    @staticmethod
    def _warn_fitting_fallback(requested: str, reason: str) -> None:
        """Says that a fitting is calculated by the default rule, and why."""
        _warn_at_caller(
            f"Fitting method '{requested}': {reason}. The default rule (the "
            "higher of the K-factor and equivalent-length losses) is used for "
            "this fitting."
        )

    def _warn_fitting_fallbacks(self, calc: Dict[str, Any]) -> None:
        """
        The fallback warnings of a pipe calculation made while sizing, for the
        size that was kept (the trial sizes are calculated without them).
        """
        for loss in calc.get("fitting_losses", []) or []:
            if loss.get("fallback"):
                self._warn_fitting_fallback(loss["requested_method"], loss["fallback"])

    def _fitting_loss(
        self,
        fitting: Any,
        v: Velocity,
        f: Optional[float],
        d: Diameter,
        nominal: Any = None,
        reynolds: Any = None,
    ) -> Dict[str, Any]:
        """
        Calculates the pressure loss of one fitting entry (all `quantity` units).

        Default rule (`fitting_method="max"`). Both standard methods are worked
        out when the data exist:

        - K-factor:          dp = K * rho v^2 / 2
        - equivalent length: dp = f * (Le/D) * rho v^2 / 2, with the Darcy f of
          the pipe the fitting sits in

        and the higher loss is used (varma666/ProcessPi#108; the K_FACTORS and
        EQUIVALENT_LENGTHS tables disagree by up to about 60% for some fittings).
        The choice is made for each fitting. A fitting found in only one table
        uses that one; a fitting found in neither adds no loss and warns.

        Values set on the fitting itself replace the tables: `K`, `K_factor` and
        `Le` are per unit, `total_K` and `total_Le` already cover the quantity.
        An `Le` given as a `Length` is an equivalent length, a plain number is an
        Le/D ratio. When both a K and an Le are given, the higher loss is used.

        Other methods, chosen with `fit(fitting_method=...)`. The loss is
        dp = K * rho v^2 / 2 with K from one published method:

        - "crane": K = n fT, fT the friction factor of clean commercial steel
          pipe of the fitting's nominal size in complete turbulence; K does not
          change with the Reynolds number (Crane Technical Paper No. 410M,
          1999, pages 2-11 and A-26 to A-29).
        - "3k": K = K1 / Re + Ki (1 + Kd / Dn^0.3), Dn the nominal size in
          inches (Darby).
        - "2k": K = K1 / Re + Kinf (1 + 1 / ID), ID the bore in inches (Hooper).

        The tables and their sources are in `standards` (CRANE_K_TABLE,
        DARBY_3K_TABLE, HOOPER_2K_TABLE). A fitting the chosen method has no
        row for, or a size outside its table, is calculated by the default
        rule with a UserWarning, and `fallback` says why. Values set on the
        fitting itself are used whatever the method.

        Args:
            nominal: The nominal size of the pipe the fitting sits in, if it
                has one (used by "crane" and "3k").
            reynolds: The Reynolds number in that pipe (worked out from `v`
                and `d` when not given; used by "3k" and "2k").

        Returns:
            Dict with the per-unit `k_factor` and `le_over_d` used (None when that
            method had no data), the loss by each method (`dp_k_Pa`, `dp_le_Pa`),
            the loss counted (`dp_Pa`), `fitting_method` (the method that gave
            `dp_Pa`: "K", "Le/D", "Crane", "3-K", "2-K" or None) and
            `data_source` ("standards" or "given"); then `requested_method`
            (the `fit()` choice), `fallback` (None, or why the default rule was
            used instead of the requested method), `table_row` (the row of the
            method's table used) and `nominal_size_in` (the NPS the method
            used, when it works on one).
        """
        rho = self._get_density().value
        v_val = v.value if hasattr(v, "value") else float(v)
        d_m = d.to("m").value
        quantity = getattr(fitting, "quantity", 1) or 1
        fitting_type = getattr(fitting, "fitting_type", None)

        # Per-unit K and Le/D, from the fitting itself or from the tables.
        k_unit = None
        le_d_unit = None

        k_given = self._given_value(fitting, ("K", "K_factor"))
        k_all = self._given_value(fitting, ("total_K",))
        le_given = self._given_value(fitting, ("Le", "equivalent_length"))
        le_all = self._given_value(fitting, ("total_Le",))
        given = any(x is not None for x in (k_given, k_all, le_given, le_all))

        def _le_over_d(le: Any) -> float:
            return le.to("m").value / d_m if isinstance(le, Length) else float(le)

        if given:
            if k_given is not None:
                k_unit = float(k_given)
            elif k_all is not None:
                k_unit = float(k_all) / quantity
            if le_given is not None:
                le_d_unit = _le_over_d(le_given)
            elif le_all is not None:
                le_d_unit = _le_over_d(le_all) / quantity
        else:
            k_lookup = getattr(fitting, "k_factor", None)
            le_lookup = getattr(fitting, "equivalent_length", None)
            if callable(k_lookup):
                k_unit = k_lookup()
            elif fitting_type is not None:
                k_unit = get_k_factor(fitting_type)
            if callable(le_lookup):
                le_d_unit = le_lookup()
            elif fitting_type is not None:
                le_d_unit = get_equivalent_length(fitting_type)

        # A method other than the default: its K replaces both tables. A
        # fitting or size it has no data for stays on the default rule.
        requested = normalize_fitting_method(self.data.get("fitting_method") or "max")
        selected = fallback = table_row = nominal_size_in = None
        if requested != "max" and not given and fitting_type is not None:
            if reynolds is None and requested in ("3k", "2k"):
                reynolds = self._reynolds(v, d)
            k_selected, nominal_size_in, table_row, fallback = self._selected_fitting_k(
                requested, fitting_type, d, nominal, reynolds
            )
            if k_selected is not None:
                selected = _FITTING_METHOD_LABELS[requested]
                k_unit, le_d_unit = k_selected, None
            else:
                nominal_size_in = None
                # A size tried and dropped while sizing is not reported.
                if not getattr(self, "_sizing_trial", False):
                    self._warn_fitting_fallback(requested, fallback)

        k_total = float(k_unit) * quantity if k_unit is not None else None
        le_total_m = float(le_d_unit) * d_m * quantity if le_d_unit is not None else None

        dp_k = 0.5 * rho * v_val * v_val * k_total if k_total is not None else None
        dp_le = None
        if le_total_m is not None:
            if f is None:
                f = self._friction_factor(self._reynolds(v, d), d)
            dp_le = self._major_dp_pa(f, Length(le_total_m, "m"), d, v).value

        if dp_k is None and dp_le is None:
            method, dp = None, 0.0
            if fitting_type is not None:
                warnings.warn(
                    f"No standard K-factor or equivalent length found for fitting type "
                    f"'{fitting_type}'; it adds no pressure drop.",
                    UserWarning,
                    stacklevel=2,
                )
        elif selected is not None:
            method, dp = selected, dp_k
        elif dp_le is None or (dp_k is not None and dp_k >= dp_le):
            method, dp = "K", dp_k
        else:
            method, dp = "Le/D", dp_le

        return {
            "fitting_type": fitting_type,
            "quantity": quantity,
            "k_factor": k_unit,
            "le_over_d": le_d_unit,
            "dp_k_Pa": dp_k,
            "dp_le_Pa": dp_le,
            "dp_Pa": dp,
            "fitting_method": method,
            "data_source": "given" if given else "standards",
            "requested_method": requested,
            "fallback": fallback,
            "table_row": table_row,
            "nominal_size_in": nominal_size_in,
        }

    def _minor_dp_pa(self, fitting: Fitting, v: Velocity, f: Optional[float], d: Diameter) -> Pressure:
        """
        Calculates the minor pressure drop (fitting loss) of one fitting entry:
        the higher of the K-factor and equivalent-length losses, or the loss
        by the method chosen with `fit(fitting_method=...)`, see
        `_fitting_loss`.
        """
        return Pressure(self._fitting_loss(fitting, v, f, d)["dp_Pa"], "Pa")
    # ---------------------- Pipe calculation (major+minor+elevation) ---------
    def _pipe_calculation(self, pipe: Pipe, flow_rate: Optional[VolumetricFlowRate]) -> Dict[str, Any]:
        """
        Calculates velocity, Reynolds number, friction factor, and pressure drops
        for a single pipe including minor losses from all fittings.
        """
        # ---------------------------
        # Diameter
        # ---------------------------
        d = pipe.internal_diameter or self._resolve_internal_diameter(pipe)
        if d is None or getattr(d, "value", d) <= 0:
            d = Diameter(0.01, "m")  # fallback

        # ---------------------------
        # Flow Rate & Velocity
        # ---------------------------
        q_used = flow_rate or getattr(pipe, "assigned_flow_rate", None) or self._infer_flowrate()
        if q_used is None or getattr(q_used, "value", q_used) <= 0:
            q_used = VolumetricFlowRate(1e-12, "m3/s")  # avoid division by zero

        v = getattr(pipe, "velocity", None) or Velocity(FluidVelocity(volumetric_flow_rate=q_used, diameter=d).calculate().value, "m/s")
        
        # ---------------------------
        # Reynolds Number & Friction
        # ---------------------------
        Re = self._reynolds(v, d)
        material = getattr(pipe, "material", None)
        method = self.data.get("method", "darcy_weisbach").lower()

        if getattr(Re, "value", Re) <= 1e-8:
            f = 0.0
            dp_major = self._major_dp_pa(f, pipe.length or Length(1.0, "m"), d, v)
        elif method == "hazen_williams":
            hw_coeff = getattr(pipe, "hw_coefficient", None) or self.data.get("hw_coefficient", 130.0)
            dp_major = PressureDropHazenWilliams(
                length=pipe.length or Length(1.0, "m"),
                flow_rate=q_used,
                coefficient=hw_coeff,
                diameter=d,
                density=self._get_density(),
            ).calculate()
            f = None
        else:
            f = self._friction_factor(Re, d, material=pipe.material)
            dp_major = self._major_dp_pa(f, pipe.length or Length(1.0, "m"), d, v)
        # ---------------------------
        # Minor Losses (always included)
        # ---------------------------
        dp_minor = Pressure(0.0, "Pa")
        ft = getattr(pipe, "fittings", []) or [] or getattr(self.data.get("pipe"), "fittings", []) or [] or getattr(self.data.get("fittings"), "fittings", []) or []
        # Hazen-Williams has no friction factor, but the fitting losses are
        # Darcy-Weisbach on an equivalent length; with f None they raised
        # "Could not interpret friction_factor value: None".
        f_minor = f
        if f_minor is None and ft:
            f_minor = self._friction_factor(Re, d, material=pipe.material)
        # Every route (single pipe, sizing, networks) gets its fitting losses
        # here, each fitting taking the higher of its K and Le/D losses, or
        # the loss by the method chosen in fit().
        fitting_losses = []
        nominal = getattr(pipe, "nominal_diameter", None)
        for fitting in ft:
            fitting.diameter = d
            fitting_losses.append(
                self._fitting_loss(fitting, v, f_minor, d, nominal=nominal, reynolds=Re)
            )
        if fitting_losses:
            dp_minor = Pressure(sum(x["dp_Pa"] for x in fitting_losses), "Pa")
        # ---------------------------
        # Elevation Loss
        # ---------------------------
        rho_val = self._get_density().value
        start_node = getattr(pipe, "start_node", None)
        end_node = getattr(pipe, "end_node", None)
        elev_diff_m = _elevation_m(end_node) - _elevation_m(start_node)
        # Pressure cannot hold a negative value, so a downhill pipe gets no
        # credit for the static head it gains (as before, when the ValueError
        # was swallowed). How to report a pressure gain is an open question.
        elev_loss = Pressure(rho_val * G * max(elev_diff_m, 0.0), "Pa")

        # ---------------------------
        # Total Pressure Drop
        # ---------------------------
        total_dp_pa = sum(getattr(x, "value", x) for x in [dp_major, dp_minor, elev_loss])
        return {
            "diameter": d,
            "velocity": v,
            "reynolds": Re,
            "friction_factor": f,
            "major_dp": dp_major,
            "minor_dp": dp_minor,
            "elevation_dp": elev_loss,
            "pressure_drop": Pressure(total_dp_pa, "Pa"),
            "major_dp_pa": getattr(dp_major, "value", dp_major),
            "minor_dp_pa": getattr(dp_minor, "value", dp_minor),
            "elevation_dp_pa": getattr(elev_loss, "value", elev_loss),
            "fitting_losses": fitting_losses,
        }


    # ---------------------- Series/Parallel evaluation -------------------------


    def _compute_network(
        self,
        network: Any,
        flow_rate: Optional[VolumetricFlowRate] = None
    ) -> Tuple[Pressure, List[Dict[str, Any]], Dict[str, Any]]:
        """
        Compute total pressure drop for a network, including major, minor, and elevation losses.

        Series blocks add their element pressure drops. Parallel blocks share a
        single pressure drop: the flow is split between the branches until every
        branch sees the same drop, and that common value is the block's drop.

        Args:
            network (Any): An inline element (see ``INLINE_ELEMENTS``), a list of
                        elements (series branch), a list of branches (each branch a
                        list, treated as parallel), or a PipelineNetwork object.
            flow_rate (Optional[VolumetricFlowRate]): The flow rate entering the network.

        Returns:
            Tuple[Pressure, List[Dict[str, Any]], Dict[str, Any]]:
                - total network pressure drop (clamped at zero, see the summary key
                  ``total_pressure_drop_Pa`` for the signed value)
                - element reports (major + minor + elevation)
                - network summary
        """
        q = flow_rate if flow_rate is not None else self._infer_flowrate()
        total_dp_pa, element_reports, meta = self._evaluate_block(network, q)

        # `Pressure` rejects negative values, so a network whose pumps more than
        # cover its friction is clamped to zero in the returned object. The signed
        # value is always available as `total_pressure_drop_Pa` in the summary.
        total_dp_obj = Pressure(max(total_dp_pa, 0.0), "Pa")

        network_summary = {
            "total_pressure_drop": total_dp_obj,
            "total_pressure_drop_Pa": total_dp_pa,
            "number_of_branches": meta.get("number_of_branches", 1),
            "number_of_elements": len(element_reports),
            "converged": meta.get("converged", True),
            "iterations": meta.get("iterations", 0),
            "branch_flows": meta.get("branch_flows"),
            "elements": element_reports,
        }

        return total_dp_obj, element_reports, network_summary

    def _evaluate_block(
        self,
        block: Any,
        flow_rate: VolumetricFlowRate,
        branch_index: int = 0,
    ) -> Tuple[float, List[Dict[str, Any]], Dict[str, Any]]:
        """
        Recursively evaluate a network block at a given flow rate.

        Args:
            block (Any): An inline element (see ``INLINE_ELEMENTS``), a list, or
                a PipelineNetwork.
            flow_rate (VolumetricFlowRate): Flow entering the block.
            branch_index (int): Index tagged onto the element reports produced here.

        Returns:
            Tuple[float, List[Dict[str, Any]], Dict[str, Any]]:
                - pressure drop across the block in Pa (negative for a net gain)
                - element reports
                - meta: ``converged``, ``iterations``, ``number_of_branches`` and,
                  for a parallel block, the resolved ``branch_flows`` in m3/s
        """
        series_meta = {"converged": True, "iterations": 0, "number_of_branches": 1,
                       "branch_flows": None}

        # --- single elements ---------------------------------------------
        if isinstance(block, Pipe):
            calc = self._pipe_calculation(block, flow_rate)
            dp_pa = getattr(calc["pressure_drop"], "value", calc["pressure_drop"])
            report = {
                "name": getattr(block, "name", f"Pipe_{id(block)}"),
                "type": "pipe",
                "diameter": calc["diameter"],
                "nominal_diameter": getattr(block, "nominal_diameter", None),
                "velocity": calc["velocity"],
                "reynolds": calc["reynolds"],
                "friction_factor": calc["friction_factor"],
                "major_dp": calc["major_dp"],
                "minor_dp": calc["minor_dp"],
                "elevation_dp": calc["elevation_dp"],
                "fitting_losses": calc["fitting_losses"],
                "total_dp": calc["pressure_drop"],
                "pressure_drop_Pa": dp_pa,
                "flow_m3s": getattr(flow_rate, "value", flow_rate),
                "branch_index": branch_index,
            }
            return dp_pa, [report], series_meta

        if isinstance(block, Pump):
            gain_pa = self._pump_gain_pa(block).to("Pa").value
            head = getattr(block, "head", None)
            report = {
                "name": getattr(block, "name", f"Pump_{id(block)}"),
                "type": "pump",
                # A pump raises the pressure, so its contribution to the network
                # drop is negative. `Pressure` cannot hold that, so the signed
                # value is a plain float in Pa.
                "pressure_gain": Pressure(max(gain_pa, 0.0), "Pa"),
                "pressure_drop_Pa": -gain_pa,
                "head_m": head.to("m").value if hasattr(head, "to") else head,
                "flow_m3s": getattr(flow_rate, "value", flow_rate),
                "branch_index": branch_index,
            }
            return -gain_pa, [report], series_meta

        if isinstance(block, Equipment):
            dp_pa = self._equipment_dp_pa(block).to("Pa").value
            report = {
                "name": getattr(block, "name", f"Equipment_{id(block)}"),
                "type": "equipment",
                "total_dp": Pressure(dp_pa, "Pa"),
                "pressure_drop_Pa": dp_pa,
                "flow_m3s": getattr(flow_rate, "value", flow_rate),
                "branch_index": branch_index,
            }
            return dp_pa, [report], series_meta

        if isinstance(block, Vessel):
            # A vessel is a hold-up point, not an inline resistance.
            report = {
                "name": getattr(block, "name", f"Vessel_{id(block)}"),
                "type": "vessel",
                "total_dp": Pressure(0.0, "Pa"),
                "pressure_drop_Pa": 0.0,
                "flow_m3s": getattr(flow_rate, "value", flow_rate),
                "branch_index": branch_index,
            }
            return 0.0, [report], series_meta

        if isinstance(block, Fitting):
            # A fitting added at a node has no pipe to take its velocity and
            # friction factor from, so its loss is not modelled here. Put it in the
            # `fittings` list of the pipe it belongs to and it is counted as a
            # minor loss of that pipe.
            report = {
                "name": getattr(block, "fitting_type", f"Fitting_{id(block)}"),
                "type": "fitting",
                "total_dp": Pressure(0.0, "Pa"),
                "pressure_drop_Pa": 0.0,
                "flow_m3s": getattr(flow_rate, "value", flow_rate),
                "branch_index": branch_index,
                "warnings": [
                    "Node-level fitting is not modelled inline; add it to the "
                    "`fittings` list of the adjoining pipe to include its loss."
                ],
            }
            return 0.0, [report], series_meta

        # --- plain lists --------------------------------------------------
        if isinstance(block, list):
            if not block:
                return 0.0, [], series_meta
            if all(isinstance(b, list) for b in block):
                # A list of branches is a parallel set.
                return self._evaluate_parallel(block, flow_rate, branch_index)
            if any(isinstance(b, list) for b in block):
                raise TypeError(
                    "Network list must contain either elements (a series branch) "
                    "or lists of elements (parallel branches), not a mix"
                )
            return self._evaluate_series(block, flow_rate, branch_index)

        # --- networks -----------------------------------------------------
        if isinstance(block, PipelineNetwork):
            if block.connection_type == "parallel":
                return self._evaluate_parallel(
                    block.elements, flow_rate, branch_index, net_name=block.name
                )
            return self._evaluate_series(block.elements, flow_rate, branch_index)

        raise TypeError(
            "Network must be a Pipe, Pump, Equipment, Vessel, Fitting, list of "
            f"elements/branches, or PipelineNetwork object, not {type(block).__name__}"
        )

    def _evaluate_series(
        self,
        elements: List[Any],
        flow_rate: VolumetricFlowRate,
        branch_index: int = 0,
    ) -> Tuple[float, List[Dict[str, Any]], Dict[str, Any]]:
        """
        Evaluate elements in series: same flow through each, pressure drops add.
        """
        total_dp_pa = 0.0
        reports: List[Dict[str, Any]] = []
        converged = True
        iterations = 0

        for element in elements:
            dp_pa, el_reports, meta = self._evaluate_block(element, flow_rate, branch_index)
            total_dp_pa += dp_pa
            reports.extend(el_reports)
            converged = converged and meta.get("converged", True)
            iterations = max(iterations, meta.get("iterations", 0))

        return total_dp_pa, reports, {
            "converged": converged,
            "iterations": iterations,
            "number_of_branches": 1,
            "branch_flows": None,
        }

    def _evaluate_parallel(
        self,
        branches: List[Any],
        flow_rate: VolumetricFlowRate,
        branch_index: int = 0,
        net_name: Optional[str] = None,
    ) -> Tuple[float, List[Dict[str, Any]], Dict[str, Any]]:
        """
        Evaluate branches in parallel: the flow splits, the pressure drop is shared.

        The split is resolved by :meth:`_balance_parallel_flows`; the block drop is
        the mean of the balanced branch drops, which is the common drop once the
        iteration has converged.
        """
        if not branches:
            return 0.0, [], {"converged": True, "iterations": 0,
                             "number_of_branches": 0, "branch_flows": []}
        if len(branches) == 1:
            dp_pa, reports, meta = self._evaluate_block(branches[0], flow_rate, branch_index)
            meta = dict(meta)
            meta["number_of_branches"] = 1
            meta["branch_flows"] = [getattr(flow_rate, "value", flow_rate)]
            return dp_pa, reports, meta

        flows, dps, converged, iterations = self._balance_parallel_flows(
            branches, flow_rate, net_name=net_name
        )

        reports: List[Dict[str, Any]] = []
        for idx, (branch, q_branch) in enumerate(zip(branches, flows)):
            _, br_reports, _ = self._evaluate_block(
                branch, VolumetricFlowRate(q_branch, "m3/s"), branch_index + idx
            )
            reports.extend(br_reports)

        # Parallel branches share one pressure drop, they do not add up.
        block_dp_pa = sum(dps) / len(dps)

        return block_dp_pa, reports, {
            "converged": converged,
            "iterations": iterations,
            "number_of_branches": len(branches),
            "branch_flows": flows,
        }

    def _balance_parallel_flows(
        self,
        branches: List[Any],
        q_total: VolumetricFlowRate,
        net_name: Optional[str] = None,
        tol: float = 1e-4,
        max_iter: int = 100,
    ) -> Tuple[List[float], List[float], bool, int]:
        """
        Split a total flow between parallel branches so that every branch sees the
        same pressure drop.

        Turbulent branch drop scales roughly as q^2, so the update is
        ``q_i <- q_i * sqrt(dp_mean / dp_i)`` followed by a rescale to ``q_total``,
        which conserves mass on every iteration. Convergence is measured on the
        spread of the branch drops, not on the size of the flow correction.

        Args:
            branches (List[Any]): The parallel branches.
            q_total (VolumetricFlowRate): Total flow entering the block.
            net_name (Optional[str]): Name of the parallel network, used to look up
                a user-supplied split in ``self.data["flow_split"]``.
            tol (float): Relative tolerance on the branch pressure drop spread.
            max_iter (int): Maximum number of iterations.

        Returns:
            Tuple[List[float], List[float], bool, int]:
                branch flows (m3/s), branch pressure drops (Pa), whether the
                iteration converged, and the number of iterations used.
        """
        n = len(branches)
        q_total_val = float(getattr(q_total, "value", q_total))
        flows = [q_total_val / n] * n

        # A user-supplied split fixes the flows; only the drops are then computed.
        split_cfg = (self.data.get("flow_split") or {}).get(net_name) if net_name else None
        if split_cfg and len(split_cfg) == n:
            vals = [float(x) for x in split_cfg]
            s = sum(vals) or 1.0
            flows = [q_total_val * (v / s) for v in vals]
            dps = [
                self._evaluate_block(branch, VolumetricFlowRate(q, "m3/s"))[0]
                for branch, q in zip(branches, flows)
            ]
            return flows, dps, True, 0

        dps = [0.0] * n
        iterations = 0
        for iterations in range(1, max_iter + 1):
            dps = [
                self._evaluate_block(branch, VolumetricFlowRate(q, "m3/s"))[0]
                for branch, q in zip(branches, flows)
            ]
            dp_mean = sum(dps) / n
            scale = max(abs(dp_mean), 1e-9)
            if max(abs(dp - dp_mean) for dp in dps) / scale < tol:
                return flows, dps, True, iterations

            # Only positive drops can be balanced by the q^2 law; a branch with a
            # net gain (a pump) or no loss at all is left at its current flow.
            if dp_mean <= 0 or any(dp <= 0 for dp in dps):
                return flows, dps, False, iterations

            updated = [q * math.sqrt(dp_mean / dp) for q, dp in zip(flows, dps)]
            s = sum(updated)
            if s <= 0:
                return flows, dps, False, iterations
            flows = [q * q_total_val / s for q in updated]

        return flows, dps, False, iterations


    # ---------------------- Graph networks (add_node / add_edge) -------------

    def _graph_edges(self, network: PipelineNetwork) -> Optional[List[Tuple[Any, str, str]]]:
        """
        The edges of a network built with `add_node` and `add_edge`, as
        (element, start node, end node) in the order they were added, or None
        for a block network (`series`, `parallel`, `add_series`,
        `add_parallel`), which is evaluated as before.

        Fittings added at a node with `add_fitting` are not edges. A network
        that mixes edges with elements that are not edges (a subnetwork, a
        component without nodes) cannot be read as a graph: None, with a
        UserWarning.
        """
        if not network.nodes:
            return None
        edges: List[Tuple[Any, str, str]] = []
        seen = set()
        mixed = False
        for elem in network.elements:
            if isinstance(elem, Fitting) and getattr(elem, "node", None) is not None:
                continue
            ends = None
            if isinstance(elem, (Pipe, Pump)):
                ends = (getattr(elem, "start_node", None), getattr(elem, "end_node", None))
            elif isinstance(elem, (Vessel, Equipment)):
                ins = getattr(elem, "inlet_nodes", [])
                outs = getattr(elem, "outlet_nodes", [])
                if len(ins) == 1 and len(outs) == 1:
                    ends = (ins[0], outs[0])
            if (
                ends is None
                or id(elem) in seen
                or any(
                    n is None or network.nodes.get(getattr(n, "name", None)) is not n
                    for n in ends
                )
            ):
                mixed = True
                continue
            seen.add(id(elem))
            edges.append((elem, ends[0].name, ends[1].name))
        if not edges:
            return None
        if mixed:
            _warn_at_caller(_GRAPH_NOT_SOLVED.format(_GRAPH_MIXED))
            return None
        return edges

    def _graph_topology(
        self,
        network: PipelineNetwork,
        edges: List[Tuple[Any, str, str]],
        q_in_m3s: float,
    ) -> Tuple[Optional[Dict[str, Any]], Optional[str]]:
        """
        The flow problem of a graph network: its inlet, the flow leaving each
        node, and a spanning tree.

        The inlet is the one node that no edge enters; the network flow given
        to `fit()` enters there. An edge's direction is the direction of
        positive flow; a flow against it comes out negative. The flow leaves
        at the node demands (`Node.demand`) and at the outlets, the nodes that
        no edge leaves. The outlets without a demand take what the demands
        leave, at one common pressure: they are joined to a virtual node by
        edges without loss, so their split is solved like any other loop.

        Each edge outside the spanning tree closes one independent loop,
        listed as (edge, +1 or -1) pairs, +1 where the loop runs along the
        edge's direction.

        Returns:
            (graph, None), or (None, reason) when the topology does not define
            the flows (no single inlet, no outlet, unconnected parts).

        Raises:
            ValueError: If the demands do not fit the inlet flow, or a node
                with a demand has no edge.
        """
        used: List[str] = []
        for _, start, end in edges:
            for name in (start, end):
                if name not in used:
                    used.append(name)
        for name, node in network.nodes.items():
            if name not in used and getattr(node, "demand", None) is not None:
                raise ValueError(f"Node '{name}' has a demand but no edge.")

        entered = {end for _, _, end in edges}
        left = {start for _, start, _ in edges}
        inlets = [n for n in used if n not in entered]
        if len(inlets) != 1:
            return None, _GRAPH_NO_INLET
        source = inlets[0]

        demands: Dict[str, float] = {}
        for name in used:
            demand = getattr(network.nodes[name], "demand", None)
            if demand is not None:
                demands[name] = float(demand.to("m3/s").value)
        free = [n for n in used if n not in left and n not in demands]
        if not free and not demands:
            return None, _GRAPH_NO_OUTLET

        tol = max(float(self.data.get("tolerance_m3s", DEFAULT_FLOW_TOL)), 1e-9 * q_in_m3s)
        q_free = q_in_m3s - sum(demands.values())
        if q_free < -tol:
            raise ValueError(
                f"The node demands add up to {sum(demands.values()):.6g} m3/s, "
                f"more than the inlet flow of {q_in_m3s:.6g} m3/s."
            )
        if not free and abs(q_free) > tol:
            raise ValueError(
                f"The node demands add up to {sum(demands.values()):.6g} m3/s and "
                f"the inlet flow is {q_in_m3s:.6g} m3/s; with a demand on every "
                "outlet the two must be equal."
            )

        # Flow leaving each node (the inlet's is negative: the flow enters).
        outflow = {name: demands.get(name, 0.0) for name in used}
        outflow[source] -= q_in_m3s
        graph_edges = [
            {"element": elem, "start": start, "end": end, "virtual": False}
            for elem, start, end in edges
        ]
        nodes = list(used)
        if len(free) == 1:
            outflow[free[0]] += q_free
        elif free:
            common = "(outlets)"
            while common in network.nodes:
                common = f"({common})"
            nodes.append(common)
            outflow[common] = q_free
            for name in free:
                graph_edges.append(
                    {"element": None, "start": name, "end": common, "virtual": True}
                )

        # Spanning tree, breadth first from the inlet.
        incident: Dict[str, List[int]] = {name: [] for name in nodes}
        for i, edge in enumerate(graph_edges):
            incident[edge["start"]].append(i)
            incident[edge["end"]].append(i)
        parent: Dict[str, Optional[int]] = {source: None}
        depth = {source: 0}
        order = [source]
        k = 0
        while k < len(order):
            name = order[k]
            k += 1
            for i in incident[name]:
                edge = graph_edges[i]
                other = edge["end"] if edge["start"] == name else edge["start"]
                if other not in parent:
                    parent[other] = i
                    depth[other] = depth[name] + 1
                    order.append(other)
        if len(order) != len(nodes):
            return None, _GRAPH_DISCONNECTED
        tree = {i for i in parent.values() if i is not None}
        chords = [i for i in range(len(graph_edges)) if i not in tree]

        def up(name: str) -> Tuple[str, int, int]:
            """Parent node, tree edge, and +1 if going up runs along the edge."""
            i = parent[name]
            edge = graph_edges[i]
            if edge["end"] == name:
                return edge["start"], i, -1
            return edge["end"], i, 1

        loops = []
        for chord in chords:
            # chord start -> chord end, then back along the tree to the start
            a, b = graph_edges[chord]["end"], graph_edges[chord]["start"]
            from_end, from_start = [], []
            while depth[a] > depth[b]:
                a, i, sign = up(a)
                from_end.append((i, sign))
            while depth[b] > depth[a]:
                b, i, sign = up(b)
                from_start.append((i, sign))
            while a != b:
                a, i, sign = up(a)
                from_end.append((i, sign))
                b, i, sign = up(b)
                from_start.append((i, sign))
            loops.append(
                [(chord, 1)] + from_end + [(i, -sign) for i, sign in reversed(from_start)]
            )

        outlets = [n for n in used if n != source and (n in demands or n in free)]
        return {
            "edges": graph_edges,
            "nodes": nodes,
            "source": source,
            "outlets": outlets,
            "outflow": outflow,
            "order": order,
            "parent": parent,
            "chords": chords,
            "loops": loops,
            "elevation": {name: _elevation_m(network.nodes[name]) for name in used},
        }, None

    @staticmethod
    def _graph_tree_flows(graph: Dict[str, Any], chord_flows: Dict[int, float]) -> List[float]:
        """
        Edge flows (m3/s, positive along the edge) that meet the mass balance
        at every node, for the given flows in the edges outside the spanning
        tree. Each tree edge carries what the part of the tree beyond it
        takes, leaves first.
        """
        edges = graph["edges"]
        flows = [0.0] * len(edges)
        balance = {name: 0.0 for name in graph["nodes"]}  # flow in - flow out
        for i, q in chord_flows.items():
            flows[i] = q
            balance[edges[i]["end"]] += q
            balance[edges[i]["start"]] -= q
        for name in reversed(graph["order"][1:]):
            i = graph["parent"][name]
            edge = edges[i]
            if edge["end"] == name:
                q = graph["outflow"][name] - balance[name]
            else:
                q = balance[name] - graph["outflow"][name]
            flows[i] = q
            balance[edge["end"]] += q
            balance[edge["start"]] -= q
        return flows

    def _graph_edge_drop(
        self, graph: Dict[str, Any], edge: Dict[str, Any], q: float, rho: float, q_floor: float
    ) -> Tuple[float, float, float]:
        """
        Pressure drop along an edge (start minus end, Pa) at the signed flow
        `q` (m3/s), its slope d(drop)/dq used by the loop solver, and the
        static part.

        A pipe's friction and fitting losses are those of `_pipe_calculation`
        at |q| (the same as a single-pipe run), with the sign of the flow. The
        static head rho g (z_end - z_start) is signed on every edge, so a
        downhill edge gains pressure; node pressures need it and it cancels
        around a loop. A pump adds its fixed gain and equipment its fixed
        drop, whatever the flow.
        """
        if edge["virtual"]:
            return 0.0, 0.0, 0.0
        elem = edge["element"]
        elevation = graph["elevation"]
        static = rho * G * (elevation[edge["end"]] - elevation[edge["start"]])
        if isinstance(elem, Pipe):
            q_eval = max(abs(q), q_floor)
            calc = self._pipe_calculation(elem, VolumetricFlowRate(q_eval, "m3/s"))
            friction = calc["major_dp_pa"] + calc["minor_dp_pa"]
            # Turbulent drop goes as q^2: slope 2 dp / q.
            slope = 2.0 * friction / q_eval
            if abs(q) < q_floor:
                friction *= abs(q) / q_floor
            return math.copysign(friction, q) + static, slope, static
        if isinstance(elem, Pump):
            return -self._pump_gain_pa(elem).to("Pa").value + static, 0.0, static
        if isinstance(elem, Equipment):
            return self._equipment_dp_pa(elem).to("Pa").value + static, 0.0, static
        return static, 0.0, static

    def _size_graph_network(
        self, network: PipelineNetwork, graph: Dict[str, Any], q_in: VolumetricFlowRate, **kwargs: Any
    ) -> None:
        """
        Sizes the pipes of a graph network that have no diameter, each for
        the flow in its own edge (`_solve_for_diameter_network`); pipes with a
        diameter keep it.

        A tree network's flows come from the mass balance alone, so one pass
        does. In a looped one the split depends on the sizes: every pipe to
        size is first sized for the network flow, then the flows are solved
        and the pipes sized again for them, until no size changes (at most
        `GRAPH_MAX_SIZING_PASSES` passes).
        """
        to_size = [p for p in network.get_all_pipes() if self._pipe_bore(p) is None]
        if not to_size:
            return
        q_total = float(q_in.to("m3/s").value)
        if graph["loops"]:
            design = {id(p): q_total for p in to_size}
        else:
            tree = self._graph_tree_flows(graph, {})
            design = {
                id(e["element"]): abs(q) for e, q in zip(graph["edges"], tree) if not e["virtual"]
            }
            self._solve_for_diameter_network(
                network, design_flows=design, pipes_to_size=to_size, **kwargs
            )
            return

        sizes = None
        for _ in range(GRAPH_MAX_SIZING_PASSES):
            self._solve_for_diameter_network(
                network, design_flows=design, pipes_to_size=to_size, verbose=False, **kwargs
            )
            new_sizes = [p.internal_diameter.to("m").value for p in to_size]
            if new_sizes == sizes:
                break
            sizes = new_sizes
            solved = self._solve_graph_network(network, graph, q_in)
            design = {k: abs(q) for k, q in solved["edge_flows"].items()}
        else:
            _warn_at_caller(_GRAPH_SIZES_NOT_SETTLED)
        # Once more, printing the sizing on the final flows.
        self._solve_for_diameter_network(
            network, design_flows=design, pipes_to_size=to_size, **kwargs
        )

    def _graph_balance_loops(
        self, graph: Dict[str, Any], chord_flows: Dict[int, float], rho: float, q_floor: float
    ) -> Tuple[bool, int]:
        """
        Newton iteration on the loop flows (see `_solve_graph_network`),
        updating the flows of the loop-closing edges in `chord_flows` in place.

        Returns:
            (converged, iterations)

        Raises:
            ValueError: If a loop has no pipe, so its flow is not defined.
        """
        edges, loops, chords = graph["edges"], graph["loops"], graph["chords"]
        for loop in loops:
            if not any(isinstance(edges[i]["element"], Pipe) for i, _ in loop):
                raise ValueError(_GRAPH_LOOP_WITHOUT_PIPE)
        converged = False
        iterations = 0
        for iterations in range(1, GRAPH_MAX_ITER + 1):
            flows = self._graph_tree_flows(graph, chord_flows)
            evaluated = [
                self._graph_edge_drop(graph, edge, q, rho, q_floor)
                for edge, q in zip(edges, flows)
            ]
            residual = [sum(sign * evaluated[i][0] for i, sign in loop) for loop in loops]
            # Static heads cancel around a loop; the losses set the scale.
            scale = [
                sum(abs(evaluated[i][0] - evaluated[i][2]) for i, _ in loop) for loop in loops
            ]
            if all(abs(r) <= GRAPH_LOOP_TOL * max(sc, 1e-9) for r, sc in zip(residual, scale)):
                converged = True
                break
            sign_in = [dict(loop) for loop in loops]
            jacobian = [
                [
                    sum(
                        sign * sign_in[b][i] * evaluated[i][1]
                        for i, sign in loops[a] if i in sign_in[b]
                    )
                    for b in range(len(loops))
                ]
                for a in range(len(loops))
            ]
            delta = _solve_linear(jacobian, [-r for r in residual])
            if delta is None:
                raise ValueError(_GRAPH_LOOP_WITHOUT_PIPE)
            for chord, d in zip(chords, delta):
                chord_flows[chord] += d
        return converged, iterations

    @staticmethod
    def _graph_node_pressures(graph: Dict[str, Any], drops: List[float]) -> Dict[str, float]:
        """Pressure at each node relative to the inlet (Pa), along the tree."""
        edges = graph["edges"]
        pressure = {graph["source"]: 0.0}
        for name in graph["order"][1:]:
            i = graph["parent"][name]
            edge = edges[i]
            if edge["end"] == name:
                pressure[name] = pressure[edge["start"]] - drops[i]
            else:
                pressure[name] = pressure[edge["end"]] + drops[i]
        return pressure

    @staticmethod
    def _graph_governing_path(graph: Dict[str, Any], flows: List[float], outlet: str) -> List[str]:
        """
        Nodes from the inlet to `outlet`, going upstream from the outlet along
        the edge that brings it the most flow.
        """
        path = [outlet]
        seen = {outlet}
        name = outlet
        while name != graph["source"]:
            best = None
            for i, edge in enumerate(graph["edges"]):
                if edge["virtual"]:
                    continue
                if edge["end"] == name and flows[i] > 0:
                    other, q = edge["start"], flows[i]
                elif edge["start"] == name and flows[i] < 0:
                    other, q = edge["end"], -flows[i]
                else:
                    continue
                if other not in seen and (best is None or q > best[1]):
                    best = (other, q)
            if best is None:
                break
            name = best[0]
            seen.add(name)
            path.append(name)
        return list(reversed(path))

    def _solve_graph_network(
        self, network: PipelineNetwork, graph: Dict[str, Any], q_in: VolumetricFlowRate
    ) -> Dict[str, Any]:
        """
        Flow in every edge of a graph network from the mass balance at its
        nodes, then the drop along each edge, the node pressures and the
        governing drop: from the inlet to the outlet with the lowest
        pressure.

        A tree network's flows follow from the mass balance alone. In a
        looped one the flow around each loop is found so that the pressure
        drops around every loop add up to zero, by Newton's method on all
        loops at once (Hardy Cross corrects one loop at a time with the same
        terms): the correction dq solves J dq = -r, r the pressure imbalance
        of each loop and J[a][b] the sum over the edges shared by loops a and
        b of their slopes 2 dp/q, with the signs of the two loops. The drops
        are those of `_pipe_calculation`, so the result matches single-pipe
        runs. Converged when every loop's imbalance is below `GRAPH_LOOP_TOL`
        of the sum of the losses around it.

        Returns:
            Dict with the element `reports` (in the order the elements were
            added, each with its `start_node`, `end_node` and signed
            `flow_m3s`), `total_dp_Pa` (the governing drop), `converged`,
            `iterations` and the graph `summary` entries.
        """
        q_in_m3s = float(q_in.to("m3/s").value)
        rho = self._get_density().to("kg/m3").value
        q_floor = max(1e-9 * q_in_m3s, 1e-15)
        edges = graph["edges"]

        chord_flows = {i: 0.0 for i in graph["chords"]}
        iterations, converged = 0, True
        if graph["loops"]:
            converged, iterations = self._graph_balance_loops(
                graph, chord_flows, rho, q_floor
            )
            if not converged:
                _warn_at_caller(_GRAPH_NOT_CONVERGED)
        flows = self._graph_tree_flows(graph, chord_flows)

        drops, statics = [], []
        for edge, q in zip(edges, flows):
            drop, _, static = self._graph_edge_drop(graph, edge, q, rho, q_floor)
            drops.append(drop)
            statics.append(static)
        pressure = self._graph_node_pressures(graph, drops)

        # Element reports, in the order the elements were added.
        index = {id(e["element"]): i for i, e in enumerate(edges) if not e["virtual"]}
        reports: List[Dict[str, Any]] = []
        for elem in network.elements:
            i = index.get(id(elem))
            if i is None:
                # A fitting at a node: reported as in block networks.
                reports.extend(self._evaluate_block(elem, q_in)[1])
                continue
            edge, q = edges[i], flows[i]
            _, element_reports, _ = self._evaluate_block(
                elem, VolumetricFlowRate(max(abs(q), q_floor), "m3/s")
            )
            report = element_reports[0]
            report.update({
                "start_node": edge["start"],
                "end_node": edge["end"],
                "flow_m3s": q,
                "pressure_drop_Pa": drops[i],
                "elevation_dp_Pa": statics[i],
            })
            if "total_dp" in report:
                report["total_dp"] = Pressure(max(drops[i], 0.0), "Pa")
            if q < -q_floor and isinstance(elem, (Pump, Equipment)):
                report.setdefault("warnings", []).append(_GRAPH_REVERSE_FLOW)
                _warn_at_caller(_GRAPH_REVERSE_FLOW)
            reports.append(report)

        # Flow leaving the network at each outlet, from the edge flows.
        outlet_flows = {}
        for name in graph["outlets"]:
            outlet_flows[name] = sum(
                (q if e["end"] == name else -q)
                for e, q in zip(edges, flows)
                if not e["virtual"] and name in (e["start"], e["end"])
            )
        drop_from_inlet = {
            name: 0.0 - pressure[name] for name in graph["order"] if name in graph["elevation"]
        }
        governing = (
            max(graph["outlets"], key=lambda n: drop_from_inlet[n])
            if graph["outlets"] else None
        )
        total_dp_pa = drop_from_inlet[governing] if governing is not None else 0.0

        summary = {
            "solver": "graph",
            "inlet_node": graph["source"],
            "number_of_loops": len(graph["chords"]),
            "governing_outlet": governing,
            "governing_path": (
                self._graph_governing_path(graph, flows, governing) if governing else []
            ),
            "outlet_flows_m3s": outlet_flows,
            "node_pressure_drop_Pa": drop_from_inlet,
        }
        p_in = self._as_pressure(self.data.get("inlet_pressure"))
        if p_in is not None:
            p_in_pa = p_in.to("Pa").value
            summary["node_pressures_Pa"] = {
                name: p_in_pa - dp for name, dp in drop_from_inlet.items()
            }
        return {
            "reports": reports,
            "edge_flows": {
                id(e["element"]): q for e, q in zip(edges, flows) if not e["virtual"]
            },
            "total_dp_Pa": total_dp_pa,
            "converged": converged,
            "iterations": iterations,
            "summary": summary,
        }


    # ---------------------- Network Solvers ---------------------------------


    def _solve_network_dual(self, network: Any, q_total: VolumetricFlowRate, tol: float = 1e-6) -> Tuple[Dict[str, Any], Any]:
        """
        Top-level solver for networks with multiple branches.

        Balances flows across parallel branches and adds drops along series
        branches, so that the returned ``total_dp_Pa`` is the drop from the network
        inlet to its outlet rather than a sum over every element.
        """
        _, reports, summary = self._compute_network(network, q_total)
        branch_flows = summary.get("branch_flows")
        if not branch_flows:
            branch_flows = [float(getattr(q_total, "value", q_total))]

        return {
            "success": summary.get("converged", True),
            "branch_flows": branch_flows,
            "reports": reports,
            "total_dp_Pa": summary.get("total_pressure_drop_Pa", 0.0),
            "iterations": summary.get("iterations", 0),
        }, None

    def _normalize_branches(self, network) -> list[list[Any]]:
        """
        Converts any PipelineNetwork or list of branches into a flat list of
        branches, where each branch is a list of inline elements (see
        ``INLINE_ELEMENTS``).

        Args:
            network (Any): The network or list of elements to normalize.

        Returns:
            list[list[Any]]: A flattened list of branches.

        Raises:
            TypeError: If the network contains an element type that cannot be
                placed in a branch.
        """
        if isinstance(network, INLINE_ELEMENTS):
            return [[network]]
        elif isinstance(network, list):
            # Flatten each branch recursively
            normalized = []
            for item in network:
                normalized.extend(self._normalize_branches(item))
            return normalized
        elif isinstance(network, PipelineNetwork):
            branches = []
            if network.connection_type == "series":
                # Treat entire series network as a single branch
                series_branch = []
                for el in network.elements:
                    if isinstance(el, INLINE_ELEMENTS):
                        series_branch.append(el)
                    elif isinstance(el, PipelineNetwork):
                        # Flatten nested series inside this branch
                        nested_branches = self._normalize_branches(el)
                        # For series, nested branch is appended to current branch
                        if nested_branches:
                            series_branch.extend(nested_branches[0])
                    else:
                        raise TypeError(
                            f"Element '{getattr(el, 'name', el)}' of type "
                            f"{type(el).__name__} cannot be part of a branch"
                        )
                branches.append(series_branch)
            elif network.connection_type == "parallel":
                # Each element is a separate branch
                for el in network.elements:
                    if isinstance(el, INLINE_ELEMENTS):
                        branches.append([el])
                    elif isinstance(el, PipelineNetwork):
                        nested = self._normalize_branches(el)
                        branches.extend(nested)
                    else:
                        raise TypeError(
                            f"Element '{getattr(el, 'name', el)}' of type "
                            f"{type(el).__name__} cannot be part of a branch"
                        )
            return branches
        else:
            raise TypeError(
                "Network must be an inline element, a list of elements/branches, "
                "or a PipelineNetwork-like object"
            )


    # ---------------------- Utility helpers ---------------------------------
    def _as_pressure(self, maybe_pressure: Any, default_unit: str = "Pa") -> Optional[Pressure]:
        """
        Converts input to a Pressure object.
        """
        if maybe_pressure is None:
            return None
        if isinstance(maybe_pressure, Pressure):
            return maybe_pressure
        return Pressure(float(maybe_pressure), default_unit)

    def _pump_gain_pa(self, pump: Any) -> Pressure:
        """
        Converts pump object head/pressure to Pa.
        Accepts `head` (m) or inlet/outlet pressures.
        """
        rho_obj = getattr(pump, "density", None)
        if rho_obj is None:
            rho = self._get_density().to("kg/m3").value
        elif hasattr(rho_obj, "to"):
            rho = rho_obj.to("kg/m3").value
        else:
            rho = float(rho_obj)

        pin = getattr(pump, "inlet_pressure", None)
        pout = getattr(pump, "outlet_pressure", None)
        if pin is not None and pout is not None:
            gain_pa = (
                self._as_pressure(pout).to("Pa").value
                - self._as_pressure(pin).to("Pa").value
            )
            if gain_pa < 0:
                raise ValueError(
                    f"Pump '{getattr(pump, 'name', '?')}' has an outlet pressure "
                    "below its inlet pressure"
                )
            return Pressure(gain_pa, "Pa")

        head = getattr(pump, "head", None)
        if head is not None:
            head_m = head.to("m").value if hasattr(head, "to") else float(head)
            return Pressure(rho * G * head_m, "Pa")
        return Pressure(0.0, "Pa")

    def _equipment_dp_pa(self, eq: Any) -> Pressure:
        """
        Converts Equipment pressure_drop (assumed bar) to Pa if needed.
        """
        dp = getattr(eq, "pressure_drop", 0.0) or 0.0
        return Pressure(float(dp), "bar").to("Pa") if not isinstance(dp, Pressure) else dp


    # -------------------- RUN / SUMMARY --------------------------------------

    def run(self) -> PipelineResults:
        """Execute pipeline simulation and return PipelineResults with all losses included."""

        # -----------------------
        # Gather inputs
        # -----------------------
        net = self.data.get("network")
        q_in = self._infer_flowrate()  # volumetric flow
        tol = self.data.get("tolerance_m3s", DEFAULT_FLOW_TOL)
        diameter = self.data.get("diameter")
        available_dp = self.data.get("available_dp")
        fluid = self.data.get("fluid")
        G = 9.80665  # gravity for head calculation

        results_out: Dict[str, Any] = {"mode": None, "summary": {}, "components": []}

        # Helper: safely convert unit objects to float values
        def _to_value(obj, prefer_unit: Optional[str] = None):
            if obj is None:
                return 0.0
            try:
                if hasattr(obj, "to") and prefer_unit is not None:
                    conv = obj.to(prefer_unit)
                    return float(getattr(conv, "value", conv))
                if hasattr(obj, "value"):
                    return float(obj.value)
                if hasattr(obj, "magnitude"):
                    return float(obj.magnitude)
                return float(obj)
            except Exception:
                return 0.0

        # -----------------------
        # NETWORK MODE
        # -----------------------
        if isinstance(net, PipelineNetwork):
            # A network built with add_node / add_edge is solved as a graph:
            # the flow in each edge from the mass balance at the nodes. It
            # used to run as one series chain, every edge at the full flow.
            graph = None
            graph_edges = self._graph_edges(net)
            if graph_edges is not None:
                graph, reason = self._graph_topology(net, graph_edges, q_in.to("m3/s").value)
                if graph is None:
                    _warn_at_caller(_GRAPH_NOT_SOLVED.format(reason))

            # --------------------------------------------------
            # Step 1: Detect pipes missing diameter definitions
            # --------------------------------------------------
            missing_diameter = any(
                getattr(p, "internal_diameter", None) is None and getattr(p, "nominal_diameter", None) is None
                for p in net.get_all_pipes()
            )

            # --------------------------------------------------
            # Step 2: Auto-size missing diameters if any found
            # --------------------------------------------------
            if missing_diameter:
                print("🔄 Auto-sizing network pipe diameters...")
                kwargs = self.data.copy()
                kwargs.pop("network", None)
                # The sizing sets the size of each pipe it sizes. The sizes
                # were also copied again here by pipe name, which gave a pipe
                # the user had sized the size of another pipe of the same name.
                if graph is not None:
                    # Each pipe for the flow of its own edge.
                    self._size_graph_network(net, graph, q_in, **kwargs)
                else:
                    self._solve_for_diameter_network(net, **kwargs)

            # --------------------------------------------------
            # Step 3: Assign flowrate to pipes if missing
            # --------------------------------------------------
            for p in net.get_all_pipes():
                current_flow = getattr(p, "flow_rate", None)
                if current_flow is None or _to_value(current_flow) <= 0:
                    try:
                        p.flow_rate = VolumetricFlowRate(q_in.value, "m3/s")
                    except Exception:
                        p.flow_rate = q_in

            # --------------------------------------------------
            # Step 4: Solve the (now ready) network
            # --------------------------------------------------
            graph_summary: Dict[str, Any] = {}
            if graph is not None:
                solved = self._solve_graph_network(net, graph, q_in)
                solved_dict = {
                    "success": solved["converged"],
                    "reports": solved["reports"],
                    "total_dp_Pa": solved["total_dp_Pa"],
                    "iterations": solved["iterations"],
                }
                solver_meta = None
                graph_summary = solved["summary"]
            else:
                solved_dict, solver_meta = self._solve_network_dual(net, q_in, tol)
            reports = solved_dict.get("reports", []) or []

            # Convert reports to dictionaries
            comp_list = []
            for r in reports:
                if isinstance(r, dict):
                    comp_list.append(r)
                else:
                    try:
                        comp_list.append(r.as_dict())
                    except Exception:
                        comp_list.append({
                            "name": getattr(r, "name", None),
                            "pressure_drop_Pa": _to_value(getattr(r, "pressure_drop_Pa", None)),
                            "minor_dp": _to_value(getattr(r, "minor_dp", 0.0)),
                            "elevation_dp": _to_value(getattr(r, "elevation_dp", 0.0))
                        })

            # Inlet-to-outlet drop from the solver. Element drops already include
            # their major, minor and elevation terms, and parallel branches share
            # one drop, so they must not be summed here.
            total_dp_pa = _to_value(solved_dict.get("total_dp_Pa", 0.0), prefer_unit="Pa")

            # Fluid density
            rho_obj = self._get_density() if hasattr(self, "_get_density") else getattr(fluid, "density", 1000.0)
            rho = _to_value(rho_obj() if callable(rho_obj) else rho_obj, prefer_unit="kg/m3")

            # Head loss and pump power
            total_head_m = total_dp_pa / (rho * G) if rho else float("inf")
            pump_eff = self.data.get("pump_efficiency", DEFAULT_PUMP_EFFICIENCY)
            shaft_power_kw = (total_dp_pa * q_in.value) / (1000.0 * pump_eff) if pump_eff else 0.0

            # Store results
            results_out.update({
                "mode": "network",
                "summary": {
                    "inlet_flow_m3s": q_in.value,
                    "total_pressure_drop_Pa": total_dp_pa,
                    "total_head_m": total_head_m,
                    "pump_shaft_power_kW": shaft_power_kw,
                    "solver_converged": solved_dict.get("success", False),
                    "solver_iterations": solved_dict.get("iterations", getattr(solver_meta, "iterations", None)),
                    **graph_summary,
                },
                "components": comp_list
            })
        # -----------------------
        # SINGLE PIPE MODE
        # -----------------------
        else:
            pipe_instance = self._ensure_pipe_object()
            setattr(pipe_instance, "fittings", self.data.get("fittings", []))

            if diameter is None:
                # Solve for optimum diameter based on available_dp
                self.data.update({
                    "pipe": pipe_instance,
                    "fluid": fluid,
                    "available_dp": available_dp,
                })
                pr = self._solve_for_diameter(**self.data)
                self._results = pr
                return pr

            # Diameter provided → calculate on the bore that fit() resolved. The
            # nominal size goes with it, so the pipe does not keep a size the
            # bore does not belong to.
            pipe_instance.internal_diameter = _ensure_diameter_obj(diameter)
            pipe_instance.nominal_diameter = self.data.get("nominal_diameter")
            if pipe_instance.nominal_diameter is not None:
                pipe_instance.schedule = self.data.get("schedule", pipe_instance.schedule)
            calc = self._pipe_calculation(pipe_instance, q_in)
            # As it is, or rated as a gas with fit(gas_flow="isothermal").
            calc = gas_flow_calculation(self, calc)

            D_final = self._resolve_internal_diameter(pipe_instance)
            # "pressure_drop" is already major + minor + elevation.
            total_dp_pa = _to_value(calc.get("pressure_drop", 0.0), prefer_unit="Pa")

            # The density the pressure drop was calculated with: a `density`
            # given to fit(), else the fluid's. `fluid.density()` was read
            # here, which raised AttributeError when density and viscosity
            # were given without a fluid.
            rho_val = _to_value(self._get_density(), prefer_unit="kg/m3")
            total_head_m = total_dp_pa / (rho_val * G) if rho_val else float("inf")
            pump_eff = self.data.get("pump_efficiency", DEFAULT_PUMP_EFFICIENCY)
            shaft_power_kw = (total_dp_pa * q_in.value) / (1000.0 * pump_eff) if pump_eff else 0.0
            velocity_val = _to_value(calc.get("velocity"), prefer_unit="m/s")

            results_out.update({
                "mode": "single_pipe",
                "summary": {
                    "flow_m3s": q_in.value,
                    "total_pressure_drop_Pa": total_dp_pa,
                    "total_head_m": total_head_m,
                    "pump_shaft_power_kW": shaft_power_kw,
                    "velocity": velocity_val,
                    "reynolds": calc.get("reynolds"),
                    "friction_factor": calc.get("friction_factor"),
                    "calculated_diameter_m": D_final.value,
                    "nominal_diameter": pipe_instance.nominal_diameter,
                },
                "components": [{
                    "type": "pipe",
                    "name": pipe_instance.name,
                    "length": pipe_instance.length,
                    "diameter": D_final,
                    "nominal_diameter": pipe_instance.nominal_diameter,
                    "velocity": velocity_val,
                    "reynolds": calc.get("reynolds"),
                    "friction_factor": calc.get("friction_factor"),
                    "major_dp": calc.get("major_dp"),
                    "minor_dp": calc.get("minor_dp"),
                    "elevation_dp": calc.get("elevation_dp"),
                    "fitting_losses": calc.get("fitting_losses", []),
                    "total_dp": total_dp_pa,
                }],
            })
            report_gas_flow(results_out, calc)

        # Store consistent PipelineResults
        self._results = PipelineResults(results_out)
        return self._results


    def summary(self) -> Optional[PipelineResults]:
        """
        Returns the summary of the last run.
        """
        if not self._results:
            print("No results available for summary.")
            return None
        return self._results.summary()

    # ---------------------- Backwards compatibility / helpers ---------------
    def _ensure_pipe_object(self) -> Pipe:
        """
        Constructs a Pipe object from engine data if not provided.
        """
        if isinstance(self.data.get("pipe"), Pipe):
            return self.data["pipe"]
        d = self.data.get("diameter")
        L = self.data.get("length") or Length(1.0, "m")
        if d is None:
            # compute optimum
            ideal = OptimumPipeDiameter(flow_rate=self._infer_flowrate(), density=self._get_density()).calculate()
            p = Pipe(name="Main Pipe", nominal_diameter=ideal, length=L)
            self.data["pipe"] = p
            return p
        if not isinstance(d, Diameter):
            d = _ensure_diameter_obj(d, self.data.get("assume_mm_for_numbers", True))
        p = Pipe(name="Main Pipe", nominal_diameter=self.data.get("nominal_diameter"),
                 schedule=self.data.get("schedule") or "STD", internal_diameter=d, length=L)
        self.data["pipe"] = p
        return p

    # ---------------------- Diameter helpers --------------------------------
    def _resolve_internal_diameter(self, pipe: Pipe) -> Diameter:
        """
        Return internal diameter as a Diameter object, safely.

        Args:
            pipe (Pipe): The pipe object to get the diameter from.

        Returns:
            Diameter: The resolved diameter object.
        """
        if getattr(pipe, "internal_diameter", None):
            return pipe.internal_diameter
        if getattr(pipe, "nominal_diameter", None):
            # A nominal size set on the pipe after it was built: look its bore up.
            d = as_diameter(pipe.nominal_diameter, "m", "Pipe nominal_diameter")
            bore = get_internal_diameter(d, getattr(pipe, "schedule", "STD") or "STD")
            if bore is not None:
                return bore
            _warn_at_caller(
                "Pipe nominal_diameter has no tabulated bore for its schedule, so it "
                "is used as the internal diameter, as before. Set internal_diameter "
                "for a non-standard bore."
            )
            return d
        if getattr(self, "diameter", None):
            d = self.diameter
            return d if isinstance(d, Diameter) else Diameter(float(d), "m")

        # compute optimum and pick nearest standard
        opt_d = OptimumPipeDiameter(flow_rate=self._infer_flowrate(), density=self._get_density()).calculate()
        _, std_d = self._select_standard_diameter(opt_d.to("m").value)
        return std_d


    def _select_standard_diameter(self, ideal_d_m: float) -> Tuple[str, Diameter]:
        """
        Maps a continuous ideal diameter (m) to the nearest standard nominal pipe size.

        Always returns (label, Diameter), never a raw float.
        Picks the smallest standard size that is >= ideal_d_m.

        Args:
            ideal_d_m (float): The ideal diameter in meters.

        Returns:
            Tuple[str, Diameter]: The label and the Diameter object.

        Raises:
            ValueError: If no standard pipe diameters are available.
        """
        candidates: List[Tuple[str, Diameter]] = []

        for nominal in list_available_pipe_diameters():
            try:
                # The STD bore of the size; the nominal size itself used to be
                # returned as the internal diameter, labelled "4 in mm".
                d_internal = get_internal_diameter(nominal, "STD") or nominal
                if not isinstance(d_internal, Diameter):
                    d_internal = Diameter(float(d_internal), "m")
                candidates.append((str(nominal), d_internal))
            except Exception:
                continue

        # sort ascending by internal diameter
        candidates.sort(key=lambda x: x[1].to("m").value)

        for label, d in candidates:
            if d.to("m").value >= ideal_d_m:
                return label, d

        # fallback: return largest available
        if candidates:
            return candidates[-1][0], candidates[-1][1]

        raise ValueError("No standard pipe diameters available in catalog")
    


    @staticmethod
    def _velocity_range_index(
        velocities: List[float], start: int, v_min: float, v_max: float
    ) -> Tuple[int, Optional[str]]:
        """
        The standard size for velocity-based sizing.

        `velocities` are those of the standard sizes in ascending order of bore,
        and `start` is the size the sizing aims at: the smallest bore at or
        above the one for the middle of the recommended range. That size is
        kept when its velocity is in the range. Rounding the bore up can take
        the velocity below the range (chlorine at 10 000 kg/h: 8 in at 4.87 m/s
        for 5 to 10 m/s); the next smaller size is then used when it is within
        the maximum (6 in at 8.4 m/s), and the start size otherwise.

        Returns:
            (index, note): note is None when the velocity is in the range, and
            otherwise says why no standard size puts it there.
        """
        v = velocities[start]
        if v < v_min and start > 0 and velocities[start - 1] <= v_max:
            return start - 1, None
        if v < v_min:
            if start == 0:
                return start, (
                    "No standard size is in the range: the flow is too small "
                    "for the smallest size."
                )
            return start, (
                f"No standard size is in the range: the next smaller size would "
                f"exceed the maximum ({velocities[start - 1]:.2f} m/s), so the "
                f"maximum governs."
            )
        if v > v_max:
            return start, (
                "No standard size is in the range: even the largest size exceeds "
                "the maximum."
            )
        return start, None

    def _solve_for_diameter(self, **kwargs):
        """
        Sizing a single pipeline to meet either a target velocity or an available pressure drop.
        The function iteratively tests all standard pipe sizes to find the best fit.
        """
        
        # helpers for units/values
        def _to_value(obj, attr="value"):
            """Return numeric value for your unit wrappers (Pressure, Variable, Diameter, etc.)."""
            if obj is None:
                return None
            if hasattr(obj, "to"):
                for unit in ("Pa", "m", "m^3/s", "m3/s", "in"):
                    try:
                        converted = obj.to(unit)
                        if hasattr(converted, "value"):
                            return float(converted.value)
                    except Exception:
                        continue
            if hasattr(obj, "value"):
                return float(obj.value)
            try:
                return float(obj)
            except Exception:
                return None

        def _pressure_to_Pa(p):
            """Accept Pressure, Variable, numeric and return Pa float."""
            if p is None:
                return None
            if hasattr(p, "to"):
                try:
                    return float(p.to("Pa").value)
                except Exception:
                    pass
            if hasattr(p, "value"):
                return float(p.value)
            try:
                return float(p)
            except Exception:
                return None
        
        # Inputs
        fluid = kwargs.get("fluid") or self.data.get("fluid")
        flow_rate = self._infer_flowrate()
        available_dp = kwargs.get("available_dp") or self.data.get("available_dp")
        pump_eff = kwargs.get("pump_efficiency", self.data.get("pump_efficiency", 0.75))
        G = 9.80665
        
        if not fluid or not flow_rate:
            raise ValueError("flow_rate and fluid are required for diameter sizing.")
        
        pipe = self._ensure_pipe_object()
        q_val = _to_value(flow_rate)
        
        # Define velocity range globally
        vel_range = get_recommended_velocity(getattr(fluid, "name", "").strip().lower().replace(" ", "_"))
        if vel_range is None:
            v_min, v_max = 0.5, 100.0
        elif isinstance(vel_range, tuple):
            v_min, v_max = vel_range
        else:
            v_min = v_max = float(vel_range)

        available_dp_pa = _pressure_to_Pa(available_dp)
        
        available_dp_met = None
        range_note = None
        if available_dp_pa is not None:
            all_standard_diameters = list_available_pipe_diameters()
            if not all_standard_diameters:
                raise RuntimeError("No suitable diameter found among standard sizes.")
            fittings = self.data.get("fittings", []) or []

            # The smallest standard size whose whole pressure drop (pipe friction,
            # fittings and elevation) fits in the available drop. Sizing used to
            # test the pipe friction alone and then add the fittings without
            # checking again, so the size it called optimal could exceed the
            # available drop.
            # It must also keep the velocity at or below the recommended
            # maximum: a generous available drop used to give the smallest pipe
            # that met it, at any velocity.
            D_final = None
            available_dp_met = False
            for D_test in all_standard_diameters:
                trial_pipe = Pipe(
                    name=pipe.name,
                    length=pipe.length,
                    material=pipe.material,
                    nominal_diameter=D_test,
                )
                # Pipe keeps a `fittings` keyword in its params; the loss
                # calculation reads the attribute.
                trial_pipe.fittings = fittings
                self._sizing_trial = True
                try:
                    trial_calc = self._pipe_calculation(trial_pipe, flow_rate)
                finally:
                    self._sizing_trial = False
                trial_dp_pa = _pressure_to_Pa(trial_calc.get("pressure_drop"))
                if trial_dp_pa is None or trial_dp_pa > available_dp_pa:
                    continue
                available_dp_met = True
                trial_v = _to_value(trial_calc.get("velocity"))
                if trial_v is not None and trial_v > v_max:
                    continue
                D_final, final_pipe_object, final_calc = D_test, trial_pipe, trial_calc
                self._warn_fitting_fallbacks(final_calc)
                break

            if D_final is None:
                # Nothing fits: the largest size, reported as not meeting the drop.
                D_final = all_standard_diameters[-1]
                final_pipe_object = Pipe(
                    name=pipe.name,
                    length=pipe.length,
                    material=pipe.material,
                    nominal_diameter=D_final,
                )
                final_pipe_object.fittings = fittings
                final_calc = self._pipe_calculation(final_pipe_object, flow_rate)
            total_dp_pa = _pressure_to_Pa(final_calc.get("pressure_drop"))
            v_final = _to_value(final_calc.get("velocity"))

            if available_dp_met:
                print(f"✅ Found optimal diameter for available pressure drop.")
            else:
                print(f"⚠️ No standard size meets the available pressure drop; using the largest.")
            print(f"   Selected Diameter: {D_final.to('in')} ({final_pipe_object.internal_diameter.to('m').value:.4f} m internal)")
            print(f"   Calculated Pressure Drop: {total_dp_pa:.2f} Pa (allowed: {available_dp_pa:.2f} Pa)")

            # Why the velocity may still be outside the recommended range.
            bores_m = [
                (get_internal_diameter(d) or d).to("m").value for d in all_standard_diameters
            ]
            velocities = [q_val / (math.pi * b * b / 4.0) for b in bores_m]
            idx = all_standard_diameters.index(D_final)
            if v_final is not None and v_final < v_min and (
                not available_dp_met or (idx > 0 and velocities[idx - 1] <= v_max)
            ):
                range_note = (
                    "The available pressure drop governs: a smaller size, in the "
                    "velocity range, exceeds it."
                )
            else:
                _, range_note = self._velocity_range_index(velocities, idx, v_min, v_max)

        else:
            # Velocity-based sizing: aim at the middle of the recommended range,
            # round the bore up to a standard size, and keep the velocity in
            # the range (see `_velocity_range_index`).
            v_start = 0.5 * (v_min + v_max)
            D_initial = math.sqrt(max(1e-20, 4.0 * q_val / (math.pi * v_start)))
            all_standard_diameters = list_available_pipe_diameters()
            bores_m = [
                (get_internal_diameter(d) or d).to("m").value for d in all_standard_diameters
            ]
            velocities = [q_val / (math.pi * b * b / 4.0) for b in bores_m]
            start = next(
                (i for i, b in enumerate(bores_m) if b >= D_initial), len(bores_m) - 1
            )
            idx, range_note = self._velocity_range_index(velocities, start, v_min, v_max)
            D_final = all_standard_diameters[idx]

            final_pipe_object = Pipe(
                name=pipe.name,
                length=pipe.length,
                material=pipe.material,
                nominal_diameter=D_final,
                fittings=self.data.get("fittings", []) or []
            )
            final_calc = self._pipe_calculation(final_pipe_object, flow_rate)

            total_dp_pa = _pressure_to_Pa(final_calc.get("pressure_drop"))
            v_final = _to_value(final_calc.get("velocity"))

            print(f"✅ Found optimal diameter based on recommended velocity.")
            print(f"   Selected Diameter: {D_final.to('in')} ")
            print(f"   Calculated Pressure Drop: {total_dp_pa:.2f} Pa")

        # Final computations and return value (no change from previous correct version)
        total_dp_pa = total_dp_pa or 0.0
        # The density the pressure drop was calculated with, as in run().
        dens_obj = self._get_density()
        rho_val = float(getattr(dens_obj, "value", dens_obj) or 1000.0)
        total_head_m = total_dp_pa / (rho_val * G) if rho_val else float("inf")
        shaft_power_kw = (total_dp_pa * q_val) / (1000.0 * pump_eff) if q_val and pump_eff else 0.0
        v_final = v_final or _to_value(final_calc.get("velocity"))
        
        if v_final is not None and not (v_min <= v_final <= v_max):
            print(
                f"⚠️ Warning: Final velocity {v_final:.2f} m/s outside recommended "
                f"range ({v_min:.2f}-{v_max:.2f} m/s) for {getattr(fluid, 'name', 'fluid')}."
            )
            if range_note:
                print(f"   {range_note}")
        self.selected_diameter = D_final
        # The calculation used the internal diameter of the selected size; the
        # nominal size was reported in its place.
        internal_final = final_pipe_object.internal_diameter or D_final
        results_out = {
            "network_name": pipe.name,
            "mode": "single_pipe",
            "summary": {
                "flow_m3s": q_val,
                "total_pressure_drop_Pa": total_dp_pa,
                "total_head_m": total_head_m,
                "pump_shaft_power_kW": shaft_power_kw,
                "velocity": v_final,
                "reynolds": final_calc.get("reynolds"),
                "friction_factor": final_calc.get("friction_factor"),
                "calculated_diameter_m": internal_final.to("m").value,
                "nominal_diameter": D_final,
                "available_dp_met": available_dp_met,
            },
            "components": [
                {
                    "type": "pipe",
                    "name": pipe.name,
                    "length": pipe.length,
                    "diameter": internal_final,
                    "nominal_diameter": D_final,
                    "velocity": v_final,
                    "reynolds": final_calc.get("reynolds"),
                    "friction_factor": final_calc.get("friction_factor"),
                    "major_dp": final_calc.get("major_dp"),
                    "minor_dp": final_calc.get("minor_dp"),
                    "elevation_dp": final_calc.get("elevation_dp"),
                    "fitting_losses": final_calc.get("fitting_losses", []),
                    "pressure_drop": final_calc.get("pressure_drop"),
                }
            ],
        }
        return PipelineResults(results_out)

    
    def _design_flows(
        self,
        block: Any,
        q_m3s: float,
        net_name: Optional[str] = None,
        flows: Optional[Dict[int, float]] = None,
    ) -> Dict[int, float]:
        """
        The flow (m3/s) each pipe of a network carries, keyed by id(pipe), for
        sizing pipes that have no diameter yet.

        Series elements carry the flow that enters them. A parallel block
        splits its flow by `flow_split` when one is given for it, as
        `_balance_parallel_flows` does, and evenly otherwise: the balanced
        split needs the diameters being sized. The solver balances the split
        on the sized pipes afterwards.
        """
        if flows is None:
            flows = {}
        if isinstance(block, Pipe):
            flows[id(block)] = q_m3s
        elif isinstance(block, PipelineNetwork):
            if block.connection_type == "parallel":
                self._design_flows(block.elements, q_m3s, block.name, flows)
            else:
                for element in block.elements:
                    self._design_flows(element, q_m3s, None, flows)
        elif isinstance(block, list):
            parallel = (net_name is not None) or (
                bool(block) and all(isinstance(b, list) for b in block)
            )
            if not parallel:
                for element in block:
                    self._design_flows(element, q_m3s, None, flows)
                return flows
            n = len(block)
            if n == 0:
                return flows
            shares = [1.0] * n
            split_cfg = (self.data.get("flow_split") or {}).get(net_name) if net_name else None
            if split_cfg and len(split_cfg) == n:
                shares = [float(x) for x in split_cfg]
            total = sum(shares) or 1.0
            for branch, share in zip(block, shares):
                self._design_flows(branch, q_m3s * share / total, None, flows)
        return flows

    def _solve_for_diameter_network(
        self, network, design_flows=None, pipes_to_size=None, verbose=True, **kwargs
    ):
        """
        Iteratively sizes each pipe in a network using the same standard diameter
        selection logic as `_solve_for_diameter`, ensuring consistency between
        single-pipe and network sizing.

        Only pipes without a diameter are sized; a pipe with a nominal or
        internal diameter keeps it. Each pipe is sized for the flow it carries
        in the network (see `_design_flows`); every pipe used to be sized for
        the 0.001 m3/s placeholder `Pipe.flow_rate`, whatever the network flow.

        Args:
            design_flows: flow (m3/s) per id(pipe), in place of `_design_flows`
                (a graph network passes its edge flows).
            pipes_to_size: the pipes to size, in place of those without a
                diameter (a graph network resizes the same pipes on each pass).
            verbose: print the candidates and warnings.
        """
        import math
        from ..pipelines.standards import get_recommended_velocity, list_available_pipe_diameters
        G = 9.80665
    
        fluid = kwargs.get("fluid") or self.data.get("fluid")
        if not fluid:
            raise ValueError("Fluid must be provided for network diameter sizing.")
    
        available_dp = kwargs.get("available_dp") or self.data.get("available_dp")
        pump_eff = kwargs.get("pump_efficiency", self.data.get("pump_efficiency", 0.75))
    
        all_results = []
    
        pipes = network.get_all_pipes() if hasattr(network, "get_all_pipes") else \
            [p for branch in self._normalize_branches(network) for p in branch if isinstance(p, Pipe)]

        q_total = float(self._infer_flowrate().to("m3/s").value)
        if design_flows is None:
            design_flows = self._design_flows(network, q_total)

        for pipe in pipes:
            if pipes_to_size is not None:
                if not any(pipe is p for p in pipes_to_size):
                    continue
            elif self._pipe_bore(pipe) is not None:
                # A size the user gave is kept; it used to be replaced.
                continue
            q_val = design_flows.get(id(pipe), q_total)
            if q_val <= 0:
                continue
            flow_rate = VolumetricFlowRate(q_val, "m3/s")
    
            # Recommended velocity range
            vel_range = get_recommended_velocity(getattr(fluid, "name", "").strip().lower().replace(" ", "_"))
            if vel_range is None:
                v_min, v_max = 0.5, 100.0
            elif isinstance(vel_range, tuple):
                v_min, v_max = vel_range
            else:
                v_min = v_max = float(vel_range)
    
            # Initial diameter guess
            v_start = 0.5 * (v_min + v_max)
            D_initial = math.sqrt(max(1e-20, 4.0 * q_val / (math.pi * v_start)))
    
            # Standard sizes are nominal; the hydraulics need the internal diameter
            # for that nominal size and schedule.
            schedule = getattr(pipe, "schedule", "STD") or "STD"

            def _internal(nominal):
                return get_internal_diameter(nominal, schedule) or nominal

            std_diams = list_available_pipe_diameters()
            bores_m = [_internal(d).to("m").value for d in std_diams]
            velocities = [q_val / (math.pi * b * b / 4.0) for b in bores_m]
            # The smallest bore at or above the one for the middle of the range,
            # with the sizes either side of it.
            start = next(
                (i for i, b in enumerate(bores_m) if b >= D_initial), len(std_diams) - 1
            )
            D_indices = [i for i in (start - 1, start, start + 1) if 0 <= i < len(std_diams)]
            if bores_m[start] < D_initial:
                D_indices = [start]

            results_list = []
            for idx in D_indices:
                D_test = std_diams[idx]
                id_test = _internal(D_test)
                pipe.internal_diameter = id_test
                # The trial size goes with the trial bore: the Crane and 3-K
                # fitting methods read the nominal size.
                pipe.nominal_diameter = D_test
                self._sizing_trial = True
                try:
                    calc = self._pipe_calculation(pipe, flow_rate)
                finally:
                    self._sizing_trial = False
                results_list.append({
                    "index": idx,
                    "nominal_diameter": D_test,
                    "diameter": id_test,
                    "diameter_m": id_test.to("m").value,
                    "calc": calc,
                    "pressure_drop_Pa": calc["pressure_drop"].to("Pa").value if hasattr(calc["pressure_drop"], "to") else calc["pressure_drop"],
                    "velocity_m_s": calc["velocity"].to("m/s").value if hasattr(calc["velocity"], "to") else calc["velocity"],
                })
    
            # Selection logic
            range_note = None
            if available_dp:
                available_dp_pa = available_dp.to("Pa").value if hasattr(available_dp, "to") else float(available_dp)
                # Within the drop and at or below the maximum velocity.
                feasible = [
                    r for r in results_list
                    if r["pressure_drop_Pa"] <= available_dp_pa and r["velocity_m_s"] <= v_max
                ]
                if feasible:
                    best_result = min(feasible, key=lambda r: r["diameter_m"])
                else:
                    best_result = min(results_list, key=lambda r: (abs(r["pressure_drop_Pa"] - available_dp_pa), -r["diameter_m"]))
                idx = best_result["index"]
                if best_result["velocity_m_s"] < v_min and (
                    not feasible or (idx > 0 and velocities[idx - 1] <= v_max)
                ):
                    range_note = (
                        "The available pressure drop governs: a smaller size, in "
                        "the velocity range, exceeds it."
                    )
                else:
                    _, range_note = self._velocity_range_index(velocities, idx, v_min, v_max)
            else:
                if verbose:
                    print(f"🔍 Pipe {pipe.name}: No available DP provided. Showing candidates:")
                    for r in results_list:
                        print(f"  {r['nominal_diameter'].to('in')} -> {r['velocity_m_s']:.2f} m/s, {r['pressure_drop_Pa']:.2f} Pa")
                # The size at the middle of the range, kept in the range (see
                # `_velocity_range_index`). The middle entry of the list was
                # used, which is the next larger size when the list starts at
                # the smallest size.
                idx, range_note = self._velocity_range_index(velocities, start, v_min, v_max)
                best_result = next(r for r in results_list if r["index"] == idx)
    
            pipe.nominal_diameter = best_result["nominal_diameter"]
            pipe.internal_diameter = best_result["diameter"]
            final_calc = best_result["calc"]
            self._warn_fitting_fallbacks(final_calc)
            total_dp_pa = best_result["pressure_drop_Pa"]
    
            # Compute head and power
            # The density the pressure drop was calculated with, as in run().
            dens_obj = self._get_density()
            rho_val = float(dens_obj.to("kg/m3").value if hasattr(dens_obj, "to") else dens_obj)
            total_head_m = total_dp_pa / (rho_val * G)
            shaft_power_kw = (total_dp_pa * q_val) / (1000.0 * pump_eff)
    
            # Warning if velocity out of range
            v_final = best_result["velocity_m_s"]
            if verbose and not (v_min <= v_final <= v_max):
                print(f"⚠️ Warning: Pipe '{pipe.name}' velocity {v_final:.2f} m/s outside recommended range {v_min}-{v_max} m/s")
                if range_note:
                    print(f"   {range_note}")
    
            all_results.append({
                "network_name": pipe.name,
                "mode": "network_pipe",
                "summary": {
                    "flow_m3s": q_val,
                    "total_pressure_drop_Pa": total_dp_pa,
                    "total_head_m": total_head_m,
                    "pump_shaft_power_kW": shaft_power_kw,
                    "velocity": v_final,
                    "reynolds": final_calc.get("reynolds"),
                    "friction_factor": final_calc.get("friction_factor"),
                    "calculated_diameter_m": best_result["diameter"].to("m").value,
                    "nominal_diameter": best_result["nominal_diameter"],
                },
                "components": [{
                    "type": "pipe",
                    "name": pipe.name,
                    "length": pipe.length,
                    "diameter": best_result["diameter"],
                    "nominal_diameter": best_result["nominal_diameter"],
                    "velocity": v_final,
                    "reynolds": final_calc.get("reynolds"),
                    "friction_factor": final_calc.get("friction_factor"),
                    "major_dp": final_calc.get("major_dp"),
                    "minor_dp": final_calc.get("minor_dp"),
                    "elevation_dp": final_calc.get("elevation_dp"),
                    "fitting_losses": final_calc.get("fitting_losses", []),
                    "total_dp": final_calc.get("pressure_drop"),
                }],
            })
    
        return PipelineResults({"all_simulation_results": all_results})

