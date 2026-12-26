"""The shell-and-tube fouling lookup gets the stream temperature in deg C.

`get_fouling_factor(fluid_key, velocity, temperature)` documents its
temperature in deg C and, for the temperature-sensitive services ("oil",
"crude", "reboiler"), multiplies the base fouling factor by 1.25 above 150 C
and by 0.95 below 50 C.

The shell-and-tube overall-U calculation passed
`self._safe_float(stream.temperature.to("C"), ...)`. `.to("C")` returns an
object whose `.value` is still kelvin (the number in deg C is its
`.original_value`) and `_safe_float` reads `.value`, so the lookup received
kelvin. Every stream is above 150 K, so an oil at 120 C or at 45 C was treated
as "above 150 C" and its fouling factor came out 25% (or 32%) too high.

The built-in `Oil` component uses the "oil" fouling key, so this is reached by
any shell-and-tube design with `Oil` that calculates its own U.
"""

import contextlib
import io
import warnings

import pytest

import processpi.equipment.heatexchangers.shell_and_tube as shell_and_tube
from processpi.components import Oil, Water
from processpi.equipment.heatexchangers import HeatExchangerEngine
from processpi.equipment.heatexchangers.standards import get_fouling_factor
from processpi.streams import MaterialStream
from processpi.units import MassFlowRate, SpecificHeat, Temperature

OIL_BASE = 0.00030      # FOULING_FACTOR_DATABASE["oil"]["base"], m2.K/W
WATER_BASE = 0.00018    # FOULING_FACTOR_DATABASE["treated_water"]["base"], m2.K/W


def _design(oil_in_c, oil_out_c, monkeypatch):
    """Oil cooled by water at 20 C; returns the result data and the fouling lookups made."""
    calls = []
    real = shell_and_tube.get_fouling_factor

    def spy(**kwargs):
        result = real(**kwargs)
        calls.append({**kwargs, "result": result})
        return result

    monkeypatch.setattr(shell_and_tube, "get_fouling_factor", spy)

    hot_in = MaterialStream("oil_in", component=Oil(), temperature=Temperature(oil_in_c, "C"),
                            mass_flow=MassFlowRate(2, "kg/s"),
                            specific_heat=SpecificHeat(2000, "J/kgK"))
    hot_out = MaterialStream("oil_out", component=Oil(), temperature=Temperature(oil_out_c, "C"))
    cold_in = MaterialStream("water_in", component=Water(), temperature=Temperature(20, "C"),
                             mass_flow=MassFlowRate(3, "kg/s"),
                             specific_heat=SpecificHeat(4180, "J/kgK"))
    engine = HeatExchangerEngine(method="kern")
    engine.fit(hot_in=hot_in, hot_out=hot_out, cold_in=cold_in,
               hx_type="shell_and_tube", mode="design")
    with warnings.catch_warnings(), contextlib.redirect_stdout(io.StringIO()):
        warnings.simplefilter("ignore")
        data = engine.run().data
    # The U calculation runs once per design iteration: keep the last lookup per service.
    last = {call["fluid_key"]: call for call in calls}
    return data, last


def _dirty_u_by_hand(data, rf_shell, rf_tube):
    """1/U_dirty = 1/U_clean + Rf_shell + Rf_tube do/di (referred to the tube outside area)."""
    u_clean = data["U_clean"].value
    ratio = data["tube_od"].value / data["tube_id"].value
    return 1.0 / (1.0 / u_clean + rf_shell + rf_tube * ratio)


# ---------------------------------------------------------------------------
# The lookup itself (unchanged): what each temperature should give
# ---------------------------------------------------------------------------

@pytest.mark.parametrize(
    "temperature_c, factor",
    [(45.0, 0.95), (50.0, 1.0), (120.0, 1.0), (150.0, 1.0), (160.0, 1.25)],
)
def test_oil_fouling_factor_by_temperature_in_celsius(temperature_c, factor):
    assert get_fouling_factor(fluid_key="oil", temperature=temperature_c) == pytest.approx(OIL_BASE * factor)


# ---------------------------------------------------------------------------
# What the shell-and-tube engine passes
# ---------------------------------------------------------------------------

def test_engine_passes_the_stream_temperatures_in_celsius(monkeypatch):
    _, last = _design(120, 80, monkeypatch)
    # The oil enters at 120 C and the water at 20 C; kelvin would be 393.15 and 293.15.
    assert last["oil"]["temperature"] == pytest.approx(120.0)
    assert last["treated_water"]["temperature"] == pytest.approx(20.0)


def test_oil_at_120_c_gets_no_temperature_correction(monkeypatch):
    data, last = _design(120, 80, monkeypatch)
    # 50 C <= 120 C <= 150 C: the base value. It was 0.000375 (x 1.25).
    assert last["oil"]["result"] == pytest.approx(OIL_BASE)
    assert last["treated_water"]["result"] == pytest.approx(WATER_BASE)

    # Oil is on the shell side and water in the tubes (19 mm OD, 16 mm ID):
    #   1/U = 1/U_clean + 0.00030 + 0.00018 * 19/16
    #       = 1/267.497 + 0.00030 + 0.00021375 = 0.0042521  ->  U = 235.18 W/m2.K
    # With the old 0.000375 it was 1/0.0043271 = 231.10 W/m2.K.
    # (Before the wall temperature of the pass itself was used for the
    # Sieder-Tate term, U_clean was 267.53 and these were 235.20 and 231.12.)
    assert data["shell_side_fluid"] == "Generic Oil"
    assert data["tube_od"].value / data["tube_id"].value == pytest.approx(19 / 16)
    assert data["U_calculated"].value == pytest.approx(_dirty_u_by_hand(data, OIL_BASE, WATER_BASE), rel=1e-6)
    assert data["U_calculated"].value == pytest.approx(235.18, abs=0.01)
    assert data["U_calculated"].value != pytest.approx(
        _dirty_u_by_hand(data, OIL_BASE * 1.25, WATER_BASE), rel=1e-3
    )


def test_cool_oil_gets_the_low_temperature_factor(monkeypatch):
    data, last = _design(45, 35, monkeypatch)
    # 45 C < 50 C: x 0.95 = 0.000285. It was 0.000375 (x 1.25, read as 318 "C").
    assert last["oil"]["temperature"] == pytest.approx(45.0)
    assert last["oil"]["result"] == pytest.approx(OIL_BASE * 0.95)
    assert data["U_calculated"].value == pytest.approx(
        _dirty_u_by_hand(data, OIL_BASE * 0.95, WATER_BASE), rel=1e-6
    )


def test_oil_above_150_c_still_gets_the_high_temperature_factor(monkeypatch):
    """Unchanged: 160 C is above 150 C in either unit."""
    data, last = _design(160, 155, monkeypatch)
    assert last["oil"]["temperature"] == pytest.approx(160.0)
    assert last["oil"]["result"] == pytest.approx(OIL_BASE * 1.25)
    assert data["U_calculated"].value == pytest.approx(
        _dirty_u_by_hand(data, OIL_BASE * 1.25, WATER_BASE), rel=1e-6
    )
