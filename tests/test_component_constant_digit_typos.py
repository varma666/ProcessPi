"""
Thirteen correlation constants that had a mistyped digit.

A comparison of every component's constants with the printed rows of Perry's
Chemical Engineers' Handbook, 8th ed., Section 2, found thirteen rows where
one constant differs from the book by a swapped, dropped or wrong digit:

    Table 2-153  liquid heat capacity, Cp = C1 + C2 T + C3 T^2 + C4 T^3 + C5 T^4,
                 J/(kmol K), T in K                       (9 compounds)
    Table 2-8    vapour pressure, ln P = C1 + C2/T + C3 ln T + C4 T^C5,
                 P in Pa, T in K                          (4 compounds)

Each row below is the book's row, read from the page given, with the values
the table prints at its own Tmin and Tmax. The book rounds those to five
figures (Cp) and to three and four figures (P at Tmin, P at Tmax).
"""
from math import exp, log

import pytest

from processpi import components
from processpi.units import Temperature

# class: (page, cmpd. no., [C1..C5], Tmin K, Cp(Tmin) x 1E-05, Tmax K, Cp(Tmax) x 1E-05, what was wrong)
LIQUID_CP = {
    "Acetylene": ("2-165", 7, [-122020, 3082.7, -15.895, 0.027732, 0], 192.40, 0.8021, 250.00, 0.8853,
                  "C3 was -15.894, C4 was 0.02773"),
    "_2Butanol": ("2-165", 35, [426790, -3694.6, 13.828, -0.0135, 0], 158.45, 1.3485, 372.90, 2.7190,
                  "C2 was -3694.3"),
    "Pcresol": ("2-166", 61, [259980, -1112.3, 4.9427, -0.0054367, 0], 307.93, 2.2740, 400.00, 2.5794,
                "C4 was -0.0054376"),
    "DibutylEther": ("2-166", 84, [270720, -259.83, 0.95427, 0, 0], 175.30, 2.5450, 450.00, 3.4704,
                     "C3 was 0.95247"),
    "DiisopropylAmine": ("2-166", 100, [98434, 429.04, 0, 0, 0], 275.00, 2.1642, 357.05, 2.5162,
                         "C2 was 429.4"),
    "EthylisopropylEther": ("2-167", 143, [106250, 292.15, 0, 0, 0], 298.15, 1.9335, 326.15, 2.0153,
                            "C1 was 106520"),
    "_2Hexanone": ("2-167", 175, [208250, -107.47, 0.2062, 0.00070293, 0], 217.35, 2.0185, 460.00, 2.7087,
                   "C1 was 208205"),
    "PentanoicAcid": ("2-169", 280, [145050, 28.344, 0.6372, 0, 0], 239.15, 1.8827, 458.95, 2.9228,
                      "C1 was 145080"),
    "PropylMercaptan": ("2-170", 308, [167330, -319.1, 0.8127, 0, 0], 159.95, 1.3708, 340.87, 1.5299,
                        "C1 was 167300"),
}

# class: (page, cmpd. no., [C1..C5], Tmin K, P(Tmin) Pa, Tmax K, P(Tmax) Pa, what was wrong)
VAPOR_PRESSURE = {
    "Pdichlorobenzene": ("2-56", 87, [88.31, -8463.4, -9.6308, 4.5833e-06, 2], 326.14, 1.23e3, 684.75, 4.070e6,
                         "C2 was -8463.5, C4 was 4.58e-06"),
    "DimethylSulfide": ("2-56", 117, [84.39, -5740.6, -9.6454, 1.0073e-05, 2], 174.88, 7.86, 503.04, 5.533e6,
                        "C2 was -5740.2, C4 was 1.01e-05"),
    "Ethylbenzene": ("2-57", 129, [89.063, -7733.7, -9.917, 5.9860e-06, 2], 178.2, 3.91e-3, 617.15, 3.590e6,
                     "C2 was -7733.3, C4 was 5.99e-06"),
    "Fluoroethane": ("2-57", 151, [56.639, -3576.5, -5.5801, 9.8969e-06, 2], 129.95, 8.37, 375.31, 5.006e6,
                     "C2 was -3576.7, C4 was 9.9e-06"),
}


def _cls(name):
    return getattr(components, name)


def _liquid(name, t_k):
    return _cls(name)(temperature=Temperature(t_k, "K"), phase="liquid")


# ----------------------------------------------------------------------
# Table 2-153, liquid heat capacity
# ----------------------------------------------------------------------
@pytest.mark.parametrize("name", sorted(LIQUID_CP))
def test_liquid_cp_constants_are_the_books_row(name):
    row = LIQUID_CP[name][2]
    assert list(_cls(name)._specific_heat_constants) == pytest.approx(row, rel=1e-9, abs=0)


@pytest.mark.parametrize("name", sorted(LIQUID_CP))
def test_liquid_cp_reproduces_the_table_at_tmin_and_tmax(name):
    _, _, row, t_min, cp_min, t_max, cp_max, _ = LIQUID_CP[name]
    mw = float(_cls(name).molecular_weight)
    for t_k, cp_e5 in ((t_min, cp_min), (t_max, cp_max)):
        # Hand calculation with the book's row, J/(kmol K).
        by_hand = sum(c * t_k ** i for i, c in enumerate(row))
        assert by_hand == pytest.approx(cp_e5 * 1e5, rel=5e-5)
        # The component, J/(kg K) = J/(kmol K) / MW.
        got = _liquid(name, t_k).specific_heat().to("J/kgK").value
        assert got * mw == pytest.approx(cp_e5 * 1e5, rel=5e-5)


def test_ethylisopropyl_ether_cp_by_hand():
    # The largest of the nine: C1 = 106,250 was 106,520.
    #   Cp(298.15 K) = 106250 + 292.15 * 298.15 = 106250 + 87104.5
    #                = 193354.5 J/(kmol K)      table: 1.9335E5
    #   / 88.148 kg/kmol = 2193.5 J/(kg K)      (was 2196.6, +0.14 %)
    ether = _liquid("EthylisopropylEther", 298.15)
    assert ether.specific_heat().to("J/kgK").value == pytest.approx(193354.5 / 88.148, rel=1e-6)


# ----------------------------------------------------------------------
# Table 2-8, vapour pressure
# ----------------------------------------------------------------------
@pytest.mark.parametrize("name", sorted(VAPOR_PRESSURE))
def test_vapor_pressure_constants_are_the_books_row(name):
    row = VAPOR_PRESSURE[name][2]
    assert list(_cls(name)._vapor_pressure_constants) == pytest.approx(row, rel=1e-9, abs=0)


@pytest.mark.parametrize("name", sorted(VAPOR_PRESSURE))
def test_vapor_pressure_reproduces_the_table_at_tmin_and_tmax(name):
    _, _, row, t_min, p_min, t_max, p_max, _ = VAPOR_PRESSURE[name]
    c1, c2, c3, c4, c5 = row
    # P at Tmin is printed to three figures, P at Tmax to four.
    for t_k, p_table, rel in ((t_min, p_min, 5e-3), (t_max, p_max, 2e-4)):
        by_hand = exp(c1 + c2 / t_k + c3 * log(t_k) + c4 * t_k ** c5)
        assert by_hand == pytest.approx(p_table, rel=rel)
        got = _cls(name)(temperature=Temperature(t_k, "K")).vapor_pressure().to("Pa").value
        assert got == pytest.approx(p_table, rel=rel)
