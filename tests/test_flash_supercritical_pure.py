"""
FlashDrum on a pure component above its critical temperature (nitrogen,
methane, hydrogen or air at ambient temperature).

The feed is all vapour, so the liquid outlet carries no flow. It is still
written as a "liquid", and the pure component's liquid density correlation
(Component.density(), rho = A / B^(1 + (1 - T/Tc)^D)) has no real value above Tc. The
component now says so with a ValueError, as a Mixture does, and the outlet is
left without a density.
"""

import CoolProp.CoolProp as CP
import pytest

from processpi.components import Air, Benzene, Hydrogen, Methane, Mixture, Nitrogen
from processpi.constants import R_UNIVERSAL as R  # J/mol-K
from processpi.equipment import FlashDrum
from processpi.streams import MaterialStream
from processpi.units import MolarFlowRate, Pressure, Temperature

ATM = Pressure(1, "atm")


def gas_feed(composition, t_k, mol_s=100.0):
    t = Temperature(t_k, "K")
    if len(composition) == 1:
        (cls,) = composition
        component = cls(temperature=t, pressure=ATM, phase="gas")
    else:
        component = Mixture(composition, temperature=t, pressure=ATM, phase="gas")
    return MaterialStream("feed", component=component, temperature=t, pressure=ATM,
                          molar_flow=MolarFlowRate(mol_s, "mol/s"), phase="gas")


def flash(feed, **kwargs):
    drum, vapor, liquid = FlashDrum("D1", **kwargs), MaterialStream("V"), MaterialStream("L")
    drum.connect_inlet("in", feed)
    drum.connect_outlet("vapor", vapor)
    drum.connect_outlet("liquid", liquid)
    return drum.simulate(), vapor, liquid


def gas_sensible_j_mol(cls, t_from_k, t_to_k, steps=2000):
    """integral(cp dT) of the gas, J/mol, trapezoidal rule on a fine grid (not the drum's Simpson rule)."""
    h = (t_to_k - t_from_k) / steps
    cp = [cls(temperature=Temperature(t_from_k + j * h, "K"), pressure=ATM, phase="gas").specific_heat().value
          for j in range(steps + 1)]
    return h * (sum(cp) - 0.5 * (cp[0] + cp[-1])) * cls.molecular_weight / 1000.0


@pytest.mark.parametrize("cls, t_k", [(Nitrogen, 300.0), (Methane, 300.0), (Hydrogen, 300.0), (Air, 298.15)])
def test_a_pure_gas_above_its_critical_temperature_leaves_as_vapour(cls, t_k):
    assert t_k > cls._critical_temperature.to("K").value
    data, vapor, liquid = flash(gas_feed({cls: 1.0}, t_k))
    assert data["vapor_fraction"] == 1.0
    assert vapor.molar_flow().value == pytest.approx(100.0, abs=1e-9)
    assert liquid.molar_flow().value == 0.0
    assert vapor.phase == "gas" and liquid.phase == "liquid"
    # Ideal gas, rho = P M / (R T).
    rho = 101325.0 * (cls.molecular_weight / 1000.0) / (R * t_k)
    assert vapor.density.to("kg/m3").value == pytest.approx(rho, rel=1e-3)
    # No liquid exists at this temperature: the empty outlet has no density.
    assert liquid.density is None
    assert liquid.specific_heat is None
    assert data["duty_w"] == 0.0


def test_cooling_a_pure_gas_that_stays_above_its_critical_temperature():
    data, vapor, liquid = flash(gas_feed({Nitrogen: 1.0}, 300.0), temperature=Temperature(250, "K"))
    assert data["vapor_fraction"] == 1.0
    assert liquid.molar_flow().value == 0.0
    # Q = n * integral(cp dT): about 100 mol/s * 29.1 J/mol-K * (-50 K) = -145.6 kW.
    expected = 100.0 * gas_sensible_j_mol(Nitrogen, 300.0, 250.0)
    assert expected == pytest.approx(-145.6e3, rel=2e-3)
    assert data["duty_w"] == pytest.approx(expected, rel=1e-6)


def test_a_duty_on_a_pure_gas_above_its_critical_temperature():
    data, vapor, liquid = flash(gas_feed({Nitrogen: 1.0}, 300.0), duty_w=-1.0e5)
    t_out = data["temperature"].to("K").value
    assert 126.2 < t_out < 300.0
    assert data["vapor_fraction"] == 1.0
    # The gas alone takes the duty: n * integral(cp dT, 300 K -> T) = -100 kW.
    assert 100.0 * gas_sensible_j_mol(Nitrogen, 300.0, t_out) == pytest.approx(-1.0e5, rel=1e-5)


@pytest.mark.parametrize("cls, t_k", [(Nitrogen, 300.0), (Methane, 300.0), (Benzene, 600.0)])
def test_liquid_density_above_the_critical_temperature_is_refused(cls, t_k):
    liquid = cls(temperature=Temperature(t_k, "K"), pressure=ATM, phase="liquid")
    with pytest.raises(ValueError, match="above its critical temperature"):
        liquid.density()


# ----------------------------------------------------------------------
# Unchanged behaviour
# ----------------------------------------------------------------------
def test_liquid_density_below_the_critical_temperature_is_unchanged():
    # Saturated liquid nitrogen at 100 K: 688.9 kg/m3 from the correlation,
    # against the reference equation of state (CoolProp) within 1 percent.
    rho = Nitrogen(temperature=Temperature(100, "K"), pressure=ATM, phase="liquid").density().to("kg/m3").value
    assert rho == pytest.approx(688.9156, abs=1e-3)
    assert rho == pytest.approx(CP.PropsSI("D", "T", 100.0, "Q", 0, "Nitrogen"), rel=0.01)
    # At the critical temperature itself the correlation gives A M / B, the critical density.
    a, b, tc, _ = Nitrogen._density_constants
    at_tc = Nitrogen(temperature=Temperature(tc, "K"), pressure=ATM, phase="liquid").density().to("kg/m3").value
    assert at_tc == pytest.approx(a / b * Nitrogen.molecular_weight, rel=1e-9)


def test_a_mixture_of_gases_above_their_critical_temperatures_is_unchanged():
    data, vapor, liquid = flash(gas_feed({Methane: 0.6, Nitrogen: 0.4}, 300.0))
    assert data["vapor_fraction"] == 1.0
    assert liquid.molar_flow().value == 0.0
    assert liquid.density is None
