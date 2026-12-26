"""Condenser: condensate properties from the condensing stream's component.

`CondenserHX._calculate_condensation_htc` is the Nusselt film equation for a
vertical surface, Perry's 8th ed., p. 5-12, Eq. (5-79) with its footnote
(rho^2 replaced by rho_l (rho_l - rho_v)):

    h = 0.943 [k^3 rho_l (rho_l - rho_v) g lambda / (mu L dT)]^(1/4)

times 0.85 for a horizontal exchanger and 0.9 for condensation in the tubes,
then held between 1200 and 20 000 W/m2 K. All of that is unchanged here.

What changed is where rho_l, mu and k of the condensate come from when the
`condensate_density`, `condensate_viscosity` and `condensate_k` specs are not
given. They were guessed as 50 times the vapour density, 3e-4 Pa s and
0.1 W/m K. Steam at 120 C and 2 bar then got a condensate of 55 kg/m3 and a
film coefficient of 242 W/m2 K, lifted to the 1200 floor. They now come from
the hot stream's component as a liquid at the condensing temperature, when the
component gives a liquid: denser, more viscous and more conductive than its
own vapour. Otherwise the old guess stays, with a warning.

The case: 2 kg/s of steam at 120 C and 2 bar condensing on the shell side
against 40 kg/s of water from 25 C, latent heat 2 135 500 J/kg.
"""

import contextlib
import io

import pytest

from processpi.components import (
    Benzene,
    Gas,
    OrganicLiquid,
    Steam,
    Toluene,
    Water,
)
from processpi.components.mixture import Mixture
from processpi.equipment.heatexchangers import HeatExchangerEngine
from processpi.streams import MaterialStream
from processpi.units import (
    Density,
    MassFlowRate,
    Pressure,
    Temperature,
    Viscosity,
)

G = 9.81                 # m/s2, the value in CondensationHTC
LATENT = 2_135_500.0     # J/kg, given to the condenser
DT = 5.0                 # K, the condenser's default condensation_dT
L = 5.0                  # m, the tube length the design settles on

# Liquid water at 120 C from the package's own correlations
# (Water(120 C, 2 bar, phase="liquid")), and its vapour at 120 C and 2 bar
# from the ideal gas law: 2e5 x 0.018015 / (8.314462618 x 393.15).
RHO_L = 942.6306616360723     # kg/m3
MU_L = 2.2866376177916255e-4  # Pa s
K_L = 0.6834779462110081      # W/m K
RHO_V = 1.1022289081188572    # kg/m3

# The three numbers a user would type, used for the "given" cases.
GIVEN = dict(condensate_density=942.63, condensate_viscosity=2.2866e-4, condensate_k=0.6835)

GUESS_WARNING = "Condensate properties guessed"


def nusselt_vertical(rho_l, rho_v, mu, k, latent=LATENT, dt=DT, length=L):
    """Perry's 8th ed., Eq. (5-79) with the footnote for the vapour density."""
    return 0.943 * (rho_l * (rho_l - rho_v) * G * latent * k ** 3 / (mu * length * dt)) ** 0.25


def _quiet(fn, *args, **kwargs):
    with contextlib.redirect_stdout(io.StringIO()):
        return fn(*args, **kwargs)


def _steam_in(component=None, phase="vapor", t_c=120.0, p_bar=2.0, m=2.0):
    kwargs = {"phase": phase} if phase else {}
    return MaterialStream("steam", component=component or Water(), temperature=Temperature(t_c, "C"),
                          pressure=Pressure(p_bar, "bar"), mass_flow=MassFlowRate(m, "kg/s"), **kwargs)


def _design(hot_in=None, latent_heat=LATENT, **specs):
    """The steam condenser in design mode (or another hot stream on the same water)."""
    engine = HeatExchangerEngine().fit(
        hx_type="condenser",
        hot_in=hot_in or _steam_in(),
        cold_in=MaterialStream("cw", component=Water(), phase="liquid", temperature=Temperature(25, "C"),
                               pressure=Pressure(1, "bar"), mass_flow=MassFlowRate(40, "kg/s")),
        latent_heat=latent_heat, mode="design", **specs,
    )
    return _quiet(engine.run).data


