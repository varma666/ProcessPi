"""Shell-and-tube thermal-hydraulic correlations (#86, item 3).

Each test pins one correlation against a calculation done by hand from the
same inputs, so a change to the formula, its constants or its inputs shows up
here and not only as a shifted design.
"""

import contextlib
import io
import math

import pytest

from processpi.components import Benzene, Water
from processpi.equipment.heatexchangers import HeatExchangerEngine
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


def _value(x):
    return float(getattr(x, "value", x))


def _benzene_cooler():
    """docs/examples benzene cooler: benzene 21 000 kg/h 90 to 30 C, water 60 500 kg/h from 15 C."""
    hot_in = MaterialStream("hot_in", component=Benzene(),
                            temperature=Temperature(90, "C"),
                            mass_flow=MassFlowRate(21000, "kg/h"))
    hot_out = MaterialStream("hot_out", component=Benzene(),
                             temperature=Temperature(30, "C"))
    cold_in = MaterialStream("cold_in", component=Water(),
                             temperature=Temperature(15, "C"),
                             mass_flow=MassFlowRate(60500, "kg/h"))
    cold_out = MaterialStream("cold_out", component=Water())
    return dict(hot_in=hot_in, hot_out=hot_out, cold_in=cold_in, cold_out=cold_out)


_SPECS = dict(specified_U=HeatTransferCoefficient(575, "W/m2K"),
              shell_dp=Pressure(1, "bar"), tube_dp=Pressure(1, "bar"))


def _run(streams, method="kern", mode="design", **specs):
    engine = HeatExchangerEngine(method=method).fit(
        **streams, **dict(_SPECS, mode=mode, **specs)
    )
    return _quiet(engine.run).data


def _basis(data, side):
    """One side's `property_basis` entry (its mean-temperature properties),
    keyed like `_stream_props`."""
    basis = data["property_basis"][side]
    return {"density": basis["density_kg_m3"], "viscosity": basis["viscosity_Pa_s"],
            "cp": basis["cp_J_kgK"], "k": basis["k_W_mK"]}


def _hx(streams, method="kern", **specs):
    return ShellAndTubeHX(method=method, **streams, **dict(_SPECS, **specs))


def _mu(component, t_k):
    """Liquid viscosity of `component` at `t_k`, from the component itself."""
    return component(temperature=Temperature(t_k, "K"), phase="liquid").viscosity().to("Pa·s").value


def _wall_temperature(data):
    """The wall temperature design() takes for the Sieder-Tate mu_w (4c54b3b):
    between the two mean temperatures, weighted by the film coefficients,
    T_w = (h_t T_tube + h_s T_shell) / (h_t + h_s)."""
    tube_side = data["assignment"]["tube_side"]
    shell_side = "cold" if tube_side == "hot" else "hot"
    h_t, h_s = _value(data["h_tube"]), _value(data["h_shell"])
    t_tube = data["property_basis"][tube_side]["temperature_K"]
    t_shell = data["property_basis"][shell_side]["temperature_K"]
    return (h_t * t_tube + h_s * t_shell) / (h_t + h_s)


def _isothermal(mu):
    """Wall viscosity equal to the bulk viscosity on both sides, phi = 1.

    The correlation tests below feed `_calculate_pressure_drop` a fluid typed
    in by hand, so they say what its wall viscosity is. Since 4c54b3b a wall
    viscosity that is not given is taken from the stream's own component
    (the benzene and the water of `_benzene_cooler`), which is not the fluid
    of the hand calculation. Before, no wall viscosity meant phi = 1."""
    return dict(hot_wall_viscosity=mu, cold_wall_viscosity=mu)


# ----------------------------------------------------------------------------
# Tube passes
# ----------------------------------------------------------------------------

