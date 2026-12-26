"""Regression tests for heat exchanger convergence reporting and crashes.

The U iteration called a 30% step converged, its verdict never reached the
result, warnings raised inside it were thrown away, every design run reported
status "UNKNOWN", and the phase-change exchangers either crashed or reported
zero pressure drop because they read a velocity keyword nobody passes.
"""

import contextlib
import io

import pytest

from processpi.components import Benzene, Water
from processpi.equipment.heatexchangers import HeatExchangerEngine
from processpi.equipment.heatexchangers.condenser import CondenserHX
from processpi.equipment.heatexchangers.shell_and_tube import ShellAndTubeHX
from processpi.streams import MaterialStream
from processpi.units import (
    HeatTransferCoefficient,
    MassFlowRate,
    Pressure,
    Temperature,
)


def _quiet(fn, *args, **kwargs):
    with contextlib.redirect_stdout(io.StringIO()):
        return fn(*args, **kwargs)


_DOCS_U = HeatTransferCoefficient(575, "W/m2K")


def _benzene_cooler(U=_DOCS_U, **extra):
    """The benzene cooler from docs/examples/equipment/heatexchanger.

    U is passed as specified_U, the design basis: the area is sized at it and
    U is not iterated. Pass U=None to size from the assumed-U table and iterate.
    """
    if U is not None:
        extra["specified_U"] = U
    hot_in = MaterialStream("hot_in", component=Benzene(),
                            temperature=Temperature(90, "C"),
                            mass_flow=MassFlowRate(21000, "kg/h"))
    hot_out = MaterialStream("hot_out", component=Benzene(),
                             temperature=Temperature(30, "C"))
    cold_in = MaterialStream("cold_in", component=Water(),
                             temperature=Temperature(15, "C"),
                             mass_flow=MassFlowRate(60500, "kg/h"))
    cold_out = MaterialStream("cold_out", component=Water())
    engine = HeatExchangerEngine(method="kern")
    engine.fit(hot_in=hot_in, hot_out=hot_out, cold_in=cold_in, cold_out=cold_out,
               shell_dp=Pressure(1, "bar"), tube_dp=Pressure(1, "bar"),
               mode="design", **extra)
    return engine


def _phase_change_engine(hx_type, cold_kg_s=10, **extra):
    hot_in = MaterialStream("hot_in", component=Water(),
                            temperature=Temperature(120, "C"),
                            pressure=Pressure(2, "bar"),
                            mass_flow=MassFlowRate(3, "kg/s"), phase="vapor")
    cold_in = MaterialStream("cold_in", component=Water(),
                             temperature=Temperature(25, "C"),
                             pressure=Pressure(2, "bar"),
                             mass_flow=MassFlowRate(cold_kg_s, "kg/s"))
    engine = HeatExchangerEngine(method="kern")
    engine.fit(hot_in=hot_in, cold_in=cold_in, hx_type=hx_type, mode="design",
               orientation="horizontal", **extra)
    return engine


# The condenser cases condense 3 kg/s at 2.1 MJ/kg, 6.3 MW. With the 10 kg/s
# of water the other cases use, the water would leave at
# 25 + 6.3e6 / (10 x 4190) = 175 C, above the 120 C it is condensing against.
# The condenser used to clip that in silence; since 35c8ef2 it refuses the
# energy balance ("thermally infeasible"), rightly. 20 kg/s takes the same duty
# to 25 + 6.3e6 / (20 x 4190) = 100 C, under the steam.
_CONDENSER_WATER_KG_S = 20


# A condenser whose vapour really is slow in the shell. Two tests below need a
# shell velocity under its band on every pass. They used the 120 C, 2 bar
# condenser above, which was under the 10-30 m/s vapour band only because
# Water returned the liquid's density for steam: at 942.63 kg/m3 the 3 kg/s
# crossed the shell at 0.14 m/s. With the vapour's density (1.10 kg/m3) that
# steam is too fast for the smallest shell that holds the bundle, the shell is
# opened up until it is inside the band (16.94 m/s) and no pass violates it.
#
# This one is slow with the true vapour density: 0.5 kg/s of steam at 10 bar
# (saturation 179.9 C, latent heat 2.01 MJ/kg in IAPWS-95) heating 46 kg/s of
# pressurised water from 168 C, as in a feedwater heater. The vapour is dense,
#   rho = P M / (R T) = 1.0e6 x 0.018015 / (8.3145 x 453.15) = 4.78 kg/m3,
# and the small temperature difference (about 9 K) asks for a large bundle,
# so the smallest shell that holds it leaves the steam a few m/s.
def _slow_vapour_condenser():
    hot_in = MaterialStream("hot_in", component=Water(),
                            temperature=Temperature(180, "C"),
                            pressure=Pressure(10, "bar"),
                            mass_flow=MassFlowRate(0.5, "kg/s"), phase="vapor")
    cold_in = MaterialStream("cold_in", component=Water(),
                             temperature=Temperature(168, "C"),
                             pressure=Pressure(20, "bar"),
                             mass_flow=MassFlowRate(46, "kg/s"), phase="liquid")
    engine = HeatExchangerEngine(method="kern")
    engine.fit(hot_in=hot_in, cold_in=cold_in, hx_type="condenser", mode="design",
               orientation="horizontal", condensation_mode="total",
               condensing_side="shell", latent_heat=2.0e6)
    return engine


