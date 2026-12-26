"""
Ethylene: critical pressure and liquid-density C4.

Two constants in processpi/components/ethylene.py had two digits swapped
against Perry's Chemical Engineers' Handbook, 8th ed., Section 2,
compound no. 135:

    Table 2-141, p. 2-139   Pc = 5.041 MPa                  (was 5.41)
    Table 2-32,  p. 2-100   C1..C4 = 2.0961, 0.27657,
                            282.34, 0.29147                 (C4 was 0.29174)

The same rows give Tc = 282.34 K, Vc = 0.131 m3/kmol, Zc = 0.281, and the
density 23.326 mol/dm3 at Tmin = 104.00 K.
"""
import warnings

import pytest

from processpi.components import Ethane, Ethylene, Mixture
from processpi.units import Temperature

R = 8314.462618  # J/(kmol K)


def test_critical_pressure_is_perrys_table_2_141_value():
    assert Ethylene._critical_pressure.to("Pa").value == pytest.approx(5.041e6, rel=1e-9)


def test_critical_pressure_agrees_with_coolprop():
    # Independent source: CoolProp's equation of state for ethylene has
    # pcrit = 5.0417 MPa. The old 5.41 MPa was 7.3 % above it.
    CP = pytest.importorskip("CoolProp.CoolProp")
    pc = Ethylene._critical_pressure.to("Pa").value
    assert pc == pytest.approx(CP.PropsSI("pcrit", "Ethylene"), rel=1e-3)


def test_critical_constants_are_consistent_with_each_other():
    # Zc = Pc Vc / (R Tc) with the Table 2-141 row:
    #   5.041e6 * 0.131 / (8314.462618 * 282.34) = 660371 / 2347506 = 0.2813
    # which is the printed Zc = 0.281. With 5.41 MPa it was 0.3019.
    pc = Ethylene._critical_pressure.to("Pa").value
    tc = Ethylene._critical_temperature.to("K").value
    vc = Ethylene._critical_volume.value
    assert vc == pytest.approx(0.131)
    assert pc * vc / (R * tc) == pytest.approx(0.2813, abs=1e-4)
    assert pc * vc / (R * tc) == pytest.approx(Ethylene._critical_zc, abs=5e-4)


def test_liquid_density_constants_are_perrys_table_2_32_row():
    assert Ethylene._density_constants == pytest.approx([2.0961, 0.27657, 282.34, 0.29147], rel=1e-9)


def test_liquid_density_at_tmin_matches_the_table():
    # Table 2-32 prints 23.326 mol/dm3 at Tmin = 104.00 K:
    #   23.326 kmol/m3 * 28.053 kg/kmol = 654.364 kg/m3.
    # The corrected C4 gives 654.370 (9 ppm high); 0.29174 gave 654.279
    # (130 ppm low), outside the table's five figures.
    liquid = Ethylene(temperature=Temperature(104.00, "K"), phase="liquid")
    assert liquid.density().to("kg/m3").value == pytest.approx(23.326 * 28.053, rel=5e-5)


def test_mixture_pseudo_critical_pressure_uses_the_corrected_value():
    # Kay's rule in Mixture: mole-fraction average of the pure Pc.
    # Ethane is 4.872 MPa (Table 2-141, p. 2-139, cmpd. no. 125):
    #   0.5 * 5.041 + 0.5 * 4.872 = 4.9565 MPa  (was 5.141 MPa).
    assert Ethane._critical_pressure.to("Pa").value == pytest.approx(4.872e6, rel=1e-9)
    mix = Mixture({Ethylene: 0.5, Ethane: 0.5})
    assert mix._critical_pressure.to("Pa").value == pytest.approx(4.9565e6, rel=1e-9)


def test_deprecated_alias_has_the_same_constants():
    from processpi.components import Ethlylene

    assert Ethlylene._critical_pressure.to("Pa").value == pytest.approx(5.041e6, rel=1e-9)
    assert Ethlylene._density_constants[3] == pytest.approx(0.29147, rel=1e-9)
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", DeprecationWarning)
        old = Ethlylene(temperature=Temperature(104.00, "K"), phase="liquid")
    assert old.density().to("kg/m3").value == pytest.approx(23.326 * 28.053, rel=5e-5)
