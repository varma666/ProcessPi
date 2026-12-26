"""HeatFlow, HeatFlux and Power are signed quantities.

All three refused a negative value. The sign of a heat flow is its direction,
and the library's own formulas and contracts produce and document negative
ones:

- Q = h A (Ts - Tf), Q = eps sigma A (Ts^4 - Tsur^4) and Q = eps Cmin (Th - Tc)
  are negative when the surface is the colder side, and eleven heat-transfer
  calculations raised "Heat flow cannot be negative." (or "Heat flux ...")
  instead of answering;
- EnergyStream documents "Negative duty = energy output (from equipment)" and
  stores duties as Power, so recording an outgoing duty raised;
- FlashDrum(duty_w=...) documents "negative to remove heat" and accepts a
  HeatFlow, which could not hold a negative number.
"""

import math
from decimal import Decimal

import numpy as np
import pytest

from processpi.calculations.heat_transfer import (
    ConductionConvectionCombined,
    ConductionHeatLoss,
    ConvectionHeatLoss,
    CrossFlowSingleTube,
    FourierLaw,
    NewtonCooling,
    NTUHeatExchanger,
    RadialHeatFlowCylinder,
    RadiationExchange,
    RadiationWithViewFactor,
    StefanBoltzmann,
)
from processpi.equipment.flash import FlashDrum
from processpi.streams import EnergyStream
from processpi.units import Area, Dimensionless, HeatFlow, HeatFlux, Length, Power, Pressure, Temperature

SIGMA = 5.670374419e-8  # W/m2.K4, the value the calculations use


# ---------------------------------------------------------------------------
# The unit classes
# ---------------------------------------------------------------------------

def test_heat_flow_keeps_its_sign_through_conversion():
    q = HeatFlow(-5, "kW")
    assert q.value == -5000.0
    assert q.to("W").original_value == -5000.0
    assert q.to("MW").original_value == pytest.approx(-0.005)
    assert str(q) == "-5 kW"


def test_heat_flux_keeps_its_sign_through_conversion():
    q = HeatFlux(-2, "kW/m2")
    assert q.value == -2000.0
    assert q.to("W/m2").original_value == -2000.0


def test_power_keeps_its_sign_through_conversion():
    p = Power(-1.5, "kW")
    assert p.value == -1500.0
    assert p.to("W").original_value == -1500.0


def test_signed_values_add_up():
    # 5 kW in, 8 kW out: net -3 kW
    assert (HeatFlow(5, "kW") + HeatFlow(-8, "kW")).value == -3000.0
    assert (HeatFlux(100) + HeatFlux(-250)).value == -150.0
    assert (Power(2, "kW") + Power(-500, "W")).value == 1500.0


def test_positive_values_are_unchanged():
    assert HeatFlow(5000).value == 5000
    assert HeatFlow(1, "BTU/h").value == pytest.approx(0.29307107)
    assert HeatFlux(300, "W/m2").value == 300
    assert Power(1, "hp").value == pytest.approx(745.7)


@pytest.mark.parametrize("cls", [HeatFlow, HeatFlux, Power], ids=lambda c: c.__name__)
@pytest.mark.parametrize("bad", ["5", None, Dimensionless(5)], ids=["str", "None", "unit_object"])
def test_a_value_that_is_not_a_number_is_still_refused(cls, bad):
    """The removed `value < 0` check raised TypeError for these; so does the new one."""
    with pytest.raises(TypeError):
        cls(bad)


# ---------------------------------------------------------------------------
# Heat-transfer calculations with the surface as the colder side
# ---------------------------------------------------------------------------

def test_newton_cooling_of_a_cold_surface():
    # Q = h A (Ts - Tf) = 10 * 1 * (280 - 300) = -200 W
    q = NewtonCooling(h=10, area=1, T_surface=Temperature(280, "K"),
                      T_fluid=Temperature(300, "K")).calculate()
    assert q.value == pytest.approx(-200.0)
    # and the mirror case is the same number with the other sign
    q_hot = NewtonCooling(h=10, area=1, T_surface=Temperature(300, "K"),
                          T_fluid=Temperature(280, "K")).calculate()
    assert q_hot.value == pytest.approx(200.0)


def test_stefan_boltzmann_surface_colder_than_surroundings():
    # Q = eps sigma A (Ts^4 - Tsur^4)
    #   = 0.9 * 5.670374419e-8 * 1 * (300^4 - 400^4)
    #   = 0.9 * 5.670374419e-8 * (8.1e9 - 2.56e10) = -893.08 W
    q = StefanBoltzmann(emissivity=0.9, area=Area(1), T_surface=Temperature(300, "K"),
                        T_surround=Temperature(400, "K")).calculate()
    assert q.value == pytest.approx(0.9 * SIGMA * (300**4 - 400**4))
    assert q.value == pytest.approx(-893.08, abs=0.01)


