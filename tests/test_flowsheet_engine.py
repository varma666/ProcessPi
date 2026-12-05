"""FlowsheetEngine: fit() checks, run() results, and the docs examples."""

import contextlib
import io
import re
import warnings
from pathlib import Path

import pytest

from processpi.components import Benzene, Mixture, Toluene
from processpi.equipment import FlashDrum, Mixer, Splitter
from processpi.integration import Flowsheet, FlowsheetEngine, FlowsheetResults
from processpi.streams import MaterialStream
from processpi.units import MolarFlowRate, Pressure, Temperature

ROOT = Path(__file__).resolve().parents[1]


def liquid_feed(name="feed", benzene=0.5, t_c=25.0, mol_s=100.0):
    t, p = Temperature(t_c, "C"), Pressure(1, "atm")
    mix = Mixture({Benzene: benzene, Toluene: 1 - benzene}, temperature=t, pressure=p, phase="liquid")
    return MaterialStream(name, component=mix, temperature=t, pressure=p,
                          molar_flow=MolarFlowRate(mol_s, "mol/s"), phase="liquid")


def recycle_plant(liquid_estimate=False):
    """The flash drum with liquid recycle of the docs: units, streams and connections."""
    s = {n: MaterialStream(n) for n in ("mixed", "vapor", "liquid", "product", "recycle")}
    s["feed"] = liquid_feed()
    if liquid_estimate:  # a start value, for tearing the drum liquid
        s["liquid"] = liquid_feed("liquid", benzene=0.4, t_c=95, mol_s=115)
    u = {
        "mixer": Mixer("M-101"),
        "drum": FlashDrum("V-101", temperature=Temperature(95, "C")),
        "split": Splitter("S-101", {"product": 0.5, "recycle": 0.5}),
    }
    conns = [
        (s["feed"], u["mixer"], "in1"),
        (s["mixed"], u["mixer"], "out", u["drum"], "in"),
        (s["liquid"], u["drum"], "liquid", u["split"], "in"),
        (s["recycle"], u["split"], "recycle", u["mixer"], "in2"),
        (s["vapor"], u["drum"], "vapor"),
        (s["product"], u["split"], "product"),
    ]
    return u, s, conns


def mol_s(stream):
    return stream.molar_flow().to("mol/s").original_value


# ----------------------------------------------------------------------
# run(): results
# ----------------------------------------------------------------------
def test_engine_gives_the_same_streams_as_a_flowsheet_built_by_hand():
    u, s, conns = recycle_plant()
    results = FlowsheetEngine("engine").fit(connections=conns).run()

    u2, s2, _ = recycle_plant()
    fs = Flowsheet("by hand")
    fs.connect(s2["feed"], u2["mixer"], "in1")
    fs.connect(s2["mixed"], u2["mixer"], "out", u2["drum"], "in")
    fs.connect(s2["liquid"], u2["drum"], "liquid", u2["split"], "in")
    fs.connect(s2["recycle"], u2["split"], "recycle", u2["mixer"], "in2")
    u2["drum"].connect_outlet("vapor", s2["vapor"])
    u2["split"].connect_outlet("product", s2["product"])
    report = fs.run()

    assert results["run_order"][0]["iterations"] == report["loops"][0]["iterations"]
    for name in ("mixed", "liquid", "recycle", "vapor", "product"):
        a, b = s[name], s2[name]
        assert mol_s(a) == pytest.approx(mol_s(b), rel=1e-12)
        assert a.temperature.to("K").value == pytest.approx(b.temperature.to("K").value, rel=1e-12)
        for comp, x in a.components.items():
            assert x == pytest.approx(b.components[comp], rel=1e-12)


