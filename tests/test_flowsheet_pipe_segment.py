"""
PipeSegment, the flowsheet unit for a line between two units: its pressure
drop against the PipelineEngine it calls, against a hand calculation and
against Perry's isothermal gas equation; the outlet stream; elevation;
warnings and refusals; the unit in a Flowsheet and in a recycle loop.

The unit is reached as ``equipment.PipeSegment`` so that each test fails on
its own where it does not exist.
"""

import warnings
from math import log, log10, pi, sqrt

import pytest

import processpi.equipment as equipment
from processpi.components import Benzene, Mixture, Nitrogen, Toluene, Water
from processpi.constants import R_UNIVERSAL
from processpi.equipment.base import Equipment
from processpi.integration.flowsheet import Flowsheet
from processpi.pipelines import Fitting, Pipe, PipelineEngine
from processpi.pipelines.base import PipelineBase
from processpi.pipelines.network import Node
from processpi.streams import MaterialStream
from processpi.units import (
    Density, Diameter, Length, MassFlowRate, MolarFlowRate, Pressure, Temperature,
)

G0 = 9.80665                  # standard gravity, m/s2 (Perry's 8th ed., Table 1-14, p. 1-20)
BTX_HALF = {Benzene: 0.5, Toluene: 0.5}

# NPS 4, schedule 40, in the module's ASME B36.10M table: 114.3 mm outside
# diameter, 6.02 mm wall.
BORE_4IN_S40 = (114.3 - 2 * 6.02) / 1000.0        # m
# The module's roughness for carbon steel ("CS"), mm.
ROUGHNESS_CS_MM = 0.045
# The module's K for a standard 90 degree elbow (its Le/D of 30 gives less
# here, so the K loss is the one counted).
K_ELBOW = 0.9


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------
def state(composition, t_c, pressure, phase):
    t = Temperature(t_c, "C")
    if len(composition) == 1:
        (cls,) = composition
        return cls(temperature=t, pressure=pressure, phase=phase)
    return Mixture(composition, temperature=t, pressure=pressure, phase=phase)


def stream(composition, t_c, pressure, phase, kg_s=10.0, name="feed"):
    return MaterialStream(name, component=state(composition, t_c, pressure, phase),
                          temperature=Temperature(t_c, "C"), pressure=pressure,
                          mass_flow=MassFlowRate(kg_s, "kg/s"), phase=phase)


def run(unit, feed):
    out = MaterialStream("out")
    unit.connect_inlet("in", feed)
    unit.connect_outlet("out", out)
    return unit.simulate(), out


def water(kg_s=10.0, t_c=25.0, bar=3.0):
    return stream({Water: 1.0}, t_c, Pressure(bar, "bar"), "liquid", kg_s)


def line_4in(**kwargs):
    kwargs.setdefault("nominal_diameter", Diameter(4, "in"))
    kwargs.setdefault("schedule", "40")
    kwargs.setdefault("length", Length(100, "m"))
    return equipment.PipeSegment("L-101", **kwargs)


def elbows(n=4):
    return [Fitting("standard_elbow_90_deg", quantity=n)]


def colebrook_fanning(reynolds, relative_roughness):
    """
    Fanning friction factor from the Colebrook formula, Perry's 8th ed.,
    Eq. (6-38), p. 6-11:  1/sqrt(f) = -4 log10[eps/(3.7 D) + 1.256/(Re sqrt(f))].
    """
    f = 0.005
    for _ in range(200):
        f_new = (-4.0 * log10(relative_roughness / 3.7 + 1.256 / (reynolds * sqrt(f)))) ** -2
        if abs(f_new - f) < 1e-15:
            return f_new
        f = f_new
    raise AssertionError("Colebrook iteration did not settle")


