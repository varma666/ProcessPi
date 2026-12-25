# Gas flow: isothermal pressure drop

The pipe calculation of `PipelineEngine` uses one density, the density at the
inlet, for the whole pipe. That is right for a liquid. A gas expands as its
pressure falls, so it speeds up and loses more pressure than the
constant-density formula says. Crane Technical Paper No. 410M (metric edition,
p. 1-7) puts the limit of "reasonable accuracy" at a pressure drop of about
10 % of the inlet pressure.

Nitrogen at 25 °C and 5 bar in a 4 in STD pipe (bore 102.26 mm):

| Flow | Length | Default calculation | Share of inlet pressure | Isothermal | Default is low by |
|------|--------|---------------------|-------------------------|------------|-------------------|
| 0.8 kg/s | 200 m | 28.20 kPa | 5.6 % | 29.15 kPa | 3.3 % |
| 1.5 kg/s | 100 m | 48.38 kPa | 9.7 % | 51.69 kPa | 6.4 % |
| 2.0 kg/s | 200 m | 170.71 kPa | 34 % | 230.16 kPa | 25.8 % |

## The warning

Nothing changes in the default calculation. When the fluid is a gas, the inlet
pressure is known and the calculated drop is above 10 % of it, the run gives a
`UserWarning` that says the result is low and names the option below. The
numbers are the same as before.

The inlet pressure is `inlet_pressure` given to `fit()`, otherwise the pressure
of the `fluid` component when the density is the component's own. With a
`density` given and no `inlet_pressure` the pressure is not known, and there is
no warning.

## `fit(gas_flow="isothermal")`

A single pipe of given size is rated by the isothermal equation, Perry's
Chemical Engineers' Handbook, 8th ed., Eq. (6-114), p. 6-23 (the "complete
isothermal equation" of Crane TP-410M, Equation 1-6, p. 1-8):

```
p1^2 - p2^2 = G^2 (R T / Mw) [ 4 f L / D + 2 ln(p1 / p2) ]
```

`G` is the mass velocity (mass flow over flow area) and `f` the Fanning
friction factor, so `4 f L / D` is the Darcy factor times `L / D`. The first
term in the brackets is friction, the second the acceleration of the gas. The
equation is solved for the outlet pressure `p2` by iteration.

What goes in:

- **The gas.** `R T / Mw` is `p1 / rho1` for an ideal gas, so the inlet
  pressure and the density at the inlet are all the equation needs: a `fluid`
  component at the inlet state, or `density` with `inlet_pressure`. The
  pressure is absolute. An `inlet_pressure` that differs from the pressure of
  the fluid component (whose density would then belong to another pressure)
  raises `ValueError`; so does a missing inlet pressure, and a fluid that is a
  liquid.
- **The friction factor** is the engine's own (Colebrook-White at the pipe
  Reynolds number). The Reynolds number is `G D / viscosity`, the same along
  the pipe at constant temperature, so one friction factor holds for all of
  it.
- **Fittings** enter as their K, added to `4 f L / D`: Perry (p. 6-24, on
  adiabatic flow) adds fitting losses to this term "using the same velocity
  head loss values as for incompressible flow", and warns that this "may cause
  large errors when the flow area is greatly reduced", as in a restricting
  orifice. The K of each fitting is the one the default calculation uses. Do
  not add an `exit` fitting: the equation already carries the kinetic energy
  of the gas to the outlet (Perry, p. 6-24, calls an exit loss in this term
  an error).
- **Elevation** is not part of the equation, which is for a horizontal pipe.
  The static head of the default calculation (at the inlet density) is added
  as it is. The gas only gets lighter along the pipe, so this is an upper
  bound of a term that is small for a gas (554 Pa per 10 m of rise for the
  nitrogen above).

## The limit (choking)

The isothermal equation has a largest flow for a given inlet pressure. Perry
gives it on the same page: the mass velocity cannot exceed
`p2 sqrt(Mw / (R T))`, where the outlet velocity reaches `sqrt(R T / Mw)`
(an outlet Mach number of `1 / sqrt(k)`). In terms of the resistance
`N = 4 f L / D + K` and `a = G^2 / (rho1 p1)`, a flow can pass only while
`N <= 1 / a - 1 + ln(a)`.

A flow above that raises `ValueError` with the largest flow the pipe can pass;
the outlet pressure is never negative. Perry notes that the limit "is not
physically meaningful for isothermal flow because at such high velocities, and
high rates of expansion, isothermal conditions are not maintained": close to
it the flow is nearer adiabatic, which this option does not calculate. Read a
result near the limit (`resistance` close to `max_resistance`) with that in
mind.

## Results