def _rate(component=None, p_bar=2.0, **specs):
    """The same duty on a fixed bundle: 145 tubes of 19 x 16 mm, 5 m long, one pass."""
    component = component or Water()
    engine = HeatExchangerEngine().fit(
        hx_type="condenser",
        hot_in=_steam_in(component, p_bar=p_bar),
        hot_out=MaterialStream("condensate", component=component, phase="liquid", temperature=Temperature(120, "C")),
        cold_in=MaterialStream("cw", component=Water(), phase="liquid", temperature=Temperature(25, "C"),
                               pressure=Pressure(1, "bar")),
        cold_out=MaterialStream("cw_out", component=Water(), temperature=Temperature(50, "C")),
        latent_heat=LATENT, mode="rate", tube_length=L, tube_od=0.019, tube_id=0.016, tube_count=145,
        shell_diameter=0.6, tube_passes=1, shell_passes=1, **specs,
    )
    return _quiet(engine.run).data


def _guess_warnings(data):
    return [w for w in data["warnings"] if GUESS_WARNING in w]


# ----------------------------------------------------------------------------
# The component's liquid properties are used
# ----------------------------------------------------------------------------

def test_the_constants_above_are_the_package_liquid_water():
    liquid = Water(temperature=Temperature(120, "C"), pressure=Pressure(2, "bar"), phase="liquid")
    vapour = Water(temperature=Temperature(120, "C"), pressure=Pressure(2, "bar"), phase="gas")
    assert liquid.density().to("kg/m3").value == pytest.approx(RHO_L, rel=1e-12)
    assert liquid.viscosity().to("Pa·s").value == pytest.approx(MU_L, rel=1e-12)
    assert liquid.thermal_conductivity().to("W/mK").value == pytest.approx(K_L, rel=1e-12)
    assert vapour.density().to("kg/m3").value == pytest.approx(RHO_V, rel=1e-12)
    assert RHO_V == pytest.approx(2e5 * 0.018015 / (8.314462618 * 393.15), rel=1e-9)


def test_steam_film_coefficient_against_the_hand_calculation():
    data = _design()
    assert data["tube_length"].to("m").value == L
    # rho_l (rho_l - rho_v) = 942.6307 x 941.5284          = 887 513.57
    # k^3                   = 0.6834779^3                   = 0.31928133
    # numerator             = 887 513.57 x 9.81 x 2 135 500 x 0.31928133 = 5.936317e12
    # denominator           = mu L dT = 2.2866376e-4 x 5 x 5 = 5.716594e-3
    # group                 = 1.038436e15, fourth root      = 5676.6869
    # vertical              = 0.943 x 5676.6869             = 5353.1157 W/m2 K
    # horizontal            = 0.85 x 5353.1157              = 4550.1483 W/m2 K
    assert nusselt_vertical(RHO_L, RHO_V, MU_L, K_L) == pytest.approx(5353.1157, rel=1e-8)
    assert data["h_shell"] == pytest.approx(4550.1483, rel=1e-8)
    assert data["h_shell"] == pytest.approx(0.85 * nusselt_vertical(RHO_L, RHO_V, MU_L, K_L), rel=1e-12)
    # Before: the 1200 floor (0.85 x 284.75 = 242.04 with the guessed condensate).
    assert 0.85 * nusselt_vertical(50 * RHO_V, RHO_V, 3e-4, 0.1) == pytest.approx(242.0387, rel=1e-6)


