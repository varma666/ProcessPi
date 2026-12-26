"""
ComponentSeparator: each component split between two outlets by a given
fraction, the outlets' phases found at their own states, and the duty from
the energy balance.

Checks: exact species and mass balances; the duty against hand calculations
from the components' own heat capacities and heats of vaporisation (a
trapezoid, not the unit's Simpson rule); the same duty as a Heater when
everything goes to one outlet; outlet phases against a FlashDrum at the same
state; a Flowsheet and a recycle loop against its analytic steady state;
argument checks.

The unit is reached as ``equipment.ComponentSeparator`` so that each test
fails on its own where it does not exist.
"""

import warnings

import pytest

import processpi.equipment as equipment
from processpi.components import Benzene, Hydrogen, Methane, Mixture, Toluene, Water
from processpi.equipment import FlashDrum, Mixer, Splitter
from processpi.integration.flowsheet import Flowsheet
from processpi.streams import MaterialStream
from processpi.units import MassFlowRate, MolarFlowRate, Pressure, Temperature

ATM = 101325.0
BTX_HALF = {Benzene: 0.5, Toluene: 0.5}
# A gas above its dew point at 120 C and 5 atm (benzene's partial pressure is
# 0.25 atm, its vapour pressure there about 3 atm).
GAS = {Hydrogen: 0.70, Methane: 0.25, Benzene: 0.05}
M_BENZENE, M_TOLUENE = float(Benzene.molecular_weight), float(Toluene.molecular_weight)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------
def feed_stream(composition, t_c, p_atm=1.0, mol_s=100.0, phase="liquid", name="feed"):
    t, p = Temperature(t_c, "C"), Pressure(p_atm, "atm")
    if len(composition) == 1:
        (cls,) = composition
        component = cls(temperature=t, pressure=p, phase=phase)
    else:
        component = Mixture(composition, temperature=t, pressure=p, phase=phase)
    return MaterialStream(name, component=component, temperature=t, pressure=p,
                          molar_flow=MolarFlowRate(mol_s, "mol/s"), phase=phase)


def separate(feed, *args, **kwargs):
    unit = equipment.ComponentSeparator("S-1", *args, **kwargs)
    outs = {port: MaterialStream(port) for port in unit.outlet_names}
    unit.connect_inlet("in", feed)
    for port, stream in outs.items():
        unit.connect_outlet(port, stream)
    return unit.simulate(), outs


def heater_outlet(feed, **kwargs):
    heater = equipment.Heater("E-0", **kwargs)
    out = MaterialStream("heated")
    heater.connect_inlet("in", feed)
    heater.connect_outlet("out", out)
    return heater.simulate(), out


def species_mol_s(stream):
    n = stream.molar_flow().to("mol/s").value
    return {name: n * x for name, x in stream.components.items()}


def molar_cp(cls, t_k, phase):
    cp = cls(temperature=Temperature(t_k, "K"), pressure=Pressure(1, "atm"), phase=phase).specific_heat()
    return cp.to("J/kgK").value * float(cls.molecular_weight) / 1000.0


def sensible(cls, t_from, t_to, phase, steps=2000):
    """integral(cp dT), J/mol, by a trapezoid of the component's cp (not the unit's Simpson rule)."""
    h = (t_to - t_from) / steps
    total = 0.5 * (molar_cp(cls, t_from, phase) + molar_cp(cls, t_to, phase))
    total += sum(molar_cp(cls, t_from + j * h, phase) for j in range(1, steps))
    return total * h


def latent(cls, t_k):
    """Heat of vaporisation, J/mol, straight from the component."""
    return cls(temperature=Temperature(t_k, "K")).enthalpy().to("J/kg").value * float(cls.molecular_weight) / 1000.0


def psat(cls, t_k):
    return cls(temperature=Temperature(t_k, "K"), pressure=Pressure(1, "atm")).vapor_pressure().to("Pa").value


