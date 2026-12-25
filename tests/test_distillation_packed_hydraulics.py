"""Packed column hydraulics: Robbins pressure drop, Kister and Gill flood pressure drop, packing factors.

Source (read on the page, see processpi/equipment/distillation/packing.py):
Perry's Chemical Engineers' Handbook, 8th ed., Section 14, pp. 14-57 to 14-63:
eqs. (14-139), (14-141), (14-142), (14-145) to (14-151), Tables 14-13 and
14-14, Example 13. Unit conversions: Table 1-5, p. 1-12.

The book's units are inches of water per foot of packing, lb/(h ft2),
lb/ft3, cP and 1/ft; the tests check the correlations in those units first
and then through the SI functions.
"""

import contextlib
import io
import math
import pathlib
import re

import pytest

from processpi.components import Benzene, Toluene
from processpi.equipment import DistillationColumn, DistillationEngine
from processpi.streams import MaterialStream
from processpi.units import Density, Length, MassFlowRate, MolarFlowRate, Pressure, Temperature, Viscosity

DOCS_PAGE = pathlib.Path(__file__).resolve().parents[1] / "docs/user-guide/equipment/packed_column.md"

# Perry Example 13 (pp. 14-62, 14-63): air and water through 2-inch metal Pall rings.
EX13 = dict(G=1500.0, L=9000.0, rho_g=0.074, rho_l=62.4, mu_cp=1.0, fp_ft=27.0, fpd_ft=24.0)
# The same in SI: the book gives 2.03 and 12.20 kg/(s m2); 0.074 and 62.4 lb/ft3 are 1.185 and 999.6 kg/m3.
EX13_SI = dict(gas=2.03, liquid=12.20, rho_g=1.185, rho_l=999.6, mu=1.0e-3)


def pk():
    from processpi.equipment.distillation import packing
    return packing


def packed_engine(**inputs):
    from processpi.equipment import PackedColumnEngine
    return PackedColumnEngine(**inputs)


def bed(**changes):
    """The Example 13 bed in SI, 1 m2 of cross section unless a sizing basis is given."""
    args = dict(gas_mass_flow=EX13_SI["gas"], liquid_mass_flow=EX13_SI["liquid"], gas_density=EX13_SI["rho_g"],
                liquid_density=EX13_SI["rho_l"], liquid_viscosity=EX13_SI["mu"], packing_factor=89.0,
                dry_packing_factor=79.0, pressure=101325.0)
    args.update(changes)
    if not any(args.get(k) is not None for k in ("diameter", "flood_fraction", "pressure_drop")):
        args["diameter"] = math.sqrt(4.0 / math.pi)
    return pk().packed_bed_hydraulics(**args)


def bt_column_engine(**specs):
    feed = MaterialStream("Feed", composition={"Benzene": 0.4, "Toluene": 0.6}, molar_flow=MolarFlowRate(100, "kmol/h"),
                          temperature=Temperature(95, "C"), pressure=Pressure(1.01325, "bar"))
    model = DistillationEngine(name="T-101")
    model.fit(feed=feed, components=[Benzene(), Toluene()], light_key="Benzene", heavy_key="Toluene",
              distillate_lk_fraction=0.97, bottoms_lk_fraction=0.02, **specs)
    model.run()
    return model


# ----------------------------------------------------------------------
# Units
# ----------------------------------------------------------------------
def test_unit_conversions_against_the_book():
    p = pk()
    # Perry Table 1-5: foot 0.3048 m, pound-mass 0.4535923 kg, inch of water (39.2 F) 249.082 N/m2.
    # lb/ft3: 0.4535923 / 0.3048^3 = 0.4535923 / 0.0283168 = 16.0185 kg/m3
    assert p.LB_PER_FT3_KG_M3 == pytest.approx(16.0185, rel=1e-5)
    # lb/(h ft2): 0.4535923 / (3600 x 0.09290304) = 1.35623e-3 kg/(s m2)
    assert p.LB_PER_H_FT2_KG_S_M2 == pytest.approx(1.35623e-3, rel=1e-5)
    # in H2O per ft: 249.082 / 0.3048 = 817.198 Pa/m
    assert p.IN_H2O_PER_FT_PA_M == pytest.approx(817.198, rel=1e-6)
    # Example 13 gives both units: 1500 lb/(h ft2) = 2.03 kg/(s m2), 9000 = 12.20.
    assert 1500.0 * p.LB_PER_H_FT2_KG_S_M2 == pytest.approx(2.03, abs=0.005)
    assert 9000.0 * p.LB_PER_H_FT2_KG_S_M2 == pytest.approx(12.20, abs=0.01)
    # Perry p. 14-59: inches H2O/ft x 83.3 = mm H2O/m; a mm of water is 249.082 / 25.4 = 9.8064 Pa.
    assert p.IN_H2O_PER_FT_PA_M == pytest.approx(83.3 * 249.082 / 25.4, rel=1e-3)