def _assert_slow_vapour(data):
    """The premise of the fixture: a vapour's density, and a shell velocity
    under the vapour band."""
    assert data["property_basis"]["hot"]["phase"] == "vapor"
    assert data["property_basis"]["hot"]["density_kg_m3"] == pytest.approx(4.78, abs=0.01)
    assert tuple(data["shell_velocity_band"]) == (10.0, 30.0)
    shell_velocity = float(getattr(data["shell_velocity"], "value", data["shell_velocity"]))
    assert 0.0 < shell_velocity < 10.0


def test_condenser_refuses_a_coolant_that_would_leave_hotter_than_the_vapour():
    """The 10 kg/s these condenser cases used before 35c8ef2."""
    engine = _phase_change_engine(
        "condenser", condensation_mode="total", condensing_side="shell",
        latent_heat=2.1e6)
    with pytest.raises(ValueError, match="thermally infeasible"):
        _quiet(engine.run)


def test_results_before_run_raises():
    engine = _benzene_cooler()
    with pytest.raises(RuntimeError):
        engine.results()


def test_condenser_uses_component_latent_heat_when_not_specified(monkeypatch):
    """An omitted latent_heat should use the base component-property resolver."""
    condenser = CondenserHX()
    monkeypatch.setattr(
        condenser, "_latent_heat_for_energy_balance", lambda: 394000.0
    )
    assert condenser._latent_heat_j_kg() == pytest.approx(394000.0)


def test_condenser_still_requires_latent_heat_when_unavailable():
    condenser = CondenserHX()
    with pytest.raises(ValueError, match="component with latent-heat data"):
        condenser._latent_heat_j_kg()


@pytest.mark.parametrize("latent_heat", [0.0, 1e-35, 0.5, -1.0])
def test_condenser_rejects_negligible_latent_heat(latent_heat):
    condenser = CondenserHX(latent_heat=latent_heat)
    with pytest.raises(ValueError, match="physically negligible"):
        condenser._latent_heat_j_kg()


def test_results_after_run_are_returned():
    engine = _benzene_cooler()
    _quiet(engine.run)
    assert engine.results() is not None


def test_convergence_tolerance_is_honoured():
    """From the tabulated U the first step is about 25% out and the second about
    11%; a 15% tolerance stops at the second pass, a 1% one goes on.

    The iteration only runs without specified_U (a specified U is the design basis).
    """
    loose = _quiet(_benzene_cooler(U=None, u_tolerance_percent=15.0).run).data
    assert loose["converged"] is True
    assert len(loose["convergence_history"]) == 2
    assert loose["convergence_history"][0] > 15.0 > loose["convergence_history"][1]

    tight = _quiet(_benzene_cooler(U=None, u_tolerance_percent=1.0).run).data
    assert tight["converged"] is True
    assert len(tight["convergence_history"]) > 2
    assert tight["convergence_history"][-1] < 1.0
    assert not any("cycles between tube counts" in w for w in tight["warnings"])
    # The settled area is within 5% of what its own U requires.
    assert tight["status"] == "MARGINAL"


def test_failed_convergence_reaches_the_status():
    data = _quiet(_benzene_cooler(U=None, u_tolerance_percent=1.0, max_u_iterations=2).run).data
    assert data["converged"] is False
    assert data["status"] == "FAILED_CONVERGENCE"
    assert any("CONVERGENCE_WARNING" in w for w in data["warnings"])


def test_design_status_is_never_unknown():
    for tolerance in (1.0, 5.0, 30.0):
        data = _quiet(_benzene_cooler(u_tolerance_percent=tolerance).run).data
        assert data["status"] != "UNKNOWN"
        assert data["status"] is not None