# ---------------------------------------------------------------------------
# Mass and species balance
# ---------------------------------------------------------------------------
def test_each_component_is_split_by_its_fraction():
    # 50 mol/s each of benzene and toluene; 95 % of the benzene and 5 % of the
    # toluene to the first outlet: 47.5 + 2.5 there, 2.5 + 47.5 in the second.
    data, outs = separate(feed_stream(BTX_HALF, 25), {"Benzene": 0.95, "Toluene": 0.05})
    first, second = species_mol_s(outs["out1"]), species_mol_s(outs["out2"])
    assert first["Benzene"] == pytest.approx(47.5, rel=1e-12)
    assert first["Toluene"] == pytest.approx(2.5, rel=1e-12)
    assert second["Benzene"] == pytest.approx(2.5, rel=1e-12)
    assert second["Toluene"] == pytest.approx(47.5, rel=1e-12)
    assert outs["out1"].components["Benzene"] == pytest.approx(0.95, abs=1e-12)
    assert outs["out2"].components["Toluene"] == pytest.approx(0.95, abs=1e-12)
    # Mass: 47.5 mol/s of benzene and 2.5 mol/s of toluene, and the rest.
    assert outs["out1"].mass_flow().value == pytest.approx((47.5 * M_BENZENE + 2.5 * M_TOLUENE) / 1000.0, rel=1e-12)
    assert outs["out2"].mass_flow().value == pytest.approx((2.5 * M_BENZENE + 47.5 * M_TOLUENE) / 1000.0, rel=1e-12)
    assert outs["out1"].mass_flow().value + outs["out2"].mass_flow().value == pytest.approx(
        50.0 * (M_BENZENE + M_TOLUENE) / 1000.0, rel=1e-12)
    assert data["split_fractions"] == {"Benzene": 0.95, "Toluene": 0.05}
    assert data["molar_flows"]["out1"].to("mol/s").value == pytest.approx(50.0, rel=1e-12)


def test_species_balance_closes_for_every_component():
    feed = feed_stream(GAS, 120, p_atm=5.0, phase="gas")
    _, outs = separate(feed, {"Hydrogen": 0.98, "Methane": 0.37}, default_split=0.013)
    first, second = species_mol_s(outs["out1"]), species_mol_s(outs["out2"])
    for cls, x in GAS.items():
        assert first[cls.name] + second[cls.name] == pytest.approx(100.0 * x, rel=1e-12)
    assert first["Hydrogen"] == pytest.approx(0.98 * 70.0, rel=1e-12)
    assert first["Methane"] == pytest.approx(0.37 * 25.0, rel=1e-12)
    assert first["Benzene"] == pytest.approx(0.013 * 5.0, rel=1e-12)       # the default
    assert outs["out1"].mass_flow().value + outs["out2"].mass_flow().value == pytest.approx(
        feed.molar_flow().to("mol/s").value * float(feed.component.molecular_weight) / 1000.0, rel=1e-12)


def test_components_not_named_take_the_default():
    by_default, outs = separate(feed_stream(BTX_HALF, 25), {"Benzene": 0.9})
    assert by_default["split_fractions"] == {"Benzene": 0.9, "Toluene": 0.0}
    assert "Toluene" not in outs["out1"].components               # none of it there
    assert outs["out1"].components == {"Benzene": 1.0}
    with_default, _ = separate(feed_stream(BTX_HALF, 25), {"Benzene": 0.9}, default_split=0.2)
    assert with_default["split_fractions"] == {"Benzene": 0.9, "Toluene": 0.2}
    # No component named: every one takes the default, so the composition is kept.
    even, outs = separate(feed_stream(BTX_HALF, 25), {}, default_split=0.25)
    assert outs["out1"].components["Benzene"] == pytest.approx(0.5, abs=1e-12)
    assert outs["out1"].molar_flow().to("mol/s").value == pytest.approx(25.0, rel=1e-12)