# ----------------------------------------------------------------------
# Robbins pressure drop, book units
# ----------------------------------------------------------------------
def test_robbins_example_13_in_the_books_units():
    """
    Perry Example 13: G = 1500 and L = 9000 lb/(h ft2), rho_G = 0.074 and
    rho_L = 62.4 lb/ft3, mu_L = 1.0 cP, F_pd = 24 1/ft. The book gets
    F_LG = 0.207, F_s = 1.53, G_f = 1653, L_f = 9859, L_f/G_f = 5.96, and reads
    0.40 in H2O/ft off the Robbins chart (Fig. 14-58); the GPDC chart gives it
    0.38 for the same case.

    By hand with the book's rounded factors:
        dP_d = 7.4e-8 x 1653^2 x 10^(2.7e-5 x 9859) = 0.20220 x 1.84584 = 0.37322
        dP_L = 0.4 x (9859 / 20000)^0.1 x 0.37322^4 = 0.4 x 0.93171 x 0.019404 = 0.00723
        dP_t = 0.37322 + 0.00723 = 0.38046 in H2O/ft
    The equations give 0.381: 4.8 % below the book's chart reading of 0.40,
    and the 0.38 of the GPDC.
    """
    p = pk()
    assert p.flow_parameter(EX13["L"], EX13["G"], EX13["rho_g"], EX13["rho_l"]) == pytest.approx(0.207, abs=0.0005)
    g_f, l_f = p.robbins_loading_factors_us(EX13["G"], EX13["L"], EX13["rho_g"], EX13["rho_l"], EX13["mu_cp"], EX13["fpd_ft"])
    # F_s = 1500 / (0.074^0.5 x 3600) = 1.5317; the book rounds it to 1.53 before G_f = 986 x 1.53 x 1.0954 = 1653.
    assert g_f / (986.0 * math.sqrt(24.0 / 20.0)) == pytest.approx(1.53, abs=0.005)
    assert g_f == pytest.approx(1653.0, rel=1e-3)
    assert g_f == pytest.approx(986.0 * 1.5317 * 1.09545, rel=1e-5)
    # L_f = 9000 x (62.4 / 62.4) x (24 / 20)^0.5 x 1.0^0.1 = 9000 x 1.09545 = 9859.0
    assert l_f == pytest.approx(9859.0, abs=0.05)
    assert l_f / g_f == pytest.approx(5.96, abs=0.005)

    dry, liquid, total = p.robbins_pressure_drop_us(1653.0, 9859.0)
    assert dry == pytest.approx(0.37322, abs=1e-5)
    assert liquid == pytest.approx(0.00723, abs=1e-5)
    assert total == pytest.approx(0.38046, abs=1e-5)
    # With unrounded factors the total is 0.3811.
    total = p.robbins_pressure_drop_us(g_f, l_f)[2]
    assert total == pytest.approx(0.3811, abs=1e-4)
    assert total == pytest.approx(0.40, rel=0.05)      # the book's reading of Fig. 14-58
    assert total == pytest.approx(0.38, abs=0.005)     # the book's reading of the GPDC, Fig. 14-55


def test_robbins_example_13_in_si():
    """
    The same case through the SI function, with the book's SI figures:
    2.03 and 12.20 kg/(s m2), 1.185 and 999.6 kg/m3, 1 mPa s, and the dry
    packing factor of 50 mm metal Pall rings from Table 14-13, 79 1/m.

    By hand: G = 2.03 / 1.35623e-3 = 1496.8 and L = 12.20 / 1.35623e-3 = 8995.5 lb/(h ft2);
    rho_G = 1.185 / 16.0185 = 0.07398 and rho_L = 62.40 lb/ft3; F_pd = 79 x 0.3048 = 24.079 1/ft;
    F_s = 1496.8 / (0.07398^0.5 x 3600) = 1.5287; G_f = 986 x 1.5287 x (24.079 / 20)^0.5 = 1653.8;
    L_f = 8995.5 x 1.0000 x 1.09725 = 9869.9;
    dP_d = 7.4e-8 x 1653.8^2 x 10^(2.7e-5 x 9869.9) = 0.20240 x 1.84709 = 0.37386;
    dP_L = 0.4 x 0.93181 x 0.37386^4 = 0.00728; dP_t = 0.38114 in H2O/ft = 0.38114 x 817.198 = 311.47 Pa/m.
    """
    p = pk()
    r = p.robbins_pressure_drop(EX13_SI["gas"], EX13_SI["liquid"], EX13_SI["rho_g"], EX13_SI["rho_l"], EX13_SI["mu"], 79.0)
    assert r["gas_loading_factor"] == pytest.approx(1653.8, abs=0.1)
    assert r["liquid_loading_factor"] == pytest.approx(9869.9, abs=0.1)
    assert r["total_in_h2o_per_ft"] == pytest.approx(0.38114, abs=2e-5)
    assert r["total"] == pytest.approx(311.47, abs=0.02)
    assert r["dry"] == pytest.approx(0.37386 * 817.198, abs=0.02)
    assert r["liquid"] == pytest.approx(0.00728 * 817.198, abs=0.01)
    assert r["total"] == pytest.approx(r["dry"] + r["liquid"], rel=1e-12)
    # The book's unit and SI agree: 311.47 Pa/m / 817.198 = 0.38114 in H2O/ft = 31.76 mm H2O/m.
    assert r["total"] / p.IN_H2O_PER_FT_PA_M == pytest.approx(r["total_in_h2o_per_ft"], rel=1e-12)
    assert r["total_in_h2o_per_ft"] == pytest.approx(0.40, rel=0.05)
    # Same result from the engine's bed function at 1 m2 (mass velocity = mass flow).
    h = bed()
    assert h["pressure_drop"] == pytest.approx(r["total"], rel=1e-12)
    assert h["gas_mass_velocity"] == pytest.approx(2.03, rel=1e-12)


