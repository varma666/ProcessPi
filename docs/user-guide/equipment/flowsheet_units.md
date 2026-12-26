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
- Inlets may be liquid, gas or two-phase (a `Valve` outlet, say). When they
  are not all in one phase, or the mixed outlet would boil or condense at its
  state, the outlet is flashed: the same energy balance as an adiabatic
  `FlashDrum` with every inlet as a feed, at the outlet pressure. The outlet
  can then be two-phase, with `stream.vapor_fraction`, and `data` adds
  `vapor_fraction` and `k_values`.

Steam into cold water, 1 kg/s each at 1 atm:

```python
from processpi.components import Water
from processpi.equipment import Mixer
from processpi.streams import MaterialStream
from processpi.units import MassFlowRate, Pressure, Temperature

p = Pressure(1, "atm")
water = MaterialStream("water", component=Water(temperature=Temperature(20, "C"), pressure=p, phase="liquid"),
                       temperature=Temperature(20, "C"), pressure=p, mass_flow=MassFlowRate(1, "kg/s"),
                       phase="liquid")
steam = MaterialStream("steam", component=Water(temperature=Temperature(150, "C"), pressure=p, phase="gas"),
                       temperature=Temperature(150, "C"), pressure=p, mass_flow=MassFlowRate(1, "kg/s"),
                       phase="gas")
mixed = MaterialStream("mixed")

mixer = Mixer("M-1")
mixer.connect_inlet("in1", water)
mixer.connect_inlet("in2", steam)
mixer.connect_outlet("out", mixed)
mixer.simulate()
```

The outlet is wet steam at the model's boiling point, 100.02 C, with
`vapor_fraction` 0.447; the steam tables (IAPWS-95) give 0.448 for the same
two inlets. With 0.1 kg/s of steam instead, all of it condenses and the water
leaves at 78.66 C (IAPWS-95: 78.50 C).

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

## Pump and Compressor

`Pump(name, outlet_pressure=None, pressure_rise=None, efficiency=...)` and
`Compressor(name, outlet_pressure=None, pressure_ratio=None, efficiency=...)`
raise the pressure of a stream: inlet `in`, outlet `out`. Give the outlet
pressure or the rise (pump) or ratio (compressor), and the efficiency.

- Both are adiabatic. The efficiency is the isentropic one, (dH)_S / dH,
  Perry's Chemical Engineers' Handbook, 8th ed., Eq. (4-167), p. 4-16, and
  all the shaft work goes into the fluid. It has no default: Perry gives
  ranges, not one value. Mechanical and driver losses are not included.
- The outlet keeps the inlet's mass flow and composition. A pressure drop
  (outlet below inlet) raises `ValueError`.

**Pump** (a single-phase liquid; a gas raises `ValueError`):

- Hydraulic power Q dP, Q the volumetric flow at the inlet (Perry's
  Eq. (10-52), p. 10-27, and the isentropic work V dP of Eq. (4-168),
  p. 4-17). Shaft power: hydraulic power / efficiency (Eq. (10-55)).
- Head in metres of liquid: dP / (rho g0), g0 = 9.80665 m/s2.
- Outlet temperature from Perry's Eq. (4-169), p. 4-17, dH = Cp dT +
  V (1 - beta T) dP, with Cp, V and the volume expansivity beta at the
  inlet: dT = V dP (1/efficiency - 1 + beta T1) / Cp. beta comes from the
  slope of the liquid's density correlation, so the temperature rise is as
  good as that slope. Against CoolProp, 1 to 11 bar at efficiency 0.7: 3.2 %
  low for benzene at 25 C, under 1 % off for toluene at 60 C and water at
  50 C, 6.5 % high for water at 25 C.

**Compressor** (a gas whose components have ideal-gas heat capacity data; a
liquid raises `ValueError`):

- Ideal gas with the components' temperature-dependent ideal-gas Cp
  (pure, or a `Mixture`). The isentropic outlet temperature T2s solves
  integral(Cp/T dT, T1, T2s) = R ln(P2/P1) (Perry p. 4-7); with a constant
  Cp this is Perry's Eq. (10-76), p. 10-45, T2s = T1 (P2/P1)^((k-1)/k).
- Power = m dH with dH = integral(Cp dT, T1, T2s) / efficiency; the
  outlet temperature T2 is where integral(Cp dT, T1, T2) = dH.
- A warning says when the outlet would condense at its own temperature and
  pressure.

### Example: compressing a gas and knocking out the condensate

Nitrogen with 10 % benzene (mole), 100 mol/s at 40 C and 1 atm, is compressed
to 5 atm and cooled back to 40 C in a flash drum. A 50/50 benzene/toluene
liquid is pumped from 1 to 3 atm.