@pytest.mark.parametrize("key", ["Benzene", "benzene", " BENZENE ", Benzene, Benzene()])
def test_a_component_is_named_loosely_or_given_as_a_class_or_an_instance(key):
    data, _ = separate(feed_stream(BTX_HALF, 25), {key: 0.7})
    assert data["split_fractions"] == {"Benzene": 0.7, "Toluene": 0.0}


def test_named_outlets():
    data, outs = separate(feed_stream(GAS, 120, p_atm=5.0, phase="gas"), {"Hydrogen": 0.9},
                          outlet_names=("permeate", "retentate"))
    assert set(outs) == {"permeate", "retentate"}
    assert species_mol_s(outs["permeate"]) == pytest.approx({"Hydrogen": 63.0})
    assert set(data["phases"]) == {"permeate", "retentate"}


def test_a_pure_stream_is_divided():
    data, outs = separate(feed_stream({Water: 1.0}, 25), {"Water": 0.25})
    assert outs["out1"].molar_flow().to("mol/s").value == pytest.approx(25.0, rel=1e-12)
    assert outs["out2"].molar_flow().to("mol/s").value == pytest.approx(75.0, rel=1e-12)
    assert data["duty_w"] == 0.0


# ---------------------------------------------------------------------------
# Outlet states and the duty
# ---------------------------------------------------------------------------
def test_outlets_default_to_the_inlet_state_and_need_no_heat():
    # Ideal mixing: no heat of mixing, so a split at the inlet's temperature
    # and in the inlet's phase has the inlet's enthalpy.
    data, outs = separate(feed_stream(BTX_HALF, 25, p_atm=2.0), {"Benzene": 0.95, "Toluene": 0.05})
    assert data["duty_w"] == 0.0
    for port in ("out1", "out2"):
        assert outs[port].temperature.to("K").value == pytest.approx(298.15, abs=1e-4)
        assert outs[port].pressure.to("Pa").value == pytest.approx(2 * ATM)
        assert outs[port].phase == "liquid" and data["phases"][port] == "liquid"
        assert data["vapor_fractions"][port] == 0.0
        assert outs[port].density is not None


def test_duty_for_liquid_outlets_at_other_temperatures_by_hand():
    # Feed 25 C; out1 (47.5 B + 2.5 T mol/s) leaves at 60 C, out2 (2.5 B +
    # 47.5 T) at 75 C, both liquid. Q = sum over outlets and species of
    # n_ij integral(cp_i,liquid dT, 25 C, T_j).
    data, outs = separate(feed_stream(BTX_HALF, 25), {"Benzene": 0.95, "Toluene": 0.05},
                          temperature={"out1": Temperature(60, "C"), "out2": Temperature(75, "C")})
    expected = (47.5 * sensible(Benzene, 298.15, 333.15, "liquid") + 2.5 * sensible(Toluene, 298.15, 333.15, "liquid")
                + 2.5 * sensible(Benzene, 298.15, 348.15, "liquid") + 47.5 * sensible(Toluene, 298.15, 348.15, "liquid"))
    assert data["duty_w"] == pytest.approx(expected, rel=1e-6)
    assert data["phases"] == {"out1": "liquid", "out2": "liquid"}
    assert outs["out1"].temperature.to("K").value == pytest.approx(333.15, abs=1e-4)
    assert outs["out2"].temperature.to("K").value == pytest.approx(348.15, abs=1e-4)


def test_duty_with_one_outlet_vaporised_by_hand():
    # out1 (all the benzene) stays liquid at 25 C; out2 (all the toluene)
    # leaves at 120 C, above toluene's 110.7 C boiling point: heated as a
    # liquid to 120 C and vaporised there (the FlashDrum energy balance).
    data, outs = separate(feed_stream(BTX_HALF, 25), {"Benzene": 1.0},
                          temperature={"out2": Temperature(120, "C")})
    expected = 50.0 * (sensible(Toluene, 298.15, 393.15, "liquid") + latent(Toluene, 393.15))
    assert data["duty_w"] == pytest.approx(expected, rel=1e-6)
    assert data["phases"] == {"out1": "liquid", "out2": "gas"}
    assert outs["out2"].phase == "gas" and outs["out2"].vapor_fraction == 1.0
    assert outs["out1"].components == {"Benzene": 1.0}
    assert outs["out2"].components == {"Toluene": 1.0}


