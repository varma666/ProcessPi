"""Sieve tray hydraulics of the distillation column: pressure drop, downcomer backup, weep point.

Sources (read on the page, see processpi/equipment/distillation/hydraulics.py):
- Perry's Chemical Engineers' Handbook, 8th ed., Section 14: eqs. (14-92), (14-93),
  (14-100) to (14-102), (14-106) to (14-109), (14-112); Examples 9 and 11
  (pp. 14-38 and 14-44), a 2.5 m sieve tray column for ethylbenzene/styrene.
- Ludwig, Applied Process Design, vol. 2, 3rd ed., p. 187: weep-point dry tray drop.
- Handbook of Chemical Engineering Calculations (McGraw-Hill, 2004), Section 8,
  pp. 8.13-8.15: a second worked dry tray drop.
"""

import contextlib
import io
import math
import pathlib
import re

import pytest

from processpi.components import Benzene, Toluene
from processpi.equipment import DistillationColumn, DistillationEngine
from processpi.equipment.distillation import IdealVLE, hydraulics
from processpi.streams import MaterialStream
from processpi.units import Length, MolarFlowRate, Pressure, Temperature

ATM = Pressure(1.01325, "bar")
NEW_KEYS = {"tray_geometry", "tray_hydraulics", "column_pressure_drop", "bottom_pressure"}


def bt_feed():
    return MaterialStream("Feed", composition={"Benzene": 0.4, "Toluene": 0.6},
                          molar_flow=MolarFlowRate(100, "kmol/h"), temperature=Temperature(95, "C"), pressure=ATM)


def bt_column(**specs):
    specs.setdefault("distillate_lk_fraction", 0.97)
    specs.setdefault("bottoms_lk_fraction", 0.02)
    return DistillationColumn(feed=bt_feed(), components=[Benzene(), Toluene()],
                              light_key="Benzene", heavy_key="Toluene", **specs)


# Perry Example 9 (p. 14-38): the tray and its loads.
PERRY = dict(
    v_mass=25500.0 / 3600.0,      # vapour 25,500 kg/h
    l_mass=22000.0 / 3600.0,      # liquid 22,000 kg/h
    rho_v=0.481, rho_l=841.0,     # kg/m3
    diameter_m=2.5,               # cross section 4.91 m2
    tray_spacing_m=0.5,
    downcomer_area_fraction=0.25 / 4.91,   # downcomer 0.25 m2, so active area 4.91 - 2 x 0.25 = 4.41 m2
    hole_diameter_m=4.76e-3,
    hole_area_fraction=0.617 / 4.41,       # hole area 0.617 m2 of 4.41 m2 active
    weir_height_m=0.038,
    weir_length_m=1.50,
    tray_thickness_m=2.0e-3,               # Example 11: "the thickness of the tray metal is 2 mm"
    downcomer_clearance_m=0.025,           # not given by Perry: 13 mm below the weir
    downcomer_froth_density=0.5,
)


def perry_tray(**changes):
    return hydraulics.sieve_tray_hydraulics(**{**PERRY, **changes})


# ----------------------------------------------------------------------
# The single relations
# ----------------------------------------------------------------------
def test_weir_length_is_the_chord_of_the_downcomer_segment():
    # A chord of half the diameter is seen from the centre under 60 degrees and cuts
    # (pi/3 - sin(pi/3)) / (2 pi) = (1.047198 - 0.866025) / 6.283185 = 0.028834 of the circle.
    fraction = (math.pi / 3.0 - math.sin(math.pi / 3.0)) / (2.0 * math.pi)
    assert fraction == pytest.approx(0.028834, abs=1e-6)
    assert hydraulics.segmental_weir_length(2.0, fraction) == pytest.approx(1.0, abs=1e-9)
    # Handbook of Chemical Engineering Calculations p. 8.13: a weir of half the diameter
    # subtends "at least 3 percent of the column area".
    assert fraction == pytest.approx(0.03, abs=0.002)
    # Perry Example 9: 2.5 m column, downcomer 0.25 m2 of 4.91 m2, weir length 1.50 m.
    assert hydraulics.segmental_weir_length(2.5, 0.25 / 4.91) == pytest.approx(1.50, rel=0.01)
    # Round trip for the module's default 12 % downcomer.
    lw = hydraulics.segmental_weir_length(1.0, 0.12)
    theta = 2.0 * math.asin(lw)
    assert (theta - math.sin(theta)) / (2.0 * math.pi) == pytest.approx(0.12, abs=1e-12)
    with pytest.raises(ValueError):
        hydraulics.segmental_weir_length(1.0, 0.5)
    with pytest.raises(ValueError):
        hydraulics.segmental_weir_length(1.0, 0.0)


