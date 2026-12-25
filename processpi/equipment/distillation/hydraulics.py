"""
Tray column hydraulics: diameter from Fair's entrainment-flooding correlation,
overall tray efficiency from O'Connell.

Sources:
- Flooding velocity, flow parameter and the 85 % design limit:
  C. A. P. Souza et al., "Improved Correlations for Threshold Flooding and
  Entrainment in Sieve Trays in Distillation/Absorption Columns",
  Ind. Eng. Chem. Res. 64 (2025) 2256-2273, https://doi.org/10.1021/acs.iecr.4c03115,
  eqs. (1)-(3):  u_n <= 0.85 u_flood,
  u_flood = K C_sb sqrt((rho_L - rho_V) / rho_V) (sigma / 0.02)^0.2,
  F_LV = (L / V) sqrt(rho_V / rho_L)  (mass flows).
- C_sb, Lygeros and Magoulas (Hydrocarbon Processing 65(12) (1986) 43) fit of
  Fair's chart, as given by Souza et al. eq. (5) and Table 1:
  C_sb [m/s] = 0.0105 + 0.1496 l_t^0.755 exp(-1.463 F_LV^0.842), l_t in m.
  Souza et al. Table 5 puts its error against Fair's curves at 2.5-5 %
  on average and 4.6-21.5 % at worst, for tray spacings 0.1524-0.9144 m.
- Overall (section) efficiency, O'Connell: eta = 0.503 (mu_L alpha)^-0.226,
  mu_L in mPa.s. M. Duss and R. Taylor, "Predict Distillation Tray
  Efficiency", Chem. Eng. Prog. July 2018, 24-30, eq. (2).

Sieve tray hydraulics (pressure drop, downcomer backup, weep point), in the
second half of this module:
- Perry's Chemical Engineers' Handbook, 8th ed. (2007), Section 14, "Equipment
  for Distillation, Gas Absorption, Phase Dispersion, and Phase Separation",
  pp. 14-27 to 14-44 (cited below as Perry): eqs. (14-92), (14-93), (14-100),
  (14-101), (14-102), (14-106) to (14-109), (14-112), Table 14-6, and the
  worked Examples 9 and 11 (pp. 14-38, 14-44).
- E. E. Ludwig, Applied Process Design for Chemical and Petrochemical Plants,
  vol. 2, 3rd ed., pp. 179-187 (cited as Ludwig): the weep-point dry tray drop
  after Mayfield et al. (Ind. Eng. Chem. 44 (1952) 2238), and the active area.
- O. Frank, "Distillation", Section 8 of the Handbook of Chemical Engineering
  Calculations (McGraw-Hill, 2004), pp. 8.13-8.15 (cited as Frank): tray
  thickness and hole size guidelines, and a second worked dry tray drop.

All heads are in mm of clear tray liquid, as in Perry.
"""

from __future__ import annotations

import math
from typing import Dict, List

# Fair's chart, as digitised by Souza et al.: tray spacings 6 to 36 in.
FAIR_TRAY_SPACING_RANGE_M = (0.1524, 0.9144)
# The flow-parameter axis of Fair's chart (Souza et al. Fig. 1).
FAIR_FLV_RANGE = (0.01, 2.0)
# Souza et al. eq. (1).
MAX_FLOOD_FRACTION = 0.85


def souders_brown_csb(tray_spacing_m: float, flv: float) -> float:
    """Lygeros-Magoulas fit of Fair's C_sb, in m/s."""
    if tray_spacing_m <= 0 or flv <= 0:
        raise ValueError("Tray spacing and flow parameter must be positive.")
    return 0.0105 + 0.1496 * tray_spacing_m ** 0.755 * math.exp(-1.463 * flv ** 0.842)


def flow_parameter(l_mass: float, v_mass: float, rho_l: float, rho_v: float) -> float:
    return (l_mass / v_mass) * math.sqrt(rho_v / rho_l)


