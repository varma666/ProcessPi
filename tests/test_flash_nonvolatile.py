"""
Rachford-Rice with a component that does not vaporise (K -> 0) or does not
condense (K -> infinity).

Perry's Chemical Engineers' Handbook, 8th ed., p. 13-15:

    x_i = z_i / (1 + (V/F)(K_i - 1))                          (13-12)
    y_i = K_i z_i / (1 + (V/F)(K_i - 1))                      (13-13)
    f(V/F) = sum_i z_i (1 - K_i) / (1 + (V/F)(K_i - 1)) = 0   (13-14)

For K_i = 0 the term of Eq. (13-14) is z_i / (1 - V/F), and for K_i -> infinity
it is -z_i / (V/F). The hand solutions below put a chosen V/F into Eq. (13-14)
term by term.
"""

from math import inf

import pytest

from processpi.components import Eicosane, Mixture, Nitrogen, Propane
from processpi.equipment import FlashDrum
from processpi.equipment.flash import rachford_rice, split_moles
from processpi.streams import MaterialStream
from processpi.units import MolarFlowRate, Pressure, Temperature


def compositions(z, k, psi):
    """(x, y) from the species split, on a feed of 1 mol."""
    vapor, liquid = split_moles(z, k, psi)
    n_v, n_l = sum(vapor.values()), sum(liquid.values())
    return {i: liquid[i] / n_l for i in z}, {i: vapor[i] / n_v for i in z}


def test_a_non_volatile_component_hand_solution():
    # z = (0.25, 0.60, 0.15), K = (0, 3, 0.5). Eq. (13-14) at V/F = 0.5:
    #   a: 0.25 (1 - 0)   / (1 + 0.5 (0 - 1))   = 0.25 / 0.50  = +0.5
    #   b: 0.60 (1 - 3)   / (1 + 0.5 (3 - 1))   = -1.2 / 2.00  = -0.6
    #   c: 0.15 (1 - 0.5) / (1 + 0.5 (0.5 - 1)) = 0.075 / 0.75 = +0.1
    #   sum = 0, so V/F = 0.5.
    # Eq. (13-12): x = (0.25/0.5, 0.60/2, 0.15/0.75) = (0.5, 0.3, 0.2), sum 1.
    # Eq. (13-13): y = K x = (0, 0.9, 0.1), sum 1.
    z = {"a": 0.25, "b": 0.60, "c": 0.15}
    k = {"a": 0.0, "b": 3.0, "c": 0.5}
    psi = rachford_rice(z, k)
    assert psi == pytest.approx(0.5, abs=1e-14)
    x, y = compositions(z, k, psi)
    assert x == pytest.approx({"a": 0.5, "b": 0.3, "c": 0.2}, abs=1e-13)
    assert y == pytest.approx({"a": 0.0, "b": 0.9, "c": 0.1}, abs=1e-13)
    assert y["a"] == 0.0


def test_a_non_volatile_component_in_perrys_binary_closed_form():
    # Perry p. 13-16, binary: V/F = [z1 (K1 - K2)/(1 - K2) - 1] / (K1 - 1).
    # With K2 = 0 that is (z1 K1 - 1)/(K1 - 1) = (0.7 * 5 - 1)/(5 - 1) = 0.625.
    assert rachford_rice({"light": 0.7, "heavy": 0.3}, {"light": 5.0, "heavy": 0.0}) == pytest.approx(0.625, abs=1e-14)


