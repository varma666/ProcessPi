"""The fluid assignment decides which stream the shell-and-tube model puts in the tubes.

`_assign_fluids_to_sides` scores which fluid belongs in the tubes (fouling,
corrosion, hazard, phase), but the Kern and Bell routines used to model the hot
stream in the tubes whatever it decided. They now take the resolved
(tube, shell) pair, so the tube-side Re, h, velocity, pressure drop and fouling
factor all belong to the stream that is actually in the tubes. An explicit
force_hot_in_tubes / force_cold_in_tubes still overrides the scoring.

The master reference values below were produced by 3e8a241 (upstream master
before this change) with the same inputs.
"""

import contextlib
import io
import math

import pytest

from processpi.components import Benzene, Water
from processpi.equipment.heatexchangers import CondenserHX, HeatExchangerEngine
from processpi.equipment.heatexchangers.shell_and_tube import ShellAndTubeHX
from processpi.equipment.heatexchangers.standards import get_fouling_factor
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


def _value(x):
    return float(getattr(x, "value", x))


def _streams(hot_component, cold_component, hot_t, hot_out_t, cold_t, hot_kg_h, cold_kg_h,
             cold_out_t=None):
    hot_in = MaterialStream("hot_in", component=hot_component(),
                            temperature=Temperature(hot_t, "C"),
                            mass_flow=MassFlowRate(hot_kg_h, "kg/h"))
    hot_out = MaterialStream("hot_out", component=hot_component(),
                             temperature=Temperature(hot_out_t, "C"))
    cold_in = MaterialStream("cold_in", component=cold_component(),
                             temperature=Temperature(cold_t, "C"),
                             mass_flow=MassFlowRate(cold_kg_h, "kg/h"))
    cold_out_kwargs = {"component": cold_component()}
    if cold_out_t is not None:
        cold_out_kwargs["temperature"] = Temperature(cold_out_t, "C")
    cold_out = MaterialStream("cold_out", **cold_out_kwargs)
    return dict(hot_in=hot_in, hot_out=hot_out, cold_in=cold_in, cold_out=cold_out)


def _benzene_cooler(cold_out_t=None):
    """docs/examples benzene cooler: the scoring puts the water (cold) in the tubes."""
    return _streams(Benzene, Water, 90, 30, 15, 21000.0, 60500.0, cold_out_t)


def _water_heats_benzene():
    """Hot water heating benzene. Declared corrosive (`_HOT_WATER_CORROSIVE`),
    the scoring puts the water (hot) in the tubes."""
    return _streams(Water, Benzene, 90, 60, 15, 40000.0, 60000.0)


# Treated water and benzene tie on the side scoring, and a tie puts the larger
# flow (the benzene here) in the tubes. These tests need the scoring to pick the
# hot water, which it did before only because plain water was looked up as
# seawater; a user-declared corrosion level does it honestly.
_HOT_WATER_CORROSIVE = dict(hot_corrosion_level="high")


_DESIGN_SPECS = dict(specified_U=HeatTransferCoefficient(575, "W/m2K"),
                     shell_dp=Pressure(1, "bar"), tube_dp=Pressure(1, "bar"))


def _run(streams, method="kern", mode="design", **specs):
    engine = HeatExchangerEngine(method=method).fit(
        **streams, **dict(_DESIGN_SPECS, mode=mode, **specs)
    )
    return _quiet(engine.run).data


def _hx(streams, **specs):
    return ShellAndTubeHX(method="kern", **streams, **dict(_DESIGN_SPECS, **specs))


def _mu(component, t_k):
    """Liquid viscosity of `component` at `t_k`, from the component itself."""
    return component(temperature=Temperature(t_k, "K"), phase="liquid").viscosity().to("Pa·s").value


