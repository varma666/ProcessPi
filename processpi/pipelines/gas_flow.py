# processpi/pipelines/gas_flow.py
"""
Isothermal flow of a gas in a pipe: the pressure drop with the change of
density along the pipe taken into account.

The default pipe calculation of `PipelineEngine` uses one density, the one at
the inlet, for the whole pipe. That is the right model for a liquid and a good
one for a gas whose pressure drop is small: Crane Technical Paper No. 410M
(metric edition), p. 1-7, gives "reasonable accuracy" for a drop below about
10 % of the inlet pressure. Above that the gas expands, speeds up and loses
more pressure than the constant-density formula says.

`fit(gas_flow="isothermal")` rates a single pipe by the isothermal equation,
Perry's Chemical Engineers' Handbook, 8th ed., Eq. (6-114), p. 6-23 (the
"complete isothermal equation" of Crane TP-410M, Equation 1-6, p. 1-8):

    p1^2 - p2^2 = G^2 (R T / Mw) [4 f L / D + 2 ln(p1 / p2)]

with G the mass velocity (kg/m2.s) and f the Fanning friction factor, so
4 f L / D is the Darcy factor times L / D. The first term in the brackets is
friction, the second the acceleration of the gas as its density falls.

Derived here from that equation (each step is checked in the tests):

- R T / Mw = p1 / rho1 for an ideal gas, so the inlet pressure and the inlet
  density are all the gas data the equation needs.
- With x = p2 / p1, a = G^2 / (rho1 p1) and N = 4 f L / D, the equation reads
  1 - x^2 + 2 a ln(x) - a N = 0. Its left side is largest at x = sqrt(a),
  which is the limit Perry gives on the same page: the largest mass velocity
  is G = p2 sqrt(Mw / (R T)), the outlet velocity then being sqrt(R T / Mw)
  (an outlet Mach number of 1 / sqrt(k)).
- So a flow can pass only if N <= 1 / a - 1 + ln(a), and the outlet pressure
  is the root between x = sqrt(a) and x = 1.

Perry adds that this limit "is not physically meaningful for isothermal flow
because at such high velocities, and high rates of expansion, isothermal
conditions are not maintained": close to it the flow is nearer adiabatic,
which this module does not calculate. The limit is used here only to refuse a
flow the equation has no answer for.
"""
from __future__ import annotations

import math
from typing import Any, Dict, Optional

from ..components import Component
from ..units import Pressure
from .pipes import _warn_at_caller

# The values `fit(gas_flow=...)` takes, besides None (the default calculation).
GAS_FLOW_MODELS = ("isothermal",)

# Crane TP-410M, p. 1-7: the constant-density formula is reasonably accurate
# for a gas when the pressure drop is below about 10 % of the inlet pressure.
INCOMPRESSIBLE_PRESSURE_DROP_RATIO = 0.10

# A fixed text, so Python shows the warning once for the calling line.
_GAS_DROP_WARNING = (
    "The fluid is a gas and the calculated pressure drop is more than 10 % of "
    "its inlet pressure. The drop was calculated with the inlet density over "
    "the whole pipe, which is reasonably accurate only below about 10 % "
    "(Crane TP-410M, p. 1-7), so the result is low. Pass "
    "gas_flow='isothermal' to fit() for the isothermal compressible "
    "calculation."
)


# --------------------------------------------------------------------------
# The equation
# --------------------------------------------------------------------------
def _positive(value: Any, what: str, allow_zero: bool = False) -> float:
    number = float(value)
    if not math.isfinite(number) or number < 0.0 or (number == 0.0 and not allow_zero):
        limit = "zero or more" if allow_zero else "more than zero"
        raise ValueError(f"{what} must be a finite number, {limit}; got {value!r}.")
    return number