def test_design_pressure_drop_uses_the_settled_tube_passes():
    """The velocity check moves the benzene cooler from 2 to 8 tube passes (6
    with the 25 C properties used before), and the reported velocity is the
    8-pass velocity. The final tube-side pressure drop was still computed for
    2 passes (a quarter of the friction length and of the return losses). It
    must be the pressure drop of the passes reported.

    Since 4c54b3b the friction term also carries the Sieder-Tate correction
    with the benzene's viscosity at the wall temperature (before: phi = 1, no
    wall viscosity being given). Benzene at its 60 C mean in the tubes
    (h_t = 1683.2 W/m2K), water at its 19.6 C mean in the shell
    (h_s = 5205.2 W/m2K):

      T_w   = (1683.2 x 333.15 + 5205.2 x 292.76) / 6888.4 = 302.63 K
      mu_w  = benzene at 302.63 K                          = 5.669e-4 Pa.s
      phi_t = (3.9644e-4 / 5.669e-4)^0.14                  = 0.9512

    The cooled benzene is more viscous at the wall, so the friction is higher:
    24 205 / 0.9512 + 23 805 = 49 253 Pa, against 48 010 Pa with phi = 1.
    """
    streams = _benzene_cooler()
    data = _run(streams, force_hot_in_tubes=True)
    assert data["tube_passes"] == 8
    assert data["shell_passes"] == 1

    benzene = _basis(data, "hot")
    v = _value(data["tube_velocity"])
    di = _value(data["tube_id"])
    length = _value(data["tube_length"])
    passes = data["tube_passes"]
    re = benzene["density"] * v * di / benzene["viscosity"]
    head = benzene["density"] * v ** 2 / 2.0
    f_fanning = 0.079 * re ** -0.25

    t_wall = _wall_temperature(data)
    assert t_wall == pytest.approx(302.63, abs=0.01)
    phi_t = (benzene["viscosity"] / _mu(Benzene, t_wall)) ** 0.14
    assert phi_t == pytest.approx(0.9512, abs=1e-4)

    # Before 4c54b3b (phi = 1):
    #   expected = 4.0 * f_fanning * length * passes / di * head + 4.0 * passes * head
    friction = 4.0 * f_fanning * length * passes / di * head
    returns = 4.0 * passes * head
    assert friction + returns == pytest.approx(48_010, rel=1e-4)
    expected = friction / phi_t + returns
    assert expected == pytest.approx(49_253, rel=1e-4)
    assert _value(data["tube_dp"]) == pytest.approx(expected, rel=1e-9)


# ----------------------------------------------------------------------------
# Bundle diameter: Sinnott, Coulson & Richardson Vol. 6, 4th ed., Table 12.4
# ----------------------------------------------------------------------------

# (layout, passes, K1, n1), typed in from the table, pitch 1.25 do.
_SINNOTT_TABLE_12_4 = [
    ("triangular", 1, 0.319, 2.142),
    ("triangular", 2, 0.249, 2.207),
    ("triangular", 4, 0.175, 2.285),
    ("triangular", 6, 0.0743, 2.499),
    ("triangular", 8, 0.0365, 2.675),
    ("square", 1, 0.215, 2.207),
    ("square", 2, 0.156, 2.291),
    ("square", 4, 0.158, 2.263),
    ("square", 6, 0.0402, 2.617),
    ("square", 8, 0.0331, 2.643),
]


@pytest.mark.parametrize("layout,passes,k1,n1", _SINNOTT_TABLE_12_4)
def test_bundle_diameter_follows_the_layout_and_the_passes(layout, passes, k1, n1):
    hx = _hx(_benzene_cooler(), tube_layout=layout)
    tube_count, tube_od = 500, 0.019
    expected = tube_od * (tube_count / k1) ** (1.0 / n1)
    assert hx._calculate_bundle_diameter(tube_count, tube_od, passes) == pytest.approx(expected, rel=1e-12)


def test_bundle_diameter_at_eight_passes_by_hand():
    """500 tubes of 19 mm, triangular pitch, 8 passes:
    Db = 0.019 (500 / 0.0365)^(1/2.675) = 0.019 x 35.19 = 0.6686 m,
    against 0.019 (500 / 0.249)^(1/2.207) = 0.5960 m from the 2-pass constants
    the code used for every layout (-10.9%)."""
    hx = _hx(_benzene_cooler())
    assert hx._calculate_bundle_diameter(500, 0.019, 8) == pytest.approx(0.6686, abs=1e-4)
    assert hx._calculate_bundle_diameter(500, 0.019, 2) == pytest.approx(0.5960, abs=1e-4)


@pytest.mark.parametrize("layout,passes", [("rotated_square", 2), ("triangular", 3), ("square", 12)])
def test_bundle_diameter_refuses_what_the_table_does_not_cover(layout, passes):
    hx = _hx(_benzene_cooler(), tube_layout=layout)
    with pytest.raises(ValueError, match="Table 12.4"):
        hx._calculate_bundle_diameter(500, 0.019, passes)


