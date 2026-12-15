# Flowsheet Engine

`FlowsheetEngine` runs a whole flowsheet with the same `fit()` / `run()`
pattern as `PipelineEngine`, `HeatExchangerEngine` and `DistillationEngine`.
`fit()` takes every connection at once and checks the layout before anything
runs; `run()` solves it, recycle loops included, and returns
`FlowsheetResults` with a printable summary.

The units are the ones described in
[Flowsheet Units and Recycle](flowsheet_units.md) (`Mixer`, `Splitter`,
`FlashDrum`), the heat exchangers and the distillation column: any
`Equipment` with named ports and a `simulate()` method.

## Example: two feeds blended and flashed

A benzene-rich and a toluene-rich liquid are mixed and the blend is flashed
at 95 C and 1 atm. There is no recycle, so the units run once, in flow order.

```python
from processpi.components import Benzene, Mixture, Toluene
from processpi.equipment import FlashDrum, Mixer
from processpi.integration import FlowsheetEngine
from processpi.streams import MaterialStream
from processpi.units import MolarFlowRate, Pressure, Temperature


def liquid_feed(name, benzene, t_c, mol_s):
    t, p = Temperature(t_c, "C"), Pressure(1, "atm")
    mix = Mixture({Benzene: benzene, Toluene: 1 - benzene}, temperature=t, pressure=p, phase="liquid")
    return MaterialStream(name, component=mix, temperature=t, pressure=p,
                          molar_flow=MolarFlowRate(mol_s, "mol/s"), phase="liquid")


feed_a = liquid_feed("feed_a", 0.8, 30, 60)   # benzene-rich, 60 mol/s at 30 C
feed_b = liquid_feed("feed_b", 0.2, 60, 40)   # toluene-rich, 40 mol/s at 60 C
mixed, vapor, liquid = MaterialStream("mixed"), MaterialStream("vapor"), MaterialStream("liquid")

mixer = Mixer("M-101")
drum = FlashDrum("V-101", temperature=Temperature(95, "C"))

model = FlowsheetEngine("Blend and flash")
model.fit(connections=[
    (feed_a, mixer, "in1"),                 # feeds into a unit
    (feed_b, mixer, "in2"),
    (mixed, mixer, "out", drum, "in"),      # unit to unit
    (vapor, drum, "vapor"),                 # products out of a unit
    (liquid, drum, "liquid"),
])
results = model.run()
print(results.summary())
```

```text
==========================
FLOWSHEET: Blend and flash
==========================
Status   : solved (no recycle loop)
Units    : 2
Streams  : 5

Run order
---------
1. M-101 (Mixer)
2. V-101 (FlashDrum)

Units
-----
M-101 (Mixer)
  outlet_temperature : 42.79 C
  outlet_pressure    : 1.0132 bar
  mass_flow          : 8.4285 kg/s
  molar_flow         : 100 mol/s
  composition        : Benzene 0.5600, Toluene 0.4400
  phase              : liquid
V-101 (FlashDrum)
  temperature        : 95.00 C
  pressure           : 1.0132 bar
  vapor_fraction     : 0.6939
  vapor_flow         : 5.7826 kg/s
  liquid_flow        : 2.6458 kg/s
  vapor_molar_flow   : 69.393 mol/s
  liquid_molar_flow  : 30.607 mol/s
  vapor_composition  : Benzene 0.6280, Toluene 0.3720
  liquid_composition : Benzene 0.4059, Toluene 0.5941
  k_values           : Benzene 1.5472, Toluene 0.6262
  duty_w             : 3007.36 kW

Streams
-------
Stream        From            To              Phase        T, C   P, bar       kg/s      mol/s  Composition
-----------------------------------------------------------------------------------------------------------
feed_a        -               M-101:in1       liquid      30.00   1.0132     4.8551         60  Benzene 0.8000, Toluene 0.2000
feed_b        -               M-101:in2       liquid      60.00   1.0132     3.5733         40  Benzene 0.2000, Toluene 0.8000
mixed         M-101:out       V-101:in        liquid      42.79   1.0132     8.4285        100  Benzene 0.5600, Toluene 0.4400
vapor         V-101:vapor     -               gas         95.00   1.0132     5.7826     69.393  Benzene 0.6280, Toluene 0.3720
liquid        V-101:liquid    -               liquid      95.00   1.0132     2.6458     30.607  Benzene 0.4059, Toluene 0.5941
```

