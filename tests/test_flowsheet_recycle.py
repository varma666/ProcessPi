"""Flowsheet recycle loops: tear streams, direct substitution and Wegstein, reports, refusals."""

import warnings

import pytest

from processpi.components import Benzene, Mixture, Toluene, Water
from processpi.equipment import FlashDrum, Mixer, Splitter
from processpi.integration.flowsheet import Flowsheet
from processpi.integration.recycle import wegstein
from processpi.streams import MaterialStream
from processpi.units import MassFlowRate, MolarFlowRate, Pressure, Temperature

ATM = Pressure(1, "atm")


def water_feed(kg_s=1.0, t_c=25.0, name="feed"):
    return MaterialStream(name, component=Water(), temperature=Temperature(t_c, "C"),
                          pressure=Pressure(2, "bar"), mass_flow=MassFlowRate(kg_s, "kg/s"))


def purge_loop(purge=0.1, feed=None, tag=""):
    """feed -> Mixer -> Splitter -> (purge out, recycle back to the Mixer)."""
    feed = feed or water_feed()
    s = {k: MaterialStream(k + tag) for k in ("mixed", "recycle", "purge")}
    m = Mixer("M" + tag)
    sp = Splitter("S" + tag, {"purge": purge, "recycle": 1 - purge})
    fs = Flowsheet("purge loop")
    fs.connect(feed, m, "in1")
    fs.connect(s["mixed"], m, "out", sp, "in")
    fs.connect(s["recycle"], sp, "recycle", m, "in2")
    return fs, feed, s, sp


def test_a_purge_loop_converges_to_the_mass_balance():
    # Steady state: purge = feed, so the loop carries feed / purge fraction.
    fs, feed, s, sp = purge_loop(0.1)
    sp.connect_outlet("purge", s["purge"])
    report = fs.run(tolerance=1e-9, max_iterations=200)
    assert report["converged"] is True
    (loop,) = report["loops"]
    assert loop["tear_streams"] == ["recycle"]
    assert loop["units"] == ["M", "S"]
    assert s["mixed"].mass_flow().value == pytest.approx(10.0, rel=1e-6)
    assert s["purge"].mass_flow().value == pytest.approx(1.0, rel=1e-6)
    assert s["mixed"].temperature.value == pytest.approx(298.15)
    assert fs.convergence is report


def test_wegstein_needs_fewer_passes_than_direct_substitution():
    passes = {}
    for method, q_min in (("direct", -5.0), ("wegstein", -5.0), ("wegstein", -20.0)):
        fs, _, s, sp = purge_loop(0.1)
        sp.connect_outlet("purge", s["purge"])
        report = fs.run(method=method, q_min=q_min, max_iterations=500)
        assert report["converged"]
        assert s["purge"].mass_flow().value == pytest.approx(1.0, rel=1e-5)
        passes[(method, q_min)] = report["loops"][0]["iterations"]
    # Direct substitution shrinks the error by the loop gain 0.9 per pass.
    assert passes[("direct", -5.0)] > 100
    assert passes[("wegstein", -5.0)] < passes[("direct", -5.0)] / 4
    # The loop is linear with slope 0.9, so q = 0.9 / (0.9 - 1) = -9 solves it in
    # one secant step once -9 is inside the bounds.
    assert passes[("wegstein", -20.0)] <= 4


def test_wegstein_step_is_perrys_formula():
    # Perry's 8th ed. p. 3-44: x_{k+1} = q x_k + (1 - q) F(x_k), q = s / (s - 1).
    x_prev, g_prev = {"a": 1.0}, {"a": 2.0}
    x, g = {"a": 2.0}, {"a": 2.5}            # s = 0.5, q = -1
    assert wegstein(x, g, x_prev, g_prev, -5.0, 0.0)["a"] == pytest.approx(-1 * 2.0 + 2 * 2.5)
    assert wegstein(x, g, None, None, -5.0, 0.0)["a"] == 2.5          # first step: direct
    x, g = {"a": 2.0}, {"a": 1.9}            # s = -0.1: q = 0.0909 is above q_max, clipped to 0
    assert wegstein(x, g, x_prev, g_prev, -5.0, 0.0)["a"] == pytest.approx(1.9)
    assert wegstein(x, g, x_prev, g_prev, -5.0, 1.0)["a"] == pytest.approx((-0.1 / -1.1) * 2.0 + (1 + 0.1 / -1.1) * 1.9)


