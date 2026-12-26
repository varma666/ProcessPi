# tests/test_pipeline_pump_power.py
"""
`Pump.hydraulic_power()`, `Pump.brake_power()`, `Pump.to_dict()` and
`Pump.calculate()` of `processpi.pipelines.pumps`.

All four raised on every pump that has a flow rate: `hydraulic_power()` asked
the unit classes for "kg/m³" and "m³/s", which they do not know (their names
are "kg/m3" and "m3/s"), and `to_dict()` called a `to_dict()` the unit classes
do not have.

Source of the formulas: Perry's Chemical Engineers' Handbook, 8th ed.,
Section 10, "Work Performed in Pumping", p. 10-26:

    Eq. (10-51)  kW = H Q rho / 3.670e5   H in m of liquid, Q in m3/h, rho in kg/m3
    Eq. (10-52)  kW = H Q / 3.599e6       H in Pa, Q in m3/h
    Eq. (10-53)  hp = H Q s / 3.960e3     H in ft of liquid, Q in U.S. gal/min, s specific gravity
    Eq. (10-55)  pump efficiency = power output / power input

3.670e5 is 3.6e6 / 9.80665 rounded, so Eq. (10-51) is P = rho g Q H, the
formula in the docstring of `hydraulic_power()`.
"""

import warnings

import pytest

from processpi.pipelines.pumps import Pump
from processpi.units import Density, Length, Power, Pressure, VolumetricFlowRate


def _water_pump(**kwargs):
    """50 m3/h of water (the default 1000 kg/m3) against 30 m."""
    return Pump(
        "P-101",
        "centrifugal_single_stage",
        flow_rate=VolumetricFlowRate(50, "m3/h"),
        head=Length(30, "m"),
        **kwargs,
    )


def test_hydraulic_power_is_rho_g_q_h():
    power = _water_pump().hydraulic_power()

    assert isinstance(power, Power)
    # Hand calculation with the g of the module, 9.81 m/s2:
    # 1000 kg/m3 * 9.81 m/s2 * (50 / 3600) m3/s * 30 m = 4087.5 W
    assert power.value == pytest.approx(1000 * 9.81 * (50 / 3600) * 30, rel=1e-12)
    assert power.value == pytest.approx(4087.5, rel=1e-12)
    # Perry Eq. (10-51): 30 * 50 * 1000 / 3.670e5 = 4.0872 kW. The 0.03 %
    # between the two is g = 9.81 against 9.80665.
    assert power.to("kW").original_value == pytest.approx(30 * 50 * 1000 / 3.670e5, rel=1e-3)


def test_brake_power_is_hydraulic_power_over_efficiency():
    pump = _water_pump(efficiency=0.65)

    # Perry Eq. (10-55): power input = power output / efficiency
    # 4087.5 W / 0.65 = 6288.46 W
    assert pump.brake_power().value == pytest.approx(4087.5 / 0.65, rel=1e-12)
    assert pump.brake_power().value == pytest.approx(6288.46, abs=0.01)


def test_brake_power_uses_the_efficiency_of_the_pump_type_by_default():
    # PUMP_EFFICIENCIES["centrifugal_single_stage"] is 0.70.
    pump = _water_pump()

    assert pump.efficiency == 0.70
    assert pump.brake_power().value == pytest.approx(4087.5 / 0.70, rel=1e-12)


def test_power_of_a_pump_given_by_its_pressures_is_flow_times_pressure_rise():
    pump = Pump(
        "P-102",
        "centrifugal_single_stage",
        flow_rate=VolumetricFlowRate(50, "m3/h"),
        inlet_pressure=Pressure(1, "bar"),
        outlet_pressure=Pressure(4, "bar"),
    )

    # The head is dP / (rho g), so rho g Q H is Q dP whatever the density:
    # (50 / 3600) m3/s * 3.0e5 Pa = 4166.67 W
    assert pump.hydraulic_power().value == pytest.approx((50 / 3600) * 3.0e5, rel=1e-12)
    # Perry Eq. (10-52): 3.0e5 * 50 / 3.599e6 = 4.1678 kW (3.599e6 is the
    # handbook's rounding of 3.6e6).
    assert pump.hydraulic_power().to("kW").original_value == pytest.approx(
        3.0e5 * 50 / 3.599e6, rel=1e-3
    )