def test_results_hold_status_run_order_units_and_streams():
    _, s, conns = recycle_plant()
    results = FlowsheetEngine("Flash with liquid recycle").fit(connections=conns).run()

    assert isinstance(results, FlowsheetResults)
    assert results.converged is True
    assert results["name"] == "Flash with liquid recycle"
    (loop,) = results["run_order"]
    assert loop["loop"] == ["M-101", "V-101", "S-101"]
    assert loop["tear_streams"] == ["recycle"]
    assert loop["method"] == "wegstein" and loop["converged"] is True
    assert list(results["units"]) == ["M-101", "V-101", "S-101"]
    assert results["units"]["V-101"]["type"] == "FlashDrum"
    assert results.unit("V-101")["vapor_fraction"] == pytest.approx(0.26886, abs=1e-5)
    assert results.stream("vapor")["molar_flow"].to("mol/s").original_value == pytest.approx(42.378, abs=1e-3)
    assert results["warnings"] == []
    # Streams in the order the connections give them.
    assert [row["stream"] for row in results.stream_table()] == \
        ["feed", "mixed", "liquid", "recycle", "vapor", "product"]


def test_recycle_steady_state_is_one_flash_of_the_fresh_feed():
    # Vapour and product leave with the drum's equilibrium compositions, so
    # together they are one flash of the feed at the drum's T and P.
    _, s, conns = recycle_plant()
    FlowsheetEngine().fit(connections=conns).run()

    feed = liquid_feed()
    drum = FlashDrum("single", temperature=Temperature(95, "C"))
    vapor, liquid = MaterialStream("v"), MaterialStream("l")
    drum.connect_inlet("in", feed)
    drum.connect_outlet("vapor", vapor)
    drum.connect_outlet("liquid", liquid)
    drum.simulate()

    assert mol_s(s["vapor"]) == pytest.approx(mol_s(vapor), rel=1e-6)
    assert mol_s(s["product"]) == pytest.approx(mol_s(liquid), rel=1e-6)
    # Benzene balance over the plant.
    benzene_out = mol_s(s["vapor"]) * s["vapor"].components["Benzene"] + \
        mol_s(s["product"]) * s["product"].components["Benzene"]
    assert benzene_out == pytest.approx(50.0, rel=1e-6)


def test_no_loop_flowsheet_runs_once_in_flow_order():
    feed_a, feed_b = liquid_feed("feed_a", 0.8, 30, 60), liquid_feed("feed_b", 0.2, 60, 40)
    mixed, vapor, liquid = MaterialStream("mixed"), MaterialStream("vapor"), MaterialStream("liquid")
    mixer, drum = Mixer("M-101"), FlashDrum("V-101", temperature=Temperature(95, "C"))
    # The drum is listed first: the run order still follows the flow.
    results = FlowsheetEngine("Blend").fit(connections=[
        (vapor, drum, "vapor"),
        (mixed, mixer, "out", drum, "in"),
        (feed_a, mixer, "in1"),
        (feed_b, mixer, "in2"),
        (liquid, drum, "liquid"),
    ]).run()
    assert results.converged is True
    assert results["run_order"] == [{"unit": "M-101"}, {"unit": "V-101"}]
    assert "Status   : solved (no recycle loop)" in results.summary()
    assert mol_s(mixed) == pytest.approx(100.0, rel=1e-12)
    assert mol_s(vapor) + mol_s(liquid) == pytest.approx(100.0, rel=1e-9)


def test_a_product_tuple_connects_the_outlet():
    u, s, conns = recycle_plant()
    FlowsheetEngine().fit(connections=conns).run()
    assert u["drum"].outlets["vapor"] is s["vapor"]
    assert u["split"].outlets["product"] is s["product"]


def test_fit_connects_nothing_until_run():
    u, s, conns = recycle_plant()
    model = FlowsheetEngine().fit(connections=conns)
    assert u["mixer"].inlets["in1"] is None
    assert u["drum"].outlets["vapor"] is None
    model.run()
    assert u["mixer"].inlets["in1"] is s["feed"]


def test_named_tear_stream_and_direct_substitution_reach_the_same_answer():
    _, s, conns = recycle_plant()
    base = FlowsheetEngine().fit(connections=conns).run()
    vapor_ref = base.stream("vapor")["molar_flow"].to("mol/s").original_value

    # The splitter cannot run with an empty inlet, so the torn liquid gets an estimate.
    _, s1, conns1 = recycle_plant(liquid_estimate=True)
    torn = FlowsheetEngine().fit(connections=conns1, tear_streams=["liquid"]).run()
    assert torn["run_order"][0]["tear_streams"] == ["liquid"]
    assert torn.converged
    assert mol_s(s1["vapor"]) == pytest.approx(vapor_ref, rel=1e-6)

    _, s2, conns2 = recycle_plant()
    direct = FlowsheetEngine().fit(connections=conns2, tear_streams=s2["recycle"], method="direct").run()
    assert direct["run_order"][0]["method"] == "direct"
    assert direct.converged
    assert mol_s(s2["vapor"]) == pytest.approx(vapor_ref, rel=1e-6)