```python
from processpi.components import Benzene, Mixture, Nitrogen, Toluene
from processpi.equipment import Compressor, FlashDrum, Pump
from processpi.integration.flowsheet import Flowsheet
from processpi.streams import MaterialStream
from processpi.units import MolarFlowRate, Pressure, Temperature

t, p = Temperature(40, "C"), Pressure(1, "atm")
gas = MaterialStream(
    "gas",
    component=Mixture({Nitrogen: 0.9, Benzene: 0.1}, temperature=t, pressure=p, phase="gas"),
    temperature=t, pressure=p, molar_flow=MolarFlowRate(100, "mol/s"), phase="gas",
)
compressed, vapor, liquid = MaterialStream("compressed"), MaterialStream("vapor"), MaterialStream("liquid")

compressor = Compressor("K-101", outlet_pressure=Pressure(5, "atm"), efficiency=0.75)
drum = FlashDrum("V-101", temperature=Temperature(40, "C"))   # P: the compressor's outlet

fs = Flowsheet("Compression and knock-out")
fs.connect(gas, compressor, "in")
fs.connect(compressed, compressor, "out", drum, "in")
drum.connect_outlet("vapor", vapor)
drum.connect_outlet("liquid", liquid)
fs.run()
fs.print_stream_table()

t, p = Temperature(25, "C"), Pressure(1, "atm")
feed = MaterialStream(
    "feed",
    component=Mixture({Benzene: 0.5, Toluene: 0.5}, temperature=t, pressure=p, phase="liquid"),
    temperature=t, pressure=p, molar_flow=MolarFlowRate(100, "mol/s"), phase="liquid",
)
pump = Pump("P-101", outlet_pressure=Pressure(3, "atm"), efficiency=0.6)
pump.connect_inlet("in", feed)
pump.connect_outlet("out", MaterialStream("pumped"))
pump.simulate()
```

```
Flowsheet: Compression and knock-out
Stream        From            To              Phase        T, C   P, bar       kg/s      mol/s  Composition
-----------------------------------------------------------------------------------------------------------
gas           -               K-101:in        gas         40.00   1.0132     3.3023        100  Nitrogen 0.9000, Benzene 0.1000
compressed    K-101:out       V-101:in        gas        219.13   5.0663     3.3023        100  Nitrogen 0.9000, Benzene 0.1000
vapor         V-101:vapor     -               gas         40.00   5.0663     2.8753     94.534  Nitrogen 0.9520, Benzene 0.0480
liquid        V-101:liquid    -               liquid      40.00   5.0663    0.42696     5.4659  Benzene 1.0000
```

| `compressor.data` key | Value |
|---|---|
| `isentropic_outlet_temperature` | 449.77 K (176.62 C) |
| `outlet_temperature` | 492.28 K (219.13 C) |
| `pressure_ratio` | 5.0 |
| `heat_capacity_ratio` | 1.3126 (k = Cp/Cv at the inlet) |
| `isentropic_head_j_kg` | 153437 J/kg |
| `isentropic_power_w` | 506.7 kW |
| `shaft_power_w` | 675.6 kW |

The drum condenses 55 % of the benzene (`drum.data["duty_w"]`: -855.9 kW to
cool and condense).

| `pump.data` key | Value |
|---|---|
| `volumetric_flow` | 0.009806 m3/s |
| `pressure_rise` | 202650 Pa |
| `head_m` | 23.81 m |
| `hydraulic_power_w` | 1987.3 W |
| `shaft_power_w` | 3312.1 W |
| `temperature_rise_k` | 0.1349 K |
| `expansivity_per_k` | 0.001099 1/K |

## Heater

`Heater(name, temperature=None, duty_w=None, vapor_fraction=None, pressure=None, pressure_drop=None)`
is a one-stream heater or cooler: inlet `in`, outlet `out`. The heat
exchangers of the package need two process streams and a geometry or a U;
this unit only takes the heat up or gives it off, and what supplies it
(steam, cooling water, a furnace) is not modelled. Give exactly one of:

- `temperature`: the outlet temperature. The duty follows.
- `duty_w`: the heat added, in W, negative for a cooler (a `HeatFlow` also
  works). The outlet temperature follows.
- `vapor_fraction`: the molar vapour fraction of the outlet. 0 is the
  saturated liquid at its bubble point, 1 the saturated vapour at its dew
  point (Perry's Chemical Engineers' Handbook, 8th ed., p. 13-15), and a
  value in between a partial vaporisation or condensation. The outlet
  temperature and the duty follow.

How it works:

- The duty is the enthalpy the stream gains: Perry's steady-flow energy
  balance, Eq. (4-155), p. 4-15, with no shaft work and no change of kinetic
  or potential energy. It is worked out with the `FlashDrum` energy balance,
  so a `Heater` followed by a `FlashDrum` at the heater outlet's state gives
  the split of one `FlashDrum` with the heater's duty, and that drum needs no
  heat. `heater.data["duty_w"]` is negative when heat is removed.
