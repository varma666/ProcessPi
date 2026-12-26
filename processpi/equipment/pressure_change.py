"""
Pump and Compressor: flowsheet units that raise a stream's pressure.

    from processpi.components import Nitrogen, Water
    from processpi.equipment import Compressor, Pump
    from processpi.streams import MaterialStream
    from processpi.units import MassFlowRate, Pressure, Temperature

    water = MaterialStream("water", component=Water(), temperature=Temperature(25, "C"),
                           pressure=Pressure(1, "bar"), mass_flow=MassFlowRate(10, "kg/s"),
                           phase="liquid")
    discharge = MaterialStream("discharge")
    pump = Pump("P-101", outlet_pressure=Pressure(11, "bar"), efficiency=0.7)
    pump.connect_inlet("in", water)
    pump.connect_outlet("out", discharge)
    pump.simulate()         # hydraulic and shaft power, head, outlet temperature

Both are adiabatic machines with one inlet, ``in``, and one outlet, ``out``.
The efficiency is the one of Perry's Chemical Engineers' Handbook, 8th ed.,
Eq. (4-167), p. 4-16: the isentropic enthalpy rise over the actual one,
eta = (dH)_S / dH. All the shaft work goes into the fluid (Eq. (4-163),
Ws = dH): losses outside the fluid (bearings, seals, the driver) are not part
of it. Perry gives ranges, not one value (compressors "usually in the range of
0.7 to 0.8", p. 4-16), so the efficiency has no default.

Pump (a liquid). Perry p. 4-17: the isentropic work is V (P2 - P1),
Eq. (4-168), and the actual enthalpy change, with Cp, V and the volume
expansivity beta taken constant at their inlet values, is

    dH = Cp dT + V (1 - beta T) dP                                  (4-169)

So with dH = V dP / eta the outlet temperature rises by

    dT = V dP (1/eta - 1 + beta T1) / Cp

The hydraulic power, Perry's pump power output (Eq. (10-52), p. 10-27, with
the head in Pa), is Q dP = m V dP, and the shaft power is the hydraulic power
over the efficiency (Eq. (10-55)). The head in metres of liquid is
dP / (rho g0), g0 = 9.80665 m/s2 (standard gravity, Perry Table 1-14,
p. 1-20). beta = (1/V)(dV/dT)_P (Eq. (4-127), p. 4-13) is taken from the
slope of the component's liquid-density correlation at the inlet temperature.

Compressor (a gas, ideal gas). The isentropic outlet temperature T2s follows
from dS = Cp dT / T - R dP / P = 0 for the ideal gas (Perry p. 4-7), with the
component's temperature-dependent ideal-gas Cp:

    integral(Cp / T dT, T1, T2s) = R ln(P2 / P1)

With a constant Cp this is Perry's Eq. (10-76), p. 10-45,
T2s = T1 (P2/P1)^((k-1)/k), k = Cp / (Cp - R). The isentropic enthalpy rise
is integral(Cp dT, T1, T2s); the actual one is that over the efficiency
(Eq. (4-167)), which fixes the outlet temperature T2, and the power is
m dH (Eq. (4-164)). With a constant Cp the efficiency is Perry's
(T2s - T1) / (T2 - T1), Eq. (10-78).
"""

import warnings
from math import isfinite, log
from typing import Callable, Dict, Optional

from ..constants import R_UNIVERSAL
from ..units import (
    Density, MassFlowRate, MolarFlowRate, Pressure, SpecificHeat, Temperature, VolumetricFlowRate,
)
from .base import Equipment
from .mixing import _SIMPSON_INTERVALS, _mass_flow_kg_s, _phase_name, _species, _state, _write_state

# Standard gravity, m/s2: Perry's 8th ed., Table 1-14, p. 1-20.
G0 = 9.80665

# ``Temperature`` rounds its base value to 4 decimals (processpi/units/temperature.py),
# so a property evaluated through it does not change within 1e-4 K.
_TEMPERATURE_RESOLUTION_K = 1e-4