def flooding_velocity(csb: float, rho_l: float, rho_v: float, surface_tension_n_m: float, k_factor: float = 1.0) -> float:
    """Net-area vapour velocity at flood, m/s."""
    if rho_l <= rho_v:
        raise ValueError(f"Liquid density {rho_l:.4g} must exceed vapour density {rho_v:.4g} kg/m3.")
    return k_factor * csb * math.sqrt((rho_l - rho_v) / rho_v) * (surface_tension_n_m / 0.02) ** 0.2


def tray_diameter(v_mass: float, l_mass: float, rho_v: float, rho_l: float, tray_spacing_m: float,
                  surface_tension_n_m: float, flood_fraction: float, downcomer_area_fraction: float,
                  k_factor: float = 1.0) -> Dict:
    """
    Column diameter for one section (top or bottom) of a tray column.

    The vapour flows through the net area A_n = A_column - A_downcomer at
    flood_fraction of the flooding velocity.
    """
    if not (0 < flood_fraction < 1):
        raise ValueError("flood_fraction must be between 0 and 1.")
    if not (0 <= downcomer_area_fraction < 1):
        raise ValueError("downcomer_area_fraction must be in [0, 1).")
    warnings: List[str] = []
    flv = flow_parameter(l_mass, v_mass, rho_l, rho_v)
    lo, hi = FAIR_FLV_RANGE
    if not (lo <= flv <= hi):
        warnings.append(f"Flow parameter F_LV = {flv:.3g} is outside Fair's chart ({lo} to {hi}); C_sb is extrapolated.")
    lo, hi = FAIR_TRAY_SPACING_RANGE_M
    if not (lo <= tray_spacing_m <= hi):
        warnings.append(f"Tray spacing {tray_spacing_m:.3g} m is outside Fair's data ({lo} to {hi} m); C_sb is extrapolated.")
    csb = souders_brown_csb(tray_spacing_m, flv)
    u_flood = flooding_velocity(csb, rho_l, rho_v, surface_tension_n_m, k_factor)
    u_net = flood_fraction * u_flood
    net_area = v_mass / (rho_v * u_net)
    area = net_area / (1.0 - downcomer_area_fraction)
    return {
        "flow_parameter": flv,
        "csb": csb,
        "flooding_velocity": u_flood,
        "net_velocity": u_net,
        "net_area": net_area,
        "area": area,
        "diameter": math.sqrt(4.0 * area / math.pi),
        "warnings": warnings,
    }


def oconnell_efficiency(liquid_viscosity_mpa_s: float, alpha: float) -> float:
    """O'Connell overall tray efficiency, as a fraction."""
    group = liquid_viscosity_mpa_s * alpha
    if group <= 0:
        raise ValueError("mu_L * alpha must be positive.")
    return 0.503 * group ** -0.226


# ----------------------------------------------------------------------
# Sieve tray hydraulics
# ----------------------------------------------------------------------
# Standard gravity, m/s2 (head of liquid to pressure).
STANDARD_GRAVITY = 9.80665
# Axes of Perry Fig. 14-35 (discharge coefficient): hole area / active area,
# and tray thickness / hole diameter (the lowest curve is "0.1 and less").
CV_HOLE_AREA_FRACTION_RANGE = (0.05, 0.20)
CV_THICKNESS_RATIO_RANGE = (0.1, 1.2)
# Axes of Perry Fig. 14-37a (aeration factor): hole F-factor in
# m/s (kg/m3)^0.5 and the weir load curves in m3/(s m).
AERATION_F_FACTOR_RANGE = (10.0, 35.0)
AERATION_WEIR_LOAD_RANGE = (0.0025, 0.020)
# Perry p. 14-29: more than one liquid pass is used only when the weir load
# exceeds 100 to 140 m3/(h m).
SINGLE_PASS_WEIR_LOAD_M3_H_M = 100.0
# Ludwig p. 187: design dry tray drop at least 30 % above the weep-point value.
WEEP_DESIGN_MARGIN = 1.3
# Perry p. 14-38, restrictions of Fair's flooding correlation.
FAIR_MAX_WEIR_TO_SPACING = 0.15
FAIR_MAX_HOLE_DIAMETER_M = 0.013
FAIR_MIN_HOLE_AREA_FRACTION = 0.10