def test_robbins_loading_factor_variants():
    p = pk()
    args = (1500.0, 9000.0, 0.15, 50.0, 0.5)   # G, L lb/(h ft2); rho_G, rho_L lb/ft3; mu_L cP
    # Eqs. (14-148), (14-149), F_pd = 24:
    #   F_s = 1500 / (0.15^0.5 x 3600) = 1.07583; G_f = 986 x 1.07583 x 1.09545 = 1162.01
    #   L_f = 9000 x (62.4 / 50) x 1.09545 x 0.5^0.1 = 9000 x 1.248 x 1.09545 x 0.93303 = 11480.1
    g_f, l_f = p.robbins_loading_factors_us(*args, 24.0)
    assert g_f == pytest.approx(1162.01, abs=0.01)
    assert l_f == pytest.approx(11480.1, abs=0.1)
    # Eq. (14-150), above atmospheric pressure: G_f x 10^(0.3 x 0.15) = 1162.01 x 1.10917 = 1288.87
    g_hp, l_hp = p.robbins_loading_factors_us(*args, 24.0, above_atmospheric=True)
    assert g_hp == pytest.approx(1288.87, abs=0.01)
    assert l_hp == l_f
    # Eq. (14-151a), F_pd = 300 > 200: viscosity to the power 0.2.
    #   L_f = 9000 x 1.248 x (300 / 20)^0.5 x 0.5^0.2 = 11232 x 3.87298 x 0.87055 = 37870.1
    g_big, l_big = p.robbins_loading_factors_us(*args, 300.0)
    assert l_big == pytest.approx(37870.1, abs=0.1)
    assert g_big == pytest.approx(986.0 * 1.07583 * 3.87298, rel=1e-5)
    # Eq. (14-151b), F_pd = 10 < 15: (20 / F_pd)^0.5 in the liquid factor only.
    #   L_f = 11232 x (20 / 10)^0.5 x 0.93303 = 14820.7; G_f = 986 x 1.07583 x (10 / 20)^0.5 = 750.08
    g_small, l_small = p.robbins_loading_factors_us(*args, 10.0)
    assert l_small == pytest.approx(14820.7, abs=0.1)
    assert g_small == pytest.approx(750.08, abs=0.01)
    # The SI function switches to eq. (14-150) above one atmosphere, and not at or below it.
    base = p.robbins_pressure_drop(2.0, 5.0, 2.4, 800.0, 5e-4, 79.0, pressure=101325.0)
    none = p.robbins_pressure_drop(2.0, 5.0, 2.4, 800.0, 5e-4, 79.0)
    high = p.robbins_pressure_drop(2.0, 5.0, 2.4, 800.0, 5e-4, 79.0, pressure=150000.0)
    assert base == none
    factor = 10.0 ** (0.3 * 2.4 / p.LB_PER_FT3_KG_M3)
    assert high["gas_loading_factor"] == pytest.approx(base["gas_loading_factor"] * factor, rel=1e-12)
    assert high["dry"] == pytest.approx(base["dry"] * factor ** 2, rel=1e-12)


def test_robbins_without_liquid_and_trends():
    p = pk()
    # No liquid: L_f = 0, so dP_d = C3 G_f^2 and the liquid term is zero.
    # G_f = 2000: 7.4e-8 x 4e6 = 0.296 in H2O/ft.
    dry, liquid, total = p.robbins_pressure_drop_us(2000.0, 0.0)
    assert dry == pytest.approx(0.296, rel=1e-12)
    assert liquid == 0.0 and total == dry
    # Square law in the gas rate when dry.
    assert p.robbins_pressure_drop_us(4000.0, 0.0)[2] == pytest.approx(4.0 * 0.296, rel=1e-12)
    assert p.robbins_pressure_drop_us(0.0, 5000.0) == (0.0, 0.0, 0.0)
    # Rising with the gas rate and with the liquid rate.
    gas_series = [p.robbins_pressure_drop_us(g, 9859.0)[2] for g in (400.0, 800.0, 1653.0, 2500.0, 4000.0)]
    assert gas_series == sorted(gas_series) and len(set(gas_series)) == 5
    liquid_series = [p.robbins_pressure_drop_us(1653.0, l)[2] for l in (0.0, 2000.0, 9859.0, 30000.0, 100000.0)]
    assert liquid_series == sorted(liquid_series) and len(set(liquid_series)) == 5
    # The liquid term matters only near flood: 2 % of the total at the Example 13 load, most of it at 3 x the gas.
    dry, liquid, total = p.robbins_pressure_drop_us(1653.0, 9859.0)
    assert liquid / total == pytest.approx(0.019, abs=0.001)
    dry, liquid, total = p.robbins_pressure_drop_us(3.0 * 1653.0, 9859.0)
    assert liquid > dry
    # SI: same trends at fixed liquid.
    si = [p.robbins_pressure_drop(g, 12.2, 1.185, 999.6, 1e-3, 79.0)["total"] for g in (0.5, 1.0, 2.03, 3.0)]
    assert si == sorted(si)
    # A more viscous liquid and a lighter liquid both raise the liquid loading factor.
    assert p.robbins_pressure_drop(2.03, 12.2, 1.185, 999.6, 5e-3, 79.0)["total"] > si[2]
    assert p.robbins_pressure_drop(2.03, 12.2, 1.185, 700.0, 1e-3, 79.0)["total"] > si[2]
    # Loads far beyond any bed give an infinite pressure drop, not an error.
    assert p.robbins_pressure_drop_us(1e6, 1e9)[2] == math.inf