def test_ntu_with_the_streams_swapped():
    # Q = eps Cmin (Th,in - Tc,in) = 0.7 * 1000 * (300 - 350) = -35 000 W
    q = NTUHeatExchanger(effectiveness=0.7, C_min=1000, T_hot_in=Temperature(300, "K"),
                         T_cold_in=Temperature(350, "K")).calculate()
    assert q.value == pytest.approx(-35000.0)


def test_fourier_law_with_a_negative_temperature_difference():
    # q = k A dT / dx = 0.5 * 2 * (-20) / 0.1 = -200 W
    q = FourierLaw(conductivity=0.5, area=2, deltaT=-20, thickness=0.1).calculate()
    assert q.value == pytest.approx(-200.0)


def test_conduction_heat_loss_with_a_negative_temperature_difference():
    # Q = k A dT / L = 0.5 * 2 * (-20) / 0.1 = -200 W: a heat gain
    q = ConductionHeatLoss(thermal_conductivity=0.5, area=2, temp_difference=-20,
                           thickness=0.1).calculate()
    assert q.value == pytest.approx(-200.0)


def test_convection_heat_loss_with_a_negative_temperature_difference():
    # Q = h A dT = 10 * 2 * (-20) = -400 W: a heat gain
    q = ConvectionHeatLoss(heat_transfer_coeff=10, area=2, temp_difference=-20).calculate()
    assert q.value == pytest.approx(-400.0)


def test_radial_cylinder_heated_from_outside():
    # Q = 2 pi k L (T1 - T2) / ln(r2/r1) = 2 pi * 0.5 * 1 * (300 - 350) / ln 2 = -226.62 W
    q = RadialHeatFlowCylinder(k=0.5, length=1, r_inner=0.05, r_outer=0.1,
                               T_inner=300, T_outer=350).calculate()
    assert q.value == pytest.approx(2 * math.pi * 0.5 * (300 - 350) / math.log(2))
    assert q.value == pytest.approx(-226.62, abs=0.01)


def test_combined_conduction_and_convection_into_a_cold_surface():
    # R = dx/(k A) + 1/(h A) = 0.1/(0.5*2) + 1/(10*2) = 0.1 + 0.05 = 0.15 K/W
    # Q = (Ts - Tf) / R = (280 - 300) / 0.15 = -133.33 W
    q = ConductionConvectionCombined(thickness=0.1, k=0.5, h=10, area=2,
                                     T_surface=280, T_fluid=300).calculate()
    assert q.value == pytest.approx(-20 / 0.15)


def test_crossflow_tube_colder_than_the_fluid():
    # Q = h pi D L (Ts - Tf) = 10 * pi * 0.05 * 1 * (280 - 300) = -31.416 W
    q = CrossFlowSingleTube(h=10, diameter=0.05, length=1, T_surface=280, T_fluid=300).calculate()
    assert q.value == pytest.approx(-10 * math.pi)


def test_radiation_exchange_from_the_colder_plate():
    # q = sigma (T1^4 - T2^4) / (1/e1 + 1/e2 - 1)
    #   = 5.670374419e-8 * (300^4 - 400^4) / (1/0.8 + 1/0.6 - 1)
    #   = -992.3155 / 1.916667 = -517.73 W/m2
    q = RadiationExchange(T1=300, T2=400, epsilon1=0.8, epsilon2=0.6).calculate()
    assert isinstance(q, HeatFlux)
    assert q.value == pytest.approx(SIGMA * (300**4 - 400**4) / (1 / 0.8 + 1 / 0.6 - 1))
    assert q.value == pytest.approx(-517.73, abs=0.01)


def test_radiation_with_view_factor_from_the_colder_surface():
    # Q = sigma A1 F12 (T1^4 - T2^4) = 5.670374419e-8 * 2 * 0.5 * (300^4 - 400^4) = -992.32 W
    q = RadiationWithViewFactor(A1=2, F12=0.5, T1=300, T2=400).calculate()
    assert q.value == pytest.approx(-992.32, abs=0.01)


# ---------------------------------------------------------------------------
# The two contracts that document a negative duty
# ---------------------------------------------------------------------------

def test_energy_stream_records_an_outgoing_duty():
    """EnergyStream: "Negative duty = energy output (from equipment)"."""
    stream = EnergyStream("Q-101")
    stream.record(5000.0, "Q_in", "E-101")
    stream.record(-3000.0, "Q_out", "E-102")
    stream.record(Power(-1, "kW"), "Q_out", "E-103")
    assert stream.total_duty("Q_in").value == 5000.0
    assert stream.total_duty("Q_out").value == -4000.0
    assert stream.total_duty().value == 1000.0


def test_energy_stream_total_may_be_negative():
    stream = EnergyStream("Q-102")
    stream.record(-2500.0, "Q_out", "E-104")
    total = stream.total_duty()
    assert isinstance(total, Power)
    assert total.value == -2500.0
    assert "-2500" in repr(stream)