def test_discharge_coefficient_perry_14_102():
    # C_v = 0.74 x 0.10 + exp(0.29 x 0.2 - 0.56) = 0.074 + exp(-0.502) = 0.074 + 0.60532 = 0.67932
    assert hydraulics.sieve_discharge_coefficient(0.10, 0.2) == pytest.approx(0.67932, abs=1e-5)
    # Perry Example 11: A_h/A_a = 0.617/4.41 = 0.1399, t/d = 2/4.76 = 0.4202, "C_v = 0.75":
    # 0.74 x 0.1399 + exp(0.29 x 0.4202 - 0.56) = 0.10353 + exp(-0.43815) = 0.10353 + 0.64523 = 0.7488
    assert hydraulics.sieve_discharge_coefficient(0.617 / 4.41, 2.0 / 4.76) == pytest.approx(0.75, abs=0.005)
    # The lowest curve of Fig. 14-35 is "0.1 and less".
    assert hydraulics.sieve_discharge_coefficient(0.10, 0.03) == hydraulics.sieve_discharge_coefficient(0.10, 0.1)
    # More hole area and a thicker tray both raise C_v.
    assert hydraulics.sieve_discharge_coefficient(0.15, 0.2) > hydraulics.sieve_discharge_coefficient(0.10, 0.2)
    assert hydraulics.sieve_discharge_coefficient(0.10, 0.8) > hydraulics.sieve_discharge_coefficient(0.10, 0.2)


def test_dry_tray_drop_perry_14_101():
    # h_d = 50.8 / 0.75^2 x (0.481 / 841) x 23.87^2
    #     = 90.311 x 5.7194e-4 x 569.78 = 29.43 mm. Perry prints 29.0 mm (see the Example 11 test).
    assert hydraulics.dry_tray_drop(23.87, 0.481, 841.0, 0.75) == pytest.approx(29.43, abs=0.01)
    # Square law in the vapour velocity, inverse square in C_v, linear in the density ratio.
    base = hydraulics.dry_tray_drop(10.0, 2.0, 800.0, 0.7)
    assert hydraulics.dry_tray_drop(20.0, 2.0, 800.0, 0.7) == pytest.approx(4.0 * base, rel=1e-12)
    assert hydraulics.dry_tray_drop(10.0, 2.0, 800.0, 1.4) == pytest.approx(base / 4.0, rel=1e-12)
    assert hydraulics.dry_tray_drop(10.0, 4.0, 800.0, 0.7) == pytest.approx(2.0 * base, rel=1e-12)
    assert hydraulics.dry_tray_drop(0.0, 2.0, 800.0, 0.7) == 0.0


def test_dry_tray_drop_is_the_orifice_equation():
    # rho_G U^2 / (2 C_v^2) in Pa, as a head of liquid rho_L g h: the constant is
    # 1000 / (2 x 9.80665) = 50.99 mm s2/m2; Perry rounds the US 0.186 in s2/ft2 to 50.8 (0.4 % lower).
    u, rho_v, rho_l, cv = 14.0, 2.9, 780.0, 0.672
    pascal = rho_v * u ** 2 / (2.0 * cv ** 2)
    head_mm = 1000.0 * pascal / (rho_l * 9.80665)
    assert hydraulics.dry_tray_drop(u, rho_v, rho_l, cv) == pytest.approx(head_mm, rel=0.005)
    assert 0.186 * 25.4 / 0.3048 ** 2 == pytest.approx(50.8, rel=0.002)


def test_dry_tray_drop_second_worked_example():
    # Handbook of Chemical Engineering Calculations p. 8.15: hole velocity 85 ft/s, vapour 0.02 and
    # liquid 76.7 lb/ft3, C = 0.74 read from the chart:
    # h_dry = 0.186 (0.02 / 76.7) (85 / 0.74)^2 = 0.64 in of liquid.
    h_mm = hydraulics.dry_tray_drop(85.0 * 0.3048, 0.02, 76.7, 0.74)   # the density ratio has no unit
    assert h_mm / 25.4 == pytest.approx(0.64, abs=0.005)
    # For that tray (hole area 12.62 % of active, thickness / hole diameter 0.078 / 0.25) eq. (14-102)
    # gives 0.719, 2.9 % below the 0.74 the book reads from the chart.
    assert hydraulics.sieve_discharge_coefficient(0.1262, 0.078 / 0.25) == pytest.approx(0.74, rel=0.03)


def test_weir_crest_francis_perry_14_109():
    # Perry Example 11: Q/L_w = 4.8e-3 m3/(s m), h_ow = 18.9 mm.
    # 664 x (4.8e-3)^(2/3) = 664 x 0.028455 = 18.89
    assert hydraulics.weir_crest(4.8e-3 * 1.5, 1.5) == pytest.approx(18.9, abs=0.05)
    # Two-thirds power of the weir load.
    assert hydraulics.weir_crest(0.016, 1.0) == pytest.approx(4.0 * hydraulics.weir_crest(0.002, 1.0), rel=1e-12)
    assert hydraulics.weir_crest(0.004, 2.0) == pytest.approx(hydraulics.weir_crest(0.002, 1.0), rel=1e-12)
    assert hydraulics.weir_crest(0.0, 1.0) == 0.0