# ---------------------------------------------------------------------------
# The pressure drop
# ---------------------------------------------------------------------------
def test_pressure_drop_is_the_pipeline_engines():
    # The same line and fluid given to PipelineEngine the usual way (a fluid
    # component at the stream's state): every number is the engine's.
    data, _ = run(line_4in(fittings=elbows()), water())

    fluid = state({Water: 1.0}, 25.0, Pressure(3, "bar"), "liquid")
    results = PipelineEngine().fit(
        fluid=fluid, mass_flowrate=MassFlowRate(10, "kg/s"),
        nominal_diameter=Diameter(4, "in"), schedule="40", length=Length(100, "m"),
        fittings=elbows(),
    ).run()
    summary, pipe = results.results["summary"], results.results["components"][0]

    assert data["pressure_drop"].value == summary["total_pressure_drop_Pa"]
    assert data["friction_pressure_drop"].value == pipe["major_dp"].value
    assert data["fittings_pressure_drop"].value == pipe["minor_dp"].value
    assert data["elevation_pressure_drop"].value == pipe["elevation_dp"].value == 0.0
    assert data["velocity"].value == summary["velocity"]
    assert data["reynolds_number"] == summary["reynolds"].value
    assert data["friction_factor"] == summary["friction_factor"].value
    assert data["internal_diameter"].value == summary["calculated_diameter_m"]
    assert data["volumetric_flow"].value == summary["flow_m3s"]
    assert data["head_loss_m"] == summary["total_head_m"]
    assert data["fitting_losses"] == pipe["fitting_losses"]


def test_pressure_drop_by_hand():
    # Water at 25 C, 10 kg/s, 100 m of NPS 4 schedule 40 carbon steel with four
    # standard 90 degree elbows, the outlet 5 m above the inlet.
    #
    # Perry's Chemical Engineers' Handbook, 8th ed., Eq. (6-90), p. 6-16, for
    # a line of one diameter (V1 = V2):
    #     p1 - p2 = rho g (z2 - z1) + K rho V^2 / 2
    # where a straight pipe has K = 4 f L / D (same page), f the Fanning
    # friction factor of Eq. (6-38), and Re = D V rho / mu, Eq. (6-33).
    fluid = state({Water: 1.0}, 25.0, Pressure(3, "bar"), "liquid")
    rho = fluid.density().value                      # 994.679 kg/m3
    mu = fluid.viscosity().value                     # 9.1253e-4 Pa s
    d = BORE_4IN_S40                                 # 0.10226 m
    v = 10.0 / (rho * pi * d * d / 4.0)              # 1.2241 m/s
    reynolds = d * v * rho / mu                      # 136 445
    f = colebrook_fanning(reynolds, ROUGHNESS_CS_MM / 1000.0 / d)      # 0.0048238
    head = rho * v * v / 2.0                         # 745.22 Pa
    friction = 4.0 * f * 100.0 / d * head            # 14 061.5 Pa
    fittings = 4 * K_ELBOW * head                    # 2 682.8 Pa
    elevation = rho * G0 * 5.0                       # 48 772.3 Pa
    assert friction == pytest.approx(14061.5, abs=0.1)
    assert fittings == pytest.approx(2682.8, abs=0.1)
    assert elevation == pytest.approx(48772.3, abs=0.1)

    data, _ = run(line_4in(fittings=elbows(), elevation_change=Length(5, "m")), water())

    assert data["density"].value == rho
    assert data["viscosity"].value == mu
    assert data["internal_diameter"].value == pytest.approx(d, rel=1e-12)
    assert data["nominal_diameter"].to("in").original_value == pytest.approx(4.0)
    assert data["length"].value == 100.0
    assert data["velocity"].value == pytest.approx(v, rel=1e-12)
    assert data["reynolds_number"] == pytest.approx(reynolds, rel=1e-12)
    assert data["fittings_pressure_drop"].value == pytest.approx(fittings, rel=1e-12)
    assert data["elevation_pressure_drop"].value == pytest.approx(elevation, rel=1e-12)
    # The friction factor reported is Darcy's, four times Fanning's (Perry
    # p. 6-10). The package solves the Colebrook equation in Darcy's form with
    # 2.51, which is 1.255 in Fanning's form where Perry prints 1.256; that
    # rounding is 0.01 % of f here (9.5e-5).
    assert data["friction_factor"] == pytest.approx(4.0 * f, rel=2e-4)
    assert data["friction_pressure_drop"].value == pytest.approx(friction, rel=2e-4)
    assert data["pressure_drop"].value == pytest.approx(friction + fittings + elevation, rel=5e-5)
    assert data["pressure_drop"].value == pytest.approx(65516.6, abs=2.0)
    assert data["pressure_drop_ratio"] == pytest.approx(data["pressure_drop"].value / 3.0e5, rel=1e-12)
    assert data["head_loss_m"] == pytest.approx(data["pressure_drop"].value / (rho * G0), rel=1e-12)