def test_steam_film_coefficient_is_close_to_the_iapws_one():
    """The same equation with IAPWS-95 saturated liquid and vapour at 120 C (CoolProp)."""
    CP = pytest.importorskip("CoolProp.CoolProp")
    t = 393.15
    rho_l = CP.PropsSI("D", "T", t, "Q", 0, "Water")   # 943.107 kg/m3
    mu_l = CP.PropsSI("V", "T", t, "Q", 0, "Water")    # 2.32034e-4 Pa s
    k_l = CP.PropsSI("L", "T", t, "Q", 0, "Water")     # 0.682242 W/m K
    rho_v = CP.PropsSI("D", "T", t, "Q", 1, "Water")   # 1.12207 kg/m3
    # The package's liquid correlations against IAPWS: -0.05 %, -1.45 %, +0.18 %.
    assert RHO_L == pytest.approx(rho_l, rel=0.001)
    assert MU_L == pytest.approx(mu_l, rel=0.02)
    assert K_L == pytest.approx(k_l, rel=0.005)
    reference = 0.85 * nusselt_vertical(rho_l, rho_v, mu_l, k_l)
    assert reference == pytest.approx(4528.5, rel=1e-4)
    # 4550.1 against 4528.5 W/m2 K: 0.48 % apart.
    assert _design()["h_shell"] == pytest.approx(reference, rel=0.006)


def test_no_condensate_inputs_equals_the_component_liquid_properties_given():
    plain = _design()
    explicit = _design(condensate_density=RHO_L, condensate_viscosity=MU_L, condensate_k=K_L)
    assert plain["h_shell"] == pytest.approx(explicit["h_shell"], rel=1e-12)
    assert plain["h_tube"] == pytest.approx(explicit["h_tube"], rel=1e-12)
    assert plain["tube_count"] == explicit["tube_count"]
    assert plain["status"] == explicit["status"]
    for key, unit in (("U_calculated", "W/m2K"), ("Area", "m2"), ("Area_required", "m2"),
                      ("shell_dp", "Pa"), ("tube_dp", "Pa")):
        assert plain[key].to(unit).value == pytest.approx(explicit[key].to(unit).value, rel=1e-12), key
    assert plain["condensate_properties"]["source"] == dict.fromkeys(("density", "viscosity", "k"), "component")
    assert explicit["condensate_properties"]["source"] == dict.fromkeys(("density", "viscosity", "k"), "given")


def test_steam_condenser_is_no_longer_sized_on_the_floor():
    data = _design()
    assert data["h_shell"] > 4500.0
    # 81.18 m2 and 272 tubes on the 1200 floor; the area follows U.
    assert data["Area"].to("m2").value < 50.0
    assert data["tube_count"] < 160


@pytest.mark.parametrize("specs, factor", [
    (dict(orientation="horizontal"), 0.85),
    (dict(orientation="vertical"), 1.0),
    (dict(orientation="horizontal", condensing_side="tube"), 0.85 * 0.9),
    (dict(orientation="vertical", condensing_side="tube"), 0.9),
])
def test_orientation_and_side_factors_are_unchanged(specs, factor):
    """5353.12 W/m2 K times the factors the condenser always applied, on a fixed bundle."""
    data = _rate(**specs)
    key = "h_tube" if specs.get("condensing_side") == "tube" else "h_shell"
    assert data[key] == pytest.approx(factor * nusselt_vertical(RHO_L, RHO_V, MU_L, K_L), rel=1e-12)
    assert data["condensate_properties"]["source"]["density"] == "component"