def segmental_weir_length(diameter_m: float, downcomer_area_fraction: float) -> float:
    """
    Length (m) of the chord that cuts a segment of the given fraction of the
    column area: the outlet weir of a straight segmental downcomer.

    Derived from the circle: a chord seen from the centre under the angle
    theta cuts a segment of area (D^2 / 8) (theta - sin theta), so
    A_d / A_T = (theta - sin theta) / (2 pi), and the chord is
    L_w = D sin(theta / 2). Solved for theta by bisection.

    Checks: Perry Example 9 (2.5 m column, 0.25 m2 downcomer, weir 1.50 m)
    gives 1.49 m; Frank p. 8.13 (a weir of half the diameter subtends 3 %
    of the area) gives 2.9 %.
    """
    if diameter_m <= 0:
        raise ValueError("Column diameter must be positive.")
    if not (0.0 < downcomer_area_fraction < 0.5):
        raise ValueError("A segmental downcomer needs 0 < downcomer_area_fraction < 0.5.")
    target = 2.0 * math.pi * downcomer_area_fraction
    lo, hi = 0.0, math.pi
    for _ in range(200):
        mid = 0.5 * (lo + hi)
        if mid - math.sin(mid) < target:
            lo = mid
        else:
            hi = mid
    return diameter_m * math.sin(0.25 * (lo + hi))


def sieve_discharge_coefficient(hole_area_fraction: float, thickness_to_hole_diameter: float) -> float:
    """
    Discharge coefficient C_v of a sieve tray, Perry eq. (14-102), the
    equation form of Fig. 14-35 (Liebson, Kelley and Bullington):

        C_v = 0.74 (A_h / A_a) + exp[0.29 (t_t / d_h) - 0.56]

    hole_area_fraction is A_h / A_a (hole area over active area) and
    thickness_to_hole_diameter is t_t / d_h, both dimensionless. A ratio
    below 0.1 is taken as 0.1, the lowest curve of the figure ("0.1 and
    less").
    """
    if hole_area_fraction <= 0 or thickness_to_hole_diameter <= 0:
        raise ValueError("Hole area fraction and thickness ratio must be positive.")
    ratio = max(thickness_to_hole_diameter, CV_THICKNESS_RATIO_RANGE[0])
    return 0.74 * hole_area_fraction + math.exp(0.29 * ratio - 0.56)


def dry_tray_drop(hole_velocity: float, rho_v: float, rho_l: float, discharge_coefficient: float) -> float:
    """
    Dry tray pressure drop h_d in mm of liquid, Perry eq. (14-101) with
    K = 50.8 / C_v^2 for sieve trays:

        h_d = (50.8 / C_v^2) (rho_G / rho_L) U_h^2

    U_h is the vapour velocity through the holes in m/s; densities in kg/m3.
    This is the orifice equation: rho_G U_h^2 / (2 C_v^2) in Pa, over
    rho_L g, is 1000 / (2 x 9.80665) = 50.99 mm s2/m2 times the same
    group. Perry's 50.8 is the US form 0.186 in s2/ft2 (Ludwig eq. 8-262,
    Frank p. 8.15) converted: 0.186 x 25.4 / 0.3048^2 = 50.85.
    """
    if hole_velocity < 0 or rho_v <= 0 or rho_l <= 0 or discharge_coefficient <= 0:
        raise ValueError("Hole velocity, densities and discharge coefficient must be positive.")
    return 50.8 / discharge_coefficient ** 2 * (rho_v / rho_l) * hole_velocity ** 2