- The outlet pressure is the inlet's unless `pressure` (outlet pressure) or
  `pressure_drop` is given. A heater cannot raise the pressure
  (`ValueError`). Enthalpies here do not depend on pressure, so the pressure
  only moves the bubble and dew points.
- The outlet is one stream, written like a `Valve` outlet: when it is
  two-phase, `phase` is `"two-phase"` and `stream.vapor_fraction` holds the
  molar vapour fraction.
- A pure component boils at one temperature. Given a duty or a
  `vapor_fraction` it leaves as a wet vapour at its boiling point. Given its
  boiling point as `temperature`, it keeps the vapour fraction it arrives
  with, as in an isothermal `FlashDrum`.
- A stream with no flow gets its outlet state and a duty of zero; it cannot
  take up a duty that is not zero (`ValueError`).

### Example: preheat, flash and condense

The 50/50 benzene/toluene feed of the first example is 40 % vaporised in a
heater, the drum after it separates the phases, and a second heater condenses
the vapour to its bubble point.

```python
from processpi.components import Benzene, Mixture, Toluene
from processpi.equipment import FlashDrum, Heater
from processpi.integration.flowsheet import Flowsheet
from processpi.streams import MaterialStream
from processpi.units import MolarFlowRate, Pressure, Temperature

t, p = Temperature(25, "C"), Pressure(1, "atm")
feed = MaterialStream(
    "feed",
    component=Mixture({Benzene: 0.5, Toluene: 0.5}, temperature=t, pressure=p, phase="liquid"),
    temperature=t, pressure=p, molar_flow=MolarFlowRate(100, "mol/s"), phase="liquid",
)
hot, vapor, liquid = MaterialStream("hot"), MaterialStream("vapor"), MaterialStream("liquid")
condensate = MaterialStream("condensate")

heater = Heater("E-101", vapor_fraction=0.4)      # vaporise 40 % (mole)
drum = FlashDrum("V-101")                         # T and P: the heater outlet's
condenser = Heater("E-102", vapor_fraction=0)     # cool to the bubble point

fs = Flowsheet("Preheat, flash and condense")
fs.connect(feed, heater, "in")
fs.connect(hot, heater, "out", drum, "in")
fs.connect(vapor, drum, "vapor", condenser, "in")
drum.connect_outlet("liquid", liquid)
condenser.connect_outlet("out", condensate)
fs.run()
fs.print_stream_table()
```

```
Flowsheet: Preheat, flash and condense
Stream        From            To              Phase           T, C   P, bar       kg/s      mol/s  Composition
--------------------------------------------------------------------------------------------------------------
feed          -               E-101:in        liquid         25.00   1.0132     8.5126        100  Benzene 0.5000, Toluene 0.5000
hot           E-101:out       V-101:in        two-phase      94.83   1.0132     8.5126        100  Benzene 0.5000, Toluene 0.5000
vapor         V-101:vapor     E-102:in        gas            94.83   1.0132     3.3303         40  Benzene 0.6332, Toluene 0.3668
liquid        V-101:liquid    -               liquid         94.83   1.0132     5.1823         60  Benzene 0.4112, Toluene 0.5888
condensate    E-102:out       -               liquid         88.49   1.0132     3.3303         40  Benzene 0.6332, Toluene 0.3668
```

| `data` key | `heater` (E-101) | `condenser` (E-102) |
|---|---|---|
| `specification` | `"vapor_fraction"` | `"vapor_fraction"` |
| `temperature` | 94.83 C | 88.49 C |
| `phase` | `"two-phase"` | `"liquid"` |
| `vapor_fraction` | 0.4000 | 0.0 |
| `duty_w` | 2348.6 kW | -1305.1 kW |

The drum keeps the heater's split and needs no heat (`duty_w` 0.0). One
`FlashDrum` given `duty_w=2348.6e3` on the same feed gives the same 94.83 C,
3.3303 kg/s of vapour and 5.1823 kg/s of liquid. With the other
specifications on this feed: `temperature=Temperature(60, "C")` takes
528.4 kW and stays liquid, `duty_w=1.0e6` leaves at 89.56 C, still liquid,
and `duty_w=-2.0e5` cools it to 11.20 C.

### How close it is

1 kg/s of water at 1 atm against the steam tables (IAPWS-95, from CoolProp):

| Case | `Heater` | IAPWS-95 | Difference |
|---|---|---|---|
| liquid, 20 C to 80 C | 250.92 kW | 251.05 kW | 0.05 % low |
| 20 C to half vaporised (`vapor_fraction=0.5`) | 1467.5 kW | 1463.3 kW | 0.29 % high |
| 20 C to saturated vapour (`vapor_fraction=1`) | 2599.8 kW | 2591.5 kW | 0.32 % high |
| 1500 kW into 20 C water (`duty_w=1.5e6`) | 51.44 % vaporised | 51.63 % | 0.37 % low |
| 20 C to steam at 200 C, one heater | 2708.5 kW | 2791.4 kW | 3.0 % low |
| the same in two heaters (`vapor_fraction=1`, then `temperature`) | 2791.1 kW | 2791.4 kW | 0.01 % low |