# Half-width, K, of the central difference that gives the liquid's volume
# expansivity from its density correlation.
_EXPANSIVITY_STEP_K = 0.5


def _check_efficiency(name: str, efficiency) -> float:
    if efficiency is None:
        raise ValueError(
            f"{name}: give the efficiency (0 < efficiency <= 1). There is no default; "
            "Perry's gives ranges, e.g. 0.7 to 0.8 for compressors (8th ed., p. 4-16)."
        )
    if isinstance(efficiency, bool) or not isinstance(efficiency, (int, float)) \
            or not isfinite(efficiency) or not 0.0 < efficiency <= 1.0:
        raise ValueError(f"{name}: efficiency must be a number above 0 and at most 1, not {efficiency!r}.")
    return float(efficiency)


def _simpson(f: Callable[[float], float], a: float, b: float) -> float:
    """integral(f, a, b), composite Simpson's rule on _SIMPSON_INTERVALS intervals, as in Mixer."""
    if b == a:
        return 0.0
    h = (b - a) / _SIMPSON_INTERVALS
    s = 0.0
    for j in range(_SIMPSON_INTERVALS + 1):
        w = 1 if j in (0, _SIMPSON_INTERVALS) else (4 if j % 2 else 2)
        s += w * f(a + j * h)
    return s * h / 3.0


def _newton(name: str, f: Callable[[float], float], dfdt: Callable[[float], float], t: float,
            accept_below: Optional[float] = None) -> float:
    """
    Newton's method on a function that rises with temperature, to a step
    below 1e-9 K.

    The functions solved here integrate a heat capacity that is evaluated
    through ``Temperature``, which keeps 1e-4 K, so they are very fine
    staircases and the iteration can end up stepping back and forth across a
    riser without ever taking a step below 1e-9 K. With ``accept_below``, an
    iteration that has not stopped after 50 steps is accepted when its last
    step is smaller than that many kelvins; without it, it is an error.
    """
    step = 0.0
    for _ in range(50):
        step = f(t) / dfdt(t)
        t -= step
        if abs(step) < 1e-9:
            return t
    if accept_below is not None and abs(step) < accept_below:
        return t
    raise RuntimeError(f"{name}: the outlet temperature did not converge.")


def _without_ideal_gas_cp(species) -> list:
    """Names of the species that have no ideal-gas heat capacity data."""
    return [cls.name for cls in species if not (
        getattr(cls, "_ideal_gas_heat_capacity_constants", None)
        or getattr(cls, "_ideal_gas_heat_capacity_polynomial", None))]


def _ideal_gas_cp(species, pressure: Pressure) -> Callable[[float], float]:
    """cp(T), J/kg-K, of the gas with the species' ideal-gas heat capacities; it depends on temperature only."""
    def cp(t: float) -> float:
        return _state(species, Temperature(t, "K"), pressure, "gas").specific_heat().to("J/kgK").value
    return cp


def _isentropic_change(solve: Callable, cp: Callable[[float], float], cp1: float, r: float,
                       t1: float, ratio: float):
    """
    (T2s in K, enthalpy change in J/kg) of an ideal gas taken isentropically
    from t1 through the pressure ratio P2/P1 (above 1: compression, below 1:
    expansion): integral(Cp/T dT, T1, T2s) = R ln(P2/P1). Starts from the
    constant-Cp answer (Perry's Eq. (10-76) with k at the inlet, cp1 = cp(t1)),
    then ``solve`` (Newton).
    """
    t2s = solve(lambda t: _simpson(lambda x: cp(x) / x, t1, t) - r * log(ratio),
                lambda t: cp(t) / t, t1 * ratio ** (r / cp1))
    return t2s, _simpson(cp, t1, t2s)


def _temperature_at_enthalpy(solve: Callable, cp: Callable[[float], float], t1: float, dh: float,
                             guess: float) -> float:
    """T2 in K where integral(Cp dT, T1, T2) = dh (J/kg), from ``guess``."""
    return solve(lambda t: _simpson(cp, t1, t) - dh, cp, guess)