def _sieder_tate(data, tube_component, shell_component):
    """(phi_t, phi_s) of a design by hand. Since 4c54b3b the wall viscosity
    that is not given is the component's at the wall temperature, which
    design() takes between the two mean temperatures, weighted by the film
    coefficients: T_w = (h_t T_tube + h_s T_shell) / (h_t + h_s), and
    phi = (mu / mu_w)^0.14 on each side."""
    tube_side = data["assignment"]["tube_side"]
    shell_side = "cold" if tube_side == "hot" else "hot"
    tube, shell = data["property_basis"][tube_side], data["property_basis"][shell_side]
    h_t, h_s = _value(data["h_tube"]), _value(data["h_shell"])
    t_wall = (h_t * tube["temperature_K"] + h_s * shell["temperature_K"]) / (h_t + h_s)
    return ((tube["viscosity_Pa_s"] / _mu(tube_component, t_wall)) ** 0.14,
            (shell["viscosity_Pa_s"] / _mu(shell_component, t_wall)) ** 0.14)


# ----------------------------------------------------------------------------
# When the hot stream ends up in the tubes, nothing moves.
# ----------------------------------------------------------------------------

# 3e8a241, Kern design of `_water_heats_benzene()`.
_MASTER_WATER_HEATS_BENZENE_KERN = {
    "Q": 1394826.7825549562, "LMTD": 35.29904091545207, "tube_count": 312,
    "Area": 55.87008375144088, "U_calculated": 767.5589877633034,
    "h_tube": 4968.716479964737, "h_shell": 1629.1775462954492,
    "tube_velocity": 1.4245578021049645, "shell_velocity": 0.9342485961940565,
    "tube_dp": 35201.061099024926, "shell_dp": 20232.05347274748,
    "re_shell": 18679.152166691878,
}

# 3e8a241, Kern design of `_benzene_cooler()` (which always modelled benzene in
# the tubes there).
_MASTER_BENZENE_COOLER_KERN = {
    "Q": 611559.6187674904, "LMTD": 34.520091803901416, "tube_count": 174,
    "Area": 31.158315938303566, "U_calculated": 662.0909250527172,
    "h_tube": 1300.5797132688929, "h_shell": 6967.053746031809,
    "tube_velocity": 1.1459582271189999, "shell_velocity": 1.3925400262032763,
    "tube_dp": 9900.280984232031, "shell_dp": 56918.24516105351,
    "re_shell": 20848.5869653056,
}