def test_bundle_constants_can_be_overridden_as_a_pair_only():
    hx = _hx(_benzene_cooler(), bundle_k1=0.2, bundle_n1=2.2)
    assert hx._calculate_bundle_diameter(500, 0.019, 8) == pytest.approx(0.019 * (500 / 0.2) ** (1 / 2.2))
    with pytest.raises(ValueError, match="together"):
        _hx(_benzene_cooler(), bundle_k1=0.2)._calculate_bundle_diameter(500, 0.019, 2)


def test_design_shell_holds_the_bundle_of_the_settled_passes():
    data = _run(_benzene_cooler(), force_hot_in_tubes=True)
    hx = _hx(_benzene_cooler())
    bundle = hx._calculate_bundle_diameter(
        data["tube_count"], _value(data["tube_od"]), data["tube_passes"]
    )
    assert _value(data["shell_diameter"]) > bundle


# ----------------------------------------------------------------------------
# Kern shell-side pressure drop
# ----------------------------------------------------------------------------

def test_kern_shell_pressure_drop_by_hand():
    """The Peters, Timmerhaus and West shell-side example as used for `dP_Kern`
    in the `ht` library: water 11 kg/s, rho 995, mu 8.03e-4 Pa.s, shell 0.584 m,
    baffle spacing 0.1524 m, 19 mm tubes on a 25.4 mm square pitch, 22 baffles.

      As  = Ds (Pt - do) B / Pt = 0.584 x 0.0064 x 0.1524 / 0.0254 = 0.0224256 m2
      G   = 11 / 0.0224256                                          = 490.511 kg/m2s
      De  = 4 (Pt^2 - pi do^2 / 4) / (pi do)                        = 0.0242339 m
      Re  = 0.0242339 x 490.511 / 8.03e-4                           = 14 803
      f   = exp(0.576 - 0.19 ln 14 803)                             = 0.28694
      dP  = f G^2 Ds (Nb + 1) / (2 rho De)
          = 0.28694 x 490.511^2 x 0.584 x 23 / (2 x 995 x 0.0242339) = 19 229 Pa

    `ht`, reading f off its digitisation of Kern's chart instead of the fit,
    gives 18 980.6 Pa with mu_w = 6.57e-4, which is 19 521 Pa without the
    (mu/mu_w)^0.14 = 1.02849 correction: 1.5% from the fit.

    With that mu_w the fit gives 19 229 / 1.02849 = 18 696 Pa.
    """
    streams = _benzene_cooler()
    water = {"density": 995.0, "viscosity": 8.03e-4}
    baffle = 0.1524
    geometry = {"tube_od": 0.019, "tube_pitch": 0.0254, "baffle_spacing": baffle, "tube_count": 300}
    area = 0.584 * (0.0254 - 0.019) * baffle / 0.0254
    v_shell = 11.0 / 995.0 / area

    def shell_dp_at(mu_wall):
        # Before 4c54b3b: _hx(streams, tube_layout="square"), no wall viscosity.
        hx = _hx(streams, tube_layout="square", **_isothermal(mu_wall))
        return hx._calculate_pressure_drop(
            geometry=geometry, tube=water, shell=water, shell_velocity=v_shell,
            tube_velocity=1.0, shell_diameter=0.584, tube_length=23 * baffle,
            tube_id=0.016, tube_passes=2,
        )[1]

    shell_dp = shell_dp_at(8.03e-4)
    assert shell_dp == pytest.approx(19_229, rel=1e-4)
    assert shell_dp == pytest.approx(18_980.58768759033 * 1.0284922525997, rel=0.02)
    # The example's own wall viscosity, as `ht` has it.
    corrected = shell_dp_at(6.57e-4)
    assert corrected == pytest.approx(19_229 / 1.02849, rel=1e-4)
    assert corrected == pytest.approx(18_696, rel=1e-4)
    assert corrected == pytest.approx(18_980.58768759033, rel=0.02)