def test_aeration_factor_perry_14_107():
    # Perry Example 11: Q/L_w = 4.8e-3, F_h = 16.55, beta = 0.48.
    # 0.0825 ln(4.8e-3) - 0.269 ln(16.55) + 1.679 = -0.44049 - 0.75488 + 1.679 = 0.4836
    assert hydraulics.aeration_factor(4.8e-3, 16.55) == pytest.approx(0.4836, abs=1e-4)
    assert hydraulics.aeration_factor(4.8e-3, 16.55) == pytest.approx(0.48, abs=0.005)
    # Fig. 14-37a: beta falls as the hole F-factor rises and rises with the weir load.
    assert hydraulics.aeration_factor(0.0075, 30.0) < hydraulics.aeration_factor(0.0075, 15.0)
    assert hydraulics.aeration_factor(0.020, 20.0) > hydraulics.aeration_factor(0.0025, 20.0)
    with pytest.raises(ValueError):
        hydraulics.aeration_factor(0.0, 20.0)


def test_apron_loss_perry_14_112():
    # Q = 0.006 m3/s under a 37 mm x 0.85 m apron: A_da = 0.03145 m2, Q/A_da = 0.190779 m/s,
    # h_da = 165.2 x 0.190779^2 = 165.2 x 0.036397 = 6.013 mm
    assert hydraulics.downcomer_apron_loss(0.006, 0.037 * 0.85) == pytest.approx(6.013, abs=0.001)
    assert hydraulics.downcomer_apron_loss(0.012, 0.037 * 0.85) == pytest.approx(4.0 * 6.0127, rel=1e-4)


def test_weep_point_dry_drop_ludwig():
    # Ludwig p. 187, in inches of liquid: h_dt(weep) = 0.2 + 0.067 (h_w + h_ow).
    # With h_w = 2 in and h_ow = 1.45 in (Ludwig's own tray example): 0.2 + 0.067 x 3.45 = 0.43115 in.
    mm = hydraulics.weep_point_dry_drop(2.0 * 25.4, 1.45 * 25.4)
    assert mm / 25.4 == pytest.approx(0.43115, rel=1e-12)
    assert hydraulics.weep_point_dry_drop(0.0, 0.0) == pytest.approx(5.08, rel=1e-12)
    # A deeper liquid needs more vapour to hold it up.
    assert hydraulics.weep_point_dry_drop(80.0, 20.0) > hydraulics.weep_point_dry_drop(40.0, 20.0)


# ----------------------------------------------------------------------
# The whole tray: Perry Example 11
# ----------------------------------------------------------------------
def test_perry_example_11_pressure_drop_of_a_sieve_tray():
    """
    Perry p. 14-44, Example 11, for the tray of Example 9: F_H = 16.55, Q = 7.27e-3 m3/s,
    Q/L_w = 4.8e-3, beta = 0.48, C_v = 0.75, h_d = 29.0 mm, h_ow = 18.9 mm,
    h_t = 29.0 + 0.48 (38 + 18.9) = 56.4 mm of liquid.

    By hand with unrounded numbers:
        A_T = pi 2.5^2 / 4 = 4.9087 m2, A_d = 0.2499, A_a = 4.4089, A_h = 0.6168 m2
        U_h = (25500 / 3600 / 0.481) / 0.6168 = 14.726 / 0.6168 = 23.87 m/s; F_h = 23.87 x 0.481^0.5 = 16.56
        C_v = 0.7488 (see above); h_d = 50.8 / 0.7488^2 x (0.481 / 841) x 23.87^2 = 29.54 mm
        Q = 22000 / 3600 / 841 = 7.266e-3 m3/s; Q/L_w = 4.844e-3
        h_ow = 664 x (4.844e-3)^(2/3) = 19.01 mm; beta = 0.4842
        h_t = 29.54 + 0.4842 (38 + 19.01) = 57.14 mm

    The book's 29.0 mm does not follow exactly from its own numbers
    (50.8 x 16.55^2 / (841 x 0.75^2) = 29.4), and it rounds Q/L_w to 4.8e-3; the
    result here is 1.9 % above its h_d and 1.3 % above its h_t.
    """
    tray = perry_tray()
    assert tray["active_area"] == pytest.approx(4.41, rel=1e-3)
    assert tray["hole_area"] == pytest.approx(0.617, rel=1e-3)
    assert tray["hole_f_factor"] == pytest.approx(16.55, rel=1e-3)
    assert tray["liquid_flow"] == pytest.approx(7.27e-3, rel=1e-3)
    assert tray["weir_load"] == pytest.approx(4.8e-3, rel=0.01)
    assert tray["discharge_coefficient"] == pytest.approx(0.75, abs=0.005)
    assert tray["aeration_factor"] == pytest.approx(0.48, abs=0.005)
    assert tray["weir_crest"] == pytest.approx(18.9, rel=0.01)
    assert tray["dry_drop"] == pytest.approx(29.0, rel=0.02)
    assert tray["total_drop"] == pytest.approx(56.4, rel=0.015)
    # The hand calculation above.
    assert tray["hole_velocity"] == pytest.approx(23.87, abs=0.01)
    assert tray["dry_drop"] == pytest.approx(29.54, abs=0.01)
    assert tray["weir_crest"] == pytest.approx(19.01, abs=0.01)
    assert tray["total_drop"] == pytest.approx(57.14, abs=0.01)
    assert tray["aerated_liquid_drop"] == pytest.approx(0.4842 * (38.0 + 19.01), abs=0.01)
    # 57.14 mm of an 841 kg/m3 liquid: 841 x 9.80665 x 0.05714 = 471.3 Pa.
    assert tray["pressure_drop"] == pytest.approx(471.3, abs=0.1)
    assert tray["warnings"] == []