# Values that have moved since 3e8a241 because the physics under them was
# corrected in a later change, not because of the side assignment. Each entry
# names the change. The hot-in-tubes runs must match master in everything else.
_SINCE_MASTER_WATER_HEATS_BENZENE_KERN = {
    # Settled tube passes in the final pressure drop: 35201.061 Pa on master
    # at 4 passes counted as 2.
    # Bundle diameter from Sinnott Table 12.4 for the settled passes (8 here)
    # instead of the 2-pass constants: a larger bundle and shell, a lower shell velocity,
    # and so a new geometry. Master: 312 tubes, 55.870 m2, U 767.56,
    # h_tube 4968.7, h_shell 1629.2, v_tube 1.4246, v_shell 0.93425,
    # shell_dp 20232, Re_s 18679.
    # Textbook Kern shell-side pressure drop in place of the Kern/Bell hybrid.
    # 9f419f2 then made the user's U (575 W/m2K here) the design basis: the
    # area is sized at it instead of at the iterated U_calc. Before: 344 tubes,
    # 61.600 m2, U 683.08, h_tube 4595.4, h_shell 1323.6, v_tube 1.2920,
    # v_shell 0.64038, tube_dp 58688, shell_dp 28160, Re_s 12804.
    # The physical properties are then taken at each side's mean temperature
    # instead of the component's 25 C. Before: Q 1394826.8, LMTD 35.299,
    # 416 tubes, 74.493 m2, U 637.84, h_tube 3947.2, h_shell 1224.1,
    # v_tube 1.0684, v_shell 0.55556, tube_dp 41200, shell_dp 21429, Re_s 11108.
    # 4c54b3b then takes the Sieder-Tate mu_w from the component at the wall
    # temperature where none is given (phi was 1): the heated benzene in the
    # shell gets phi_s = 1.0494 and the cooled water in the tubes
    # phi_t = 0.9880. Same geometry; Kern's h_s is multiplied by phi_s, its
    # shell dP divided by it, and the tube friction divided by phi_t (checked
    # by hand in the test). Before: U 703.6078911295018,
    # h_shell 1263.747978513249, tube_dp 38925.012062292146,
    # shell_dp 21497.523265606316.
    "Q": 1397026.153521924, "LMTD": 35.87291104111817,
    "tube_count": 408, "Area": 73.06087875188423, "U_calculated": 722.5436408296539,
    "h_tube": 6600.169208319926, "h_shell": 1326.1714425691157,
    "tube_velocity": 1.1150147201413836, "shell_velocity": 0.5726266933718321,
    "tube_dp": 39163.624620490744, "shell_dp": 20485.625536711592,
    "re_shell": 13306.71982230708,
}
# What 4c54b3b moved, as it was before (phi = 1).
_BEFORE_WALL_VISCOSITY_WATER_HEATS_BENZENE_KERN = {
    "h_shell": 1263.747978513249, "tube_dp": 38925.012062292146,
    "shell_dp": 21497.523265606316,
}
_SINCE_MASTER_BENZENE_COOLER_KERN = {
    # As above, 6 settled passes. Master: 174 tubes, 31.158 m2, U 662.09,
    # h_tube 1300.6, h_shell 6967.1, v_tube 1.1460, v_shell 1.3925,
    # tube_dp 9900.3 (6 passes counted as 2), shell_dp 56918, Re_s 20849.
    # Textbook Kern shell-side pressure drop in place of the Kern/Bell hybrid.
    # 9f419f2: area sized at the user's U, as above. Before: 168 tubes,
    # 30.084 m2, U 664.36, h_tube 1337.6, h_shell 6110.8, v_tube 1.1869,
    # v_shell 1.0971, tube_dp 31711, shell_dp 91455, Re_s 16426.
    # Properties at the mean temperatures, as above. Before: Q 611559.6,
    # LMTD 34.520, 192 tubes, 34.382 m2, U 619.12, h_tube 1202.1,
    # h_shell 5762.0, v_tube 1.0385, v_shell 0.98594, tube_dp 24719,
    # shell_dp 74830, Re_s 14761.
    # 4c54b3b: mu_w from the component at the wall temperature, as above.
    # The heated water in the shell gets phi_s = 1.0310, the cooled benzene in
    # the tubes phi_t = 0.9512. Before: U 736.727965705766,
    # h_shell 5048.617507203097, tube_dp 48009.84042339958,
    # shell_dp 53000.97287696058.
    "Q": 649112.6188603034, "LMTD": 34.35172388087927,
    "tube_count": 208, "Area": 37.24672250096059, "U_calculated": 739.9765290849642,
    "h_tube": 1683.2043787359137, "h_shell": 5205.212241849697,
    "tube_velocity": 1.3333117830922405, "shell_velocity": 0.8239612591308477,
    "tube_dp": 49252.74973355972, "shell_dp": 51406.48010739582,
    "re_shell": 10942.845213271905,
}
_BEFORE_WALL_VISCOSITY_BENZENE_COOLER_KERN = {
    "h_shell": 5048.617507203097, "tube_dp": 48009.84042339958,
    "shell_dp": 53000.97287696058,
}


def _basis(data, side, m_dot):
    """One side's `property_basis` entry, keyed like `_stream_props`."""
    basis = data["property_basis"][side]
    return {"temperature_K": basis["temperature_K"], "density": basis["density_kg_m3"],
            "viscosity": basis["viscosity_Pa_s"], "cp": basis["cp_J_kgK"],
            "k": basis["k_W_mK"], "m_dot": m_dot}


def _assert_matches(data, reference, since_master=None):
    for key, expected in {**reference, **(since_master or {})}.items():
        assert _value(data[key]) == pytest.approx(expected, rel=1e-12), key


def _assert_moved_by_the_wall_viscosity_only(data, before, phi_t, phi_s, tube_density):
    """The values 4c54b3b moved are the ones before it, corrected by hand:
    Kern's h_s times phi_s, Kern's shell dP over phi_s, and the tube friction
    (the tube dP less its 4 Np rho v^2/2 return losses) over phi_t."""
    assert _value(data["h_shell"]) == pytest.approx(before["h_shell"] * phi_s, rel=1e-9)
    assert _value(data["shell_dp"]) == pytest.approx(before["shell_dp"] / phi_s, rel=1e-9)
    returns = 4.0 * data["tube_passes"] * tube_density * _value(data["tube_velocity"]) ** 2 / 2.0
    friction = before["tube_dp"] - returns
    assert _value(data["tube_dp"]) == pytest.approx(friction / phi_t + returns, rel=1e-9)