def test_kern_shell_pressure_drop_follows_the_equivalent_diameter_of_the_layout():
    """Triangular pitch has the smaller De, so a higher Re at the same G and a
    larger Ds/De: the same flow costs more pressure drop."""
    streams = _benzene_cooler()
    water = {"density": 995.0, "viscosity": 8.03e-4}
    geometry = {"tube_od": 0.019, "tube_pitch": 0.0254, "baffle_spacing": 0.1524, "tube_count": 300}
    kwargs = dict(geometry=geometry, tube=water, shell=water, shell_velocity=0.5,
                  tube_velocity=1.0, shell_diameter=0.584, tube_length=3.5, tube_id=0.016)
    # Before 4c54b3b: no wall viscosity given (see `_isothermal`).
    isothermal = _isothermal(8.03e-4)
    square = _hx(streams, tube_layout="square", **isothermal)._calculate_pressure_drop(**kwargs)[1]
    triangular = _hx(streams, tube_layout="triangular", **isothermal)._calculate_pressure_drop(**kwargs)[1]

    def by_hand(de):
        g = 995.0 * 0.5
        re = de * g / 8.03e-4
        f = math.exp(0.576 - 0.19 * math.log(re))
        return f * g ** 2 * 0.584 * math.floor(3.5 / 0.1524) / (2.0 * 995.0 * de)

    pt, do = 0.0254, 0.019
    de_square = 4.0 * (pt ** 2 - math.pi * do ** 2 / 4.0) / (math.pi * do)
    de_triangular = 4.0 * (math.sqrt(3.0) / 4.0 * pt ** 2 - math.pi * do ** 2 / 8.0) / (math.pi * do / 2.0)
    assert square == pytest.approx(by_hand(de_square), rel=1e-9)
    assert triangular == pytest.approx(by_hand(de_triangular), rel=1e-9)
    assert triangular > square


def test_kern_shell_friction_factor_outside_its_checked_range_is_warned():
    streams = _benzene_cooler()
    hx = _hx(streams)
    oil = {"density": 900.0, "viscosity": 0.5}
    geometry = {"tube_od": 0.019, "tube_pitch": 0.02375, "baffle_spacing": 0.2, "tube_count": 300}
    hx._calculate_pressure_drop(geometry=geometry, tube=oil, shell=oil, shell_velocity=0.3,
                                tube_velocity=1.0, shell_diameter=0.5, tube_length=4.0, tube_id=0.016)
    assert any("HYDRAULIC_WARNING" in w and "Kern shell-side friction" in w for w in hx._warnings)


def test_bell_shell_pressure_drop_is_the_kern_one_without_an_uplift():
    """The Bell path multiplied the Kern shell pressure drop by an undocumented
    1.15 "for Bell realism". No Bell-Delaware pressure drop correlation is
    implemented, so the shell pressure drop of the Bell geometry is Kern's."""
    streams = _benzene_cooler()
    data = _run(streams, method="bell_delaware", force_hot_in_tubes=True)
    water = _basis(data, "cold")
    od = _value(data["tube_od"])
    # Kern's shell pressure drop for the water at phi = 1. Before 4c54b3b this
    # was the whole expectation, from `_hx(streams)` with no wall viscosity.
    hx = _hx(streams, **_isothermal(water["viscosity"]))
    isothermal = hx._kern_shell_pressure_drop(
        shell=water, v_shell=_value(data["shell_velocity"]),
        shell_diameter=_value(data["shell_diameter"]),
        baffle_spacing=_value(data["baffle_spacing"]), tube_pitch=1.25 * od,
        tube_od=od, tube_length=_value(data["tube_length"]),
    )
    # Since 4c54b3b Kern's dP is divided by phi_s = (mu/mu_w)^0.14 with the
    # water's viscosity at the wall temperature. The water is heated, so it is
    # thinner at the wall: phi_s > 1 and the pressure drop is lower. Still
    # Kern's, still no 1.15.
    phi_s = (water["viscosity"] / _mu(Water, _wall_temperature(data))) ** 0.14
    assert 1.0 < phi_s < 1.1
    assert data["viscosity_correction"]["shell"]["phi"] == pytest.approx(phi_s, rel=1e-9)
    assert _value(data["shell_dp"]) == pytest.approx(isothermal / phi_s, rel=1e-9)


# ----------------------------------------------------------------------------
# Tube-side friction factor
# ----------------------------------------------------------------------------