`results.total_pressure_drop` is the isothermal drop. The pipe component keeps
its keys: `major_dp` and `minor_dp` are the friction and fitting losses at the
density of the average pressure `(p1 + p2) / 2`, which is what the friction
term of the equation amounts to (Perry, p. 6-23), and `elevation_dp` the
static head. It gains `acceleration_dp`, `inlet_pressure` and
`outlet_pressure`. `velocity` is the inlet velocity.

`results.results["summary"]["gas_flow"]` holds the numbers as plain SI values:
`inlet_pressure_Pa`, `outlet_pressure_Pa`, `pressure_drop_Pa`,
`friction_dp_Pa`, `fittings_dp_Pa`, `acceleration_dp_Pa`, `elevation_dp_Pa`,
`constant_density_pressure_drop_Pa` (the default calculation, for
comparison), `resistance`, `max_resistance`, `inlet_density_kg_m3`,
`outlet_density_kg_m3`, `inlet_velocity_m_s`, `outlet_velocity_m_s` and
`limiting_velocity_m_s`.

The head and the pump power of the summary are still worked out from the
pressure drop with the inlet density, as in the default calculation.

## Example

```python
import warnings

from processpi.components import Nitrogen
from processpi.pipelines.engine import PipelineEngine
from processpi.units import Diameter, Length, MassFlowRate, Pressure, Temperature

nitrogen = Nitrogen(temperature=Temperature(25, "C"), pressure=Pressure(5, "bar"))
line = dict(
    fluid=nitrogen,
    mass_flowrate=MassFlowRate(2.0, "kg/s"),
    nominal_diameter=Diameter(4, "in"),      # 4 in STD, bore 102.26 mm
    length=Length(200, "m"),
)

with warnings.catch_warnings():
    warnings.simplefilter("ignore", UserWarning)   # the warning described above
    default = PipelineEngine().fit(**line).run()
gas = PipelineEngine().fit(**line, gas_flow="isothermal").run()

numbers = gas.results["summary"]["gas_flow"]
print(f"Default (constant density): {default.total_pressure_drop.to('kPa').original_value:8.2f} kPa")
print(f"Isothermal:                 {gas.total_pressure_drop.to('kPa').original_value:8.2f} kPa")
print(f"  friction                  {numbers['friction_dp_Pa'] / 1000:8.2f} kPa")
print(f"  acceleration              {numbers['acceleration_dp_Pa'] / 1000:8.2f} kPa")
print(f"Outlet pressure:            {numbers['outlet_pressure_Pa'] / 1000:8.2f} kPa")
print(f"Velocity in / out:          {numbers['inlet_velocity_m_s']:.2f} / {numbers['outlet_velocity_m_s']:.2f} m/s")
print(f"Limiting velocity:          {numbers['limiting_velocity_m_s']:.2f} m/s")
print(f"Resistance N / largest N:   {numbers['resistance']:.2f} / {numbers['max_resistance']:.2f}")
```

```
Default (constant density):   170.71 kPa
Isothermal:                   230.16 kPa
  friction                    221.75 kPa
  acceleration                  8.41 kPa
Outlet pressure:              269.84 kPa
Velocity in / out:          43.10 / 79.86 m/s
Limiting velocity:          297.48 m/s
Resistance N / largest N:   32.53 / 42.78
```

## Checked against

- Crane TP-410M, Example 4-18 (p. 4-11): a natural gas line of 333.6 mm bore,
  160 km long, from 90 to 20 bar absolute at 4 °C. Crane's answer by its
  Simplified Compressible Flow formula (this equation without the acceleration
  term) is 122 400 m³/h at metric standard conditions; the equation here gives
  122 446 m³/h for the same friction factor, 0.04 % higher. The acceleration
  term is worth 0.02 % of the flow in a line that long. Through the engine,
  with its own friction factor (0.01284 against the 0.0128 Crane reads from a
  chart), the outlet comes to 19.5 bar against the book's 20; the default
  calculation gives a drop of 42.9 bar where the book has 70.
- A small drop: at 0.5 % of the inlet pressure the isothermal drop is 0.3 %
  above the default calculation, and the two meet as the drop goes to zero.

## Not covered

- Adiabatic flow (short lines, flow near the sonic limit, discharge to
  atmosphere): Perry Eqs. (6-123), (6-124) or Crane's net expansion factor Y.
- Networks, and sizing a pipe: `gas_flow` with a `network`, or with no
  diameter, raises `ValueError`. So does the Hazen-Williams method.
- A real gas whose compressibility factor changes along the pipe. With a
  density given for the inlet pressure the equation holds for a constant
  compressibility factor, since it only needs `p / rho` to stay constant.