def test_flash_drum_takes_a_cooling_duty_as_heat_flow():
    """FlashDrum: duty_w is "heat added to the drum, W (negative to remove heat)"."""
    drum = FlashDrum("D-1", pressure=Pressure(1, "atm"), duty_w=HeatFlow(-100, "kW"))
    assert drum.duty_w == -100000.0
    assert drum.duty_w == FlashDrum("D-2", pressure=Pressure(1, "atm"), duty_w=-1.0e5).duty_w


# ---------------------------------------------------------------------------
# The values accepted are the ones accepted before, plus the negative ones
# ---------------------------------------------------------------------------
#
# The removed check was `if value < 0: raise ValueError(...)`. Besides the sign
# rule it decided, as a side effect, what counts as a value at all. That part
# must not move: each case below is what the constructors did before the sign
# rule was removed (run against master), stored value included.

KILO = {HeatFlow: "kW", HeatFlux: "kW/m2", Power: "kW"}
CLASSES = pytest.mark.parametrize("cls", [HeatFlow, HeatFlux, Power], ids=lambda c: c.__name__)


@CLASSES
def test_a_decimal_is_accepted_and_stays_a_decimal(cls):
    q = cls(Decimal("5"))
    assert type(q.value) is Decimal and q.value == Decimal("5")
    assert type(q.original_value) is Decimal and q.original_value == Decimal("5")

    q = cls(Decimal("5"), KILO[cls])        # the kilo factor is the integer 1000
    assert type(q.value) is Decimal and q.value == Decimal("5000")
    assert q.original_value == Decimal("5")


@CLASSES
def test_a_zero_dimensional_array_is_accepted(cls):
    q = cls(np.array(5.0))
    assert type(q.value) is np.float64 and q.value == 5.0
    assert isinstance(q.original_value, np.ndarray) and q.original_value.shape == ()

    q = cls(np.array(5.0), KILO[cls])
    assert type(q.value) is np.float64 and q.value == 5000.0
    assert q.original_value == 5.0


@CLASSES
def test_a_one_element_array_is_accepted(cls):
    q = cls(np.array([5.0]))
    assert isinstance(q.value, np.ndarray) and q.value.shape == (1,) and q.value[0] == 5.0
    assert isinstance(q.original_value, np.ndarray) and q.original_value.shape == (1,)

    q = cls(np.array([5.0]), KILO[cls])
    assert isinstance(q.value, np.ndarray) and q.value.shape == (1,) and q.value[0] == 5000.0
    assert q.original_value[0] == 5.0


@CLASSES
@pytest.mark.parametrize(
    "value",
    [np.float64(5), np.float32(5), np.int64(5), 0, 0.0],
    ids=["float64", "float32", "int64", "zero_int", "zero_float"],
)
def test_number_like_scalars_are_accepted(cls, value):
    q = cls(value)
    assert q.value == value
    assert type(q.value) is type(value)


@CLASSES
def test_a_bool_is_accepted_as_before(cls):
    """`True < 0` is False; the stored value is True * 1, the integer 1."""
    q = cls(True)
    assert q.value == 1 and type(q.value) is int


@CLASSES
def test_nan_is_accepted_as_before(cls):
    """`nan < 0` is False, so the old check let NaN through; it still does."""
    assert math.isnan(cls(float("nan")).value)


@CLASSES
@pytest.mark.parametrize(
    "bad",
    ["5", "", None, 1j, [5], Dimensionless(5), Length(5), HeatFlow(5), Power(5)],
    ids=["str", "empty_str", "None", "complex", "list", "Dimensionless", "Length", "HeatFlow", "Power"],
)
def test_what_cannot_be_compared_with_a_number_raises_type_error(cls, bad):
    """TypeError, the exception type the old `value < 0` raised for each of these."""
    with pytest.raises(TypeError):
        cls(bad)
    with pytest.raises(TypeError):
        cls(bad, KILO[cls])


@CLASSES
@pytest.mark.parametrize("value", [np.array([1.0, 2.0]), np.array([])], ids=["two_elements", "empty"])
def test_an_array_without_a_single_truth_value_raises_value_error(cls, value):
    """ValueError from numpy, as before: `if array < 0` has no single truth value."""
    with pytest.raises(ValueError):
        cls(value)


@CLASSES
def test_the_same_kinds_of_value_can_now_be_negative(cls):
    assert cls(Decimal("-5"), KILO[cls]).value == Decimal("-5000")
    assert cls(np.array(-5.0)).value == -5.0
    assert cls(np.array([-5.0]), KILO[cls]).value[0] == -5000.0
    assert cls(np.float64(-5)).value == -5.0
    assert cls(float("-inf")).value == float("-inf")
