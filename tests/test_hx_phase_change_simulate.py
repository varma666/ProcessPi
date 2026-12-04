"""Condensing and boiling in HeatExchanger.simulate() (#130, step 3).

The process side leaves at a given vapour fraction at its inlet pressure; the
utility side takes the duty as sensible heat, with its outlet temperature or
its flow solved.

Hand check (pure benzene, independent of the code under test):
    10 mol/s benzene vapour at 100 C, 1 atm, condensed to saturated liquid.
    Tb from Psat(Tb) = 101325 Pa by bisection on Benzene.vapor_pressure().
    Q = 10 * [ integral(cp_gas, 100 C -> Tb) - dHvap(Tb) ]   (W, negative)
    Cooling water 5 kg/s, cp 4180, 25 C:  T_out = 25 C + |Q| / (5 * 4180).
"""

import warnings

import pytest

import CoolProp.CoolProp as CP

from processpi.components import Benzene, Mixture, Steam, Toluene
from processpi.equipment.base import Equipment
from processpi.equipment.flash import FlashDrum
from processpi.equipment.heatexchangers import CondenserHX, HeatExchanger, ReboilerHX
from processpi.integration.flowsheet import Flowsheet
from processpi.streams.material import MaterialStream
from processpi.units import MassFlowRate, MolarFlowRate, Pressure, SpecificHeat, Temperature
from processpi.units.heat_flow import HeatFlow

ATM = 101325.0
MW_BENZENE = float(Benzene.molecular_weight)


def _water(name, t_c, m_dot=None):
    flow = {"mass_flow": MassFlowRate(m_dot, "kg/s")} if m_dot is not None else {}
    return MaterialStream(
        name, temperature=Temperature(t_c, "C"), pressure=Pressure(3, "bar"),
        specific_heat=SpecificHeat(4180, "J/kgK"), **flow,
    )


def _benzene(name, t_c, phase, n=10.0):
    return MaterialStream(
        name, component=Benzene(temperature=Temperature(t_c, "C"), pressure=Pressure(ATM, "Pa"), phase=phase),
        temperature=Temperature(t_c, "C"), pressure=Pressure(ATM, "Pa"),
        molar_flow=MolarFlowRate(n, "mol/s"), phase=phase,
    )


def _btx(name, t_c, phase, n=100.0, x_benzene=0.5):
    composition = {Benzene: x_benzene, Toluene: 1.0 - x_benzene}
    flow = {"molar_flow": MolarFlowRate(n, "mol/s")} if n is not None else {}
    return MaterialStream(
        name, component=Mixture(composition, temperature=Temperature(t_c, "C"), pressure=Pressure(ATM, "Pa"), phase=phase),
        temperature=Temperature(t_c, "C"), pressure=Pressure(ATM, "Pa"), phase=phase, **flow,
    )


def _wire(hx, hot_in, cold_in):
    hx.connect_inlet("hot_in", hot_in)
    hx.connect_inlet("cold_in", cold_in)
    hx.connect_outlet("hot_out", MaterialStream("hot_out"))
    hx.connect_outlet("cold_out", MaterialStream("cold_out"))
    return hx


# ---------------------------------------------------------------------------
# Independent hand calculation for pure benzene
# ---------------------------------------------------------------------------
def _psat(t_k):
    return Benzene(temperature=Temperature(t_k, "K")).vapor_pressure().to("Pa").value


def _benzene_tb():
    lo, hi = 300.0, 400.0
    for _ in range(100):
        mid = 0.5 * (lo + hi)
        if _psat(mid) < ATM:
            lo = mid
        else:
            hi = mid
    return 0.5 * (lo + hi)


def _cp_gas_molar(t_k):
    comp = Benzene(temperature=Temperature(t_k, "K"), pressure=Pressure(ATM, "Pa"), phase="gas")
    return comp.specific_heat().to("J/kgK").value * MW_BENZENE / 1000.0


def _trapezoid(f, a, b, steps=4000):
    h = (b - a) / steps
    return h * (0.5 * f(a) + sum(f(a + i * h) for i in range(1, steps)) + 0.5 * f(b))


def _dhvap_molar(t_k):
    return Benzene(temperature=Temperature(t_k, "K")).enthalpy().to("J/kg").value * MW_BENZENE / 1000.0