def test_other_components_and_mixtures_give_their_liquid():
    benzene = _design(
        hot_in=MaterialStream("benzene", component=Benzene(), phase="vapor", temperature=Temperature(95, "C"),
                              pressure=Pressure(1.2, "bar"), mass_flow=MassFlowRate(12000, "kg/h")),
        latent_heat=394000,
    )
    liquid = Benzene(temperature=Temperature(95, "C"), pressure=Pressure(1.2, "bar"), phase="liquid")
    basis = benzene["condensate_properties"]
    assert basis["density_kg_m3"] == pytest.approx(liquid.density().to("kg/m3").value, rel=1e-12)
    assert basis["density_kg_m3"] == pytest.approx(798.380, abs=1e-3)
    assert basis["viscosity_Pa_s"] == pytest.approx(2.75703e-4, rel=1e-5)
    assert basis["k_W_mK"] == pytest.approx(0.121889, rel=1e-5)
    # Benzene's film coefficient is 0.85 x 845.02 = 718.27 W/m2 K (264.41 with the
    # guessed condensate): below the 1200 floor before and after, so the docs
    # benzene condenser keeps its numbers.
    vapour_density = benzene["property_basis"]["hot"]["density_kg_m3"]
    assert 0.85 * nusselt_vertical(basis["density_kg_m3"], vapour_density, basis["viscosity_Pa_s"],
                                   basis["k_W_mK"], latent=394000) == pytest.approx(718.27, rel=1e-4)
    assert benzene["h_shell"] == 1200.0
    assert not _guess_warnings(benzene)

    mix = Mixture({Benzene: 0.5, Toluene: 0.5})
    blend = _design(
        hot_in=MaterialStream("bt", component=mix, phase="vapor", temperature=Temperature(105, "C"),
                              pressure=Pressure(1.2, "bar"), mass_flow=MassFlowRate(3, "kg/s")),
        latent_heat=None,
    )
    liquid = Mixture({Benzene: 0.5, Toluene: 0.5}, temperature=Temperature(105, "C"),
                     pressure=Pressure(1.2, "bar"), phase="liquid")
    basis = blend["condensate_properties"]
    assert basis["source"] == dict.fromkeys(("density", "viscosity", "k"), "component")
    assert basis["density_kg_m3"] == pytest.approx(liquid.density().to("kg/m3").value, rel=1e-12)
    assert basis["viscosity_Pa_s"] == pytest.approx(liquid.viscosity().to("Pa·s").value, rel=1e-12)
    assert basis["k_W_mK"] == pytest.approx(liquid.thermal_conductivity().to("W/mK").value, rel=1e-12)
    assert 780.0 < basis["density_kg_m3"] < 800.0


# ----------------------------------------------------------------------------
# A given value wins
# ----------------------------------------------------------------------------

def test_given_condensate_properties_still_win():
    """The same numbers as before the change (base aac8a6d)."""
    data = _design(**GIVEN)
    assert data["h_shell"] == pytest.approx(4550.275576087246, rel=1e-12)
    assert data["h_shell"] == pytest.approx(0.85 * nusselt_vertical(942.63, RHO_V, 2.2866e-4, 0.6835), rel=1e-12)
    assert not _guess_warnings(data)

    # An oil-like condensate on the steam case: the user's numbers, not water's.
    # 800 x 798.8978 x 9.81 x 2 135 500 x 0.12^3 / (1e-3 x 5 x 5) = 9.25451e11,
    # fourth root 980.818, x 0.943 = 924.911, x 0.85 = 786.17 W/m2 K: below the floor.
    assert 0.85 * nusselt_vertical(800.0, RHO_V, 1.0e-3, 0.12) == pytest.approx(786.17, rel=1e-5)
    assert _design(condensate_density=800.0, condensate_viscosity=1.0e-3, condensate_k=0.12)["h_shell"] == 1200.0


def test_given_condensate_properties_are_reported_as_given():
    basis = _design(**GIVEN)["condensate_properties"]
    assert basis["source"] == dict.fromkeys(("density", "viscosity", "k"), "given")
    assert (basis["density_kg_m3"], basis["viscosity_Pa_s"], basis["k_W_mK"]) == (942.63, 2.2866e-4, 0.6835)


def test_one_given_value_and_the_rest_from_the_component():
    data = _design(condensate_k=0.6835)
    basis = data["condensate_properties"]
    assert basis["source"] == {"density": "component", "viscosity": "component", "k": "given"}
    assert basis["k_W_mK"] == 0.6835
    assert basis["density_kg_m3"] == pytest.approx(RHO_L, rel=1e-12)
    assert data["h_shell"] == pytest.approx(0.85 * nusselt_vertical(RHO_L, RHO_V, MU_L, 0.6835), rel=1e-12)


