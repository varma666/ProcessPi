"""FlashDrum: Rachford-Rice against Perry's closed form, equilibrium, balances, limits, duty, ports."""

from math import inf

import pytest

from processpi.components import Benzene, Methane, Mixture, Oxylene, Toluene, Water
from processpi.equipment import FlashDrum, Splitter
from processpi.equipment.flash import rachford_rice
from processpi.integration.flowsheet import Flowsheet
from processpi.streams import MaterialStream
from processpi.units import (
    Density, MassFlowRate, MolarFlowRate, Pressure, SpecificHeat, Temperature, VolumetricFlowRate,
)

ATM = Pressure(1, "atm")
BTX_HALF = {Benzene: 0.5, Toluene: 0.5}


def feed_stream(composition, t_c, mol_s=100.0, pressure=ATM, phase="liquid"):
    t = Temperature(t_c, "C")
    if len(composition) == 1:
        (cls,) = composition
        component = cls(temperature=t, pressure=pressure, phase=phase)
    else:
        component = Mixture(composition, temperature=t, pressure=pressure, phase=phase)
    return MaterialStream("feed", component=component, temperature=t, pressure=pressure,
                          molar_flow=MolarFlowRate(mol_s, "mol/s"), phase=phase)


def flash(feed, **kwargs):
    drum = FlashDrum("D1", **kwargs)
    vapor, liquid = MaterialStream("V"), MaterialStream("L")
    drum.connect_inlet("in", feed)
    drum.connect_outlet("vapor", vapor)
    drum.connect_outlet("liquid", liquid)
    return drum, vapor, liquid


def k_raoult(cls, t_k, p_pa):
    """K = Psat / P, straight from the component's vapour pressure."""
    return cls(temperature=Temperature(t_k, "K"), pressure=Pressure(p_pa, "Pa")).vapor_pressure().value / p_pa


def latent_j_mol(cls, t_k):
    return cls(temperature=Temperature(t_k, "K")).enthalpy().value * cls.molecular_weight / 1000.0


def sensible_j_mol(cls, phase, pressure, t_from_k, t_to_k, steps=2000):
    """integral(cp dT), J/mol, trapezoidal rule on a fine grid (not the drum's Simpson rule)."""
    h = (t_to_k - t_from_k) / steps
    cp = [cls(temperature=Temperature(t_from_k + j * h, "K"), pressure=pressure, phase=phase)
          .specific_heat().value for j in range(steps + 1)]
    return h * (sum(cp) - 0.5 * (cp[0] + cp[-1])) * cls.molecular_weight / 1000.0


def feed_kg_s(feed):
    """A feed given as mol/s has no stored mass flow: m = n M."""
    return feed.molar_flow().value * feed.component.molecular_weight / 1000.0


def species_flows(stream):
    """{name: mol/s} of an outlet."""
    n = stream.molar_flow().value
    return {name: x * n for name, x in stream.components.items()}


# ----------------------------------------------------------------------
# Equilibrium and balances
# ----------------------------------------------------------------------
def test_binary_flash_matches_perrys_closed_form():
    # Perry's 8th ed., p. 13-16: for a binary with K1, K2 fixed by T and P,
    # x1 = (1 - K2)/(K1 - K2), y1 = (K1 K2 - K1)/(K2 - K1),
    # V/F = [z1 (K1 - K2)/(1 - K2) - 1]/(K1 - 1).
    drum, vapor, liquid = flash(feed_stream(BTX_HALF, 95))
    data = drum.simulate()
    t_k, p_pa = 368.15, 101325.0
    k1, k2 = k_raoult(Benzene, t_k, p_pa), k_raoult(Toluene, t_k, p_pa)
    x1 = (1 - k2) / (k1 - k2)
    y1 = (k1 * k2 - k1) / (k2 - k1)
    psi = (0.5 * (k1 - k2) / (1 - k2) - 1) / (k1 - 1)
    assert 0 < psi < 1
    assert data["vapor_fraction"] == pytest.approx(psi, rel=1e-9)
    assert liquid.components["Benzene"] == pytest.approx(x1, rel=1e-9)
    assert vapor.components["Benzene"] == pytest.approx(y1, rel=1e-9)
    assert data["k_values"]["Benzene"] == pytest.approx(k1, rel=1e-12)
    # Textbook Antoine values at 95 C are 1176 and 476 mmHg (K = 1.547, 0.626).
    assert k1 == pytest.approx(1.547, abs=0.01)
    assert k2 == pytest.approx(0.626, abs=0.01)