# ---------------------------------------------------------------------------
# Total condenser, pure component, against the hand calculation
# ---------------------------------------------------------------------------
def test_total_condenser_pure_benzene_matches_hand_calculation():
    hx = _wire(HeatExchanger(name="E-1", hot_out_phase="liquid"), _benzene("V", 100, "gas"), _water("cw", 25, 5.0))
    result = hx.simulate()

    tb = _benzene_tb()
    q_hand = 10.0 * (_trapezoid(_cp_gas_molar, 373.15, tb) - _dhvap_molar(tb))
    assert q_hand < 0
    assert result["Q"].to("W").value == pytest.approx(-q_hand, rel=1e-6)
    assert hx.hot_out.temperature.to("K").value == pytest.approx(tb, abs=2e-4)
    assert hx.cold_out.temperature.to("K").value == pytest.approx(298.15 - q_hand / (5.0 * 4180.0), abs=2e-4)
    assert result["hot_out_vapor_fraction"] == 0.0
    # The condensate is the same flow, now liquid.
    assert hx.hot_out.phase == "liquid"
    assert hx.hot_out.mass_flow().to("kg/s").value == pytest.approx(10.0 * MW_BENZENE / 1000.0, rel=1e-12)
    assert hx.cold_out.mass_flow().to("kg/s").value == pytest.approx(5.0)


def test_cooling_water_flow_is_solved_from_its_outlet_temperature():
    hx = _wire(
        HeatExchanger(name="E-1", hot_out_phase="liquid", cold_out_temperature=Temperature(40, "C")),
        _benzene("V", 100, "gas"), _water("cw", 25),
    )
    result = hx.simulate()
    q = result["Q"].to("W").value
    m_cw = q / (4180.0 * 15.0)
    assert result["cold_mass_flow"].to("kg/s").value == pytest.approx(m_cw, rel=1e-9)
    assert hx.cold_out.mass_flow().to("kg/s").value == pytest.approx(m_cw, rel=1e-9)
    assert hx.cold_out.temperature.to("K").value == pytest.approx(313.15, abs=1e-6)
    # The inlet is left as given, so a recycle pass solves it again.
    assert hx.cold_in.mass_flow() is None


# ---------------------------------------------------------------------------
# Mixtures: CondenserHX default, two-phase reboiler outlet
# ---------------------------------------------------------------------------
def test_condenser_hx_condenses_totally_by_default_at_the_bubble_point():
    hx = _wire(CondenserHX(name="E-1"), _btx("V", 105, "gas"), _water("cw", 25, 60.0))
    result = hx.simulate()
    # Raoult's-law bubble point of 50/50 benzene-toluene at 1 atm with these
    # components' vapour pressures: 92.15 C.
    assert hx.hot_out.temperature.to("K").value == pytest.approx(365.302, abs=0.01)
    assert hx.hot_out.phase == "liquid"
    assert hx.hot_out.components == pytest.approx({"Benzene": 0.5, "Toluene": 0.5})
    assert hx.hot_out.molar_flow().to("mol/s").value == pytest.approx(100.0, rel=1e-9)
    # Energy balance on the water side.
    q = result["Q"].to("W").value
    assert hx.cold_out.temperature.to("K").value - 298.15 == pytest.approx(q / (60.0 * 4180.0), abs=2e-4)


def test_partial_boiling_outlet_flashes_back_to_the_same_vapor_fraction():
    hx = _wire(
        ReboilerHX(name="E-2", cold_out_vapor_fraction=0.4, hot_out_temperature=Temperature(150, "C")),
        _water("oil", 200), _btx("B", 92.152, "liquid"),
    )
    result = hx.simulate()
    out = hx.cold_out
    assert out.phase == "two-phase"
    assert result["cold_out_vapor_fraction"] == 0.4
    t_out = out.temperature.to("K").value
    assert 365.302 < t_out < 371.977  # between the bubble (92.15 C) and dew (98.83 C) points

    # A flash drum at the outlet's own T and P finds the same split and no duty.
    drum = FlashDrum("D")
    drum.connect_inlet("in", out)
    drum.connect_outlet("vapor", MaterialStream("v"))
    drum.connect_outlet("liquid", MaterialStream("l"))
    data = drum.simulate()
    assert data["vapor_fraction"] == pytest.approx(0.4, abs=1e-4)
    assert abs(data["duty_w"]) < 1e-6 * result["Q"].to("W").value

    # Heating-oil flow from its own balance.
    q = result["Q"].to("W").value
    assert result["hot_mass_flow"].to("kg/s").value == pytest.approx(q / (4180.0 * 50.0), rel=1e-9)