def weir_crest(liquid_flow_m3_s: float, weir_length_m: float) -> float:
    """
    Crest over a straight segmental weir, h_ow in mm of clear liquid, by the
    Francis weir formula as Perry eq. (14-109): h_ow = 664 (Q / L_w)^(2/3),
    Q in m3/s and L_w in m. The weir constriction factor F_w of Perry
    Fig. 14-38, which multiplies this crest, is not applied: it is a chart
    with no equation form (its axis runs from 1.00 to 1.25), so the crest
    here is the lower bound.
    """
    if liquid_flow_m3_s < 0 or weir_length_m <= 0:
        raise ValueError("Liquid flow must not be negative and the weir length must be positive.")
    return 664.0 * (liquid_flow_m3_s / weir_length_m) ** (2.0 / 3.0)


def aeration_factor(weir_load_m3_s_m: float, hole_f_factor: float) -> float:
    """
    Aeration factor beta of a sieve tray, Perry eq. (14-107), the equation
    form of Fig. 14-37a (Bolles and Fair):

        beta = 0.0825 ln(Q / L_w) - 0.269 ln(F_h) + 1.679

    Q / L_w is the weir load in m3/(s m) and F_h = U_h rho_G^0.5 the hole
    F-factor in m/s (kg/m3)^0.5. Not limited here: outside the figure the
    equation can leave the physical range 0 to 1.
    """
    if weir_load_m3_s_m <= 0 or hole_f_factor <= 0:
        raise ValueError("Weir load and hole F-factor must be positive.")
    return 0.0825 * math.log(weir_load_m3_s_m) - 0.269 * math.log(hole_f_factor) + 1.679


def downcomer_apron_loss(liquid_flow_m3_s: float, apron_area_m2: float) -> float:
    """
    Head loss under the downcomer apron, h_da in mm of liquid, Perry
    eq. (14-112): h_da = 165.2 (Q / A_da)^2, Q in m3/s and A_da (clearance
    times weir length) in m2.

    The constant is used as printed. Perry describes it as the orifice
    equation with a coefficient of 0.6, which would give
    1000 / (2 x 9.80665 x 0.6^2) = 141.6; 165.2 corresponds to 0.556.
    """
    if liquid_flow_m3_s < 0 or apron_area_m2 <= 0:
        raise ValueError("Liquid flow must not be negative and the apron area must be positive.")
    return 165.2 * (liquid_flow_m3_s / apron_area_m2) ** 2


def weep_point_dry_drop(weir_height_mm: float, weir_crest_mm: float) -> float:
    """
    Dry tray pressure drop at the weep point, in mm of liquid. Ludwig p. 187
    ("conservative design", after Mayfield et al.):

        h_dt(weep) = 0.2 + 0.067 (h_w + h_ow)      [inches of liquid]

    which in mm is 5.08 + 0.067 (h_w + h_ow), since 0.2 in = 5.08 mm and the
    slope is dimensionless. Ludwig sets the minimum design dry tray drop
    30 % above this value.

    Ludwig compares it with a dry drop from his eq. (8-260), the same
    orifice form (0.003 x 62.3 = 0.187 in s2/ft2) with the Hughmark and
    O'Connell coefficient chart and a (1 - beta^2) factor on the hole area.
    This module compares it with the dry drop of Perry eq. (14-101).
    """
    if weir_height_mm < 0 or weir_crest_mm < 0:
        raise ValueError("Weir height and crest must not be negative.")
    return 0.2 * 25.4 + 0.067 * (weir_height_mm + weir_crest_mm)