# ----------------------------------------------------------------------
# Flood pressure drop and flood point
# ----------------------------------------------------------------------
def test_kister_gill_flood_pressure_drop():
    p = pk()
    # Eq. (14-142) for the Example 13 packing: 0.12 x 27^0.7 = 0.12 x 10.0451 = 1.2054 in H2O/ft.
    assert p.kister_gill_flood_pressure_drop_us(27.0) == pytest.approx(1.2054, abs=1e-4)
    # Perry p. 14-58: above F_p = 60 1/ft the result is "well in excess of the upper pressure drop
    # curve" of the GPDC, which is 1.5 in H2O/ft: 0.12 x 60^0.7 = 0.12 x 17.567 = 2.108.
    assert p.kister_gill_flood_pressure_drop_us(60.0) == pytest.approx(2.108, abs=1e-3)
    assert p.kister_gill_flood_pressure_drop_us(60.0) > 1.5
    # SI, with the table's 89 1/m: 89 x 0.3048 = 27.127 1/ft; 0.12 x 27.127^0.7 = 1.2094 in H2O/ft
    # = 1.2094 x 817.198 = 988.3 Pa/m.
    assert p.flood_pressure_drop(89.0) == pytest.approx(988.3, abs=0.1)
    assert p.flood_pressure_drop(27.0 / 0.3048) == pytest.approx(1.2054 * 817.198, rel=1e-4)
    # Power 0.7 of the packing factor.
    assert p.flood_pressure_drop(178.0) == pytest.approx(2.0 ** 0.7 * p.flood_pressure_drop(89.0), rel=1e-12)
    with pytest.raises(ValueError):
        p.kister_gill_flood_pressure_drop_us(0.0)


def test_flood_point_is_where_robbins_reaches_the_flood_pressure_drop():
    p = pk()
    h = bed()
    ratio = EX13_SI["liquid"] / EX13_SI["gas"]
    g_flood = h["flood_velocity"] * EX13_SI["rho_g"]
    at_flood = p.robbins_pressure_drop(g_flood, ratio * g_flood, EX13_SI["rho_g"], EX13_SI["rho_l"], EX13_SI["mu"], 79.0,
                                       pressure=101325.0)
    assert at_flood["total"] == pytest.approx(h["flood_pressure_drop"], rel=1e-10)
    assert h["flood_pressure_drop"] == pytest.approx(988.3, abs=0.1)
    assert g_flood == pytest.approx(
        p.flood_gas_mass_velocity(ratio, EX13_SI["rho_g"], EX13_SI["rho_l"], EX13_SI["mu"], 89.0, 79.0, 101325.0), rel=1e-12)
    # Example 13 runs at 311.5 of 988.3 Pa/m: 31.5 % of the flood pressure drop, 71.7 % of the flood velocity.
    assert h["pressure_drop_fraction"] == pytest.approx(311.47 / 988.3, abs=1e-3)
    assert h["flood_fraction"] == pytest.approx(h["gas_velocity"] / h["flood_velocity"], rel=1e-12)
    assert h["flood_fraction"] == pytest.approx(0.717, abs=0.001)
    assert h["flood_velocity"] == pytest.approx(2.389, abs=0.001)
    # Eq. (14-139): maximum operational capacity at 0.95 of the flood velocity.
    assert h["moc_velocity"] == pytest.approx(0.95 * h["flood_velocity"], rel=1e-12)
    assert h["flooded"] is False and h["warnings"] == []
    # The flood velocity belongs to the liquid-to-gas ratio, not to the diameter.
    assert bed(diameter=0.8)["flood_velocity"] == pytest.approx(h["flood_velocity"], rel=1e-12)
    # More liquid per unit of gas floods earlier; a packing with a higher factor floods earlier.
    assert bed(liquid_mass_flow=2.0 * EX13_SI["liquid"])["flood_velocity"] < h["flood_velocity"]
    assert bed(packing_factor=183.0, dry_packing_factor=174.0)["flood_velocity"] < h["flood_velocity"]


def test_sizing_by_flood_fraction_and_by_pressure_drop():
    by_flood = bed(flood_fraction=0.7)
    assert by_flood["flood_fraction"] == pytest.approx(0.7, rel=1e-12)
    assert by_flood["area"] == pytest.approx(math.pi * by_flood["diameter"] ** 2 / 4.0, rel=1e-12)
    assert by_flood["gas_mass_velocity"] == pytest.approx(EX13_SI["gas"] / by_flood["area"], rel=1e-12)
    # 71.7 % of flood needs 1 m2 (see above), so 70 % needs 1 x 0.717 / 0.7 = 1.0245 m2: 1.142 m.
    assert by_flood["area"] == pytest.approx(1.0245, abs=5e-4)
    assert by_flood["diameter"] == pytest.approx(1.142, abs=0.001)
    # Rating that diameter gives the same bed.
    rated = bed(diameter=by_flood["diameter"])
    for key in ("pressure_drop", "flood_fraction", "gas_velocity", "flood_velocity"):
        assert rated[key] == pytest.approx(by_flood[key], rel=1e-9)
    # A higher approach to flood: a smaller column and a higher pressure drop.
    tight = bed(flood_fraction=0.85)
    assert tight["diameter"] < by_flood["diameter"]
    assert tight["pressure_drop"] > by_flood["pressure_drop"]
    # Twice the flows at the same approach: twice the area, the same pressure drop.
    double = bed(gas_mass_flow=2.0 * EX13_SI["gas"], liquid_mass_flow=2.0 * EX13_SI["liquid"], flood_fraction=0.7)
    assert double["area"] == pytest.approx(2.0 * by_flood["area"], rel=1e-9)
    assert double["pressure_drop"] == pytest.approx(by_flood["pressure_drop"], rel=1e-9)

    by_drop = bed(pressure_drop=400.0)
    assert by_drop["pressure_drop"] == pytest.approx(400.0, rel=1e-10)
    assert bed(diameter=by_drop["diameter"])["pressure_drop"] == pytest.approx(400.0, rel=1e-9)
    assert bed(pressure_drop=200.0)["diameter"] > by_drop["diameter"]
    # Sizing for the flood pressure drop is sizing for 100 % of flood.
    at_flood = bed(pressure_drop=by_flood["flood_pressure_drop"])
    assert at_flood["flood_fraction"] == pytest.approx(1.0, rel=1e-9)