def test_power_in_us_customary_units_matches_perry():
    pump = Pump(
        "P-103",
        "centrifugal_single_stage",
        flow_rate=VolumetricFlowRate(220, "gal/min"),
        head=Length(100, "ft"),
        density=Density(62.4, "lb/ft3"),
        efficiency=0.7,
    )

    # Perry Eq. (10-53) with s = 1: 100 ft * 220 gal/min / 3960 = 5.556 hp.
    # 62.4 lb/ft3 is s = 1.0005 against water at 60 F (62.37 lb/ft3), and g
    # is 9.81 here, so the two agree to 0.2 %, not to the last digit.
    assert pump.hydraulic_power().to("hp").original_value == pytest.approx(
        100 * 220 / 3960, rel=2e-3
    )
    assert pump.brake_power().to("hp").original_value == pytest.approx(
        100 * 220 / 3960 / 0.7, rel=2e-3
    )


def test_to_dict_and_calculate_report_the_pump():
    pump = _water_pump()
    data = pump.to_dict()

    assert data["name"] == "P-101"
    assert data["type"] == "centrifugal_single_stage"
    # Each quantity in the unit it was given in.
    assert data["head"] == {"value": 30, "units": "m"}
    assert data["flow_rate"] == {"value": 50, "units": "m3/h"}
    assert data["density"] == {"value": 1000, "units": "kg/m3"}
    assert data["efficiency"] == 0.70
    assert data["hydraulic_power"]["units"] == "W"
    assert data["hydraulic_power"]["value"] == pytest.approx(4087.5, rel=1e-12)
    assert data["brake_power"]["units"] == "W"
    assert data["brake_power"]["value"] == pytest.approx(4087.5 / 0.70, rel=1e-12)
    assert data["inlet_pressure"] is None
    assert data["outlet_pressure"] is None

    assert pump.calculate() == data


def test_to_dict_of_a_pump_given_by_its_pressures():
    pump = Pump(
        "P-102",
        "centrifugal_single_stage",
        flow_rate=VolumetricFlowRate(50, "m3/h"),
        inlet_pressure=Pressure(1, "bar"),
        outlet_pressure=Pressure(4, "bar"),
    )
    data = pump.to_dict()

    assert data["inlet_pressure"] == {"value": 1, "units": "bar"}
    assert data["outlet_pressure"] == {"value": 4, "units": "bar"}
    # 3.0e5 Pa / (1000 kg/m3 * 9.81 m/s2) = 30.581 m
    assert data["head"]["units"] == "m"
    assert data["head"]["value"] == pytest.approx(3.0e5 / (1000 * 9.81), rel=1e-12)


def test_a_pump_without_a_flow_rate_has_no_power_and_still_reports():
    # The pump of docs/examples/pipelines/complex_network.md.
    pump = Pump("Pump1", pump_type="Centrifugal", head=20)

    assert pump.hydraulic_power() is None
    assert pump.brake_power() is None
    data = pump.to_dict()
    assert data["head"] == 20
    assert data["flow_rate"] is None
    assert data["hydraulic_power"] is None
    assert data["brake_power"] is None


def test_a_plain_number_head_is_read_in_metres_with_a_warning():
    pump = Pump(
        "Pump1", pump_type="Centrifugal", head=20, flow_rate=VolumetricFlowRate(36, "m3/h")
    )

    with pytest.warns(UserWarning, match="head was given as a plain number and is read in m"):
        power = pump.hydraulic_power()
    # 1000 kg/m3 * 9.81 m/s2 * (36 / 3600) m3/s * 20 m = 1962 W
    assert power.value == pytest.approx(1962.0, rel=1e-12)


def test_unit_objects_give_no_warning():
    pump = _water_pump()

    with warnings.catch_warnings():
        warnings.simplefilter("error")
        pump.hydraulic_power()
        pump.brake_power()
        pump.to_dict()