def test_one_temperature_applies_to_both_outlets():
    data, outs = separate(feed_stream(BTX_HALF, 25), {"Benzene": 0.95, "Toluene": 0.05},
                          temperature=Temperature(60, "C"))
    assert outs["out1"].temperature.to("K").value == pytest.approx(333.15, abs=1e-4)
    assert outs["out2"].temperature.to("K").value == pytest.approx(333.15, abs=1e-4)
    # The whole feed heated 25 C to 60 C: the composition of the outlets does not matter.
    expected = sum(50.0 * sensible(cls, 298.15, 333.15, "liquid") for cls in BTX_HALF)
    assert data["duty_w"] == pytest.approx(expected, rel=1e-6)


def test_everything_to_one_outlet_is_a_heater():
    # s = 1 for every component: the first outlet is the feed at the outlet
    # temperature, so the duty is that of a Heater to the same temperature.
    for t_c in (60, 95, 150):
        data, outs = separate(feed_stream(BTX_HALF, 25), {}, default_split=1.0, temperature=Temperature(t_c, "C"))
        heater, heated = heater_outlet(feed_stream(BTX_HALF, 25), temperature=Temperature(t_c, "C"))
        assert data["duty_w"] == pytest.approx(heater["duty_w"], rel=1e-12)
        assert data["phases"]["out1"] == heater["phase"]
        assert data["vapor_fractions"]["out1"] == pytest.approx(heater["vapor_fraction"], abs=1e-12)
        assert outs["out1"].mass_flow().value == pytest.approx(heated.mass_flow().value, rel=1e-12)


def test_separating_a_two_phase_stream_by_hand():
    # A 40 % vaporised benzene/toluene stream (94.83 C, 1 atm) split into pure
    # benzene and pure toluene at its own temperature. Pure benzene is a gas
    # there (it boils at 80.1 C) and pure toluene a liquid (110.7 C), so the
    # benzene in the feed's liquid is vaporised and the toluene in its vapour
    # condensed: Q = L x_B dHv_B(T) - V y_T dHv_T(T).
    wet_data, wet = heater_outlet(feed_stream(BTX_HALF, 25), vapor_fraction=0.4)
    t = wet.temperature.to("K").value
    k = {cls: psat(cls, t) / ATM for cls in BTX_HALF}
    # The stream's own flash (Rachford-Rice by bisection, Perry's Eq. (13-14)).
    lo, hi = 0.0, 1.0
    for _ in range(100):
        psi = 0.5 * (lo + hi)
        if sum(0.5 * (kv - 1.0) / (1.0 + psi * (kv - 1.0)) for kv in k.values()) > 0:
            lo = psi
        else:
            hi = psi
    liquid_benzene = 50.0 * (1.0 - psi) / (1.0 + psi * (k[Benzene] - 1.0))            # L x_B
    vapor_toluene = 50.0 * psi * k[Toluene] / (1.0 + psi * (k[Toluene] - 1.0))        # V y_T
    data, outs = separate(wet, {"Benzene": 1.0})
    assert data["phases"] == {"out1": "gas", "out2": "liquid"}
    expected = liquid_benzene * latent(Benzene, t) - vapor_toluene * latent(Toluene, t)
    assert data["duty_w"] == pytest.approx(expected, rel=1e-9)
    assert outs["out1"].temperature.to("K").value == pytest.approx(t, abs=1e-4)