def test_ternary_flash_is_at_equilibrium_and_conserves_every_species():
    z = {Benzene: 0.3, Toluene: 0.3, Oxylene: 0.4}
    feed = feed_stream(z, 115, mol_s=50.0)
    drum, vapor, liquid = flash(feed)
    data = drum.simulate()
    assert 0 < data["vapor_fraction"] < 1
    t_k, p_pa = 388.15, 101325.0
    for name, cls in (("Benzene", Benzene), ("Toluene", Toluene), ("o-Xylene", Oxylene)):
        name = next(n for n in vapor.components if n.replace("-", "").lower() == name.replace("-", "").lower())
        assert vapor.components[name] == pytest.approx(k_raoult(cls, t_k, p_pa) * liquid.components[name], rel=1e-9)
    assert sum(vapor.components.values()) == pytest.approx(1.0, abs=1e-12)
    assert sum(liquid.components.values()) == pytest.approx(1.0, abs=1e-12)
    v, l = species_flows(vapor), species_flows(liquid)
    for cls, zi in z.items():
        assert v[cls.name] + l[cls.name] == pytest.approx(50.0 * zi, rel=1e-12)
    assert vapor.mass_flow().value + liquid.mass_flow().value == pytest.approx(feed_kg_s(feed), rel=1e-12)
    assert data["vapor_molar_flow"].value + data["liquid_molar_flow"].value == pytest.approx(50.0, rel=1e-12)


def test_outlets_carry_the_drum_state_and_their_phase_properties():
    drum, vapor, liquid = flash(feed_stream(BTX_HALF, 95))
    drum.simulate()
    for s in (vapor, liquid):
        assert s.temperature.value == pytest.approx(368.15)
        assert s.pressure.value == pytest.approx(101325.0)
        assert s.basis == "mole"
    assert vapor.phase == "gas" and liquid.phase == "liquid"
    assert isinstance(vapor.component, Mixture) and isinstance(liquid.component, Mixture)
    # Ideal gas: rho = P M / (R T).
    mw = vapor.component.molecular_weight
    assert vapor.density.value == pytest.approx(101325.0 * mw / 1000 / (8.314 * 368.15), rel=1e-3)
    assert 700 < liquid.density.value < 900


def test_bubble_and_dew_pressures_bound_the_two_phase_region():
    t = Temperature(95, "C")
    mix = Mixture(BTX_HALF, temperature=t, pressure=ATM)
    p_bubble, p_dew = mix.bubble_pressure().value, mix.dew_pressure().value

    above_bubble = flash(feed_stream(BTX_HALF, 95), pressure=Pressure(p_bubble * (1 + 1e-6), "Pa"))[0].simulate()
    below_dew = flash(feed_stream(BTX_HALF, 95), pressure=Pressure(p_dew * (1 - 1e-6), "Pa"))[0].simulate()
    assert above_bubble["vapor_fraction"] == 0.0
    assert below_dew["vapor_fraction"] == 1.0

    # Just inside the bubble point the first bubble has y_i = K_i z_i (Perry Eq. 13-15).
    p = p_bubble * (1 - 1e-7)
    drum, vapor, _ = flash(feed_stream(BTX_HALF, 95), pressure=Pressure(p, "Pa"))
    data = drum.simulate()
    assert 0 < data["vapor_fraction"] < 1e-5
    assert vapor.components["Benzene"] == pytest.approx(k_raoult(Benzene, 368.15, p) * 0.5, rel=1e-4)


def test_a_subcooled_feed_leaves_as_liquid_only():
    feed = feed_stream(BTX_HALF, 50)
    drum, vapor, liquid = flash(feed)
    data = drum.simulate()
    assert data["vapor_fraction"] == 0.0
    assert vapor.mass_flow() is None or vapor.mass_flow().value == 0.0
    assert liquid.mass_flow().value == pytest.approx(feed_kg_s(feed), rel=1e-12)
    # The empty outlet carries the feed composition.
    assert vapor.components == pytest.approx({"Benzene": 0.5, "Toluene": 0.5})
    assert liquid.components == pytest.approx({"Benzene": 0.5, "Toluene": 0.5})


