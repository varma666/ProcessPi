"""Calculation classes that crashed on an input given the documented way.

- PumpPower's validator read `efficiency.value`, so a plain 0.7 raised
  AttributeError although calculate() accepts it.
- ReynoldsNumber read `viscosity.viscosity_type`, so a plain number raised
  AttributeError.
- RadiationExchange, GreybodyRadiation and RadiationWithViewFactor did
  arithmetic on the raw emissivity / view factor, so a `Dimensionless` raised
  TypeError.
- EnthalpyChange returned `EnthalpyChange(dH, "J")`, its own class, and so
  raised TypeError on every call.
- ConductionHeatLoss and EntropyChange compared a raw input with 0 in their
  validators, so a `Length` thickness or a `Temperature` raised TypeError.
- GrashofNumber was not exported from processpi.calculations.heat_transfer.
"""

import math

import pytest

from processpi.calculations.fluids import PumpPower, ReynoldsNumber
from processpi.calculations.heat_transfer import (
    ConductionHeatLoss,
    GreybodyRadiation,
    RadiationExchange,
    RadiationWithViewFactor,
)
from processpi.calculations.thermodynamics import EnthalpyChange, EntropyChange
from processpi.units import (
    Area,
    Density,
    Diameter,
    Dimensionless,
    HeatFlow,
    Length,
    Mass,
    SpecificHeat,
    Temperature,
    Velocity,
    Viscosity,
    VolumetricFlowRate,
)

SIGMA = 5.670374419e-8  # W/m2.K4, the value the calculations use


# ---------------------------------------------------------------------------
# PumpPower and ReynoldsNumber: plain numbers
# ---------------------------------------------------------------------------

def test_pump_power_with_a_plain_efficiency():
    # P_hydraulic = rho g Q H = 1000 * 9.81 * 0.05 * 6 = 2943 W
    # P_shaft     = 2943 / 0.7 = 4204.29 W
    result = PumpPower(flow_rate=VolumetricFlowRate(0.05, "m3/s"), head=Length(6, "m"),
                       density=Density(1000, "kg/m3"), efficiency=0.7).calculate()
    assert result["hydraulic_power_W"] == pytest.approx(2943.0)
    assert result["shaft_power_W"] == pytest.approx(4204.2857, rel=1e-6)
    same = PumpPower(flow_rate=VolumetricFlowRate(0.05, "m3/s"), head=Length(6, "m"),
                     density=Density(1000, "kg/m3"), efficiency=Dimensionless(0.7)).calculate()
    assert same == result


@pytest.mark.parametrize("efficiency", [0, 1.2, -0.5, Dimensionless(0), Dimensionless(1.01)])
def test_pump_power_still_refuses_an_efficiency_outside_0_to_1(efficiency):
    with pytest.raises(ValueError, match="Efficiency must be between 0 and 1"):
        PumpPower(flow_rate=0.05, head=6, density=1000, efficiency=efficiency)


def test_reynolds_number_with_a_plain_viscosity_is_dynamic_pa_s():
    # Re = rho v D / mu = 998 * 2 * 0.1 / 0.001 = 199 600
    plain = ReynoldsNumber(density=998, velocity=2, diameter=0.1, viscosity=0.001).calculate()
    assert plain.value == pytest.approx(199600.0)
    with_units = ReynoldsNumber(density=Density(998), velocity=Velocity(2),
                                diameter=Diameter(0.1, "m"), viscosity=Viscosity(1, "cP")).calculate()
    assert plain.value == pytest.approx(with_units.value)


def test_reynolds_number_with_kinematic_viscosity_is_unchanged():
    # Re = v D / nu = 2 * 0.1 / 1e-6 = 200 000
    re = ReynoldsNumber(density=Density(998), velocity=Velocity(2),
                        diameter=Diameter(0.1, "m"), viscosity=Viscosity(1, "cSt")).calculate()
    assert re.value == pytest.approx(200000.0)


# ---------------------------------------------------------------------------
# Radiation: emissivity and view factor as Dimensionless
# ---------------------------------------------------------------------------

def test_radiation_exchange_with_dimensionless_emissivities():
    # q = sigma (T1^4 - T2^4) / (1/e1 + 1/e2 - 1)
    #   = 5.670374419e-8 * (400^4 - 300^4) / (1.25 + 1.6667 - 1)
    #   = 992.3155 / 1.916667 = 517.73 W/m2
    q = RadiationExchange(T1=400, T2=300, epsilon1=Dimensionless(0.8),
                          epsilon2=Dimensionless(0.6)).calculate()
    assert q.value == pytest.approx(517.73, abs=0.01)
    plain = RadiationExchange(T1=400, T2=300, epsilon1=0.8, epsilon2=0.6).calculate()
    assert q.value == plain.value


def test_greybody_radiation_with_dimensionless_emissivity():
    # q = eps sigma T^4 = 0.8 * 5.670374419e-8 * 400^4 = 1161.29 W/m2
    q = GreybodyRadiation(T=400, epsilon=Dimensionless(0.8)).calculate()
    assert q.value == pytest.approx(0.8 * SIGMA * 400**4)
    assert q.value == pytest.approx(1161.29, abs=0.01)
    # .value used to be impossible to reach; make sure it is a plain number.
    assert isinstance(q.value, float)