def test_scoring_hot_in_tubes_gives_the_master_numbers():
    data = _run(_water_heats_benzene(), **_HOT_WATER_CORROSIVE)
    assert data["assignment"]["tube_side"] == "hot"
    assert data["tube_side_fluid"] == "Water"
    assert data["shell_side_fluid"] == "Benzene"
    _assert_matches(data, _MASTER_WATER_HEATS_BENZENE_KERN,
                    _SINCE_MASTER_WATER_HEATS_BENZENE_KERN)
    assert not any("ASSIGNMENT_WARNING" in w for w in data["warnings"])
    # Water in the tubes, benzene in the shell.
    phi_t, phi_s = _sieder_tate(data, Water, Benzene)
    assert phi_t == pytest.approx(0.9880, abs=1e-4)
    assert phi_s == pytest.approx(1.0494, abs=1e-4)
    _assert_moved_by_the_wall_viscosity_only(
        data, _BEFORE_WALL_VISCOSITY_WATER_HEATS_BENZENE_KERN, phi_t, phi_s,
        data["property_basis"]["hot"]["density_kg_m3"])


def test_scoring_hot_in_tubes_gives_the_master_numbers_on_the_bell_path():
    data = _run(_water_heats_benzene(), method="bell_delaware", **_HOT_WATER_CORROSIVE)
    assert data["assignment"]["tube_side"] == "hot"
    # Bell-Delaware design of the same case. 3e8a241 gave U 460.1777828989243,
    # h_shell 673.8324876931076 and shell_dp 23266.861493659602; these moved with
    # the Kern geometry under them (see _SINCE_MASTER_WATER_HEATS_BENZENE_KERN),
    # and the shell dP is now the Kern one with no 1.15 uplift. With the area
    # sized at the user's U (9f419f2) they moved again from U 416.87097,
    # h_shell 591.58212 and shell_dp 28159.588, and with the properties at the
    # mean temperatures from U 385.62003, h_shell 542.78400, shell_dp 21428.897.
    # The Bell-Delaware coefficient is then Taborek's (ideal tube bank times
    # Jc Jl Jb Jr Js) in place of the Kern one times five unsourced factors:
    # from U 414.42284 and h_shell 560.83825.
    # 4c54b3b then takes mu_w from the component at the wall temperature
    # (phi_s 1.0521 on the benzene in the shell, phi was 1), which lifts the
    # Bell U to within 1% of the 575 W/m2K the area is sized at, so the design
    # now settles on its first pass: from U 553.1015027684888,
    # h_shell 848.8695698879369 and shell_dp 21497.523265606316.
    # That first pass sizes 404 tubes for 4 passes and moves to 8 passes, which
    # 404 does not divide into: 408 tubes. The count was rounded only after
    # the velocity check, so the pass went on with the numbers of 404 tubes
    # (tube velocity 1.1260544698457537 = 1.1150147201413836 x 408 / 404,
    # shell 0.6482636726352902 m, shell velocity 0.5768603516582448,
    # h_tube 6652.396219232831). It is now rounded inside the check: from
    # U 579.5056297225701, h_shell 911.5170607401093 and
    # shell_dp 20631.570299418847.
    assert _value(data["U_calculated"]) == pytest.approx(571.5605743301945, rel=1e-12)
    assert _value(data["h_shell"]) == pytest.approx(893.138875476232, rel=1e-12)
    assert _value(data["shell_dp"]) == pytest.approx(20431.977410456795, rel=1e-12)
    assert len(data["convergence_history"]) == 1
    # The Kern design of the same streams ends on the same 408 tubes in 8
    # passes, on a later pass that has nothing to round. The tube side and the
    # shell velocity of a geometry do not depend on the shell-side method, so
    # they are the Kern design's numbers.
    assert data["tube_passes"] == 8
    for key in ("tube_count", "Area", "h_tube", "tube_velocity", "shell_velocity", "re_shell"):
        assert _value(data[key]) == pytest.approx(
            _SINCE_MASTER_WATER_HEATS_BENZENE_KERN[key], rel=1e-12), key
    phi_t, phi_s = _sieder_tate(data, Water, Benzene)
    assert phi_s == pytest.approx(1.0521, abs=1e-4)
    assert data["viscosity_correction"]["shell"]["phi"] == pytest.approx(phi_s, rel=1e-9)
    assert data["viscosity_correction"]["tube"]["phi"] == pytest.approx(phi_t, rel=1e-9)


