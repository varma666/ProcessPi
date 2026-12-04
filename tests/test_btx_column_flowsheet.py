"""The full benzene-toluene column flowsheet of docs/examples/integration/btx_column_flowsheet.md (#130, step 5).

The page's code is run as it is, and its streams and units are checked:
species balances around every unit, the overall balance with the column's
boil-up check, the utilities against CoolProp and the duty check.
"""

import contextlib
import io
import pathlib
import re

import pytest

CoolProp = pytest.importorskip("CoolProp.CoolProp")

PAGE = pathlib.Path(__file__).resolve().parents[1] / "docs/examples/integration/btx_column_flowsheet.md"


def _page_blocks():
    text = PAGE.read_text(encoding="utf-8").split("## Flowsheet", 1)[1]
    code = re.search(r"```python\n(.*?)```", text, re.S).group(1)
    shown = re.search(r"``` text\n(.*?)```", text, re.S).group(1)
    return code, shown


@pytest.fixture(scope="module")
def run():
    code, shown = _page_blocks()
    namespace, out = {}, io.StringIO()
    with contextlib.redirect_stdout(out):
        exec(compile(code, str(PAGE), "exec"), namespace)
    namespace["_printed"], namespace["_shown"] = out.getvalue(), shown
    return namespace


def _species(stream):
    """Species mol/s of a composition stream."""
    assert str(stream.basis).lower() == "mole"
    n = stream.molar_flow().to("mol/s").value
    return {name: n * x for name, x in stream.components.items()}


def _assert_species(left, right, rel=1e-9):
    for name in set(left) | set(right):
        assert left.get(name, 0.0) == pytest.approx(right.get(name, 0.0), rel=rel, abs=1e-12), name


def test_page_output_is_what_the_code_prints(run):
    assert run["_printed"] == run["_shown"]


def test_loop_converges_and_the_returns_match_the_design(run):
    loop = run["fs"].convergence["loops"][0]
    assert loop["converged"] is True
    assert loop["iterations"] == 2
    assert set(loop["tear_streams"]) == {"Reflux", "Boil-up"}
    data = run["column"].results().data
    reflux, boilup = data["reflux_check"], data["boilup_check"]
    assert reflux["returned"] and boilup["returned"]
    # The splitter returns exactly the design reflux.
    assert reflux["flow_error"] == pytest.approx(0.0, abs=1e-12)
    assert reflux["composition_error"] == pytest.approx(0.0, abs=1e-12)
    # The flash returns the design boil-up to the 0.1 mK temperature rounding.
    assert abs(boilup["flow_error"]) < 2e-4
    assert boilup["composition_error"] < 1e-5


def test_distillate_is_the_column_design(run):
    data = run["column"].results().data
    distillate = run["s"]["Distillate"]
    assert distillate.molar_flow().to("mol/s").value == pytest.approx(data["distillate"]["D"].to("mol/s").value, rel=1e-12)
    for name, x in data["distillate"]["x"].items():
        assert distillate.components[name] == pytest.approx(x, rel=1e-12)


def test_every_unit_conserves_species(run):
    s = run["s"]
    _assert_species(_species(s["Overhead"]), _species(s["Condensate"]))
    reflux, distillate = _species(s["Reflux"]), _species(s["Distillate"])
    _assert_species(_species(s["Condensate"]), {n: reflux[n] + distillate[n] for n in reflux})
    _assert_species(_species(s["Draw"]), _species(s["Reboiler out"]))
    boilup, bottoms = _species(s["Boil-up"]), _species(s["Bottoms"])
    _assert_species(_species(s["Reboiler out"]), {n: boilup[n] + bottoms[n] for n in boilup})


def test_overall_balance_closes_with_the_column_boilup_check(run):
    # The column keeps its design (it owns R): out of it go V and L', back come
    # L and the boil-up the drum returns. Feed + (boil-up designed - boil-up
    # returned) = distillate + bottoms, species by species.
    data = run["column"].results().data
    design = data["external"]["boilup"]
    v_design = design["flow"].to("mol/s").value
    feed = run["feed"]
    f = feed.molar_flow().to("mol/s").value
    returned = _species(run["s"]["Boil-up"])
    distillate, bottoms = _species(run["s"]["Distillate"]), _species(run["s"]["Bottoms"])
    lhs = {n: f * feed.components[n] + v_design * design["x"][n] - returned[n] for n in distillate}
    _assert_species(lhs, {n: distillate[n] + bottoms[n] for n in distillate})
    # And the gap left open by the check itself is small.
    total_feed = f
    assert abs(sum(distillate.values()) + sum(bottoms.values()) - total_feed) / total_feed < 2e-4


def test_utilities_against_their_own_balances(run):
    condenser, reboiler, s = run["condenser"], run["reboiler"], run["s"]
    q_cond = condenser.data["Q"].to("W").value
    water = s["Water out"].mass_flow().to("kg/s").value
    assert q_cond == pytest.approx(water * 4180.0 * 10.0, rel=1e-9)

    # 3 bar steam at 140 C condensed to saturated liquid: CoolProp's enthalpy drop.
    p = 3.0e5
    h_in = CoolProp.PropsSI("H", "T", 140.0 + 273.15, "P", p, "Water")
    h_out = CoolProp.PropsSI("H", "P", p, "Q", 0, "Water")
    steam = s["Steam condensate"].mass_flow().to("kg/s").value
    assert reboiler.data["Q"].to("W").value == pytest.approx(steam * (h_in - h_out), rel=1e-5)
    t_sat = CoolProp.PropsSI("T", "P", p, "Q", 0, "Water")
    assert s["Steam condensate"].temperature.to("K").value == pytest.approx(t_sat, abs=2e-4)


def test_duty_check_on_the_page(run):
    duties = run["duties"]
    data = run["column"].results().data
    assert data["duty_check"] is duties
    for end, unit in (("condenser", run["condenser"]), ("reboiler", run["reboiler"])):
        assert duties[end]["unit_duty"].to("W").value == pytest.approx(unit.data["Q"].to("W").value, rel=1e-12)
        assert duties[end]["column_duty"].to("W").value == pytest.approx(data[f"{end}_duty"].to("W").value, rel=1e-12)
        # Sensible heat the column's latent-only estimate leaves out: a little more.
        assert 0.0 < duties[end]["error"] < 0.01