def test_internal_diameter_is_used_as_given():
    line = equipment.PipeSegment("L-1", internal_diameter=Diameter(50, "mm"), length=Length(20, "m"))
    data, _ = run(line, water(kg_s=2.0))
    rho = data["density"].value
    assert data["internal_diameter"].value == pytest.approx(0.05)
    assert data["nominal_diameter"] is None
    assert data["velocity"].value == pytest.approx(2.0 / (rho * pi * 0.05 ** 2 / 4.0), rel=1e-12)


def test_a_pipe_and_the_keywords_describe_the_same_line():
    by_keywords, _ = run(line_4in(fittings=elbows(), material="SS"), water())
    pipe = Pipe("line", nominal_diameter=Diameter(4, "in"), schedule="40", material="SS",
                length=Length(100, "m"))
    by_pipe, _ = run(equipment.PipeSegment("L-101", pipe, fittings=elbows()), water())
    assert by_pipe["pressure_drop"].value == by_keywords["pressure_drop"].value
    assert by_pipe["friction_factor"] == by_keywords["friction_factor"]
    # Stainless steel is smoother than carbon steel in the module's table.
    carbon_steel, _ = run(line_4in(fittings=elbows()), water())
    assert by_pipe["friction_pressure_drop"].value < carbon_steel["friction_pressure_drop"].value


def test_the_pipe_and_fittings_given_are_not_changed():
    # The engine writes the fittings and the size to the pipe it rates and the
    # bore to each fitting; the unit hands it copies.
    pipe = Pipe("line", nominal_diameter=Diameter(4, "in"), schedule="40", length=Length(100, "m"))
    fittings = elbows()
    line = equipment.PipeSegment("L-101", pipe, fittings=fittings, elevation_change=3.0)
    first, _ = run(line, water())
    assert not hasattr(pipe, "fittings")
    assert pipe.start_node is None and pipe.end_node is None
    assert fittings[0].diameter is None
    assert line.pipe is pipe
    # So a second run gives the same answer.
    assert line.simulate()["pressure_drop"].value == first["pressure_drop"].value


def test_a_mixture_is_rated_with_its_own_density_and_viscosity():
    p = Pressure(4, "bar")
    feed = stream(BTX_HALF, 40.0, p, "liquid", kg_s=8.0)
    data, out = run(line_4in(fittings=elbows()), feed)

    mixture = state(BTX_HALF, 40.0, p, "liquid")
    rho, mu = mixture.density().value, mixture.viscosity().value
    assert data["density"].value == rho
    assert data["viscosity"].value == mu
    results = PipelineEngine().fit(
        density=mixture.density(), viscosity=mixture.viscosity(), fluid=mixture,
        mass_flowrate=MassFlowRate(8, "kg/s"), nominal_diameter=Diameter(4, "in"), schedule="40",
        length=Length(100, "m"), fittings=elbows(),
    ).run()
    assert data["pressure_drop"].value == pytest.approx(
        results.results["summary"]["total_pressure_drop_Pa"], rel=1e-12)
    assert out.components == pytest.approx({"Benzene": 0.5, "Toluene": 0.5})