def _inlet(unit: Equipment):
    inlet = unit.inlets["in"]
    if inlet is None:
        raise ValueError(f"{unit.name}: inlet port 'in' is not connected.")
    if unit.outlets["out"] is None:
        raise ValueError(f"{unit.name}: outlet port 'out' is not connected.")
    species = _species(inlet, unit.name)
    if inlet.temperature is None or inlet.pressure is None:
        raise ValueError(f"{unit.name}: stream '{inlet.name}' needs a temperature and a pressure.")
    phase = _phase_name(inlet.phase or inlet.component.phase())
    mass = _mass_flow_kg_s(inlet, float(inlet.component.molecular_weight), unit.name)
    if not isfinite(mass) or mass < 0:
        raise ValueError(f"{unit.name}: stream '{inlet.name}' has mass flow {mass} kg/s.")
    return inlet, species, phase, mass


def _outlet_pressure(p_out_pa: float, inlet_pressure: Pressure) -> Pressure:
    """The outlet pressure in the inlet's unit."""
    unit = getattr(inlet_pressure, "original_unit", "Pa")
    try:
        return Pressure(p_out_pa, "Pa").to(unit)
    except (TypeError, ValueError):
        return Pressure(p_out_pa, "Pa")


class Pump(Equipment):
    """
    Raises the pressure of a liquid stream.

    Args:
        name: unit name.
        outlet_pressure: discharge pressure (absolute).
        pressure_rise: discharge minus suction pressure, instead of
            ``outlet_pressure``. Give exactly one of the two.
        efficiency: (dH)_S / dH, above 0 and at most 1 (Perry's 8th ed.,
            Eq. (4-167)). Required.

    Ports: inlet ``in``, outlet ``out``. The inlet must be a single-phase
    liquid; a gas belongs in a ``Compressor``.

    ``simulate()`` returns (and keeps as ``self.data``) the outlet temperature
    and pressure, the pressure rise, the head in metres of liquid, the
    volumetric flow, the hydraulic and shaft powers in W, the temperature
    rise, and the inlet density, heat capacity and volume expansivity used.
    """

    def __init__(self, name: str, outlet_pressure: Optional[Pressure] = None,
                 pressure_rise: Optional[Pressure] = None, efficiency: Optional[float] = None):
        if (outlet_pressure is None) == (pressure_rise is None):
            raise ValueError(f"{name}: give either outlet_pressure or pressure_rise, not both or neither.")
        for label, value in (("outlet_pressure", outlet_pressure), ("pressure_rise", pressure_rise)):
            if value is not None and not isinstance(value, Pressure):
                raise TypeError(f"{name}: {label} must be a Pressure, not {type(value).__name__}.")
        super().__init__(name, inlet_names=["in"], outlet_names=["out"])
        self.outlet_pressure = outlet_pressure
        self.pressure_rise = pressure_rise
        self.efficiency = _check_efficiency(name, efficiency)
        self.data: Dict = {}

    def simulate(self) -> Dict:
        inlet, species, phase, mass = _inlet(self)
        if phase == "gas":
            raise ValueError(
                f"{self.name}: stream '{inlet.name}' is a gas. A pump takes a liquid; "
                "use a Compressor for a gas."
            )
        if phase != "liquid":
            raise ValueError(f"{self.name}: stream '{inlet.name}' is {phase}; a pump takes a single-phase liquid.")

        t1 = inlet.temperature.to("K").value
        p1 = inlet.pressure.to("Pa").value
        if self.outlet_pressure is not None:
            p2 = self.outlet_pressure.to("Pa").value
            if p2 < p1:
                raise ValueError(
                    f"{self.name}: the outlet pressure ({p2:.6g} Pa) is below the inlet pressure "
                    f"({p1:.6g} Pa). A pump cannot lower the pressure."
                )
        else:
            p2 = p1 + self.pressure_rise.to("Pa").value
        dp = p2 - p1
        eta = self.efficiency

        # Inlet properties, held constant through the pump (Perry's 8th ed., p. 4-17).
        state = _state(species, inlet.temperature, inlet.pressure, "liquid")
        rho = state.density().to("kg/m3").value
        cp = state.specific_heat().to("J/kgK").value
        beta = self._expansivity(species, t1, inlet.pressure, rho)
        v = 1.0 / rho                              # m3/kg

        q = mass * v                               # m3/s
        hydraulic = q * dp                         # W, = m (dH)_S, Eq. (4-168)
        shaft = hydraulic / eta                    # W, Eq. (4-167) / (10-55)
        dh = v * dp / eta                          # J/kg
        dt = (dh - v * (1.0 - beta * t1) * dp) / cp     # Eq. (4-169)
        t2 = t1 + dt

        temperature = Temperature(t2, "K")
        pressure = _outlet_pressure(p2, inlet.pressure)
        component = _state(species, temperature, pressure, "liquid")
        _write_state(self.outlets["out"], component, temperature, pressure, "liquid", mass)

        self.data = {
            "outlet_temperature": temperature,
            "outlet_pressure": pressure,
            "pressure_rise": Pressure(dp, "Pa"),
            "head_m": dp / (rho * G0),
            "volumetric_flow": VolumetricFlowRate(q, "m3/s"),
            "mass_flow": MassFlowRate(mass, "kg/s"),
            "hydraulic_power_w": hydraulic,
            "shaft_power_w": shaft,
            "efficiency": eta,
            "temperature_rise_k": dt,
            "density": Density(rho, "kg/m3"),
            "specific_heat": SpecificHeat(cp, "J/kgK"),
            "expansivity_per_k": beta,
        }
        return self.data

    @staticmethod
    def _expansivity(species, t_k: float, pressure: Pressure, rho: float) -> float:
        """beta = -(1/rho) d(rho)/dT, 1/K, from the liquid-density correlation around t_k."""
        h = _EXPANSIVITY_STEP_K

        def density(t: float) -> float:
            return _state(species, Temperature(t, "K"), pressure, "liquid").density().to("kg/m3").value

        return -(density(t_k + h) - density(t_k - h)) / (2.0 * h * rho)