def test_a_loop_out_of_passes_is_reported_not_raised():
    _, _, conns = recycle_plant()
    model = FlowsheetEngine("short").fit(connections=conns, max_iterations=2)
    with pytest.warns(UserWarning, match="did not converge"):
        results = model.run()
    assert results.converged is False
    assert results["run_order"][0]["converged"] is False
    assert len(results["warnings"]) == 1 and "did not converge" in results["warnings"][0]
    text = results.summary()
    assert "Status   : NOT converged" in text
    assert "NOT converged in 2 passes" in text
    assert "Warnings" in text


def test_fit_wraps_a_flowsheet_built_by_hand():
    u, s, _ = recycle_plant()
    fs = Flowsheet("Hand built")
    fs.connect(s["feed"], u["mixer"], "in1")
    fs.connect(s["mixed"], u["mixer"], "out", u["drum"], "in")
    fs.connect(s["liquid"], u["drum"], "liquid", u["split"], "in")
    fs.connect(s["recycle"], u["split"], "recycle", u["mixer"], "in2")
    u["drum"].connect_outlet("vapor", s["vapor"])
    u["split"].connect_outlet("product", s["product"])

    model = FlowsheetEngine().fit(flowsheet=fs)
    results = model.run()
    assert results["name"] == "Hand built"
    assert results.flowsheet is fs and model.flowsheet is fs
    assert results.converged
    assert mol_s(s["vapor"]) == pytest.approx(42.378, abs=1e-3)


def test_run_again_starts_from_the_converged_recycle():
    _, s, conns = recycle_plant()
    model = FlowsheetEngine().fit(connections=conns)
    first = model.run()
    vapor = mol_s(s["vapor"])
    second = model.run()
    assert second["run_order"][0]["iterations"] < first["run_order"][0]["iterations"]
    assert second.converged
    assert mol_s(s["vapor"]) == pytest.approx(vapor, rel=1e-9)


def test_run_and_results_need_fit_and_run_first():
    model = FlowsheetEngine()
    assert model.summary() is None
    with pytest.raises(RuntimeError, match="fit"):
        model.run()
    with pytest.raises(RuntimeError, match="run"):
        model.results()
    _, _, conns = recycle_plant()
    model.fit(connections=conns)
    results = model.run()
    assert model.results() is results
    assert model.summary() == results.summary()
    model.fit(connections=conns)          # a new fit forgets the old results
    with pytest.raises(RuntimeError, match="run"):
        model.results()


def test_unit_and_stream_lookup_name_what_exists():
    _, _, conns = recycle_plant()
    results = FlowsheetEngine("lookup").fit(connections=conns).run()
    with pytest.raises(KeyError, match="M-101, V-101, S-101"):
        results.unit("V-999")
    with pytest.raises(KeyError, match="feed, mixed"):
        results.stream("nothing")


def test_summary_lists_run_order_units_and_streams():
    _, _, conns = recycle_plant()
    text = FlowsheetEngine("Flash with liquid recycle", connections=conns).run().summary()
    assert text.splitlines()[1] == "FLOWSHEET: Flash with liquid recycle"
    assert "1. Recycle loop M-101 -> V-101 -> S-101" in text
    assert "tear stream recycle, wegstein: converged in" in text
    assert "V-101 (FlashDrum)" in text
    assert re.search(r"temperature\s+: 95\.00 C", text)
    assert re.search(r"duty_w\s+: 2427\.\d\d kW", text)
    assert re.search(r"vapor\s+V-101:vapor\s+-\s+gas\s+95\.00", text)


def test_verbose_prints_each_unit(capsys):
    _, _, conns = recycle_plant()
    FlowsheetEngine("v", verbose=True).fit(connections=conns).run()
    out = capsys.readouterr().out
    assert "Running M-101 (Mixer)" in out
    assert "Loop M-101, V-101, S-101: converged" in out