def test_dividing_a_two_phase_stream_keeps_its_state_and_takes_no_heat():
    _, wet = heater_outlet(feed_stream(BTX_HALF, 25), vapor_fraction=0.4)
    data, outs = separate(wet, {}, default_split=0.3)
    assert data["duty_w"] == pytest.approx(0.0, abs=1e-6)
    for port in ("out1", "out2"):
        assert outs[port].phase == "two-phase"
        assert outs[port].vapor_fraction == pytest.approx(0.4, abs=1e-5)
    # Wet steam: a pure component at its boiling point keeps the vapour share it arrives with.
    _, steam = heater_outlet(feed_stream({Water: 1.0}, 25), vapor_fraction=0.3)
    data, outs = separate(steam, {"Water": 0.25})
    assert data["duty_w"] == pytest.approx(0.0, abs=1e-6)
    assert outs["out1"].phase == "two-phase" and outs["out1"].vapor_fraction == pytest.approx(0.3, abs=1e-12)
    assert outs["out2"].vapor_fraction == pytest.approx(0.3, abs=1e-12)


def test_an_outlet_can_come_out_two_phase_as_a_flash_drum_finds_it():
    # The heavy outlet (methane, benzene and a little hydrogen, cooled to 30 C
    # at 5 atm) is partly liquid; a FlashDrum fed that outlet's composition as
    # a gas at the same state must find the same vapour fraction.
    data, outs = separate(feed_stream(GAS, 120, p_atm=5.0, phase="gas"), {"Hydrogen": 0.98},
                          default_split=0.01, outlet_names=("light", "heavy"),
                          temperature={"heavy": Temperature(30, "C")}, pressure={"light": Pressure(2, "atm")})
    heavy = outs["heavy"]
    assert heavy.phase == "two-phase" and data["phases"]["heavy"] == "two-phase"
    assert 0.0 < heavy.vapor_fraction < 1.0
    assert heavy.density is None
    composition = {cls: heavy.components[cls.name] for cls in GAS}
    again = feed_stream(composition, 30, p_atm=5.0, mol_s=heavy.molar_flow().to("mol/s").value, phase="gas")
    drum = FlashDrum("D-1")
    vapor, liquid = MaterialStream("V"), MaterialStream("L")
    drum.connect_inlet("in", again)
    drum.connect_outlet("vapor", vapor)
    drum.connect_outlet("liquid", liquid)
    assert drum.simulate()["vapor_fraction"] == pytest.approx(heavy.vapor_fraction, abs=1e-9)
    # The light outlet: a gas at the inlet temperature and its own pressure.
    assert outs["light"].phase == "gas"
    assert outs["light"].pressure.to("Pa").value == pytest.approx(2 * ATM)
    assert outs["light"].temperature.to("K").value == pytest.approx(393.15, abs=1e-4)
    assert outs["heavy"].pressure.to("Pa").value == pytest.approx(5 * ATM)
    # Cooling and partly condensing the heavy outlet gives heat off.
    assert data["duty_w"] < 0


def test_the_pressure_alone_takes_no_heat():
    # Enthalpies do not depend on pressure in the model, and both outlets stay gas.
    data, outs = separate(feed_stream(GAS, 120, p_atm=5.0, phase="gas"), {"Hydrogen": 0.9},
                          pressure={"out1": Pressure(2, "atm")})
    assert data["duty_w"] == 0.0
    assert data["phases"] == {"out1": "gas", "out2": "gas"}
    assert outs["out1"].pressure.to("Pa").value == pytest.approx(2 * ATM)
    assert outs["out2"].pressure.to("Pa").value == pytest.approx(5 * ATM)


# ---------------------------------------------------------------------------
# Empty outlets and empty streams
# ---------------------------------------------------------------------------
def test_an_outlet_that_receives_nothing_has_zero_flow_and_the_feed_composition():
    # As FlashDrum writes an empty outlet.
    data, outs = separate(feed_stream(BTX_HALF, 25), {}, default_split=1.0)
    empty = outs["out2"]
    assert empty.mass_flow().value == 0.0
    assert empty.components["Benzene"] == pytest.approx(0.5, abs=1e-12)
    assert empty.temperature.to("K").value == pytest.approx(298.15, abs=1e-4)
    assert empty.phase == "liquid"
    assert data["molar_flows"]["out2"].to("mol/s").value == 0.0
    assert outs["out1"].molar_flow().to("mol/s").value == pytest.approx(100.0, rel=1e-12)
    assert data["duty_w"] == 0.0