def isothermal_max_resistance(
    inlet_pressure: float, inlet_density: float, mass_velocity: float
) -> float:
    """
    The largest resistance N = 4 f L / D + sum(K) (velocity heads) a pipe can
    have and still pass the mass velocity at the inlet pressure, in isothermal
    flow: N = 1 / a - 1 + ln(a), a = G^2 / (rho1 p1). Infinite at no flow.

    Derived from Perry Eq. (6-114), see the module text.
    """
    p1 = _positive(inlet_pressure, "inlet_pressure")
    rho1 = _positive(inlet_density, "inlet_density")
    g = _positive(mass_velocity, "mass_velocity", allow_zero=True)
    a = g * g / (rho1 * p1)
    if a == 0.0:
        return math.inf
    if a >= 1.0:
        return 0.0
    return 1.0 / a - 1.0 + math.log(a)


def isothermal_choked_mass_velocity(
    inlet_pressure: float, inlet_density: float, resistance: float
) -> float:
    """
    The largest mass velocity (kg/m2.s) the isothermal equation has an answer
    for, at the inlet pressure (Pa), the inlet density (kg/m3) and the total
    resistance N (velocity heads): the G at which `isothermal_max_resistance`
    equals N. The outlet velocity is then sqrt(p1 / rho1).
    """
    p1 = _positive(inlet_pressure, "inlet_pressure")
    rho1 = _positive(inlet_density, "inlet_density")
    n = _positive(resistance, "resistance", allow_zero=True)
    # u = 1 / a solves u - 1 - ln(u) = N; the left side rises from 0 at u = 1.
    lo, hi = 1.0 + n, 2.0 * (1.0 + n) + 2.0
    for _ in range(200):
        mid = 0.5 * (lo + hi)
        if mid - 1.0 - math.log(mid) < n:
            lo = mid
        else:
            hi = mid
        if hi - lo <= 1e-15 * hi:
            break
    return math.sqrt(rho1 * p1 / (0.5 * (lo + hi)))