def _tube_dp(hx, v=1.5, rho=995.0, mu=8.0e-4):
    water = {"density": rho, "viscosity": mu}
    geometry = {"tube_od": 0.019, "tube_pitch": 0.02375, "baffle_spacing": 0.2, "tube_count": 100}
    tube_dp, _ = hx._calculate_pressure_drop(
        geometry=geometry, tube=water, shell=water, shell_velocity=0.5, tube_velocity=v,
        shell_diameter=0.5, tube_length=4.88, tube_id=0.016, tube_passes=2,
    )
    return tube_dp


def test_tube_roughness_uses_colebrook_white():
    """Water at 1.5 m/s in 16 mm tubes, 4.88 m, 2 passes, roughness 0.046 mm.

      Re        = 995 x 1.5 x 0.016 / 8e-4                  = 29 850
      Colebrook 1/sqrt(f) = -2 log10(e/3.7d + 2.51/(Re sqrt f)), e/d = 0.002875
                f_Darcy                                     = 0.029765  (Fanning 0.0074413)
      head      = 995 x 1.5^2 / 2                           = 1119.375 Pa
      dP        = f_D (L Np / di) head + 4 Np head
                = 0.029765 x 610 x 1119.375 + 8 x 1119.375  = 29 279 Pa

    The smooth-tube Blasius factor gives 25 371 Pa for the same tube.
    """
    # Before 4c54b3b: no wall viscosity given (see `_isothermal`).
    isothermal = _isothermal(8.0e-4)
    rough = _tube_dp(_hx(_benzene_cooler(), tube_roughness=4.6e-5, **isothermal))
    smooth = _tube_dp(_hx(_benzene_cooler(), **isothermal))
    assert rough == pytest.approx(29_279.3, rel=1e-4)
    assert smooth == pytest.approx(25_370.6, rel=1e-4)


def test_tube_roughness_accepts_a_length():
    from processpi.units import Length

    as_length = _tube_dp(_hx(_benzene_cooler(), tube_roughness=Length(0.046, "mm")))
    as_metres = _tube_dp(_hx(_benzene_cooler(), tube_roughness=4.6e-5))
    assert as_length == pytest.approx(as_metres, rel=1e-9)
    assert as_metres > _tube_dp(_hx(_benzene_cooler()))


def test_negative_tube_roughness_is_refused():
    with pytest.raises(ValueError, match="tube_roughness"):
        _tube_dp(_hx(_benzene_cooler(), tube_roughness=-1e-5))


def test_laminar_tube_friction_is_hagen_poiseuille():
    """Re < 2100 keeps the Fanning 16/Re, which with the Fanning form
    4 f (L/d) rho v^2/2 is Hagen-Poiseuille, dP = 32 mu v L / d^2, whatever the
    roughness. A guard: this held before as well."""
    rho, mu, v = 900.0, 0.05, 1.0
    re = rho * v * 0.016 / mu
    assert re < 2100
    expected = 32.0 * mu * v * 4.88 * 2 / 0.016 ** 2 + 4 * 2 * rho * v ** 2 / 2.0
    # Before 4c54b3b: no wall viscosity given (see `_isothermal`).
    isothermal = _isothermal(mu)
    for hx in (_hx(_benzene_cooler(), **isothermal),
               _hx(_benzene_cooler(), tube_roughness=4.6e-5, **isothermal)):
        assert _tube_dp(hx, v=v, rho=rho, mu=mu) == pytest.approx(expected, rel=1e-9)


def test_tube_friction_model_is_reported():
    smooth = _run(_benzene_cooler())
    rough = _run(_benzene_cooler(), tube_roughness=4.6e-5)
    assert smooth["tube_friction_model"].startswith("Blasius")
    assert rough["tube_friction_model"].startswith("Colebrook-White")
    assert _value(rough["tube_dp"]) > _value(smooth["tube_dp"])


# ----------------------------------------------------------------------------
# Sieder-Tate viscosity correction
# ----------------------------------------------------------------------------

_RATE_GEOMETRY = dict(tube_od=0.01905, tube_id=0.016, tube_length=4.88, tube_count=200,
                      tube_passes=2, shell_diameter=0.45, baffle_spacing=0.18)


def _rating(**specs):
    streams = _benzene_cooler()
    streams["cold_out"] = MaterialStream("cold_out", component=Water(),
                                         temperature=Temperature(25, "C"))
    return _run(streams, mode="rate", **dict(_RATE_GEOMETRY, **specs))