def test_boiling_duty_matches_a_flash_drum_heating_the_same_feed():
    # Same feed, same final state: the exchanger's duty equals the heat the
    # flash drum needs to reach that state from the feed.
    hx = _wire(
        HeatExchanger(name="E-2", cold_out_vapor_fraction=0.7, hot_out_temperature=Temperature(150, "C")),
        _water("oil", 200), _btx("B", 85, "liquid", x_benzene=0.3),
    )
    result = hx.simulate()
    drum = FlashDrum("D", temperature=hx.cold_out.temperature)
    drum.connect_inlet("in", _btx("B", 85, "liquid", x_benzene=0.3))
    drum.connect_outlet("vapor", MaterialStream("v"))
    drum.connect_outlet("liquid", MaterialStream("l"))
    data = drum.simulate()
    assert data["vapor_fraction"] == pytest.approx(0.7, abs=1e-4)
    assert data["duty_w"] == pytest.approx(result["Q"].to("W").value, rel=1e-4)


class _Sink(Equipment):
    def __init__(self, name):
        super().__init__(name=name, inlet_ports=1, outlet_ports=0)

    def simulate(self):
        return {}


def test_condenser_runs_in_a_flowsheet():
    fs = Flowsheet("condenser")
    hx = CondenserHX(name="E-1", cold_out_temperature=Temperature(35, "C"))
    condensate, cwr = MaterialStream("L"), MaterialStream("cwr")
    fs.connect(_btx("V", 100, "gas"), hx, "hot_in")
    fs.connect(_water("cw", 25), hx, "cold_in")
    fs.connect(condensate, hx, "hot_out", _Sink("product"), "in")
    fs.connect(cwr, hx, "cold_out", _Sink("cw return"), "in")
    fs.run()
    assert condensate.phase == "liquid"
    assert condensate.temperature.to("K").value == pytest.approx(365.302, abs=0.01)
    assert cwr.temperature.to("K").value == pytest.approx(308.15, abs=1e-6)
    assert cwr.mass_flow().to("kg/s").value == pytest.approx(hx.data["cold_mass_flow"].to("kg/s").value)


def _steam(name, p_pa, superheat_k=0.01, m_dot=None):
    """Steam at p_pa, just above saturation (CoolProp), with no flow unless given."""
    t_k = CP.PropsSI("T", "P", p_pa, "Q", 1, "Water") + superheat_k
    flow = {"mass_flow": MassFlowRate(m_dot, "kg/s")} if m_dot is not None else {}
    return MaterialStream(
        name, component=Steam(temperature=Temperature(t_k, "K"), pressure=Pressure(p_pa, "Pa"), phase="gas"),
        temperature=Temperature(t_k, "K"), pressure=Pressure(p_pa, "Pa"), phase="gas", **flow,
    )


def _steam_heat_per_kg(stream):
    """h(inlet vapour) - h(saturated liquid at the same P), J/kg, straight from CoolProp."""
    p_pa = stream.pressure.to("Pa").value
    h_in = CP.PropsSI("H", "T", stream.temperature.to("K").value, "P", p_pa, "Water")
    return h_in - CP.PropsSI("H", "P", p_pa, "Q", 0, "Water")


