# Flowsheet units and recycle loops

`Mixer`, `Splitter` and `FlashDrum` are the stream units a flowsheet needs
around a column and between exchangers. Each is an `Equipment` with named
ports, so it connects into a `Flowsheet` like the column and the exchangers. A `Flowsheet`
converges recycle loops on tear streams (see below).

## Example: flashing a benzene/toluene feed

A 50/50 benzene/toluene liquid at 25 C and 1 atm, 100 mol/s, is heated and
flashed at 95 C. The drum liquid is split into two equal outlets.

```python
from processpi.components import Benzene, Mixture, Toluene
from processpi.equipment import FlashDrum, Splitter
from processpi.integration.flowsheet import Flowsheet
from processpi.streams import MaterialStream
from processpi.units import MolarFlowRate, Pressure, Temperature

t, p = Temperature(25, "C"), Pressure(1, "atm")
feed = MaterialStream(
    "feed",
    component=Mixture({Benzene: 0.5, Toluene: 0.5}, temperature=t, pressure=p, phase="liquid"),
    temperature=t, pressure=p, molar_flow=MolarFlowRate(100, "mol/s"), phase="liquid",
)
vapor, liquid = MaterialStream("vapor"), MaterialStream("liquid")
product, purge = MaterialStream("product"), MaterialStream("purge")

drum = FlashDrum("V-101", temperature=Temperature(95, "C"))   # P: the feed's
split = Splitter("S-101", {"product": 0.5, "purge": 0.5})

fs = Flowsheet("Flash")
fs.connect(feed, drum, "in")
fs.connect(liquid, drum, "liquid", split, "in")
drum.connect_outlet("vapor", vapor)
split.connect_outlet("product", product)
split.connect_outlet("purge", purge)
fs.run()
```

| `drum.data` key | Value |
|---|---|
| `vapor_fraction` | 0.4238 |
| `k_values` | Benzene 1.5472, Toluene 0.6262 |
| `vapor_composition` | Benzene 0.6280, Toluene 0.3720 |
| `liquid_composition` | Benzene 0.4059, Toluene 0.5941 |
| `duty_w` | 2426.9 kW (heating from 25 C, then vaporising) |

The streams: vapour 3.5314 kg/s, drum liquid 4.9812 kg/s, each splitter
outlet 2.4906 kg/s.

## Mixer

`Mixer(name, n_inlets=2, inlet_names=None, pressure=None)`: inlets `in1`,
`in2`, ... (or the names given), outlet `out`. Unconnected and zero-flow
inlets are skipped.

- Moles of every species are conserved exactly.
- Outlet temperature from the energy balance with ideal mixing (no heat of
  mixing): each inlet's heat capacity is integrated from its own temperature
  to the outlet temperature.
- Outlet pressure: the lowest inlet pressure, unless `pressure` is given.
- All inlets must be in the same single phase. If the mixed outlet would boil
  (or condense) at its state, a warning says a flash is needed.

## Splitter

`Splitter(name, fractions)`: inlet `in`; outlets `out1`, `out2`, ... for a
list, or named by the keys of a dict (`{"reflux": 0.75, "distillate": 0.25}`).
The fractions add up to 1. Every outlet has the inlet's temperature,
pressure, composition and phase.

## Valve

`Valve(name, pressure=None, pressure_drop=None)`: inlet `in`, outlet `out`.
Give the outlet pressure or the pressure drop.

- No heat and no work cross a valve, so the outlet has the inlet's enthalpy.
  It is found with the `FlashDrum` energy balance at a duty of zero (Perry's
  8th ed., p. 13-16, writes Eq. 13-17 around the valve and the drum after it
  combined). A liquid let down below its bubble point partly vaporises and
  cools.
- Enthalpies here do not depend on pressure, so a stream that stays liquid or
  gas leaves at its inlet temperature: the Joule-Thomson cooling of a real gas
  is not modelled.
- The outlet is one stream. When it is two-phase, `phase` is `"two-phase"`
  and `stream.vapor_fraction` holds the molar vapour fraction; a `FlashDrum`
  after it splits the phases as the valve left them.
- A valve cannot raise the pressure (`ValueError`).

The hot benzene/toluene liquid of the adiabatic `FlashDrum` example below (125 C,
3 atm) let down through a valve into a drum at the valve outlet's state:

```python
from processpi.components import Benzene, Mixture, Toluene
from processpi.equipment import FlashDrum, Valve
from processpi.integration.flowsheet import Flowsheet
from processpi.streams import MaterialStream
from processpi.units import MolarFlowRate, Pressure, Temperature

t, p = Temperature(125, "C"), Pressure(3, "atm")
feed = MaterialStream(
    "feed",
    component=Mixture({Benzene: 0.5, Toluene: 0.5}, temperature=t, pressure=p, phase="liquid"),
    temperature=t, pressure=p, molar_flow=MolarFlowRate(100, "mol/s"), phase="liquid",
)
letdown, vapor, liquid = MaterialStream("letdown"), MaterialStream("vapor"), MaterialStream("liquid")

valve = Valve("PV-101", pressure=Pressure(1, "atm"))
drum = FlashDrum("V-103")                     # T and P: the valve outlet's

fs = Flowsheet("Letdown")
fs.connect(feed, valve, "in")
fs.connect(letdown, valve, "out", drum, "in")
drum.connect_outlet("vapor", vapor)
drum.connect_outlet("liquid", liquid)
fs.run()
```

| `valve.data` key | Value |
|---|---|
| `phase` | `"two-phase"` |
| `temperature` | 93.26 C |
| `vapor_fraction` | 0.1716 |
| `pressure_drop` | 2.0265 bar |

The drum keeps the split (vapour fraction 0.1716, vapour Benzene 0.6813) and
needs no heat (`duty_w` 0.0): vapour 1.4170 kg/s, liquid 7.0956 kg/s, the
same as one adiabatic `FlashDrum` at 1 atm.

## FlashDrum

`FlashDrum(name, temperature=None, pressure=None, duty_w=None, adiabatic=False)`:
inlet `in`, outlets `vapor` and `liquid`. The drum temperature and pressure
default to the feed's.

- Equilibrium by Raoult's law, K = Psat(T) / P, as the distillation column
  uses. A component above its critical temperature goes to the vapour.
- The vapour fraction solves the Rachford-Rice equation, Perry's Chemical
  Engineers' Handbook, 8th ed., Eqs. (13-12) to (13-14), p. 13-15.
- A feed below its bubble point leaves as liquid only, one above its dew
  point as vapour only; the other outlet carries zero flow.
- `data["duty_w"]` is the heat added, in W, to bring the feed to the drum's
  state (negative when heat is removed), with ideal mixing.

### Adiabatic flash and a given duty

Give `duty_w` (heat added, W; negative removes heat; a `HeatFlow` also works)
or `adiabatic=True` (the same as `duty_w=0`) instead of `temperature`, and the
drum temperature is solved from the same energy balance. With a duty of zero
this is Perry's adiabatic flash (8th ed., p. 13-16, Eq. 13-17). A pure
component stays at its boiling point while the duty is between "all liquid"
and "all vapour" there, with the vapour share the duty pays for.

The benzene/toluene liquid of the first example, now hot and under pressure
(125 C, 3 atm, below its 134.4 C bubble point there), let down into a drum at
1 atm:

```python
from processpi.components import Benzene, Mixture, Toluene
from processpi.equipment import FlashDrum
from processpi.streams import MaterialStream
from processpi.units import MolarFlowRate, Pressure, Temperature

t, p = Temperature(125, "C"), Pressure(3, "atm")
feed = MaterialStream(
    "feed",
    component=Mixture({Benzene: 0.5, Toluene: 0.5}, temperature=t, pressure=p, phase="liquid"),
    temperature=t, pressure=p, molar_flow=MolarFlowRate(100, "mol/s"), phase="liquid",
)
vapor, liquid = MaterialStream("vapor"), MaterialStream("liquid")

drum = FlashDrum("V-102", pressure=Pressure(1, "atm"), adiabatic=True)
drum.connect_inlet("in", feed)
drum.connect_outlet("vapor", vapor)
drum.connect_outlet("liquid", liquid)
data = drum.simulate()
```

| `drum.data` key | Value |
|---|---|
| `temperature` | 93.26 C |
| `vapor_fraction` | 0.1716 |
| `k_values` | Benzene 1.4734, Toluene 0.5928 |
| `vapor_composition` | Benzene 0.6813, Toluene 0.3187 |
| `liquid_composition` | Benzene 0.4624, Toluene 0.5376 |
| `duty_w` | -12.5 W (zero to the 1e-4 K a `Temperature` keeps) |

Vapour 1.4170 kg/s, liquid 7.0956 kg/s. Run the other way, a duty of
2426.9 kW on the 25 C feed of the first example gives back its 95 C drum and
vapour fraction 0.4238.

## Recycle loops