def test_radiation_with_dimensionless_view_factor():
    # Q = sigma A1 F12 (T1^4 - T2^4) = 5.670374419e-8 * 2 * 0.5 * 1.75e10 = 992.32 W
    q = RadiationWithViewFactor(A1=Area(2), F12=Dimensionless(0.5), T1=400, T2=300).calculate()
    assert q.value == pytest.approx(992.32, abs=0.01)
    assert isinstance(q.value, float)


# ---------------------------------------------------------------------------
# EnthalpyChange
# ---------------------------------------------------------------------------

def test_enthalpy_change_returns_a_result():
    # dH = m Cp dT = 1 * 4180 * (320 - 300) = 83 600 J
    result = EnthalpyChange(mass=Mass(1), specific_heat=4180,
                            temp_initial=300, temp_final=320).calculate()
    assert result == {"enthalpy_change_J": pytest.approx(83600.0)}


def test_enthalpy_change_with_unit_objects():
    # 2 kg of water, 4.18 kJ/kg.K, 25 C to 45 C: 2 * 4180 * 20 = 167 200 J
    result = EnthalpyChange(mass=Mass(2, "kg"), specific_heat=SpecificHeat(4.18, "kJ/kgK"),
                            temp_initial=Temperature(25, "C"),
                            temp_final=Temperature(45, "C")).calculate()
    assert result["enthalpy_change_J"] == pytest.approx(167200.0)


def test_enthalpy_change_of_cooling_is_negative():
    result = EnthalpyChange(mass=1, specific_heat=4180, temp_initial=320, temp_final=300).calculate()
    assert result["enthalpy_change_J"] == pytest.approx(-83600.0)


def test_enthalpy_change_to_dict():
    calc = EnthalpyChange(mass=1, specific_heat=4180, temp_initial=300, temp_final=320)
    assert calc.to_dict()["results"] == {"enthalpy_change_J": pytest.approx(83600.0)}


# ---------------------------------------------------------------------------
# Validators that compared a unit object with a number
# ---------------------------------------------------------------------------

def test_conduction_heat_loss_with_a_length_thickness():
    # Q = k A dT / L = 0.5 * 2 * 20 / 0.1 = 200 W
    q = ConductionHeatLoss(thermal_conductivity=0.5, area=Area(2), temp_difference=20,
                           thickness=Length(100, "mm")).calculate()
    assert isinstance(q, HeatFlow)
    assert q.value == pytest.approx(200.0)


@pytest.mark.parametrize("thickness", [0, Length(0, "m")])
def test_conduction_heat_loss_still_refuses_zero_thickness(thickness):
    with pytest.raises(ValueError, match="Wall thickness must be greater than 0"):
        ConductionHeatLoss(thermal_conductivity=0.5, area=2, temp_difference=20, thickness=thickness)


def test_entropy_change_with_temperature_objects():
    # dS = m Cp ln(T2/T1) = 1 * 4180 * ln(320/300) = 4180 * 0.0645385 = 269.771 J/K
    result = EntropyChange(mass=Mass(1), specific_heat=4180, temp_initial=Temperature(300, "K"),
                           temp_final=Temperature(320, "K")).calculate()
    assert result["entropy_change_J_per_K"] == pytest.approx(4180 * math.log(320 / 300))
    assert result["entropy_change_J_per_K"] == pytest.approx(269.771, abs=1e-3)
    # 26.85 C is 300 K: the unit given does not matter
    celsius = EntropyChange(mass=Mass(1), specific_heat=4180, temp_initial=Temperature(26.85, "C"),
                            temp_final=Temperature(46.85, "C")).calculate()
    assert celsius["entropy_change_J_per_K"] == pytest.approx(269.771, abs=1e-3)


@pytest.mark.parametrize("t_initial", [0, -10, Temperature(0, "K")])
def test_entropy_change_still_refuses_zero_kelvin(t_initial):
    with pytest.raises(ValueError, match="Temperatures must be > 0 K"):
        EntropyChange(mass=1, specific_heat=4180, temp_initial=t_initial, temp_final=320)


# ---------------------------------------------------------------------------
# GrashofNumber export
# ---------------------------------------------------------------------------

def test_grashof_number_is_exported():
    import processpi.calculations.heat_transfer as heat_transfer

    assert "GrashofNumber" in heat_transfer.__all__
    from processpi.calculations.heat_transfer import GrashofNumber, RayleighNumber

    # Gr = g beta dT L^3 / nu^2
    #    = 9.81 * (1/300) * 20 * 0.5^3 / (1.6e-5)^2
    #    = 0.08175 / 2.56e-10 = 3.1934e8
    gr = GrashofNumber(g=9.81, beta=1 / 300, dT=20, L=0.5, nu=1.6e-5).calculate()
    assert gr.value == pytest.approx(3.1934e8, rel=1e-4)

    # Perry 8th, p. 5-8: Ra = beta dT g x^3 / (nu alpha) and Pr = nu / alpha,
    # so Ra = Gr Pr. With Pr = 0.7, alpha = nu / 0.7:
    alpha = 1.6e-5 / 0.7
    ra_perry = (1 / 300) * 20 * 9.81 * 0.5**3 / (1.6e-5 * alpha)
    ra = RayleighNumber(Gr=gr, Pr=0.7).calculate()
    assert ra.value == pytest.approx(ra_perry)
