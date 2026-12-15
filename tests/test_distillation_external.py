"""DistillationColumn with an external condenser and reboiler (#130, step 4).

The column keeps its own design (reflux ratio from its spec, constant molar
overflow) and exchanges four streams with the flowsheet:

    overhead       V  = (R + 1) D, distillate composition, dew point     (out)
    reflux         L  = R D,       distillate composition, bubble point  (back)
    reboiler_draw  L' = L + q F,   x_N from L' x_N = V' y_B + B x_B      (out)
    boilup         V' = V - (1 - q) F, y_B in equilibrium with x_B       (back)

so overhead - reflux = D and reboiler_draw - boilup = B, species by species.
"""

import pytest

from processpi.components import Benzene, Toluene
from processpi.equipment.distillation import DistillationColumn
from processpi.equipment.flash import FlashDrum
from processpi.equipment.mixing import Splitter
from processpi.streams import MaterialStream
from processpi.units import HeatFlow, MolarFlowRate, Pressure, Temperature

SPEC = dict(
    components=[Benzene(), Toluene()], light_key="Benzene", heavy_key="Toluene",
    distillate_lk_fraction=0.97, bottoms_lk_fraction=0.02,
)


def _feed():
    return MaterialStream(
        "F", composition={"Benzene": 0.4, "Toluene": 0.6}, molar_flow=MolarFlowRate(100, "kmol/h"),
        temperature=Temperature(95, "C"), pressure=Pressure(1.01325, "bar"),
    )


def _external(condenser="external", reboiler="external", **extra):
    col = DistillationColumn("T-101", feed=_feed(), condenser=condenser, reboiler=reboiler, **SPEC, **extra)
    streams = {}
    for port in col.outlets.keys():
        streams[port] = MaterialStream(port)
        col.connect_outlet(port, streams[port])
    for port in col.inlets.keys():
        if port != "feed":
            streams[port] = MaterialStream(port)
            col.connect_inlet(port, streams[port])
    return col, streams


def _internal_design():
    col = DistillationColumn("T-101", feed=_feed(), **SPEC)
    return col.design().data


def test_ports_follow_the_modes():
    col, _ = _external()
    assert list(col.inlets.keys()) == ["feed", "reflux", "boilup"]
    assert list(col.outlets.keys()) == ["overhead", "reboiler_draw"]
    top_only, _ = _external(reboiler="internal")
    assert list(top_only.outlets.keys()) == ["overhead", "bottoms"]
    default = DistillationColumn("T-101")
    assert list(default.inlets.keys()) == ["feed"]
    assert list(default.outlets.keys()) == ["distillate", "bottoms"]


def test_external_mode_keeps_the_internal_design():
    col, _ = _external()
    col.simulate()
    ext_data, int_data = col.results().data, _internal_design()
    for key in ("reflux_ratio", "N_theoretical", "R_min", "feed_stage"):
        assert ext_data[key] == pytest.approx(int_data[key], rel=1e-12)
    assert ext_data["condenser_duty"].to("W").value == pytest.approx(int_data["condenser_duty"].to("W").value)


def test_overhead_and_reflux_against_the_constant_molar_overflow_flows():
    col, s = _external()
    col.simulate()
    d = col.results().data
    r = d["reflux_ratio"]
    dist = d["distillate"]["D"].to("mol/s").value
    assert s["overhead"].molar_flow().to("mol/s").value == pytest.approx((r + 1.0) * dist, rel=1e-12)
    assert s["overhead"].phase == "gas"
    assert s["overhead"].components == pytest.approx(d["distillate"]["x"])
    # Saturated vapour: the dew point of the distillate, the column's top-stage temperature.
    assert s["overhead"].temperature.to("K").value == pytest.approx(d["temperatures"]["top_stage"].to("K").value, abs=2e-4)
    reflux = d["external"]["reflux"]
    assert reflux["flow"].to("mol/s").value == pytest.approx(r * dist, rel=1e-12)
    assert reflux["temperature"].to("K").value == pytest.approx(d["temperatures"]["condenser"].to("K").value, abs=2e-4)


def test_reboiler_balance_is_exact_species_by_species():
    col, s = _external()
    col.simulate()
    d = col.results().data
    ext = d["external"]
    l_draw, v_boil = ext["reboiler_draw"]["flow"].to("mol/s").value, ext["boilup"]["flow"].to("mol/s").value
    bottoms = d["bottoms"]["B"].to("mol/s").value
    for n in ("Benzene", "Toluene"):
        draw = l_draw * ext["reboiler_draw"]["x"][n]
        assert draw == pytest.approx(v_boil * ext["boilup"]["x"][n] + bottoms * d["bottoms"]["x"][n], rel=1e-12)
    # Internal flows of the design.
    assert l_draw == pytest.approx(d["internal_flows"]["L_stripping"].to("mol/s").value, rel=1e-12)
    assert v_boil == pytest.approx(d["internal_flows"]["V_stripping"].to("mol/s").value, rel=1e-12)
    assert s["reboiler_draw"].phase == "liquid"
    assert s["reboiler_draw"].molar_flow().to("mol/s").value == pytest.approx(l_draw, rel=1e-12)