def test_downcomer_backup_perry_14_92_and_14_93():
    # Same tray, a 25 mm clearance under a 1.50 m apron: A_da = 0.0375 m2,
    # Q/A_da = 7.266e-3 / 0.0375 = 0.19377 m/s, h_da = 165.2 x 0.19377^2 = 6.20 mm.
    # h_dc = h_t + h_w + h_ow + h_da = 57.14 + 38 + 19.01 + 6.20 = 120.36 mm of clear liquid
    # h'_dc = 120.36 / 0.5 = 240.7 mm, against tray spacing + weir height = 500 + 38 = 538 mm.
    tray = perry_tray()
    assert tray["apron_loss"] == pytest.approx(6.20, abs=0.01)
    assert tray["downcomer_backup"] == pytest.approx(120.36, abs=0.02)
    assert tray["downcomer_backup_aerated"] == pytest.approx(240.7, abs=0.05)
    assert tray["downcomer_backup_limit"] == pytest.approx(538.0, rel=1e-12)
    assert tray["downcomer_backup_ok"] is True
    # A foaming system (froth density 0.2) backs up to 120.36 / 0.2 = 601.8 mm: above 538 mm.
    foamy = perry_tray(downcomer_froth_density=0.2)
    assert foamy["downcomer_backup_aerated"] == pytest.approx(601.8, abs=0.1)
    assert foamy["downcomer_backup_ok"] is False
    assert any("downcomer backup flooding" in w for w in foamy["warnings"])
    assert foamy["total_drop"] == tray["total_drop"]


def test_weep_point_of_the_perry_tray():
    # h_d(weep) = 5.08 + 0.067 (38 + 19.01) = 8.90 mm; the design dry drop is 29.54 mm, 3.32 times that.
    # The hole velocity that gives 8.90 mm: 23.87 x (8.90 / 29.54)^0.5 = 13.10 m/s.
    tray = perry_tray()
    assert tray["weep_dry_drop"] == pytest.approx(8.90, abs=0.01)
    assert tray["weep_ratio"] == pytest.approx(3.32, abs=0.01)
    assert tray["weep_hole_velocity"] == pytest.approx(13.10, abs=0.01)
    assert tray["weeping_ok"] is True
    # Check the inversion: at that velocity the dry drop is the weep-point value.
    cv = tray["discharge_coefficient"]
    assert hydraulics.dry_tray_drop(tray["weep_hole_velocity"], 0.481, 841.0, cv) == pytest.approx(tray["weep_dry_drop"], rel=1e-12)
    # At half the vapour rate the dry drop is a quarter, 7.38 mm: below 1.3 x 8.90 = 11.57 mm.
    low = perry_tray(v_mass=PERRY["v_mass"] / 2.0)
    assert low["dry_drop"] == pytest.approx(tray["dry_drop"] / 4.0, rel=1e-12)
    assert low["weeping_ok"] is False
    assert any("likely to weep" in w for w in low["warnings"])


def test_tray_trends():
    base = perry_tray()
    # More vapour: square law on the dry drop, less aeration factor, more total drop.
    more_vapour = perry_tray(v_mass=PERRY["v_mass"] * 1.2)
    assert more_vapour["dry_drop"] == pytest.approx(1.44 * base["dry_drop"], rel=1e-12)
    assert more_vapour["aeration_factor"] < base["aeration_factor"]
    assert more_vapour["total_drop"] > base["total_drop"]
    assert more_vapour["weir_crest"] == base["weir_crest"]
    # A higher weir: same dry drop and crest, more liquid head, more backup, higher weep point.
    high_weir = perry_tray(weir_height_m=0.060)
    assert high_weir["dry_drop"] == base["dry_drop"]
    assert high_weir["weir_crest"] == base["weir_crest"]
    assert high_weir["aerated_liquid_drop"] == pytest.approx(base["aerated_liquid_drop"] + base["aeration_factor"] * 22.0, rel=1e-12)
    assert high_weir["total_drop"] > base["total_drop"]
    assert high_weir["downcomer_backup"] > base["downcomer_backup"] + 22.0
    assert high_weir["weep_hole_velocity"] > base["weep_hole_velocity"]
    # More liquid: higher crest, more loss under the apron, same dry drop.
    more_liquid = perry_tray(l_mass=PERRY["l_mass"] * 2.0)
    assert more_liquid["weir_crest"] == pytest.approx(2.0 ** (2.0 / 3.0) * base["weir_crest"], rel=1e-12)
    assert more_liquid["apron_loss"] == pytest.approx(4.0 * base["apron_loss"], rel=1e-12)
    assert more_liquid["dry_drop"] == base["dry_drop"]
    # More hole area: slower through the holes, less dry drop.
    more_holes = perry_tray(hole_area_fraction=0.18)
    assert more_holes["hole_velocity"] < base["hole_velocity"]
    assert more_holes["dry_drop"] < base["dry_drop"]
    # A tighter clearance only raises the backup.
    tight = perry_tray(downcomer_clearance_m=0.0127)
    assert tight["total_drop"] == base["total_drop"]
    assert tight["downcomer_backup"] > base["downcomer_backup"]


