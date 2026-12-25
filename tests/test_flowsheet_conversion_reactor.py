"""
ConversionReactor: a stoichiometric reactor fixed by the conversion of a key
reactant in each reaction, and by its outlet temperature or its duty.

Mole balance: Perry's Chemical Engineers' Handbook, 8th ed., Eq. (4-361),
p. 4-35 (n_i = n_i0 + sum_j nu_ij xi_j) with the extent from the conversion,
Eqs. (7-20) and (7-23), p. 7-7. Energy balance: the steady-flow balance of
Eq. (4-150), p. 4-14, with the standard heat of reaction of Eq. (4-366),
p. 4-36, given at a reference temperature.

Every heat of reaction used here is worked out from the ideal gas enthalpies
of formation at 298.15 K of Perry's 8th ed., Table 2-179, pp. 2-195 to 2-200
(J/kmol x 1E-07, so x 10 gives kJ/mol):

    acetylene 22.82, ammonia -4.5898, benzene 8.288, biphenyl 17.849,
    carbon dioxide -39.351, carbon monoxide -11.053, ethane -8.382,
    ethylene 5.251, hydrogen 0, methane -7.452, nitrogen 0, oxygen 0,
    toluene 5.017, water -24.1814, p-xylene 1.803

The independent numbers are the ideal gas sensible enthalpies of Perry's
Table 2-180, p. 2-201 (from the JANAF tables), and CoolProp's ideal gas heat
capacities. The other checks integrate the components' own heat capacities by
a fine trapezoid (not the unit's Simpson rule).

The unit is reached as ``equipment.ConversionReactor`` so that each test fails
on its own where it does not exist.
"""

import math
import warnings

import pytest

import processpi.equipment as equipment
from processpi.components import (
    Acetylene, Benzene, Carbondioxide, Cyclohexane, Ethylene, Hydrogen, Methane, Mixture, Nitrogen, Oxygen,
    Pxylene, Toluene, Water,
)
from processpi.equipment import ComponentSeparator, FlashDrum, Heater, Mixer
from processpi.integration import FlowsheetEngine
from processpi.integration.flowsheet import Flowsheet
from processpi.streams import MaterialStream
from processpi.units import HeatFlow, MassFlowRate, MolarFlowRate, Pressure, Temperature

ATM = 101325.0
T_REF = 298.15

# Heats of reaction, J per mole of reaction as written, ideal gases at
# 298.15 K, from Perry's Table 2-179 (see the module text).
DH_HDA = (8.288 - 7.452 - 5.017 - 0.0) * 1e4                    # -41 810
DH_METHANE_TO_CO2 = (-39.351 + 2 * -24.1814 + 7.452) * 1e4      # -802 618
DH_METHANE_TO_CO = (-11.053 + 2 * -24.1814 + 7.452) * 1e4       # -519 638
DH_ACETYLENE_TO_ETHYLENE = (5.251 - 22.82) * 1e4                # -175 690
DH_ETHYLENE_TO_ETHANE = (-8.382 - 5.251) * 1e4                  # -136 330
DH_AMMONIA = 2 * -4.5898 * 1e4                                  # -91 796
DH_DISPROPORTIONATION = (8.288 + 1.803 - 2 * 5.017) * 1e4       # +570
DH_BIPHENYL = (17.849 + 0.0 - 2 * 8.288) * 1e4                  # +12 730

HDA = {"Toluene": -1, "Hydrogen": -1, "Benzene": 1, "Methane": 1}
COMBUSTION = {"Methane": -1, "Oxygen": -2, "Carbon dioxide": 1, "Water": 2}

# Perry's 8th ed., Table 2-180, p. 2-201: ideal gas sensible enthalpies
# h_T - h_298, kJ/kmol (J/mol), "from JANAF Thermochemical Tables".
JANAF = {
    500: {Carbondioxide: 8305, Nitrogen: 5911, Oxygen: 6084, Water: 6925},
    1000: {Carbondioxide: 33397, Nitrogen: 21463, Oxygen: 22703, Water: 26000},
    1400: {Carbondioxide: 55896, Nitrogen: 34936, Oxygen: 36957, Water: 43493},
    1500: {Carbondioxide: 61705, Nitrogen: 38405, Oxygen: 40599, Water: 48151},
}
# 1 mol/s of methane burnt with 100 % excess air (21 % O2, 79 % N2).
FLAME_FEED = {Methane: 1.0, Oxygen: 4.0, Nitrogen: 4.0 * 79.0 / 21.0}
FLAME_PRODUCTS = {Carbondioxide: 1.0, Water: 2.0, Oxygen: 2.0, Nitrogen: 4.0 * 79.0 / 21.0}


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------
def stream_of(flows, t_k, p_atm=1.0, phase="gas", name="feed"):
    """A stream from {component class: mol/s}."""
    t, p = Temperature(t_k, "K"), Pressure(p_atm, "atm")
    total = sum(flows.values())
    if len(flows) == 1:
        (cls,) = flows
        component = cls(temperature=t, pressure=p, phase=phase)
    else:
        component = Mixture(flows, temperature=t, pressure=p, phase=phase)
    return MaterialStream(name, component=component, temperature=t, pressure=p,
                          molar_flow=MolarFlowRate(total, "mol/s"), phase=phase)


def reaction(stoichiometry=None, key="Toluene", conversion=0.75, heat=DH_HDA, **kwargs):
    return equipment.Reaction(HDA if stoichiometry is None else stoichiometry, key=key,
                              conversion=conversion, heat_of_reaction_j_mol=heat, **kwargs)


def react(feed, reactions, **kwargs):
    reactor = equipment.ConversionReactor("R-1", reactions, **kwargs)
    out = MaterialStream("out")
    reactor.connect_inlet("in", feed)
    reactor.connect_outlet("out", out)
    return reactor.simulate(), out


def species_mol_s(stream):
    n = stream.molar_flow().to("mol/s").value
    return {name: n * x for name, x in stream.components.items()}


def flows_of(data, key="outlet_molar_flows"):
    return {name: flow.to("mol/s").value for name, flow in data[key].items()}


def kg_s(flows):
    return sum(n * float(cls.molecular_weight) for cls, n in flows.items()) / 1000.0


def molar_cp(cls, t_k, phase):
    """J/mol-K of a pure component, straight from the component."""
    cp = cls(temperature=Temperature(t_k, "K"), pressure=Pressure(1, "atm"), phase=phase).specific_heat()
    return cp.to("J/kgK").value * float(cls.molecular_weight) / 1000.0


def sensible(cls, t_from, t_to, phase="gas", steps=2000):
    """integral(cp dT), J/mol, by a trapezoid of the component's cp (not the unit's Simpson rule)."""
    if t_from == t_to:
        return 0.0
    h = (t_to - t_from) / steps
    total = 0.5 * (molar_cp(cls, t_from, phase) + molar_cp(cls, t_to, phase))
    total += sum(molar_cp(cls, t_from + j * h, phase) for j in range(1, steps))
    return total * h


def by_hand(sensible_terms, other=0.0):
    """
    (duty, tolerance) of a hand calculation: the sum of its sensible-heat
    terms and of the rest (heats of reaction and of vaporisation). The shared
    energy balance (``heat_of_feeds``) integrates every heat capacity with
    Simpson's rule on 8 intervals, which over the 400 to 700 K spans of a
    reference-state path differs from the fine trapezoid used here by up to
    2e-5 of a term (from 298.15 to 800 K: benzene 1.8e-5, toluene 1.4e-5,
    methane 0.7e-5, hydrogen 0.1e-5). The tolerance is 3e-5 of the sensible
    terms, taken one by one, since the duty is a small difference of them.
    """
    return sum(sensible_terms) + other, 3e-5 * sum(abs(term) for term in sensible_terms) + 1e-9 * abs(other)


def latent(cls, t_k):
    """Heat of vaporisation, J/mol, straight from the component."""
    return cls(temperature=Temperature(t_k, "K")).enthalpy().to("J/kg").value * float(cls.molecular_weight) / 1000.0


def psat(cls, t_k):
    return cls(temperature=Temperature(t_k, "K"), pressure=Pressure(1, "atm")).vapor_pressure().to("Pa").value


# ---------------------------------------------------------------------------
# Mole balance
# ---------------------------------------------------------------------------
def test_each_species_moves_by_its_stoichiometric_number_times_the_extent():
    # Toluene + H2 -> benzene + methane, 75 % of 100 mol/s of toluene:
    # xi = X n_key / |nu_key| = 75 mol/s (Perry's Eq. (7-23)) and
    # n_i = n_i0 + nu_i xi (Eq. (4-361)).
    data, out = react(stream_of({Toluene: 100.0, Hydrogen: 400.0}, 893.15), reaction(),
                      temperature=Temperature(893.15, "K"))
    assert data["extents"][0].to("mol/s").value == pytest.approx(75.0, rel=1e-12)
    expected = {"Toluene": 25.0, "Hydrogen": 325.0, "Benzene": 75.0, "Methane": 75.0}
    assert flows_of(data) == pytest.approx(expected, rel=1e-12)
    assert species_mol_s(out) == pytest.approx(expected, rel=1e-12)
    assert flows_of(data, "inlet_molar_flows") == pytest.approx({"Toluene": 100.0, "Hydrogen": 400.0}, rel=1e-12)
    # The conversion of every reactant, of what the inlet brings.
    assert data["conversions"] == pytest.approx({"Toluene": 0.75, "Hydrogen": 75.0 / 400.0}, rel=1e-12)
    assert data["composition"] == pytest.approx({"Toluene": 0.05, "Hydrogen": 0.65, "Benzene": 0.15,
                                                 "Methane": 0.15}, rel=1e-12)
    assert out.phase == "gas" and data["phase"] == "gas"


