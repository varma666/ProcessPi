"""Isothermal gas flow in a single pipe: `fit(gas_flow="isothermal")`.

The default pipe calculation uses the inlet density for the whole pipe. For a
gas that is reasonably accurate only while the pressure drop is below about
10 % of the inlet pressure (Crane Technical Paper No. 410M, metric edition,
p. 1-7); above it the result is low: 3.3 % low at a 5.6 % drop, 6.4 % at
9.7 %, 26 % at 34 % (the three nitrogen cases below).

The option rates the pipe by the isothermal equation, Perry's Chemical
Engineers' Handbook, 8th ed., Eq. (6-114), p. 6-23 (the "complete isothermal
equation" of Crane TP-410M, Equation 1-6, p. 1-8):

    p1^2 - p2^2 = G^2 (R T / Mw) [4 f L / D + 2 ln(p1 / p2)]

G is the mass velocity, f the Fanning friction factor (the Darcy factor is
4 f). The tests solve it here by their own iteration, not by the package's.

Hand numbers used throughout: nitrogen at 25 C and 5 bar in 4 in STD pipe.

    Mw   = 28.013 g/mol, R = 8.314462618 J/mol.K, T = 298.15 K
    rho1 = p1 Mw / (R T) = 500000 * 0.028013 / (8.314462618 * 298.15)
         = 5.650158 kg/m3
    R T / Mw = p1 / rho1 = 88493.1 m2/s2, sqrt = 297.478 m/s
    D    = 0.10226 m, A = pi/4 D^2 = 0.00821299 m2
"""

import contextlib
import io
import math
import warnings

import pytest

from processpi.components import Nitrogen, Water
from processpi.constants import R_UNIVERSAL
from processpi.pipelines.engine import PipelineEngine
from processpi.pipelines.fittings import Fitting
from processpi.pipelines.network import Node, PipelineNetwork
from processpi.pipelines.pipes import Pipe
from processpi.pipelines.standards import get_roughness
from processpi.units import (
    Density, Diameter, Length, MassFlowRate, Pressure, Temperature, Viscosity,
)

P1 = 5.0e5
T_K = 298.15
MW = 28.013e-3                                  # kg/mol
RT_M = R_UNIVERSAL * T_K / MW                   # 88493.1 m2/s2
RHO1 = P1 / RT_M                                # 5.650158 kg/m3
D_4IN_STD = 0.10226
AREA = math.pi / 4.0 * D_4IN_STD ** 2
G0 = 9.80665


def gas_flow():
    """The new module, imported late so that each test fails on its own
    where the module does not exist."""
    from processpi.pipelines import gas_flow as module
    return module


def nitrogen(pressure_bar=5.0):
    return Nitrogen(temperature=Temperature(25, "C"), pressure=Pressure(pressure_bar, "bar"))


def engine(kg_s, length_m, fluid=None, **specs):
    return PipelineEngine().fit(
        fluid=fluid if fluid is not None else nitrogen(),
        mass_flowrate=MassFlowRate(kg_s, "kg/s"),
        nominal_diameter=Diameter(4, "in"),
        length=Length(length_m, "m"),
        **specs,
    )


def run(kg_s, length_m, **specs):
    with contextlib.redirect_stdout(io.StringIO()):
        return engine(kg_s, length_m, **specs).run()


def run_default(kg_s, length_m, **specs):
    """The default calculation, with its gas warning (tested apart) silenced."""
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", UserWarning)
        return run(kg_s, length_m, **specs)


def solve_p2(p1, rt_m, mass_velocity, resistance):
    """Perry Eq. (6-114) for p2, by fixed-point iteration from p2 = p1."""
    p2 = p1
    for _ in range(500):
        p2 = math.sqrt(
            p1 * p1 - mass_velocity ** 2 * rt_m * (resistance + 2.0 * math.log(p1 / p2))
        )
    return p2


def colebrook_darcy(reynolds, relative_roughness):
    """
    Darcy friction factor from the Colebrook formula, Perry's 8th ed.,
    Eq. (6-38), p. 6-11, written there for the Fanning factor:
    1/sqrt(f) = -4 log10[eps/(3.7 D) + 1.256/(Re sqrt(f))].
    """
    f = 0.005
    for _ in range(200):
        f = (-4.0 * math.log10(relative_roughness / 3.7 + 1.256 / (reynolds * math.sqrt(f)))) ** -2
    return 4.0 * f


# ----------------------------------------------------------------------------
# The equation
# ----------------------------------------------------------------------------

@pytest.mark.parametrize("mass_velocity, resistance", [
    (10.0, 5.0), (100.0, 30.0), (243.5, 32.5314), (150.0, 0.5), (30.0, 900.0),
])
def test_outlet_pressure_satisfies_perry_eq_6_114(mass_velocity, resistance):
    flow = gas_flow().isothermal_flow(P1, RHO1, mass_velocity, resistance)
    p2 = flow["outlet_pressure"]
    # The equation as printed, with R T / Mw from the gas constant.
    left = P1 ** 2 - p2 ** 2
    right = mass_velocity ** 2 * (R_UNIVERSAL * T_K / MW) * (
        resistance + 2.0 * math.log(P1 / p2)
    )
    assert left == pytest.approx(right, rel=1e-11)
    assert flow["pressure_drop"] == pytest.approx(P1 - p2, rel=1e-11)
    assert p2 == pytest.approx(solve_p2(P1, RT_M, mass_velocity, resistance), rel=1e-11)