def test_tray_warnings_outside_the_charts():
    # Hole F-factor 16.56 x 0.4 = 6.6, below the 10 to 35 of Fig. 14-37a.
    low = perry_tray(v_mass=PERRY["v_mass"] * 0.4)
    assert any("Hole F-factor" in w and "extrapolated" in w for w in low["warnings"])
    # A tenth of the liquid: weir load 4.8e-4 m3/(s m), below 0.0025.
    dry = perry_tray(l_mass=PERRY["l_mass"] / 10.0)
    assert any("Weir load" in w and "extrapolated" in w for w in dry["warnings"])
    # Hole area 30 % of the active area is off Fig. 14-35 (0.05 to 0.20).
    open_tray = perry_tray(hole_area_fraction=0.30)
    assert any("Hole area fraction" in w and "Fig. 14-35" in w for w in open_tray["warnings"])
    # A 10 mm deck on 4.76 mm holes: thickness ratio 2.1, above 1.2.
    thick = perry_tray(tray_thickness_m=0.010)
    assert any("Tray thickness / hole diameter" in w for w in thick["warnings"])
    # 100 times the liquid: 1744 m3/(h m) of weir, far beyond one liquid pass.
    flooded = perry_tray(l_mass=PERRY["l_mass"] * 100.0)
    assert any("more than one" in w for w in flooded["warnings"])


def test_aeration_factor_is_kept_between_zero_and_one():
    # Eq. (14-107) at a weir load of 4.8e-8 m3/(s m) and F_h = 16.56:
    # 0.0825 ln(4.84e-8) - 0.269 ln(16.56) + 1.679 = -1.390 - 0.755 + 1.679 = -0.47: not physical.
    tray = perry_tray(l_mass=PERRY["l_mass"] * 1e-5)
    assert tray["aeration_factor"] == 0.0
    assert tray["aerated_liquid_drop"] == 0.0
    assert any("outside 0 to 1" in w for w in tray["warnings"])


def test_tray_input_errors():
    for change in (dict(hole_area_fraction=0.0), dict(hole_area_fraction=1.0), dict(weir_length_m=3.0),
                   dict(downcomer_area_fraction=0.5), dict(downcomer_froth_density=0.0),
                   dict(downcomer_froth_density=1.2), dict(weir_height_m=0.0), dict(hole_diameter_m=-0.005),
                   dict(tray_thickness_m=0.0), dict(downcomer_clearance_m=0.0), dict(rho_v=0.0)):
        with pytest.raises(ValueError):
            perry_tray(**change)


# ----------------------------------------------------------------------
# In the column
# ----------------------------------------------------------------------
def test_column_results_have_the_tray_hydraulics():
    d = bt_column().design().data
    assert NEW_KEYS <= set(d)
    g = d["tray_geometry"]
    assert g["hole_diameter"].to("mm").original_value == pytest.approx(12.7)
    assert g["hole_area_fraction"] == 0.10
    assert g["weir_height"].to("mm").original_value == pytest.approx(50.0)
    assert g["tray_thickness"].to("mm").original_value == pytest.approx(2.0)
    assert g["downcomer_clearance"].to("mm").original_value == pytest.approx(37.0)
    assert g["downcomer_froth_density"] == 0.5
    # Areas at the column diameter: A_a = A_T (1 - 2 x 0.12), A_h = 0.10 A_a.
    area = math.pi * d["diameter"].value ** 2 / 4.0
    assert g["downcomer_area"].value == pytest.approx(0.12 * area, rel=1e-12)
    assert g["active_area"].value == pytest.approx(0.76 * area, rel=1e-12)
    assert g["hole_area"].value == pytest.approx(0.076 * area, rel=1e-12)
    # The weir is the chord of the 12 % downcomer: 0.7642 of the diameter.
    assert g["weir_length"].value == pytest.approx(0.7642 * d["diameter"].value, rel=1e-4)
    assert set(d["tray_hydraulics"]) == {"top", "bottom"}
    for section, h in d["tray_hydraulics"].items():
        rho_l = d["hydraulics"][section]["liquid_density"].value
        rho_v = d["hydraulics"][section]["vapor_density"].value
        hw, how = 50.0, h["weir_crest"].to("mm").original_value
        assert h["hole_f_factor"] == pytest.approx(h["hole_velocity"].value * math.sqrt(rho_v), rel=1e-12)
        assert h["discharge_coefficient"] == pytest.approx(0.74 * 0.10 + math.exp(0.29 * 2.0 / 12.7 - 0.56), rel=1e-12)
        assert h["dry_drop"].to("mm").original_value == pytest.approx(
            50.8 / h["discharge_coefficient"] ** 2 * rho_v / rho_l * h["hole_velocity"].value ** 2, rel=1e-9)
        assert how == pytest.approx(664.0 * (h["weir_load"] / 3600.0) ** (2.0 / 3.0), rel=1e-9)
        assert h["aerated_liquid_drop"].value == pytest.approx(h["aeration_factor"] * (hw + how) / 1000.0, rel=1e-9)
        assert h["total_drop"].value == pytest.approx(h["dry_drop"].value + h["aerated_liquid_drop"].value, rel=1e-12)
        assert h["pressure_drop"].value == pytest.approx(rho_l * 9.80665 * h["total_drop"].value, rel=1e-12)
        assert h["downcomer_backup"].value == pytest.approx(
            h["total_drop"].value + 0.050 + how / 1000.0 + h["apron_loss"].value, rel=1e-12)
        assert h["downcomer_backup_aerated"].value == pytest.approx(h["downcomer_backup"].value / 0.5, rel=1e-12)
        assert h["downcomer_backup_limit"].value == pytest.approx(0.6 + 0.050, rel=1e-12)
        assert h["downcomer_backup_ok"] is True and h["weeping_ok"] is True
        assert h["weep_dry_drop"].to("mm").original_value == pytest.approx(5.08 + 0.067 * (hw + how), rel=1e-9)
        assert 0.25 < h["aeration_factor"] < 0.85
    assert d["warnings"] == []