The boiling point is the one of the component's vapour-pressure correlation,
100.02 C at 1 atm.

The energy balance changes a species' phase at the outlet temperature and
uses its heat of vaporisation there. That is right at and near saturation,
where a flash drum works. For a liquid heated far past its dew point in one
step it is not: the heat of vaporisation of water at 200 C belongs to steam
at 15.5 bar, which is 83 kJ/kg below steam at 200 C and 1 atm in the steam
tables. Vaporise first and superheat in a second `Heater`, as in the last
row. For the same reason one heater cannot take a liquid past a component's
critical temperature (`ValueError`); two can.

The outlet temperature is not checked against the range of the property
correlations, and the model has no solid phase.

## ComponentSeparator

`ComponentSeparator(name, split_fractions, default_split=0.0, temperature=None, pressure=None, outlet_names=None)`
is a "black box" separator: inlet `in`, two outlets, and for each component
the fraction of it that goes to the first outlet. It stands for a separation
whose result is known or wanted (a recovery, a purity) before the equipment
is designed: a membrane, an absorber, a dryer, a column still to be sized. It
is a mass and energy balance; how the separation is done is not modelled.

- `split_fractions`: `{component: fraction to the first outlet}`, each from 0
  to 1. A component is named as the other units name it (ignoring case,
  spaces and punctuation, or by its class name) or given as its class or an
  instance. Components not named take `default_split` (default 0: they go to
  the second outlet). A named component that is not in the inlet is skipped,
  with a warning.
- Outlets: `out1` and `out2`, or the two `outlet_names`. Every species
  balances exactly: the first outlet takes s n of a component's molar flow n,
  the second n - s n.
- Each outlet has the inlet's temperature and pressure unless `temperature`
  or `pressure` says otherwise: one value for both outlets, or a dict by
  outlet name (`temperature={"out1": Temperature(40, "C")}`).
- The phase of each outlet is found at its own state, with the `FlashDrum`
  equilibrium. An outlet can be liquid, gas or two-phase (then `phase` is
  `"two-phase"` and `stream.vapor_fraction` holds the molar vapour fraction,
  as for a `Valve` outlet). An outlet that receives nothing has zero flow and
  the inlet's composition.
- `data["duty_w"]` is the heat added, in W: the enthalpy of the outlets less
  that of the inlet (Perry's steady-flow energy balance, 8th ed.,
  Eq. (4-150), p. 4-14, with no shaft work), worked out with the `FlashDrum`
  energy balance. Mixing is ideal there, so a split at the inlet's
  temperature and in the inlet's phase takes no heat, and neither does a
  change of pressure alone.
- `data` also has `split_fractions` (the fraction used for each component of
  the inlet) and, by outlet name, `temperatures`, `pressures`, `phases`,
  `vapor_fractions`, `mass_flows`, `molar_flows` and `compositions`.

### Example: recovering aromatics from a gas

A hydrogen-rich gas at 120 C and 5 atm carries 10 % benzene and 10 % toluene
(mole). A recovery unit, not yet designed, takes 99 % of each into a liquid;
both outlets leave at 40 C.

```python
from processpi.components import Benzene, Hydrogen, Methane, Mixture, Toluene
from processpi.equipment import ComponentSeparator
from processpi.integration.flowsheet import Flowsheet
from processpi.streams import MaterialStream
from processpi.units import MolarFlowRate, Pressure, Temperature

t, p = Temperature(120, "C"), Pressure(5, "atm")
feed = MaterialStream(
    "feed",
    component=Mixture({Hydrogen: 0.6, Methane: 0.2, Benzene: 0.1, Toluene: 0.1},
                      temperature=t, pressure=p, phase="gas"),
    temperature=t, pressure=p, molar_flow=MolarFlowRate(100, "mol/s"), phase="gas",
)
liquid, gas = MaterialStream("liquid"), MaterialStream("gas")

absorber = ComponentSeparator(
    "C-101", {"Benzene": 0.99, "Toluene": 0.99},      # to the first outlet; the rest: 0
    outlet_names=("liquid", "gas"),
    temperature=Temperature(40, "C"),                 # both outlets
)

fs = Flowsheet("Aromatics recovery")
fs.connect(feed, absorber, "in")
absorber.connect_outlet("liquid", liquid)
absorber.connect_outlet("gas", gas)
fs.run()
fs.print_stream_table()
```