def test_without_a_wall_viscosity_phi_is_one_and_says_so(monkeypatch):
    """Since 4c54b3b a wall viscosity that is not given is taken from the
    component at the wall temperature (the next test), so phi = 1 is left for
    a component that cannot give one. Before, `_rating()` alone came here."""
    monkeypatch.setattr(ShellAndTubeHX, "_component_viscosity_at_temperature",
                        lambda self, component, stream, temperature_k: None)
    data = _rating()
    correction = data["viscosity_correction"]
    assert correction["tube"]["phi"] == 1.0
    assert correction["shell"]["phi"] == 1.0
    assert correction["tube"]["mu_wall"] is None
    assert correction["shell"]["mu_wall"] is None
    assert "assumed" in correction["shell"]["basis"]
    assert "assumed" in correction["tube"]["basis"]
    assumptions = [w for w in data["warnings"] if w.startswith("[ASSUMPTION_WARNING]")]
    # Water (cold) is in the tubes and benzene (hot) in the shell here.
    # 4c54b3b reworded the warning. Before:
    #   "tube side: no cold_wall_viscosity" / "shell side: no hot_wall_viscosity"
    assert any("taken as 1 on the tube side: component wall-temperature viscosity "
               "unavailable for cold stream" in w for w in assumptions)
    assert any("taken as 1 on the shell side: component wall-temperature viscosity "
               "unavailable for hot stream" in w for w in assumptions)
    assert len(assumptions) == 2


def test_without_a_wall_viscosity_it_is_the_components_at_the_wall_temperature():
    """Rating, no wall viscosity given (4c54b3b). rate() takes the wall midway
    between the two mean temperatures: water 20 C in the tubes, benzene 60 C
    in the shell, so T_w = 40 C = 313.15 K.

      water   mu = 1.02141e-3, mu_w(40 C) = 6.7111e-4: phi_t = 1.52196^0.14 = 1.0606
      benzene mu = 3.96442e-4, mu_w(40 C) = 4.9870e-4: phi_s = 0.79496^0.14 = 0.9684

    The heated water is thinner at the wall, the cooled benzene thicker.
    """
    data = _rating()
    water = _basis(data, "cold")
    benzene = _basis(data, "hot")
    assert data["property_basis"]["cold"]["temperature_K"] == pytest.approx(293.15)
    assert data["property_basis"]["hot"]["temperature_K"] == pytest.approx(333.15)
    mu_w_water, mu_w_benzene = _mu(Water, 313.15), _mu(Benzene, 313.15)
    assert mu_w_water == pytest.approx(6.7111e-4, rel=1e-4)
    assert mu_w_benzene == pytest.approx(4.9870e-4, rel=1e-4)
    phi_t = (water["viscosity"] / mu_w_water) ** 0.14
    phi_s = (benzene["viscosity"] / mu_w_benzene) ** 0.14
    assert phi_t == pytest.approx(1.0606, abs=1e-4)
    assert phi_s == pytest.approx(0.9684, abs=1e-4)

    correction = data["viscosity_correction"]
    assert correction["tube"]["mu_wall"] == pytest.approx(mu_w_water, rel=1e-9)
    assert correction["shell"]["mu_wall"] == pytest.approx(mu_w_benzene, rel=1e-9)
    assert correction["tube"]["phi"] == pytest.approx(phi_t, rel=1e-9)
    assert correction["shell"]["phi"] == pytest.approx(phi_s, rel=1e-9)
    # The basis says it was estimated, and at which temperature; it is not the
    # name of a spec nobody gave.
    for side in ("tube", "shell"):
        assert correction[side]["basis"] == (
            "component viscosity at the estimated wall temperature (313.15 K)")
    assert not any(w.startswith("[ASSUMPTION_WARNING]") for w in data["warnings"])

    # It is applied where a given wall viscosity is: against the same rating
    # with mu_w = mu on both sides (phi = 1).
    plain = _rating(cold_wall_viscosity=water["viscosity"], hot_wall_viscosity=benzene["viscosity"])
    assert _value(data["h_shell"]) == pytest.approx(_value(plain["h_shell"]) * phi_s, rel=1e-9)
    assert _value(data["h_tube"]) == pytest.approx(_value(plain["h_tube"]), rel=1e-12)
    assert _value(data["shell_dp"]) == pytest.approx(_value(plain["shell_dp"]) / phi_s, rel=1e-9)
    v = _value(plain["tube_velocity"])
    returns = 4.0 * 2 * water["density"] * v ** 2 / 2.0
    friction = _value(plain["tube_dp"]) - returns
    assert _value(data["tube_dp"]) == pytest.approx(friction / phi_t + returns, rel=1e-9)