def test_a_stream_with_no_flow_gives_two_empty_outlets():
    data, outs = separate(feed_stream(BTX_HALF, 25, mol_s=0.0), {"Benzene": 0.9},
                          temperature={"out1": Temperature(60, "C")})
    assert data["duty_w"] == 0.0
    for port in ("out1", "out2"):
        assert outs[port].mass_flow().value == 0.0
        assert outs[port].components["Benzene"] == pytest.approx(0.5, abs=1e-12)
    assert outs["out1"].temperature.to("K").value == pytest.approx(333.15, abs=1e-4)


# ---------------------------------------------------------------------------
# In a flowsheet
# ---------------------------------------------------------------------------
def test_separator_in_a_flowsheet():
    feed = feed_stream(GAS, 120, p_atm=5.0, phase="gas")
    permeate, retentate = MaterialStream("permeate"), MaterialStream("retentate")
    fuel, rest = MaterialStream("fuel"), MaterialStream("rest")
    membrane = equipment.ComponentSeparator("M-101", {"Hydrogen": 0.9, "Methane": 0.05},
                                            outlet_names=("permeate", "retentate"),
                                            pressure={"permeate": Pressure(2, "atm")})
    split = Splitter("S-101", {"fuel": 0.5, "rest": 0.5})
    fs = Flowsheet("Hydrogen recovery")
    fs.connect(feed, membrane, "in")
    fs.connect(retentate, membrane, "retentate", split, "in")
    membrane.connect_outlet("permeate", permeate)
    split.connect_outlet("fuel", fuel)
    split.connect_outlet("rest", rest)
    fs.run()
    # 63 mol/s H2 + 1.25 mol/s CH4 permeate; 7 + 23.75 + 5 mol/s retentate.
    assert permeate.molar_flow().to("mol/s").value == pytest.approx(64.25, rel=1e-12)
    assert permeate.components["Hydrogen"] == pytest.approx(63.0 / 64.25, rel=1e-12)
    assert retentate.molar_flow().to("mol/s").value == pytest.approx(35.75, rel=1e-12)
    assert fuel.molar_flow().to("mol/s").value == pytest.approx(17.875, rel=1e-12)
    rows = {row["stream"]: row for row in fs.stream_table()}
    assert rows["permeate"]["from"] == "M-101:permeate" and rows["retentate"]["to"] == "S-101:in"
    assert rows["permeate"]["phase"] == "gas"


def test_separator_in_a_recycle_loop_reaches_the_analytic_steady_state():
    # Fresh gas + recycle -> Mixer -> separator (takes out 60 % of the methane
    # and 2 % of the hydrogen per pass) -> Splitter (10 % purge, 90 % recycled).
    # A component with split fraction s and recycle fraction r = 0.9 enters
    # the separator at F / (1 - (1 - s) r); s of that is removed and
    # (1 - s)(1 - r) of it is purged.
    fresh = {Hydrogen: 0.8, Methane: 0.2}
    feed = feed_stream(fresh, 40, p_atm=20.0, phase="gas")
    s = {k: MaterialStream(k) for k in ("mixed", "removed", "gas", "purge", "recycle")}
    mixer = Mixer("M-1")
    separator = equipment.ComponentSeparator("S-1", {"Methane": 0.6, "Hydrogen": 0.02},
                                             outlet_names=("removed", "gas"))
    split = Splitter("P-1", {"purge": 0.1, "recycle": 0.9})
    fs = Flowsheet("gas loop")
    fs.connect(feed, mixer, "in1")
    fs.connect(s["mixed"], mixer, "out", separator, "in")
    fs.connect(s["gas"], separator, "gas", split, "in")
    fs.connect(s["recycle"], split, "recycle", mixer, "in2")
    separator.connect_outlet("removed", s["removed"])
    split.connect_outlet("purge", s["purge"])
    report = fs.run(tolerance=1e-10, max_iterations=200)
    assert report["converged"]
    removed, purge = species_mol_s(s["removed"]), species_mol_s(s["purge"])
    for name, flow, frac in (("Hydrogen", 80.0, 0.02), ("Methane", 20.0, 0.6)):
        into_separator = flow / (1.0 - (1.0 - frac) * 0.9)
        assert removed[name] == pytest.approx(frac * into_separator, rel=1e-7)
        assert purge[name] == pytest.approx((1.0 - frac) * 0.1 * into_separator, rel=1e-7)
        assert removed[name] + purge[name] == pytest.approx(flow, rel=1e-7)