# ---------------------------------------------------------------------------
# The outlet stream
# ---------------------------------------------------------------------------
def test_the_outlet_is_the_inlet_at_a_lower_pressure():
    feed = water(kg_s=10.0, t_c=60.0, bar=3.0)
    data, out = run(line_4in(fittings=elbows()), feed)

    dp = data["pressure_drop"].value
    assert dp > 0
    assert out.pressure.value == 3.0e5 - dp
    assert data["pressure"].value == out.pressure.value
    assert data["inlet_pressure"].value == 3.0e5
    assert out.pressure.original_unit == "bar"               # the inlet's unit
    # Enthalpies in the package do not depend on pressure: same temperature.
    assert out.temperature.value == feed.temperature.value
    assert data["temperature"].value == feed.temperature.value
    assert out.phase == "liquid" and data["phase"] == "liquid"
    assert out.mass_flow().value == pytest.approx(10.0, rel=1e-12)
    assert out.molar_flow().value == pytest.approx(10.0e3 / float(Water().molecular_weight), rel=1e-12)
    assert out.components == {"Water": 1.0}
    # The outlet's component is at the outlet's state.
    assert out.component.pressure.value == out.pressure.value
    assert out.component.temperature.value == feed.temperature.value
    # The inlet is left as it was.
    assert feed.pressure.value == 3.0e5
    assert feed.mass_flow().value == 10.0


def test_a_stream_given_by_molar_flow():
    t, p = Temperature(25, "C"), Pressure(3, "bar")
    feed = MaterialStream("feed", component=Water(temperature=t, pressure=p, phase="liquid"),
                          temperature=t, pressure=p, molar_flow=MolarFlowRate(500, "mol/s"),
                          phase="liquid")
    data, out = run(line_4in(), feed)
    kg_s = 500.0 * float(Water().molecular_weight) / 1000.0
    assert data["mass_flow"].value == pytest.approx(kg_s, rel=1e-12)
    by_mass, _ = run(line_4in(), water(kg_s=kg_s))
    assert data["pressure_drop"].value == pytest.approx(by_mass["pressure_drop"].value, rel=1e-12)
    assert out.molar_flow().value == pytest.approx(500.0, rel=1e-12)


def test_a_stream_with_no_flow_keeps_its_pressure():
    # The engine rates a line with no flow at 1e-12 m3/s.
    data, out = run(line_4in(fittings=elbows()), water(kg_s=0.0))
    assert data["pressure_drop"].value < 1e-6
    assert out.pressure.value == pytest.approx(3.0e5, abs=1e-6)
    assert out.mass_flow().value == 0.0


# ---------------------------------------------------------------------------
# Elevation
# ---------------------------------------------------------------------------
def test_a_rise_adds_the_static_head():
    level, _ = run(line_4in(fittings=elbows()), water())
    risen, _ = run(line_4in(fittings=elbows(), elevation_change=Length(12, "m")), water())
    as_number, _ = run(line_4in(fittings=elbows(), elevation_change=12), water())

    rho = level["density"].value
    static_head = rho * G0 * 12.0                    # Perry's Eq. (6-90): rho g (z2 - z1)
    assert risen["elevation_pressure_drop"].value == pytest.approx(static_head, rel=1e-12)
    assert risen["pressure_drop"].value == pytest.approx(level["pressure_drop"].value + static_head,
                                                         rel=1e-12)
    assert risen["friction_pressure_drop"].value == level["friction_pressure_drop"].value
    assert risen["elevation_change_m"] == 12.0 and level["elevation_change_m"] == 0.0
    assert as_number["pressure_drop"].value == risen["pressure_drop"].value


def test_a_falling_line_follows_the_engine_and_warns():
    # The pipeline engine clamps the static head of a falling pipe at zero
    # (Pressure refuses negative values); the sign convention is an open
    # question on varma666/ProcessPi#108. The unit does not settle it: it
    # reports what the engine gives and says so.
    level, _ = run(line_4in(), water())
    with pytest.warns(UserWarning, match="falls 8 m"):
        fallen, _ = run(line_4in(elevation_change=-8.0), water())
    assert fallen["elevation_change_m"] == -8.0
    assert fallen["elevation_pressure_drop"].value == 0.0
    assert fallen["pressure_drop"].value == level["pressure_drop"].value
    assert any("falls 8 m" in text for text in fallen["warnings"])