def test_products_that_are_not_in_the_feed_are_added_to_the_outlet():
    feed = stream_of({Toluene: 100.0, Hydrogen: 400.0}, 893.15)
    assert set(feed.components) == {"Toluene", "Hydrogen"}
    _, out = react(feed, reaction(), temperature=Temperature(893.15, "K"))
    assert list(out.components) == ["Toluene", "Hydrogen", "Benzene", "Methane"]
    assert isinstance(out.component, Mixture)
    assert out.component.component_class("Benzene") is Benzene
    assert out.component.component_class("Methane") is Methane
    assert set(out.molecular_weights) == {"Toluene", "Hydrogen", "Benzene", "Methane"}
    assert out.density is not None and out.specific_heat is not None
    # A product that is already in the feed adds to it.
    _, more = react(stream_of({Toluene: 100.0, Hydrogen: 400.0, Methane: 50.0}, 893.15), reaction(),
                    temperature=Temperature(893.15, "K"))
    assert species_mol_s(more)["Methane"] == pytest.approx(125.0, rel=1e-12)


def test_the_extent_is_per_mole_of_reaction_not_per_mole_of_the_key():
    # N2 + 3 H2 -> 2 NH3 with hydrogen as the key: 30 % of 300 mol/s of H2 is
    # 90 mol/s, so xi = 90 / 3 = 30 mol/s: 30 of N2 gone, 60 of NH3 made, and
    # 30 mol/s x dH of heat (dH is per mole of reaction as written).
    ammonia = reaction({"Nitrogen": -1, "Hydrogen": -3, "Ammonia": 2}, key="Hydrogen", conversion=0.3,
                       heat=DH_AMMONIA)
    data, _ = react(stream_of({Nitrogen: 100.0, Hydrogen: 300.0}, 700.0), ammonia,
                    temperature=Temperature(700, "K"))
    assert data["extents"][0].to("mol/s").value == pytest.approx(30.0, rel=1e-12)
    assert flows_of(data) == pytest.approx({"Nitrogen": 70.0, "Hydrogen": 210.0, "Ammonia": 60.0}, rel=1e-12)
    assert data["heat_of_reaction_w"] == pytest.approx(30.0 * DH_AMMONIA, rel=1e-12)
    # The same reaction written for one mole of ammonia, with half the heat:
    # the same reactor.
    halved = reaction({"Nitrogen": -0.5, "Hydrogen": -1.5, "Ammonia": 1}, key="Hydrogen", conversion=0.3,
                      heat=DH_AMMONIA / 2)
    same, _ = react(stream_of({Nitrogen: 100.0, Hydrogen: 300.0}, 700.0), halved,
                    temperature=Temperature(700, "K"))
    assert same["extents"][0].to("mol/s").value == pytest.approx(60.0, rel=1e-12)
    assert flows_of(same) == pytest.approx(flows_of(data), rel=1e-12)
    assert same["heat_of_reaction_w"] == pytest.approx(data["heat_of_reaction_w"], rel=1e-12)
    assert same["duty_w"] == pytest.approx(data["duty_w"], rel=1e-12)


def test_reactions_run_in_series_on_what_the_one_before_made():
    # Perry's p. 7-5: the two-step hydrogenation of acetylene to ethane. The
    # key of the second reaction, ethylene, is not in the feed: its
    # conversion applies to the ethylene the first reaction makes.
    first = reaction({"Acetylene": -1, "Hydrogen": -1, "Ethylene": 1}, key="Acetylene", conversion=0.9,
                     heat=DH_ACETYLENE_TO_ETHYLENE)
    second = reaction({"Ethylene": -1, "Hydrogen": -1, "Ethane": 1}, key="Ethylene", conversion=0.5,
                      heat=DH_ETHYLENE_TO_ETHANE)
    feed = stream_of({Acetylene: 100.0, Hydrogen: 300.0}, 400.0)
    data, out = react(feed, [first, second], temperature=Temperature(400, "K"))
    assert [e.to("mol/s").value for e in data["extents"]] == pytest.approx([90.0, 45.0], rel=1e-12)
    assert species_mol_s(out) == pytest.approx(
        {"Acetylene": 10.0, "Hydrogen": 300.0 - 90.0 - 45.0, "Ethylene": 45.0, "Ethane": 45.0}, rel=1e-12)
    assert data["heat_of_reaction_w"] == pytest.approx(
        90.0 * DH_ACETYLENE_TO_ETHYLENE + 45.0 * DH_ETHYLENE_TO_ETHANE, rel=1e-12)
    assert data["conversions"] == pytest.approx({"Acetylene": 0.9, "Hydrogen": 135.0 / 300.0}, rel=1e-12)
    # In the other order the second reaction finds no ethylene and does not
    # run (a warning), and the first then leaves all its ethylene.
    with pytest.warns(UserWarning, match="reaction 1 .* does not run: there is no Ethylene"):
        swapped, _ = react(stream_of({Acetylene: 100.0, Hydrogen: 300.0}, 400.0), [second, first],
                           temperature=Temperature(400, "K"))
    assert [e.to("mol/s").value for e in swapped["extents"]] == pytest.approx([0.0, 90.0], abs=1e-12)
    assert flows_of(swapped) == pytest.approx({"Acetylene": 10.0, "Hydrogen": 210.0, "Ethylene": 90.0}, rel=1e-12)


def test_two_reactions_with_the_same_key_take_their_conversions_in_turn():
    # 70 % of the methane burns to CO2 and 20 % of it to CO. In series the
    # second conversion is of what the first left: 0.2 / (1 - 0.7).
    to_co2 = reaction(COMBUSTION, key="Methane", conversion=0.7, heat=DH_METHANE_TO_CO2)
    to_co = reaction({"Methane": -1, "Oxygen": -1.5, "Carbon monoxide": 1, "Water": 2}, key="Methane",
                     conversion=0.2 / 0.3, heat=DH_METHANE_TO_CO)
    data, _ = react(stream_of({Methane: 10.0, Oxygen: 30.0, Nitrogen: 100.0}, 500.0), [to_co2, to_co],
                    temperature=Temperature(900, "K"))
    assert [e.to("mol/s").value for e in data["extents"]] == pytest.approx([7.0, 2.0], rel=1e-12)
    assert flows_of(data) == pytest.approx(
        {"Methane": 1.0, "Oxygen": 30.0 - 14.0 - 3.0, "Nitrogen": 100.0, "Carbon Dioxide": 7.0,
         "Water": 18.0, "Carbon Monoxide": 2.0}, rel=1e-12)
    assert data["conversions"]["Methane"] == pytest.approx(0.9, rel=1e-12)
    assert data["heat_of_reaction_w"] == pytest.approx(7.0 * DH_METHANE_TO_CO2 + 2.0 * DH_METHANE_TO_CO, rel=1e-12)


def test_a_conversion_that_another_reactant_cannot_supply_is_refused():
    # 90 % of 10 mol/s of methane needs 18 mol/s of oxygen; the stream has 15,
    # which is enough for 75 %.
    burn = reaction(COMBUSTION, key="Methane", conversion=0.9, heat=DH_METHANE_TO_CO2)
    feed = stream_of({Methane: 10.0, Oxygen: 15.0, Nitrogen: 60.0}, 500.0)
    with pytest.raises(ValueError, match=r"takes 18 mol/s of Oxygen and the stream has 15\. Oxygen is the "
                                         r"limiting reactant; it allows a conversion of Methane of at most 0\.75"):
        react(feed, burn, duty_w=0.0)
    # At exactly that conversion the oxygen is used up and leaves the outlet.
    data, out = react(stream_of({Methane: 10.0, Oxygen: 15.0, Nitrogen: 60.0}, 500.0),
                      reaction(COMBUSTION, key="Methane", conversion=0.75, heat=DH_METHANE_TO_CO2),
                      temperature=Temperature(900, "K"))
    assert "Oxygen" not in out.components
    assert data["conversions"]["Oxygen"] == pytest.approx(1.0, abs=1e-12)
    assert all(flow.to("mol/s").value > 0 for flow in data["outlet_molar_flows"].values())
    # A reactant that is not in the stream at all.
    with pytest.raises(ValueError, match="takes 5 mol/s of Hydrogen and the stream has 0. Hydrogen is the limiting"):
        react(stream_of({Toluene: 10.0, Methane: 30.0}, 893.15), reaction(conversion=0.5), duty_w=0.0)


def test_a_later_reaction_is_limited_by_what_the_earlier_ones_left():
    # 100 acetylene + 120 H2: the first reaction takes 90 of the hydrogen, so
    # the second finds 30 and cannot convert 50 % of the 90 mol/s of ethylene.
    first = reaction({"Acetylene": -1, "Hydrogen": -1, "Ethylene": 1}, key="Acetylene", conversion=0.9,
                     heat=DH_ACETYLENE_TO_ETHYLENE)
    second = reaction({"Ethylene": -1, "Hydrogen": -1, "Ethane": 1}, key="Ethylene", conversion=0.5,
                      heat=DH_ETHYLENE_TO_ETHANE, name="ethane")
    with pytest.raises(ValueError, match=r"reaction 2 \(ethane\) cannot convert 0\.5 of the Ethylene: that takes "
                                         r"45 mol/s of Hydrogen and the stream has 30\..*at most 0\.333333"):
        react(stream_of({Acetylene: 100.0, Hydrogen: 120.0}, 400.0), [first, second],
              temperature=Temperature(400, "K"))