class Compressor(Equipment):
    """
    Compresses a gas stream adiabatically (ideal gas).

    Args:
        name: unit name.
        outlet_pressure: discharge pressure (absolute).
        pressure_ratio: discharge over suction pressure (at least 1), instead
            of ``outlet_pressure``. Give exactly one of the two.
        efficiency: isentropic efficiency (dH)_S / dH, above 0 and at most 1
            (Perry's 8th ed., Eq. (4-167)). Required.

    Ports: inlet ``in``, outlet ``out``. The inlet must be a gas whose
    components (pure, or in a ``Mixture``) have ideal-gas heat capacity data;
    a liquid belongs in a ``Pump``.

    ``simulate()`` returns (and keeps as ``self.data``) the outlet and
    isentropic outlet temperatures, the outlet pressure, the pressure ratio,
    the isentropic and shaft powers in W, the isentropic head in J/kg, and k =
    Cp/Cv at the inlet. A warning is given when the outlet would not be all
    gas at its temperature and pressure.
    """

    def __init__(self, name: str, outlet_pressure: Optional[Pressure] = None,
                 pressure_ratio: Optional[float] = None, efficiency: Optional[float] = None):
        if (outlet_pressure is None) == (pressure_ratio is None):
            raise ValueError(f"{name}: give either outlet_pressure or pressure_ratio, not both or neither.")
        if outlet_pressure is not None and not isinstance(outlet_pressure, Pressure):
            raise TypeError(f"{name}: outlet_pressure must be a Pressure, not {type(outlet_pressure).__name__}.")
        if pressure_ratio is not None and (
                isinstance(pressure_ratio, bool) or not isinstance(pressure_ratio, (int, float))
                or not isfinite(pressure_ratio) or pressure_ratio < 1.0):
            raise ValueError(f"{name}: pressure_ratio must be a number of at least 1, not {pressure_ratio!r}.")
        super().__init__(name, inlet_names=["in"], outlet_names=["out"])
        self.outlet_pressure = outlet_pressure
        self.pressure_ratio = None if pressure_ratio is None else float(pressure_ratio)
        self.efficiency = _check_efficiency(name, efficiency)
        self.data: Dict = {}

    def simulate(self) -> Dict:
        inlet, species, phase, mass = _inlet(self)
        if phase == "liquid":
            raise ValueError(
                f"{self.name}: stream '{inlet.name}' is a liquid. A compressor takes a gas; "
                "use a Pump for a liquid."
            )
        if phase != "gas":
            raise ValueError(f"{self.name}: stream '{inlet.name}' is {phase}; a compressor takes a single-phase gas.")
        missing = _without_ideal_gas_cp(species)
        if missing:
            raise ValueError(
                f"{self.name}: {', '.join(missing)} has no ideal-gas heat capacity data, "
                "which the compressor needs."
            )

        t1 = inlet.temperature.to("K").value
        p1 = inlet.pressure.to("Pa").value
        if not (isfinite(p1) and p1 > 0):
            raise ValueError(f"{self.name}: the inlet pressure must be positive, not {p1!r} Pa.")
        if self.outlet_pressure is not None:
            p2 = self.outlet_pressure.to("Pa").value
            if p2 < p1:
                raise ValueError(
                    f"{self.name}: the outlet pressure ({p2:.6g} Pa) is below the inlet pressure "
                    f"({p1:.6g} Pa). A compressor cannot lower the pressure."
                )
        else:
            p2 = p1 * self.pressure_ratio
        ratio = p2 / p1
        eta = self.efficiency

        mw = float(inlet.component.molecular_weight)
        r = R_UNIVERSAL * 1000.0 / mw              # J/kg-K

        cp = _ideal_gas_cp(species, inlet.pressure)
        cp1 = cp(t1)
        k = cp1 / (cp1 - r)

        # Isentropic: integral(Cp/T dT, T1, T2s) = R ln(P2/P1).
        t2s, dh_s = _isentropic_change(self._solve, cp, cp1, r, t1, ratio)     # K, J/kg
        dh = dh_s / eta                            # Eq. (4-167)
        t2 = _temperature_at_enthalpy(self._solve, cp, t1, dh, t1 + (t2s - t1) / eta)

        temperature = Temperature(t2, "K")
        pressure = _outlet_pressure(p2, inlet.pressure)
        component = _state(species, temperature, pressure, "gas")
        _write_state(self.outlets["out"], component, temperature, pressure, "gas", mass)
        self._check_phase(species, temperature, pressure)

        self.data = {
            "outlet_temperature": temperature,
            "isentropic_outlet_temperature": Temperature(t2s, "K"),
            "outlet_pressure": pressure,
            "pressure_ratio": ratio,
            "mass_flow": MassFlowRate(mass, "kg/s"),
            "molar_flow": MolarFlowRate(mass * 1000.0 / mw, "mol/s"),
            "isentropic_head_j_kg": dh_s,
            "isentropic_power_w": mass * dh_s,
            "shaft_power_w": mass * dh,
            "efficiency": eta,
            "heat_capacity_ratio": k,
        }
        return self.data

    def _solve(self, f: Callable[[float], float], dfdt: Callable[[float], float], t: float) -> float:
        """
        Newton's method on a function that rises with temperature; an
        iteration that ends up stepping across a riser of the heat capacity
        staircase is accepted (see ``_newton``).
        """
        return _newton(self.name, f, dfdt, t, accept_below=_TEMPERATURE_RESOLUTION_K)

    def _check_phase(self, species, temperature: Temperature, pressure: Pressure) -> None:
        """Warn when the compressed gas would not be all gas at its own state."""
        try:
            free = _state(species, temperature, pressure, None).phase()
        except (ValueError, OverflowError):
            return
        if _phase_name(free) != "gas":
            warnings.warn(
                f"{self.name}: the outlet is taken as gas, but at {temperature.to('C')} and "
                f"{pressure.to('bar')} it would be {free}. Part of it would condense.",
                stacklevel=3,
            )