def test_the_elevations_of_the_pipes_own_nodes_are_used():
    pipe = Pipe("line", nominal_diameter=Diameter(4, "in"), schedule="40", length=Length(100, "m"))
    pipe.start_node, pipe.end_node = Node("A", elevation=2.0), Node("B", elevation=9.0)
    from_nodes, _ = run(equipment.PipeSegment("L-1", pipe), water())
    given, _ = run(line_4in(elevation_change=7.0), water())
    assert from_nodes["elevation_change_m"] == 7.0
    assert from_nodes["pressure_drop"].value == given["pressure_drop"].value
    # elevation_change, when given, replaces them.
    replaced, _ = run(equipment.PipeSegment("L-2", pipe, elevation_change=0.0), water())
    assert replaced["elevation_pressure_drop"].value == 0.0


# ---------------------------------------------------------------------------
# Gas
# ---------------------------------------------------------------------------
def nitrogen(kg_s):
    return stream({Nitrogen: 1.0}, 25.0, Pressure(5, "bar"), "gas", kg_s)


def isothermal_drop(data, kg_s, length_m, p1):
    """
    Pressure drop of an ideal gas at constant temperature in a straight pipe,
    Perry's 8th ed., Eq. (6-114), p. 6-23:
        p1^2 - p2^2 = G^2 (R T / Mw) [4 f L / D + 2 ln(p1 / p2)]
    G the mass velocity, f the Fanning friction factor. R T / Mw is p1 / rho1.
    """
    d = data["internal_diameter"].value
    g = kg_s / (pi * d * d / 4.0)
    f = data["friction_factor"] / 4.0
    rt_m = p1 / data["density"].value
    p2 = p1
    for _ in range(200):
        p2 = sqrt(p1 * p1 - g * g * rt_m * (4.0 * f * length_m / d + 2.0 * log(p1 / p2)))
    return p1 - p2


def test_a_gas_is_rated_at_its_inlet_density():
    with warnings.catch_warnings():
        warnings.simplefilter("error")                # a drop under 10 %: no warning
        data, out = run(line_4in(schedule="STD", length=Length(200, "m")), nitrogen(0.8))

    # The component's gas density is the ideal gas's, p M / (R T).
    ideal = 5.0e5 * float(Nitrogen().molecular_weight) / 1000.0 / (R_UNIVERSAL * 298.15)
    assert data["density"].value == pytest.approx(ideal, rel=1e-9)
    assert data["phase"] == "gas" and out.phase == "gas"
    assert out.temperature.value == 298.15
    d = data["internal_diameter"].value
    v = 0.8 / (data["density"].value * pi * d * d / 4.0)
    assert data["velocity"].value == pytest.approx(v, rel=1e-12)
    # Darcy-Weisbach on the inlet density, with the friction factor reported.
    friction = data["friction_factor"] * 200.0 / d * data["density"].value * v * v / 2.0
    assert data["pressure_drop"].value == pytest.approx(friction, rel=1e-12)
    assert data["pressure_drop_ratio"] == pytest.approx(0.0564, abs=1e-4)
    assert data["warnings"] == []


def test_the_constant_density_drop_of_a_gas_against_perrys_isothermal_equation():
    # How far the constant-density result is from a compressible one. With no
    # acceleration term, Eq. (6-114) gives p1 - p2 = p1 [1 - sqrt(1 - 2 r)],
    # r the constant-density drop over p1; the logarithmic term adds to it.
    p1 = 5.0e5
    small, _ = run(line_4in(schedule="STD", length=Length(200, "m")), nitrogen(0.8))
    exact = isothermal_drop(small, 0.8, 200.0, p1)
    r = small["pressure_drop_ratio"]
    assert exact > p1 * (1.0 - sqrt(1.0 - 2.0 * r)) > small["pressure_drop"].value
    # At a drop of 5.6 % of the inlet pressure the unit is 3.3 % low ...
    assert small["pressure_drop"].value / exact == pytest.approx(0.967, abs=0.001)

    # ... at 9.7 %, just under the limit of the warning, 6.4 % low ...
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        near, _ = run(line_4in(schedule="STD", length=Length(100, "m")), nitrogen(1.5))
    assert near["pressure_drop_ratio"] == pytest.approx(0.0968, abs=1e-4)
    assert near["pressure_drop"].value / isothermal_drop(near, 1.5, 100.0, p1) == pytest.approx(0.936, abs=0.001)

    # ... and at 34 % (a warning) 26 % low.
    with pytest.warns(UserWarning, match="34.1 % of the inlet pressure"):
        large, _ = run(line_4in(schedule="STD", length=Length(200, "m")), nitrogen(2.0))
    assert large["pressure_drop"].value / isothermal_drop(large, 2.0, 200.0, p1) == pytest.approx(0.742, abs=0.001)
    assert any("constant density" in text for text in large["warnings"])