def test_hand_calculation():
    # G = 243.5 kg/m2.s (2.0 kg/s in 4 in STD), N = 32.5314 (200 m, f = 0.016633).
    # a = G^2 / (rho1 p1) = 59292.25 / 2825079 = 0.0209878
    # Without the ln term: p2 = p1 sqrt(1 - a N) = 500000 * sqrt(0.317237)
    #                         = 281619 Pa
    # 1st pass with it:    1 - a (N + 2 ln(500000 / 281619)) = 0.293141, p2 = 270712
    # 2nd pass:            1 - a (N + 2 ln(500000 / 270713)) = 0.291483, p2 = 269946
    # converged:           p2 = 269886 Pa, a drop of 230114 Pa (46 % of p1).
    flow = gas_flow().isothermal_flow(P1, RHO1, 243.5, 32.5314)
    assert flow["outlet_pressure"] == pytest.approx(269886.0, abs=1.0)
    assert flow["pressure_drop"] == pytest.approx(230114.0, abs=1.0)


def test_parts_add_up_and_friction_is_at_the_average_density():
    # Perry, p. 6-23: the logarithmic term is the acceleration of the gas, and
    # the first term "is equivalent to the calculation of frictional losses
    # using the density evaluated at the average pressure (p1 + p2)/2".
    mass_velocity, resistance = 243.5, 32.5314
    flow = gas_flow().isothermal_flow(P1, RHO1, mass_velocity, resistance)
    p2 = flow["outlet_pressure"]
    rho_average = 0.5 * (P1 + p2) / RT_M
    assert flow["friction_dp"] == pytest.approx(
        resistance * mass_velocity ** 2 / (2.0 * rho_average), rel=1e-12
    )
    assert flow["acceleration_dp"] == pytest.approx(
        mass_velocity ** 2 / rho_average * math.log(P1 / p2), rel=1e-12
    )
    assert flow["friction_dp"] + flow["acceleration_dp"] == pytest.approx(
        flow["pressure_drop"], rel=1e-12
    )
    assert flow["density_ratio"] == pytest.approx(RHO1 / rho_average, rel=1e-12)
    assert flow["outlet_density"] == pytest.approx(p2 / RT_M, rel=1e-12)
    assert flow["outlet_velocity"] == pytest.approx(mass_velocity * RT_M / p2, rel=1e-12)
    assert flow["inlet_velocity"] == pytest.approx(mass_velocity / RHO1, rel=1e-12)


def test_small_drop_limit_is_the_constant_density_formula():
    # Constant density: dp = N G^2 / (2 rho1). To first order the isothermal
    # drop is that times 1 + dp / (2 p1) + a, a = G^2 / (rho1 p1).
    mass_velocity = 30.0
    a = mass_velocity ** 2 / (RHO1 * P1)
    for drop_ratio, low, high in [(5e-3, 1.0025, 1.0033), (1e-4, 1.0003, 1.0004), (1e-7, 1.0003, 1.0004)]:
        resistance = drop_ratio * P1 * 2.0 * RHO1 / mass_velocity ** 2
        constant_density = resistance * mass_velocity ** 2 / (2.0 * RHO1)
        assert constant_density == pytest.approx(drop_ratio * P1, rel=1e-12)
        ratio = gas_flow().isothermal_flow(P1, RHO1, mass_velocity, resistance)["pressure_drop"] / constant_density
        assert low < ratio < high
        assert ratio == pytest.approx(1.0 + drop_ratio / 2.0 + a, abs=5e-5)
    # ... and with the velocity small as well, the two are the same number.
    resistance = 1e-6 * P1 * 2.0 * RHO1 / 0.01 ** 2
    drop = gas_flow().isothermal_flow(P1, RHO1, 0.01, resistance)["pressure_drop"]
    assert drop == pytest.approx(1e-6 * P1, rel=1e-6)


def test_no_flow_and_no_resistance_give_no_drop():
    for mass_velocity, resistance in [(0.0, 30.0), (100.0, 0.0), (0.0, 0.0)]:
        flow = gas_flow().isothermal_flow(P1, RHO1, mass_velocity, resistance)
        assert flow["pressure_drop"] == 0.0
        assert flow["outlet_pressure"] == P1
    assert gas_flow().isothermal_max_resistance(P1, RHO1, 0.0) == math.inf