def test_force_hot_in_tubes_overrides_the_scoring_and_gives_the_master_numbers():
    data = _run(_benzene_cooler(), force_hot_in_tubes=True)
    assert data["assignment"]["tube_side"] == "hot"
    assert data["tube_side_fluid"] == "Benzene"
    # The scoring's own pick is still reported, and the reason says who decided.
    assert data["assignment"]["recommended_tube_side_fluid"] == "Water"
    assert data["assignment_reason"][0] == "Forced by user: hot in tubes"
    _assert_matches(data, _MASTER_BENZENE_COOLER_KERN, _SINCE_MASTER_BENZENE_COOLER_KERN)
    # Benzene in the tubes, water in the shell.
    phi_t, phi_s = _sieder_tate(data, Benzene, Water)
    assert phi_t == pytest.approx(0.9512, abs=1e-4)
    assert phi_s == pytest.approx(1.0310, abs=1e-4)
    _assert_moved_by_the_wall_viscosity_only(
        data, _BEFORE_WALL_VISCOSITY_BENZENE_COOLER_KERN, phi_t, phi_s,
        data["property_basis"]["hot"]["density_kg_m3"])


# ----------------------------------------------------------------------------
# When the scoring picks the cold stream, the tube side is the cold stream.
# ----------------------------------------------------------------------------

def test_scoring_cold_in_tubes_is_modelled_and_reported():
    data = _run(_benzene_cooler())
    assert data["assignment"]["tube_side"] == "cold"
    assert data["tube_side_fluid"] == "Water"
    assert data["shell_side_fluid"] == "Benzene"
    assert data["assignment"]["recommended_tube_side_fluid"] == "Water"
    # The report and the model agree, so there is nothing to warn about.
    assert not any("ASSIGNMENT_WARNING" in w for w in data["warnings"])
    # Water in the tubes gives a far higher tube-side coefficient than the
    # benzene did on master (1300.6 W/m2K), and benzene on the shell side a far
    # lower shell-side one (6967.1 W/m2K on master, with water there).
    assert _value(data["h_tube"]) > 2.0 * _MASTER_BENZENE_COOLER_KERN["h_tube"]
    assert _value(data["h_shell"]) < 0.5 * _MASTER_BENZENE_COOLER_KERN["h_shell"]


def test_duty_and_lmtd_do_not_depend_on_the_side_assignment():
    cold_in_tubes = _run(_benzene_cooler())
    hot_in_tubes = _run(_benzene_cooler(), force_hot_in_tubes=True)
    assert cold_in_tubes["assignment"]["tube_side"] == "cold"
    assert hot_in_tubes["assignment"]["tube_side"] == "hot"
    for key in ("Q", "LMTD"):
        assert _value(cold_in_tubes[key]) == _value(hot_in_tubes[key])
        assert _value(cold_in_tubes[key]) == pytest.approx(
            _SINCE_MASTER_BENZENE_COOLER_KERN[key], rel=1e-12
        )