def test_the_gas_warning_starts_above_ten_percent():
    assert equipment.pipe_segment.INCOMPRESSIBLE_PRESSURE_DROP_RATIO == 0.10
    # 1.5 kg/s: 9.7 % (no warning, above); 1.6 kg/s is over 10 %.
    with pytest.warns(UserWarning, match="of the inlet pressure"):
        data, _ = run(line_4in(schedule="STD", length=Length(100, "m")), nitrogen(1.6))
    assert 0.10 < data["pressure_drop_ratio"] < 0.12
    # A liquid with a larger ratio does not get it.
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        liquid, _ = run(line_4in(fittings=elbows(), elevation_change=5.0), water())
    assert liquid["pressure_drop_ratio"] > 0.2


# ---------------------------------------------------------------------------
# Warnings and refusals
# ---------------------------------------------------------------------------
def test_a_liquid_that_would_flash_in_the_line_warns():
    # Water at 99 C boils at 0.98 bar; the line takes it from 1.05 bar to
    # about 0.52 bar.
    hot = water(kg_s=10.0, t_c=99.0, bar=1.05)
    line = equipment.PipeSegment("L-1", nominal_diameter=Diameter(3, "in"), length=Length(100, "m"))
    with pytest.warns(UserWarning, match="would flash in the line"):
        data, out = run(line, hot)
    assert out.pressure.value < 0.6e5
    assert out.phase == "liquid"                      # not modelled: still a liquid
    assert any("would flash" in text for text in data["warnings"])

    # The same line with cold water: nothing to say.
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        cold, _ = run(equipment.PipeSegment("L-2", nominal_diameter=Diameter(3, "in"),
                                            length=Length(100, "m")), water(bar=1.05))
    assert cold["warnings"] == []


def test_an_engine_warning_is_passed_on():
    line = line_4in(fittings=[Fitting("no_such_fitting")])
    with pytest.warns(UserWarning, match="no_such_fitting"):
        data, _ = run(line, water())
    assert any("no_such_fitting" in text for text in data["warnings"])
    assert data["fittings_pressure_drop"].value == 0.0
    assert data["fitting_losses"][0]["fitting_method"] is None


def test_a_two_phase_inlet_is_refused():
    feed = stream(BTX_HALF, 125.0, Pressure(3, "atm"), "liquid", kg_s=8.5)
    wet = MaterialStream("wet")
    valve = equipment.Valve("PV-1", pressure=Pressure(1, "atm"))
    valve.connect_inlet("in", feed)
    valve.connect_outlet("out", wet)
    valve.simulate()
    assert wet.phase == "two-phase"
    with pytest.raises(ValueError, match="two-phase"):
        run(line_4in(), wet)


def test_a_drop_as_large_as_the_inlet_pressure_is_refused():
    line = equipment.PipeSegment("L-1", nominal_diameter=Diameter(1, "in"), length=Length(500, "m"))
    with pytest.raises(ValueError, match="not below the inlet pressure"):
        run(line, water(kg_s=10.0, bar=3.0))


def test_inlet_checks():
    line = line_4in()
    with pytest.raises(ValueError, match="inlet port 'in' is not connected"):
        line.simulate()
    line.connect_inlet("in", water())
    with pytest.raises(ValueError, match="outlet port 'out' is not connected"):
        line.simulate()

    manual = MaterialStream("manual", temperature=Temperature(25, "C"), pressure=Pressure(3, "bar"),
                            density=Density(1000, "kg/m3"), mass_flow=MassFlowRate(1, "kg/s"))
    with pytest.raises(ValueError, match="has no component"):
        run(line_4in(), manual)