The mixer outlet, 42.79 C, comes from its energy balance; with constant
liquid heat capacities (about 136 J/mol/K for benzene, 157 for toluene) the
same balance gives 42.6 C by hand. At 95 C and 1 atm a benzene/toluene
mixture splits into a vapour with 0.6280 benzene and a liquid with 0.4059,
whatever the feed (two components, temperature and pressure fixed); the feed
composition sets only how much of each.

## Connections

`fit(connections=[...])` takes a list of tuples:

| Tuple | Meaning |
|---|---|
| `(stream, from_unit, from_port, to_unit, to_port)` | a stream from one unit to another |
| `(stream, unit, port)` | a feed when `port` is an inlet of `unit`, a product when it is an outlet |

The flowsheet's units are the ones the connections name, and the stream
table lists the streams in the order the connections give them. A
`Flowsheet` already connected by hand runs the same way:
`FlowsheetEngine().fit(flowsheet=fs).run()`.

`fit()` checks the whole layout and refuses, with a message naming the unit,
port or stream:

- a port that does not exist on the unit (the message lists its ports);
- a port given two different streams, or one that already holds another stream;
- a stream sent to two inlets (use a `Splitter`) or taken from two outlets (use a `Mixer`);
- two units, or two streams, with the same name;
- a tear stream that is not between two units of a recycle loop, or tear
  streams that leave a loop unbroken;
- an unknown `method`, `max_iterations` below 1, a tolerance that is not
  positive, or Wegstein bounds outside `q_min <= q_max < 1`.

Nothing is connected until `run()`, so a refused `fit()` leaves the units
as they were.

## Solver settings

The recycle settings of `fit()` are those of `Flowsheet.run()`:

| Argument | Default | Meaning |
|----------|---------|---------|
| `tear_streams` | chosen automatically | streams (or names) to tear |
| `method` | `"wegstein"` | or `"direct"` (successive substitution) |
| `max_iterations` | 100 | passes allowed per loop |
| `tolerance` | 1e-6 | largest relative change of a tear stream |
| `q_min`, `q_max` | -5, 0 | bounds on Wegstein's q |

`FlowsheetEngine(name, verbose=True)` prints each unit as it runs and one
line per recycle loop.

## Results

`run()` returns `FlowsheetResults`:

| Access | Gives |
|---|---|
| `results.summary()` | status, run order, every unit's results and the stream table, as text |
| `results.converged` | `True` when every recycle loop converged (also `True` with no loop) |
| `results.unit("V-101")` | that unit's `simulate()` result (`KeyError` lists the units) |
| `results.stream("vapor")` | that stream's row of the stream table |
| `results.stream_table()` | every row: from, to, phase, T, P, mass and molar flow, composition |
| `results["run_order"]` | `{"unit": name}` per unit, or a loop's report: units, tear streams, method, passes, error, history, converged |
| `results["warnings"]` | the warnings given during the run (they are also passed on as Python warnings) |
| `results.flowsheet` | the `Flowsheet` that ran |

A recycle loop that runs out of passes does not raise: `converged` is
`False`, the summary says `NOT converged` and `results["warnings"]` holds the
loop's message.

## More examples

- [Flash drum with liquid recycle](../../examples/integration/flash_liquid_recycle.md)
- [Feed preheater inside a recycle loop](../../examples/integration/feed_preheater_recycle.md)