def test_limit_is_perrys_maximum_mass_flux():
    # Perry, p. 6-23: "a maximum mass flux Gmax = p2 sqrt(Mw/(RT)) and a
    # corresponding exit velocity V2,max = sqrt(RT/Mw)".
    mass_velocity = 243.5
    n_max = gas_flow().isothermal_max_resistance(P1, RHO1, mass_velocity)
    # By hand: a = 0.0209878, 1/a - 1 + ln(a) = 47.6467 - 1 - 3.86381 = 42.7829
    assert n_max == pytest.approx(42.7829, abs=2e-3)
    flow = gas_flow().isothermal_flow(P1, RHO1, mass_velocity, n_max * (1.0 - 1e-12))
    limiting_velocity = math.sqrt(RT_M)                     # 297.478 m/s
    assert flow["limiting_velocity"] == pytest.approx(limiting_velocity, rel=1e-12)
    assert flow["outlet_velocity"] == pytest.approx(limiting_velocity, rel=1e-5)
    assert flow["outlet_pressure"] == pytest.approx(mass_velocity / math.sqrt(1.0 / RT_M), rel=1e-5)
    assert flow["limiting_outlet_pressure"] == pytest.approx(mass_velocity * limiting_velocity, rel=1e-12)
    # The outlet velocity never passes the limit on the way there.
    for fraction in (0.2, 0.6, 0.9, 0.99, 0.9999):
        partial = gas_flow().isothermal_flow(P1, RHO1, mass_velocity, n_max * fraction)
        assert partial["outlet_velocity"] < limiting_velocity
        assert partial["outlet_pressure"] > partial["limiting_outlet_pressure"]


def test_flow_above_the_limit_is_refused():
    mass_velocity = 243.5
    n_max = gas_flow().isothermal_max_resistance(P1, RHO1, mass_velocity)
    with pytest.raises(ValueError, match="choked"):
        gas_flow().isothermal_flow(P1, RHO1, mass_velocity, n_max * 1.001)
    # An inlet velocity at or above sqrt(RT/Mw) has no answer either.
    with pytest.raises(ValueError, match="choked"):
        gas_flow().isothermal_flow(P1, RHO1, RHO1 * math.sqrt(RT_M), 1.0)
    with pytest.raises(ValueError, match="choked"):
        gas_flow().isothermal_flow(P1, RHO1, 3.0 * RHO1 * math.sqrt(RT_M), 1.0)


def test_choked_mass_velocity_against_a_scan_of_the_equation():
    # The largest G for which Eq. (6-114) has a root p2 in (0, p1), found by
    # scanning p2 / p1 on a grid, with no use of the closed form.
    resistance = 32.5314

    def has_root(mass_velocity):
        return any(
            P1 ** 2 * (1.0 - x * x) - mass_velocity ** 2 * RT_M * (resistance - 2.0 * math.log(x)) >= 0.0
            for x in (i / 5000.0 for i in range(1, 5000))
        )

    low, high = 100.0, 500.0
    assert has_root(low) and not has_root(high)
    for _ in range(40):
        middle = 0.5 * (low + high)
        if has_root(middle):
            low = middle
        else:
            high = middle
    g_max = gas_flow().isothermal_choked_mass_velocity(P1, RHO1, resistance)
    assert g_max == pytest.approx(low, rel=1e-6)                 # 275.777 kg/m2.s
    assert gas_flow().isothermal_max_resistance(P1, RHO1, g_max) == pytest.approx(resistance, rel=1e-9)
    # No pipe at all: the limit is the inlet velocity itself reaching sqrt(RT/Mw).
    assert gas_flow().isothermal_choked_mass_velocity(P1, RHO1, 0.0) == pytest.approx(
        RHO1 * math.sqrt(RT_M), rel=1e-9
    )


def test_outlet_pressure_is_never_negative_or_complex():
    solved = refused = 0
    for i in range(0, 61):
        mass_velocity = 1680.0 * 10 ** (-4.0 + i / 12.0)       # up to the limit and past it
        for resistance in (0.0, 1e-3, 0.5, 7.0, 60.0, 4000.0, 1e7):
            try:
                flow = gas_flow().isothermal_flow(P1, RHO1, mass_velocity, resistance)
            except ValueError as error:
                assert "choked" in str(error)
                refused += 1
                continue
            solved += 1
            for value in flow.values():
                assert isinstance(value, float) and not math.isnan(value)
            assert 0.0 < flow["outlet_pressure"] <= P1
            assert 0.0 <= flow["pressure_drop"] < P1
            assert flow["outlet_velocity"] <= flow["limiting_velocity"] * (1.0 + 1e-9)
            assert flow["friction_dp"] >= 0.0 and flow["acceleration_dp"] >= 0.0
    assert solved > 100 and refused > 100


@pytest.mark.parametrize("arguments", [
    (0.0, RHO1, 10.0, 1.0), (-P1, RHO1, 10.0, 1.0), (P1, 0.0, 10.0, 1.0),
    (P1, RHO1, -10.0, 1.0), (P1, RHO1, 10.0, -1.0), (P1, RHO1, float("nan"), 1.0),
    (float("inf"), RHO1, 10.0, 1.0),
])
def test_inputs_that_are_not_positive_numbers_are_refused(arguments):
    with pytest.raises(ValueError, match="must be a finite number"):
        gas_flow().isothermal_flow(*arguments)


