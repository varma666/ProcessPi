# tests/test_pipeline_network_describe.py
"""
`PipelineNetwork.describe()` on networks built as blocks.

A network can be built two ways (see the class docstring): as a graph, with
`add_node` and `add_edge`, or as series and parallel blocks, with `series()`,
`parallel()`, `add()`, `add_series()` and `add_parallel()`. A pipe or a pump
in a block has no nodes. `describe()` read `start_node.name` of every pipe
and pump, so on any block network it raised

    AttributeError: 'NoneType' object has no attribute 'name'

The description of a graph network must stay as it was, character for
character.
"""

from processpi.pipelines.equipment import Equipment
from processpi.pipelines.fittings import Fitting
from processpi.pipelines.network import PipelineNetwork
from processpi.pipelines.pipes import Pipe
from processpi.pipelines.pumps import Pump
from processpi.pipelines.vessel import Vessel
from processpi.units import Diameter, Length


def _pipe(name, nps, length_m):
    return Pipe(name, nominal_diameter=Diameter(nps, "in"), length=Length(length_m, "m"))


def _pump(name):
    return Pump(name, pump_type="centrifugal", head=Length(20, "m"))


def test_describe_a_series_block():
    net = PipelineNetwork.series("S", _pipe("a", 4, 10), _pump("PU"), _pipe("b", 3, 25))

    # NPS 4 STD bore 102.26 mm, NPS 3 STD bore 77.92 mm (the library's pipe table).
    assert net.describe() == (
        "Network: S (connection: series)\n"
        "  Elements:\n"
        "    Pipe: nominal 4 in, ID 102.26 mm, L=10 m\n"
        "    Pump: centrifugal\n"
        "    Pipe: nominal 3 in, ID 77.92 mm, L=25 m\n"
    )


def test_describe_a_parallel_block():
    net = PipelineNetwork.parallel("P", _pipe("a", 4, 10), _pipe("b", 3, 10))

    assert net.describe() == (
        "Network: P (connection: parallel)\n"
        "  Elements:\n"
        "    Pipe: nominal 4 in, ID 102.26 mm, L=10 m\n"
        "    Pipe: nominal 3 in, ID 77.92 mm, L=10 m\n"
    )


def test_describe_blocks_built_with_add_series_and_add_parallel():
    net = PipelineNetwork("Main")
    net.add(_pipe("a", 4, 10))
    net.add_series(_pump("PU"))
    net.add_parallel(_pipe("b", 3, 10), _pipe("c", 2, 10))

    text = net.describe()
    assert "Network: Main (connection: series)\n" in text
    assert "    Pipe: nominal 4 in, ID 102.26 mm, L=10 m\n" in text
    assert "    Pump: centrifugal\n" in text
    # The parallel group is a child block, described one level in.
    assert "  Network: Main-parallel-3 (connection: parallel)\n" in text
    assert "      Pipe: nominal 3 in, ID 77.92 mm, L=10 m\n" in text
    assert "      Pipe: nominal 2 in, ID 52.48 mm, L=10 m\n" in text


def test_describe_the_block_network_of_the_schematic_example():
    """The network of the "ASCII Schematic Example" in the network user guide."""
    net = PipelineNetwork.series(
        "MainNet",
        _pipe("Pipe-1", 4, 10),
        _pump("Pump-A"),
        PipelineNetwork.parallel("SubNet", _pipe("Pipe-2", 3, 10), _pipe("Pipe-3", 2, 10)),
        Equipment("HX", pressure_drop=0.5),
        Vessel("V"),
        Fitting("standard_elbow_90_deg", diameter=Diameter(4, "in")),
        Pipe("sized", length=Length(5, "m")),
    )

    assert net.describe() == (
        "Network: MainNet (connection: series)\n"
        "  Elements:\n"
        "    Pipe: nominal 4 in, ID 102.26 mm, L=10 m\n"
        "    Pump: centrifugal\n"
        "  Network: SubNet (connection: parallel)\n"
        "    Elements:\n"
        "      Pipe: nominal 3 in, ID 77.92 mm, L=10 m\n"
        "      Pipe: nominal 2 in, ID 52.48 mm, L=10 m\n"
        "    Equipment: HX, In: , Out: \n"
        "    Vessel: V, In: , Out: \n"
        "    Fitting: standard_elbow_90_deg at unknown\n"
        "    Pipe: diameter to be sized, L=5 m\n"
    )
    # schematic() already worked on blocks; describe() now agrees with it.
    assert "Pipe-1" in net.schematic()


def test_describe_a_graph_network_is_unchanged():
    """Pipes and pumps on edges keep their ", from A → B", as on master."""
    net = PipelineNetwork("G")
    net.add_node("A")
    net.add_node("B", elevation=5)
    net.add_node("C")
    net.add_edge(_pipe("ab", 4, 10), "A", "B")
    net.add_edge(_pump("PU"), "B", "C")

    # The text master 246aae8 prints for this network.
    assert net.describe() == (
        "Network: G (connection: series)\n"
        "  Nodes:\n"
        "    Node(name='A', elevation=0.0 m)\n"
        "    Node(name='B', elevation=5 m)\n"
        "    Node(name='C', elevation=0.0 m)\n"
        "  Elements:\n"
        "    Pipe: nominal 4 in, ID 102.26 mm, L=10 m, from A → B\n"
        "    Pump: centrifugal, from B → C\n"
    )


def test_describe_a_graph_network_holding_a_block():
    """Edges in the parent, a block of pipes without nodes as a child."""
    net = PipelineNetwork("Mixed")
    net.add_node("A")
    net.add_node("B")
    net.add_edge(_pipe("ab", 4, 10), "A", "B")
    net.add_subnetwork(PipelineNetwork.series("Tail", _pipe("t", 3, 10)))

    text = net.describe()
    assert "    Pipe: nominal 4 in, ID 102.26 mm, L=10 m, from A → B\n" in text
    assert "  Network: Tail (connection: series)\n" in text
    assert "      Pipe: nominal 3 in, ID 77.92 mm, L=10 m\n" in text