@pytest.mark.parametrize("k_heavy", [1e-16, 5e-17, 1e-17, 1e-20, 1e-100, 1e-300, 5e-324])
def test_a_k_value_below_1e_16_gives_the_limit_of_k_zero(k_heavy):
    # The same binary. Perry's closed form with (K1 - K2)/(1 - K2) expanded to
    # first order in K2 is V/F = (z1 K1 - 1)/(K1 - 1) + z1 K2 = 0.625 + 0.7 K2,
    # which is 0.625 to far better than 1e-12 for these K2.
    z = {"light": 0.7, "heavy": 0.3}
    k = {"light": 5.0, "heavy": k_heavy}
    psi = rachford_rice(z, k)
    assert psi == pytest.approx(0.625, abs=1e-12)
    vapor, liquid = split_moles(z, k, psi)
    assert liquid["heavy"] == pytest.approx(0.3, abs=1e-15)
    assert 0.0 <= vapor["heavy"] <= 1e-15
    assert vapor["light"] + liquid["light"] == pytest.approx(0.7, abs=1e-15)


def test_a_non_condensable_component_hand_solution():
    # z = (0.3, 0.5, 0.2), K = (infinity, 0.5, 0.2). Eq. (13-14) at V/F = 0.5:
    #   gas: limit of 0.3 (1 - K)/(1 + 0.5 (K - 1)) for K -> infinity = -0.3/0.5 = -0.6
    #   b:   0.5 (1 - 0.5) / (1 + 0.5 (0.5 - 1)) = 0.25 / 0.75 = +1/3
    #   c:   0.2 (1 - 0.2) / (1 + 0.5 (0.2 - 1)) = 0.16 / 0.60 = +4/15
    #   sum = -9/15 + 5/15 + 4/15 = 0, so V/F = 0.5.
    # x = (0, 0.5/0.75, 0.2/0.6) = (0, 2/3, 1/3); y = (0.3/0.5, x_b/2, x_c/5) = (0.6, 1/3, 1/15).
    z = {"gas": 0.3, "b": 0.5, "c": 0.2}
    for k_gas in (inf, 1e300, 1e20):
        k = {"gas": k_gas, "b": 0.5, "c": 0.2}
        psi = rachford_rice(z, k)
        assert psi == pytest.approx(0.5, abs=1e-14)
        x, y = compositions(z, k, psi)
        assert x == pytest.approx({"gas": 0.0, "b": 2.0 / 3.0, "c": 1.0 / 3.0}, abs=1e-13)
        assert y == pytest.approx({"gas": 0.6, "b": 1.0 / 3.0, "c": 1.0 / 15.0}, abs=1e-13)


@pytest.mark.parametrize("k_heavy, k_gas", [(0.0, inf), (1e-20, 1e20), (1e-300, 1e300), (0.0, 1e20), (1e-20, inf)])
def test_a_gas_over_a_non_volatile_liquid_splits_cleanly(k_heavy, k_gas):
    # Eq. (13-14) with K = (0, infinity): 0.3/(1 - V/F) - 0.7/(V/F) = 0, so
    # V/F = 0.7: all of the gas is vapour and all of the heavy component liquid.
    z = {"heavy": 0.3, "gas": 0.7}
    k = {"heavy": k_heavy, "gas": k_gas}
    psi = rachford_rice(z, k)
    assert psi == pytest.approx(0.7, abs=1e-14)
    vapor, liquid = split_moles(z, k, psi)
    assert vapor == pytest.approx({"heavy": 0.0, "gas": 0.7}, abs=1e-15)
    assert liquid == pytest.approx({"heavy": 0.3, "gas": 0.0}, abs=1e-15)


def test_a_trace_of_a_non_volatile_component_keeps_a_liquid():
    # (z1 K1 - 1)/(K1 - 1) with z1 = 1 - 1e-6 and K1 = 1e6:
    # (999999 - 1)/999999 = 999998/999999. Without the trace the feed is far
    # above its dew point (V/F = 1).
    z = {"light": 1.0 - 1e-6, "heavy": 1e-6}
    k = {"light": 1e6, "heavy": 0.0}
    psi = rachford_rice(z, k)
    assert psi < 1.0
    assert psi == pytest.approx(999998.0 / 999999.0, abs=1e-12)
    _, liquid = split_moles(z, k, psi)
    assert liquid["heavy"] == pytest.approx(1e-6, rel=1e-12)
    assert rachford_rice({"light": 1.0}, {"light": 1e6}) == 1.0