def isothermal_flow(
    inlet_pressure: float, inlet_density: float, mass_velocity: float, resistance: float
) -> Dict[str, float]:
    """
    Outlet pressure of a horizontal pipe carrying an ideal gas at constant
    temperature, Perry 8th ed. Eq. (6-114), solved for p2.

    Args:
        inlet_pressure: p1, absolute, Pa.
        inlet_density: rho1, the gas density at the inlet, kg/m3. R T / Mw of
            the equation is p1 / rho1.
        mass_velocity: G = mass flow / flow area, kg/m2.s (rho1 times the
            inlet velocity).
        resistance: N, velocity heads: 4 f L / D of the pipe with the Fanning
            f (the Darcy f times L / D) plus the K of the fittings.

    Returns:
        A dict of plain SI numbers: `inlet_pressure`, `outlet_pressure`,
        `pressure_drop`; its two parts `friction_dp` (the N term) and
        `acceleration_dp` (the logarithmic term); `density_ratio`, the inlet
        density over the density at the average pressure (p1 + p2) / 2, which
        is the factor between `friction_dp` and the constant-density loss
        N G^2 / (2 rho1); `outlet_density`, `inlet_velocity`,
        `outlet_velocity`; `limiting_velocity`, sqrt(R T / Mw), and
        `limiting_outlet_pressure`, the outlet pressure at which the outlet
        velocity reaches it; `resistance` and `max_resistance`.

    Raises:
        ValueError: If the pipe cannot pass the flow at this inlet pressure
            (N above `isothermal_max_resistance`), or an input is not a
            positive number. The outlet pressure is never negative.
    """
    p1 = _positive(inlet_pressure, "inlet_pressure")
    rho1 = _positive(inlet_density, "inlet_density")
    g = _positive(mass_velocity, "mass_velocity", allow_zero=True)
    n = _positive(resistance, "resistance", allow_zero=True)

    rt_m = p1 / rho1                       # R T / Mw
    limiting_velocity = math.sqrt(rt_m)
    a = g * g / (rho1 * p1)                # (inlet velocity / limiting velocity)^2
    n_max = isothermal_max_resistance(p1, rho1, g)
    if a >= 1.0 or n > n_max:
        g_max = isothermal_choked_mass_velocity(p1, rho1, n)
        raise ValueError(
            "The pipe cannot pass this flow at this inlet pressure in isothermal "
            f"flow (choked): mass velocity {g:.6g} kg/m2.s, inlet pressure "
            f"{p1:.6g} Pa, resistance N = 4fL/D + K = {n:.6g}. The largest N this "
            f"flow can pass is {n_max:.6g}; the largest mass velocity this pipe "
            f"can pass is {g_max:.6g} kg/m2.s, where the outlet velocity reaches "
            f"sqrt(RT/Mw) = {limiting_velocity:.6g} m/s (Perry 8th ed., p. 6-23). "
            "Raise the inlet pressure, lower the flow or use a larger pipe."
        )

    # y = 1 - p2 / p1 is the root of h(y) = y (2 - y) + 2 a ln(1 - y) - a N on
    # [0, 1 - sqrt(a)], where h rises from -a N to a value of zero or more.
    # Solving for y instead of p2 keeps full precision at a small drop.
    def h(y: float) -> float:
        return y * (2.0 - y) + 2.0 * a * math.log1p(-y) - a * n

    lo, hi = 0.0, 1.0 - math.sqrt(a)
    y = 0.0
    if a > 0.0 and n > 0.0:
        for _ in range(200):
            value = h(y)
            if value == 0.0:
                break
            if value < 0.0:
                lo = y
            else:
                hi = y
            slope = 2.0 * ((1.0 - y) ** 2 - a) / (1.0 - y)
            y_next = y - value / slope if slope > 0.0 else lo - 1.0
            if not lo <= y_next <= hi:
                y_next = 0.5 * (lo + hi)
            if abs(y_next - y) <= 1e-15 * max(y_next, y):
                y = y_next
                break
            y = y_next

    p2 = p1 * (1.0 - y)
    spread = p1 / (2.0 - y)                # p1^2 / (p1 + p2)
    return {
        "inlet_pressure": p1,
        "outlet_pressure": p2,
        "pressure_drop": p1 * y,
        "friction_dp": a * n * spread,
        "acceleration_dp": -2.0 * a * math.log1p(-y) * spread,
        "density_ratio": 2.0 / (2.0 - y),
        "outlet_density": rho1 * (1.0 - y),
        "inlet_velocity": g / rho1,
        "outlet_velocity": g / (rho1 * (1.0 - y)),
        "limiting_velocity": limiting_velocity,
        "limiting_outlet_pressure": g * limiting_velocity,
        "resistance": n,
        "max_resistance": n_max,
    }


# --------------------------------------------------------------------------
# PipelineEngine side
# --------------------------------------------------------------------------
def check_gas_flow_inputs(data: Dict[str, Any]) -> Optional[str]:
    """
    The `gas_flow` value of `fit()` in its canonical form, checked against the
    other inputs: None (the default calculation) or "isothermal".

    Raises:
        ValueError: For any other value, or with a network, a pipe to be
            sized or the Hazen-Williams method, which the gas calculation
            does not cover.
    """
    value = data.get("gas_flow")
    if value is None:
        return None
    model = str(value).strip().lower()
    if model not in GAS_FLOW_MODELS:
        raise ValueError(
            f"gas_flow must be None or one of {list(GAS_FLOW_MODELS)}; got {value!r}."
        )
    if data.get("network") is not None:
        raise ValueError(
            f"gas_flow='{model}' rates a single pipe; a network is not covered."
        )
    if data.get("diameter") is None:
        raise ValueError(
            f"gas_flow='{model}' rates a pipe of a given size; sizing is not "
            "covered. Give nominal_diameter or internal_diameter, or a pipe "
            "that has one."
        )
    if str(data.get("method", "darcy_weisbach")).lower() == "hazen_williams":
        raise ValueError(
            f"gas_flow='{model}' needs a friction factor; the Hazen-Williams "
            "method (a formula for water) has none."
        )
    return model