def sieve_tray_hydraulics(v_mass: float, l_mass: float, rho_v: float, rho_l: float, diameter_m: float,
                          tray_spacing_m: float, downcomer_area_fraction: float, hole_diameter_m: float,
                          hole_area_fraction: float, weir_height_m: float, weir_length_m: float,
                          tray_thickness_m: float, downcomer_clearance_m: float,
                          downcomer_froth_density: float) -> Dict:
    """
    Hydraulics of one single-pass sieve tray with straight segmental
    downcomers, at the given loads.

    Inputs in SI: mass flows in kg/s, densities in kg/m3, lengths in m.
    hole_area_fraction is hole area over active area; the active area is the
    column area less the downcomer above and the downcomer seal area below,
    A_a = A_T (1 - 2 f_d) (Perry p. 14-27, Ludwig p. 181, and the areas of
    Perry Example 9).

    Steps (Perry, heads in mm of clear liquid):
        U_h   = vapour volume flow / hole area
        h_d   = (50.8 / C_v^2) (rho_G / rho_L) U_h^2        (14-101), (14-102)
        h_ow  = 664 (Q / L_w)^(2/3)                         (14-109)
        h_ds  = h_w + h_ow          (hydraulic gradient dropped)    (14-108)
        h'_L  = beta h_ds, beta from (14-107)               (14-106)
        h_t   = h_d + h'_L                                  (14-100)
        dP    = rho_L g h_t
        h_da  = 165.2 (Q / A_da)^2, A_da = clearance x L_w  (14-112)
        h_dc  = h_t + h_w + h_ow + h_da                     (14-92)
        h'_dc = h_dc / phi_dc, to stay below tray spacing + weir height   (14-93)
    Weep point (Ludwig p. 187): h_d(weep) = 5.08 + 0.067 (h_w + h_ow) mm,
    and the hole velocity that gives it by (14-101).

    Returns the heads in mm, areas in m2, velocities in m/s, the liquid
    flow in m3/s, the weir load in m3/(s m), the pressure drop per tray in
    Pa and a list of warnings. Perry's Example 11 (h_t = 56.4 mm) is
    reproduced to +1.3 %.
    """
    for label, value in (("vapour flow", v_mass), ("liquid flow", l_mass), ("vapour density", rho_v),
                         ("liquid density", rho_l), ("column diameter", diameter_m),
                         ("tray spacing", tray_spacing_m), ("hole diameter", hole_diameter_m),
                         ("weir height", weir_height_m), ("weir length", weir_length_m),
                         ("tray thickness", tray_thickness_m), ("downcomer clearance", downcomer_clearance_m)):
        if not value > 0:
            raise ValueError(f"The {label} must be positive, got {value}.")
    if not (0.0 < hole_area_fraction < 1.0):
        raise ValueError("hole_area_fraction must be between 0 and 1.")
    if not (0.0 <= downcomer_area_fraction < 0.5):
        raise ValueError("downcomer_area_fraction must be in [0, 0.5) for a single-pass tray.")
    if not (0.0 < downcomer_froth_density <= 1.0):
        raise ValueError("downcomer_froth_density must be in (0, 1].")
    if weir_length_m > diameter_m:
        raise ValueError(f"The weir length {weir_length_m:.4g} m cannot exceed the column diameter {diameter_m:.4g} m.")

    warnings: List[str] = []
    column_area = 0.25 * math.pi * diameter_m ** 2
    downcomer_area = downcomer_area_fraction * column_area
    active_area = column_area - 2.0 * downcomer_area
    hole_area = hole_area_fraction * active_area

    hole_velocity = v_mass / rho_v / hole_area
    f_hole = hole_velocity * math.sqrt(rho_v)
    thickness_ratio = tray_thickness_m / hole_diameter_m
    lo, hi = CV_HOLE_AREA_FRACTION_RANGE
    if not (lo <= hole_area_fraction <= hi):
        warnings.append(f"Hole area fraction {hole_area_fraction:.3g} is outside Perry Fig. 14-35 ({lo} to {hi}); C_v is extrapolated.")
    if thickness_ratio > CV_THICKNESS_RATIO_RANGE[1]:
        warnings.append(f"Tray thickness / hole diameter {thickness_ratio:.3g} is above Perry Fig. 14-35 "
                        f"({CV_THICKNESS_RATIO_RANGE[1]}); C_v is extrapolated.")
    cv = sieve_discharge_coefficient(hole_area_fraction, thickness_ratio)
    h_dry = dry_tray_drop(hole_velocity, rho_v, rho_l, cv)

    q_liquid = l_mass / rho_l
    weir_load = q_liquid / weir_length_m
    h_crest = weir_crest(q_liquid, weir_length_m)
    weir_height_mm = 1000.0 * weir_height_m
    lo, hi = AERATION_F_FACTOR_RANGE
    if not (lo <= f_hole <= hi):
        warnings.append(f"Hole F-factor {f_hole:.3g} is outside Perry Fig. 14-37 ({lo:g} to {hi:g}); the aeration factor is extrapolated.")
    lo, hi = AERATION_WEIR_LOAD_RANGE
    if not (lo <= weir_load <= hi):
        warnings.append(f"Weir load {weir_load:.3g} m3/(s m) is outside Perry Fig. 14-37 ({lo} to {hi}); the aeration factor is extrapolated.")
    beta = aeration_factor(weir_load, f_hole)
    if not (0.0 <= beta <= 1.0):
        limited = min(max(beta, 0.0), 1.0)
        warnings.append(f"Aeration factor {beta:.3f} from Perry eq. (14-107) is outside 0 to 1; taken as {limited:.0f}. "
                        "The liquid head on the tray is unreliable.")
        beta = limited
    if weir_load * 3600.0 > SINGLE_PASS_WEIR_LOAD_M3_H_M:
        warnings.append(f"Weir load {weir_load * 3600.0:.0f} m3/(h m) is above {SINGLE_PASS_WEIR_LOAD_M3_H_M:.0f}, where more than one "
                        "liquid pass is normally used; these single-pass hydraulics do not apply.")
    h_liquid = beta * (weir_height_mm + h_crest)
    h_total = h_dry + h_liquid
    pressure_drop = rho_l * STANDARD_GRAVITY * h_total / 1000.0

    apron_area = downcomer_clearance_m * weir_length_m
    h_apron = downcomer_apron_loss(q_liquid, apron_area)
    h_backup = h_total + weir_height_mm + h_crest + h_apron
    h_backup_aerated = h_backup / downcomer_froth_density
    backup_limit = 1000.0 * (tray_spacing_m + weir_height_m)
    backup_ok = h_backup_aerated <= backup_limit
    if not backup_ok:
        warnings.append(f"Aerated downcomer backup {h_backup_aerated:.0f} mm exceeds tray spacing plus weir height "
                        f"({backup_limit:.0f} mm): downcomer backup flooding.")

    h_weep = weep_point_dry_drop(weir_height_mm, h_crest)
    weep_hole_velocity = hole_velocity * math.sqrt(h_weep / h_dry)
    weep_ratio = h_dry / h_weep
    weeping_ok = weep_ratio >= WEEP_DESIGN_MARGIN
    if not weeping_ok:
        warnings.append(f"Dry tray drop {h_dry:.1f} mm is less than {WEEP_DESIGN_MARGIN} times its weep-point value "
                        f"({h_weep:.1f} mm): the tray is likely to weep.")

    return {
        "column_area": column_area,
        "downcomer_area": downcomer_area,
        "active_area": active_area,
        "hole_area": hole_area,
        "hole_velocity": hole_velocity,
        "hole_f_factor": f_hole,
        "discharge_coefficient": cv,
        "liquid_flow": q_liquid,
        "weir_load": weir_load,
        "dry_drop": h_dry,
        "weir_crest": h_crest,
        "aeration_factor": beta,
        "aerated_liquid_drop": h_liquid,
        "total_drop": h_total,
        "pressure_drop": pressure_drop,
        "apron_loss": h_apron,
        "downcomer_backup": h_backup,
        "downcomer_backup_aerated": h_backup_aerated,
        "downcomer_backup_limit": backup_limit,
        "downcomer_backup_ok": backup_ok,
        "weep_dry_drop": h_weep,
        "weep_hole_velocity": weep_hole_velocity,
        "weep_ratio": weep_ratio,
        "weeping_ok": weeping_ok,
        "warnings": warnings,
    }