def test_a_reaction_whose_key_is_missing_does_not_run_and_warns():
    feed = stream_of({Hydrogen: 80.0, Methane: 20.0}, 893.15)
    with pytest.warns(UserWarning, match="does not run: there is no Toluene in stream 'feed'"):
        data, out = react(feed, reaction(), duty_w=0.0)
    assert data["extents"][0].to("mol/s").value == 0.0
    assert species_mol_s(out) == pytest.approx({"Hydrogen": 80.0, "Methane": 20.0}, rel=1e-12)
    assert out.temperature.to("K").value == pytest.approx(893.15, abs=1e-4)
    assert data["duty_w"] == pytest.approx(0.0, abs=1e-6)
    assert data["conversions"] == {}


def test_complete_conversion_takes_the_key_out_of_the_outlet():
    data, out = react(stream_of(FLAME_FEED, T_REF),
                      reaction(COMBUSTION, key="Methane", conversion=1.0, heat=DH_METHANE_TO_CO2),
                      temperature=Temperature(500, "K"))
    assert "Methane" not in out.components and "Methane" not in data["outlet_molar_flows"]
    assert species_mol_s(out) == pytest.approx(
        {"Oxygen": 2.0, "Nitrogen": FLAME_FEED[Nitrogen], "Carbon Dioxide": 1.0, "Water": 2.0}, rel=1e-12)
    assert data["conversions"] == pytest.approx({"Methane": 1.0, "Oxygen": 0.5}, rel=1e-12)


@pytest.mark.parametrize("stoichiometry", [
    {"Toluene": -1, "Hydrogen": -1, "Benzene": 1, "Methane": 1},
    {Toluene: -1, Hydrogen: -1, Benzene: 1, Methane: 1},
    {Toluene(): -1, "hydrogen": -1, " BENZENE ": 1, Methane: 1},
])
def test_components_are_named_loosely_or_given_as_classes_or_instances(stoichiometry):
    r = equipment.Reaction(stoichiometry, key=next(iter(stoichiometry)), conversion=0.75,
                           heat_of_reaction_j_mol=DH_HDA)
    assert r.stoichiometry == {Toluene: -1.0, Hydrogen: -1.0, Benzene: 1.0, Methane: 1.0}
    assert r.key is Toluene
    assert r.equation == "Toluene + Hydrogen -> Benzene + Methane"
    assert r.name == r.equation
    # Class names work as names too ("Carbondioxide" is the class, "Carbon Dioxide" the name).
    burn = equipment.Reaction({"methane": -1, "oxygen": -2, "Carbondioxide": 1, "Water": 2}, key="Methane",
                              conversion=1.0, heat_of_reaction_j_mol=DH_METHANE_TO_CO2)
    assert burn.stoichiometry == {Methane: -1.0, Oxygen: -2.0, Carbondioxide: 1.0, Water: 2.0}
    assert burn.equation == "Methane + 2 Oxygen -> Carbon Dioxide + 2 Water"
    # "Ethylene" has a deprecated alias class of the same name: the component itself is taken.
    assert equipment.Reaction({"Ethylene": -1, "Hydrogen": -1, "Ethane": 1}, key="Ethylene", conversion=1.0,
                              heat_of_reaction_j_mol=DH_ETHYLENE_TO_ETHANE).key is Ethylene


# ---------------------------------------------------------------------------
# Mass balance
# ---------------------------------------------------------------------------
def test_mass_balances_to_the_rounding_of_the_molecular_weights():
    # Toluene 92.138 + hydrogen 2.016 = 94.154 g; benzene 78.114 + methane
    # 16.042 = 94.156 g: 0.002 g per mole of reaction, 2.1e-5 of it.
    r = reaction()
    assert r.reactant_mass == pytest.approx(94.154, abs=1e-9)
    assert r.mass_imbalance == pytest.approx(0.002, abs=1e-9)
    feed_flows = {Toluene: 100.0, Hydrogen: 400.0}
    data, out = react(stream_of(feed_flows, 893.15), r, duty_w=0.0)
    m_in = kg_s(feed_flows)
    assert data["inlet_mass_flow"].to("kg/s").value == pytest.approx(m_in, rel=1e-12)
    # The outlet's mass is the sum of its species: moles times molecular weight.
    m_out = kg_s({Toluene: 25.0, Hydrogen: 325.0, Benzene: 75.0, Methane: 75.0})
    assert out.mass_flow().to("kg/s").value == pytest.approx(m_out, rel=1e-12)
    assert data["mass_flow"].to("kg/s").value == pytest.approx(m_out, rel=1e-12)
    # out - in is the extent times the imbalance of the stoichiometry: 75 mol/s x 0.002 g/mol.
    assert data["mass_imbalance_kg_s"] == pytest.approx(75.0 * 0.002 / 1000.0, rel=1e-6)
    assert abs(data["mass_imbalance_kg_s"]) / m_in < 2e-5


@pytest.mark.parametrize("stoichiometry, key", [
    (COMBUSTION, "Methane"),
    (HDA, "Toluene"),
    ({"Nitrogen": -1, "Hydrogen": -3, "Ammonia": 2}, "Nitrogen"),
    ({"Carbon monoxide": -1, "Water": -1, "Carbon dioxide": 1, "Hydrogen": 1}, "Carbon monoxide"),
    ({"Methane": -1, "Water": -1, "Carbon monoxide": 1, "Hydrogen": 3}, "Methane"),
    ({"Benzene": -1, "Hydrogen": -3, "Cyclohexane": 1}, "Benzene"),
    ({"Benzene": -2, "Biphenyl": 1, "Hydrogen": 1}, "Benzene"),
    ({"Toluene": -2, "Benzene": 1, "pXylene": 1}, "Toluene"),
    ({"Ethylbenzene": -1, "Styrene": 1, "Hydrogen": 1}, "Ethylbenzene"),
    ({"Octane": -2, "Oxygen": -25, "Carbon dioxide": 16, "Water": 18}, "Octane"),
    ({"Eicosane": -1, "Hydrogen": -1, "Decane": 2}, "Eicosane"),
])
def test_balanced_reactions_close_to_the_rounding_of_the_molecular_weights(stoichiometry, key):
    # The molecular weights carry three decimals: a balanced reaction closes
    # to 4e-5 of the mass of its reactants or better (the limit is 1e-3).
    r = equipment.Reaction(stoichiometry, key=key, conversion=0.5, heat_of_reaction_j_mol=0.0)
    assert abs(r.mass_imbalance) <= 4e-5 * r.reactant_mass
    assert equipment.reactor.MASS_BALANCE_TOLERANCE == 1e-3


@pytest.mark.parametrize("stoichiometry, key, shown", [
    # one O2 short: 48.041 g of reactants give 80.04 g of products
    ({"Methane": -1, "Oxygen": -1, "Carbon dioxide": 1, "Water": 2}, "Methane", r"\+66\.6"),
    # the hydrogen forgotten: 2.2 % too much mass in the products
    ({"Toluene": -1, "Benzene": 1, "Methane": 1}, "Toluene", r"\+2\.19"),
    # one H2 in 282.5 g: 0.71 %, the smallest slip tried
    ({"Eicosane": -1, "Decane": 2}, "Eicosane", r"\+0\.714"),
    # water as hydrogen peroxide's product, no oxygen: mass lost
    ({"Hydrogen": -2, "Oxygen": -2, "Water": 2}, "Hydrogen", r"-47\.0"),
])
def test_a_stoichiometry_that_does_not_conserve_mass_is_refused(stoichiometry, key, shown):
    with pytest.raises(ValueError, match=r"does not conserve mass: .* g of reactants give .* g of products "
                                         r"per mole of reaction \(" + shown):
        equipment.Reaction(stoichiometry, key=key, conversion=0.5, heat_of_reaction_j_mol=0.0)


# ---------------------------------------------------------------------------
# Energy balance: outlet temperature given
# ---------------------------------------------------------------------------
def test_duty_by_the_reference_state_path_by_hand():
    # Feed at 700 K, outlet at 800 K, all gases. The path of the balance:
    # the feed cooled to 298.15 K, the reaction there, the products heated
    # to 800 K (heat capacities by a fine trapezoid, straight from the
    # components).
    n_in = {Toluene: 100.0, Hydrogen: 400.0}
    n_out = {Toluene: 25.0, Hydrogen: 325.0, Benzene: 75.0, Methane: 75.0}
    data, _ = react(stream_of(n_in, 700.0), reaction(), temperature=Temperature(800, "K"))
    terms = [n * sensible(cls, 700.0, T_REF) for cls, n in n_in.items()]
    terms += [n * sensible(cls, T_REF, 800.0) for cls, n in n_out.items()]
    expected, tolerance = by_hand(terms, 75.0 * DH_HDA)
    # -213.9 kW: 3.1 MW given off by the reaction, 3.4 MW given up by the
    # feed on the way down and 6.3 MW taken by the products on the way up.
    assert expected == pytest.approx(-213.9e3, abs=100.0)
    # The unit gives -213 831 W: 72 W from the 8-interval Simpson rule, of
    # 26 MW of sensible heat in the terms of this path.
    assert data["duty_w"] == pytest.approx(expected, abs=tolerance)
    assert tolerance < 0.004 * abs(expected)
    assert data["heat_of_reaction_w"] == pytest.approx(75.0 * DH_HDA, rel=1e-12)
    assert data["specification"] == "temperature"
    assert data["temperature"].to("K").value == pytest.approx(800.0, abs=1e-4)