def test_a_named_tear_stream_gives_the_same_answer_given_an_estimate():
    fs, _, s, sp = purge_loop(0.2)
    sp.connect_outlet("purge", s["purge"])
    # Tearing the mixer outlet needs an estimate there: the splitter has no other feed.
    est = water_feed(3.0, name="mixed")
    s["mixed"].component, s["mixed"].temperature, s["mixed"].pressure = est.component, est.temperature, est.pressure
    s["mixed"]._mass_flow, s["mixed"].components = est._mass_flow, dict(est.components)
    s["mixed"].molecular_weights = dict(est.molecular_weights)
    report = fs.run(tear_streams=["mixed"], tolerance=1e-9, max_iterations=300)
    assert report["loops"][0]["tear_streams"] == ["mixed"]
    assert report["loops"][0]["history"][0] < float("inf")
    assert s["mixed"].mass_flow().value == pytest.approx(5.0, rel=1e-6)
    assert s["purge"].mass_flow().value == pytest.approx(1.0, rel=1e-6)


def test_an_empty_tear_stream_that_a_unit_needs_is_refused():
    fs, _, s, sp = purge_loop(0.2)
    sp.connect_outlet("purge", s["purge"])
    with pytest.raises(ValueError, match="Give each tear stream an estimate"):
        fs.run(tear_streams=["mixed"])


def test_a_tear_stream_outside_every_loop_is_refused():
    fs, _, s, sp = purge_loop(0.2)
    sp.connect_outlet("purge", s["purge"])
    with pytest.raises(ValueError, match="do not break every loop"):
        fs.run(tear_streams=["purge"])


def test_a_loop_that_runs_out_of_passes_warns_and_reports_it():
    fs, _, s, sp = purge_loop(0.1)
    sp.connect_outlet("purge", s["purge"])
    with pytest.warns(UserWarning, match="did not converge in 3 passes"):
        report = fs.run(method="direct", max_iterations=3)
    assert report["converged"] is False
    assert report["loops"][0]["iterations"] == 3


def test_an_unknown_method_is_refused():
    fs, _, s, sp = purge_loop(0.1)
    sp.connect_outlet("purge", s["purge"])
    with pytest.raises(ValueError, match="method must be"):
        fs.run(method="newton")


def test_a_flowsheet_without_a_loop_reports_no_loops():
    feed = water_feed()
    a, b = MaterialStream("a"), MaterialStream("b")
    sp = Splitter("S", [0.5, 0.5])
    fs = Flowsheet("plain")
    fs.connect(feed, sp, "in")
    sp.connect_outlet("out1", a)
    sp.connect_outlet("out2", b)
    assert fs.run() == {"converged": True, "loops": []}
    assert a.mass_flow().value == pytest.approx(0.5)


def test_two_loops_in_series_are_solved_in_order():
    # Loop 1's purge feeds loop 2; each purges 50 %, so both purges carry the feed.
    fs1, feed, s1, sp1 = purge_loop(0.5, tag="1")
    fs = Flowsheet("two loops")
    m2, sp2 = Mixer("M2"), Splitter("S2", {"purge": 0.5, "recycle": 0.5})
    mixed2, recycle2, purge2 = MaterialStream("mixed2"), MaterialStream("recycle2"), MaterialStream("purge2")
    # Register loop 2 first so the run order has to come from the connections.
    fs.connect(mixed2, m2, "out", sp2, "in")
    fs.connect(recycle2, sp2, "recycle", m2, "in2")
    fs.connect(feed, fs1.equipment[0], "in1")
    fs.connect(s1["mixed"], fs1.equipment[0], "out", fs1.equipment[1], "in")
    fs.connect(s1["recycle"], fs1.equipment[1], "recycle", fs1.equipment[0], "in2")
    fs.connect(s1["purge"], fs1.equipment[1], "purge", m2, "in1")
    sp2.connect_outlet("purge", purge2)
    report = fs.run(tolerance=1e-10, max_iterations=300)
    assert report["converged"]
    assert [loop["units"] for loop in report["loops"]] == [["M1", "S1"], ["M2", "S2"]]
    assert s1["purge"].mass_flow().value == pytest.approx(1.0, rel=1e-7)
    assert purge2.mass_flow().value == pytest.approx(1.0, rel=1e-7)
    assert mixed2.mass_flow().value == pytest.approx(2.0, rel=1e-7)