def test_the_floor_and_the_cap_are_unchanged():
    # 0.85 x 5353.12 x (0.05 / 0.6835)^0.75 = 640 and x (6 / 0.6835)^0.75 = 23 200 W/m2 K.
    assert _design(**{**GIVEN, "condensate_k": 0.05})["h_shell"] == 1200.0
    assert _design(**{**GIVEN, "condensate_k": 6.0})["h_shell"] == 20000.0


# ----------------------------------------------------------------------------
# No liquid from the component: the old guess, unchanged, with a warning
# ----------------------------------------------------------------------------

def _assert_guessed(data, vapour_density):
    basis = data["condensate_properties"]
    assert basis["source"] == dict.fromkeys(("density", "viscosity", "k"), "default")
    assert basis["density_kg_m3"] == pytest.approx(50.0 * vapour_density, rel=1e-12)
    assert basis["viscosity_Pa_s"] == 3e-4
    assert basis["k_W_mK"] == 0.1
    warnings = _guess_warnings(data)
    assert len(warnings) == 1
    assert warnings[0].startswith("[ASSUMPTION_WARNING]")
    for spec in GIVEN:
        assert spec in warnings[0]


def test_hot_stream_not_given_as_a_vapour_keeps_the_old_result():
    """Water at 120 C and 2 bar with no phase on the stream is a liquid to the
    exchanger (2 bar is above the 1.99 bar vapour pressure), so the density it
    holds for the hot stream is the liquid's and there is no denser liquid to
    take. This is the result master 56b0a5a gave for the steam case, where the
    vapour also came out with the liquid density."""
    data = _design(hot_in=_steam_in(phase=None))
    assert data["property_basis"]["hot"]["density_kg_m3"] == pytest.approx(RHO_L, rel=1e-12)
    # 0.85 x 0.943 x (47 131.53 x 46 188.90 x 9.81 x 2 135 500 x 0.1^3 / (3e-4 x 5 x 5))^0.25
    assert 0.85 * nusselt_vertical(50 * RHO_L, RHO_L, 3e-4, 0.1) == pytest.approx(7078.149815114271, rel=1e-12)
    assert data["h_shell"] == pytest.approx(7078.149815114271, rel=1e-12)


def test_steam_class_keeps_the_old_result():
    """Steam is CoolProp at T and P whatever the phase, so it gives no separate liquid."""
    # 120 C and 1.9 bar is superheated vapour: 1.0718 kg/m3 in both "phases".
    vapour = _design(hot_in=_steam_in(Steam(), p_bar=1.9))
    assert vapour["property_basis"]["hot"]["density_kg_m3"] == pytest.approx(1.0718289159976004, rel=1e-9)
    assert vapour["h_shell"] == 1200.0
    # 120 C and 2 bar is compressed liquid to IAPWS: 943.107 kg/m3 as the "vapour".
    liquid = _design(hot_in=_steam_in(Steam(), p_bar=2.0))
    assert liquid["property_basis"]["hot"]["density_kg_m3"] == pytest.approx(943.107281613194, rel=1e-9)
    assert liquid["h_shell"] == pytest.approx(7079.939042540953, rel=1e-12)


# Ideal gas density at 100 C and 1 bar, kg/m3, for a molecular weight in g/mol.
def _ideal_gas(mw, r=8.314462618):
    return 1e5 * mw / 1000.0 / (r * 373.15)


@pytest.mark.parametrize("component, vapour_density", [
    # No liquid density at all: the ideal gas law in both phases (Gas uses R = 8.314).
    (Gas(), _ideal_gas(28.0, r=8.314)),                                     # 0.90254
    # A liquid density, but one conductivity for both phases.
    (OrganicLiquid(), _ideal_gas(100.0)),                                   # 3.22316
    # A viscosity fixed on the component is the vapour's here, not the condensate's.
    (Benzene(viscosity=Viscosity(1e-5, "Pa·s")), _ideal_gas(78.114)),       # 2.51774
    # A density fixed on the component is returned in both phases.
    (Benzene(density=Density(3.0, "kg/m3")), 3.0),
])
def test_components_without_a_liquid_keep_the_old_guess(component, vapour_density):
    data = _design(
        hot_in=MaterialStream("vapour", component=component, phase="vapor", temperature=Temperature(100, "C"),
                              pressure=Pressure(1, "bar"), mass_flow=MassFlowRate(2, "kg/s")),
        latent_heat=2.0e5,
    )
    assert data["property_basis"]["hot"]["density_kg_m3"] == pytest.approx(vapour_density, rel=1e-9)
    assert data["h_shell"] == 1200.0
    _assert_guessed(data, vapour_density)


