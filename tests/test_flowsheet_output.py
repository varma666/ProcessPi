"""Flowsheet output: quiet by default, verbose lines, the stream table."""

import warnings

import pytest

from processpi.components import Water
from processpi.equipment import Mixer, Splitter
from processpi.integration.flowsheet import Flowsheet
from processpi.streams import MaterialStream
from processpi.units import MassFlowRate, MolarFlowRate, Pressure, Temperature


def purge_flowsheet(verbose=False):
    feed = MaterialStream("feed", component=Water(), temperature=Temperature(25, "C"),
                          pressure=Pressure(2, "bar"), mass_flow=MassFlowRate(1, "kg/s"))
    mixed, recycle, purge = MaterialStream("mixed"), MaterialStream("recycle"), MaterialStream("purge")
    m, sp = Mixer("M"), Splitter("S", {"purge": 0.5, "recycle": 0.5})
    fs = Flowsheet("purge", verbose=verbose)
    fs.connect(feed, m, "in1")
    fs.connect(mixed, m, "out", sp, "in")
    fs.connect(recycle, sp, "recycle", m, "in2")
    sp.connect_outlet("purge", purge)       # leaves the flowsheet: not registered
    return fs


def split_flowsheet(verbose=False):
    feed = MaterialStream("feed", component=Water(), temperature=Temperature(25, "C"),
                          pressure=Pressure(2, "bar"), mass_flow=MassFlowRate(1, "kg/s"))
    sp = Splitter("S", [0.5, 0.5])
    fs = Flowsheet("split", verbose=verbose)
    fs.connect(feed, sp, "in")
    sp.connect_outlet("out1", MaterialStream("a"))
    sp.connect_outlet("out2", MaterialStream("b"))
    return fs


def test_a_flowsheet_runs_quietly_by_default(capsys):
    split_flowsheet().run()
    purge_flowsheet().run()
    split_flowsheet().solve_sequential()
    assert capsys.readouterr().out == ""


def test_verbose_prints_each_unit_and_each_loop(capsys):
    split_flowsheet(verbose=True).run()
    out = capsys.readouterr().out
    assert out == "Running S (Splitter)\n"

    purge_flowsheet(verbose=True).run(tolerance=1e-9)
    lines = capsys.readouterr().out.splitlines()
    assert lines[:2] == ["Running M (Mixer)", "Running S (Splitter)"]
    assert lines[2].startswith("Loop M, S: converged in ")
    assert "(tear: recycle," in lines[2]
    assert len(lines) == 3          # each unit is announced once, not once per pass


def test_the_stream_table_lists_every_stream_with_its_ends():
    fs = purge_flowsheet()
    fs.run(tolerance=1e-9)
    rows = {r["stream"]: r for r in fs.stream_table()}
    assert list(rows) == ["feed", "mixed", "recycle", "purge"]
    assert (rows["feed"]["from"], rows["feed"]["to"]) == (None, "M:in1")
    assert (rows["mixed"]["from"], rows["mixed"]["to"]) == ("M:out", "S:in")
    assert (rows["recycle"]["from"], rows["recycle"]["to"]) == ("S:recycle", "M:in2")
    assert (rows["purge"]["from"], rows["purge"]["to"]) == ("S:purge", None)
    assert rows["mixed"]["mass_flow"].value == pytest.approx(2.0, rel=1e-6)
    assert rows["purge"]["mass_flow"].value == pytest.approx(1.0, rel=1e-6)
    assert rows["purge"]["molar_flow"].value == pytest.approx(1000 / Water.molecular_weight, rel=1e-6)
    assert rows["purge"]["temperature"].value == pytest.approx(298.15)
    assert rows["purge"]["composition"] == {"Water": 1.0}
    assert rows["purge"]["phase"] == "liquid"


def test_the_table_gives_a_mass_flow_for_a_molar_flow_stream():
    feed = MaterialStream("feed", component=Water(), temperature=Temperature(25, "C"),
                          pressure=Pressure(2, "bar"), molar_flow=MolarFlowRate(100, "mol/s"))
    fs = Flowsheet("molar")
    fs.connect(feed, Splitter("S", [0.5, 0.5]), "in")
    (row,) = fs.stream_table()
    assert row["mass_flow"].value == pytest.approx(0.1 * Water.molecular_weight, rel=1e-12)


def test_the_printed_table_uses_c_bar_kg_s_and_mol_s(capsys):
    fs = purge_flowsheet()
    fs.run(tolerance=1e-9)
    capsys.readouterr()
    fs.print_stream_table()
    lines = capsys.readouterr().out.splitlines()
    assert lines[0] == "Flowsheet: purge"
    assert lines[1].split()[:4] == ["Stream", "From", "To", "Phase"]
    purge = next(line for line in lines if line.startswith("purge"))
    fields = purge.split()
    assert fields[:4] == ["purge", "S:purge", "-", "liquid"]
    assert float(fields[4]) == pytest.approx(25.0)        # C, not K
    assert float(fields[5]) == pytest.approx(2.0)         # bar, not Pa
    assert float(fields[6]) == pytest.approx(1.0, rel=1e-4)
    assert purge.endswith("Water 1.0000")


def test_stream_table_columns_stay_apart_for_long_names_and_missing_values(capsys):
    # A long "unit:port" widened past its column, and a missing value ("-")
    # was printed unpadded: "T-101:reboiler_drawE-102:cold_in", "1.0132-".
    # Printed before run(), so the streams have no flow yet.
    feed = MaterialStream("a feed stream with a long name", component=Water(), temperature=Temperature(25, "C"),
                          pressure=Pressure(2, "bar"))
    sp = Splitter("S-101", {"to_the_reboiler_draw_port": 0.5, "other": 0.5})
    nxt = Splitter("S-102", [0.5, 0.5])
    fs = Flowsheet("long")
    fs.connect(feed, sp, "in")
    fs.connect(MaterialStream("x"), sp, "to_the_reboiler_draw_port", nxt, "in")
    fs.print_stream_table()
    lines = capsys.readouterr().out.splitlines()
    header = lines[1]
    starts = [header.index(t) for t in ("From", "To ", "Phase")]
    row = next(line for line in lines if line.startswith("x "))
    assert row[starts[0]:].split()[:2] == ["S-101:to_the_reboiler_draw_port", "S-102:in"]
    assert row[starts[1]:].startswith("S-102:in")
    feed_row = next(line for line in lines if line.startswith("a feed stream with a long name"))
    fields = feed_row[starts[0]:].split()
    assert fields[:3] == ["-", "S-101:in", "-"]    # from, to, phase
    assert float(fields[3]) == pytest.approx(25.0)  # T
    assert float(fields[4]) == pytest.approx(2.0)   # P
    assert fields[5:7] == ["-", "-"]                # kg/s and mol/s, each on its own
