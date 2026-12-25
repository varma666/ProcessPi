"""
Packed column hydraulics: pressure drop of an irrigated packed bed, flood
pressure drop, flood point and packing factors.

Source: Perry's Chemical Engineers' Handbook, 8th ed. (2007), Section 14,
"Packed Columns", pp. 14-57 to 14-63:

- Robbins pressure drop, in inches of water per foot of packing (p. 14-59):
    dP_t = dP_d + dP_L                                            (14-145)
    dP_d = C3 G_f^2 10^(C4 L_f)                                   (14-146)
    dP_L = 0.4 [L_f / 20,000]^0.1 [C3 G_f^2 10^(C4 L_f)]^4        (14-147)
    G_f = 986 F_s (F_pd / 20)^0.5                                 (14-148)
    L_f = L (62.4 / rho_L) (F_pd / 20)^0.5 mu_L^0.1               (14-149)
  and, "for operating pressures above atmospheric, and for certain packing
  sizes":
    G_f = 986 F_s (F_pd / 20)^0.5 10^(0.3 rho_G)                  (14-150)
    L_f = L (62.4 / rho_L) (F_pd / 20)^0.5 mu_L^0.2,  F_pd > 200  (14-151a)
    L_f = L (62.4 / rho_L) (20 / F_pd)^0.5 mu_L^0.1,  F_pd < 15   (14-151b)
  with C3 = 7.4e-8, C4 = 2.7e-5, F_pd the dry packing factor in 1/ft,
  F_s = U_t rho_G^0.5 in ft/s (lb/ft3)^0.5, G and L the gas and liquid mass
  velocities in lb/(h ft2), densities in lb/ft3 and mu_L in cP.
  "The Robbins correlation applies near atmospheric pressure and under
  vacuum, but is not suitable above 3 bar absolute. For high (>0.3) flow
  parameters [Eq. (14-141)], the correlation has only been tested with
  air-water data." (p. 14-61)
- Flood pressure drop, Kister and Gill (p. 14-58):
    dP_flood = 0.12 F_p^0.7                                       (14-142)
  in inches of water per foot with the packing factor F_p in 1/ft. For
  packings with F_p > 60 1/ft the result is "well in excess of the upper
  pressure drop curve" of the generalized chart, and Perry points to the
  older Eckert flood correlation (a chart, not included here).
- Flood point: "For flood and MOC predictions, Robbins recommends his
  pressure drop method together with Eqs. (14-142) (flood) and (14-139)
  (MOC)" (p. 14-61). So the flood point is the gas rate at which the Robbins
  pressure drop reaches the Kister and Gill flood pressure drop, and the
  maximum operational capacity is
    u_MOC = 0.95 u_flood                                          (14-139)
- Flow parameter F_LG = (L / G) (rho_G / rho_L)^0.5              (14-141)
- Packing factors: Table 14-13 (random packings, pp. 14-60, 14-61) and
  Table 14-14 (structured packings, p. 14-62), both in 1/m.
- Worked example: Example 13, pp. 14-62, 14-63.

Unit conversions: Perry Table 1-5, p. 1-12 (foot, pound-mass, inch of water
at 39.2 F, atmosphere, bar, poise).

The correlations are kept in the book's units inside the `*_us` functions;
the other functions take and return SI and convert at the boundary.

Not included: the generalized pressure drop correlation (GPDC, Perry
Figs. 14-55 and 14-56) and the Robbins chart (Fig. 14-58) are charts and are
not digitised. Fig. 14-58 is the book's graphical shortcut for the Robbins
equations above ("use of the equations has been simplified through the
introduction of Fig. 14-58", p. 14-59).
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Callable, Dict, List, Optional, Tuple

# Perry 8th ed., Table 1-5, p. 1-12.
FOOT_M = 0.3048
POUND_KG = 0.4535923
INCH_OF_WATER_PA = 249.082            # inch of water at 39.2 F
ATMOSPHERE_PA = 101325.0
CENTIPOISE_PA_S = 1.0e-3              # poise = 0.1 N s/m2

# Derived from the three above.
LB_PER_FT3_KG_M3 = POUND_KG / FOOT_M ** 3                  # 16.0185 kg/m3
LB_PER_H_FT2_KG_S_M2 = POUND_KG / (3600.0 * FOOT_M ** 2)   # 1.35623e-3 kg/(s m2)
IN_H2O_PER_FT_PA_M = INCH_OF_WATER_PA / FOOT_M             # 817.2 Pa/m

# Robbins constants, Perry p. 14-59.
ROBBINS_C3 = 7.4e-8
ROBBINS_C4 = 2.7e-5
# Limits stated with the Robbins correlation, Perry p. 14-61.
ROBBINS_MAX_PRESSURE_PA = 3.0e5
ROBBINS_TESTED_FLOW_PARAMETER = 0.3
# Above this packing factor (1/ft) eq. (14-142) is not recommended, Perry p. 14-58.
KISTER_GILL_MAX_PACKING_FACTOR_FT = 60.0
# Perry eq. (14-139).
MOC_FRACTION_OF_FLOOD = 0.95


# ----------------------------------------------------------------------
# Packing factors
# ----------------------------------------------------------------------
@dataclass(frozen=True)
class Packing:
    """One row of Perry 8th ed. Table 14-13 or 14-14. Packing factors in 1/m, as printed."""

    name: str
    material: str
    size: str
    packing_factor: float        # "Normal F_p", 1/m
    dry_packing_factor: float    # "Dry F_pd", 1/m
    kind: str                    # "random" or "structured"
    table: str                   # "14-13" or "14-14"

    @property
    def key(self) -> str:
        return f"{self.name}, {self.material}, {self.size}"

    @property
    def source(self) -> str:
        return f"Perry 8th ed. Table {self.table}"


def _rows(table: str, kind: str, name: str, material: str, rows) -> Tuple[Packing, ...]:
    return tuple(Packing(name, material, size, float(fp), float(fpd), kind, table) for size, fp, fpd in rows)


# Every row of the two tables that prints BOTH the normal and the dry packing
# factor (the Robbins equations need the dry one, the flood pressure drop the
# normal one). Size, F_p, F_pd copied from the printed table; sizes without
# "#" are in mm.
PACKINGS: Tuple[Packing, ...] = (
    # Table 14-13, Metals (p. 14-60)
    _rows("14-13", "random", "Pall rings", "metal",
          (("16 mm", 256, 262), ("25 mm", 183, 174), ("38 mm", 131, 91), ("50 mm", 89, 79), ("90 mm", 59, 46)))
    + _rows("14-13", "random", "Metal Intalox (IMTP)", "metal",
            (("25 mm", 134, 141), ("40 mm", 79, 85), ("50 mm", 59, 56)))
    + _rows("14-13", "random", "Nutter rings", "metal",
            (("#1", 98, 89), ("#1.5", 79, 66), ("#2", 59, 56), ("#2.5", 52, 49), ("#3.0", 43, 36)))
    + _rows("14-13", "random", "Cascade mini-rings (CMR)", "metal",
            (("#1", 131, 102), ("#2", 72, 79), ("#3", 46, 43), ("#4", 33, 32)))
    + _rows("14-13", "random", "Raschig rings (1/16 in wall)", "metal",
            (("25 mm", 472, 492), ("50 mm", 187, 223)))
    # Table 14-13, Ceramics (p. 14-60)
    + _rows("14-13", "random", "Berl saddles", "ceramic",
            (("13 mm", 790, 900), ("25 mm", 360, 308), ("38 mm", 215, 154), ("50 mm", 150, 102)))
    + _rows("14-13", "random", "Intalox saddles", "ceramic",
            (("13 mm", 660, 613), ("25 mm", 302, 308), ("50 mm", 131, 121), ("75 mm", 72, 66)))
    + _rows("14-13", "random", "Raschig rings", "ceramic",
            (("13 mm", 1900, 1705), ("25 mm", 587, 492), ("50 mm", 213, 230)))
    # Table 14-13, Plastics (p. 14-61)
    + _rows("14-13", "random", "Pall rings", "plastic",
            (("15 mm", 320, 348), ("25 mm", 180, 180), ("40 mm", 131, 131), ("50 mm", 85, 82), ("90 mm", 56, 39)))
    + _rows("14-13", "random", "Super Intalox", "plastic",
            (("25 mm", 131, 131), ("50 mm", 92, 85), ("75 mm", 59, 46)))
    + _rows("14-13", "random", "Cascade mini-rings (CMR)", "plastic",
            (("#1A", 98, 92), ("#3A", 39, 33)))
    + _rows("14-13", "random", "Tri-Packs (Hacketten)", "plastic",
            (("#2", 39, 43),))
    # Table 14-14, Metals, corrugated sheets, and wire mesh (p. 14-62). The
    # table prints these dry packing factors in parentheses.
    + _rows("14-14", "structured", "Flexipac", "metal",
            (("1Y", 98, 105), ("2Y", 49, 36), ("3.5Y", 30, 15), ("4Y", 23, 10.5)))
    + _rows("14-14", "structured", "Sulzer BX", "wire mesh",
            (("BX", 69, 52.5),))
)


def list_packings() -> List[str]:
    """The names accepted by `find_packing`, e.g. "Pall rings, metal, 50 mm"."""
    return [p.key for p in PACKINGS]


def _normalise(text: str) -> str:
    return "".join(ch for ch in text.lower() if ch.isalnum() or ch in "#.")


def find_packing(name: str) -> Packing:
    """
    The table row for a packing name "name, material, size", for example
    "Pall rings, metal, 50 mm" or "Flexipac, metal, 2Y". Case, spaces and
    commas do not matter.
    """
    wanted = _normalise(str(name))
    for packing in PACKINGS:
        if _normalise(packing.key) == wanted:
            return packing
    raise ValueError(
        f"Packing {name!r} is not in the table. Give `packing_factor` and `dry_packing_factor` (1/m) "
        f"instead, or one of: {'; '.join(list_packings())}."
    )


# ----------------------------------------------------------------------
# The correlations in the book's units
# ----------------------------------------------------------------------
def flow_parameter(liquid_mass_velocity: float, gas_mass_velocity: float, gas_density: float,
                   liquid_density: float) -> float:
    """F_LG = (L / G) (rho_G / rho_L)^0.5, Perry eq. (14-141). Any consistent units."""
    if gas_mass_velocity <= 0:
        raise ValueError("The gas mass velocity must be positive.")
    return (liquid_mass_velocity / gas_mass_velocity) * math.sqrt(gas_density / liquid_density)


def kister_gill_flood_pressure_drop_us(packing_factor_ft: float) -> float:
    """
    Flood pressure drop in inches of water per foot of packing,
    dP_flood = 0.12 F_p^0.7 with F_p in 1/ft. Perry eq. (14-142).
    """
    if packing_factor_ft <= 0:
        raise ValueError("The packing factor must be positive.")
    return 0.12 * packing_factor_ft ** 0.7


def robbins_loading_factors_us(gas_mass_velocity: float, liquid_mass_velocity: float, gas_density: float,
                               liquid_density: float, liquid_viscosity_cp: float, dry_packing_factor_ft: float,
                               above_atmospheric: bool = False) -> Tuple[float, float]:
    """
    Robbins gas and liquid loading factors (G_f, L_f) in lb/(h ft2).

    G and L in lb/(h ft2), densities in lb/ft3, viscosity in cP, F_pd in
    1/ft. Perry eqs. (14-148) and (14-149); eq. (14-150) for G_f when the
    operating pressure is above atmospheric; eqs. (14-151a) and (14-151b)
    for L_f when F_pd is above 200 or below 15 1/ft.
    """
    if gas_mass_velocity < 0 or liquid_mass_velocity < 0:
        raise ValueError("Mass velocities must not be negative.")
    if gas_density <= 0 or liquid_density <= 0 or liquid_viscosity_cp <= 0 or dry_packing_factor_ft <= 0:
        raise ValueError("Densities, liquid viscosity and the dry packing factor must be positive.")
    # F_s = U_t rho_G^0.5 = G / (rho_G^0.5 x 3600), ft/s (lb/ft3)^0.5 (Perry Example 13).
    f_s = gas_mass_velocity / (math.sqrt(gas_density) * 3600.0)
    g_f = 986.0 * f_s * math.sqrt(dry_packing_factor_ft / 20.0)
    if above_atmospheric:
        g_f *= 10.0 ** (0.3 * gas_density)
    water_ratio = 62.4 / liquid_density
    if dry_packing_factor_ft > 200.0:
        l_f = liquid_mass_velocity * water_ratio * math.sqrt(dry_packing_factor_ft / 20.0) * liquid_viscosity_cp ** 0.2
    elif dry_packing_factor_ft < 15.0:
        l_f = liquid_mass_velocity * water_ratio * math.sqrt(20.0 / dry_packing_factor_ft) * liquid_viscosity_cp ** 0.1
    else:
        l_f = liquid_mass_velocity * water_ratio * math.sqrt(dry_packing_factor_ft / 20.0) * liquid_viscosity_cp ** 0.1
    return g_f, l_f


def robbins_pressure_drop_us(gas_loading_factor: float, liquid_loading_factor: float) -> Tuple[float, float, float]:
    """
    Robbins pressure drop in inches of water per foot of packing, from the
    loading factors G_f and L_f in lb/(h ft2).

    Returns (dP_d, dP_L, dP_t): the "dry" term C3 G_f^2 10^(C4 L_f)
    (eq. 14-146), the term for the liquid 0.4 (L_f / 20,000)^0.1 dP_d^4
    (eq. 14-147) and their sum (eq. 14-145).
    """
    if gas_loading_factor < 0 or liquid_loading_factor < 0:
        raise ValueError("Loading factors must not be negative.")
    try:
        dry = ROBBINS_C3 * gas_loading_factor ** 2 * 10.0 ** (ROBBINS_C4 * liquid_loading_factor)
        liquid = 0.4 * (liquid_loading_factor / 20000.0) ** 0.1 * dry ** 4
    except OverflowError:
        # Loads far beyond any real bed: the pressure drop is beyond what a float holds.
        return math.inf, math.inf, math.inf
    return dry, liquid, dry + liquid


# ----------------------------------------------------------------------
# SI at the boundary
# ----------------------------------------------------------------------
def flood_pressure_drop(packing_factor: float) -> float:
    """
    Kister and Gill flood pressure drop in Pa per m of packing, from the
    packing factor F_p in 1/m (the unit of Perry Tables 14-13 and 14-14).
    """
    return kister_gill_flood_pressure_drop_us(packing_factor * FOOT_M) * IN_H2O_PER_FT_PA_M


def robbins_pressure_drop(gas_mass_velocity: float, liquid_mass_velocity: float, gas_density: float,
                          liquid_density: float, liquid_viscosity: float, dry_packing_factor: float,
                          pressure: Optional[float] = None) -> Dict[str, float]:
    """
    Robbins pressure drop of an irrigated packed bed, SI in and out.

    Args:
        gas_mass_velocity, liquid_mass_velocity: kg/(s m2) of column cross section.
        gas_density, liquid_density: kg/m3.
        liquid_viscosity: Pa s.
        dry_packing_factor: F_pd in 1/m.
        pressure: operating pressure in Pa. Above one atmosphere G_f takes
            the factor 10^(0.3 rho_G) of eq. (14-150); None is read as
            atmospheric or below.

    Returns a dict: `dry`, `liquid` and `total` pressure drop in Pa per m of
    packing, the same total in the book's unit (`total_in_h2o_per_ft`), and
    the loading factors `gas_loading_factor` and `liquid_loading_factor` in
    lb/(h ft2).
    """
    above = pressure is not None and pressure > ATMOSPHERE_PA
    g_f, l_f = robbins_loading_factors_us(
        gas_mass_velocity / LB_PER_H_FT2_KG_S_M2,
        liquid_mass_velocity / LB_PER_H_FT2_KG_S_M2,
        gas_density / LB_PER_FT3_KG_M3,
        liquid_density / LB_PER_FT3_KG_M3,
        liquid_viscosity / CENTIPOISE_PA_S,
        dry_packing_factor * FOOT_M,
        above_atmospheric=above,
    )
    dry, liquid, total = robbins_pressure_drop_us(g_f, l_f)
    return {
        "dry": dry * IN_H2O_PER_FT_PA_M,
        "liquid": liquid * IN_H2O_PER_FT_PA_M,
        "total": total * IN_H2O_PER_FT_PA_M,
        "total_in_h2o_per_ft": total,
        "gas_loading_factor": g_f,
        "liquid_loading_factor": l_f,
    }


def _solve_increasing(func: Callable[[float], float], target: float, start: float) -> float:
    """x > 0 with func(x) = target, for a func that rises with x from func(0) = 0."""
    lo = hi = start
    for _ in range(400):
        if func(lo) <= target:
            break
        lo *= 0.5
    for _ in range(400):
        if func(hi) >= target:
            break
        hi *= 2.0
    for _ in range(200):
        mid = 0.5 * (lo + hi)
        if func(mid) < target:
            lo = mid
        else:
            hi = mid
        if hi - lo <= 1e-14 * hi:
            break
    return 0.5 * (lo + hi)


def gas_mass_velocity_at_pressure_drop(target_pressure_drop: float, liquid_to_gas_ratio: float, gas_density: float,
                                       liquid_density: float, liquid_viscosity: float, dry_packing_factor: float,
                                       pressure: Optional[float] = None) -> float:
    """
    Gas mass velocity, kg/(s m2), at which the Robbins pressure drop equals
    `target_pressure_drop` (Pa per m), with the liquid-to-gas mass ratio
    held constant. The Robbins pressure drop rises with the gas rate at a
    fixed ratio, so the answer is unique.
    """
    if target_pressure_drop <= 0:
        raise ValueError("The target pressure drop must be positive.")
    if liquid_to_gas_ratio < 0:
        raise ValueError("The liquid-to-gas ratio must not be negative.")

    def total(g: float) -> float:
        return robbins_pressure_drop(g, liquid_to_gas_ratio * g, gas_density, liquid_density, liquid_viscosity,
                                     dry_packing_factor, pressure)["total"]

    return _solve_increasing(total, target_pressure_drop, 1.0)


def flood_gas_mass_velocity(liquid_to_gas_ratio: float, gas_density: float, liquid_density: float,
                            liquid_viscosity: float, packing_factor: float, dry_packing_factor: float,
                            pressure: Optional[float] = None) -> float:
    """
    Gas mass velocity at flood, kg/(s m2): the Robbins pressure drop equals
    the Kister and Gill flood pressure drop (Perry p. 14-61), at the given
    liquid-to-gas mass ratio. Packing factors in 1/m.
    """
    return gas_mass_velocity_at_pressure_drop(flood_pressure_drop(packing_factor), liquid_to_gas_ratio, gas_density,
                                              liquid_density, liquid_viscosity, dry_packing_factor, pressure)


def packed_bed_hydraulics(gas_mass_flow: float, liquid_mass_flow: float, gas_density: float, liquid_density: float,
                          liquid_viscosity: float, packing_factor: float, dry_packing_factor: float,
                          diameter: Optional[float] = None, flood_fraction: Optional[float] = None,
                          pressure_drop: Optional[float] = None, pressure: Optional[float] = None) -> Dict:
    """
    Hydraulics of one packed bed, SI units.

    Give exactly one of:
        diameter: m, to rate an existing column;
        flood_fraction: gas velocity over the flood velocity (0 to 1), to size the column;
        pressure_drop: Pa per m of packing, to size the column for that pressure drop.

    Flows in kg/s, densities in kg/m3, viscosity in Pa s, packing factors in
    1/m, pressure in Pa (None is read as atmospheric or below).

    The flood point is taken at the design liquid-to-gas ratio (both flows
    raised together, as in a column at constant reflux ratio). With no
    liquid there is no flood point: the pressure drop is still calculated
    and the flood results are None.

    Returns a dict (velocities in m/s, pressure drops in Pa per m, mass
    velocities in kg/(s m2), loading factors in lb/(h ft2)) with a list of
    warnings.
    """
    given = [name for name, value in (("diameter", diameter), ("flood_fraction", flood_fraction),
                                      ("pressure_drop", pressure_drop)) if value is not None]
    if len(given) != 1:
        raise ValueError("Give exactly one of diameter, flood_fraction and pressure_drop.")
    if gas_mass_flow <= 0:
        raise ValueError("The gas mass flow must be positive.")
    if liquid_mass_flow < 0:
        raise ValueError("The liquid mass flow must not be negative.")
    if gas_density <= 0 or liquid_density <= gas_density:
        raise ValueError("Densities must be positive and the liquid denser than the gas.")
    if liquid_viscosity <= 0:
        raise ValueError("The liquid viscosity must be positive.")
    if packing_factor <= 0 or dry_packing_factor <= 0:
        raise ValueError("The packing factors must be positive.")
    if pressure is not None and pressure <= 0:
        raise ValueError("The pressure must be positive.")

    warnings: List[str] = []
    ratio = liquid_mass_flow / gas_mass_flow
    properties = (gas_density, liquid_density, liquid_viscosity)
    dp_flood = flood_pressure_drop(packing_factor)
    g_flood = None
    if liquid_mass_flow > 0:
        g_flood = flood_gas_mass_velocity(ratio, *properties, packing_factor, dry_packing_factor, pressure)

    if diameter is not None:
        if diameter <= 0:
            raise ValueError("The diameter must be positive.")
        area = math.pi * diameter ** 2 / 4.0
        g = gas_mass_flow / area
    else:
        if flood_fraction is not None:
            if not (0.0 < flood_fraction <= 1.0):
                raise ValueError("flood_fraction must be above 0 and not above 1.")
            if g_flood is None:
                raise ValueError("With no liquid there is no flood point; give diameter or pressure_drop.")
            g = flood_fraction * g_flood
        else:
            if pressure_drop <= 0:
                raise ValueError("pressure_drop must be positive.")
            g = gas_mass_velocity_at_pressure_drop(pressure_drop, ratio, *properties, dry_packing_factor, pressure)
        area = gas_mass_flow / g
        diameter = math.sqrt(4.0 * area / math.pi)

    liquid_velocity = liquid_mass_flow / area
    drop = robbins_pressure_drop(g, liquid_velocity, *properties, dry_packing_factor, pressure)
    gas_velocity = g / gas_density
    flv = flow_parameter(liquid_velocity, g, gas_density, liquid_density)
    fraction = g / g_flood if g_flood is not None else None

    if pressure is not None and pressure > ROBBINS_MAX_PRESSURE_PA:
        warnings.append(
            f"Pressure {pressure / 1e5:.3g} bar is above 3 bar absolute, where the Robbins correlation is not suitable."
        )
    if flv > ROBBINS_TESTED_FLOW_PARAMETER:
        warnings.append(
            f"Flow parameter {flv:.3g} is above 0.3, where the Robbins correlation has only been tested with air-water data."
        )
    if packing_factor * FOOT_M > KISTER_GILL_MAX_PACKING_FACTOR_FT:
        warnings.append(
            f"Packing factor {packing_factor:.4g} 1/m ({packing_factor * FOOT_M:.3g} 1/ft) is above 60 1/ft: the Kister and "
            "Gill flood pressure drop is too high for such packings (Perry recommends the Eckert flood chart for them)."
        )
    if drop["total"] >= dp_flood:
        warnings.append(
            f"Pressure drop {drop['total']:.4g} Pa/m is at or above the flood pressure drop {dp_flood:.4g} Pa/m: the bed floods."
        )
    elif fraction is not None and fraction > MOC_FRACTION_OF_FLOOD:
        warnings.append(
            f"Gas velocity is {fraction * 100.0:.1f} % of the flood velocity, above the maximum operational capacity (95 %)."
        )

    return {
        "area": area,
        "diameter": diameter,
        "gas_velocity": gas_velocity,
        "f_factor": gas_velocity * math.sqrt(gas_density),
        "gas_mass_velocity": g,
        "liquid_mass_velocity": liquid_velocity,
        "flow_parameter": flv,
        "gas_loading_factor": drop["gas_loading_factor"],
        "liquid_loading_factor": drop["liquid_loading_factor"],
        "dry_pressure_drop": drop["dry"],
        "liquid_pressure_drop": drop["liquid"],
        "pressure_drop": drop["total"],
        "pressure_drop_in_h2o_per_ft": drop["total_in_h2o_per_ft"],
        "flood_pressure_drop": dp_flood,
        "pressure_drop_fraction": drop["total"] / dp_flood,
        "flood_velocity": g_flood / gas_density if g_flood is not None else None,
        "flood_fraction": fraction,
        "moc_velocity": MOC_FRACTION_OF_FLOOD * g_flood / gas_density if g_flood is not None else None,
        "flooded": drop["total"] >= dp_flood,
        "warnings": warnings,
    }