# ----------------------------------------------------------------------
# fit(): refusals
# ----------------------------------------------------------------------
def test_fit_needs_connections_or_a_flowsheet_not_both():
    _, _, conns = recycle_plant()
    with pytest.raises(ValueError, match="either connections or a flowsheet"):
        FlowsheetEngine().fit()
    with pytest.raises(ValueError, match="either connections or a flowsheet"):
        FlowsheetEngine().fit(connections=conns, flowsheet=Flowsheet("x"))
    with pytest.raises(TypeError, match="must be a Flowsheet"):
        FlowsheetEngine().fit(flowsheet="plant")


@pytest.mark.parametrize("kwargs, message", [
    ({"method": "newton"}, "method must be"),
    ({"max_iterations": 0}, "max_iterations"),
    ({"max_iterations": 2.5}, "max_iterations"),
    ({"tolerance": 0.0}, "tolerance must be positive"),
    ({"q_min": 0.5, "q_max": 0.0}, "q_min <= q_max < 1"),
    ({"q_max": 1.0}, "q_min <= q_max < 1"),
])
def test_fit_refuses_bad_solver_settings(kwargs, message):
    _, _, conns = recycle_plant()
    with pytest.raises(ValueError, match=message):
        FlowsheetEngine().fit(connections=conns, **kwargs)


def test_fit_refuses_malformed_connections():
    u, s, _ = recycle_plant()
    with pytest.raises(TypeError, match="non-empty list"):
        FlowsheetEngine().fit(connections=[])
    with pytest.raises(TypeError, match="Connection 1 must be a tuple"):
        FlowsheetEngine().fit(connections=[(s["feed"], u["mixer"])])
    with pytest.raises(TypeError, match="first item must be a MaterialStream"):
        FlowsheetEngine().fit(connections=[("feed", u["mixer"], "in1")])
    with pytest.raises(TypeError, match="is not an Equipment unit"):
        FlowsheetEngine().fit(connections=[(s["feed"], "M-101", "in1")])


def test_fit_refuses_unknown_ports_and_lists_the_real_ones():
    u, s, _ = recycle_plant()
    with pytest.raises(ValueError, match="M-101: no port 'in3'; inlets: in1, in2; outlets: out"):
        FlowsheetEngine().fit(connections=[(s["feed"], u["mixer"], "in3")])
    with pytest.raises(ValueError, match="V-101: no outlet port 'top'; outlets: vapor, liquid"):
        FlowsheetEngine().fit(connections=[(s["vapor"], u["drum"], "top", u["split"], "in")])
    with pytest.raises(ValueError, match="S-101: no inlet port 'feed'; inlets: in"):
        FlowsheetEngine().fit(connections=[(s["liquid"], u["drum"], "liquid", u["split"], "feed")])


def test_fit_refuses_a_port_or_stream_used_twice():
    u, s, _ = recycle_plant()
    other = liquid_feed("other")
    with pytest.raises(ValueError, match="M-101: inlet port 'in1' is given two streams, 'feed' and 'other'"):
        FlowsheetEngine().fit(connections=[(s["feed"], u["mixer"], "in1"), (other, u["mixer"], "in1")])
    with pytest.raises(ValueError, match="Stream 'feed' goes to two inlets, M-101:in1 and M-101:in2"):
        FlowsheetEngine().fit(connections=[(s["feed"], u["mixer"], "in1"), (s["feed"], u["mixer"], "in2")])
    with pytest.raises(ValueError, match="Stream 'liquid' comes from two outlets, V-101:liquid and S-101:product"):
        FlowsheetEngine().fit(connections=[(s["liquid"], u["drum"], "liquid"), (s["liquid"], u["split"], "product")])
    with pytest.raises(ValueError, match="given as a product of V-101 and a feed of S-101"):
        FlowsheetEngine().fit(connections=[(s["liquid"], u["drum"], "liquid"), (s["liquid"], u["split"], "in")])


def test_fit_refuses_a_port_already_holding_another_stream():
    u, s, conns = recycle_plant()
    u["mixer"].connect_inlet("in1", liquid_feed("left over"))
    with pytest.raises(ValueError, match="M-101: inlet port 'in1' already holds stream 'left over'"):
        FlowsheetEngine().fit(connections=conns)