```
Flowsheet: Aromatics recovery
Stream        From            To              Phase        T, C   P, bar       kg/s      mol/s  Composition
-----------------------------------------------------------------------------------------------------------
feed          -               C-101:in        gas        120.00   5.0663     2.1443        100  Hydrogen 0.6000, Methane 0.2000, Benzene 0.1000, Toluene 0.1000
liquid        C-101:liquid    -               liquid      40.00   5.0663     1.6855       19.8  Benzene 0.5000, Toluene 0.5000
gas           C-101:gas       -               gas         40.00   5.0663    0.45883       80.2  Hydrogen 0.7481, Methane 0.2494, Benzene 0.0012, Toluene 0.0012
```

| `absorber.data` key | Value |
|---|---|
| `split_fractions` | Hydrogen 0.0, Methane 0.0, Benzene 0.99, Toluene 0.99 |
| `phases` | liquid: `"liquid"`, gas: `"gas"` |
| `vapor_fractions` | liquid: 0.0, gas: 1.0 |
| `duty_w` | -1075.6 kW |

The duty is the gas cooled from 120 C to 40 C and the 19.8 mol/s of
aromatics condensed at 40 C.

The unit does not check that a real separation can reach the split asked
for. In this model a component above its critical temperature (hydrogen and
methane here) does not dissolve: sent to a liquid outlet, it leaves that
outlet two-phase.

## PipeSegment

`PipeSegment(name, pipe=None, nominal_diameter=None, schedule=None, internal_diameter=None, length=None, material=None, fittings=None, elevation_change=None)`
is the line between two units: inlet `in`, outlet `out`. The outlet is the
inlet at a lower pressure, the inlet pressure less the line's pressure drop.

- Describe the line with a `processpi.pipelines.Pipe`, or with the keywords a
  `Pipe` takes (not both): `nominal_diameter` with `schedule` (default
  `"STD"`), or `internal_diameter`; `length`; `material` (default `"CS"`).
  `fittings` is a list of `processpi.pipelines.Fitting`. The unit rates a
  line of a given size: a pipe without a diameter is refused (size it with
  `PipelineEngine` first).
- The unit has no hydraulics of its own. `simulate()` gives the line and the
  stream's mass flow, density and viscosity (at the stream's temperature,
  pressure and phase) to `PipelineEngine` as a single pipe and reads the
  result back. The friction factor, the fitting losses (the higher of the K
  and Le/D methods for each fitting) and the roughness of the material are
  the pipeline module's, so the pressure drop is the one `PipelineEngine`
  gives for the same line and fluid. The engine's `PipelineResults` is kept
  as `line.pipeline_results`.
- It is called `PipeSegment`, not `Pipe`, because it takes a
  `processpi.pipelines.Pipe` as its input; that class is unchanged.
- The outlet keeps the inlet's flow, composition and phase. Enthalpies in the
  package do not depend on pressure and the line exchanges no heat, so it
  also keeps the temperature, as a single-phase `Valve` outlet does.
- Single phase only: a two-phase inlet raises `ValueError`. A drop as large
  as the inlet pressure raises `ValueError` too.
- **Gas.** The pipeline engine takes the density as constant; the unit gives
  it the density at the inlet. Crane Technical Paper No. 410M, p. 1-7, allows
  that when the calculated drop is "less than about 10% of the inlet
  pressure" (Perry's 8th ed., p. 6-22: a flow counts as compressible when
  the density varies by more than 5 to 10 percent). Above 10 % the unit
  warns. The result is on the low side: for nitrogen in a straight 4 in
  line, against the isothermal equation of Perry's, Eq. (6-114), p. 6-23, it
  is 3 % low at a drop of 5.6 % of the inlet pressure, 6 % low at 9.7 % and
  26 % low at 34 %.
- **Flashing.** A liquid whose outlet pressure is below its bubble pressure
  would flash in the line. That is not modelled: the unit warns and the
  outlet stays a liquid at the single-phase pressure drop.
- **Elevation.** `elevation_change` is the outlet's elevation less the
  inlet's: a `Length` for a rise, or a number in metres (negative for a
  falling line). A rise adds the static head rho g dz. For a falling line
  the pipeline engine gives no credit for the head gained (its elevation
  term is zero), so the unit does the same and warns. Without
  `elevation_change`, the elevations of the pipe's own nodes are used, and a
  pipe without nodes is level.