def test_a_superheated_feed_leaves_as_vapour_only():
    feed = feed_stream(BTX_HALF, 150, phase="gas")
    drum, vapor, liquid = flash(feed)
    data = drum.simulate()
    assert data["vapor_fraction"] == 1.0
    assert liquid.mass_flow() is None or liquid.mass_flow().value == 0.0
    assert vapor.mass_flow().value == pytest.approx(feed_kg_s(feed), rel=1e-12)


def test_a_supercritical_component_goes_to_the_vapour():
    # Methane (Tc 190.6 K) at 300 K has no vapour pressure: K is infinite.
    feed = feed_stream({Methane: 0.2, Benzene: 0.8}, 300 - 273.15, pressure=Pressure(5, "bar"), phase="gas")
    drum, vapor, liquid = flash(feed)
    data = drum.simulate()
    assert data["k_values"]["Methane"] == inf
    assert "Methane" not in liquid.components
    assert species_flows(vapor)["Methane"] == pytest.approx(20.0, rel=1e-12)
    assert 0 < data["vapor_fraction"] < 1
    # Benzene in the vapour is at its partial pressure: y = Psat / P.
    assert vapor.components["Benzene"] == pytest.approx(k_raoult(Benzene, 300.0, 5e5) * liquid.components["Benzene"], rel=1e-9)
    assert liquid.components == pytest.approx({"Benzene": 1.0})


def test_drum_temperature_and_pressure_default_to_the_feed():
    drum, vapor, _ = flash(feed_stream(BTX_HALF, 95))
    data = drum.simulate()
    assert data["temperature"].value == pytest.approx(368.15)
    assert data["pressure"].value == pytest.approx(101325.0)

    drum, vapor, _ = flash(feed_stream(BTX_HALF, 95), temperature=Temperature(100, "C"), pressure=Pressure(1.2, "atm"))
    data = drum.simulate()
    assert vapor.temperature.value == pytest.approx(373.15)
    assert vapor.pressure.value == pytest.approx(1.2 * 101325.0)
    assert data["k_values"]["Toluene"] == pytest.approx(k_raoult(Toluene, 373.15, 1.2 * 101325.0), rel=1e-12)


def test_a_pure_component_is_all_liquid_or_all_vapour():
    water = {Water: 1.0}
    cold = flash(feed_stream(water, 90))[0].simulate()
    drum, vapor, liquid = flash(feed_stream(water, 90), temperature=Temperature(110, "C"))
    hot = drum.simulate()
    assert cold["vapor_fraction"] == 0.0
    assert hot["vapor_fraction"] == 1.0
    assert isinstance(vapor.component, Water)


def test_rachford_rice_limits():
    assert rachford_rice({"a": 0.5, "b": 0.5}, {"a": inf, "b": inf}) == 1.0
    assert rachford_rice({"a": 0.5, "b": 0.5}, {"a": 0.1, "b": 0.2}) == 0.0
    assert rachford_rice({"a": 0.5, "b": 0.5}, {"a": 5.0, "b": 2.0}) == 1.0
    # Perry's binary closed form: V/F = [z1 (K1 - K2)/(1 - K2) - 1]/(K1 - 1) = 0.5 for z1 = 0.5, K = 2 and 0.5.
    assert rachford_rice({"a": 0.5, "b": 0.5}, {"a": 2.0, "b": 0.5}) == pytest.approx(0.5, abs=1e-14)
    # ... and exactly the dew point (V/F = 1) for K = 2 and 2/3.
    assert rachford_rice({"a": 0.5, "b": 0.5}, {"a": 2.0, "b": 2.0 / 3.0}) == pytest.approx(1.0, abs=1e-14)


# ----------------------------------------------------------------------
# Duty
# ----------------------------------------------------------------------
def test_duty_at_the_feed_temperature_is_the_latent_heat_of_the_vapour():
    drum, vapor, _ = flash(feed_stream(BTX_HALF, 95))
    data = drum.simulate()
    v = species_flows(vapor)
    expected = v["Benzene"] * latent_j_mol(Benzene, 368.15) + v["Toluene"] * latent_j_mol(Toluene, 368.15)
    assert data["duty_w"] == pytest.approx(expected, rel=1e-9)
    assert data["duty_w"] > 0


def test_duty_of_heating_a_subcooled_liquid_is_its_sensible_heat():
    drum, _, _ = flash(feed_stream(BTX_HALF, 30), temperature=Temperature(60, "C"))
    data = drum.simulate()
    assert data["vapor_fraction"] == 0.0
    expected = sum(50.0 * sensible_j_mol(cls, "liquid", ATM, 303.15, 333.15) for cls in BTX_HALF)
    assert data["duty_w"] == pytest.approx(expected, rel=1e-6)