def test_steam_reboiler_solves_the_steam_flow():
    steam = _steam("S", 3e5, superheat_k=10.0)
    hx = _wire(
        ReboilerHX(name="E-2", hot_out_phase="liquid", cold_out_vapor_fraction=0.4),
        steam, _btx("B", 92.152, "liquid"),
    )
    result = hx.simulate()
    q = result["Q"].to("W").value

    # The boiling side's duty equals a flash drum's heat to the same state.
    drum = FlashDrum("D", temperature=hx.cold_out.temperature)
    drum.connect_inlet("in", _btx("B", 92.152, "liquid"))
    drum.connect_outlet("vapor", MaterialStream("v"))
    drum.connect_outlet("liquid", MaterialStream("l"))
    assert drum.simulate()["duty_w"] == pytest.approx(q, rel=1e-4)

    # Steam: condensate at saturation, flow from the steam-table enthalpy drop.
    t_sat = CP.PropsSI("T", "P", 3e5, "Q", 0, "Water")
    assert hx.hot_out.temperature.to("K").value == pytest.approx(t_sat, abs=2e-3)
    assert hx.hot_out.phase == "liquid"
    m_steam = q / _steam_heat_per_kg(steam)
    assert result["hot_mass_flow"].to("kg/s").value == pytest.approx(m_steam, rel=1e-5)
    assert hx.hot_out.mass_flow().to("kg/s").value == pytest.approx(result["hot_mass_flow"].to("kg/s").value)
    assert hx.hot_in.mass_flow() is None  # left as given


def test_steam_heater_solves_the_steam_flow_from_the_liquid_outlet():
    steam = _steam("S", 3e5)
    hx = _wire(
        HeatExchanger(name="E-3", hot_out_phase="liquid", cold_out_temperature=Temperature(80, "C")),
        steam, _water("w", 25, 5.0),
    )
    result = hx.simulate()
    q = 5.0 * 4180.0 * 55.0
    assert result["Q"].to("W").value == pytest.approx(q, rel=1e-9)
    assert result["hot_mass_flow"].to("kg/s").value == pytest.approx(q / _steam_heat_per_kg(steam), rel=1e-5)
    assert hx.cold_out.temperature.to("K").value == pytest.approx(353.15, abs=1e-6)


def test_steam_with_its_flow_given_heats_the_liquid():
    hx = _wire(HeatExchanger(name="E-3", hot_out_phase="liquid"), _steam("S", 3e5, m_dot=0.5), _water("w", 25, 5.0))
    result = hx.simulate()
    q = result["Q"].to("W").value
    assert q == pytest.approx(0.5 * _steam_heat_per_kg(hx.hot_in), rel=1e-5)
    assert hx.cold_out.temperature.to("K").value == pytest.approx(298.15 + q / (5.0 * 4180.0), abs=2e-4)


# ---------------------------------------------------------------------------
# Refusals
# ---------------------------------------------------------------------------
def test_utility_with_both_flow_and_outlet_temperature_is_refused():
    hx = _wire(
        HeatExchanger(name="E-1", hot_out_phase="liquid", cold_out_temperature=Temperature(40, "C")),
        _benzene("V", 100, "gas"), _water("cw", 25, 5.0),
    )
    with pytest.raises(ValueError, match="over-specified"):
        hx.simulate()


def test_utility_with_neither_flow_nor_outlet_temperature_is_refused():
    hx = _wire(HeatExchanger(name="E-1", hot_out_phase="liquid"), _benzene("V", 100, "gas"), _water("cw", 25))
    with pytest.raises(ValueError, match="the cold flow and cold_out_temperature are both unknown"):
        hx.simulate()


def test_process_outlet_temperature_spec_is_refused():
    hx = _wire(
        HeatExchanger(name="E-1", hot_out_phase="liquid", hot_out_temperature=Temperature(70, "C")),
        _benzene("V", 100, "gas"), _water("cw", 25, 5.0),
    )
    with pytest.raises(ValueError, match="remove hot_out_temperature"):
        hx.simulate()


def test_temperature_cross_is_refused():
    # 0.5 kg/s of water cannot take ~300 kW with a 15 K rise to stay below 80 C.
    hx = _wire(HeatExchanger(name="E-1", hot_out_phase="liquid"), _benzene("V", 100, "gas"), _water("cw", 25, 0.5))
    with pytest.raises(ValueError, match="temperature cross"):
        hx.simulate()


def test_pure_component_cannot_be_held_two_phase():
    hx = _wire(
        HeatExchanger(name="E-1", hot_out_vapor_fraction=0.5), _benzene("V", 100, "gas"), _water("cw", 25, 5.0),
    )
    with pytest.raises(ValueError, match="pure component boils at one temperature"):
        hx.simulate()