`Flowsheet.run()` groups the units into loops and tears one stream in each
cycle (or the streams given as `tear_streams=[...]`). Each pass runs the
loop once; the tear stream's species molar flows, temperature and pressure
are compared with those the pass produced (Perry's 8th ed., p. 3-89).

| Argument | Default | Meaning |
|----------|---------|---------|
| `tear_streams` | chosen automatically | streams (or names) to tear |
| `method` | `"wegstein"` | or `"direct"` (successive substitution) |
| `max_iterations` | 100 | passes allowed per loop |
| `tolerance` | 1e-6 | largest relative change of a tear stream |
| `q_min`, `q_max` | -5, 0 | bounds on Wegstein's q |

Wegstein's update (Perry's 8th ed., p. 3-44) is applied to each variable:
x(k+1) = q x(k) + (1 - q) F(x(k)), with q = s / (s - 1) from the slope s of
the last two passes. q below 0 speeds up a loop that creeps towards the
answer; q = 0 is direct substitution.

A tear stream with no estimate starts empty, as if it carried no flow. If the
unit it feeds cannot run without it, give the stream an estimate (a component,
flow, temperature and pressure).

`run()` returns, and keeps as `fs.convergence`, a report:
`{"converged": True, "loops": [{"units", "tear_streams", "method",
"iterations", "error", "history", "converged"}]}`. A loop that runs out of
passes gives a warning and `"converged": False`.

## Example: a flash drum with liquid recycle

A 50/50 benzene/toluene liquid at 25 C is mixed with recycled liquid and
flashed at 95 C and 1 atm. Half the drum liquid is recycled, half leaves as
product.

```python
from processpi.components import Benzene, Mixture, Toluene
from processpi.equipment import FlashDrum, Mixer, Splitter
from processpi.integration.flowsheet import Flowsheet
from processpi.streams import MaterialStream
from processpi.units import MolarFlowRate, Pressure, Temperature

t, p = Temperature(25, "C"), Pressure(1, "atm")
feed = MaterialStream(
    "feed",
    component=Mixture({Benzene: 0.5, Toluene: 0.5}, temperature=t, pressure=p, phase="liquid"),
    temperature=t, pressure=p, molar_flow=MolarFlowRate(100, "mol/s"), phase="liquid",
)
mixed, vapor, liquid = MaterialStream("mixed"), MaterialStream("vapor"), MaterialStream("liquid")
product, recycle = MaterialStream("product"), MaterialStream("recycle")

mixer = Mixer("M-101")
drum = FlashDrum("V-101", temperature=Temperature(95, "C"))
split = Splitter("S-101", {"product": 0.5, "recycle": 0.5})

fs = Flowsheet("Flash with liquid recycle")
fs.connect(feed, mixer, "in1")
fs.connect(mixed, mixer, "out", drum, "in")
fs.connect(liquid, drum, "liquid", split, "in")
fs.connect(recycle, split, "recycle", mixer, "in2")   # the recycle loop
drum.connect_outlet("vapor", vapor)
split.connect_outlet("product", product)

report = fs.run()
fs.print_stream_table()
```

`fs.run()` finds the loop, tears `recycle` and converges in 4 passes
(`report["loops"][0]`). The drum vaporises 26.9 % of what it receives and needs
2427 kW (`drum.data["vapor_fraction"]`, `drum.data["duty_w"]`).

```
Flowsheet: Flash with liquid recycle
Stream        From            To              Phase        T, C   P, bar       kg/s      mol/s  Composition
-----------------------------------------------------------------------------------------------------------
feed          -               M-101:in1       liquid      25.00   1.0132     8.5126        100  Benzene 0.5000, Toluene 0.5000
mixed         M-101:out       V-101:in        liquid      51.82   1.0132     13.494     157.62  Benzene 0.4656, Toluene 0.5344
liquid        V-101:liquid    S-101:in        liquid      95.00   1.0132     9.9624     115.24  Benzene 0.4059, Toluene 0.5941
recycle       S-101:recycle   M-101:in2       liquid      95.00   1.0132     4.9812     57.622  Benzene 0.4059, Toluene 0.5941
vapor         V-101:vapor     -               gas         95.00   1.0132     3.5314     42.378  Benzene 0.6280, Toluene 0.3720
product       S-101:product   -               liquid      95.00   1.0132     4.9812     57.622  Benzene 0.4059, Toluene 0.5941
```

At steady state the vapour and the product leave with the drum's equilibrium
compositions, so together they are exactly one flash of the fresh feed at
95 C: 42.378 mol/s of vapour, the same as a single `FlashDrum` on the feed.

## Output

A flowsheet runs quietly. `Flowsheet(name, verbose=True)` prints each unit as
it runs and one line per recycle loop. `fs.stream_table()` returns one row
per stream (from, to, phase, temperature, pressure, mass and molar flow,
composition); `fs.print_stream_table()` prints it in C, bar, kg/s and mol/s.

To give all the connections at once, have the layout checked before it runs
and get one summary of the run, use the
[Flowsheet Engine](flowsheet_engine.md).