def _fluid_is_gas(data: Dict[str, Any]) -> Optional[bool]:
    """True or False when the fluid says its phase, None when it is not known."""
    fluid = data.get("fluid")
    if not isinstance(fluid, Component):
        return None
    try:
        return fluid.phase() == "gas"
    except Exception:
        return None


def _inlet_pressure_pa(engine: Any) -> Optional[float]:
    """
    The inlet pressure, Pa: `inlet_pressure` of `fit()`, otherwise the pressure
    of the `fluid` when the density is the fluid's own (it is then the
    pressure that density was calculated at). None when neither is known.
    """
    given = engine._as_pressure(engine.data.get("inlet_pressure"))
    if given is not None:
        return given.to("Pa").value
    fluid = engine.data.get("fluid")
    if engine.data.get("density") is None and isinstance(fluid, Component):
        pressure = getattr(fluid, "pressure", None)
        if pressure is not None:
            return pressure.to("Pa").value
    return None


def gas_flow_calculation(engine: Any, calc: Dict[str, Any]) -> Dict[str, Any]:
    """
    The single-pipe result `calc` of `PipelineEngine._pipe_calculation`, as it
    is or rated as a gas.

    Without `gas_flow` in `fit()`, `calc` is returned untouched. A UserWarning
    is given when the fluid is known to be a gas, the inlet pressure is known
    and the drop is above 10 % of it (Crane TP-410M, p. 1-7).

    With `gas_flow="isothermal"` a copy is returned in which the friction and
    fitting losses are those of `isothermal_flow`:

    - The resistance N is read from `calc` itself: its friction and fitting
      losses divided by the inlet velocity head rho1 v1^2 / 2. The friction
      factor is therefore the engine's own, at the pipe Reynolds number, which
      is G D / viscosity and so the same along an isothermal pipe (constant
      viscosity). The fittings enter as their K, added to 4 f L / D "using the
      same velocity head loss values as for incompressible flow" (Perry 8th
      ed., p. 6-24, written there for adiabatic flow; it "may cause large
      errors when the flow area is greatly reduced").
    - `major_dp` and `minor_dp` are the default losses times
      `density_ratio`: the losses at the density of the average pressure,
      which is what the friction term of Eq. (6-114) amounts to (Perry,
      p. 6-23). `acceleration_dp` is the logarithmic term. Each entry of
      `fitting_losses` is scaled the same way.
    - `elevation_dp` is not part of Eq. (6-114), which is for a horizontal
      pipe. The engine's static head at the inlet density is kept as it is
      and added; the gas only gets lighter along the pipe, so this is an
      upper bound of a term that is small for a gas.

    Raises:
        ValueError: If the fluid is a liquid, the inlet pressure is not
            known or contradicts the fluid's, or the pipe cannot pass the
            flow.
    """
    data = engine.data
    model = data.get("gas_flow")
    total_default = calc["major_dp_pa"] + calc["minor_dp_pa"] + calc["elevation_dp_pa"]

    if model is None:
        # The default calculation: nothing here may change it or stop it, so
        # an inlet pressure that cannot be read just gives no warning. The
        # phase is asked for only when the drop is large.
        try:
            p1 = _inlet_pressure_pa(engine)
            large = bool(p1) and total_default > INCOMPRESSIBLE_PRESSURE_DROP_RATIO * p1
            warn = large and _fluid_is_gas(data) is True
        except Exception:
            warn = False
        if warn:
            _warn_at_caller(_GAS_DROP_WARNING)
        return calc

    is_gas = _fluid_is_gas(data)
    p1 = _inlet_pressure_pa(engine)
    if is_gas is False:
        raise ValueError(
            f"gas_flow='{model}' is for a gas; the fluid is a liquid at its "
            "temperature and pressure."
        )
    if p1 is None:
        raise ValueError(
            f"gas_flow='{model}' needs the inlet pressure: pass "
            "inlet_pressure=Pressure(...) (absolute) to fit(), with the density "
            "at that pressure."
        )
    fluid = data.get("fluid")
    if data.get("density") is None and isinstance(fluid, Component):
        p_fluid = fluid.pressure.to("Pa").value
        if not math.isclose(p_fluid, p1, rel_tol=1e-6):
            raise ValueError(
                f"inlet_pressure ({p1:.6g} Pa) is not the pressure of the fluid "
                f"({p_fluid:.6g} Pa), at which its density is calculated. Give "
                "the fluid at the inlet pressure, or the density at the inlet "
                "pressure with density=."
            )

    rho1 = engine._get_density().to("kg/m3").value
    v1 = calc["velocity"].to("m/s").value
    velocity_head = 0.5 * rho1 * v1 * v1
    friction_default = calc["major_dp_pa"] + calc["minor_dp_pa"]
    resistance = friction_default / velocity_head if velocity_head > 0.0 else 0.0

    flow = isothermal_flow(p1, rho1, rho1 * v1, resistance)
    ratio = flow["density_ratio"]
    elevation = calc["elevation_dp_pa"]
    total = flow["pressure_drop"] + elevation
    p2 = p1 - total
    if elevation > 0.0 and p2 < flow["limiting_outlet_pressure"]:
        raise ValueError(
            "The pipe cannot pass this flow at this inlet pressure in isothermal "
            f"flow (choked): with the static head of {elevation:.6g} Pa the outlet "
            f"pressure would be {p2:.6g} Pa, below the {flow['limiting_outlet_pressure']:.6g} Pa "
            "at which the outlet velocity reaches sqrt(RT/Mw) (Perry 8th ed., p. 6-23)."
        )

    fitting_losses = []
    for loss in calc.get("fitting_losses", []):
        scaled = dict(loss)
        for key in ("dp_Pa", "dp_k_Pa", "dp_le_Pa"):
            if scaled.get(key) is not None:
                scaled[key] = scaled[key] * ratio
        fitting_losses.append(scaled)

    major = calc["major_dp_pa"] * ratio
    minor = calc["minor_dp_pa"] * ratio
    out = dict(calc)
    out.update({
        "major_dp": Pressure(major, "Pa"),
        "minor_dp": Pressure(minor, "Pa"),
        "acceleration_dp": Pressure(flow["acceleration_dp"], "Pa"),
        "pressure_drop": Pressure(total, "Pa"),
        "major_dp_pa": major,
        "minor_dp_pa": minor,
        "fitting_losses": fitting_losses,
        "gas_flow": {
            "model": model,
            "inlet_pressure_Pa": p1,
            "outlet_pressure_Pa": p2,
            "pressure_drop_Pa": total,
            "friction_dp_Pa": major,
            "fittings_dp_Pa": minor,
            "acceleration_dp_Pa": flow["acceleration_dp"],
            "elevation_dp_Pa": elevation,
            "constant_density_pressure_drop_Pa": total_default,
            "resistance": resistance,
            "max_resistance": flow["max_resistance"],
            "inlet_density_kg_m3": rho1,
            "outlet_density_kg_m3": rho1 * p2 / p1,
            "inlet_velocity_m_s": v1,
            "outlet_velocity_m_s": v1 * p1 / p2,
            "limiting_velocity_m_s": flow["limiting_velocity"],
        },
    })
    return out


def report_gas_flow(results_out: Dict[str, Any], calc: Dict[str, Any]) -> None:
    """
    Adds the gas results of `gas_flow_calculation` to a single-pipe result:
    `summary["gas_flow"]`, and `acceleration_dp`, `inlet_pressure` and
    `outlet_pressure` on the pipe component. Nothing for the default
    calculation.
    """
    gas = calc.get("gas_flow")
    if not gas:
        return
    results_out["summary"]["gas_flow"] = dict(gas)
    results_out["components"][0].update({
        "acceleration_dp": calc["acceleration_dp"],
        "inlet_pressure": Pressure(gas["inlet_pressure_Pa"], "Pa"),
        "outlet_pressure": Pressure(gas["outlet_pressure_Pa"], "Pa"),
    })