def test_column_hole_velocity_from_the_internal_flows():
    # Top section: V = (R + 1) D of distillate vapour through the holes.
    d = bt_column().design().data
    vle = IdealVLE([Benzene(), Toluene()])
    v_mass = d["internal_flows"]["V_rectifying"].value * vle.mixture_mw(d["distillate"]["x"]) / 1000.0   # kg/s
    rho_v = d["hydraulics"]["top"]["vapor_density"].value
    u_hole = v_mass / rho_v / d["tray_geometry"]["hole_area"].value
    assert d["tray_hydraulics"]["top"]["hole_velocity"].value == pytest.approx(u_hole, rel=1e-9)
    # Weir load: L = R D of distillate liquid over the weir, in m3/(h m).
    l_mass = d["internal_flows"]["L_rectifying"].value * vle.mixture_mw(d["distillate"]["x"]) / 1000.0
    q = l_mass / d["hydraulics"]["top"]["liquid_density"].value
    assert d["tray_hydraulics"]["top"]["weir_load"] == pytest.approx(3600.0 * q / d["tray_geometry"]["weir_length"].value, rel=1e-9)


def test_column_flood_fraction_at_the_column_diameter():
    # The section that sets the diameter runs at the design fraction of flood; the other one
    # has the same column area for a smaller required area.
    d = bt_column().design().data
    governing = d["diameter_governed_by"]
    other = "top" if governing == "bottom" else "bottom"
    assert d["tray_hydraulics"][governing]["flood_fraction"] == pytest.approx(0.80, rel=1e-12)
    ratio = (d["hydraulics"][other]["diameter"].value / d["diameter"].value) ** 2
    assert d["tray_hydraulics"][other]["flood_fraction"] == pytest.approx(0.80 * ratio, rel=1e-9)
    assert d["tray_hydraulics"][other]["flood_fraction"] < 0.80


def test_column_pressure_drop_and_bottom_pressure():
    d = bt_column().design().data
    top, bottom = d["tray_hydraulics"]["top"], d["tray_hydraulics"]["bottom"]
    # Trays above the feed tray at the top-section drop, the feed tray and below at the bottom one.
    assert top["trays"] == d["feed_tray"] - 1
    assert top["trays"] + bottom["trays"] == d["actual_trays"]
    assert top["section_pressure_drop"].value == pytest.approx(top["trays"] * top["pressure_drop"].value, rel=1e-12)
    assert bottom["section_pressure_drop"].value == pytest.approx(bottom["trays"] * bottom["pressure_drop"].value, rel=1e-12)
    total = top["trays"] * top["pressure_drop"].value + bottom["trays"] * bottom["pressure_drop"].value
    assert d["column_pressure_drop"].value == pytest.approx(total, rel=1e-12)
    assert d["bottom_pressure"].value == pytest.approx(d["pressure"].value + total, rel=1e-12)
    # Order of magnitude: a few hundred Pa to about 1 kPa per sieve tray.
    for h in (top, bottom):
        assert 300.0 < h["pressure_drop"].value < 1500.0