def test_warnings_raised_inside_the_iteration_survive(monkeypatch):
    """The hydraulic and convergence warnings are raised during _iterate_U.

    The cooler's own HYDRAULIC_WARNING came from its first pass (shell velocity
    0.462 m/s, where the reported one is 0.503 m/s) and is no longer carried
    once warnings are kept per pass, so a probe raised by `_check_velocities`
    on every pass stands in for a hydraulic warning of the final geometry.
    """
    original = ShellAndTubeHX._check_velocities

    def probed(self, *args, **kwargs):
        self._warn_with_category("HYDRAULIC_WARNING", "probe raised on the final pass")
        return original(self, *args, **kwargs)

    monkeypatch.setattr(ShellAndTubeHX, "_check_velocities", probed)
    data = _quiet(_benzene_cooler(u_tolerance_percent=1.0, max_u_iterations=2).run).data
    categories = {w.split("]")[0].lstrip("[") for w in data["warnings"] if w.startswith("[")}
    assert "[HYDRAULIC_WARNING] probe raised on the final pass" in data["warnings"]
    assert "CONVERGENCE_WARNING" in categories


def test_feasibility_flags_reflect_the_design_that_was_produced():
    """Design mode reported nothing, so every flag defaulted to True."""
    hot_in = MaterialStream("hot_in", component=Water(),
                            temperature=Temperature(95, "C"),
                            mass_flow=MassFlowRate(12, "kg/s"))
    hot_out = MaterialStream("hot_out", component=Water(),
                             temperature=Temperature(65, "C"))
    cold_in = MaterialStream("cold_in", component=Water(),
                             temperature=Temperature(25, "C"),
                             mass_flow=MassFlowRate(18, "kg/s"))
    engine = HeatExchangerEngine(method="kern")
    # Water on both sides ties the side scoring; the tie now puts the larger
    # flow (the cold water) in the tubes. This case was calibrated with the hot
    # water in the tubes, where the tie used to go.
    engine.fit(hot_in=hot_in, hot_out=hot_out, cold_in=cold_in, mode="design",
               force_hot_in_tubes=True)

    data = _quiet(engine.run).data
    summary = data.get("feasibility_summary", {})
    for key in ("thermal_ok", "hydraulic_ok", "pressure_drop_ok"):
        assert isinstance(summary.get(key), bool)

    # This duty overruns the shell-side pressure drop limit, and the warning says
    # so, so the flag and the status must say so too.
    assert any("pressure drop" in w.lower() for w in data["warnings"])
    assert summary["pressure_drop_ok"] is False
    assert data["status"] == "PRESSURE_DROP_FAILURE"


@pytest.mark.parametrize(
    "hx_type,extra",
    [
        ("condenser", {"condensation_mode": "total", "condensing_side": "shell",
                       "latent_heat": 2.1e6, "cold_kg_s": _CONDENSER_WATER_KG_S}),
        ("evaporator", {"boiling_side": "shell", "latent_heat": 2.25e6}),
        ("reboiler", {"boiling_side": "shell", "latent_heat": 2.25e6}),
    ],
)
def test_phase_change_exchangers_run_and_report_pressure_drop(hx_type, extra):
    """They read v_tube/v_shell now, and no longer drop the shell diameter."""
    data = _quiet(_phase_change_engine(hx_type, **extra).run).data

    tube_dp = float(getattr(data["tube_dp"], "value", data["tube_dp"]))
    shell_dp = float(getattr(data["shell_dp"], "value", data["shell_dp"]))
    tube_velocity = float(getattr(data["tube_velocity"], "value", data["tube_velocity"]))

    assert tube_velocity > 0
    assert tube_dp > 0
    assert shell_dp > 0
    # A dropped shell diameter forced a 1e-6 m baffle spacing and so a baffle
    # count in the hundreds of thousands.
    assert shell_dp < 1e7


def test_specified_outlet_that_breaks_the_balance_is_reported():
    """A supplied outlet used to be dropped in silence."""
    hot_in = MaterialStream("hot_in", component=Water(),
                            temperature=Temperature(95, "C"),
                            mass_flow=MassFlowRate(12, "kg/s"))
    hot_out = MaterialStream("hot_out", component=Water(),
                             temperature=Temperature(65, "C"))
    cold_in = MaterialStream("cold_in", component=Water(),
                             temperature=Temperature(25, "C"),
                             mass_flow=MassFlowRate(18, "kg/s"))
    # Far from anything the energy balance can produce.
    cold_out = MaterialStream("cold_out", component=Water(),
                              temperature=Temperature(90, "C"))
    engine = HeatExchangerEngine(method="kern")
    engine.fit(hot_in=hot_in, hot_out=hot_out, cold_in=cold_in, cold_out=cold_out,
               mode="design")

    data = _quiet(engine.run).data
    assert any("BALANCE_WARNING" in w for w in data["warnings"])