def test_argument_checks():
    make = equipment.PipeSegment
    pipe = Pipe("line", nominal_diameter=Diameter(4, "in"), length=Length(10, "m"))

    with pytest.raises(ValueError, match="nominal_diameter or an internal_diameter"):
        make("L", length=Length(10, "m"))
    with pytest.raises(ValueError, match="give the pipe length"):
        make("L", nominal_diameter=Diameter(4, "in"))
    with pytest.raises(ValueError, match="not both"):
        make("L", pipe, length=Length(10, "m"))
    with pytest.raises(ValueError, match="has no diameter"):
        make("L", Pipe("unsized", length=Length(10, "m")))
    with pytest.raises(TypeError, match="must be a processpi.pipelines.Pipe"):
        make("L", Diameter(4, "in"), length=Length(10, "m"))
    with pytest.raises(TypeError, match="Fitting objects"):
        make("L", pipe, fittings=["standard_elbow_90_deg"])
    for bad in ("5 m", True, float("nan")):
        with pytest.raises(TypeError, match="elevation_change"):
            make("L", pipe, elevation_change=bad)
    # The Pipe's own checks apply to the keywords.
    with pytest.raises(ValueError, match="not tabulated"):
        make("L", nominal_diameter=Diameter(4, "in"), schedule="no such", length=Length(10, "m"))
    with pytest.raises(TypeError):
        make("L", nominal_diameter="4 in", length=Length(10, "m"))

    # One fitting may be given on its own.
    single = make("L", pipe, fittings=Fitting("gate_valve"))
    assert len(single.fittings) == 1
    assert list(single.inlets.keys()) == ["in"] and list(single.outlets.keys()) == ["out"]


# ---------------------------------------------------------------------------
# In a flowsheet
# ---------------------------------------------------------------------------
def btx_feed(mol_s=100.0, name="feed"):
    t, p = Temperature(25, "C"), Pressure(1, "atm")
    return MaterialStream(
        name, component=Mixture(BTX_HALF, temperature=t, pressure=p, phase="liquid"),
        temperature=t, pressure=p, molar_flow=MolarFlowRate(mol_s, "mol/s"), phase="liquid",
    )


def transfer_line(name="L-101"):
    return equipment.PipeSegment(
        name, nominal_diameter=Diameter(3, "in"), schedule="40", length=Length(150, "m"),
        fittings=[Fitting("standard_elbow_90_deg", quantity=6), Fitting("gate_valve", quantity=2),
                  Fitting("swing_check_valve")],
        elevation_change=Length(10, "m"),
    )


def test_a_line_between_a_pump_and_a_flash_drum():
    feed = btx_feed()
    pumped, to_drum = MaterialStream("pumped"), MaterialStream("to drum")
    vapor, liquid = MaterialStream("vapor"), MaterialStream("liquid")
    pump = equipment.Pump("P-101", outlet_pressure=Pressure(5, "atm"), efficiency=0.6)
    line = transfer_line()
    drum = equipment.FlashDrum("V-101", temperature=Temperature(140, "C"))

    fs = Flowsheet("Pump, line and flash drum")
    fs.connect(feed, pump, "in")
    fs.connect(pumped, pump, "out", line, "in")
    fs.connect(to_drum, line, "out", drum, "in")
    drum.connect_outlet("vapor", vapor)
    drum.connect_outlet("liquid", liquid)
    fs.run()

    dp = line.data["pressure_drop"].value
    assert dp == pytest.approx(166104.2, abs=0.5)
    assert line.data["elevation_pressure_drop"].value == pytest.approx(
        line.data["density"].value * G0 * 10.0, rel=1e-12)
    assert to_drum.pressure.value == pytest.approx(pumped.pressure.value - dp, rel=1e-12)
    assert to_drum.temperature.value == pumped.temperature.value
    assert drum.data["pressure"].value == pytest.approx(to_drum.pressure.value, rel=1e-12)
    # The line decides the split: at the pump's 5 atm nothing would vaporise
    # at 140 C, at the line's outlet pressure 9 % does.
    assert drum.data["vapor_fraction"] == pytest.approx(0.0906, abs=1e-4)
    direct = equipment.FlashDrum("V-102", temperature=Temperature(140, "C"))
    direct.connect_inlet("in", pumped)
    direct.connect_outlet("vapor", MaterialStream("v"))
    direct.connect_outlet("liquid", MaterialStream("l"))
    direct.simulate()
    assert direct.data["vapor_fraction"] == 0.0
    assert vapor.mass_flow().value + liquid.mass_flow().value == pytest.approx(
        feed.molar_flow().value * float(feed.component.molecular_weight) / 1000.0, rel=1e-9)
    # The engine's own results object is kept for its summaries.
    assert line.pipeline_results.total_pressure_drop.value == pytest.approx(dp, rel=1e-12)