def test_crane_example_4_18_natural_gas_pipe_line():
    # Crane TP-410M (metric edition), Example 4-18, p. 4-11: a natural gas
    # line of 333.6 mm bore, 160 km long, 90 bar absolute in, 20 bar absolute
    # out, 4 C (T = 273 + 4 = 277 in the book), Sg = M(gas)/M(air) = 20.1/29 =
    # 0.693, f = 0.0128 (Darcy). Crane's answer, by the Simplified
    # Compressible Flow formula (the same equation without the ln term):
    # q'h = 122 400 m3/h at MSC (1.013 25 bar and 15 C, Crane's nomenclature
    # page), 2.938 million m3/d.
    # Here: N = f L / D = 0.0128 * 160000 / 0.3336 = 6139.09; the ln term adds
    # 2 ln(90/20) = 3.008 to it, 0.049 %, so the flow is 0.024 % lower.
    molar_mass = 0.693 * 29.0e-3
    temperature = 277.0
    p1, p2_book = 90.0e5, 20.0e5
    rho1 = p1 * molar_mass / (R_UNIVERSAL * temperature)
    rho_msc = 101325.0 * molar_mass / (R_UNIVERSAL * 288.15)
    area = math.pi / 4.0 * 0.3336 ** 2
    resistance = 0.0128 * 160.0e3 / 0.3336

    def outlet_pressure(q_msc_per_hour):
        mass_velocity = q_msc_per_hour / 3600.0 * rho_msc / area
        return gas_flow().isothermal_flow(p1, rho1, mass_velocity, resistance)["outlet_pressure"]

    # At the book's flow the outlet is at the book's 20 bar (20.14: the flow
    # is printed to four figures, and p2 is sensitive to it at this end).
    assert outlet_pressure(122400.0) == pytest.approx(p2_book, rel=0.01)
    # The flow that gives exactly 20 bar is the book's, within 0.05 %.
    low, high = 120000.0, 123400.0
    for _ in range(60):
        middle = 0.5 * (low + high)
        if outlet_pressure(middle) > p2_book:
            low = middle
        else:
            high = middle
    assert low == pytest.approx(122400.0, rel=5e-4)             # 122 446 m3/h
    assert low * 24.0 / 1.0e6 == pytest.approx(2.938, abs=0.002)


def test_crane_example_4_18_with_the_engines_friction_factor():
    # The same line through the engine's pipe calculation, at the book's flow
    # and viscosity (0.011 cP): Re = 1.003e7 (book: 9.986e6), f = 0.01284 by
    # Colebrook-White for the engine's carbon steel (book: 0.0128 from a
    # chart). The outlet comes to 19.5 bar against the book's 20. The default
    # calculation gives a drop of 42.9 bar where the book has 70.
    molar_mass = 0.693 * 29.0e-3
    rho1 = 90.0e5 * molar_mass / (R_UNIVERSAL * 277.0)
    rho_msc = 101325.0 * molar_mass / (R_UNIVERSAL * 288.15)
    spec = PipelineEngine().fit(
        density=Density(rho1, "kg/m3"), viscosity=Viscosity(0.011, "cP"),
        mass_flowrate=MassFlowRate(122400.0 / 3600.0 * rho_msc, "kg/s"),
        internal_diameter=Diameter(333.6, "mm"), length=Length(160, "km"),
        inlet_pressure=Pressure(90, "bar"), gas_flow="isothermal",
    )
    pipe = Pipe("L", internal_diameter=Diameter(333.6, "mm"), length=Length(160, "km"))
    calc = spec._pipe_calculation(pipe, None)
    assert calc["reynolds"].value == pytest.approx(9.986e6, rel=0.01)
    assert calc["friction_factor"].value == pytest.approx(0.0128, abs=1e-4)
    assert calc["pressure_drop"].to("Pa").value == pytest.approx(42.9e5, rel=0.005)
    rated = gas_flow().gas_flow_calculation(spec, calc)
    assert rated["gas_flow"]["outlet_pressure_Pa"] == pytest.approx(20.0e5, rel=0.03)
    assert rated["pressure_drop"].to("Pa").value == pytest.approx(70.0e5, rel=0.01)


# ----------------------------------------------------------------------------
# PipelineEngine: fit(gas_flow="isothermal")
# ----------------------------------------------------------------------------

# kg/s, length m, default drop Pa, isothermal drop Pa: the second from an
# independent script written before the option (fixed-point iteration of
# Eq. (6-114) with the friction factor of the default calculation).
NITROGEN_CASES = [
    (0.8, 200.0, 28202.73, 29153.54),
    (1.5, 100.0, 48377.41, 51693.95),
    (2.0, 200.0, 170713.81, 230161.47),
]