def test_isothermal_duty_is_the_heat_of_reaction_at_that_temperature():
    # Perry's Eq. (7-11), p. 7-7: dH(T) = dH(T0) + integral(sum nu_i cp_i dT).
    # In and out at 900 K, the duty is xi dH(900 K).
    data, _ = react(stream_of({Toluene: 100.0, Hydrogen: 400.0}, 900.0), reaction(),
                    temperature=Temperature(900, "K"))
    terms = [sensible(Benzene, T_REF, 900.0), sensible(Methane, T_REF, 900.0),
             -sensible(Toluene, T_REF, 900.0), -sensible(Hydrogen, T_REF, 900.0)]
    d_cp = sum(terms)
    expected, tolerance = by_hand([75.0 * term for term in terms], 75.0 * DH_HDA)
    assert data["duty_w"] == pytest.approx(expected, abs=tolerance)
    assert tolerance < 2e-4 * abs(expected)
    # About -49.6 kJ/mol at 900 K against -41.81 kJ/mol at 298.15 K.
    assert (DH_HDA + d_cp) / 1000.0 == pytest.approx(-49.6, abs=0.1)


def test_another_reference_temperature_with_its_heat_of_reaction_gives_the_same_duty():
    # The heat of reaction moved to 600 K with Perry's Eq. (7-11), and 600 K
    # given as the reference temperature: the same reactor.
    terms = [sensible(Benzene, T_REF, 600.0), sensible(Methane, T_REF, 600.0),
             -sensible(Toluene, T_REF, 600.0), -sensible(Hydrogen, T_REF, 600.0)]
    d_cp = sum(terms)
    at_298, _ = react(stream_of({Toluene: 100.0, Hydrogen: 400.0}, 700.0), reaction(),
                      temperature=Temperature(800, "K"))
    at_600, _ = react(stream_of({Toluene: 100.0, Hydrogen: 400.0}, 700.0), reaction(heat=DH_HDA + d_cp),
                      temperature=Temperature(800, "K"), reference_temperature=Temperature(600, "K"))
    # The two differ by the quadrature of the 75 mol/s that react between
    # 298.15 and 600 K (72 W in 214 kW).
    _, tolerance = by_hand([75.0 * term for term in terms])
    assert at_600["duty_w"] == pytest.approx(at_298["duty_w"], abs=tolerance)
    assert tolerance < 0.002 * abs(at_298["duty_w"])
    assert at_600["reference_temperature"].to("K").value == pytest.approx(600.0)
    assert at_298["reference_temperature"].to("K").value == pytest.approx(298.15)


def test_methane_combustion_duty_against_the_janaf_enthalpies():
    # 1 mol/s of methane with 100 % excess air, fed at 298.15 K and burnt
    # completely. With the feed at the reference temperature the duty is
    #   Q = dH + sum n_products (h_T - h_298)
    # with h_T - h_298 from Perry's Table 2-180 (JANAF):
    #   500 K: -802 618 + 8305 + 2 x 6925 + 2 x 6084 + 15.048 x 5911 = -679 349 W
    #  1000 K: -802 618 + 33397 + 2 x 26000 + 2 x 22703 + 15.048 x 21463 = -348 848 W
    # The unit, with the components' ideal gas heat capacities: -679 306 W
    # (0.006 %) and -348 926 W (0.02 %).
    burn = reaction(COMBUSTION, key="Methane", conversion=1.0, heat=DH_METHANE_TO_CO2)
    for t_k, by_hand in ((500, -679349.0), (1000, -348848.0)):
        table = DH_METHANE_TO_CO2 + sum(n * JANAF[t_k][cls] for cls, n in FLAME_PRODUCTS.items())
        assert table == pytest.approx(by_hand, abs=1.0)
        data, out = react(stream_of(FLAME_FEED, T_REF), burn, temperature=Temperature(t_k, "K"))
        assert data["duty_w"] == pytest.approx(table, rel=5e-4)
        assert out.phase == "gas"


def test_zero_conversion_is_a_heater():
    # Nothing reacts: the unit is a Heater, whatever the reference phases
    # (a liquid heated into its boiling range here).
    composition = {Benzene: 50.0, Toluene: 50.0}
    nothing = reaction({"Benzene": -2, "Biphenyl": 1, "Hydrogen": 1}, key="Benzene", conversion=0.0,
                       heat=DH_BIPHENYL)
    for t_out in (333.15, 368.15, 423.15):
        data, out = react(stream_of(composition, T_REF, phase="liquid"), nothing,
                          temperature=Temperature(t_out, "K"))
        heater = Heater("E-1", temperature=Temperature(t_out, "K"))
        heated = MaterialStream("heated")
        heater.connect_inlet("in", stream_of(composition, T_REF, phase="liquid"))
        heater.connect_outlet("out", heated)
        reference = heater.simulate()
        assert data["duty_w"] == pytest.approx(reference["duty_w"], rel=1e-12)
        assert (data["phase"], data["vapor_fraction"]) == (reference["phase"], reference["vapor_fraction"])
        assert out.components == pytest.approx(heated.components, rel=1e-12)
        assert data["heat_of_reaction_w"] == 0.0 and data["mass_imbalance_kg_s"] == pytest.approx(0.0, abs=1e-12)


def test_a_liquid_phase_reaction_with_gas_reference_states_by_hand():
    # 2 toluene -> benzene + p-xylene in the liquid at 25 C, in and out. The
    # heat of reaction is the ideal gas one (+570 J/mol from Table 2-179), so
    # the toluene that reacts is vaporised at the reference temperature and
    # the benzene and xylene formed are condensed there:
    #   Q = xi [dH + 2 dHv(toluene) - dHv(benzene) - dHv(p-xylene)]   at 298.15 K
    r = reaction({"Toluene": -2, "Benzene": 1, "pXylene": 1}, key="Toluene", conversion=0.4,
                 heat=DH_DISPROPORTIONATION)
    data, out = react(stream_of({Toluene: 100.0}, T_REF, phase="liquid"), r, temperature=Temperature(T_REF, "K"))
    xi = 0.4 * 100.0 / 2.0
    dh_liquid = DH_DISPROPORTIONATION + 2 * latent(Toluene, T_REF) - latent(Benzene, T_REF) - latent(Pxylene, T_REF)
    assert data["duty_w"] == pytest.approx(xi * dh_liquid, rel=1e-9)
    assert out.phase == "liquid"
    assert species_mol_s(out) == pytest.approx({"Toluene": 60.0, "Benzene": 20.0, "pXylene": 20.0}, rel=1e-12)
    # The same heat of reaction given for the liquids, with liquid reference
    # phases: the same duty, and nothing is vaporised on the way.
    liquid = reaction({"Toluene": -2, "Benzene": 1, "pXylene": 1}, key="Toluene", conversion=0.4, heat=dh_liquid)
    same, _ = react(stream_of({Toluene: 100.0}, T_REF, phase="liquid"), liquid,
                    temperature=Temperature(T_REF, "K"), reference_phase="liquid")
    assert same["duty_w"] == pytest.approx(xi * dh_liquid, rel=1e-12)
    # Heated as well (25 C in, 60 C out, still liquid): the 60 mol/s of
    # toluene that do not react are heated as a liquid from the inlet, and
    # the products from the reference temperature.
    hot, _ = react(stream_of({Toluene: 100.0}, T_REF, phase="liquid"), liquid,
                   temperature=Temperature(333.15, "K"), reference_phase="liquid")
    expected = xi * dh_liquid + 60.0 * sensible(Toluene, T_REF, 333.15, "liquid") \
        + 20.0 * sensible(Benzene, T_REF, 333.15, "liquid") + 20.0 * sensible(Pxylene, T_REF, 333.15, "liquid")
    assert hot["duty_w"] == pytest.approx(expected, rel=1e-6)


def test_material_that_does_not_react_is_not_taken_through_the_reference_state():
    # The same liquid-phase reaction with gas reference phases, in a liquid
    # solvent that does not react, in and out at 60 C. The solvent, and the
    # toluene left over, stay liquid at 60 C all the way, so they add
    # nothing: the duty is that of the reacting moles alone.
    r = reaction({"Toluene": -2, "Benzene": 1, "pXylene": 1}, key="Toluene", conversion=0.4,
                 heat=DH_DISPROPORTIONATION)
    alone, _ = react(stream_of({Toluene: 40.0}, 333.15, phase="liquid"),
                     reaction({"Toluene": -2, "Benzene": 1, "pXylene": 1}, key="Toluene", conversion=1.0,
                              heat=DH_DISPROPORTIONATION),
                     temperature=Temperature(333.15, "K"))
    diluted, _ = react(stream_of({Toluene: 100.0, Cyclohexane: 300.0}, 333.15, phase="liquid"), r,
                       temperature=Temperature(333.15, "K"))
    assert diluted["phase"] == "liquid" and alone["phase"] == "liquid"
    assert diluted["duty_w"] == pytest.approx(alone["duty_w"], rel=1e-9)
    # By hand: 40 mol/s of liquid toluene from 60 C to the ideal gas at 25 C,
    # the reaction, 20 mol/s each of benzene and xylene from the gas at 25 C
    # to the liquid at 60 C.
    expected = 40.0 * (sensible(Toluene, 333.15, T_REF, "liquid") + latent(Toluene, T_REF)) \
        + 20.0 * DH_DISPROPORTIONATION \
        + 20.0 * (sensible(Benzene, T_REF, 333.15) - latent(Benzene, 333.15)) \
        + 20.0 * (sensible(Pxylene, T_REF, 333.15) - latent(Pxylene, 333.15))
    assert diluted["duty_w"] == pytest.approx(expected, rel=1e-6)