def test_separator_docs_example_output():
    # docs/user-guide/equipment/flowsheet_units.md, "ComponentSeparator": the example and the numbers quoted with it.
    import contextlib
    import io
    import pathlib
    import re

    page = pathlib.Path(__file__).resolve().parents[1] / "docs/user-guide/equipment/flowsheet_units.md"
    section = page.read_text(encoding="utf-8").split("\n## ComponentSeparator\n", 1)[1].split("\n## Recycle loops\n", 1)[0]
    code = re.search(r"```python\n(.*?)```", section, re.S).group(1)
    shown = re.search(r"```\n(Flowsheet: .*?)```", section, re.S).group(1)
    out = io.StringIO()
    scope = {}
    with contextlib.redirect_stdout(out):
        exec(compile(code, str(page), "exec"), scope)
    assert out.getvalue() == shown
    data = scope["absorber"].data
    assert data["duty_w"] == pytest.approx(-1075.6e3, abs=50.0)
    assert data["phases"] == {"liquid": "liquid", "gas": "gas"}
    assert data["vapor_fractions"] == {"liquid": 0.0, "gas": 1.0}
    assert data["split_fractions"] == {"Hydrogen": 0.0, "Methane": 0.0, "Benzene": 0.99, "Toluene": 0.99}
    # "The duty is the gas cooled from 120 C to 40 C and the 19.8 mol/s of
    # aromatics condensed at 40 C": by hand, from the components.
    expected = sum(n * sensible(cls, 393.15, 313.15, "gas")
                   for cls, n in ((Hydrogen, 60.0), (Methane, 20.0), (Benzene, 10.0), (Toluene, 10.0)))
    expected -= 9.9 * (latent(Benzene, 313.15) + latent(Toluene, 313.15))
    assert data["duty_w"] == pytest.approx(expected, rel=1e-6)
    # The last paragraph: 2 % of the methane sent to the liquid outlet leaves it two-phase.
    with_methane, _ = separate(scope["feed"], {"Benzene": 0.99, "Toluene": 0.99, "Methane": 0.02},
                               outlet_names=("liquid", "gas"), temperature=Temperature(40, "C"))
    assert with_methane["phases"]["liquid"] == "two-phase"


# ---------------------------------------------------------------------------
# Arguments
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("fraction", [-0.1, 1.5, float("nan"), True, "0.5", None])
def test_split_fractions_must_be_between_0_and_1(fraction):
    with pytest.raises(ValueError, match="split fraction of Benzene must be a number between 0 and 1"):
        equipment.ComponentSeparator("S-1", {"Benzene": fraction})
    with pytest.raises(ValueError, match="default_split must be a number between 0 and 1"):
        equipment.ComponentSeparator("S-1", {"Benzene": 0.5}, default_split=fraction)