def test_hot_side_that_would_need_heating_is_refused():
    # Benzene liquid at 50 C is below its bubble point: "condensing" it to
    # saturated liquid would heat it.
    hx = _wire(HeatExchanger(name="E-1", hot_out_vapor_fraction=0.0),
               _benzene("L", 50, "liquid"), _water("cw", 25, 5.0))
    with pytest.raises(ValueError, match="would have to be heated"):
        hx.simulate()


def test_vapor_fraction_out_of_range_is_refused():
    hx = _wire(HeatExchanger(name="E-1", hot_out_vapor_fraction=1.5), _btx("V", 105, "gas"), _water("cw", 25, 5.0))
    with pytest.raises(ValueError, match="between 0 and 1"):
        hx.simulate()


def test_both_sides_changing_phase_with_both_flows_given_is_over_specified():
    hx = _wire(
        HeatExchanger(name="E-1", hot_out_phase="liquid", cold_out_vapor_fraction=0.5),
        _benzene("V", 100, "gas"), _btx("B", 92.152, "liquid"),
    )
    with pytest.raises(ValueError, match="over-specified"):
        hx.simulate()


def test_both_flows_unknown_is_refused():
    hx = _wire(
        ReboilerHX(name="E-2", hot_out_phase="liquid", cold_out_vapor_fraction=0.4),
        _steam("S", 3e5), _btx("B", 92.152, "liquid", n=None),
    )
    with pytest.raises(ValueError, match="the hot flow and the cold flow are both unknown"):
        hx.simulate()


def test_reboiler_without_a_vapor_fraction_is_refused():
    hx = _wire(ReboilerHX(name="E-2"), _water("oil", 200, 5.0), _btx("B", 92.152, "liquid"))
    with pytest.raises(ValueError, match="needs cold_out_vapor_fraction"):
        hx.simulate()


def test_partial_condenser_without_a_vapor_fraction_is_refused():
    hx = _wire(CondenserHX(name="E-1", condensation_mode="partial"), _btx("V", 105, "gas"), _water("cw", 25, 60.0))
    with pytest.raises(ValueError, match="partial condenser needs hot_out_vapor_fraction"):
        hx.simulate()


def test_latent_heat_spec_alone_is_refused():
    hx = _wire(HeatExchanger(name="E-1", latent_heat=394000.0, Q=HeatFlow(1000, "W")),
               _water("h", 90, 2.0), _water("c", 25, 5.0))
    with pytest.raises(ValueError, match="give hot_out_vapor_fraction or cold_out_vapor_fraction"):
        hx.simulate()


def test_latent_heat_spec_is_not_used_by_simulate_and_says_so():
    hx = _wire(CondenserHX(name="E-1", latent_heat=394000.0), _btx("V", 105, "gas"), _water("cw", 25, 60.0))
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        hx.simulate()
    assert any("latent_heat spec is used by design() and rate() only" in str(w.message) for w in caught)


def test_sensible_service_is_unchanged():
    # No phase-change spec: the sensible balance of the flowsheet tests.
    hx = _wire(HeatExchanger(name="E-1", hot_out_temperature=Temperature(330, "K")),
               MaterialStream("h", temperature=Temperature(360, "K"), mass_flow=MassFlowRate(2, "kg/s"),
                              specific_heat=SpecificHeat(4200, "J/kgK")),
               MaterialStream("c", temperature=Temperature(300, "K"), mass_flow=MassFlowRate(3, "kg/s"),
                              specific_heat=SpecificHeat(4000, "J/kgK")))
    result = hx.simulate()
    assert result["Q"].to("W").value == pytest.approx(252000.0)
    assert hx.cold_out.temperature.to("K").value == pytest.approx(321.0)


def test_heat_exchanger_docs_example_output():
    # docs/user-guide/equipment/heat_exchangers/overview.md, "Flowsheet simulation".
    import contextlib
    import io
    import pathlib
    import re

    page = pathlib.Path(__file__).resolve().parents[1] / "docs/user-guide/equipment/heat_exchangers/overview.md"
    text = page.read_text(encoding="utf-8")
    section = text.split("# Flowsheet simulation: condensing and boiling", 1)[1]
    code = re.search(r"``` python\n(.*?)```", section, re.S).group(1)
    shown = re.search(r"``` text\n(.*?)```", section, re.S).group(1)
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        exec(compile(code, str(page), "exec"), {})
    assert out.getvalue() == shown