def test_bed_without_liquid():
    # Dry bed, 2.03 kg/(s m2) of air: G = 1496.8 lb/(h ft2), F_s = 1.5287, G_f = 1653.8 (as above);
    # dP = 7.4e-8 x 1653.8^2 = 0.20240 in H2O/ft = 165.4 Pa/m.
    h = bed(liquid_mass_flow=0.0)
    assert h["pressure_drop"] == pytest.approx(165.4, abs=0.1)
    assert h["liquid_pressure_drop"] == 0.0
    assert h["dry_pressure_drop"] == h["pressure_drop"]
    assert h["flow_parameter"] == 0.0
    # No liquid, no flood point.
    assert h["flood_velocity"] is None and h["flood_fraction"] is None and h["moc_velocity"] is None
    assert h["flood_pressure_drop"] == pytest.approx(988.3, abs=0.1)
    with pytest.raises(ValueError, match="no flood point"):
        bed(liquid_mass_flow=0.0, flood_fraction=0.7)
    # It can still be sized for a pressure drop: 165.4 Pa/m needs the same 1 m2.
    sized = bed(liquid_mass_flow=0.0, pressure_drop=h["pressure_drop"])
    assert sized["area"] == pytest.approx(1.0, rel=1e-9)
    # The irrigated bed has the higher pressure drop.
    assert bed()["pressure_drop"] > h["pressure_drop"]


def test_bed_warnings():
    # Above 3 bar absolute (Perry p. 14-61).
    w = bed(pressure=5.0e5, gas_density=5.9)["warnings"]
    assert any("above 3 bar absolute" in x for x in w)
    # Flow parameter above 0.3: 4 x the liquid gives 0.83.
    h = bed(liquid_mass_flow=4.0 * EX13_SI["liquid"], flood_fraction=0.5)
    assert h["flow_parameter"] == pytest.approx(4.0 * 0.2069, abs=0.001)
    assert any("only been tested with air-water" in x for x in h["warnings"])
    # 25 mm ceramic Raschig rings: F_p = 587 1/m = 179 1/ft, above 60 1/ft.
    w = bed(packing_factor=587.0, dry_packing_factor=492.0, flood_fraction=0.5)["warnings"]
    assert any("above 60 1/ft" in x for x in w)
    # A column too small for the load floods.
    h = bed(diameter=0.9)
    assert h["flooded"] is True and h["pressure_drop_fraction"] > 1.0 and h["flood_fraction"] > 1.0
    assert any("the bed floods" in x for x in h["warnings"])
    # Between 95 and 100 % of flood: above the maximum operational capacity.
    h = bed(flood_fraction=0.97)
    assert h["flooded"] is False
    assert any("maximum operational capacity" in x for x in h["warnings"])
    assert bed(flood_fraction=0.9)["warnings"] == []


def test_bed_input_errors():
    for changes in (dict(diameter=1.0, flood_fraction=0.7), dict(flood_fraction=0.7, pressure_drop=300.0),
                    dict(gas_mass_flow=0.0), dict(liquid_mass_flow=-1.0), dict(gas_density=0.0),
                    dict(liquid_density=1.0), dict(liquid_viscosity=0.0), dict(packing_factor=0.0),
                    dict(dry_packing_factor=-5.0), dict(diameter=0.0), dict(flood_fraction=0.0),
                    dict(flood_fraction=1.2), dict(pressure_drop=0.0), dict(pressure=0.0)):
        with pytest.raises(ValueError):
            bed(**changes)
    with pytest.raises(ValueError):
        pk().packed_bed_hydraulics(2.0, 12.0, 1.2, 1000.0, 1e-3, 89.0, 79.0)   # no sizing basis


# ----------------------------------------------------------------------
# Packing factors
# ----------------------------------------------------------------------
def test_packing_table_against_the_book():
    p = pk()
    # Example 13: "2-inch metal Pall rings ... F_p = 27 1/ft. For Robbins, F_pd = 24 1/ft".
    # Table 14-13 prints 89 and 79 1/m for 50 mm metal Pall rings: 89 x 0.3048 = 27.1, 79 x 0.3048 = 24.1.
    row = p.find_packing("Pall rings, metal, 50 mm")
    assert (row.packing_factor, row.dry_packing_factor, row.kind, row.table) == (89.0, 79.0, "random", "14-13")
    assert row.packing_factor * p.FOOT_M == pytest.approx(27.0, abs=0.2)
    assert row.dry_packing_factor * p.FOOT_M == pytest.approx(24.0, abs=0.1)
    assert row.source == "Perry 8th ed. Table 14-13"
    # Fig. 14-57: 1 in metal Pall rings "Basis: Fp = 56"; Sulzer BX "Basis Fp = 21" (1/ft).
    assert p.find_packing("Pall rings, metal, 25 mm").packing_factor * p.FOOT_M == pytest.approx(56.0, abs=0.3)
    assert p.find_packing("Sulzer BX, wire mesh, BX").packing_factor * p.FOOT_M == pytest.approx(21.0, abs=0.1)
    # Rows read again from the printed tables (F_p, F_pd in 1/m).
    for name, fp, fpd in (
        ("Pall rings, metal, 16 mm", 256, 262), ("Pall rings, metal, 90 mm", 59, 46),
        ("Metal Intalox (IMTP), metal, 40 mm", 79, 85), ("Nutter rings, metal, #3.0", 43, 36),
        ("Cascade mini-rings (CMR), metal, #4", 33, 32), ("Raschig rings (1/16 in wall), metal, 50 mm", 187, 223),
        ("Berl saddles, ceramic, 13 mm", 790, 900), ("Intalox saddles, ceramic, 75 mm", 72, 66),
        ("Raschig rings, ceramic, 13 mm", 1900, 1705), ("Pall rings, plastic, 90 mm", 56, 39),
        ("Super Intalox, plastic, 50 mm", 92, 85), ("Cascade mini-rings (CMR), plastic, #3A", 39, 33),
        ("Tri-Packs (Hacketten), plastic, #2", 39, 43), ("Flexipac, metal, 1Y", 98, 105),
        ("Flexipac, metal, 4Y", 23, 10.5),
    ):
        row = p.find_packing(name)
        assert (row.packing_factor, row.dry_packing_factor) == (fp, fpd), name
    assert p.find_packing("Flexipac, metal, 2Y").kind == "structured"
    assert p.find_packing("Flexipac, metal, 2Y").table == "14-14"