- `data` has `inlet_pressure`, `pressure` (outlet), `pressure_drop` and its
  parts `friction_pressure_drop`, `fittings_pressure_drop` and
  `elevation_pressure_drop`, `pressure_drop_ratio` (drop over inlet
  pressure), `head_loss_m`, `temperature`, `phase`, `mass_flow`,
  `volumetric_flow`, `density`, `viscosity`, `velocity`, `reynolds_number`,
  `friction_factor` (Darcy), `internal_diameter`, `nominal_diameter`,
  `length`, `elevation_change_m`, `fitting_losses` (the engine's entry for
  each fitting: both losses and the method counted) and `warnings` (the
  texts of the warnings of the run, the engine's included).

### Example: a line between a pump and a flash drum

A 50/50 benzene/toluene liquid, 100 mol/s at 25 C and 1 atm, is pumped to
5 atm and sent through 150 m of 3 in schedule 40 pipe, with six elbows, two
gate valves and a check valve, to a drum 10 m higher that flashes it at
140 C.

```python
from processpi.components import Benzene, Mixture, Toluene
from processpi.equipment import FlashDrum, PipeSegment, Pump
from processpi.integration.flowsheet import Flowsheet
from processpi.pipelines import Fitting
from processpi.streams import MaterialStream
from processpi.units import Diameter, Length, MolarFlowRate, Pressure, Temperature

t, p = Temperature(25, "C"), Pressure(1, "atm")
feed = MaterialStream(
    "feed",
    component=Mixture({Benzene: 0.5, Toluene: 0.5}, temperature=t, pressure=p, phase="liquid"),
    temperature=t, pressure=p, molar_flow=MolarFlowRate(100, "mol/s"), phase="liquid",
)
pumped, to_drum = MaterialStream("pumped"), MaterialStream("to drum")
vapor, liquid = MaterialStream("vapor"), MaterialStream("liquid")

pump = Pump("P-101", outlet_pressure=Pressure(5, "atm"), efficiency=0.6)
line = PipeSegment(
    "L-101",
    nominal_diameter=Diameter(3, "in"), schedule="40", length=Length(150, "m"),
    fittings=[Fitting("standard_elbow_90_deg", quantity=6), Fitting("gate_valve", quantity=2),
              Fitting("swing_check_valve")],
    elevation_change=Length(10, "m"),                 # the drum is 10 m above the pump
)
drum = FlashDrum("V-101", temperature=Temperature(140, "C"))   # P: the line's outlet

fs = Flowsheet("Pump, line and flash drum")
fs.connect(feed, pump, "in")
fs.connect(pumped, pump, "out", line, "in")
fs.connect(to_drum, line, "out", drum, "in")
drum.connect_outlet("vapor", vapor)
drum.connect_outlet("liquid", liquid)
fs.run()
fs.print_stream_table()
```

```
Flowsheet: Pump, line and flash drum
Stream        From            To              Phase        T, C   P, bar       kg/s      mol/s  Composition
-----------------------------------------------------------------------------------------------------------
feed          -               P-101:in        liquid      25.00   1.0132     8.5126        100  Benzene 0.5000, Toluene 0.5000
pumped        P-101:out       L-101:in        liquid      25.27   5.0663     8.5126        100  Benzene 0.5000, Toluene 0.5000
to drum       L-101:out       V-101:in        liquid      25.27   3.4052     8.5126        100  Benzene 0.5000, Toluene 0.5000
vapor         V-101:vapor     -               gas        140.00   3.4052    0.75006     9.0637  Benzene 0.6691, Toluene 0.3309
liquid        V-101:liquid    -               liquid     140.00   3.4052     7.7625     90.936  Benzene 0.4831, Toluene 0.5169
```

| `line.data` key | Value |
|---|---|
| `pressure_drop` | 166.10 kPa |
| `friction_pressure_drop` | 66.86 kPa |
| `fittings_pressure_drop` | 14.14 kPa |
| `elevation_pressure_drop` | 85.10 kPa (867.81 kg/m3 x 9.80665 m/s2 x 10 m) |
| `pressure` | 3.4052 bar |
| `pressure_drop_ratio` | 0.328 |
| `velocity` | 2.057 m/s |
| `reynolds_number` | 242029 |
| `friction_factor` | 0.01892 |
| `nominal_diameter`, `internal_diameter` | 3 in, 77.92 mm |
| `density`, `viscosity` | 867.81 kg/m3, 0.0005747 Pa s |

`line.data["fitting_losses"]` shows which method was counted for each
fitting: K for the elbows (9914.9 Pa) and the check valve (3672.2 Pa), Le/D
for the gate valves (555.7 Pa).

The line decides what the drum does. At its outlet pressure, 3.41 bar, 9.1 %
of the feed vaporises at 140 C (`drum.data["vapor_fraction"]`: 0.0906). At
the pump's 5 atm the same drum would vaporise nothing.

## Expander

`Expander(name, outlet_pressure=None, pressure_ratio=None, efficiency=...)`
takes shaft work out of a gas as its pressure falls (a gas turbine or
turboexpander): inlet `in`, outlet `out`. It is the `Compressor` run the
other way, with the same ideal-gas model and the same routines.

- Give the outlet pressure, or `pressure_ratio`, which here is the inlet
  pressure over the outlet pressure (at least 1), and the efficiency.
- Adiabatic. The efficiency is the isentropic one of a turbine, the work
  produced over the isentropic work, dH / (dH)_S: Perry's Chemical
  Engineers' Handbook, 8th ed., Eq. (4-166), p. 4-16. It is the inverse of
  the compressor's ratio, (dH)_S / dH (Eq. (4-167)): an expander produces
  less than the isentropic work, a compressor needs more. It has no default
  (Perry, p. 4-16: "usually range from 0.7 to 0.8"). Losses outside the gas
  are not included; the GPSA Engineering Data Book, 12th ed. (SI), p. 13-48,
  deducts "in the order of 2%" for shaft and bearings.
- Ideal gas with the components' temperature-dependent ideal-gas Cp (pure,
  or a `Mixture`). The isentropic outlet temperature T2s solves
  integral(Cp/T dT, T1, T2s) = R ln(P2/P1) (Perry p. 4-7), which is
  negative here, so the gas cools. The enthalpy drop is the isentropic one,
  integral(Cp dT, T2s, T1), times the efficiency, and the outlet
  temperature T2 (above T2s) is where the gas has given up that much.