def test_a_liquid_reference_phase_for_one_product_by_hand():
    # Methane burnt with the water of the heat of reaction as a liquid (the
    # "gross" heat): dH_liquid = dH_gas - 2 dHv(water, 298.15 K), and
    # reference_phase={"Water": "liquid"}. Fed at 25 C, out at 40 C and 1 atm,
    # where part of the water condenses.
    dh_gross = DH_METHANE_TO_CO2 - 2 * latent(Water, T_REF)
    gross = reaction(COMBUSTION, key="Methane", conversion=1.0, heat=dh_gross)
    data, out = react(stream_of(FLAME_FEED, T_REF), gross, temperature=Temperature(313.15, "K"),
                      reference_phase={"Water": "liquid"})
    assert data["phase"] == "two-phase"
    # The gases do not dissolve (K is infinite above the critical
    # temperature), so the liquid is water and the vapour holds it at its
    # vapour pressure: y = Psat / P, V = n_gases / (1 - y).
    y = psat(Water, 313.15) / ATM
    gases = 1.0 + 2.0 + FLAME_FEED[Nitrogen]
    vapour_water = gases * y / (1.0 - y)
    assert data["vapor_molar_flow"].to("mol/s").value == pytest.approx(gases + vapour_water, rel=1e-9)
    # By hand: O2 left over and N2 from the inlet (25 C) to 40 C; CO2 from
    # the gas at 25 C; water from the liquid at 25 C to 40 C, and the part of
    # it in the vapour vaporised at 40 C.
    expected = dh_gross + 2.0 * sensible(Oxygen, T_REF, 313.15) \
        + FLAME_FEED[Nitrogen] * sensible(Nitrogen, T_REF, 313.15) + sensible(Carbondioxide, T_REF, 313.15) \
        + 2.0 * sensible(Water, T_REF, 313.15, "liquid") + vapour_water * latent(Water, 313.15)
    assert data["duty_w"] == pytest.approx(expected, rel=1e-6)
    # Out at the reference temperature the two ways of giving the heat of
    # reaction are the same reactor.
    at_ref, _ = react(stream_of(FLAME_FEED, T_REF), gross, temperature=Temperature(T_REF, "K"),
                      reference_phase={"Water": "liquid"})
    net, _ = react(stream_of(FLAME_FEED, T_REF),
                   reaction(COMBUSTION, key="Methane", conversion=1.0, heat=DH_METHANE_TO_CO2),
                   temperature=Temperature(T_REF, "K"))
    assert at_ref["duty_w"] == pytest.approx(net["duty_w"], rel=1e-12)
    assert at_ref["vapor_fraction"] == pytest.approx(net["vapor_fraction"], rel=1e-12)


def test_the_outlet_is_flashed_as_a_flash_drum_would():
    # The reactor effluent cooled to 40 C at 35 atm inside the unit: benzene
    # and toluene condense. The split is the one a FlashDrum finds for a
    # stream of the outlet's composition.
    feed = stream_of({Toluene: 100.0, Hydrogen: 400.0}, 893.15, p_atm=35.0)
    data, out = react(feed, reaction(), temperature=Temperature(313.15, "K"))
    assert data["phase"] == "two-phase" and out.phase == "two-phase"
    assert out.vapor_fraction == data["vapor_fraction"]
    assert out.density is None and out.specific_heat is None
    drum = FlashDrum("D-1")
    vapor, liquid = MaterialStream("V"), MaterialStream("L")
    drum.connect_inlet("in", stream_of({Toluene: 25.0, Hydrogen: 325.0, Benzene: 75.0, Methane: 75.0},
                                       313.15, p_atm=35.0))
    drum.connect_outlet("vapor", vapor)
    drum.connect_outlet("liquid", liquid)
    split = drum.simulate()
    assert data["vapor_fraction"] == pytest.approx(split["vapor_fraction"], rel=1e-9)
    assert data["k_values"] == pytest.approx(split["k_values"], rel=1e-9)
    # Its duty by hand: everything is a gas up to the outlet state, and what
    # ends in the liquid gives off its heat of vaporisation at 40 C.
    condensed = species_mol_s(liquid)
    terms = [75.0 * sensible(Toluene, 893.15, T_REF), 75.0 * sensible(Hydrogen, 893.15, T_REF),
             25.0 * sensible(Toluene, 893.15, 313.15), 325.0 * sensible(Hydrogen, 893.15, 313.15),
             75.0 * sensible(Benzene, T_REF, 313.15), 75.0 * sensible(Methane, T_REF, 313.15)]
    condensing = -sum(n * latent(cls, 313.15) for cls, n in ((Toluene, condensed["Toluene"]),
                                                             (Benzene, condensed["Benzene"])))
    expected, tolerance = by_hand(terms, 75.0 * DH_HDA + condensing)
    assert set(condensed) == {"Toluene", "Benzene"}
    assert data["duty_w"] == pytest.approx(expected, abs=tolerance)
    assert tolerance < 3e-5 * abs(expected)


def test_a_two_phase_feed_is_taken_with_its_vapour_fraction():
    # Benzene/toluene half vaporised by a Heater, then into the reactor.
    half = MaterialStream("half")
    boiler = Heater("E-1", vapor_fraction=0.5)
    boiler.connect_inlet("in", stream_of({Benzene: 50.0, Toluene: 50.0}, T_REF, phase="liquid"))
    boiler.connect_outlet("out", half)
    boiler.simulate()
    assert half.phase == "two-phase"
    disproportionation = {"Toluene": -2, "Benzene": 1, "pXylene": 1}
    # Nothing reacts: a Heater from the same two-phase stream.
    data, _ = react(half, reaction(disproportionation, key="Toluene", conversion=0.0, heat=DH_DISPROPORTIONATION),
                    temperature=Temperature(400, "K"))
    heater = Heater("E-2", temperature=Temperature(400, "K"))
    heated = MaterialStream("heated")
    heater.connect_inlet("in", half)
    heater.connect_outlet("out", heated)
    assert data["duty_w"] == pytest.approx(heater.simulate()["duty_w"], rel=1e-12)
    # 40 % of the toluene reacts: the balance, and the duty fed back.
    r = reaction(disproportionation, key="Toluene", conversion=0.4, heat=DH_DISPROPORTIONATION)
    reacted, out = react(half, r, temperature=Temperature(400, "K"))
    assert species_mol_s(out) == pytest.approx({"Benzene": 60.0, "Toluene": 30.0, "pXylene": 10.0}, rel=1e-9)
    assert out.phase == "gas"
    back, again = react(half, r, duty_w=reacted["duty_w"])
    assert again.temperature.to("K").value == pytest.approx(400.0, abs=2e-4)


def test_a_component_with_a_zero_fraction_in_the_feed_is_carried_as_nothing():
    t, p = Temperature(350, "K"), Pressure(1, "atm")
    feed = MaterialStream("feed", component=Mixture({Toluene: 1.0, Benzene: 0.0}, temperature=t, pressure=p,
                                                    phase="liquid"),
                          temperature=t, pressure=p, molar_flow=MolarFlowRate(100, "mol/s"), phase="liquid")
    r = reaction({"Toluene": -2, "Benzene": 1, "pXylene": 1}, key="Toluene", conversion=0.4,
                 heat=DH_DISPROPORTIONATION)
    data, out = react(feed, r, temperature=Temperature(350, "K"))
    same, _ = react(stream_of({Toluene: 100.0}, 350.0, phase="liquid"), r, temperature=Temperature(350, "K"))
    assert species_mol_s(out) == pytest.approx({"Toluene": 60.0, "Benzene": 20.0, "pXylene": 20.0}, rel=1e-12)
    assert data["duty_w"] == pytest.approx(same["duty_w"], rel=1e-12)


# ---------------------------------------------------------------------------
# Energy balance: duty given
# ---------------------------------------------------------------------------
def test_adiabatic_methane_flame_against_the_janaf_enthalpies():
    # Methane with 100 % excess air, both at 298.15 K, burnt completely
    # without heat loss: sum n_products (h_T - h_298) = -dH = 802 618 J per
    # mole of methane. With Perry's Table 2-180 (JANAF):
    #   1400 K: 55896 + 2 x 43493 + 2 x 36957 + 15.048 x 34936 = 742 500
    #   1500 K: 61705 + 2 x 48151 + 2 x 40599 + 15.048 x 38405 = 817 109
    # so T = 1400 + 100 (802 618 - 742 500) / (817 109 - 742 500) = 1480.6 K.
    # CoolProp's ideal gas heat capacities give 1480.59 K. The unit, with the
    # components' heat capacities: 1480.71 K.
    lo = sum(n * JANAF[1400][cls] for cls, n in FLAME_PRODUCTS.items())
    hi = sum(n * JANAF[1500][cls] for cls, n in FLAME_PRODUCTS.items())
    assert (lo, hi) == pytest.approx((742500.0, 817109.0), abs=1.0)
    t_table = 1400.0 + 100.0 * (-DH_METHANE_TO_CO2 - lo) / (hi - lo)
    assert t_table == pytest.approx(1480.58, abs=0.01)
    burn = reaction(COMBUSTION, key="Methane", conversion=1.0, heat=DH_METHANE_TO_CO2)
    data, out = react(stream_of(FLAME_FEED, T_REF), burn, duty_w=0.0)
    assert out.temperature.to("K").value == pytest.approx(t_table, abs=0.5)
    assert data["specification"] == "duty_w"
    assert data["duty_w"] == pytest.approx(0.0, abs=1e-3)
    assert data["heat_of_reaction_w"] == pytest.approx(DH_METHANE_TO_CO2, rel=1e-12)
    assert data["phase"] == "gas" and all(k == math.inf for k in data["k_values"].values())
    # Mass: 80.040 g of reactants, 80.040 g of products.
    assert data["mass_imbalance_kg_s"] == pytest.approx(0.0, abs=1e-12)
    assert out.mass_flow().to("kg/s").value == pytest.approx(kg_s(FLAME_FEED), rel=1e-12)