def test_duty_is_negative_when_a_vapour_feed_partly_condenses():
    drum, _, liquid = flash(feed_stream(BTX_HALF, 150, phase="gas"), temperature=Temperature(95, "C"))
    data = drum.simulate()
    l = species_flows(liquid)
    expected = sum(
        50.0 * sensible_j_mol(cls, "gas", ATM, 423.15, 368.15) - l[cls.name] * latent_j_mol(cls, 368.15)
        for cls in BTX_HALF
    )
    assert data["duty_w"] < 0
    assert data["duty_w"] == pytest.approx(expected, rel=1e-6)


def test_a_two_phase_feed_flashed_at_its_own_state_needs_no_heat():
    feed = feed_stream(BTX_HALF, 95)
    feed.phase = "two-phase"         # as an upstream unit would label it
    data = flash(feed)[0].simulate()
    assert 0 < data["vapor_fraction"] < 1
    assert abs(data["duty_w"]) < 1e-6 * 1e6


# ----------------------------------------------------------------------
# Ports and refusals
# ----------------------------------------------------------------------
def test_a_feed_without_a_component_is_refused():
    feed = MaterialStream("oil", temperature=Temperature(95, "C"), pressure=ATM,
                          density=Density(800, "kg/m3"), specific_heat=SpecificHeat(2000, "J/kgK"),
                          flow_rate=VolumetricFlowRate(0.01, "m3/s"))
    with pytest.raises(ValueError, match="has no component"):
        flash(feed)[0].simulate()


def test_unconnected_ports_are_refused():
    drum = FlashDrum("D1")
    with pytest.raises(ValueError, match="inlet port 'in'"):
        drum.simulate()
    drum.connect_inlet("in", feed_stream(BTX_HALF, 95))
    drum.connect_outlet("vapor", MaterialStream("V"))
    with pytest.raises(ValueError, match="outlet port 'liquid'"):
        drum.simulate()
    with pytest.raises(ValueError, match="not defined"):
        drum.connect_outlet("bottoms", MaterialStream("B"))


def test_a_non_positive_drum_pressure_is_refused():
    with pytest.raises(ValueError, match="pressure must be positive"):
        flash(feed_stream(BTX_HALF, 95), pressure=Pressure(0, "Pa"))[0].simulate()


def test_a_mass_flow_feed_gives_the_same_split_as_a_molar_one():
    molar = feed_stream(BTX_HALF, 95)
    t = Temperature(95, "C")
    mass = MaterialStream("feed", component=Mixture(BTX_HALF, temperature=t, pressure=ATM, phase="liquid"),
                          temperature=t, pressure=ATM, mass_flow=MassFlowRate(feed_kg_s(molar), "kg/s"),
                          phase="liquid")
    a = flash(molar)[0].simulate()
    b = flash(mass)[0].simulate()
    assert b["vapor_fraction"] == pytest.approx(a["vapor_fraction"], rel=1e-12)
    assert b["vapor_flow"].value == pytest.approx(a["vapor_flow"].value, rel=1e-9)


# ----------------------------------------------------------------------
# Flowsheet
# ----------------------------------------------------------------------
def test_flash_drum_in_a_flowsheet_feeds_a_splitter():
    feed = feed_stream(BTX_HALF, 95)
    vapor, liquid = MaterialStream("V"), MaterialStream("L")
    product, recycle = MaterialStream("product"), MaterialStream("recycle")
    drum = FlashDrum("D1")
    split = Splitter("S1", {"product": 0.7, "recycle": 0.3})

    fs = Flowsheet("flash")
    fs.connect(liquid, drum, "liquid", split, "in")
    fs.connect(feed, drum, "in")
    drum.connect_outlet("vapor", vapor)
    split.connect_outlet("product", product)
    split.connect_outlet("recycle", recycle)
    fs.run()

    total = vapor.mass_flow().value + product.mass_flow().value + recycle.mass_flow().value
    assert total == pytest.approx(feed_kg_s(feed), rel=1e-12)
    assert product.components == pytest.approx(liquid.components)
    assert product.mass_flow().value == pytest.approx(0.7 * liquid.mass_flow().value, rel=1e-12)
