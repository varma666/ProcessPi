"""UG-99(b) standard hydrostatic test pressure.

UG-99(b): test pressure = 1.3 x MAWP x LSR, where the stress ratio of a
material is its allowable stress S at the test temperature over S at the
design temperature; a ratio below one is not used (46 CFR 54.10-10(b),
which restates UG-99(b)). By default the module uses the design pressure
in place of the MAWP, as before; hydrotest_basis="mawp" is covered in
test_pressure_vessel_mawp.py.

Hand calculations use the SA516-70 row of the module's stress table
(ksi): 100-500 F 20.0, 600 F 19.4, 700 F 18.1, 800 F 12.0.
"""

import pytest

from processpi.equipment import PressureVessel
from processpi.equipment.pressure_vessel import PressureVesselEngine
from processpi.units import Diameter, Length, Pressure, Temperature


def vessel(**overrides):
    values = {
        "design_pressure": Pressure(10, "bar"),
        "design_temperature": Temperature(150, "C"),
        "diameter": Diameter(1.2),
        "length": Length(4),
        "material": "SA516-70",
        "joint_efficiency": 0.85,
    }
    values.update(overrides)
    return PressureVessel(**values)


def hydro_bar(result):
    return result["hydrotest_pressure"].to("bar").original_value


def test_ambient_and_moderate_design_temperature_keep_1_3_times_pressure():
    # 150 C = 302 F -> 400 F column, 20.0 ksi; test at 20 C -> 20.0 ksi.
    result = vessel().design()
    assert result["hydrotest_stress_ratio"] == pytest.approx(1.0)
    assert hydro_bar(result) == pytest.approx(13.0)


def test_hot_vessel_uses_the_stress_ratio():
    # 400 C = 752 F -> 800 F column, 12.0 ksi. Ratio 20.0 / 12.0.
    result = vessel(design_temperature=Temperature(400, "C")).design()
    assert result["hydrotest_stress_ratio"] == pytest.approx(20.0 / 12.0)
    assert hydro_bar(result) == pytest.approx(1.3 * 10 * 20.0 / 12.0)  # 21.667 bar
    assert result["hydrotest_pressure_psi"] == pytest.approx(
        1.3 * 20.0 / 12.0 * 10e5 / 6894.757293168
    )


def test_ratio_at_700_f_column():
    # 330 C = 626 F -> 700 F column, 18.1 ksi.
    result = vessel(design_temperature=Temperature(330, "C")).design()
    assert result["hydrotest_stress_ratio"] == pytest.approx(20.0 / 18.1)
    assert hydro_bar(result) == pytest.approx(13.0 * 20.0 / 18.1)  # 14.365 bar
    assert result["hydrotest_allowable_stress_test"].to("psi").original_value == (
        pytest.approx(20000.0)
    )


def test_hot_test_temperature_lowers_the_ratio():
    # Tested at the design temperature: S test = S design, ratio 1.
    result = vessel(
        design_temperature=Temperature(400, "C"),
        test_temperature=Temperature(400, "C"),
    ).design()
    assert result["hydrotest_stress_ratio"] == pytest.approx(1.0)
    assert hydro_bar(result) == pytest.approx(13.0)


def test_ratio_below_one_is_not_used():
    # Test hotter than design: S test 12.0 / S design 20.0 = 0.6.
    result = vessel(
        design_temperature=Temperature(150, "C"),
        test_temperature=Temperature(400, "C"),
    ).design()
    assert result["hydrotest_stress_ratio"] == pytest.approx(1.0)
    assert hydro_bar(result) == pytest.approx(13.0)


def test_default_test_temperature_is_20_c():
    item = vessel()
    assert item.test_temperature.to("C").original_value == pytest.approx(20.0)
    assert item.design()["hydrotest_test_temperature"].to("C").original_value == (
        pytest.approx(20.0)
    )


def test_test_temperature_must_be_a_temperature():
    with pytest.raises(TypeError, match="test_temperature"):
        vessel(test_temperature=20).design()


def test_is2825_keeps_1_3_times_pressure_and_says_so():
    result = vessel(
        std="IS2825",
        material="IS 2002-1962 Grade I",
        # The IS 2825 grid for this grade starts at 250 C (482 F).
        design_temperature=Temperature(300, "C"),
    ).design()
    assert result["hydrotest_stress_ratio"] is None
    assert hydro_bar(result) == pytest.approx(13.0)
    assert any("IS 2825 test-pressure rule" in w for w in result["warnings"])


def test_summary_and_engine_report_the_ratio():
    engine = PressureVesselEngine().fit(
        design_pressure=Pressure(10, "bar"),
        design_temperature=Temperature(400, "C"),
        test_temperature=Temperature(20, "C"),
        diameter=Diameter(1.2),
        length=Length(4),
        material="SA516-70",
        joint_efficiency=0.85,
    )
    summary = engine.run().summary()
    line = next(l for l in summary.splitlines() if l.startswith("Hydrotest"))
    assert "21.67 bar" in line
    assert "stress ratio 1.667" in line