def test_adiabatic_temperature_rise_against_coolprop():
    CP = pytest.importorskip("CoolProp.CoolProp")

    def enthalpy(fluid, t_k, steps=20):
        """h(T) - h(298.15 K), J/mol: Simpson's rule on CoolProp's ideal gas heat capacity."""
        h = (t_k - T_REF) / steps
        total = sum((1 if j in (0, steps) else 4 if j % 2 else 2)
                    * CP.PropsSI("CP0MOLAR", "T", T_REF + j * h, "P", ATM, fluid) for j in range(steps + 1))
        return total * h / 3.0

    def adiabatic(n_in, n_out, heat, t_in):
        h_in = sum(n * enthalpy(fluid, t_in) for fluid, n in n_in.items())
        lo, hi = t_in, t_in + 2000.0
        for _ in range(26):
            mid = 0.5 * (lo + hi)
            if sum(n * enthalpy(fluid, mid) for fluid, n in n_out.items()) + heat < h_in:
                lo = mid
            else:
                hi = mid
        return 0.5 * (lo + hi)

    # Toluene hydrodealkylation, 75 % of the toluene, fed at 500 K: CoolProp
    # 614.78 K (all four ideal gas functions within their stated ranges), the
    # unit 615.45 K: 0.6 % more temperature rise.
    hda_in = {"Toluene": 100.0, "Hydrogen": 400.0}
    hda_out = {"Toluene": 25.0, "Hydrogen": 325.0, "Benzene": 75.0, "Methane": 75.0}
    reference = adiabatic(hda_in, hda_out, 75.0 * DH_HDA, 500.0)
    assert reference == pytest.approx(614.78, abs=0.05)
    data, _ = react(stream_of({Toluene: 100.0, Hydrogen: 400.0}, 500.0), reaction(), duty_w=0.0)
    assert data["temperature"].to("K").value - 500.0 == pytest.approx(reference - 500.0, rel=0.01)
    # The methane flame of the JANAF test: CoolProp 1480.59 K, the unit 1480.71 K.
    flame = adiabatic({"Methane": 1.0, "Oxygen": 4.0, "Nitrogen": FLAME_FEED[Nitrogen]},
                      {"CarbonDioxide": 1.0, "Water": 2.0, "Oxygen": 2.0, "Nitrogen": FLAME_FEED[Nitrogen]},
                      DH_METHANE_TO_CO2, T_REF)
    assert flame == pytest.approx(1480.59, abs=0.05)
    burnt, _ = react(stream_of(FLAME_FEED, T_REF),
                     reaction(COMBUSTION, key="Methane", conversion=1.0, heat=DH_METHANE_TO_CO2), duty_w=0.0)
    assert burnt["temperature"].to("K").value == pytest.approx(flame, abs=0.5)


def test_adiabatic_outlet_closes_the_balance_by_hand():
    # Feed at 620 C; with no heat exchanged the three terms of the
    # reference-state path add up to zero at the outlet temperature found.
    n_in = {Toluene: 100.0, Hydrogen: 400.0}
    n_out = {Toluene: 25.0, Hydrogen: 325.0, Benzene: 75.0, Methane: 75.0}
    data, out = react(stream_of(n_in, 893.15, p_atm=35.0), reaction(), duty_w=0.0)
    t_out = out.temperature.to("K").value
    assert t_out == pytest.approx(993.82, abs=0.01)
    residual = sum(n * sensible(cls, 893.15, T_REF) for cls, n in n_in.items()) + 75.0 * DH_HDA \
        + sum(n * sensible(cls, T_REF, t_out) for cls, n in n_out.items())
    # What is left over, as a temperature: the residual over the heat
    # capacity of the outlet (about 37 kW/K). The 8-interval Simpson rule of
    # the shared balance leaves 0.006 K.
    capacity = sum(n * molar_cp(cls, t_out, "gas") for cls, n in n_out.items())
    assert capacity == pytest.approx(37.0e3, rel=0.05)
    assert abs(residual) / capacity < 0.02
    assert abs(residual) < 1e-4 * abs(data["heat_of_reaction_w"])


@pytest.mark.parametrize("flows, t_in, phase, t_out, kwargs", [
    ({Toluene: 100.0, Hydrogen: 400.0}, 893.15, "gas", 950.0, {}),                 # heat removed
    ({Toluene: 100.0, Hydrogen: 400.0}, 700.0, "gas", 700.0, {}),                  # isothermal
    ({Toluene: 100.0, Hydrogen: 400.0}, 893.15, "gas", 330.0, {}),                 # condensing outlet
    ({Toluene: 100.0}, 298.15, "liquid", 350.0, {"reference_phase": "liquid"}),    # liquid phase
])
def test_the_duty_fed_back_returns_the_outlet_temperature(flows, t_in, phase, t_out, kwargs):
    if Hydrogen in flows:
        r = reaction()
    else:
        r = reaction({"Toluene": -2, "Benzene": 1, "pXylene": 1}, key="Toluene", conversion=0.4, heat=-5.0e3)
    by_temperature, first = react(stream_of(flows, t_in, p_atm=5.0, phase=phase), r,
                                  temperature=Temperature(t_out, "K"), **kwargs)
    by_duty, second = react(stream_of(flows, t_in, p_atm=5.0, phase=phase), r,
                            duty_w=by_temperature["duty_w"], **kwargs)
    assert second.temperature.to("K").value == pytest.approx(t_out, abs=2e-4)
    assert by_duty["duty_w"] == pytest.approx(by_temperature["duty_w"], rel=1e-6)
    assert by_duty["vapor_fraction"] == pytest.approx(by_temperature["vapor_fraction"], abs=1e-5)
    assert second.phase == first.phase
    assert species_mol_s(second) == pytest.approx(species_mol_s(first), rel=1e-12)


def test_an_endothermic_reaction_cools_an_adiabatic_reactor():
    # 2 benzene -> biphenyl + H2 takes up 12.73 kJ per mole of reaction.
    r = reaction({"Benzene": -2, "Biphenyl": 1, "Hydrogen": 1}, key="Benzene", conversion=0.2, heat=DH_BIPHENYL)
    data, out = react(stream_of({Benzene: 100.0, Hydrogen: 100.0}, 950.0), r, duty_w=0.0)
    assert data["heat_of_reaction_w"] == pytest.approx(10.0 * DH_BIPHENYL, rel=1e-12) and DH_BIPHENYL > 0
    assert out.temperature.to("K").value < 950.0
    heated, _ = react(stream_of({Benzene: 100.0, Hydrogen: 100.0}, 950.0), r, temperature=Temperature(950, "K"))
    assert heated["duty_w"] > 0


def test_a_heatflow_duty_is_accepted():
    by_number, a = react(stream_of({Benzene: 100.0, Hydrogen: 100.0}, 950.0),
                         reaction({"Benzene": -2, "Biphenyl": 1, "Hydrogen": 1}, key="Benzene",
                                  conversion=0.2, heat=DH_BIPHENYL), duty_w=2.0e5)
    by_heatflow, b = react(stream_of({Benzene: 100.0, Hydrogen: 100.0}, 950.0),
                           reaction({"Benzene": -2, "Biphenyl": 1, "Hydrogen": 1}, key="Benzene",
                                    conversion=0.2, heat=DH_BIPHENYL), duty_w=HeatFlow(200, "kW"))
    assert b.temperature.to("K").value == pytest.approx(a.temperature.to("K").value, abs=1e-4)
    assert by_heatflow["duty_w"] == pytest.approx(2.0e5, rel=1e-6)


# ---------------------------------------------------------------------------
# Pressure, empty streams
# ---------------------------------------------------------------------------
def test_the_outlet_pressure_defaults_to_the_inlet_pressure():
    data, out = react(stream_of({Toluene: 100.0, Hydrogen: 400.0}, 893.15, p_atm=35.0), reaction(), duty_w=0.0)
    assert out.pressure.to("Pa").value == pytest.approx(35.0 * ATM)
    assert data["pressure_drop"].to("Pa").value == pytest.approx(0.0, abs=1e-6)
    assert data["inlet_pressure"].to("Pa").value == pytest.approx(35.0 * ATM)