def test_cold_in_tubes_tube_side_uses_the_cold_fluid_properties():
    """Rating with fixed geometry, checked against the correlations by hand.

    Water (the cold stream) in the tubes, 200 tubes 19.05/16.0 mm x 4.88 m,
    2 passes; benzene in a 0.45 m shell with 0.18 m baffle spacing.

    Water at its mean temperature (15 + 25) / 2 = 20 C from the component:
    rho = 996.457 kg/m3, mu = 1.02141e-3 Pa.s, cp = 4189.71 J/kg.K,
    k = 0.599115 W/m.K, m = 60500 kg/h = 16.8056 kg/s. (These were the
    component's 25 C values before, whatever the stream temperature.)

      tube flow area = (200/2) pi 0.016^2 / 4    = 0.0201062 m2
      v_tube         = 16.8056 / 996.457 / A      = 0.83881 m/s
      Re_t           = 996.457 * 0.83881 * 0.016 / 1.02141e-3 = 13093
      Pr_t           = 4189.71 * 1.02141e-3 / 0.599115       = 7.1429
      Nu_t           = 0.023 Re^0.8 Pr^0.4 (water is heated) = 99.29
      h_tube         = 99.29 * 0.599115 / 0.016              = 3717.9 W/m2K

    With benzene in the tubes instead (master), Re_t came out 7740 and
    h_tube 483.1 W/m2K, so the two cannot be confused.

    Since 4c54b3b the wall viscosity nobody gave is the component's at the
    wall temperature, which rate() takes midway between the two mean
    temperatures, (20 + 60) / 2 = 40 C (before: phi = 1 on both sides):

      water   mu_w(40 C) = 6.7111e-4: phi_t = (1.02141e-3 / 6.7111e-4)^0.14 = 1.0606
      benzene mu_w(40 C) = 4.9870e-4: phi_s = (3.96442e-4 / 4.9870e-4)^0.14 = 0.9684

      tube dP  = 6317.0 / 1.0606 + 2804.4 = 8760.7 Pa   (9121.5 with phi = 1)
      h_shell  = 1099.69 x 0.9684         = 1064.9 W/m2K
    """
    streams = _benzene_cooler(cold_out_t=25)
    geometry = dict(tube_od=0.01905, tube_id=0.016, tube_length=4.88, tube_count=200,
                    tube_passes=2, shell_diameter=0.45, baffle_spacing=0.18)
    data = _run(streams, mode="rate", **geometry)
    assert data["assignment"]["tube_side"] == "cold"

    # The properties the rating was done on (each side at its mean temperature).
    water = _basis(data, "cold", 60500.0 / 3600.0)
    benzene = _basis(data, "hot", 21000.0 / 3600.0)
    assert water["temperature_K"] == pytest.approx(293.15, rel=1e-12)
    assert benzene["temperature_K"] == pytest.approx(333.15, rel=1e-12)

    # Independent recomputation from the raw water properties.
    flow_area = (200 / 2) * math.pi * 0.016 ** 2 / 4.0
    v_tube = water["m_dot"] / water["density"] / flow_area
    re_t = water["density"] * v_tube * 0.016 / water["viscosity"]
    pr_t = water["cp"] * water["viscosity"] / water["k"]
    h_tube = 0.023 * re_t ** 0.8 * pr_t ** 0.4 * water["k"] / 0.016

    assert v_tube == pytest.approx(0.83881, rel=1e-4)
    assert re_t == pytest.approx(13093, rel=1e-4)
    assert h_tube == pytest.approx(3717.9, rel=1e-4)
    assert _value(data["tube_velocity"]) == pytest.approx(v_tube, rel=1e-9)
    assert _value(data["h_tube"]) == pytest.approx(h_tube, rel=1e-9)

    # Tube-side pressure drop from the water density and Re, Kern's
    # 4 f (L Np / di) rho v^2/2 + 4 Np rho v^2/2 with f = 0.079 Re^-0.25.
    velocity_head = water["density"] * v_tube ** 2 / 2.0
    f = 0.079 / re_t ** 0.25
    # The friction term over phi_t (4c54b3b). Before:
    #   tube_dp = 4.0 * f * (4.88 * 2 / 0.016) * velocity_head + 4.0 * 2 * velocity_head
    phi_t = (water["viscosity"] / _mu(Water, 313.15)) ** 0.14
    phi_s = (benzene["viscosity"] / _mu(Benzene, 313.15)) ** 0.14
    assert phi_t == pytest.approx(1.0606, abs=1e-4)
    assert phi_s == pytest.approx(0.9684, abs=1e-4)
    friction = 4.0 * f * (4.88 * 2 / 0.016) * velocity_head
    returns = 4.0 * 2 * velocity_head
    assert friction + returns == pytest.approx(9121.5, rel=1e-4)
    tube_dp = friction / phi_t + returns
    assert tube_dp == pytest.approx(8760.7, rel=1e-4)
    assert _value(data["tube_dp"]) == pytest.approx(tube_dp, rel=1e-9)

    # Shell side is the benzene: Kern cross-flow area, triangular-pitch De,
    # Nu = 0.36 Re^0.55 Pr^(1/3).
    pitch, od = 1.25 * 0.01905, 0.01905
    area_s = (pitch - od) * 0.45 * 0.18 / pitch
    v_shell = benzene["m_dot"] / benzene["density"] / area_s
    de = 4.0 * (math.sqrt(3.0) / 4.0 * pitch ** 2 - math.pi * od ** 2 / 8.0) / (math.pi * od / 2.0)
    re_s = benzene["density"] * v_shell * de / benzene["viscosity"]
    pr_s = benzene["cp"] * benzene["viscosity"] / benzene["k"]
    # Kern's Nusselt number carries phi_s (4c54b3b). Before:
    #   h_shell = 0.36 * re_s ** 0.55 * pr_s ** (1.0 / 3.0) * benzene["k"] / de
    isothermal = 0.36 * re_s ** 0.55 * pr_s ** (1.0 / 3.0) * benzene["k"] / de
    assert isothermal == pytest.approx(1099.69, rel=1e-4)
    h_shell = isothermal * phi_s
    assert h_shell == pytest.approx(1064.9, rel=1e-4)
    assert _value(data["shell_velocity"]) == pytest.approx(v_shell, rel=1e-9)
    assert data["re_shell"] == pytest.approx(re_s, rel=1e-9)
    assert _value(data["h_shell"]) == pytest.approx(h_shell, rel=1e-9)