def test_wall_viscosity_corrects_the_kern_shell_film_and_both_pressure_drops():
    """Fixed geometry, so only phi changes between the two ratings.

    Water in the tubes at its 20 C mean, mu = 1.02141e-3 Pa.s, given mu_w = 6.0e-4:
      phi_t = (1.02141e-3 / 6.0e-4)^0.14 = 1.0773
    Benzene in the shell at its 60 C mean, mu = 3.96442e-4 Pa.s, given mu_w = 7.0e-4:
      phi_s = (3.96442e-4 / 7.0e-4)^0.14 = 0.92349
    (Before, both viscosities were the component's 25 C values: phi_t 1.0605,
    phi_s 0.97859.)

    Kern: h_s carries phi_s, the shell dP is divided by phi_s, and the tube
    friction (not the 4 Np return losses) is divided by phi_t.

    The rating compared against has phi = 1, stated as mu_w = mu on both
    sides. Before 4c54b3b that was `_rating()`, no wall viscosity given; now
    that one takes mu_w from the component (the test above).
    """
    default = _rating()
    water = _basis(default, "cold")
    benzene = _basis(default, "hot")
    plain = _rating(cold_wall_viscosity=water["viscosity"], hot_wall_viscosity=benzene["viscosity"])
    assert plain["viscosity_correction"]["tube"]["phi"] == 1.0
    assert plain["viscosity_correction"]["shell"]["phi"] == 1.0
    assert _basis(plain, "cold") == water and _basis(plain, "hot") == benzene
    corrected = _rating(cold_wall_viscosity=6.0e-4, hot_wall_viscosity=7.0e-4)

    phi_t = (water["viscosity"] / 6.0e-4) ** 0.14
    phi_s = (benzene["viscosity"] / 7.0e-4) ** 0.14
    assert phi_t == pytest.approx(1.0773, abs=1e-4)
    assert phi_s == pytest.approx(0.92349, abs=1e-5)
    assert corrected["viscosity_correction"]["tube"]["phi"] == pytest.approx(phi_t)
    assert corrected["viscosity_correction"]["shell"]["phi"] == pytest.approx(phi_s)
    assert not any(w.startswith("[ASSUMPTION_WARNING]") for w in corrected["warnings"])

    assert _value(corrected["h_shell"]) == pytest.approx(_value(plain["h_shell"]) * phi_s, rel=1e-9)
    assert _value(corrected["h_tube"]) == pytest.approx(_value(plain["h_tube"]), rel=1e-12)
    assert _value(corrected["shell_dp"]) == pytest.approx(_value(plain["shell_dp"]) / phi_s, rel=1e-9)

    v = _value(plain["tube_velocity"])
    returns = 4.0 * 2 * water["density"] * v ** 2 / 2.0
    friction = _value(plain["tube_dp"]) - returns
    assert _value(corrected["tube_dp"]) == pytest.approx(friction / phi_t + returns, rel=1e-9)


def test_wall_viscosity_follows_its_stream_to_its_side():
    """The spec is per stream, so it lands on whichever side the stream is on."""
    data = _run(_benzene_cooler(), force_hot_in_tubes=True, hot_wall_viscosity=7.0e-4)
    correction = data["viscosity_correction"]
    assert correction["tube"]["mu_wall"] == pytest.approx(7.0e-4)
    assert correction["tube"]["basis"] == "hot_wall_viscosity"
    # The water in the shell was given none. Before 4c54b3b:
    #   assert correction["shell"]["mu_wall"] is None
    # Now it is the water's own viscosity at the wall temperature, not the
    # benzene's 7.0e-4.
    assert correction["shell"]["mu_wall"] == pytest.approx(
        _mu(Water, _wall_temperature(data)), rel=1e-9)
    assert correction["shell"]["mu_wall"] != pytest.approx(7.0e-4, rel=0.05)
    assert correction["shell"]["basis"].startswith(
        "component viscosity at the estimated wall temperature")


def test_non_positive_wall_viscosity_is_refused():
    with pytest.raises(ValueError, match="hot_wall_viscosity"):
        _rating(hot_wall_viscosity=0.0)