def test_pressure_drop_and_outlet_pressure_give_the_same_outlet():
    by_drop, a = react(stream_of({Toluene: 100.0, Hydrogen: 400.0}, 893.15, p_atm=35.0), reaction(),
                       duty_w=0.0, pressure_drop=Pressure(2, "atm"))
    by_pressure, b = react(stream_of({Toluene: 100.0, Hydrogen: 400.0}, 893.15, p_atm=35.0), reaction(),
                           duty_w=0.0, pressure=Pressure(33, "atm"))
    assert a.pressure.to("Pa").value == pytest.approx(33.0 * ATM)
    assert b.pressure.to("Pa").value == pytest.approx(33.0 * ATM)
    assert by_drop["pressure_drop"].to("Pa").value == pytest.approx(2.0 * ATM)
    # Enthalpies do not depend on pressure: the same outlet temperature.
    assert a.temperature.to("K").value == pytest.approx(b.temperature.to("K").value, abs=1e-4)
    assert a.temperature.to("K").value == pytest.approx(993.82, abs=0.01)


def test_a_stream_with_no_flow_gets_its_outlet_state_and_no_duty():
    t, p = Temperature(893.15, "K"), Pressure(35, "atm")
    feed = MaterialStream("empty", component=Mixture({Toluene: 0.2, Hydrogen: 0.8}, temperature=t, pressure=p,
                                                     phase="gas"),
                          temperature=t, pressure=p, mass_flow=MassFlowRate(0, "kg/s"), phase="gas")
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        data, out = react(feed, reaction(), temperature=Temperature(900, "K"))
    assert out.mass_flow().value == 0.0 and out.molar_flow().value == 0.0
    # The composition is the one the reactions would give.
    assert out.components == pytest.approx({"Toluene": 0.05, "Hydrogen": 0.65, "Benzene": 0.15, "Methane": 0.15},
                                           rel=1e-12)
    assert out.temperature.to("K").value == pytest.approx(900.0, abs=1e-4)
    assert data["duty_w"] == 0.0 and data["heat_of_reaction_w"] == 0.0
    assert data["extents"][0].to("mol/s").value == 0.0
    adiabatic, same = react(feed, reaction(), duty_w=0.0)
    assert same.temperature.to("K").value == pytest.approx(893.15, abs=1e-4)
    with pytest.raises(ValueError, match="has no flow, so it cannot take up a duty"):
        react(feed, reaction(), duty_w=1.0e3)


# ---------------------------------------------------------------------------
# In a flowsheet
# ---------------------------------------------------------------------------
def hda_loop(conversion=0.75):
    """Fresh toluene and hydrogen, a mixer, the reactor, and a separator that recycles the toluene."""
    fresh = stream_of({Toluene: 100.0, Hydrogen: 400.0}, 893.15, p_atm=35.0, name="fresh")
    s = {k: MaterialStream(k) for k in ("mixed", "effluent", "recycle", "product")}
    s["fresh"] = fresh
    u = {
        "mixer": Mixer("M-101"),
        "reactor": equipment.ConversionReactor("R-101", reaction(conversion=conversion), duty_w=0.0),
        "separator": ComponentSeparator("S-101", {"Toluene": 1.0}, outlet_names=("recycle", "product"),
                                        temperature={"recycle": Temperature(893.15, "K")}),
    }
    connections = [
        (s["fresh"], u["mixer"], "in1"),
        (s["mixed"], u["mixer"], "out", u["reactor"], "in"),
        (s["effluent"], u["reactor"], "out", u["separator"], "in"),
        (s["recycle"], u["separator"], "recycle", u["mixer"], "in2"),
        (s["product"], u["separator"], "product"),
    ]
    return u, s, connections


def test_reactor_in_a_flowsheet():
    feed = stream_of({Toluene: 100.0, Hydrogen: 400.0}, 893.15, p_atm=35.0)
    hot, cold, vapor, liquid = (MaterialStream(k) for k in ("hot", "cold", "vapor", "liquid"))
    reactor = equipment.ConversionReactor("R-101", reaction(), duty_w=0.0)
    cooler = Heater("E-101", temperature=Temperature(313.15, "K"))
    drum = FlashDrum("V-101")
    fs = Flowsheet("Once through")
    fs.connect(feed, reactor, "in")
    fs.connect(hot, reactor, "out", cooler, "in")
    fs.connect(cold, cooler, "out", drum, "in")
    drum.connect_outlet("vapor", vapor)
    drum.connect_outlet("liquid", liquid)
    fs.run()
    assert hot.temperature.to("K").value == pytest.approx(993.82, abs=0.01)
    assert species_mol_s(hot) == pytest.approx({"Toluene": 25.0, "Hydrogen": 325.0, "Benzene": 75.0,
                                                "Methane": 75.0}, rel=1e-12)
    # The drum's two outlets hold what the reactor made.
    total = {name: species_mol_s(vapor).get(name, 0.0) + species_mol_s(liquid).get(name, 0.0)
             for name in ("Toluene", "Hydrogen", "Benzene", "Methane")}
    assert total == pytest.approx({"Toluene": 25.0, "Hydrogen": 325.0, "Benzene": 75.0, "Methane": 75.0}, rel=1e-9)
    assert set(liquid.components) == {"Toluene", "Benzene"}
    rows = {row["stream"]: row for row in fs.stream_table()}
    assert rows["hot"]["from"] == "R-101:out" and rows["hot"]["to"] == "E-101:in"
    assert rows["hot"]["phase"] == "gas"


def test_reactor_in_a_recycle_loop_reaches_the_analytic_steady_state():
    # Per pass 75 % of the toluene reacts and the rest comes back, so at
    # steady state the reactor is fed F / X = 100 / 0.75 mol/s of toluene and
    # converts all the fresh toluene: 100 mol/s of benzene and of methane
    # leave, with 300 mol/s of hydrogen.
    u, s, connections = hda_loop()
    fs = Flowsheet("HDA")
    for connection in connections[:-1]:
        fs.connect(*connection)
    u["separator"].connect_outlet("product", s["product"])
    report = fs.run(tolerance=1e-10)
    assert report["converged"]
    assert report["loops"][0]["units"] == ["M-101", "R-101", "S-101"]
    assert report["loops"][0]["tear_streams"] == ["recycle"]
    assert species_mol_s(s["mixed"]) == pytest.approx({"Toluene": 100.0 / 0.75, "Hydrogen": 400.0}, rel=1e-8)
    assert species_mol_s(s["recycle"]) == pytest.approx({"Toluene": 100.0 / 0.75 - 100.0}, rel=1e-7)
    assert species_mol_s(s["product"]) == pytest.approx({"Hydrogen": 300.0, "Benzene": 100.0, "Methane": 100.0},
                                                        rel=1e-8)
    data = u["reactor"].data
    assert data["extents"][0].to("mol/s").value == pytest.approx(100.0, rel=1e-8)
    assert data["conversions"]["Toluene"] == pytest.approx(0.75, rel=1e-12)
    # The plant's mass balance: fresh in, product out, to the rounding of the
    # molecular weights (100 mol/s x 0.002 g/mol = 0.2 g/s in 10 kg/s).
    m_fresh = kg_s({Toluene: 100.0, Hydrogen: 400.0})
    m_product = s["product"].mass_flow().to("kg/s").value
    assert m_product - m_fresh == pytest.approx(100.0 * 0.002 / 1000.0, rel=1e-5)
    assert data["mass_imbalance_kg_s"] == pytest.approx(100.0 * 0.002 / 1000.0, rel=1e-5)
    assert abs(m_product - m_fresh) / m_fresh < 2.1e-5


def test_reactor_in_the_flowsheet_engine():
    u, s, connections = hda_loop()
    results = FlowsheetEngine("HDA").fit(connections=connections).run()
    assert results.converged is True
    (loop,) = results["run_order"]
    assert loop["loop"] == ["M-101", "R-101", "S-101"] and loop["tear_streams"] == ["recycle"]
    assert results["units"]["R-101"]["type"] == "ConversionReactor"
    assert results.unit("R-101")["extents"][0].to("mol/s").value == pytest.approx(100.0, rel=1e-5)
    assert results.stream("product")["molar_flow"].to("mol/s").value == pytest.approx(500.0, rel=1e-5)
    assert results["warnings"] == []


def test_reactor_docs_example_output():
    # docs/user-guide/equipment/flowsheet_units.md, "ConversionReactor": the example and the numbers quoted with it.
    import contextlib
    import io
    import pathlib
    import re

    page = pathlib.Path(__file__).resolve().parents[1] / "docs/user-guide/equipment/flowsheet_units.md"
    text = page.read_text(encoding="utf-8")
    section = text.split("\n## ConversionReactor\n", 1)[1].split("\n## Recycle loops\n", 1)[0]
    code = re.search(r"```python\n(.*?)```", section, re.S).group(1)
    shown = re.search(r"```\n(Flowsheet: .*?)```", section, re.S).group(1)
    out = io.StringIO()
    scope = {}
    with contextlib.redirect_stdout(out):
        exec(compile(code, str(page), "exec"), scope)
    assert out.getvalue() == shown
    data = scope["reactor"].data
    assert scope["report"]["converged"] and scope["report"]["loops"][0]["iterations"] == 4
    assert data["extents"][0].to("mol/s").value == pytest.approx(100.0, rel=1e-6)
    assert data["conversions"] == pytest.approx({"Toluene": 0.75, "Hydrogen": 0.25}, rel=1e-6)
    assert data["heat_of_reaction_w"] == pytest.approx(-4181.0e3, rel=1e-6)
    assert data["duty_w"] == pytest.approx(0.0, abs=1.0)
    assert data["temperature"].to("K").value - 273.15 == pytest.approx(729.38, abs=0.005)
    assert data["mass_imbalance_kg_s"] == pytest.approx(0.0002, rel=1e-3)
    assert scope["separator"].data["duty_w"] == pytest.approx(-930.9e3, abs=50.0)