def test_packing_table_lookup():
    p = pk()
    names = p.list_packings()
    assert len(names) == len(p.PACKINGS) == 46
    assert len(set(names)) == 46
    assert all(row.packing_factor > 0 and row.dry_packing_factor > 0 for row in p.PACKINGS)
    assert {row.kind for row in p.PACKINGS} == {"random", "structured"}
    assert sum(row.kind == "structured" for row in p.PACKINGS) == 5
    # Case, spaces and commas do not matter; the size does.
    assert p.find_packing("pall rings metal 50mm") is p.find_packing("Pall rings, metal, 50 mm")
    assert p.find_packing("PALL RINGS, METAL, 25 MM").packing_factor == 183.0
    assert p.find_packing("Nutter rings, metal, #1.5") is not p.find_packing("Nutter rings, metal, #1")
    with pytest.raises(ValueError, match="not in the table"):
        p.find_packing("Pall rings, metal, 51 mm")
    from processpi.equipment.distillation import find_packing, list_packings
    assert list_packings() == names and find_packing(names[0]) is p.PACKINGS[0]


# ----------------------------------------------------------------------
# The engine
# ----------------------------------------------------------------------
def engine_inputs(**changes):
    inputs = dict(gas_mass_flow=MassFlowRate(EX13_SI["gas"], "kg/s"), liquid_mass_flow=MassFlowRate(EX13_SI["liquid"], "kg/s"),
                  gas_density=Density(EX13_SI["rho_g"], "kg/m3"), liquid_density=Density(EX13_SI["rho_l"], "kg/m3"),
                  liquid_viscosity=Viscosity(1.0, "cP"), pressure=Pressure(1, "atm"),
                  packing="Pall rings, metal, 50 mm", flood_fraction=0.7)
    inputs.update(changes)
    return {k: v for k, v in inputs.items() if v is not None}


def test_engine_fit_run_results():
    model = packed_engine(name="T-201")
    assert model.fit(**engine_inputs(bed_height=Length(6, "m"))) is model
    assert model.summary() is None
    r = model.run()
    assert model.results() is r
    expected = bed(flood_fraction=0.7)
    assert r["name"] == "T-201"
    assert r["packing"] == "Pall rings, metal, 50 mm" and r["packing_kind"] == "random"
    assert r["packing_source"] == "Perry 8th ed. Table 14-13"
    assert (r["packing_factor"], r["dry_packing_factor"]) == (89.0, 79.0)
    assert r["diameter"].value == pytest.approx(expected["diameter"], rel=1e-12)
    assert r["area"].value == pytest.approx(expected["area"], rel=1e-12)
    assert r["gas_velocity"].value == pytest.approx(expected["gas_velocity"], rel=1e-12)
    assert r["flood_velocity"].value == pytest.approx(expected["flood_velocity"], rel=1e-12)
    assert r["moc_velocity"].value == pytest.approx(0.95 * expected["flood_velocity"], rel=1e-12)
    for key in ("f_factor", "gas_mass_velocity", "liquid_mass_velocity", "flow_parameter", "gas_loading_factor",
                "liquid_loading_factor", "dry_pressure_drop", "liquid_pressure_drop", "pressure_drop",
                "pressure_drop_in_h2o_per_ft", "flood_pressure_drop", "pressure_drop_fraction", "flood_fraction"):
        assert r[key] == pytest.approx(expected[key], rel=1e-12), key
    assert r["flood_fraction"] == pytest.approx(0.7)
    assert r["flooded"] is False and r["warnings"] == []
    assert r["sized_by"] == "sized for 70 % of flood"
    assert r["gas_mass_flow"].value == pytest.approx(2.03) and r["liquid_viscosity"].value == pytest.approx(1.0e-3)
    assert r["pressure"].value == pytest.approx(101325.0)
    # Bed pressure drop: 291.5 Pa/m x 6 m = 1.749 kPa.
    assert r["bed_height"].value == pytest.approx(6.0)
    assert r["bed_pressure_drop"].value == pytest.approx(6.0 * r["pressure_drop"], rel=1e-12)
    assert r["bed_pressure_drop"].value == pytest.approx(1749.0, abs=1.0)
    assert r.get("missing", 1) == 1
    assert any("eq. (14-148)" in a for a in r["assumptions"])
    # Plain SI numbers give the same.
    plain = packed_engine(gas_mass_flow=2.03, liquid_mass_flow=12.20, gas_density=1.185, liquid_density=999.6,
                          liquid_viscosity=1.0e-3, pressure=101325.0, packing="Pall rings, metal, 50 mm",
                          flood_fraction=0.7).run()
    assert plain["diameter"].value == pytest.approx(r["diameter"].value, rel=1e-12)
    assert plain["name"] == "PackedColumn" and "bed_height" not in plain.data