@pytest.mark.parametrize("kg_s, length_m, default_pa, isothermal_pa", NITROGEN_CASES)
def test_nitrogen_cases(kg_s, length_m, default_pa, isothermal_pa):
    default = run_default(kg_s, length_m)
    gas = run(kg_s, length_m, gas_flow="isothermal")
    assert default.total_pressure_drop_Pa == pytest.approx(default_pa, abs=0.01)
    assert gas.total_pressure_drop_Pa == pytest.approx(isothermal_pa, abs=0.01)

    # The same by hand, from the pipe data: Re = G D / mu, the Colebrook
    # friction factor of Perry Eq. (6-38), N = f L / D, then Eq. (6-114).
    mass_velocity = kg_s / AREA
    viscosity = nitrogen().viscosity().value                  # Pa.s
    reynolds = mass_velocity * D_4IN_STD / viscosity
    roughness = get_roughness("CS").value * 1.0e-3               # 0.045 mm
    darcy = colebrook_darcy(reynolds, roughness / D_4IN_STD)
    p2 = solve_p2(P1, RT_M, mass_velocity, darcy * length_m / D_4IN_STD)
    # The package's Colebrook has 2.51 where Perry prints 4 * 1.256 = 5.024 / 2,
    # a difference of 1e-4 in f; the drop follows it.
    assert gas.total_pressure_drop_Pa == pytest.approx(P1 - p2, rel=3e-4)
    # With the engine's own friction factor the two agree to rounding.
    p2 = solve_p2(P1, RT_M, mass_velocity, gas.friction_factor.value * length_m / D_4IN_STD)
    assert gas.total_pressure_drop_Pa == pytest.approx(P1 - p2, rel=1e-9)
    assert gas.results["summary"]["gas_flow"]["outlet_pressure_Pa"] == pytest.approx(p2, rel=1e-9)


def test_small_drop_agrees_with_the_default_calculation():
    # 0.25 kg/s through 190 m: the default drop is 2857 Pa, 0.57 % of 5 bar.
    default = run_default(0.25, 190.0)
    gas = run(0.25, 190.0, gas_flow="isothermal")
    assert default.total_pressure_drop_Pa / P1 == pytest.approx(0.0057, abs=1e-4)
    ratio = gas.total_pressure_drop_Pa / default.total_pressure_drop_Pa
    assert 1.0028 < ratio < 1.0034                                 # 1.00321
    # A tenth of the flow: 0.006 % of the inlet pressure, and the same drop.
    default = run_default(0.02, 190.0)
    gas = run(0.02, 190.0, gas_flow="isothermal")
    assert gas.total_pressure_drop_Pa == pytest.approx(default.total_pressure_drop_Pa, rel=5e-5)


def test_results_carry_the_gas_numbers():
    default = run_default(2.0, 200.0)
    gas = run(2.0, 200.0, gas_flow="isothermal")
    summary = gas.results["summary"]
    numbers = summary["gas_flow"]
    component = gas.results["components"][0]

    assert numbers["model"] == "isothermal"
    assert numbers["inlet_pressure_Pa"] == P1
    assert numbers["pressure_drop_Pa"] == summary["total_pressure_drop_Pa"] == component["total_dp"]
    assert numbers["outlet_pressure_Pa"] == P1 - numbers["pressure_drop_Pa"]
    assert numbers["constant_density_pressure_drop_Pa"] == default.total_pressure_drop_Pa
    assert numbers["fittings_dp_Pa"] == 0.0 and numbers["elevation_dp_Pa"] == 0.0
    assert numbers["friction_dp_Pa"] + numbers["acceleration_dp_Pa"] == pytest.approx(
        numbers["pressure_drop_Pa"], rel=1e-12
    )
    assert numbers["inlet_density_kg_m3"] == pytest.approx(RHO1, rel=1e-9)
    assert numbers["outlet_density_kg_m3"] == pytest.approx(numbers["outlet_pressure_Pa"] / RT_M, rel=1e-9)
    assert numbers["inlet_velocity_m_s"] == pytest.approx(2.0 / (RHO1 * AREA), rel=1e-9)   # 43.10 m/s
    assert numbers["outlet_velocity_m_s"] == pytest.approx(
        2.0 * RT_M / (numbers["outlet_pressure_Pa"] * AREA), rel=1e-9                      # 79.86 m/s
    )
    assert numbers["limiting_velocity_m_s"] == pytest.approx(math.sqrt(RT_M), rel=1e-9)
    assert numbers["resistance"] < numbers["max_resistance"]

    assert component["major_dp"].to("Pa").value == numbers["friction_dp_Pa"]
    assert component["minor_dp"].to("Pa").value == 0.0
    assert component["acceleration_dp"].to("Pa").value == numbers["acceleration_dp_Pa"]
    assert component["inlet_pressure"].to("Pa").value == P1
    assert component["outlet_pressure"].to("Pa").value == numbers["outlet_pressure_Pa"]

    # Velocity, Reynolds number and friction factor are those of the default
    # calculation: the inlet velocity, and Re = G D / mu, which is the same
    # along the pipe, so one friction factor serves all of it.
    assert gas.velocity.value == default.velocity.value
    assert gas.reynolds.value == default.reynolds.value
    assert gas.friction_factor.value == default.friction_factor.value
    assert gas.total_pressure_drop.to("Pa").value == numbers["pressure_drop_Pa"]
    with contextlib.redirect_stdout(io.StringIO()):
        gas.summary()
        gas.detailed_summary()