# ---------------------------------------------------------------------------
# Arguments
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("conversion", [-0.1, 1.5, float("nan"), True, "0.5", None])
def test_the_conversion_must_be_between_0_and_1(conversion):
    with pytest.raises(ValueError, match="conversion must be a number between 0 and 1"):
        reaction(conversion=conversion)


@pytest.mark.parametrize("heat", [float("nan"), float("inf"), True, "-41810", None])
def test_the_heat_of_reaction_must_be_a_finite_number(heat):
    with pytest.raises(ValueError, match="heat_of_reaction_j_mol must be a finite number of J per mole of reaction"):
        reaction(heat=heat)


def test_the_stoichiometry_is_checked():
    with pytest.raises(TypeError, match="stoichiometry must be a dict"):
        reaction([("Toluene", -1), ("Benzene", 1)])
    with pytest.raises(ValueError, match="'Tolueen' is not the name of a component of the package"):
        reaction({"Tolueen": -1, "Hydrogen": -1, "Benzene": 1, "Methane": 1}, key="Hydrogen")
    with pytest.raises(TypeError, match="must be a component name, class or instance"):
        reaction({42: -1, "Benzene": 1})
    with pytest.raises(TypeError, match="must be a component name, class or instance"):
        reaction({Mixture({Benzene: 0.5, Toluene: 0.5}): -1, "Benzene": 1})
    with pytest.raises(ValueError, match="the stoichiometric number of Hydrogen must be a finite number"):
        reaction({"Toluene": -1, "Hydrogen": float("nan"), "Benzene": 1, "Methane": 1})
    with pytest.raises(ValueError, match="the stoichiometric number of Hydrogen is zero"):
        reaction({"Toluene": -1, "Hydrogen": 0, "Benzene": 1, "Methane": 1})
    with pytest.raises(ValueError, match="Toluene is given two stoichiometric numbers"):
        reaction({"Toluene": -1, Toluene: -1, "Hydrogen": -2, "Benzene": 2, "Methane": 2})
    with pytest.raises(ValueError, match="needs at least one reactant .* and one product"):
        reaction({"Toluene": 1, "Hydrogen": 1})
    with pytest.raises(ValueError, match="needs at least one reactant .* and one product"):
        reaction({"Toluene": -1, "Hydrogen": -1})


def test_the_key_must_be_a_reactant():
    with pytest.raises(ValueError, match=r"the key Benzene is not a reactant of the reaction \(Toluene, Hydrogen\)"):
        reaction(key="Benzene")
    with pytest.raises(ValueError, match="the key Water is not a reactant"):
        reaction(key="Water")
    with pytest.raises(ValueError, match="'Tolueen' is not the name of a component"):
        reaction(key="Tolueen")


def test_exactly_one_of_temperature_and_duty_is_needed():
    with pytest.raises(ValueError, match=r"give exactly one of temperature and duty_w \(none given"):
        equipment.ConversionReactor("R-1", reaction())
    with pytest.raises(ValueError, match=r"give exactly one of temperature and duty_w \(temperature, duty_w given"):
        equipment.ConversionReactor("R-1", reaction(), temperature=Temperature(900, "K"), duty_w=0.0)


@pytest.mark.parametrize("duty", [float("nan"), float("inf"), "0", True])
def test_the_duty_must_be_a_finite_number(duty):
    with pytest.raises(ValueError, match="duty_w must be a finite number of watts"):
        equipment.ConversionReactor("R-1", reaction(), duty_w=duty)


def test_types_are_checked():
    with pytest.raises(TypeError, match="reactions must be a Reaction or a list of Reaction objects"):
        equipment.ConversionReactor("R-1", HDA, duty_w=0.0)
    with pytest.raises(TypeError, match="reactions must be a Reaction or a list of Reaction objects"):
        equipment.ConversionReactor("R-1", [], duty_w=0.0)
    with pytest.raises(TypeError, match="reactions must be a Reaction or a list of Reaction objects"):
        equipment.ConversionReactor("R-1", [reaction(), "Toluene -> Benzene"], duty_w=0.0)
    with pytest.raises(TypeError, match="temperature must be a Temperature"):
        equipment.ConversionReactor("R-1", reaction(), temperature=900.0)
    with pytest.raises(TypeError, match="pressure must be a Pressure"):
        equipment.ConversionReactor("R-1", reaction(), duty_w=0.0, pressure=101325.0)
    with pytest.raises(TypeError, match="pressure_drop must be a Pressure"):
        equipment.ConversionReactor("R-1", reaction(), duty_w=0.0, pressure_drop=0.2)
    with pytest.raises(TypeError, match="reference_temperature must be a Temperature"):
        equipment.ConversionReactor("R-1", reaction(), duty_w=0.0, reference_temperature=298.15)


def test_the_reference_phases_are_checked():
    with pytest.raises(ValueError, match="reference_phase must be 'gas' or 'liquid', not 'solid'"):
        equipment.ConversionReactor("R-1", reaction(), duty_w=0.0, reference_phase="solid")
    with pytest.raises(ValueError, match="the reference phase of Benzene must be 'gas' or 'liquid'"):
        equipment.ConversionReactor("R-1", reaction(), duty_w=0.0, reference_phase={"Benzene": None})
    with pytest.raises(ValueError, match="reference_phase names Water, which takes part in no reaction"):
        equipment.ConversionReactor("R-1", reaction(), duty_w=0.0, reference_phase={"Water": "liquid"})
    with pytest.raises(ValueError, match="Benzene is given two reference phases"):
        equipment.ConversionReactor("R-1", reaction(), duty_w=0.0,
                                    reference_phase={"Benzene": "liquid", Benzene: "gas"})
    # Hydrogen and methane are above their critical temperatures at 25 C.
    with pytest.raises(ValueError, match="Hydrogen, Methane cannot be a liquid at the reference temperature"):
        equipment.ConversionReactor("R-1", reaction(), duty_w=0.0, reference_phase="liquid")
    reactor = equipment.ConversionReactor("R-1", reaction(), duty_w=0.0,
                                          reference_phase={"Toluene": "liquid", "benzene": "Liquid"})
    assert reactor.reference_phase == {"Toluene": "liquid", "Hydrogen": "gas", "Benzene": "liquid",
                                       "Methane": "gas"}
    assert equipment.ConversionReactor("R-1", reaction(), duty_w=0.0, reference_phase="vapor").reference_phase \
        == {"Toluene": "gas", "Hydrogen": "gas", "Benzene": "gas", "Methane": "gas"}


def test_outlet_pressure_and_pressure_drop_together_are_refused():
    with pytest.raises(ValueError, match="give the outlet pressure or the pressure drop, not both"):
        equipment.ConversionReactor("R-1", reaction(), duty_w=0.0, pressure=Pressure(1, "atm"),
                                    pressure_drop=Pressure(0.1, "atm"))


def test_a_drop_larger_than_the_inlet_pressure_is_refused():
    with pytest.raises(ValueError, match="the outlet pressure must be positive"):
        react(stream_of({Toluene: 100.0, Hydrogen: 400.0}, 893.15, p_atm=1.0), reaction(), duty_w=0.0,
              pressure_drop=Pressure(2, "atm"))


def test_a_reactor_cannot_raise_the_pressure():
    with pytest.raises(ValueError, match="a reactor cannot raise the pressure"):
        react(stream_of({Toluene: 100.0, Hydrogen: 400.0}, 893.15, p_atm=1.0), reaction(), duty_w=0.0,
              pressure=Pressure(2, "atm"))


def test_a_species_with_a_liquid_reference_cannot_leave_above_its_critical_temperature():
    # The gross heat of combustion (water formed as a liquid) with an outlet
    # at 1000 K: the balance would heat liquid water past 647 K.
    gross = reaction(COMBUSTION, key="Methane", conversion=1.0, heat=DH_METHANE_TO_CO2 - 2 * latent(Water, T_REF))
    with pytest.raises(ValueError, match="give the heat of reaction with that species as a gas"):
        react(stream_of(FLAME_FEED, T_REF), gross, temperature=Temperature(1000, "K"),
              reference_phase={"Water": "liquid"})
    with pytest.raises(ValueError, match="no outlet temperature closes the energy balance with a duty of 0 W"):
        react(stream_of(FLAME_FEED, T_REF), gross, duty_w=0.0, reference_phase={"Water": "liquid"})


def test_unconnected_ports_and_bad_streams_are_refused():
    reactor = equipment.ConversionReactor("R-1", reaction(), duty_w=0.0)
    with pytest.raises(ValueError, match="inlet port 'in' is not connected"):
        reactor.simulate()
    reactor.connect_inlet("in", stream_of({Toluene: 100.0, Hydrogen: 400.0}, 893.15))
    with pytest.raises(ValueError, match="outlet port 'out' is not connected"):
        reactor.simulate()
    with pytest.raises(ValueError, match="has no component"):
        react(MaterialStream("bare", temperature=Temperature(300, "K"), pressure=Pressure(1, "atm"),
                             mass_flow=MassFlowRate(1, "kg/s")), reaction(), duty_w=0.0)
    with pytest.raises(ValueError, match="outlet temperature must be above 0 K"):
        react(stream_of({Toluene: 100.0, Hydrogen: 400.0}, 893.15), reaction(), temperature=Temperature(0, "K"))