def test_engine_sizing_bases_and_packing_inputs():
    by_name = packed_engine(**engine_inputs()).run()
    by_factors = packed_engine(**engine_inputs(packing=None, packing_factor=89.0, dry_packing_factor=79.0)).run()
    assert by_factors["diameter"].value == pytest.approx(by_name["diameter"].value, rel=1e-12)
    assert by_factors["packing"] == "user-given packing factors" and by_factors["packing_source"] == "given"
    rated = packed_engine(**engine_inputs(flood_fraction=None, diameter=Length(1000, "mm"))).run()
    assert rated["diameter"].value == pytest.approx(1.0) and rated["sized_by"] == "given"
    assert rated["pressure_drop"] == pytest.approx(bed(diameter=1.0)["pressure_drop"], rel=1e-12)
    by_drop = packed_engine(**engine_inputs(flood_fraction=None, pressure_drop=400.0)).run()
    assert by_drop["pressure_drop"] == pytest.approx(400.0, rel=1e-10)
    assert by_drop["sized_by"] == "sized for 400 Pa/m"
    # No pressure: read as atmospheric or below, and said so.
    no_p = packed_engine(**engine_inputs(pressure=None)).run()
    assert no_p["pressure"] is None
    assert no_p["diameter"].value == pytest.approx(by_name["diameter"].value, rel=1e-12)
    assert any("No pressure given" in a for a in no_p["assumptions"])
    # Above one atmosphere eq. (14-150) raises the gas loading factor: a larger column for the same approach.
    high = packed_engine(**engine_inputs(pressure=Pressure(2, "bar"), gas_density=2.35)).run()
    assert any("eq. (14-150)" in a for a in high["assumptions"])
    same_density = packed_engine(**engine_inputs(pressure=Pressure(1, "atm"), gas_density=2.35)).run()
    assert high["diameter"].value > same_density["diameter"].value
    # A structured packing from Table 14-14.
    structured = packed_engine(**engine_inputs(packing="Flexipac, metal, 2Y")).run()
    assert structured["packing_kind"] == "structured" and structured["packing_source"] == "Perry 8th ed. Table 14-14"
    assert structured["diameter"].value < by_name["diameter"].value   # F_p 49 against 89 1/m


def test_engine_summary():
    model = packed_engine(name="T-201", **engine_inputs(bed_height=6.0))
    r = model.run()
    text = model.summary()
    assert text == r.summary()
    for fragment in ("PACKED COLUMN HYDRAULICS: T-201", "Pall rings, metal, 50 mm (random; Perry 8th ed. Table 14-13)",
                     "F_p 89 1/m, dry F_pd 79 1/m", "(sized for 70 % of flood)", "Pressure drop (Robbins)",
                     "Flooding (Kister and Gill flood pressure drop)", "70.0 % of flood", "(95 % of flood)",
                     "over 6 m of packing", "Assumptions"):
        assert fragment in text, fragment
    assert f"{r['diameter'].value:.3f} m" in text
    assert f"{r['pressure_drop']:.1f} Pa/m" in text
    assert "Warnings" not in text and "(FLOODS)" not in text
    flooded = packed_engine(**engine_inputs(flood_fraction=None, diameter=0.9))
    flooded.run()
    assert "(FLOODS)" in flooded.summary() and "Warnings" in flooded.summary()
    dry = packed_engine(**engine_inputs(liquid_mass_flow=0.0, flood_fraction=None, diameter=1.0))
    dry.run()
    assert "not defined (no liquid)" in dry.summary()


def test_engine_takes_the_loads_of_a_distillation_column():
    column = bt_column_engine()
    d = column.results().data
    before = column.summary()
    for section, liquid_key, vapour_key, temperature_key in (
        ("top", "L_rectifying", "V_rectifying", "condenser"), ("bottom", "L_stripping", "V_stripping", "reboiler"),
    ):
        r = packed_engine(name=f"T-101 {section}", column=column, section=section,
                          packing="Pall rings, metal, 50 mm", flood_fraction=0.7).run()
        hyd = d["hydraulics"][section]
        # The same densities and the same flow parameter as the tray sizing of that section.
        assert r["gas_density"].value == hyd["vapor_density"].value
        assert r["liquid_density"].value == hyd["liquid_density"].value
        assert r["flow_parameter"] == pytest.approx(hyd["flow_parameter"], rel=1e-12)
        # The same vapour: mass flow / (density x net velocity) is the tray column's net area,
        # its area less the 12 % downcomer.
        net_area = r["gas_mass_flow"].value / (hyd["vapor_density"].value * hyd["net_velocity"].value)
        assert net_area == pytest.approx(hyd["area"].value * (1.0 - 0.12), rel=1e-9)
        assert r["pressure"].value == d["pressure"].value
        assert r["flood_fraction"] == pytest.approx(0.7, rel=1e-12)
        assert any(f"{section} section of T-101" in a for a in r["assumptions"])
        assert 0.1e-3 < r["liquid_viscosity"].value < 0.5e-3
    # Top section by hand: V = (R + 1) D of distillate vapour, L = R D.
    from processpi.equipment.distillation import IdealVLE
    vle = IdealVLE([Benzene(), Toluene()])
    mw = vle.mixture_mw(d["distillate"]["x"]) / 1000.0
    top = packed_engine(column=column, section="top", packing="Pall rings, metal, 50 mm", flood_fraction=0.7).run()
    assert top["gas_mass_flow"].value == pytest.approx(d["internal_flows"]["V_rectifying"].value * mw, rel=1e-12)
    assert top["liquid_mass_flow"].value == pytest.approx(d["internal_flows"]["L_rectifying"].value * mw, rel=1e-12)
    assert top["liquid_viscosity"].value == pytest.approx(
        vle.mixture_liquid_viscosity(d["distillate"]["x"], d["temperatures"]["condenser"].value), rel=1e-12)
    # A designed DistillationColumn works as well as the engine, and the column is left as it was.
    same = packed_engine(column=column.column, section="top", packing="Pall rings, metal, 50 mm", flood_fraction=0.7).run()
    assert same["diameter"].value == top["diameter"].value
    assert column.summary() == before
    # A pressure given with the column replaces the column's.
    vacuum = packed_engine(column=column, section="top", pressure=Pressure(0.5, "bar"),
                           packing="Pall rings, metal, 50 mm", flood_fraction=0.7).run()
    assert vacuum["pressure"].value == pytest.approx(50000.0)