def test_flashing_the_draw_at_the_reboiler_temperature_gives_the_bottoms_and_boilup():
    col, s = _external()
    col.simulate()
    d = col.results().data
    ext = d["external"]
    drum = FlashDrum("V-1", temperature=ext["boilup"]["temperature"])
    drum.connect_inlet("in", s["reboiler_draw"])
    drum.connect_outlet("vapor", s["boilup"])
    bottoms = MaterialStream("B")
    drum.connect_outlet("liquid", bottoms)
    data = drum.simulate()
    # Every Temperature is rounded to 1e-4 K, so the column's bubble point
    # holds sum(K x) = 1 to about 1e-6; toluene's K of 0.97 at the reboiler
    # makes the flash sensitive to that, hence 5e-4 rather than 1e-9 here.
    assert data["vapor_fraction"] == pytest.approx(ext["vapor_fraction_reboiler"], abs=5e-4)
    assert bottoms.molar_flow().to("mol/s").value == pytest.approx(d["bottoms"]["B"].to("mol/s").value, rel=1e-3)
    assert bottoms.components["Benzene"] == pytest.approx(d["bottoms"]["x"]["Benzene"], abs=1e-5)


def test_returned_streams_are_checked_not_used():
    col, s = _external()
    first = col.simulate()
    assert first["reflux_check"]["returned"] is False
    assert first["boilup_check"]["returned"] is False
    ext = col.results().data["external"]

    split = Splitter("S-1", {"reflux": ext["reflux_split"], "distillate": 1.0 - ext["reflux_split"]})
    split.connect_inlet("in", s["overhead"])
    split.connect_outlet("reflux", s["reflux"])
    split.connect_outlet("distillate", MaterialStream("D"))
    split.simulate()
    second = col.simulate()
    check = second["reflux_check"]
    assert check["returned"] is True
    assert check["flow_error"] == pytest.approx(0.0, abs=1e-12)
    assert check["composition_error"] == pytest.approx(0.0, abs=1e-12)
    assert "returned          : flow +0.000 %" in col.summary()

    # A reflux that is 10 % short is reported, and the design does not move.
    r_before = col.results().data["reflux_ratio"]
    split.fractions = {"reflux": 0.9 * ext["reflux_split"], "distillate": 1.0 - 0.9 * ext["reflux_split"]}
    split.simulate()
    third = col.simulate()
    assert third["reflux_check"]["flow_error"] == pytest.approx(-0.1, rel=1e-9)
    assert col.results().data["reflux_ratio"] == r_before


def test_internal_end_still_writes_its_product():
    col, s = _external(reboiler="internal")
    col.simulate()
    d = col.results().data
    assert s["bottoms"].molar_flow().to("mol/s").value == pytest.approx(d["bottoms"]["B"].to("mol/s").value)
    assert d["external_ports"] == ("overhead",)
    assert "boilup_check" not in d


def test_default_column_is_unchanged():
    col = DistillationColumn("T-101", feed=_feed(), **SPEC)
    col.connect_outlet("distillate", MaterialStream("D"))
    col.connect_outlet("bottoms", MaterialStream("B"))
    out = col.simulate()
    assert "external" not in col.results().data
    assert "reflux_check" not in out
    assert "External condenser" not in col.summary()


def test_external_needs_component_data():
    col = DistillationColumn("T-101", feed=_feed(), condenser="external", light_key="Benzene", heavy_key="Toluene",
                             relative_volatility={"Benzene": 2.4, "Toluene": 1.0},
                             distillate_lk_fraction=0.97, bottoms_lk_fraction=0.02)
    with pytest.raises(ValueError, match="needs `components`"):
        col.design()


def test_unknown_mode_is_refused():
    with pytest.raises(ValueError, match="condenser must be 'internal' or 'external'"):
        DistillationColumn("T-101", condenser="partial")


def test_distillate_port_with_external_condenser_is_refused():
    with pytest.raises(ValueError, match="connect 'overhead' instead"):
        DistillationColumn("T-101", distillate=MaterialStream("D"), condenser="external")


def test_unconnected_overhead_is_refused():
    col = DistillationColumn("T-101", feed=_feed(), condenser="external", **SPEC)
    col.connect_outlet("bottoms", MaterialStream("B"))
    with pytest.raises(ValueError, match="outlet port 'overhead' is not connected"):
        col.simulate()