def test_tray_geometry_does_not_change_the_existing_design():
    """The pressure drop is reported only: every result that existed before is the same, bit for bit."""
    base = bt_column().design().data
    changed = bt_column(hole_diameter=Length(6, "mm"), hole_area_fraction=0.14, weir_height=0.075,
                        tray_thickness=0.003, weir_length=0.9, downcomer_clearance=0.05,
                        downcomer_froth_density=0.4).design().data

    def plain(value):
        if isinstance(value, dict):
            return {k: plain(v) for k, v in value.items()}
        if isinstance(value, (list, tuple)):
            return [plain(v) for v in value]
        if hasattr(value, "value") and hasattr(value, "original_unit"):
            return (type(value).__name__, value.value, value.original_value, value.original_unit)
        return value

    old_keys = set(base) - NEW_KEYS
    assert {"N_theoretical", "reflux_ratio", "diameter", "hydraulics", "condenser_duty", "reboiler_duty",
            "temperatures", "actual_trays", "feed_tray", "tray_section_height", "pressure"} <= old_keys
    for key in old_keys - {"assumptions", "warnings"}:
        assert plain(base[key]) == plain(changed[key]), key
    # Only the tray checks can add a warning (here the longer weir takes the weir load off the chart).
    assert base["warnings"] == []
    assert all("Fig. 14-3" in w for w in changed["warnings"])
    assert base["tray_hydraulics"]["top"]["total_drop"].value != changed["tray_hydraulics"]["top"]["total_drop"].value
    # The assumptions that existed come first, unchanged; the tray ones are added after them.
    first_new = next(i for i, a in enumerate(base["assumptions"]) if a.startswith("Sieve trays"))
    assert base["assumptions"][:first_new] == changed["assumptions"][:first_new]
    assert "Column pressure taken as uniform top to bottom." in base["assumptions"][:first_new]
    assert any(a.startswith("Tray pressure drop is reported only") for a in base["assumptions"])


def test_tray_defaults_are_listed_as_assumptions():
    a = bt_column().design().data["assumptions"]
    for line in ("Hole diameter 12.7 mm (default).", "Hole area 10 % of the active area (default).",
                 "Weir height 50 mm (default).", "Weir length from the downcomer area, as the chord of its segment (default).",
                 "Tray thickness 2 mm (default).",
                 "Downcomer clearance 37 mm (13 mm below the weir height, at least 12.7 mm) (default).",
                 "Downcomer froth density 0.5 (default)."):
        assert line in a
    given = bt_column(hole_diameter=0.0127, hole_area_fraction=0.10, weir_height=0.050, weir_length=0.85,
                      tray_thickness=0.002, downcomer_clearance=0.037, downcomer_froth_density=0.5).design().data
    tray_lines = [x for x in given["assumptions"] if "(default)" in x and any(
        word in x for word in ("Hole", "Weir", "Tray thickness", "Downcomer clearance", "froth"))]
    assert tray_lines == []
    # A low weir keeps the minimum clearance of 12.7 mm instead of 20 - 13 = 7 mm.
    low = bt_column(weir_height=Length(20, "mm")).design().data
    assert low["tray_geometry"]["downcomer_clearance"].value == pytest.approx(0.0127)


def test_tray_specs_take_lengths_or_metres():
    a = bt_column(weir_height=Length(75, "mm"), hole_diameter=Length(0.25, "in")).design().data
    b = bt_column(weir_height=0.075, hole_diameter=0.25 * 0.0254).design().data
    for section in ("top", "bottom"):
        assert a["tray_hydraulics"][section]["total_drop"].value == pytest.approx(
            b["tray_hydraulics"][section]["total_drop"].value, rel=1e-12)
    assert a["tray_geometry"]["weir_height"].value == pytest.approx(0.075)


def test_column_trends_with_the_tray_geometry():
    base = bt_column().design().data["tray_hydraulics"]["bottom"]
    high = bt_column(weir_height=0.075).design().data["tray_hydraulics"]["bottom"]
    assert high["dry_drop"].value == base["dry_drop"].value
    assert high["aerated_liquid_drop"].value > base["aerated_liquid_drop"].value
    assert high["pressure_drop"].value > base["pressure_drop"].value
    assert high["downcomer_backup"].value > base["downcomer_backup"].value
    more_holes = bt_column(hole_area_fraction=0.12).design().data
    assert more_holes["tray_hydraulics"]["bottom"]["dry_drop"].value < base["dry_drop"].value
    assert more_holes["column_pressure_drop"].value < bt_column().design().data["column_pressure_drop"].value


def test_column_warnings_from_the_tray_checks():
    # Short spacing and a foaming system: the aerated backup passes the spacing plus the weir.
    col = bt_column(tray_spacing=0.3, downcomer_froth_density=0.3)
    d = col.design().data
    assert any("downcomer backup flooding" in w for w in d["warnings"])
    assert not d["tray_hydraulics"]["bottom"]["downcomer_backup_ok"]
    assert "(FLOODS)" in col.summary()
    # A quarter of the active area in holes: little dry drop, the tray weeps (and is off the C_v chart).
    col = bt_column(hole_area_fraction=0.25)
    d = col.design().data
    assert any("likely to weep" in w for w in d["warnings"])
    assert any("Fig. 14-35" in w for w in d["warnings"])
    assert "(WEEPS)" in col.summary()
    # Geometry limits of Fair's flooding correlation.
    w = bt_column(hole_area_fraction=0.08).design().data["warnings"]
    assert any("derated" in x and "flooding_k_factor" in x for x in w)
    w = bt_column(hole_area_fraction=0.08, flooding_k_factor=0.9).design().data["warnings"]
    assert not any("derated" in x for x in w)
    w = bt_column(weir_height=0.10).design().data["warnings"]
    assert any("15 % of the tray spacing" in x for x in w)
    w = bt_column(hole_diameter=Length(19, "mm")).design().data["warnings"]
    assert any("13 mm limit" in x for x in w)