# ----------------------------------------------------------------------------
# rate() applies the LMTD correction factor
# ----------------------------------------------------------------------------

def test_rating_applies_the_lmtd_correction_factor():
    """Benzene 90 to 30 C against water 15 to 25 C, 1 shell pass, 2 tube passes.

      LMTD = (65 - 15) / ln(65 / 15)                       = 34.0986 K
      R    = (90 - 30) / (25 - 15) = 6,  S = 10 / 75        = 0.13333
      F    = sqrt(R^2+1) ln[(1-S)/(1-RS)]
             / ((R-1) ln[(2 - S(R+1-sqrt(R^2+1))) / (2 - S(R+1+sqrt(R^2+1)))])
                                                            = 0.894592
    rate() used the bare LMTD; design() has always used F x LMTD. The area the
    duty needs is Q / (U F LMTD).
    """
    data = _rating()
    lmtd = (65.0 - 15.0) / math.log(65.0 / 15.0)
    assert data["LMTD"] == pytest.approx(lmtd, rel=1e-4)
    assert data["ft"] == pytest.approx(0.894592, abs=1e-6)
    assert data["corrected_lmtd"] == pytest.approx(data["ft"] * data["LMTD"], rel=1e-12)
    q = _value(data["Q"])
    assert _value(data["Area_required"]) == pytest.approx(q / (575.0 * data["corrected_lmtd"]), rel=1e-9)


def test_rating_ft_matches_the_review_kerosene_case():
    """#86 scenario 16: 200 to 90 C against 30 to 40 C gives R = 11,
    S = 0.0588 and F = 0.9812; the rating reported no F at all."""
    hot_in = MaterialStream("hot_in", component=Benzene(), temperature=Temperature(200, "C"),
                            mass_flow=MassFlowRate(5000, "kg/h"))
    hot_out = MaterialStream("hot_out", component=Benzene(), temperature=Temperature(90, "C"))
    cold_in = MaterialStream("cold_in", component=Water(), temperature=Temperature(30, "C"),
                             mass_flow=MassFlowRate(50000, "kg/h"))
    cold_out = MaterialStream("cold_out", component=Water(), temperature=Temperature(40, "C"))
    data = _run(dict(hot_in=hot_in, hot_out=hot_out, cold_in=cold_in, cold_out=cold_out),
                mode="rate", **_RATE_GEOMETRY)
    assert data["ft"] == pytest.approx(0.981201, abs=1e-6)


def test_rating_one_tube_pass_is_counter_current():
    data = _rating(tube_passes=1)
    assert data["ft"] == 1.0
    assert data["corrected_lmtd"] == pytest.approx(data["LMTD"])


def test_rating_refuses_shell_passes_without_an_ft_expression():
    with pytest.raises(ValueError, match="1 and 2 shell"):
        _rating(shell_passes=3, tube_passes=6)


def test_rating_refuses_an_undefined_ft(monkeypatch):
    monkeypatch.setattr(ShellAndTubeHX, "_calculate_ft", lambda self, *args: 0.0)
    with pytest.raises(ValueError, match="temperature cross"):
        _rating()


# ----------------------------------------------------------------------------
# Bell-Delaware results carry units like Kern's
# ----------------------------------------------------------------------------

def test_bell_results_carry_units_like_kern():
    """_design_bell_delaware overwrote the unit-wrapped Kern U_calculated with a
    bare float and added U_clean as one. Both designs now go through the same
    results, with units. With specified_U both are sized at 575 W/m2K, so the
    geometry is the same and only the calculated U differs."""
    from processpi.units import Pressure as P
    from processpi.units.heat_transfer_coefficient import HeatTransferCoefficient as HTC

    kern = _run(_benzene_cooler())
    bell = _run(_benzene_cooler(), method="bell_delaware")
    assert bell["method"] == "bell_delaware"
    assert isinstance(kern["U_calculated"], HTC)
    assert isinstance(bell["U_calculated"], HTC)
    assert isinstance(bell["U_clean"], HTC)
    assert isinstance(bell["shell_dp"], P)
    assert isinstance(bell["tube_dp"], P)
    assert bell["tube_count"] == kern["tube_count"]
    assert _value(bell["U_calculated"]) < _value(kern["U_calculated"])
    assert _value(bell["U_clean"]) > _value(bell["U_calculated"])
