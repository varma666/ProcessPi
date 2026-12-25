from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Dict


@dataclass
class AbsorptionResults:
    """Results of AbsorptionEngine.run(); `data` holds every value, `summary()` formats them."""

    data: Dict[str, Any]

    def __getitem__(self, key: str) -> Any:
        return self.data[key]

    def get(self, key: str, default: Any = None) -> Any:
        return self.data.get(key, default)

    def summary(self) -> str:
        d = self.data
        lines = []
        absorber = d["operation"] == "absorber"

        def fmt(value, unit=None, decimals=3):
            if value is None:
                return "N/A"
            if unit and hasattr(value, "to"):
                return f"{value.to(unit).original_value:.{decimals}f} {unit}"
            if isinstance(value, float):
                return f"{value:.{decimals}f}"
            return str(value)

        def section(title):
            lines.append("")
            lines.append(title)
            lines.append("-" * len(title))

        title = f"{'ABSORBER' if absorber else 'STRIPPER'}: {d.get('name', '')}"
        lines.append("=" * len(title))
        lines.append(title)
        lines.append("=" * len(title))
        lines.append(f"Method              : {d['method']}")
        lines.append(f"Basis               : {d['basis_description']}")
        lines.append(f"Equilibrium         : y = {d['m']:.4g} x")
        lines.append(f"Specified           : {d['specified']}")

        section("Solute balance")
        lines.append(f"{'Stream':<8}{'In':>12}{'Out':>12}   (solute mole fraction)")
        lines.append(f"{'Gas':<8}{d['y_in']:12.6g}{d['y_out']:12.6g}")
        lines.append(f"{'Liquid':<8}{d['x_in']:12.6g}{d['x_out']:12.6g}")
        treated = "gas" if absorber else "liquid"
        lines.append(f"Recovery            : {d['recovery'] * 100:.2f} % of the solute in the entering {treated} "
                     f"({'absorbed' if absorber else 'stripped'})")
        lines.append(f"Limit               : {d['maximum_recovery'] * 100:.2f} % with infinite stages at this "
                     f"{'solvent' if absorber else 'stripping gas'} rate")

        section("Rates")
        if d.get("gas_in") is not None:
            if d["basis"] == "mole_ratio":
                lines.append(f"Gas in / out        : {fmt(d['gas_in'], 'kmol/h')} / {fmt(d['gas_out'], 'kmol/h')}")
                lines.append(f"Liquid in / out     : {fmt(d['liquid_in'], 'kmol/h')} / {fmt(d['liquid_out'], 'kmol/h')}")
            else:
                lines.append(f"Gas                 : {fmt(d['gas_in'], 'kmol/h')}")
                lines.append(f"Liquid              : {fmt(d['liquid_in'], 'kmol/h')}")
            lines.append(f"Solute transferred  : {fmt(d['solute_transferred'], 'kmol/h', 4)}")
            if absorber:
                lines.append(f"Minimum liquid      : {fmt(d['minimum_liquid'], 'kmol/h')} (infinite stages)")
            else:
                lines.append(f"Minimum gas         : {fmt(d['minimum_gas'], 'kmol/h')} (infinite stages)")
        lines.append(f"L / G               : {d['liquid_to_gas']:.4f} mol/mol")
        if absorber:
            lines.append(f"Minimum L / G       : {d['minimum_liquid_to_gas']:.4f} (operating at {d['rate_over_minimum']:.2f} x minimum)")
            lines.append(f"Absorption factor   : A = L / (m G) = {d['absorption_factor']:.4f}")
        else:
            lines.append(f"Minimum G / L       : {d['minimum_gas_to_liquid']:.4f} (operating at {d['rate_over_minimum']:.2f} x minimum)")
            lines.append(f"Stripping factor    : S = m G / L = {d['stripping_factor']:.4f}")
        lines.append(f"  at the tower ends : {d['factor_top']:.4f} top, {d['factor_bottom']:.4f} bottom "
                     "(with the transfer counted in the total flows)")

        section("Stages and transfer units")
        lines.append(f"Theoretical stages  : {d['stages']:.2f}")
        lines.append(f"Transfer units      : {d['transfer_units_symbol']} = {d['transfer_units']:.2f} "
                     f"({d['transfer_units_per_stage']:.3f} per theoretical stage)")
        if "actual_trays" in d:
            lines.append(f"Actual trays        : {d['actual_trays']} at {d['tray_efficiency'] * 100:.1f} % overall efficiency")
        if "packed_height" in d:
            lines.append(f"Packed height       : {fmt(d['packed_height'], 'm')} "
                         f"(height of a transfer unit {fmt(d['htu'], 'm')}, HETP {fmt(d['hetp'], 'm')})")

        if d.get("assumptions"):
            section("Assumptions")
            lines.extend(f"- {a}" for a in d["assumptions"])
        if d.get("warnings"):
            section("Warnings")
            lines.extend(f"- {w}" for w in d["warnings"])
        return "\n".join(lines)