def test_engine_column_errors():
    feed = MaterialStream("Feed", composition={"A": 0.5, "B": 0.5}, molar_flow=MolarFlowRate(100, "kmol/h"),
                          pressure=Pressure(1.01325, "bar"))
    alpha = DistillationColumn(feed=feed, relative_volatility={"A": 2.5, "B": 1.0}, light_key="A", heavy_key="B", q=1.0,
                               light_key_recovery=0.95, heavy_key_recovery=0.95, tray_efficiency=0.7)
    alpha.design()
    with pytest.raises(ValueError, match="relative volatilities"):
        packed_engine(column=alpha, section="top", packing="Pall rings, metal, 50 mm", flood_fraction=0.7).run()
    not_run = DistillationEngine(name="T-9")
    with pytest.raises(ValueError, match="Run the DistillationEngine"):
        packed_engine(column=not_run, section="top", packing="Pall rings, metal, 50 mm", flood_fraction=0.7).run()
    with pytest.raises(TypeError):
        packed_engine(column="T-101", section="top", packing="Pall rings, metal, 50 mm", flood_fraction=0.7).run()
    column = bt_column_engine()
    with pytest.raises(ValueError, match="section"):
        packed_engine(column=column, packing="Pall rings, metal, 50 mm", flood_fraction=0.7)
    with pytest.raises(ValueError, match="section"):
        packed_engine(column=column, section="middle", packing="Pall rings, metal, 50 mm", flood_fraction=0.7)
    with pytest.raises(ValueError, match="not both"):
        packed_engine(column=column, section="top", gas_density=1.2, packing="Pall rings, metal, 50 mm", flood_fraction=0.7)


def test_engine_input_errors():
    with pytest.raises(TypeError, match="unexpected"):
        packed_engine(**engine_inputs(flood_fracton=0.7))
    with pytest.raises(ValueError, match="needs"):
        packed_engine(**engine_inputs(gas_density=None))
    with pytest.raises(ValueError, match="section"):
        packed_engine(**engine_inputs(section="top"))
    with pytest.raises(ValueError, match="not both"):
        packed_engine(**engine_inputs(packing_factor=89.0))
    with pytest.raises(ValueError, match="packing"):
        packed_engine(**engine_inputs(packing=None, packing_factor=89.0))
    with pytest.raises(ValueError, match="not in the table"):
        packed_engine(**engine_inputs(packing="Pall rings, metal, 51 mm"))
    with pytest.raises(ValueError, match="exactly one"):
        packed_engine(**engine_inputs(diameter=1.0))
    with pytest.raises(ValueError, match="exactly one"):
        packed_engine(**engine_inputs(flood_fraction=None))
    with pytest.raises(ValueError, match="dynamic viscosity"):
        packed_engine(**engine_inputs(liquid_viscosity=Viscosity(1.0, "cSt"))).run()
    with pytest.raises(ValueError, match="T-7: flood_fraction"):
        packed_engine(name="T-7", **engine_inputs(flood_fraction=1.5)).run()
    with pytest.raises(ValueError, match="bed_height"):
        packed_engine(**engine_inputs(bed_height=0.0)).run()
    from processpi.equipment import PackedColumnEngine
    with pytest.raises(RuntimeError):
        PackedColumnEngine().run()
    with pytest.raises(RuntimeError):
        PackedColumnEngine().results()
    # fit() again clears the last results.
    model = packed_engine(**engine_inputs())
    model.run()
    model.fit(**engine_inputs(flood_fraction=0.6))
    assert model.summary() is None
    assert model.run()["flood_fraction"] == pytest.approx(0.6)


def test_exports():
    import processpi.equipment as equipment
    import processpi.equipment.distillation as distillation
    for name in ("PackedColumnEngine", "PackedColumnResults"):
        assert name in equipment.__all__ and hasattr(equipment, name)
        assert name in distillation.__all__ and getattr(distillation, name) is getattr(equipment, name)
    assert "list_packings" in distillation.__all__ and "find_packing" in distillation.__all__


# ----------------------------------------------------------------------
# The docs page
# ----------------------------------------------------------------------
def docs_blocks():
    text = DOCS_PAGE.read_text(encoding="utf-8")
    return re.findall(r"```python\n(.*?)```\n+```text\n(.*?)```", text, re.S)


def test_docs_examples_print_what_the_page_shows():
    blocks = docs_blocks()
    assert len(blocks) == 2
    for code, shown in blocks:
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            exec(compile(code, str(DOCS_PAGE), "exec"), {})
        assert out.getvalue() == shown
    assert "0.381 in H2O/ft" in blocks[0][1]


def test_docs_packing_table_is_the_code_table():
    text = DOCS_PAGE.read_text(encoding="utf-8")
    for row in pk().PACKINGS:
        line = f"| `{row.key}` | {row.kind} | {row.packing_factor:g} | {row.dry_packing_factor:g} | {row.table} |"
        assert line in text, line
    assert text.count("| 14-13 |") + text.count("| 14-14 |") == len(pk().PACKINGS)