def test_a_recycle_loop_through_a_line():
    # feed + recycle -> mixer -> pump -> line -> splitter -> product, recycle.
    feed = btx_feed()
    mixed, pumped, delivered = MaterialStream("mixed"), MaterialStream("pumped"), MaterialStream("delivered")
    product, recycle = MaterialStream("product"), MaterialStream("recycle")
    mixer = equipment.Mixer("M-101")
    pump = equipment.Pump("P-101", outlet_pressure=Pressure(5, "atm"), efficiency=0.6)
    line = transfer_line()
    splitter = equipment.Splitter("S-101", {"product": 0.75, "recycle": 0.25})

    fs = Flowsheet("Recycle through a line")
    fs.connect(feed, mixer, "in1")
    fs.connect(mixed, mixer, "out", pump, "in")
    fs.connect(pumped, pump, "out", line, "in")
    fs.connect(delivered, line, "out", splitter, "in")
    fs.connect(recycle, splitter, "recycle", mixer, "in2")
    splitter.connect_outlet("product", product)
    report = fs.run()
    assert report["converged"]

    # 100 mol/s in, a quarter of the line's flow returned: 100 / 0.75 in the line.
    assert delivered.molar_flow().value == pytest.approx(100.0 / 0.75, rel=1e-5)
    assert product.molar_flow().value == pytest.approx(100.0, rel=1e-5)
    assert recycle.pressure.value == pytest.approx(
        pumped.pressure.value - line.data["pressure_drop"].value, rel=1e-12)

    # The line's drop at the converged flow, from the engine directly.
    results = PipelineEngine().fit(
        density=line.data["density"], viscosity=line.data["viscosity"], fluid=pumped.component,
        mass_flowrate=line.data["mass_flow"], nominal_diameter=Diameter(3, "in"), schedule="40",
        length=Length(150, "m"),
        fittings=[Fitting("standard_elbow_90_deg", quantity=6), Fitting("gate_valve", quantity=2),
                  Fitting("swing_check_valve")],
    ).run()
    level = results.results["summary"]["total_pressure_drop_Pa"]
    static_head = line.data["density"].value * G0 * 10.0
    assert line.data["pressure_drop"].value == pytest.approx(level + static_head, rel=1e-12)
    # More flow than once through (166.1 kPa): a larger drop.
    assert line.data["pressure_drop"].value > 190.0e3


# ---------------------------------------------------------------------------
# Names
# ---------------------------------------------------------------------------
def test_the_pipeline_pipe_is_still_the_pipeline_class():
    import processpi.pipelines as pipelines

    assert issubclass(equipment.PipeSegment, Equipment)
    assert not issubclass(equipment.PipeSegment, PipelineBase)
    assert "PipeSegment" in equipment.__all__
    # processpi.pipelines.Pipe is unchanged, and processpi.equipment has no
    # class called Pipe to confuse it with.
    assert pipelines.Pipe is Pipe
    assert issubclass(Pipe, PipelineBase) and not issubclass(Pipe, Equipment)
    assert not hasattr(equipment, "Pipe")
    assert not hasattr(pipelines, "PipeSegment")