def fittings():
    return [Fitting("standard_elbow_90_deg", quantity=2), Fitting("gate_valve")]


def test_fittings_enter_as_their_k_added_to_the_pipe_resistance():
    # Perry, p. 6-24: fitting losses "may be added to the velocity head loss
    # N = 4fL/DH using the same velocity head loss values as for
    # incompressible flow". 1.5 kg/s, 100 m, two elbows (K = 0.9 each, above
    # their Le/D loss) and a gate valve (K = 0.15, above 8 f = 0.133):
    # N = f L / D + 1.95.
    default = run_default(1.5, 100.0, fittings=fittings())
    gas = run(1.5, 100.0, fittings=fittings(), gas_flow="isothermal")
    numbers = gas.results["summary"]["gas_flow"]
    darcy = gas.friction_factor.value
    resistance = darcy * 100.0 / D_4IN_STD + 2 * 0.9 + 0.15
    assert numbers["resistance"] == pytest.approx(resistance, rel=1e-9)
    p2 = solve_p2(P1, RT_M, 1.5 / AREA, resistance)
    assert gas.total_pressure_drop_Pa == pytest.approx(P1 - p2, rel=1e-9)

    # Friction and fittings share the N term in proportion, each being the
    # default loss at the density of the average pressure.
    factor = 2.0 * P1 / (P1 + p2)
    default_component = default.results["components"][0]
    component = gas.results["components"][0]
    assert component["major_dp"].to("Pa").value == pytest.approx(
        default_component["major_dp"].to("Pa").value * factor, rel=1e-9
    )
    assert component["minor_dp"].to("Pa").value == pytest.approx(
        default_component["minor_dp"].to("Pa").value * factor, rel=1e-9
    )
    assert numbers["fittings_dp_Pa"] / numbers["friction_dp_Pa"] == pytest.approx(
        1.95 / (darcy * 100.0 / D_4IN_STD), rel=1e-9
    )
    losses, default_losses = component["fitting_losses"], default_component["fitting_losses"]
    assert [x["fitting_type"] for x in losses] == ["standard_elbow_90_deg", "gate_valve"]
    for loss, default_loss in zip(losses, default_losses):
        assert loss["dp_Pa"] == pytest.approx(default_loss["dp_Pa"] * factor, rel=1e-9)
        assert loss["fitting_method"] == default_loss["fitting_method"] == "K"
        assert loss["k_factor"] == default_loss["k_factor"]
    assert sum(x["dp_Pa"] for x in losses) == pytest.approx(numbers["fittings_dp_Pa"], rel=1e-12)
    # The default results were not touched by the scaling.
    assert sum(x["dp_Pa"] for x in default_losses) == default_component["minor_dp"].to("Pa").value


def test_fittings_count_like_the_pipe_length_of_the_same_resistance():
    # Only N enters the equation: 1.95 velocity heads of fittings are worth
    # 1.95 D / f metres of pipe, and the bare pipe that much longer has the
    # same outlet pressure.
    gas = run(1.5, 100.0, fittings=fittings(), gas_flow="isothermal")
    default = run_default(1.5, 100.0, fittings=fittings())
    assert gas.total_pressure_drop_Pa > 1.07 * default.total_pressure_drop_Pa
    extra = 1.95 * D_4IN_STD / gas.friction_factor.value          # about 11.8 m
    assert extra == pytest.approx(11.8, abs=0.1)
    longer = run(1.5, 100.0 + extra, gas_flow="isothermal")
    assert longer.total_pressure_drop_Pa == pytest.approx(gas.total_pressure_drop_Pa, rel=1e-9)
    # At a small drop the fittings cost what the default calculation says.
    default = run_default(0.02, 1.0, fittings=fittings())
    gas = run(0.02, 1.0, fittings=fittings(), gas_flow="isothermal")
    assert gas.results["components"][0]["minor_dp"].to("Pa").value == pytest.approx(
        default.results["components"][0]["minor_dp"].to("Pa").value, rel=1e-4
    )


def line(rise_m):
    pipe = Pipe("L", nominal_diameter=Diameter(4, "in"), length=Length(200, "m"))
    pipe.start_node = Node("a", elevation=0.0)
    pipe.end_node = Node("b", elevation=rise_m)
    return pipe


