from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Dict


@dataclass
class DistillationResults:
    """
    Results of DistillationColumn.design(); `data` holds every value, `summary()` formats them.

    Tray hydraulics keys (with component data): `tray_geometry` (hole
    diameter, hole area fraction, weir height and length, tray thickness,
    downcomer clearance, froth density, and the downcomer, active and hole
    areas), `tray_hydraulics` (per section "top" / "bottom": flood_fraction,
    hole_velocity, hole_f_factor in m/s (kg/m3)^0.5, discharge_coefficient,
    weir_load in m3/(h m), dry_drop, weir_crest, aeration_factor,
    aerated_liquid_drop, total_drop, pressure_drop per tray, apron_loss,
    downcomer_backup, downcomer_backup_aerated, downcomer_backup_limit,
    downcomer_backup_ok, weep_dry_drop, weep_hole_velocity, weep_ratio,
    weeping_ok, trays, section_pressure_drop), `column_pressure_drop` and
    `bottom_pressure`. Heads are Length objects in mm of clear liquid.
    """

    data: Dict[str, Any]

    def __getitem__(self, key: str) -> Any:
        return self.data[key]

    def get(self, key: str, default: Any = None) -> Any:
        return self.data.get(key, default)

    @staticmethod
    def _ports(d) -> tuple:
        return tuple(d.get("external_ports", ()))

    def summary(self) -> str:
        d = self.data
        lines = []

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

        title = f"DISTILLATION COLUMN: {d.get('name', '')}"
        lines.append("=" * len(title))
        lines.append(title)
        lines.append("=" * len(title))
        lines.append(f"Method              : {d['method']} (Gilliland: {d['gilliland_correlation']})")
        lines.append(f"Keys                : light {d['light_key']}, heavy {d['heavy_key']}")
        lines.append(f"Pressure            : {fmt(d['pressure'], 'bar', 4)}")

        section("Material balance")
        names = list(d["feed"]["z"])
        width = max(len(n) for n in names + ["Component"])
        lines.append(f"{'Component':<{width}}  {'Feed z':>8}  {'Distillate x':>12}  {'Bottoms x':>10}  {'alpha (to HK)':>13}")
        for n in names:
            lines.append(
                f"{n:<{width}}  {d['feed']['z'][n]:8.4f}  {d['distillate']['x'][n]:12.4f}  "
                f"{d['bottoms']['x'][n]:10.4f}  {d['relative_volatility'][n]:13.4f}"
            )
        lines.append(f"Feed F              : {fmt(d['feed']['F'], 'kmol/h')}  (q = {d['feed']['q']:.3f}, {d['feed']['q_source']})")
        lines.append(f"Distillate D        : {fmt(d['distillate']['D'], 'kmol/h')}")
        lines.append(f"Bottoms B           : {fmt(d['bottoms']['B'], 'kmol/h')}")
        rec = d["key_recoveries"]
        lines.append(f"Key recoveries      : {rec['light_key_to_distillate'] * 100:.2f} % LK to distillate, "
                     f"{rec['heavy_key_to_bottoms'] * 100:.2f} % HK to bottoms")

        section("Stages and reflux")
        lines.append(f"Minimum stages      : {d['N_min']:.2f} (Fenske, reboiler included)")
        lines.append(f"Minimum reflux      : {d['R_min']:.3f} (Underwood)")
        for n, flow in d.get("underwood_distillate_at_R_min", {}).items():
            lines.append(f"  {n} distributes; at R_min its distillate flow is {fmt(flow, 'kmol/h')}")
        lines.append(f"Reflux ratio        : {d['reflux_ratio']:.3f} ({d['reflux_ratio_source']}, R/Rmin = {d['R_over_R_min']:.2f})")
        lines.append(f"Theoretical stages  : {d['N_theoretical']:.2f} (Gilliland, reboiler included)")
        lines.append(f"Rectifying/stripping: {d['N_rectifying']:.2f} / {d['N_stripping']:.2f} (Kirkbride)")
        lines.append(f"Feed stage          : {d['feed_stage']} from the top (theoretical)")
        mt = d.get("mccabe_thiele")
        if mt:
            if "error" in mt:
                lines.append(f"McCabe-Thiele check : not available ({mt['error']})")
            else:
                lines.append(f"McCabe-Thiele check : {mt['N_theoretical']} stages ({mt['N_fractional']:.2f} fractional), "
                             f"feed on stage {mt['feed_stage']} ({mt['equilibrium']})")

        if "actual_trays" in d:
            section("Trays")
            lines.append(f"Tray efficiency     : {d['tray_efficiency'] * 100:.1f} % ({d['tray_efficiency_source']})")
            lines.append(f"Actual trays        : {d['actual_trays']}")
            lines.append(f"Feed tray           : {d['feed_tray']} from the top")

        if "temperatures" in d:
            section("Temperatures and duties")
            t = d["temperatures"]
            lines.append(f"Condenser           : {fmt(t['condenser'], 'C', 2)}")
            lines.append(f"Top stage           : {fmt(t['top_stage'], 'C', 2)}")
            lines.append(f"Reboiler            : {fmt(t['reboiler'], 'C', 2)}")
            lines.append(f"Condenser duty      : {fmt(d['condenser_duty'], 'kW', 1)}")
            lines.append(f"Reboiler duty       : {fmt(d['reboiler_duty'], 'kW', 1)}")

        if d.get("external"):
            ext = d["external"]
            section("External condenser and reboiler")
            for key, label, port_in in (("overhead", "Overhead vapour", None), ("reflux", "Reflux expected", "reflux_check"),
                                        ("reboiler_draw", "Reboiler draw", None), ("boilup", "Boil-up expected", "boilup_check")):
                if key in ("overhead", "reflux") and "overhead" not in self._ports(d):
                    continue
                if key in ("reboiler_draw", "boilup") and "reboiler_draw" not in self._ports(d):
                    continue
                state = ext[key]
                lines.append(f"{label:<20}: {fmt(state['flow'], 'kmol/h')} at {fmt(state['temperature'], 'C', 2)} ({state['phase']})")
                check = d.get(port_in) if port_in else None
                if port_in and check is not None:
                    if check.get("returned"):
                        lines.append(f"  returned          : flow {check['flow_error'] * 100:+.3f} %, "
                                     f"composition within {check['composition_error']:.2e}")
                    else:
                        lines.append("  returned          : not yet")
            if "reboiler_draw" in self._ports(d):
                lines.append(f"Reboiler V'/L'      : {ext['vapor_fraction_reboiler']:.4f}")
            if "overhead" in self._ports(d):
                lines.append(f"Reflux split L/V    : {ext['reflux_split']:.4f}")

        if d.get("duty_check"):
            section("Duty check (flowsheet units)")
            for end, check in d["duty_check"].items():
                lines.append(f"{end.capitalize() + ' duty':<20}: unit {fmt(check['unit_duty'], 'kW', 1)}, "
                             f"column {fmt(check['column_duty'], 'kW', 1)} ({check['error'] * 100:+.2f} %)")

        if "hydraulics" in d:
            section("Column sizing (tray column)")
            for name, h in d["hydraulics"].items():
                lines.append(
                    f"{name.capitalize():<7} F_LV {h['flow_parameter']:.3f}, C_sb {fmt(h['csb'], 'm/s')}, "
                    f"u_flood {fmt(h['flooding_velocity'], 'm/s')}, D {fmt(h['diameter'], 'm')}"
                )
            lines.append(f"Column diameter     : {fmt(d['diameter'], 'm')} (governed by the {d['diameter_governed_by']} section)")
            lines.append(f"Tray spacing        : {fmt(d['tray_spacing'], 'm', 2)}, design at {d['flood_fraction'] * 100:.0f} % of flooding")
            lines.append(f"Tray section height : {fmt(d['tray_section_height'], 'm', 2)} (without top and bottom allowances)")

        if "tray_hydraulics" in d:
            g = d["tray_geometry"]
            section("Tray hydraulics (sieve trays)")
            lines.append(f"Holes               : {fmt(g['hole_diameter'], 'mm', 1)}, {g['hole_area_fraction'] * 100:.1f} % of the "
                         f"active area ({fmt(g['active_area'], 'm2')}); tray {fmt(g['tray_thickness'], 'mm', 1)} thick")
            lines.append(f"Weir                : {fmt(g['weir_height'], 'mm', 0)} high, {fmt(g['weir_length'], 'm')} long; "
                         f"downcomer clearance {fmt(g['downcomer_clearance'], 'mm', 0)}")
            for name, h in d["tray_hydraulics"].items():
                lines.append(
                    f"{name.capitalize():<7} u_hole {fmt(h['hole_velocity'], 'm/s', 2)}, dry {fmt(h['dry_drop'], 'mm', 1)}, "
                    f"liquid {fmt(h['aerated_liquid_drop'], 'mm', 1)}, total {fmt(h['total_drop'], 'mm', 1)} "
                    f"= {fmt(h['pressure_drop'], 'kPa')} per tray"
                )
            for name, h in d["tray_hydraulics"].items():
                backup = "" if h["downcomer_backup_ok"] else " (FLOODS)"
                weep = "" if h["weeping_ok"] else " (WEEPS)"
                lines.append(
                    f"{name.capitalize():<7} {h['flood_fraction'] * 100:.0f} % of flood; downcomer backup "
                    f"{fmt(h['downcomer_backup_aerated'], 'mm', 0)} of {fmt(h['downcomer_backup_limit'], 'mm', 0)}{backup}; "
                    f"weep point at u_hole {fmt(h['weep_hole_velocity'], 'm/s', 2)}{weep}"
                )
            counts = ", ".join(f"{h['trays']} trays at {fmt(h['pressure_drop'], 'kPa')}" for h in d["tray_hydraulics"].values())
            lines.append(f"Column pressure drop: {fmt(d['column_pressure_drop'], 'kPa', 2)} ({counts})")
            lines.append(f"Bottom pressure     : {fmt(d['bottom_pressure'], 'bar', 4)} (not fed back to the design)")

        if d.get("assumptions"):
            section("Assumptions")
            lines.extend(f"- {a}" for a in d["assumptions"])
        if d.get("warnings"):
            section("Warnings")
            lines.extend(f"- {w}" for w in d["warnings"])
        return "\n".join(lines)