def _benzene_condenser(**extra):
    """The benzene condenser from docs/examples/equipment/heatexchanger."""
    hot_in = MaterialStream("benzene_vapor_in", component=Benzene(), phase="vapor",
                            temperature=Temperature(95, "C"), pressure=Pressure(1.2, "bar"),
                            mass_flow=MassFlowRate(12000, "kg/h"))
    hot_out = MaterialStream("benzene_liquid_out", component=Benzene(), phase="liquid",
                             temperature=Temperature(95, "C"))
    cold_in = MaterialStream("cw_in", component=Water(), phase="liquid",
                             temperature=Temperature(30, "C"), pressure=Pressure(1, "bar"),
                             mass_flow=MassFlowRate(50000, "kg/h"))
    cold_out = MaterialStream("cw_out", component=Water())
    engine = HeatExchangerEngine(method="bell_delaware")
    engine.fit(hx_type="condenser", hot_in=hot_in, hot_out=hot_out, cold_in=cold_in,
               cold_out=cold_out, latent_heat=394000,
               shell_dp=Pressure(0.5, "bar"), tube_dp=Pressure(0.5, "bar"),
               orientation="horizontal", mode="design", **extra)
    return engine


def _cycling_cooler():
    """The benzene cooler at 31 000 kg/h benzene and 92 000 kg/h water, sized
    from the tabulated U: its tube count goes 344, 292, 268, 256, 268 and
    then round 256/268 for ever. (The benzene condenser cycled between 192
    and 280 tubes while its vapour density was the 25 C liquid one; it no
    longer cycles. Nor does the cooler at 27 000 and 80 000 kg/h used here
    before, which went round 212/216/224: since 4c54b3b takes the Sieder-Tate
    mu_w from the component its U is lower and it settles on 224 tubes.)"""
    hot_in = MaterialStream("hot_in", component=Benzene(),
                            temperature=Temperature(90, "C"),
                            mass_flow=MassFlowRate(31000, "kg/h"))
    hot_out = MaterialStream("hot_out", component=Benzene(),
                             temperature=Temperature(30, "C"))
    cold_in = MaterialStream("cold_in", component=Water(),
                             temperature=Temperature(15, "C"),
                             mass_flow=MassFlowRate(92000, "kg/h"))
    cold_out = MaterialStream("cold_out", component=Water())
    engine = HeatExchangerEngine(method="kern")
    engine.fit(hot_in=hot_in, hot_out=hot_out, cold_in=cold_in, cold_out=cold_out,
               shell_dp=Pressure(1, "bar"), tube_dp=Pressure(1, "bar"), mode="design")
    return engine


def test_a_cycle_between_tube_counts_settles_on_the_smallest_adequate_one():
    """The tube count is a step function of U, so this case cycles between
    tube counts for ever; it used to run out of iterations."""
    data = _quiet(_cycling_cooler().run).data
    # The case does cycle: the last tube count was seen two passes before.
    counts = [key[0] for key in data["geometry_history"]]
    assert counts == [344, 292, 268, 256, 268]
    assert data["converged"] is True
    assert data["status"] != "FAILED_CONVERGENCE"
    assert any("cycles between tube counts [256, 268]" in w for w in data["warnings"])
    # The smaller of the two has the area its own U requires.
    assert data["tube_count"] == 256
    # It settled on one of the cycling counts, and one with the area its own U
    # requires.
    assert data["tube_count"] in {key[0] for key in data["geometry_history"]}
    assert data["feasibility_summary"]["thermal_ok"] is True