def test_static_head_is_the_default_one_added_to_the_isothermal_drop():
    # Eq. (6-114) is for a horizontal pipe (Crane, p. 1-8, assumption 7). The
    # engine's static head at the inlet density is added as it is:
    # 5.650158 * 9.80665 * 30 = 1662.3 Pa for a 30 m rise.
    level = run(2.0, 200.0, gas_flow="isothermal")
    for rise, head in [(30.0, RHO1 * G0 * 30.0), (-30.0, 0.0)]:
        default = run_default(2.0, 200.0, pipe=line(rise))
        gas = run(2.0, 200.0, pipe=line(rise), gas_flow="isothermal")
        numbers = gas.results["summary"]["gas_flow"]
        assert default.results["components"][0]["elevation_dp"].to("Pa").value == pytest.approx(head, rel=1e-9)
        assert numbers["elevation_dp_Pa"] == pytest.approx(head, rel=1e-9)
        assert gas.results["components"][0]["elevation_dp"].to("Pa").value == numbers["elevation_dp_Pa"]
        assert gas.total_pressure_drop_Pa == pytest.approx(level.total_pressure_drop_Pa + head, rel=1e-12)
        assert numbers["outlet_pressure_Pa"] == pytest.approx(P1 - gas.total_pressure_drop_Pa, rel=1e-12)
    assert RHO1 * G0 * 30.0 == pytest.approx(1662.3, abs=0.1)


def test_flow_the_pipe_cannot_pass_is_refused():
    # 200 m of 4 in at 5 bar: N = 32.4, the limit is 276.4 kg/m2.s = 2.27 kg/s.
    gas = run(2.2, 200.0, gas_flow="isothermal")
    numbers = gas.results["summary"]["gas_flow"]
    assert numbers["outlet_pressure_Pa"] > 0.0
    assert numbers["outlet_velocity_m_s"] < numbers["limiting_velocity_m_s"]
    g_max = gas_flow().isothermal_choked_mass_velocity(P1, RHO1, numbers["resistance"])
    assert g_max * AREA == pytest.approx(2.27, abs=0.01)
    for kg_s in (2.4, 2.6, 30.0):
        with pytest.raises(ValueError, match=r"cannot pass this flow.*choked"):
            run(kg_s, 200.0, gas_flow="isothermal")
        # The default calculation still answers, as before.
        assert run_default(kg_s, 200.0).total_pressure_drop_Pa > 0.0


def test_inlet_pressure_is_the_fluids_or_the_one_given():
    reference = run(1.5, 100.0, gas_flow="isothermal")
    # The fluid's own pressure given again, in another unit: the same result.
    for specs in ({"inlet_pressure": Pressure(5, "bar")}, {"p_in": Pressure(500, "kPa")}, {"pin": 5.0e5}):
        gas = run(1.5, 100.0, gas_flow="isothermal", **specs)
        assert gas.total_pressure_drop_Pa == reference.total_pressure_drop_Pa
    # A different one contradicts the fluid, whose density is at 5 bar.
    with pytest.raises(ValueError, match="is not the pressure of the fluid"):
        run(1.5, 100.0, gas_flow="isothermal", inlet_pressure=Pressure(6, "bar"))
    # A density given for the inlet pressure is used with that pressure; the
    # state of the fluid component then does not matter (here 1 atm).
    state = nitrogen()
    loose = Nitrogen(temperature=Temperature(25, "C"))
    gas = run(
        1.5, 100.0, fluid=loose, density=state.density(), viscosity=state.viscosity(),
        inlet_pressure=Pressure(5, "bar"), gas_flow="isothermal",
    )
    assert gas.total_pressure_drop_Pa == pytest.approx(reference.total_pressure_drop_Pa, rel=1e-12)
    assert gas.results["summary"]["gas_flow"]["inlet_pressure_Pa"] == P1


def test_inlet_pressure_not_known_is_refused():
    # A density with no pressure to go with it: nothing to take R T / Mw from.
    state = nitrogen()
    with pytest.raises(ValueError, match="needs the inlet pressure"):
        run(1.5, 100.0, density=state.density(), viscosity=state.viscosity(), gas_flow="isothermal")
    spec = engine(1.5, 100.0, density=Density(RHO1, "kg/m3"), gas_flow="isothermal")
    spec.data.pop("fluid")
    spec.data["viscosity"] = state.viscosity()
    pipe = Pipe("L", nominal_diameter=Diameter(4, "in"), length=Length(100, "m"))
    calc = spec._pipe_calculation(pipe, None)
    with pytest.raises(ValueError, match="needs the inlet pressure"):
        gas_flow().gas_flow_calculation(spec, calc)
    # Given, the calculation needs no fluid component at all.
    spec.data["inlet_pressure"] = Pressure(5, "bar")
    rated = gas_flow().gas_flow_calculation(spec, calc)
    reference = run(1.5, 100.0, gas_flow="isothermal")
    assert rated["pressure_drop"].to("Pa").value == pytest.approx(reference.total_pressure_drop_Pa, rel=1e-9)
    assert rated["gas_flow"]["outlet_pressure_Pa"] == pytest.approx(P1 - reference.total_pressure_drop_Pa, rel=1e-9)
    # ... and leaves the default result as it was.
    assert calc["pressure_drop"].to("Pa").value == pytest.approx(48377.41, abs=0.01)
    assert "gas_flow" not in calc and "acceleration_dp" not in calc


def test_liquid_is_refused():
    water = Water(temperature=Temperature(25, "C"), pressure=Pressure(5, "bar"))
    with pytest.raises(ValueError, match="is for a gas"):
        run(1.5, 100.0, fluid=water, gas_flow="isothermal")