def test_a_flash_drum_with_liquid_recycle_closes_every_balance():
    # Feed -> Mixer -> FlashDrum (95 C) -> liquid -> Splitter: half recycled, half product.
    t = Temperature(25, "C")
    feed = MaterialStream("feed", component=Mixture({Benzene: 0.5, Toluene: 0.5}, temperature=t, pressure=ATM,
                                                    phase="liquid"),
                          temperature=t, pressure=ATM, molar_flow=MolarFlowRate(100, "mol/s"), phase="liquid")
    mixed, vapor, liquid = MaterialStream("mixed"), MaterialStream("vapor"), MaterialStream("liquid")
    product, recycle = MaterialStream("product"), MaterialStream("recycle")
    m = Mixer("M")
    drum = FlashDrum("D", temperature=Temperature(95, "C"))
    sp = Splitter("S", {"product": 0.5, "recycle": 0.5})
    fs = Flowsheet("flash recycle")
    fs.connect(feed, m, "in1")
    fs.connect(mixed, m, "out", drum, "in")
    fs.connect(liquid, drum, "liquid", sp, "in")
    fs.connect(recycle, sp, "recycle", m, "in2")
    drum.connect_outlet("vapor", vapor)
    sp.connect_outlet("product", product)
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        report = fs.run(tolerance=1e-10, max_iterations=200)
    assert report["converged"]
    assert report["loops"][0]["tear_streams"] == ["recycle"]

    def flows(stream):
        n = stream.molar_flow().value
        return {k: v * n for k, v in stream.components.items()}

    out_v, out_p = flows(vapor), flows(product)
    for name in ("Benzene", "Toluene"):
        assert out_v[name] + out_p[name] == pytest.approx(50.0, rel=1e-7)
    # The drum's liquid is the recycle's composition, and the recycle equals the product.
    assert recycle.components == pytest.approx(product.components, rel=1e-9)
    assert recycle.mass_flow().value == pytest.approx(product.mass_flow().value, rel=1e-9)
    # The vapour is richer in benzene than the feed, the product poorer.
    assert vapor.components["Benzene"] > 0.5 > product.components["Benzene"]


def test_the_recycle_loop_vaporises_what_one_flash_of_the_feed_would():
    # Vapour and product leave at the drum's equilibrium compositions, so at
    # steady state together they are one flash of the fresh feed at 95 C.
    def run(with_recycle):
        t = Temperature(25, "C")
        feed = MaterialStream("feed", component=Mixture({Benzene: 0.5, Toluene: 0.5}, temperature=t,
                                                        pressure=ATM, phase="liquid"),
                              temperature=t, pressure=ATM, molar_flow=MolarFlowRate(100, "mol/s"), phase="liquid")
        vapor, liquid = MaterialStream("vapor"), MaterialStream("liquid")
        drum = FlashDrum("D", temperature=Temperature(95, "C"))
        fs = Flowsheet("f")
        if with_recycle:
            mixed, product, recycle = MaterialStream("mixed"), MaterialStream("product"), MaterialStream("recycle")
            m, sp = Mixer("M"), Splitter("S", {"product": 0.5, "recycle": 0.5})
            fs.connect(feed, m, "in1")
            fs.connect(mixed, m, "out", drum, "in")
            fs.connect(liquid, drum, "liquid", sp, "in")
            fs.connect(recycle, sp, "recycle", m, "in2")
            sp.connect_outlet("product", product)
        else:
            fs.connect(feed, drum, "in")
            drum.connect_outlet("liquid", liquid)
        drum.connect_outlet("vapor", vapor)
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            fs.run(tolerance=1e-10, max_iterations=200)
        return vapor

    looped, single = run(True), run(False)
    assert looped.molar_flow().value == pytest.approx(single.molar_flow().value, rel=1e-8)
    assert looped.components == pytest.approx(single.components, rel=1e-8)