def test_fit_refuses_two_units_or_two_streams_with_one_name():
    _, _, conns = recycle_plant()
    twin = Splitter("V-101", [0.5, 0.5])
    with pytest.raises(ValueError, match="Two units are called 'V-101'"):
        FlowsheetEngine().fit(connections=conns + [(MaterialStream("x"), twin, "out1")])
    _, _, conns = recycle_plant()
    with pytest.raises(ValueError, match="Two streams are called 'feed'"):
        FlowsheetEngine().fit(connections=conns + [(liquid_feed("feed"), Mixer("M-102"), "in1")])


def test_fit_checks_tear_streams():
    # A second splitter downstream of the loop: 'out' runs between two units but not in a loop.
    u, s, conns = recycle_plant()
    after = Splitter("S-102", {"a": 0.5, "b": 0.5})
    out_a, out_b = MaterialStream("out_a"), MaterialStream("out_b")
    conns = [c for c in conns if c[0] is not s["product"]]
    conns += [(s["product"], u["split"], "product", after, "in"), (out_a, after, "a"), (out_b, after, "b")]

    with pytest.raises(ValueError, match="Tear stream 'feed' is not a stream between two units"):
        FlowsheetEngine().fit(connections=conns, tear_streams=["feed"])
    with pytest.raises(ValueError, match="do not break every loop through"):
        FlowsheetEngine().fit(connections=conns, tear_streams=["product"])
    with pytest.raises(ValueError, match="Tear stream 'product' is not in a recycle loop"):
        FlowsheetEngine().fit(connections=conns, tear_streams=["recycle", "product"])
    with pytest.raises(TypeError, match="tear stream is a MaterialStream or its name"):
        FlowsheetEngine().fit(connections=conns, tear_streams=[3])
    # And the plant runs with the valid tear.
    results = FlowsheetEngine().fit(connections=conns, tear_streams="recycle").run()
    assert results["run_order"][-1] == {"unit": "S-102"}


def test_a_refused_fit_leaves_the_units_unconnected():
    u, s, conns = recycle_plant()
    with pytest.raises(ValueError):
        FlowsheetEngine().fit(connections=conns + [(liquid_feed("extra"), u["mixer"], "in9")])
    assert all(port is None for port in u["mixer"].inlets.values_ordered())
    assert all(port is None for port in u["drum"].outlets.values_ordered())


# ----------------------------------------------------------------------
# Flowsheet additions
# ----------------------------------------------------------------------
def test_flowsheet_records_its_run_order_and_formats_the_stream_table(capsys):
    u, s, _ = recycle_plant()
    fs = Flowsheet("plain")
    fs.connect(s["feed"], u["mixer"], "in1")
    fs.connect(s["mixed"], u["mixer"], "out", u["drum"], "in")
    fs.connect(s["liquid"], u["drum"], "liquid", u["split"], "in")
    fs.connect(s["recycle"], u["split"], "recycle", u["mixer"], "in2")
    u["drum"].connect_outlet("vapor", s["vapor"])
    u["split"].connect_outlet("product", s["product"])
    fs.run()
    assert fs.run_order == [{"loop": ["M-101", "V-101", "S-101"], "tear_streams": ["recycle"]}]
    fs.print_stream_table()
    assert capsys.readouterr().out == fs.format_stream_table() + "\n"


# ----------------------------------------------------------------------
# Docs examples: each python block runs and prints the text block after it
# ----------------------------------------------------------------------
DOC_PAGES = [
    "docs/user-guide/equipment/flowsheet_engine.md",
    "docs/examples/integration/flash_liquid_recycle.md",
    "docs/examples/integration/feed_preheater_recycle.md",
]


@pytest.mark.parametrize("page", DOC_PAGES)
def test_docs_examples_print_what_the_page_shows(page):
    text = (ROOT / page).read_text(encoding="utf-8")
    pairs = re.findall(r"```python\n(.*?)```\n\n```text\n(.*?)\n```", text, re.S)
    assert pairs, f"{page} has no python block followed by its output"
    namespace = {}
    for code, shown in pairs:
        buffer = io.StringIO()
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            with contextlib.redirect_stdout(buffer):
                exec(code, namespace)
        assert buffer.getvalue().rstrip() == shown.rstrip()