- `data["shaft_power_output_w"]` is the shaft power produced, in W, a
  positive number: m times the enthalpy drop. In Perry's sign convention
  (Eq. (4-163), Ws = dH, work done on the fluid) the shaft work of a
  turbine is negative; this is its size. `isentropic_power_output_w` is
  what an efficiency of 1 would give, and `isentropic_head_j_kg` the
  isentropic enthalpy drop.
- `data` also has `outlet_temperature`, `isentropic_outlet_temperature`,
  `outlet_pressure`, `pressure_ratio` (inlet over outlet), `mass_flow`,
  `molar_flow`, `efficiency`, `heat_capacity_ratio` (k = Cp/Cv at the
  inlet), `dew_point_temperature` (of the gas at the outlet pressure;
  `None` where the model finds none) and `below_dew_point`.
- The outlet keeps the inlet's mass flow and composition and is written as
  a gas. An outlet pressure above the inlet's raises `ValueError` (that is a
  `Compressor`), and so does an inlet that is not a single-phase gas.
- **A wet outlet.** An expander cools the gas and can take it below its dew
  point. Condensation inside the machine is not modelled. When the outlet
  temperature is below the dew point at the outlet pressure (Raoult's law,
  as in `FlashDrum`), the unit warns and sets `below_dew_point`; the power
  and the outlet temperature are then those of a gas that stays dry. An
  adiabatic `FlashDrum` after the expander turns that outlet into the
  vapour and liquid with the same enthalpy (second example).

### Example: power from a compressed gas

5 kg/s of nitrogen at 8 bar and 40 C is heated to 200 C and expanded to
1 bar in a machine of 80 % efficiency.

```python
from processpi.components import Nitrogen
from processpi.equipment import Expander, Heater
from processpi.integration.flowsheet import Flowsheet
from processpi.streams import MaterialStream
from processpi.units import MassFlowRate, Pressure, Temperature

t, p = Temperature(40, "C"), Pressure(8, "bar")
gas = MaterialStream("gas", component=Nitrogen(temperature=t, pressure=p, phase="gas"),
                     temperature=t, pressure=p, mass_flow=MassFlowRate(5, "kg/s"), phase="gas")
hot, exhaust = MaterialStream("hot"), MaterialStream("exhaust")

preheater = Heater("E-101", temperature=Temperature(200, "C"))
expander = Expander("EX-101", outlet_pressure=Pressure(1, "bar"), efficiency=0.8)

fs = Flowsheet("Power recovery")
fs.connect(gas, preheater, "in")
fs.connect(hot, preheater, "out", expander, "in")
expander.connect_outlet("out", exhaust)
fs.run()
fs.print_stream_table()
```

```
Flowsheet: Power recovery
Stream        From            To              Phase        T, C   P, bar       kg/s      mol/s  Composition
-----------------------------------------------------------------------------------------------------------
gas           -               E-101:in        gas         40.00   8.0000          5     178.49  Nitrogen 1.0000
hot           E-101:out       EX-101:in       gas        200.00   8.0000          5     178.49  Nitrogen 1.0000
exhaust       EX-101:out      -               gas         31.06   1.0000          5     178.49  Nitrogen 1.0000
```

| `expander.data` key | Value |
|---|---|
| `isentropic_outlet_temperature` | 261.79 K (-11.36 C) |
| `outlet_temperature` | 304.21 K (31.06 C) |
| `pressure_ratio` | 8.0 |
| `heat_capacity_ratio` | 1.3930 (k = Cp/Cv at the inlet) |
| `isentropic_head_j_kg` | 220523 J/kg |
| `isentropic_power_output_w` | 1102.6 kW |
| `shaft_power_output_w` | 882.1 kW |
| `dew_point_temperature` | 77.24 K (-195.91 C) |
| `below_dew_point` | `False` |

The preheater takes 835.6 kW (`preheater.data["duty_w"]`). Without it the
same expander gives 583.0 kW and an exhaust at -72.18 C.

### Example: a wet outlet and a separator

100 mol/s of a natural gas (85 % methane, 10 % ethane, 5 % propane, mole)
at -23.15 C and 20 bar is expanded to 5 bar at 80 % efficiency. The outlet
is below its dew point, so the expander warns; an adiabatic flash drum
after it separates the liquid.

