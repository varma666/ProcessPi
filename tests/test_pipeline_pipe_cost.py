# tests/test_pipeline_pipe_cost.py
"""
`PipeCostModel.get_pipe_cost()` and `calculate_network_cost()` of
`processpi.pipelines.piping_costs`.

The cost table is keyed by the nominal pipe size in inches. The lookup cut
the size to a whole number with int(). `calculate_network_cost()` takes the
size from `pipe.nominal_diameter.to("in").original_value`, which is not
always exact:

    NPS 6  -> 5.999999999999999  -> int() -> 5   (no 5 in price: cost 0.0)
    NPS 12 -> 11.999999999999998 -> int() -> 11  (no 11 in price: cost 0.0)
    NPS 3  -> 2.9999999999999996 -> int() -> 2   (the 2 in price)
    NPS 2.5 -> 2.5               -> int() -> 2   (the 2 in price)

So two of the six sizes of the default table were never priced in a network,
and two sizes outside it took the price of a smaller pipe.

Prices of `PipeCostModel.default_steel_model()`, USD per metre of carbon
steel pipe: 2 in 50, 4 in 75, 6 in 120, 8 in 180, 10 in 250, 12 in 350.
"""

import pytest

from processpi.pipelines.network import PipelineNetwork
from processpi.pipelines.pipes import Pipe
from processpi.pipelines.piping_costs import PipeCostModel
from processpi.units import Diameter, Length

DEFAULT_PRICES = {2: 50.0, 4: 75.0, 6: 120.0, 8: 180.0, 10: 250.0, 12: 350.0}


def _pipe(name, nps, length_m=100):
    return Pipe(name, nominal_diameter=Diameter(nps, "in"), length=Length(length_m, "m"))


def _network_cost(*pipes):
    model = PipeCostModel.default_steel_model()
    return model.calculate_network_cost(PipelineNetwork.series("N", *pipes))


@pytest.mark.parametrize("nps, price", sorted(DEFAULT_PRICES.items()))
def test_every_size_of_the_default_table_is_priced_in_a_network(nps, price):
    # 100 m of one size: 100 m * price per metre.
    assert _network_cost(_pipe("P", nps)) == pytest.approx(100 * price, rel=1e-12)


def test_network_cost_is_the_sum_over_its_pipes():
    # 100 m each of 4 in, 6 in and 12 in:
    # 100 * 75 + 100 * 120 + 100 * 350 = 54 500
    # (was 7 500: the 6 in and the 12 in pipe cost nothing).
    cost = _network_cost(_pipe("A", 4), _pipe("B", 6), _pipe("C", 12))

    assert cost == pytest.approx(54500.0, rel=1e-12)


def test_network_cost_counts_pipes_in_nested_blocks_and_lengths_in_any_unit():
    # 50 m of 6 in in series with two parallel 12 in pipes of 328.084 ft
    # (100 m) each: 50 * 120 + 2 * 100 * 350 = 76 000
    def twelve(name):
        return Pipe(name, nominal_diameter=Diameter(12, "in"), length=Length(328.084, "ft"))

    net = PipelineNetwork.series(
        "N", _pipe("A", 6, 50), PipelineNetwork.parallel("P", twelve("B"), twelve("C"))
    )

    cost = PipeCostModel.default_steel_model().calculate_network_cost(net)
    assert cost == pytest.approx(76000.0, rel=1e-6)


def test_a_dn_size_is_priced_as_its_nps():
    # DN 150 is NPS 6 in the library's pipe table: 100 m * 120 = 12 000.
    pipe = Pipe("P", nominal_diameter=Diameter(150, "mm"), length=Length(100, "m"))

    assert _network_cost(pipe) == pytest.approx(12000.0, rel=1e-12)


@pytest.mark.parametrize("nps", [2.5, 3])
def test_a_size_outside_the_table_does_not_take_the_price_of_a_smaller_pipe(nps):
    # 2.5 in and 3 in are not in the default table. They were priced as 2 in
    # (100 m * 50 = 5 000); like 5 in or 14 in they cost 0.0.
    assert _network_cost(_pipe("P", nps)) == 0.0
    assert _network_cost(_pipe("P", 5)) == 0.0
    assert _network_cost(_pipe("P", 14)) == 0.0


def test_get_pipe_cost_reads_the_size_as_a_number():
    model = PipeCostModel.default_steel_model()

    assert model.get_pipe_cost(6, "CS") == 120.0
    assert model.get_pipe_cost(6.0, "CS") == 120.0
    assert model.get_pipe_cost("6", "CS") == 120.0
    # The value Diameter(6, "in").to("in").original_value returns.
    assert model.get_pipe_cost(5.999999999999999, "CS") == 120.0
    assert model.get_pipe_cost(11.999999999999998, "CS") == 350.0
    # Not in the table, and not the 2 in price.
    assert model.get_pipe_cost(2.5, "CS") == 0.0
    assert model.get_pipe_cost(2.9999999999999996, "CS") == 0.0
    # Unknown material.
    assert model.get_pipe_cost(6, "SS") == 0.0


def test_a_cost_table_with_half_sizes():
    # A user table can hold the half sizes; the key may be a string or a number.
    model = PipeCostModel({"CS": {"1.5": 30.0, 2.5: 60.0, "3": 70.0}})

    assert model.get_pipe_cost(1.5, "CS") == 30.0
    assert model.get_pipe_cost(2.5, "CS") == 60.0
    assert model.get_pipe_cost(3, "CS") == 70.0
    # 10 m of 1.5 in, 10 m of 2.5 in and 10 m of 3 in: 300 + 600 + 700 = 1 600
    net = PipelineNetwork.series(
        "N", _pipe("A", 1.5, 10), _pipe("B", 2.5, 10), _pipe("C", 3, 10)
    )
    assert model.calculate_network_cost(net) == pytest.approx(1600.0, rel=1e-12)