def test_fit_checks_the_option():
    assert engine(1.5, 100.0, gas_flow=" Isothermal ").data["gas_flow"] == "isothermal"
    assert "gas_flow" not in engine(1.5, 100.0).data
    assert engine(1.5, 100.0, gas_flow=None).data["gas_flow"] is None
    with pytest.raises(ValueError, match=r"gas_flow must be None or one of \['isothermal'\]"):
        engine(1.5, 100.0, gas_flow="adiabatic")
    with pytest.raises(ValueError, match="Hazen-Williams"):
        engine(1.5, 100.0, gas_flow="isothermal", method="hazen_williams")
    with pytest.raises(ValueError, match="sizing is not covered"):
        PipelineEngine().fit(
            fluid=nitrogen(), mass_flowrate=MassFlowRate(1.5, "kg/s"), length=Length(100, "m"),
            gas_flow="isothermal",
        )
    network = PipelineNetwork.series("line")
    network.add(Pipe("L", nominal_diameter=Diameter(4, "in"), length=Length(100, "m")))
    with pytest.raises(ValueError, match="a network is not covered"):
        PipelineEngine().fit(
            fluid=nitrogen(), mass_flowrate=MassFlowRate(1.5, "kg/s"), network=network,
            gas_flow="isothermal",
        )
    # A pipe that has its size is rated on it.
    pipe = Pipe("L", nominal_diameter=Diameter(4, "in"), length=Length(100, "m"))
    with contextlib.redirect_stdout(io.StringIO()):
        gas = PipelineEngine().fit(
            fluid=nitrogen(), mass_flowrate=MassFlowRate(1.5, "kg/s"), pipe=pipe,
            gas_flow="isothermal",
        ).run()
    assert gas.total_pressure_drop_Pa == pytest.approx(51693.95, abs=0.01)


# ----------------------------------------------------------------------------
# The default calculation: unchanged, with a warning for a gas above 10 %
# ----------------------------------------------------------------------------

def test_default_calculation_is_the_same_object_and_numbers():
    spec = engine(2.0, 200.0)
    pipe = Pipe("L", nominal_diameter=Diameter(4, "in"), length=Length(200, "m"))
    calc = spec._pipe_calculation(pipe, None)
    before = dict(calc)
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", UserWarning)
        assert gas_flow().gas_flow_calculation(spec, calc) is calc
    assert calc == before
    result = run_default(2.0, 200.0)
    assert result.total_pressure_drop_Pa == calc["pressure_drop"].to("Pa").value
    assert "gas_flow" not in result.results["summary"]
    assert set(result.results["components"][0]) == {
        "type", "name", "length", "diameter", "nominal_diameter", "velocity", "reynolds",
        "friction_factor", "major_dp", "minor_dp", "elevation_dp", "fitting_losses", "total_dp",
    }
    assert run_default(2.0, 200.0, gas_flow=None).total_pressure_drop_Pa == result.total_pressure_drop_Pa


def test_default_calculation_warns_for_a_gas_above_ten_percent():
    # 2.0 kg/s through 200 m: 170 714 Pa by the default calculation, 34 % of
    # the 5 bar inlet, where the isothermal drop is 230 161 Pa.
    with pytest.warns(UserWarning, match=r"more than 10 % of its inlet pressure.*gas_flow='isothermal'"):
        result = run(2.0, 200.0)
    assert result.total_pressure_drop_Pa == pytest.approx(170713.81, abs=0.01)
    assert result.total_pressure_drop_Pa == run_default(2.0, 200.0).total_pressure_drop_Pa
    # An inlet pressure given to fit() is the one compared with: 48 377 Pa is
    # 9.7 % of the fluid's 5 bar, 12 % of 4 bar.
    with pytest.warns(UserWarning, match="gas_flow='isothermal'"):
        run(1.5, 100.0, inlet_pressure=Pressure(4, "bar"))


def test_default_calculation_does_not_warn_otherwise():
    state = nitrogen()
    water = Water(temperature=Temperature(25, "C"), pressure=Pressure(5, "bar"))
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        # A gas below 10 %: 5.6 % and 9.7 % of the inlet pressure.
        assert run(0.8, 200.0).total_pressure_drop_Pa == pytest.approx(28202.73, abs=0.01)
        assert run(1.5, 100.0).total_pressure_drop_Pa == pytest.approx(48377.41, abs=0.01)
        # A liquid, whatever the drop (more than half of its 5 bar here).
        assert run(60.0, 200.0, fluid=water).total_pressure_drop_Pa > 0.5 * P1
        # A gas whose density was given: the pressure it belongs to is not
        # known, and is not guessed from the fluid component.
        run(2.0, 200.0, density=state.density(), viscosity=state.viscosity())
        # ... unless the inlet pressure is given and the drop is below 10 % of it.
        run(2.0, 200.0, density=state.density(), viscosity=state.viscosity(),
            inlet_pressure=Pressure(50, "bar"))
        # With the option the drop is the isothermal one and nothing warns.
        run(2.0, 200.0, gas_flow="isothermal")