```python
import warnings

from processpi.components import Ethane, Methane, Mixture, Propane
from processpi.equipment import Expander, FlashDrum
from processpi.integration.flowsheet import Flowsheet
from processpi.streams import MaterialStream
from processpi.units import MolarFlowRate, Pressure, Temperature

t, p = Temperature(-23.15, "C"), Pressure(20, "bar")
z = {Methane: 0.85, Ethane: 0.10, Propane: 0.05}
gas = MaterialStream("gas", component=Mixture(z, temperature=t, pressure=p, phase="gas"),
                     temperature=t, pressure=p, molar_flow=MolarFlowRate(100, "mol/s"), phase="gas")
cold, vapor, liquid = MaterialStream("cold"), MaterialStream("vapor"), MaterialStream("liquid")

expander = Expander("EX-101", outlet_pressure=Pressure(5, "bar"), efficiency=0.8)
drum = FlashDrum("V-101", adiabatic=True)             # P: the expander's outlet

fs = Flowsheet("Expander and separator")
fs.connect(gas, expander, "in")
fs.connect(cold, expander, "out", drum, "in")
drum.connect_outlet("vapor", vapor)
drum.connect_outlet("liquid", liquid)
with warnings.catch_warnings(record=True) as caught:  # keep the warnings to look at
    warnings.simplefilter("always")
    fs.run()
fs.print_stream_table()
```

```
Flowsheet: Expander and separator
Stream        From            To              Phase        T, C   P, bar       kg/s      mol/s  Composition
-----------------------------------------------------------------------------------------------------------
gas           -               EX-101:in       gas        -23.15  20.0000     1.8847        100  Methane 0.8500, Ethane 0.1000, Propane 0.0500
cold          EX-101:out      V-101:in        gas        -77.81   5.0000     1.8847        100  Methane 0.8500, Ethane 0.1000, Propane 0.0500
vapor         V-101:vapor     -               gas        -70.06   5.0000     1.8241     98.533  Methane 0.8627, Ethane 0.0985, Propane 0.0388
liquid        V-101:liquid    -               liquid     -70.06   5.0000   0.060603     1.4666  Ethane 0.1978, Propane 0.8022
```

The expander's warning:

```
EX-101: the outlet is taken as gas, but at -77.8146 C it is below its dew point at 5.0 bar (-66.2685 C). Part of it would condense; the power and the outlet temperature are those of a gas that stays dry.
```

`expander.data["shaft_power_output_w"]` is 197.4 kW. The drum needs no heat
(`drum.data["duty_w"]` is 0 to within 0.1 W): the heat of the 1.47 % that
condenses warms the stream from -77.81 C to -70.06 C.

### How close it is

The unit is an ideal gas. Perry's Fig. 4-1, p. 4-7, shows where that is a
reasonable approximation (the region where the compressibility factor lies
between 0.98 and 1.02). Against CoolProp's equations of state (real gas,
the same efficiency of 0.8, power for the same mass flow):

| Case | This unit | CoolProp | Power |
|---|---|---|---|
| nitrogen, 300 K, 4 to 1 bar | T2 221.54 K, 81.55 kJ/kg | 221.24 K, 81.38 kJ/kg | 0.20 % high |
| methane, 300 K, 4 to 1 bar | T2 232.13 K, 146.80 kJ/kg | 231.55 K, 145.79 kJ/kg | 0.70 % high |
| methane, 300 K, 40 to 10 bar | T2 232.13 K, 146.80 kJ/kg | 226.07 K, 136.43 kJ/kg | 7.6 % high |
| methane, -50 C, 60 to 20 bar | T2 180.58 K, 88.99 kJ/kg | 167.95 K, 59.70 kJ/kg | 49 % high |
| the natural gas above, 20 to 5 bar | 197.4 kW, 1.47 % liquid at -70.06 C | 183.6 kW, 2.46 % liquid at -73.47 C | 7.5 % high |

Against CoolProp's ideal-gas heat capacities alone the unit's isentropic
work is within 0.01 % in all the pure-gas rows, so the differences are the
real-gas ones. The fourth row is the worked example of the GPSA Engineering
Data Book, 12th ed. (SI), Fig. 13-71, p. 13-50, which reads the enthalpies
from a chart: 64 kJ/kg and 842 kW for its 13.16 kg/s, where this unit gives
1171 kW. The inlet there has a compressibility factor of 0.68. So the unit
is for low and moderate pressures; it overstates the power of a
high-pressure turboexpander.

It is not a steam turbine model either. Steam usually leaves a turbine wet:
from 250 C and 10 bar to 1 bar the unit's power is within 0.5 % of the steam
tables, but it reports a dry outlet at 72.00 C (with the warning) where the
real one is wet steam at 99.61 C.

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