def test_dittus_boelter_uses_the_heating_exponent_for_the_cold_stream():
    from processpi.calculations.heat_transfer import DittusBoelter

    streams = _benzene_cooler()
    hx = _hx(streams)
    hot = hx._stream_props(streams["hot_in"])
    cold = hx._stream_props(streams["cold_in"])
    _quiet(hx._assign_fluids_to_sides, hot, cold)
    tube, shell = hx._side_props(hot, cold)
    assert tube is cold and shell is hot

    geometry = dict(tube_od=0.019, tube_id=0.015, tube_pitch=1.25 * 0.019,
                    tube_count=138, tube_length=3.0, shell_diameter=0.5)
    dimless = _quiet(hx._calculate_dimensionless, geometry, tube, shell, 1.5, 1.0)
    assert dimless["re_t"] == pytest.approx(cold["density"] * 1.5 * 0.015 / cold["viscosity"])
    expected = DittusBoelter(reynolds=dimless["re_t"], prandtl=dimless["pr_t"], n=0.4).calculate()
    assert dimless["nu_t"] == pytest.approx(expected)


def test_fouling_factors_follow_the_streams_to_their_sides():
    streams = _benzene_cooler()
    hx = _hx(streams)
    _quiet(hx._assign_fluids_to_sides, hx._stream_props(streams["hot_in"]),
           hx._stream_props(streams["cold_in"]))
    result = _quiet(hx._calculate_overall_U, h_t=2000.0, h_s=3000.0,
                    geometry={"tube_od": 0.019, "tube_id": 0.015})

    water_fouling = get_fouling_factor(
        fluid_key=streams["cold_in"].component.hx_data()["fouling_key"],
        velocity=None, temperature=_value(streams["cold_in"].temperature.to("C")),
    )
    benzene_fouling = get_fouling_factor(
        fluid_key=streams["hot_in"].component.hx_data()["fouling_key"],
        velocity=None, temperature=_value(streams["hot_in"].temperature.to("C")),
    )
    assert result["Rf_tube"] == pytest.approx(water_fouling * 0.019 / 0.015)
    assert result["Rf_shell"] == pytest.approx(benzene_fouling)


def test_velocity_limits_are_those_of_the_fluid_on_each_side():
    streams = _benzene_cooler()
    hx = _hx(streams)
    _quiet(hx._assign_fluids_to_sides, hx._stream_props(streams["hot_in"]),
           hx._stream_props(streams["cold_in"]))
    tube_stream, shell_stream = hx._side_streams()
    assert tube_stream is streams["cold_in"]
    assert shell_stream is streams["hot_in"]

    vmin, _ = hx._get_velocity_limits("tube", streams["cold_in"].component)
    warnings = hx._velocity_warnings(0.99 * vmin, 1.0, {}, {})
    assert f"Tube velocity low ({0.99 * vmin:.2f} m/s)" in warnings


