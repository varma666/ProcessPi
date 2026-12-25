"""
Fit/run interface for the hydraulics of a packed column, the same pattern as
DistillationEngine:

    model = PackedColumnEngine(name="T-201")
    model.fit(gas_mass_flow=MassFlowRate(2.0, "kg/s"), liquid_mass_flow=MassFlowRate(12.0, "kg/s"),
              gas_density=Density(1.19, "kg/m3"), liquid_density=Density(1000, "kg/m3"),
              liquid_viscosity=Viscosity(1.0, "cP"),
              packing="Pall rings, metal, 50 mm", flood_fraction=0.7)
    results = model.run()
    print(results.summary())

It sizes or rates one packed bed: pressure drop by Robbins, flood pressure
drop by Kister and Gill, flood point and percent of flood. The correlations
and their source (Perry 8th ed., Section 14) are in `packing.py`.

The loads can also be taken from one section of a designed distillation
column, `fit(column=model, section="top", ...)`, to see the same service in
packing.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Dict, List, Optional

from processpi.units import Area, Density, Diameter, Length, MassFlowRate, Pressure, Velocity, Viscosity

from . import packing as correlations
from .column import DistillationColumn
from .engine import DistillationEngine


@dataclass
class PackedColumnResults:
    """
    Results of PackedColumnEngine.run(); `data` holds every value, `summary()` formats them.

    Keys: `name`, `packing`, `packing_kind`, `packing_source`,
    `packing_factor` and `dry_packing_factor` (1/m), `gas_mass_flow`,
    `liquid_mass_flow`, `gas_density`, `liquid_density`, `liquid_viscosity`,
    `pressure` (None when not given), `sized_by`, `diameter`, `area`,
    `gas_velocity` (superficial), `f_factor` (m/s (kg/m3)^0.5),
    `gas_mass_velocity` and `liquid_mass_velocity` (kg/(s m2)),
    `flow_parameter`, `gas_loading_factor` and `liquid_loading_factor`
    (Robbins, lb/(h ft2)), `dry_pressure_drop`, `liquid_pressure_drop`,
    `pressure_drop` and `flood_pressure_drop` (Pa per m of packing),
    `pressure_drop_in_h2o_per_ft`, `pressure_drop_fraction` (pressure drop
    over flood pressure drop), `flood_velocity`, `flood_fraction` (gas
    velocity over flood velocity), `moc_velocity`, `flooded`, `bed_height`
    and `bed_pressure_drop` (when a height is given), `assumptions`,
    `warnings`.
    """

    data: Dict[str, Any]

    def __getitem__(self, key: str) -> Any:
        return self.data[key]

    def get(self, key: str, default: Any = None) -> Any:
        return self.data.get(key, default)

    def summary(self) -> str:
        d = self.data
        lines: List[str] = []

        def section(title: str) -> None:
            lines.append("")
            lines.append(title)
            lines.append("-" * len(title))

        def gradient(pa_per_m: float) -> str:
            return (f"{pa_per_m:.1f} Pa/m ({pa_per_m / 100.0:.3f} mbar/m, "
                    f"{pa_per_m / correlations.IN_H2O_PER_FT_PA_M:.3f} in H2O/ft)")

        title = f"PACKED COLUMN HYDRAULICS: {d.get('name', '')}"
        lines.append("=" * len(title))
        lines.append(title)
        lines.append("=" * len(title))
        lines.append(f"Packing             : {d['packing']} ({d['packing_kind']}; {d['packing_source']})")
        lines.append(f"Packing factors     : F_p {d['packing_factor']:g} 1/m, dry F_pd {d['dry_packing_factor']:g} 1/m")
        lines.append(f"Gas                 : {d['gas_mass_flow'].value:.4f} kg/s, {d['gas_density'].value:.4f} kg/m3")
        lines.append(f"Liquid              : {d['liquid_mass_flow'].value:.4f} kg/s, {d['liquid_density'].value:.2f} kg/m3, "
                     f"{d['liquid_viscosity'].value * 1000.0:.4f} mPa.s")
        if d.get("pressure") is not None:
            lines.append(f"Pressure            : {d['pressure'].to('bar').original_value:.4f} bar")
        lines.append(f"Flow parameter      : {d['flow_parameter']:.4f}")

        section("Column")
        lines.append(f"Diameter            : {d['diameter'].value:.3f} m ({d['sized_by']})")
        lines.append(f"Cross section       : {d['area'].value:.4f} m2")
        lines.append(f"Gas velocity        : {d['gas_velocity'].value:.3f} m/s (F-factor {d['f_factor']:.3f} m/s (kg/m3)^0.5)")
        lines.append(f"Mass velocities     : gas {d['gas_mass_velocity']:.3f}, liquid {d['liquid_mass_velocity']:.3f} kg/(s m2)")

        section("Pressure drop (Robbins)")
        lines.append(f"Dry term            : {gradient(d['dry_pressure_drop'])}")
        lines.append(f"Liquid term         : {gradient(d['liquid_pressure_drop'])}")
        lines.append(f"Total               : {gradient(d['pressure_drop'])}")
        if d.get("bed_height") is not None:
            lines.append(f"Bed pressure drop   : {d['bed_pressure_drop'].to('kPa').original_value:.3f} kPa "
                         f"over {d['bed_height'].value:g} m of packing")

        section("Flooding (Kister and Gill flood pressure drop)")
        lines.append(f"Flood pressure drop : {gradient(d['flood_pressure_drop'])}")
        tag = " (FLOODS)" if d["flooded"] else ""
        lines.append(f"Pressure drop       : {d['pressure_drop_fraction'] * 100.0:.1f} % of the flood pressure drop{tag}")
        if d.get("flood_velocity") is not None:
            lines.append(f"Flood velocity      : {d['flood_velocity'].value:.3f} m/s at the design liquid-to-gas ratio")
            lines.append(f"Gas velocity        : {d['flood_fraction'] * 100.0:.1f} % of flood")
            lines.append(f"Max. operational    : {d['moc_velocity'].value:.3f} m/s (95 % of flood)")
        else:
            lines.append("Flood velocity      : not defined (no liquid)")

        if d.get("assumptions"):
            section("Assumptions")
            lines.extend(f"- {a}" for a in d["assumptions"])
        if d.get("warnings"):
            section("Warnings")
            lines.extend(f"- {w}" for w in d["warnings"])
        return "\n".join(lines)


class PackedColumnEngine:
    """
    Packed column hydraulics engine.

    Usage:
        1. Instantiate the engine: `model = PackedColumnEngine()`
        2. Configure inputs with `.fit()`
        3. Run: `results = model.run()`
        4. Access results: `results.summary()`, `results["diameter"]`

    `fit()` inputs (unit objects, or plain numbers in SI):

    Loads, either
        gas_mass_flow, liquid_mass_flow: MassFlowRate or kg/s;
        gas_density, liquid_density: Density or kg/m3;
        liquid_viscosity: dynamic Viscosity or Pa s;
        pressure: Pressure or Pa, optional (read as atmospheric or below when left out);
    or
        column: a DistillationEngine that has run, or a designed DistillationColumn (with `components`);
        section: "top" or "bottom".

    Packing, either
        packing: a name from `list_packings()`, e.g. "Pall rings, metal, 50 mm";
    or
        packing_factor, dry_packing_factor: F_p and F_pd in 1/m (1/ft x 3.2808).

    Exactly one of
        diameter: Diameter, Length or m, to rate an existing column;
        flood_fraction: gas velocity over flood velocity, above 0 and not above 1;
        pressure_drop: Pa per m of packing.

    Optional
        bed_height: Length or m, for the pressure drop over the bed.
    """

    INPUTS = (
        "column", "section", "gas_mass_flow", "liquid_mass_flow", "gas_density", "liquid_density",
        "liquid_viscosity", "pressure", "packing", "packing_factor", "dry_packing_factor",
        "diameter", "flood_fraction", "pressure_drop", "bed_height",
    )
    LOADS = ("gas_mass_flow", "liquid_mass_flow", "gas_density", "liquid_density", "liquid_viscosity")

    def __init__(self, name: Optional[str] = None, **kwargs: Any) -> None:
        self.name = name or "PackedColumn"
        self.data: Dict[str, Any] = {}
        self._results: Optional[PackedColumnResults] = None
        if kwargs:
            self.fit(**kwargs)

    # ------------------------------------------------------------------
    def fit(self, **inputs: Any) -> "PackedColumnEngine":
        """
        Store the inputs for the next run().

        Raises:
            TypeError: for an input name that does not exist.
            ValueError: if the loads, the packing or the sizing basis are missing or given twice.
        """
        if "name" in inputs:
            self.name = inputs.pop("name")
        unknown = sorted(set(inputs) - set(self.INPUTS))
        if unknown:
            raise TypeError(f"fit() got unexpected input(s) {unknown}; the inputs are {list(self.INPUTS)}.")
        given = {k: v for k, v in inputs.items() if v is not None}

        if "column" in given:
            clash = [k for k in self.LOADS if k in given]
            if clash:
                raise ValueError(f"Give either column or the loads, not both (got column and {clash}).")
            if str(given.get("section", "")).lower() not in {"top", "bottom"}:
                raise ValueError("With column, give section='top' or section='bottom'.")
        else:
            missing = [k for k in self.LOADS if k not in given]
            if missing:
                raise ValueError(f"fit() needs {missing} (or a column and a section).")
            if "section" in given:
                raise ValueError("section is only used together with column.")

        if "packing" in given:
            if "packing_factor" in given or "dry_packing_factor" in given:
                raise ValueError("Give either packing or packing_factor and dry_packing_factor, not both.")
            correlations.find_packing(given["packing"])
        elif not ("packing_factor" in given and "dry_packing_factor" in given):
            raise ValueError("fit() needs packing, or both packing_factor and dry_packing_factor (1/m).")

        basis = [k for k in ("diameter", "flood_fraction", "pressure_drop") if k in given]
        if len(basis) != 1:
            raise ValueError("Give exactly one of diameter, flood_fraction and pressure_drop.")

        self.data = given
        self._results = None
        return self

    # ------------------------------------------------------------------
    @staticmethod
    def _si(value: Any, name: str) -> float:
        """A unit object's stored SI value, or a plain number taken as SI."""
        if isinstance(value, Viscosity) and value.viscosity_type != "dynamic":
            raise ValueError(f"{name} must be a dynamic viscosity (Pa s, cP), not a kinematic one.")
        if hasattr(value, "to") and hasattr(value, "value"):
            return float(value.value)
        return float(value)

    @staticmethod
    def _column_loads(column: Any, section: str) -> Dict[str, Any]:
        """
        Mass flows and properties of one section of a designed distillation
        column, the way the column itself evaluates them for its diameter:
        the top section at the top-tray loads (vapour and reflux of the
        distillate composition), the bottom section at the reboiler loads
        (bottoms liquid and the vapour in equilibrium with it).
        """
        if isinstance(column, DistillationEngine):
            if column.column is None:
                raise ValueError("Run the DistillationEngine before passing it as column.")
            column = column.column
        if not isinstance(column, DistillationColumn):
            raise TypeError(f"column must be a DistillationEngine or a DistillationColumn, got {type(column).__name__}.")
        d = column.results().data
        if "hydraulics" not in d:
            raise ValueError(
                f"{column.name} was designed from relative volatilities: it has no densities or mass flows. "
                "Give the column `components`, or give the loads directly."
            )
        vle = column._get_vle()
        p = d["pressure"].value
        flows = d["internal_flows"]
        if section == "top":
            x_liq = y_vap = d["distillate"]["x"]
            l_mol, v_mol = flows["L_rectifying"].value, flows["V_rectifying"].value
            t_liq = d["temperatures"]["condenser"].value
        else:
            x_liq = d["bottoms"]["x"]
            _, y_vap = vle.equilibrium_vapor(x_liq, p)
            l_mol, v_mol = flows["L_stripping"].value, flows["V_stripping"].value
            t_liq = d["temperatures"]["reboiler"].value
        return {
            "gas_mass_flow": v_mol * vle.mixture_mw(y_vap) / 1000.0,
            "liquid_mass_flow": l_mol * vle.mixture_mw(x_liq) / 1000.0,
            "gas_density": d["hydraulics"][section]["vapor_density"].value,
            "liquid_density": d["hydraulics"][section]["liquid_density"].value,
            "liquid_viscosity": vle.mixture_liquid_viscosity(x_liq, t_liq),
            "pressure": p,
            "column_name": column.name,
        }

    def run(self) -> PackedColumnResults:
        """Size or rate the bed from the fitted inputs and return the results."""
        if not self.data:
            raise RuntimeError("Configure the model first using model.fit(...).")
        s = self.data
        assumptions: List[str] = [
            "Pressure drop by Robbins (Perry 8th ed., eqs. 14-145 to 14-151); flood pressure drop by Kister and Gill (eq. 14-142).",
            "Flood point: the gas rate at which the Robbins pressure drop reaches the flood pressure drop, "
            "at the design liquid-to-gas ratio.",
        ]

        if "column" in s:
            section = str(s["section"]).lower()
            loads = self._column_loads(s["column"], section)
            assumptions.append(
                f"Loads and properties of the {section} section of {loads.pop('column_name')}, "
                "as its own diameter calculation takes them; liquid viscosity of that section's liquid."
            )
            if "pressure" in s:
                loads["pressure"] = self._si(s["pressure"], "pressure")
        else:
            loads = {k: self._si(s[k], k) for k in self.LOADS}
            loads["pressure"] = self._si(s["pressure"], "pressure") if "pressure" in s else None

        if "packing" in s:
            row = correlations.find_packing(s["packing"])
            packing_name, kind, source = row.key, row.kind, row.source
            fp, fpd = row.packing_factor, row.dry_packing_factor
        else:
            packing_name, kind, source = "user-given packing factors", "not stated", "given"
            fp, fpd = float(s["packing_factor"]), float(s["dry_packing_factor"])

        pressure = loads["pressure"]
        if pressure is None:
            assumptions.append("No pressure given: read as atmospheric or below (gas loading factor by eq. 14-148).")
        elif pressure > correlations.ATMOSPHERE_PA:
            assumptions.append("Pressure above one atmosphere: gas loading factor by eq. (14-150).")
        else:
            assumptions.append("Pressure at or below one atmosphere: gas loading factor by eq. (14-148).")

        basis = {k: (self._si(s[k], k) if k in s else None) for k in ("diameter", "flood_fraction", "pressure_drop")}
        try:
            h = correlations.packed_bed_hydraulics(
                loads["gas_mass_flow"], loads["liquid_mass_flow"], loads["gas_density"], loads["liquid_density"],
                loads["liquid_viscosity"], fp, fpd, pressure=pressure, **basis,
            )
        except ValueError as error:
            raise ValueError(f"{self.name}: {error}") from error

        if basis["diameter"] is not None:
            sized_by = "given"
        elif basis["flood_fraction"] is not None:
            sized_by = f"sized for {basis['flood_fraction'] * 100.0:g} % of flood"
        else:
            sized_by = f"sized for {basis['pressure_drop']:g} Pa/m"

        data: Dict[str, Any] = {
            "name": self.name,
            "packing": packing_name,
            "packing_kind": kind,
            "packing_source": source,
            "packing_factor": fp,
            "dry_packing_factor": fpd,
            "gas_mass_flow": MassFlowRate(loads["gas_mass_flow"], "kg/s"),
            "liquid_mass_flow": MassFlowRate(loads["liquid_mass_flow"], "kg/s"),
            "gas_density": Density(loads["gas_density"], "kg/m3"),
            "liquid_density": Density(loads["liquid_density"], "kg/m3"),
            "liquid_viscosity": Viscosity(loads["liquid_viscosity"], "Pa·s"),
            "pressure": Pressure(pressure, "Pa") if pressure is not None else None,
            "sized_by": sized_by,
            "diameter": Diameter(h["diameter"], "m"),
            "area": Area(h["area"], "m2"),
            "gas_velocity": Velocity(h["gas_velocity"], "m/s"),
            "f_factor": h["f_factor"],
            "gas_mass_velocity": h["gas_mass_velocity"],
            "liquid_mass_velocity": h["liquid_mass_velocity"],
            "flow_parameter": h["flow_parameter"],
            "gas_loading_factor": h["gas_loading_factor"],
            "liquid_loading_factor": h["liquid_loading_factor"],
            "dry_pressure_drop": h["dry_pressure_drop"],
            "liquid_pressure_drop": h["liquid_pressure_drop"],
            "pressure_drop": h["pressure_drop"],
            "pressure_drop_in_h2o_per_ft": h["pressure_drop_in_h2o_per_ft"],
            "flood_pressure_drop": h["flood_pressure_drop"],
            "pressure_drop_fraction": h["pressure_drop_fraction"],
            "flood_velocity": Velocity(h["flood_velocity"], "m/s") if h["flood_velocity"] is not None else None,
            "flood_fraction": h["flood_fraction"],
            "moc_velocity": Velocity(h["moc_velocity"], "m/s") if h["moc_velocity"] is not None else None,
            "flooded": h["flooded"],
            "assumptions": assumptions,
            "warnings": list(h["warnings"]),
        }
        if "bed_height" in s:
            height = self._si(s["bed_height"], "bed_height")
            if height <= 0:
                raise ValueError(f"{self.name}: bed_height must be positive.")
            data["bed_height"] = Length(height, "m")
            data["bed_pressure_drop"] = Pressure(h["pressure_drop"] * height, "Pa")

        self._results = PackedColumnResults(data)
        return self._results

    def summary(self) -> Optional[str]:
        if self._results is None:
            return None
        return self._results.summary()

    def results(self) -> PackedColumnResults:
        if self._results is None:
            raise RuntimeError("Run the model first using model.run().")
        return self._results