@pytest.mark.parametrize("hot_in, vapour_density", [
    (lambda: _steam_in(phase=None), RHO_L),
    (lambda: _steam_in(Steam(), p_bar=1.9), 1.0718289159976004),
    (lambda: _steam_in(Steam(), p_bar=2.0), 943.107281613194),
])
def test_the_old_guess_is_reported_with_a_warning(hot_in, vapour_density):
    _assert_guessed(_design(hot_in=hot_in()), vapour_density)


def test_the_warning_names_only_what_was_guessed():
    data = _design(hot_in=_steam_in(Steam(), p_bar=1.9), condensate_density=943.0)
    basis = data["condensate_properties"]
    assert basis["source"] == {"density": "given", "viscosity": "default", "k": "default"}
    (warning,) = _guess_warnings(data)
    assert "condensate_viscosity" in warning and "condensate_k" in warning
    assert "condensate_density" not in warning
    # All three given: nothing guessed, nothing asked of the component.
    assert not _guess_warnings(_design(hot_in=_steam_in(Steam(), p_bar=1.9), **GIVEN))


# ----------------------------------------------------------------------------
# What the result reports
# ----------------------------------------------------------------------------

@pytest.mark.parametrize("run", [_design, _rate])
def test_result_reports_the_condensate_properties_and_their_source(run):
    basis = run()["condensate_properties"]
    assert set(basis) == {"temperature_K", "density_kg_m3", "viscosity_Pa_s", "k_W_mK", "source"}
    assert basis["temperature_K"] == pytest.approx(393.15)
    assert basis["density_kg_m3"] == pytest.approx(RHO_L, rel=1e-12)
    assert basis["viscosity_Pa_s"] == pytest.approx(MU_L, rel=1e-12)
    assert basis["k_W_mK"] == pytest.approx(K_L, rel=1e-12)
    assert basis["source"] == {"density": "component", "viscosity": "component", "k": "component"}


def test_no_warning_when_the_component_gives_the_liquid():
    assert not _guess_warnings(_design())
    assert not _guess_warnings(_rate())


# ----------------------------------------------------------------------------
# Static head of a vertical condenser: the same condensate density
# ----------------------------------------------------------------------------

@pytest.mark.parametrize("kwargs, density", [
    (dict(), RHO_L),                              # the component's liquid
    (dict(condensate_density=900.0), 900.0),      # given
    (dict(component=Steam(), p_bar=1.9), 850.0),  # no liquid: the 850 kg/m3 it always used
])
def test_vertical_static_head_uses_the_condensate_density(kwargs, density):
    """Vertical adds rho g L to the condensing side; nothing else in the pressure drop moves."""
    horizontal = _rate(orientation="horizontal", **kwargs)
    vertical = _rate(orientation="vertical", **kwargs)
    head = vertical["shell_dp"].to("Pa").value - horizontal["shell_dp"].to("Pa").value
    assert head == pytest.approx(density * G * L, rel=1e-9)
    assert vertical["tube_dp"].to("Pa").value == pytest.approx(horizontal["tube_dp"].to("Pa").value, rel=1e-12)


def test_vertical_static_head_on_the_tube_side():
    horizontal = _rate(orientation="horizontal", condensing_side="tube")
    vertical = _rate(orientation="vertical", condensing_side="tube")
    head = vertical["tube_dp"].to("Pa").value - horizontal["tube_dp"].to("Pa").value
    # 942.6307 x 9.81 x 5 = 46 236.03 Pa (850 x 9.81 x 5 = 41 692.5 Pa before).
    assert head == pytest.approx(46236.03, rel=1e-6)
