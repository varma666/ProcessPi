"""
Fit/run interface for the shortcut design of a gas absorber or a stripper,
the same pattern as PipelineEngine, HeatExchangerEngine and DistillationEngine:

    model = AbsorptionEngine()
    model.fit(operation="absorber", m=1.2, gas=MolarFlowRate(100, "kmol/h"),
              y_in=0.02, recovery=0.99, rate_factor=1.5)
    results = model.run()
    print(results.summary())

The column is countercurrent: the liquid enters at the top and the gas at the
bottom. The solute is dilute, the equilibrium line is y = m x and the Kremser
equation of kremser.py gives the theoretical stages, or the recovery of a
given number of stages; Colburn's equation gives the overall transfer units
of a packed column.

The equilibrium slope m is an input. The package's ideal VLE is Raoult's law,
which is wrong for a gas dissolving in a solvent (a gas above its critical
temperature has no vapour pressure at all), so no K value is taken from it.
"""

from __future__ import annotations

import math
from typing import Any, Dict, List, Optional

from processpi.units import Length, MolarFlowRate

from . import kremser
from .results import AbsorptionResults

OPERATIONS = ("absorber", "stripper")
BASES = ("mole_fraction", "mole_ratio")
# The factor at the two ends of the tower may differ by this much before a warning is given.
FACTOR_SPREAD_WARNING = 0.05

_SEPARATION_SPECS = ("recovery", "y_out", "x_out", "stages", "transfer_units", "packed_height")
_RATE_SPECS = ("absorption_factor", "stripping_factor", "rate_factor")


def _si(value: Any, name: str, unit_class: type, si_unit: str) -> float:
    """The stored SI value of a `unit_class` object, or a plain number taken as SI."""
    if isinstance(value, unit_class):
        return float(value.value)
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise TypeError(f"{name} must be a {unit_class.__name__} or a number in {si_unit}, got {type(value).__name__}.")
    return float(value)