def _flash_units(col, s):
    """A total condenser and a partial reboiler as flash drums at the column's temperatures."""
    ext = col.results().data["external"]
    cond = FlashDrum("E-101", temperature=ext["reflux"]["temperature"])
    cond.connect_inlet("in", s["overhead"])
    cond.connect_outlet("vapor", MaterialStream("vent"))
    cond.connect_outlet("liquid", MaterialStream("condensate"))
    reb = FlashDrum("E-102", temperature=ext["boilup"]["temperature"])
    reb.connect_inlet("in", s["reboiler_draw"])
    reb.connect_outlet("vapor", s["boilup"])
    reb.connect_outlet("liquid", MaterialStream("B"))
    return cond.simulate(), reb.simulate()


def test_duty_check_against_flash_drum_condenser_and_reboiler():
    col, s = _external()
    col.simulate()
    cond, reb = _flash_units(col, s)
    assert cond["duty_w"] < 0.0 < reb["duty_w"]
    d = col.results().data
    checks = col.duty_check(condenser=cond, reboiler=reb)
    assert d["duty_check"] is checks
    for end, unit_w in (("condenser", -cond["duty_w"]), ("reboiler", reb["duty_w"])):
        c = checks[end]
        column_w = d[f"{end}_duty"].to("W").value
        assert c["unit_duty"].to("W").value == pytest.approx(unit_w, rel=1e-12)
        assert c["column_duty"].to("W").value == pytest.approx(column_w, rel=1e-12)
        assert c["difference_w"] == pytest.approx(unit_w - column_w, rel=1e-12)
        assert c["error"] == pytest.approx((unit_w - column_w) / column_w, rel=1e-12)
        # The units add sensible heat the column's latent-only duties leave
        # out (the vapour cooled from its dew point, the draw heated to the
        # reboiler temperature): a little more, well under 1 %.
        assert 0.0 < c["error"] < 0.01
    summary = col.summary()
    assert "Duty check (flowsheet units)" in summary
    assert f"unit {-cond['duty_w'] / 1000:.1f} kW, column {d['condenser_duty'].to('kW').original_value:.1f} kW" in summary
    assert f"({checks['reboiler']['error'] * 100:+.2f} %)" in summary


def test_duty_check_accepts_a_heat_flow_a_number_or_an_exchanger_result():
    col, _ = _external()
    col.simulate()
    q = col.results().data["condenser_duty"].to("W").value * 1.05
    for given in (HeatFlow(q / 1000.0, "kW"), q, {"Q": HeatFlow(q, "W")}):
        check = col.duty_check(condenser=given)["condenser"]
        assert check["unit_duty"].to("W").value == pytest.approx(q, rel=1e-12)
        assert check["error"] == pytest.approx(0.05, rel=1e-9)
    assert set(col.results().data["duty_check"]) == {"condenser"}


def test_duty_check_is_cleared_by_the_next_run():
    col, _ = _external()
    col.simulate()
    col.duty_check(reboiler=1.0e6)
    assert "Duty check" in col.summary()
    col.simulate()
    assert "duty_check" not in col.results().data
    assert "Duty check" not in col.summary()


def test_duty_check_refusals():
    col, s = _external()
    with pytest.raises(RuntimeError, match="Run the column first"):
        col.duty_check(condenser=1.0e6)
    col.simulate()
    cond, reb = _flash_units(col, s)
    with pytest.raises(ValueError, match="needs a condenser or a reboiler duty"):
        col.duty_check()
    # The condenser's result given as the reboiler: that unit removes heat.
    with pytest.raises(ValueError, match="the reboiler unit removes heat"):
        col.duty_check(reboiler=cond)
    with pytest.raises(ValueError, match="the condenser unit adds heat"):
        col.duty_check(condenser=reb)
    with pytest.raises(ValueError, match="neither 'Q' nor 'duty_w'"):
        col.duty_check(condenser={"duty": 1.0})
    with pytest.raises(ValueError, match="must be a HeatFlow, a number in W or a simulate\\(\\) result, not str"):
        col.duty_check(reboiler="1 MW")
    with pytest.raises(ValueError, match="must be finite"):
        col.duty_check(reboiler=float("nan"))
    assert "duty_check" not in col.results().data


def test_distillation_docs_example_output():
    # docs/user-guide/equipment/distillation_column.md, "External condenser and reboiler".
    import contextlib
    import io
    import pathlib
    import re

    page = pathlib.Path(__file__).resolve().parents[1] / "docs/user-guide/equipment/distillation_column.md"
    section = page.read_text(encoding="utf-8").split("### External condenser and reboiler", 1)[1]
    code = re.search(r"```python\n(.*?)```", section, re.S).group(1)
    shown = re.search(r"``` text\n(.*?)```", section, re.S).group(1)
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        exec(compile(code, str(page), "exec"), {})
    assert out.getvalue() == shown