def test_column_tray_input_errors():
    for specs in (dict(hole_area_fraction=0.0), dict(hole_area_fraction=1.5), dict(weir_length=5.0),
                  dict(weir_height=0.0), dict(hole_diameter=-0.01), dict(tray_thickness=0.0),
                  dict(downcomer_clearance=0.0), dict(downcomer_froth_density=0.0),
                  dict(downcomer_froth_density=1.5)):
        with pytest.raises(ValueError):
            bt_column(**specs).design()


def test_no_tray_hydraulics_without_segmental_downcomers_or_component_data():
    # downcomer_area_fraction = 0 was accepted before; it still designs, without tray hydraulics.
    col = bt_column(downcomer_area_fraction=0.0)
    d = col.design().data
    assert not (NEW_KEYS & set(d))
    assert any("Tray hydraulics were not calculated" in w for w in d["warnings"])
    assert "Tray hydraulics (sieve trays)" not in col.summary()
    assert "diameter" in d
    # With a weir length the tray can be worked out (no downcomer area taken off).
    d = bt_column(downcomer_area_fraction=0.0, weir_length=0.8).design().data
    assert NEW_KEYS <= set(d)
    # Constant relative volatility: no densities, no diameter, no tray hydraulics.
    feed = MaterialStream("Feed", composition={"A": 0.5, "B": 0.5}, molar_flow=MolarFlowRate(100, "kmol/h"), pressure=ATM)
    col = DistillationColumn(feed=feed, relative_volatility={"A": 2.5, "B": 1.0}, light_key="A", heavy_key="B", q=1.0,
                             light_key_recovery=0.95, heavy_key_recovery=0.95, tray_efficiency=0.7)
    d = col.design().data
    assert not (NEW_KEYS & set(d))
    assert "Tray hydraulics" not in col.summary()


def test_engine_passes_the_tray_specs():
    model = DistillationEngine(name="T-101")
    model.fit(feed=bt_feed(), components=[Benzene(), Toluene()], light_key="Benzene", heavy_key="Toluene",
              distillate_lk_fraction=0.97, bottoms_lk_fraction=0.02, weir_height=Length(75, "mm"), hole_area_fraction=0.12)
    r = model.run()
    d = bt_column(weir_height=0.075, hole_area_fraction=0.12).design().data
    assert r["column_pressure_drop"].value == pytest.approx(d["column_pressure_drop"].value, rel=1e-12)
    assert r["bottom_pressure"].value == pytest.approx(d["bottom_pressure"].value, rel=1e-12)
    assert r["tray_geometry"]["weir_height"].to("mm").original_value == pytest.approx(75.0)


def test_summary_has_the_tray_hydraulics():
    col = bt_column()
    d = col.design().data
    text = col.summary()
    for fragment in ("Tray hydraulics (sieve trays)", "Holes               : 12.7 mm, 10.0 % of the active area",
                     "Weir                : 50 mm high", "downcomer clearance 37 mm", "per tray",
                     "downcomer backup", "weep point at u_hole", "Column pressure drop:", "Bottom pressure     :"):
        assert fragment in text
    assert f"{d['column_pressure_drop'].to('kPa').original_value:.2f} kPa" in text
    assert f"{d['bottom_pressure'].to('bar').original_value:.4f} bar" in text
    assert "(FLOODS)" not in text and "(WEEPS)" not in text
    # The new section sits between the sizing and the assumptions.
    assert text.index("Column sizing (tray column)") < text.index("Tray hydraulics (sieve trays)") < text.index("Assumptions")


def test_distillation_docs_first_example_output():
    # docs/user-guide/equipment/distillation_column.md: the first example and the summary printed under it.
    page = pathlib.Path(__file__).resolve().parents[1] / "docs/user-guide/equipment/distillation_column.md"
    text = page.read_text(encoding="utf-8")
    code = re.search(r"```python\n(.*?)```", text, re.S).group(1)
    shown = re.search(r"```text\n(.*?)```", text, re.S).group(1)
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        exec(compile(code, str(page), "exec"), {})
    assert out.getvalue() == shown
    assert "Tray hydraulics (sieve trays)" in shown


def test_distillation_docs_tray_hydraulics_example_output():
    # docs/user-guide/equipment/distillation_column.md, "Tray hydraulics".
    page = pathlib.Path(__file__).resolve().parents[1] / "docs/user-guide/equipment/distillation_column.md"
    section = page.read_text(encoding="utf-8").split("## Tray hydraulics", 1)[1]
    code = re.search(r"```python\n(.*?)```", section, re.S).group(1)
    shown = re.search(r"``` text\n(.*?)```", section, re.S).group(1)
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        exec(compile(code, str(page), "exec"), {})
    assert out.getvalue() == shown