def test_hydraulic_violation_does_not_block_convergence():
    """This condenser sits outside its velocity band on every pass. The loop used
    to `continue` past the convergence test and report FAILED_CONVERGENCE while
    the U error fell to 0.26%."""
    # The 120 C, 2 bar condenser this used is no longer outside its band (see
    # _slow_vapour_condenser). It was, on each of its 4 passes, with the U
    # error falling 20.07, 6.62, 2.12, 0.85 %.
    data = _quiet(_slow_vapour_condenser().run).data
    _assert_slow_vapour(data)
    # It is still outside its shell velocity band on every pass.
    assert len(data["convergence_history"]) > 1
    assert data["optimization_actions"].count("hydraulic_violation:['shell_velocity']") == len(
        data["convergence_history"])
    assert data["converged"] is True
    assert data["convergence_history"][-1] < 1.0
    assert data["status"] != "FAILED_CONVERGENCE"

    # Convergence is numerical, not engineering feasibility. When the only
    # failed constraint is hydraulic, that failure must not be hidden by the
    # thermal area assessment (for example, OVERSIZED).
    feasibility = data["feasibility_summary"]
    if (feasibility["thermal_ok"] and feasibility["pressure_drop_ok"]
            and not feasibility["hydraulic_ok"]):
        assert data["status"] == "HYDRAULIC_LIMITED"


def test_shell_is_never_smaller_than_the_bundle():
    """Shrinking the shell to raise the shell velocity had no floor, so this
    condenser got a 0.58 m shell round a 0.69 m bundle and every geometry was
    then rejected for tube packing."""
    # The 120 C, 2 bar condenser this used no longer wants a smaller shell
    # (see _slow_vapour_condenser): its shell is now about twice its bundle.
    data = _quiet(_slow_vapour_condenser().run).data
    _assert_slow_vapour(data)
    from types import SimpleNamespace

    from processpi.equipment.heatexchangers.shell_and_tube import ShellAndTubeHX

    tube_od = float(getattr(data["tube_od"], "value", data["tube_od"]))
    shell = float(getattr(data["shell_diameter"], "value", data["shell_diameter"]))
    bundle = ShellAndTubeHX._calculate_bundle_diameter(
        SimpleNamespace(specs={}), data["tube_count"], tube_od, data["tube_passes"], "triangular"
    )
    # The case still wants a smaller shell: its shell velocity is under the
    # band even in the smallest shell that holds the bundle.
    shell_velocity = float(getattr(data["shell_velocity"], "value", data["shell_velocity"]))
    assert shell_velocity < data["shell_velocity_band"][0]
    assert shell > bundle


def test_every_geometry_rejected_reports_failed_convergence(monkeypatch):
    """With no pass reaching the U test, the warning used to index an empty
    history and raise IndexError."""
    from processpi.equipment.heatexchangers.shell_and_tube import ShellAndTubeHX

    monkeypatch.setattr(ShellAndTubeHX, "_validate_bundle_geometry",
                        lambda self, geometry: (False, "rejected for the test"))
    engine = _benzene_cooler(max_u_iterations=3)
    with pytest.raises(Exception) as excinfo:
        _quiet(engine.run)
    assert not isinstance(excinfo.value, IndexError)


@pytest.mark.parametrize("relaxation", [0.0, -0.5, 1.5])
def test_relaxation_outside_its_range_is_rejected(relaxation):
    with pytest.raises(ValueError, match="u_relaxation"):
        _quiet(_benzene_cooler(u_relaxation=relaxation).run)


def test_relaxation_is_configurable():
    fast = _quiet(_benzene_cooler(U=None, u_relaxation=0.8).run).data
    slow = _quiet(_benzene_cooler(U=None, u_relaxation=0.4).run).data
    assert fast["converged"] and slow["converged"]
    assert len(fast["convergence_history"]) < len(slow["convergence_history"])


def test_user_u_is_the_design_basis_and_the_geometry_settles():
    """With a user U the area is sized at it on every pass, so the loop stops as
    soon as the geometry repeats. It used to run on until the cycle rule
    reported a "cycle" of a single tube count."""
    data = _quiet(_benzene_cooler(u_tolerance_percent=1.0).run).data
    history = data["convergence_history"]
    assert data["converged"] is True
    assert data["status"] != "FAILED_CONVERGENCE"
    # The last two passes have the same geometry, hence the same U_calc and
    # the same deviation from the user's U; there is no third.
    assert len(history) >= 2
    assert history[-1] == pytest.approx(history[-2], rel=1e-12)
    assert not any("cycles between tube counts" in w for w in data["warnings"])
    # The reported error is U_calc against the user's U.
    u_calc = data["U_calculated"].to("W/m2K").value
    assert history[-1] == pytest.approx(abs(u_calc - 575.0) / 575.0 * 100.0, rel=1e-9)


def test_relaxation_does_not_move_a_user_u_design():
    fast = _quiet(_benzene_cooler(u_relaxation=0.8).run).data
    slow = _quiet(_benzene_cooler(u_relaxation=0.4).run).data
    assert fast["tube_count"] == slow["tube_count"]
    assert fast["convergence_history"] == slow["convergence_history"]