def test_a_component_with_zero_mole_fraction_is_left_out():
    # An absent component cannot change the split, whatever its K.
    assert rachford_rice({"absent": 0.0, "b": 1.0}, {"absent": 0.0, "b": 5.0}) == 1.0
    assert rachford_rice({"absent": 0.0, "b": 0.5, "c": 0.5}, {"absent": inf, "b": 0.1, "c": 0.2}) == 0.0
    assert rachford_rice({"absent": 0.0, "b": 0.5, "c": 0.5}, {"absent": 0.0, "b": 2.0, "c": 0.5}) \
        == pytest.approx(0.5, abs=1e-14)


# ----------------------------------------------------------------------
# FlashDrum with real components
# ----------------------------------------------------------------------
def drum_on(composition, t_k, pressure, phase):
    t = Temperature(t_k, "K")
    feed = MaterialStream(
        "feed", component=Mixture(composition, temperature=t, pressure=pressure, phase=phase),
        temperature=t, pressure=pressure, molar_flow=MolarFlowRate(100, "mol/s"), phase=phase,
    )
    drum, vapor, liquid = FlashDrum("D1"), MaterialStream("V"), MaterialStream("L")
    drum.connect_inlet("in", feed)
    drum.connect_outlet("vapor", vapor)
    drum.connect_outlet("liquid", liquid)
    return drum.simulate(), vapor, liquid


def test_flash_drum_gas_carrying_a_wax():
    # Nitrogen with n-eicosane at 200 K and 1 atm: nitrogen is above its
    # critical temperature (K infinite) and the wax has K = Psat/P of about
    # 4e-18. Every mole of nitrogen leaves as vapour, every mole of wax as liquid.
    data, vapor, liquid = drum_on({Nitrogen: 0.7, Eicosane: 0.3}, 200.0, Pressure(1, "atm"), "gas")
    assert data["k_values"]["Nitrogen"] == inf
    assert 0.0 < data["k_values"]["Eicosane"] < 5e-17   # the range that divided by zero
    assert data["vapor_fraction"] == pytest.approx(0.7, abs=1e-12)
    assert vapor.molar_flow().value == pytest.approx(70.0, abs=1e-9)
    assert liquid.molar_flow().value == pytest.approx(30.0, abs=1e-9)
    assert data["vapor_composition"]["Nitrogen"] == pytest.approx(1.0, abs=1e-12)
    assert data["liquid_composition"] == pytest.approx({"Eicosane": 1.0}, abs=1e-12)


def test_flash_drum_propane_boiling_off_a_wax():
    # Propane with n-eicosane at 200 K and 0.1 bar. With K of the wax
    # negligible, Perry's binary closed form reduces to
    # V/F = (z1 K1 - 1)/(K1 - 1), K1 = Psat(propane)/P from the component.
    p = Pressure(0.1, "bar")
    data, vapor, liquid = drum_on({Propane: 0.9, Eicosane: 0.1}, 200.0, p, "liquid")
    k1 = Propane(temperature=Temperature(200.0, "K"), pressure=p).vapor_pressure().value / p.value
    assert k1 > 1.0 / 0.9                                # above the bubble point
    assert 0.0 < data["k_values"]["Eicosane"] < 5e-17
    assert data["vapor_fraction"] == pytest.approx((0.9 * k1 - 1.0) / (k1 - 1.0), abs=1e-12)
    # Eq. (13-12): x1 = z1 / (1 + (V/F)(K1 - 1)); the liquid holds all the wax.
    x1 = 0.9 / (1.0 + data["vapor_fraction"] * (k1 - 1.0))
    assert data["liquid_composition"]["Propane"] == pytest.approx(x1, abs=1e-12)
    assert liquid.molar_flow().value * data["liquid_composition"]["Eicosane"] == pytest.approx(10.0, abs=1e-9)
    assert vapor.molar_flow().value + liquid.molar_flow().value == pytest.approx(100.0, abs=1e-9)