class AbsorptionEngine:
    """
    Shortcut design engine for a countercurrent gas absorber or stripper.

    Usage:
        1. Instantiate the engine: `model = AbsorptionEngine()`
        2. Configure inputs with `.fit()`: `model.fit(operation="absorber", m=..., gas=..., y_in=..., ...)`
        3. Run the design: `results = model.run()`
        4. Access results: `results.summary()`, `results["stages"]`

    `fit()` takes:
        operation: "absorber" (default) or "stripper".
        m: slope of the equilibrium line y = m x (mole fractions).
        gas, liquid: entering molar flows (MolarFlowRate, or mol/s).
        y_in, x_in: solute mole fraction in the entering gas and liquid.
            The entering solvent of an absorber and the entering gas of a
            stripper default to solute-free.
        one separation spec:
            recovery: fraction of the solute in the entering gas (absorber) or
                liquid (stripper) that is transferred;
            y_out (absorber) or x_out (stripper): the outlet mole fraction;
            stages: theoretical stages of an existing column;
            transfer_units: N_OG (absorber) or N_OL (stripper) of a packed column;
            packed_height with htu: N_T = packed_height / htu.
        one rate spec:
            gas and liquid both; or
            absorption_factor A = L / (m G), or stripping_factor S = m G / L; or
            rate_factor: the solvent rate (absorber) or stripping gas rate
                (stripper) as a multiple of the minimum, with recovery, y_out
                or x_out.
        basis: "mole_fraction" (default) or "mole_ratio".
        tray_efficiency: overall efficiency, for the actual trays.
        htu: height of an overall transfer unit, H_OG or H_OL (Length, or m),
            for the packed height.
    """

    def __init__(self, name: Optional[str] = None, **kwargs: Any) -> None:
        self.name = name or "Absorber"
        self._named = name is not None
        self.data: Dict[str, Any] = {}
        self._results: Optional[AbsorptionResults] = None
        if kwargs:
            self.fit(**kwargs)

    # ------------------------------------------------------------------
    # fit
    # ------------------------------------------------------------------
    def fit(self, m: float, operation: str = "absorber", gas: Any = None, liquid: Any = None,
            y_in: Optional[float] = None, x_in: Optional[float] = None,
            basis: str = "mole_fraction", **specs: Any) -> "AbsorptionEngine":
        """
        Store the inputs for the next run().

        Raises:
            TypeError: if a flow is not a MolarFlowRate or a number, or a height
                is not a Length or a number.
            ValueError: if the operation or basis is unknown, a composition is
                outside [0, 1), or the separation and rate specs are missing,
                given twice or do not fit the operation.
        """
        if operation not in OPERATIONS:
            raise ValueError(f"operation must be one of {OPERATIONS}, got {operation!r}.")
        if basis not in BASES:
            raise ValueError(f"basis must be one of {BASES}, got {basis!r}.")
        if "name" in specs:
            self.name, self._named = specs.pop("name"), True
        elif not self._named:
            self.name = "Absorber" if operation == "absorber" else "Stripper"
        allowed = _SEPARATION_SPECS + _RATE_SPECS + ("htu", "tray_efficiency")
        unknown = [key for key in specs if key not in allowed]
        if unknown:
            raise ValueError(f"Unknown input(s) {unknown}; fit() takes {list(allowed)}.")
        specs = {key: value for key, value in specs.items() if value is not None}
        absorber = operation == "absorber"

        m = float(m)
        if not (m > 0 and math.isfinite(m)):
            raise ValueError(f"The equilibrium slope m must be positive, got {m}.")

        # Compositions: the stream being treated must say what it carries.
        if absorber:
            if y_in is None:
                raise ValueError("An absorber needs y_in, the solute mole fraction in the entering gas.")
            x_in = 0.0 if x_in is None else x_in
        else:
            if x_in is None:
                raise ValueError("A stripper needs x_in, the solute mole fraction in the entering liquid.")
            y_in = 0.0 if y_in is None else y_in
        for label, value in (("y_in", y_in), ("x_in", x_in)):
            if not (0.0 <= value < 1.0):
                raise ValueError(f"{label} is a mole fraction and must be in [0, 1), got {value}.")

        # Separation spec: exactly one.
        wrong = "x_out" if absorber else "y_out"
        if wrong in specs:
            other = "y_out" if absorber else "x_out"
            raise ValueError(f"{'An absorber' if absorber else 'A stripper'} is specified by {other}, not {wrong}.")
        given = [key for key in _SEPARATION_SPECS if key in specs]
        if len(given) != 1:
            raise ValueError(
                "Give exactly one of recovery, "
                f"{'y_out' if absorber else 'x_out'}, stages, transfer_units or packed_height; got {given or 'none'}."
            )
        separation = given[0]
        if separation == "packed_height" and "htu" not in specs:
            raise ValueError("packed_height needs htu, the height of an overall transfer unit.")
        design = separation in ("recovery", "y_out", "x_out")

        # Rate spec: both flows, or a factor, or a multiple of the minimum rate.
        flows = {"gas": None if gas is None else _si(gas, "gas", MolarFlowRate, "mol/s"),
                 "liquid": None if liquid is None else _si(liquid, "liquid", MolarFlowRate, "mol/s")}
        for label, value in flows.items():
            if value is not None and not (value > 0 and math.isfinite(value)):
                raise ValueError(f"The {label} flow must be positive, got {value}.")
        agent = "liquid" if absorber else "gas"
        given = [key for key in _RATE_SPECS if key in specs]
        if len(given) > 1:
            raise ValueError(f"Give one of absorption_factor, stripping_factor or rate_factor, not {given}.")
        if given:
            if flows[agent] is not None:
                raise ValueError(f"{given[0]} sets the {agent} rate; do not give `{agent}` as well.")
            rate = given[0]
            if rate == "rate_factor":
                if not design:
                    raise ValueError("rate_factor needs a recovery or an outlet composition: the minimum rate depends on it.")
                if not (specs[rate] > 1.0):
                    raise ValueError(f"rate_factor must be above 1 (the minimum rate needs infinite stages), got {specs[rate]}.")
            elif not (specs[rate] > 0 and math.isfinite(specs[rate])):
                raise ValueError(f"{rate} must be positive, got {specs[rate]}.")
        else:
            if flows["gas"] is None or flows["liquid"] is None:
                raise ValueError(
                    "Give the gas and the liquid flow, or an absorption_factor, a stripping_factor "
                    f"or a rate_factor in place of the {agent} flow."
                )
            rate = "flows"

        if "htu" in specs:
            specs["htu"] = _si(specs["htu"], "htu", Length, "m")
            if not (specs["htu"] > 0):
                raise ValueError(f"htu must be positive, got {specs['htu']} m.")
        if "packed_height" in specs:
            specs["packed_height"] = _si(specs["packed_height"], "packed_height", Length, "m")
        if "tray_efficiency" in specs and not (0.0 < specs["tray_efficiency"] <= 1.0):
            raise ValueError(f"tray_efficiency must be in (0, 1], got {specs['tray_efficiency']}.")

        self.data = {
            "operation": operation, "basis": basis, "m": m, "y_in": float(y_in), "x_in": float(x_in),
            "flows": flows, "separation": separation, "rate": rate, "specs": specs,
        }
        self._results = None
        return self

    # ------------------------------------------------------------------
    # run
    # ------------------------------------------------------------------
    def run(self) -> AbsorptionResults:
        """Solve the column from the fitted inputs and return the results."""
        if not self.data:
            raise RuntimeError("Configure the model first using model.fit(...).")
        d = self.data
        specs, m = d["specs"], d["m"]
        absorber = d["operation"] == "absorber"
        ratio_basis = d["basis"] == "mole_ratio"
        treated, agent = ("gas", "liquid") if absorber else ("liquid", "gas")
        warnings: List[str] = []

        # Work in the basis: mole fractions with constant total flows, or mole
        # ratios (moles of solute per mole of solute-free gas or liquid) with
        # constant solute-free flows.
        def to_basis(z: float) -> float:
            return z / (1.0 - z) if ratio_basis else z

        def from_basis(z: float) -> float:
            return z / (1.0 + z) if ratio_basis else z

        in_fraction = {"gas": d["y_in"], "liquid": d["x_in"]}
        c_in = to_basis(in_fraction[treated])   # the stream being treated
        a_in = to_basis(in_fraction[agent])     # the solvent, or the stripping gas
        # What the treated stream would carry in equilibrium with the entering agent.
        c_eq = m * a_in if absorber else a_in / m
        span = c_in - c_eq
        if span <= 0:
            raise ValueError(
                f"{self.name}: the entering {treated} is already at or past equilibrium with the entering {agent} "
                f"(y_in = {d['y_in']:.6g}, m x_in = {m * d['x_in']:.6g}); "
                f"nothing can be {'absorbed' if absorber else 'stripped'}."
            )

        # --- required Kremser fraction, when the separation is specified ---
        separation = d["separation"]
        fraction = None
        if separation == "recovery":
            recovery = float(specs["recovery"])
            if not (0.0 < recovery < 1.0):
                raise ValueError(f"{self.name}: recovery must be between 0 and 1, got {recovery}.")
            fraction = recovery * c_in / span
        elif separation in ("y_out", "x_out"):
            out = float(specs[separation])
            if not (0.0 <= out < in_fraction[treated]):
                raise ValueError(f"{self.name}: {separation} must be below the inlet value {in_fraction[treated]:.6g}, got {out}.")
            fraction = (c_in - to_basis(out)) / span
        if fraction is not None and fraction >= 1.0:
            raise ValueError(
                f"{self.name}: the specified outlet is at or past equilibrium with the entering {agent} "
                f"({from_basis(c_eq):.6g}); no column reaches it."
            )

        # --- the factor: A for an absorber, S for a stripper ---
        flows = d["flows"]
        carrier = {key: (None if flows[key] is None else flows[key] * (1.0 - in_fraction[key] if ratio_basis else 1.0))
                   for key in flows}
        rate = d["rate"]
        if rate == "flows":
            a_factor = kremser.absorption_factor(carrier["liquid"], carrier["gas"], m)
            factor = a_factor if absorber else 1.0 / a_factor
        elif rate == "rate_factor":
            # The minimum rate is the one at which the factor equals the fraction.
            factor = float(specs["rate_factor"]) * fraction
        else:
            given = float(specs[rate])
            factor = given if (rate == "absorption_factor") == absorber else 1.0 / given
        # Agent to treated-stream flow ratio in the basis: L/G = A m, G/L = S / m.
        agent_ratio = factor * m if absorber else factor / m

        # --- stages, transfer units and the fraction ---
        limit = kremser.limiting_fraction(factor)
        if fraction is not None:
            stages = kremser.kremser_stages(factor, fraction)
            units = kremser.transfer_units(factor, fraction)
        elif separation == "stages":
            stages = float(specs["stages"])
            if stages <= 0:
                raise ValueError(f"{self.name}: stages must be positive, got {stages}.")
            fraction = kremser.kremser_fraction(factor, stages)
            # A column so tall that the fraction equals its limit in a double.
            units = kremser.transfer_units(factor, fraction) if fraction < limit else math.inf
        else:
            units = specs["packed_height"] / specs["htu"] if separation == "packed_height" else float(specs["transfer_units"])
            if units <= 0:
                raise ValueError(f"{self.name}: the number of transfer units must be positive, got {units}.")
            fraction = kremser.transfer_units_fraction(factor, units)
            stages = kremser.kremser_stages(factor, fraction) if fraction < limit else math.inf

        # --- outlet compositions from the solute balance ---
        c_out = c_in - fraction * span
        a_out = a_in + (c_in - c_out) / agent_ratio
        out_basis = {treated: c_out, agent: a_out}
        if not ratio_basis and out_basis[agent] >= 1.0:
            raise ValueError(
                f"{self.name}: the solute balance gives a mole fraction of {out_basis[agent]:.4g} in the leaving {agent}. "
                "The system is not dilute; the Kremser equation does not apply."
            )
        y_out, x_out = from_basis(out_basis["gas"]), from_basis(out_basis["liquid"])
        recovery = (c_in - c_out) / c_in
        minimum_ratio = (kremser.minimum_liquid_to_gas(m, fraction) if absorber
                         else kremser.minimum_gas_to_liquid(m, fraction))

        # --- total flows at both ends, per mole of entering treated stream when no flow is given ---
        treated_carrier = carrier[treated]
        scale = treated_carrier if treated_carrier is not None else (1.0 - in_fraction[treated] if ratio_basis else 1.0)
        agent_carrier = scale * agent_ratio
        transferred = scale * (c_in - c_out)
        total_in = {treated: scale / (1.0 - in_fraction[treated]) if ratio_basis else scale,
                    agent: agent_carrier / (1.0 - in_fraction[agent]) if ratio_basis else agent_carrier}
        # Total flows at the far end of each stream, with the transfer counted in them.
        # The mole-ratio basis works with these; the mole-fraction basis takes the
        # inlet flows all the way, and they only show how good that assumption is.
        end = {treated: total_in[treated] - transferred, agent: total_in[agent] + transferred}
        total_out = end if ratio_basis else total_in
        # The liquid enters at the top and the gas at the bottom.
        a_top = total_in["liquid"] / (m * end["gas"])
        a_bottom = end["liquid"] / (m * total_in["gas"])
        factor_top, factor_bottom = (a_top, a_bottom) if absorber else (1.0 / a_top, 1.0 / a_bottom)
        spread = abs(factor_top - factor_bottom) / factor
        if spread > FACTOR_SPREAD_WARNING:
            warnings.append(
                f"The {'absorption' if absorber else 'stripping'} factor changes by {spread * 100:.1f} % between the ends "
                "of the tower once the transfer is counted in the total flows; the Kremser equation takes it as constant, "
                "which holds for a dilute solute."
            )
        if factor < 1.0:
            warnings.append(
                f"The {'absorption' if absorber else 'stripping'} factor is below 1: no number of stages gives more than "
                f"{limit * span / c_in * 100:.2f} % recovery at this {agent} rate."
            )

        data: Dict[str, Any] = {
            "name": self.name,
            "operation": d["operation"],
            "method": "Kremser equation (theoretical stages), Colburn equation (transfer units)",
            "basis": d["basis"],
            "basis_description": ("mole ratios, solute-free flows constant" if ratio_basis
                                  else "mole fractions, total flows constant"),
            "specified": self._describe(separation, rate, specs),
            "m": m,
            "y_in": d["y_in"], "y_out": y_out, "x_in": d["x_in"], "x_out": x_out,
            "recovery": recovery,
            "kremser_fraction": fraction,
            "maximum_recovery": limit * span / c_in,
            "absorption_factor": factor if absorber else 1.0 / factor,
            "stripping_factor": 1.0 / factor if absorber else factor,
            "factor_top": factor_top,
            "factor_bottom": factor_bottom,
            "liquid_to_gas": total_in["liquid"] / total_in["gas"],
            "rate_over_minimum": agent_ratio / minimum_ratio,
            "stages": stages,
            "transfer_units": units,
            "transfer_units_symbol": "N_OG" if absorber else "N_OL",
            "transfer_units_per_stage": kremser.transfer_units_per_stage(factor),
        }
        # The minimum rate keeps the solute-free flow of the basis; as a ratio of total flows:
        minimum_agent_total = scale * minimum_ratio / (1.0 - in_fraction[agent] if ratio_basis else 1.0)
        if absorber:
            data["minimum_liquid_to_gas"] = minimum_agent_total / total_in["gas"]
        else:
            data["minimum_gas_to_liquid"] = minimum_agent_total / total_in["liquid"]
        if treated_carrier is not None:
            data["gas_in"] = MolarFlowRate(total_in["gas"], "mol/s")
            data["gas_out"] = MolarFlowRate(total_out["gas"], "mol/s")
            data["liquid_in"] = MolarFlowRate(total_in["liquid"], "mol/s")
            data["liquid_out"] = MolarFlowRate(total_out["liquid"], "mol/s")
            data["solute_transferred"] = MolarFlowRate(transferred, "mol/s")
            data["minimum_liquid" if absorber else "minimum_gas"] = MolarFlowRate(minimum_agent_total, "mol/s")

        if "tray_efficiency" in specs:
            efficiency = float(specs["tray_efficiency"])
            data["tray_efficiency"] = efficiency
            data["actual_trays"] = int(math.ceil(stages / efficiency - 1e-9))
        if "htu" in specs:
            data["htu"] = Length(specs["htu"], "m")
            data["packed_height"] = Length(specs["htu"] * units, "m")
            data["hetp"] = Length(specs["htu"] * data["transfer_units_per_stage"], "m")

        assumptions = [
            "Dilute solute: straight operating line and straight equilibrium line y = m x.",
            "Isothermal: no heat of solution, no solvent evaporation, no chemical reaction.",
            "Theoretical stages; a packed height needs the height of a transfer unit as an input.",
        ]
        if ratio_basis:
            assumptions.append("Mole-ratio basis: the solute balance is exact, and the equilibrium line is taken as Y = m X.")
        else:
            assumptions.append("Mole-fraction basis: the total gas and liquid flows are taken as constant in the balance.")
        defaulted = "x_in" if absorber else "y_in"
        if in_fraction[agent] == 0.0:
            assumptions.append(f"The entering {agent} is solute-free ({defaulted} = 0).")
        data["assumptions"] = assumptions
        data["warnings"] = warnings

        self._results = AbsorptionResults(data)
        return self._results

    @staticmethod
    def _describe(separation: str, rate: str, specs: Dict[str, Any]) -> str:
        if separation == "packed_height":
            first = f"packed_height = {specs[separation]:.4g} m, htu = {specs['htu']:.4g} m"
        else:
            first = f"{separation} = {specs[separation]:.6g}"
        second = "gas and liquid flows" if rate == "flows" else f"{rate} = {specs[rate]:.4g}"
        return f"{first}; {second}"

    # ------------------------------------------------------------------
    def summary(self) -> Optional[str]:
        if self._results is None:
            return None
        return self._results.summary()

    def results(self) -> AbsorptionResults:
        if self._results is None:
            raise RuntimeError("Run the model first using model.run().")
        return self._results