def test_force_cold_in_tubes_overrides_a_hot_scoring():
    data = _run(_water_heats_benzene(), force_cold_in_tubes=True, **_HOT_WATER_CORROSIVE)
    assert data["assignment"]["tube_side"] == "cold"
    assert data["tube_side_fluid"] == "Benzene"
    assert data["assignment"]["recommended_tube_side_fluid"] == "Water"
    assert data["assignment_reason"][0] == "Forced by user: cold in tubes"
    assert _value(data["h_tube"]) != pytest.approx(_MASTER_WATER_HEATS_BENZENE_KERN["h_tube"])


def test_both_force_flags_are_refused():
    with pytest.raises(ValueError, match="force_hot_in_tubes and force_cold_in_tubes"):
        _run(_benzene_cooler(), force_hot_in_tubes=True, force_cold_in_tubes=True)


def test_bell_path_uses_the_resolved_sides():
    kern = _run(_benzene_cooler())
    bell = _run(_benzene_cooler(), method="bell_delaware")
    assert bell["assignment"]["tube_side"] == "cold"
    assert bell["tube_side_fluid"] == "Water"
    # Bell corrects only the shell side of the Kern result.
    assert _value(bell["h_tube"]) == pytest.approx(_value(kern["h_tube"]))


# ----------------------------------------------------------------------------
# Phase-change exchangers keep the hot stream in the tubes.
# ----------------------------------------------------------------------------

def _benzene_condenser_streams():
    hot_in = MaterialStream("benzene_vapor_in", component=Benzene(), phase="vapor",
                            temperature=Temperature(95, "C"), pressure=Pressure(1.2, "bar"),
                            mass_flow=MassFlowRate(12000, "kg/h"))
    hot_out = MaterialStream("benzene_liquid_out", component=Benzene(), phase="liquid",
                             temperature=Temperature(95, "C"))
    cold_in = MaterialStream("cw_in", component=Water(), phase="liquid",
                             temperature=Temperature(30, "C"), pressure=Pressure(1, "bar"),
                             mass_flow=MassFlowRate(50000, "kg/h"))
    cold_out = MaterialStream("cw_out", component=Water())
    return dict(hot_in=hot_in, hot_out=hot_out, cold_in=cold_in, cold_out=cold_out)


def _condenser(**specs):
    engine = HeatExchangerEngine(method="kern").fit(
        hx_type="condenser", latent_heat=394000, orientation="horizontal",
        mode="design", **_benzene_condenser_streams(), **specs,
    )
    return _quiet(engine.run).data


def test_condenser_condenses_on_the_side_it_is_told():
    """The condensing (hot) stream used to be held in the tubes whatever
    condensing_side said, so with the default shell-side condensation the
    condensing coefficient replaced the water's shell coefficient."""
    shell = _condenser()
    assert shell["condensing_side"] == "shell"
    assert shell["assignment"]["tube_side"] == "cold"
    assert shell["tube_side_fluid"] == "Water"
    # The scoring also wants the water in the tubes (benzene vapour is light),
    # so there is nothing to warn about.
    assert not any("ASSIGNMENT_WARNING" in w for w in shell["warnings"])

    tube = _condenser(condensing_side="tube")
    assert tube["assignment"]["tube_side"] == "hot"
    assert tube["tube_side_fluid"] == "Benzene"
    assert any(
        "ASSIGNMENT_WARNING" in w and "CondenserHX models the hot stream" in w
        for w in tube["warnings"]
    )


def test_condenser_refuses_a_forced_side_against_its_condensing_side():
    streams = _benzene_condenser_streams()
    hx = CondenserHX(latent_heat=394000, force_hot_in_tubes=True, **streams)
    with pytest.raises(ValueError, match="CondenserHX models the cold stream in the tubes"):
        _quiet(hx.design)


def test_condenser_rejects_an_unknown_condensing_side():
    with pytest.raises(ValueError, match="condensing_side"):
        CondenserHX(latent_heat=394000, condensing_side="both", **_benzene_condenser_streams())