def test_split_fractions_must_be_a_dict_of_components():
    with pytest.raises(TypeError, match="split_fractions must be a dict"):
        equipment.ComponentSeparator("S-1", [0.5, 0.5])
    with pytest.raises(TypeError, match="component names, classes or instances"):
        equipment.ComponentSeparator("S-1", {42: 0.5})
    with pytest.raises(TypeError, match="component names, classes or instances"):
        equipment.ComponentSeparator("S-1", {Mixture(BTX_HALF): 0.5})
    with pytest.raises(ValueError, match="is not a component name"):
        equipment.ComponentSeparator("S-1", {"  ": 0.5})


@pytest.mark.parametrize("keys", [("Benzene", "benzene"), ("Benzene", Benzene), (Benzene, "BENZENE")])
def test_a_component_named_twice_is_refused(keys):
    with pytest.raises(ValueError, match="(?i)benzene is given two split fractions"):
        equipment.ComponentSeparator("S-1", {keys[0]: 0.5, keys[1]: 0.6})


def test_outlet_names_must_be_two_distinct_names():
    for names in (("a",), ("a", "a"), ("a", "b", "c"), ("a", ""), "ab", ("a", 1), 2):
        with pytest.raises(ValueError, match="outlet_names must be two distinct names"):
            equipment.ComponentSeparator("S-1", {"Benzene": 0.5}, outlet_names=names)


def test_outlet_temperatures_and_pressures_are_checked():
    with pytest.raises(TypeError, match="temperature must be a Temperature or a dict"):
        equipment.ComponentSeparator("S-1", {"Benzene": 0.5}, temperature=350.0)
    with pytest.raises(TypeError, match="temperature of 'out1' must be a Temperature"):
        equipment.ComponentSeparator("S-1", {"Benzene": 0.5}, temperature={"out1": 350.0})
    with pytest.raises(ValueError, match="temperature is given for 'top', which is not an outlet"):
        equipment.ComponentSeparator("S-1", {"Benzene": 0.5}, temperature={"top": Temperature(60, "C")})
    with pytest.raises(TypeError, match="pressure must be a Pressure or a dict"):
        equipment.ComponentSeparator("S-1", {"Benzene": 0.5}, pressure=101325.0)
    with pytest.raises(ValueError, match="pressure is given for 'top', which is not an outlet"):
        equipment.ComponentSeparator("S-1", {"Benzene": 0.5}, pressure={"top": Pressure(1, "atm")})
    with pytest.raises(ValueError, match="pressure of 'out2' must be positive"):
        separate(feed_stream(BTX_HALF, 25), {"Benzene": 0.5}, pressure={"out2": Pressure(0, "Pa")})


def test_a_named_component_that_is_not_in_the_feed_gives_a_warning():
    with pytest.warns(UserWarning, match="Water is not in stream 'feed'"):
        data, outs = separate(feed_stream(BTX_HALF, 25), {"Benzene": 0.9, "Water": 0.5})
    assert data["split_fractions"] == {"Benzene": 0.9, "Toluene": 0.0}
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        separate(feed_stream(BTX_HALF, 25), {"Benzene": 0.9, "Toluene": 0.1})


def test_a_liquid_cannot_be_taken_past_its_critical_temperature():
    # Benzene's critical temperature is 562.1 K.
    with pytest.raises(ValueError, match="critical temperature"):
        separate(feed_stream(BTX_HALF, 25), {"Benzene": 1.0}, temperature={"out1": Temperature(300, "C")})


def test_unconnected_ports_and_bad_streams_are_refused():
    unit = equipment.ComponentSeparator("S-1", {"Benzene": 0.5})
    with pytest.raises(ValueError, match="inlet port 'in' is not connected"):
        unit.simulate()
    unit.connect_inlet("in", feed_stream(BTX_HALF, 25))
    unit.connect_outlet("out1", MaterialStream("a"))
    with pytest.raises(ValueError, match="outlet port 'out2' is not connected"):
        unit.simulate()
    with pytest.raises(ValueError, match="has no component"):
        separate(MaterialStream("bare", temperature=Temperature(25, "C"), pressure=Pressure(1, "atm"),
                                mass_flow=MassFlowRate(1, "kg/s")), {"Benzene": 0.5})
