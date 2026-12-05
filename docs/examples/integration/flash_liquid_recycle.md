# Flash drum with liquid recycle

A 50/50 benzene/toluene liquid at 25 C, 100 mol/s, is mixed with recycled
liquid and flashed at 95 C and 1 atm. Half the drum liquid goes back to the
mixer, half leaves as product. The engine finds the loop, tears the
`recycle` stream and converges it with Wegstein's method (see
[Flowsheet Engine](../../user-guide/equipment/flowsheet_engine.md)).

```python
from processpi.components import Benzene, Mixture, Toluene
from processpi.equipment import FlashDrum, Mixer, Splitter
from processpi.integration import FlowsheetEngine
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
drum = FlashDrum("V-101", temperature=Temperature(95, "C"))   # P: the feed's
split = Splitter("S-101", {"product": 0.5, "recycle": 0.5})

model = FlowsheetEngine("Flash with liquid recycle")
model.fit(connections=[
    (feed, mixer, "in1"),
    (mixed, mixer, "out", drum, "in"),
    (liquid, drum, "liquid", split, "in"),
    (recycle, split, "recycle", mixer, "in2"),   # closes the loop
    (vapor, drum, "vapor"),
    (product, split, "product"),
])
results = model.run()
print(results.summary())
```

```text
====================================
FLOWSHEET: Flash with liquid recycle
====================================
Status   : converged
Units    : 3
Streams  : 6

Run order
---------
1. Recycle loop M-101 -> V-101 -> S-101
   tear stream recycle, wegstein: converged in 4 passes (error 2.1e-15)

Units
-----
M-101 (Mixer)
  outlet_temperature : 51.82 C
  outlet_pressure    : 1.0132 bar
  mass_flow          : 13.494 kg/s
  molar_flow         : 157.62 mol/s
  composition        : Benzene 0.4656, Toluene 0.5344
  phase              : liquid
V-101 (FlashDrum)
  temperature        : 95.00 C
  pressure           : 1.0132 bar
  vapor_fraction     : 0.2689
  vapor_flow         : 3.5314 kg/s
  liquid_flow        : 9.9624 kg/s
  vapor_molar_flow   : 42.378 mol/s
  liquid_molar_flow  : 115.24 mol/s
  vapor_composition  : Benzene 0.6280, Toluene 0.3720
  liquid_composition : Benzene 0.4059, Toluene 0.5941
  k_values           : Benzene 1.5472, Toluene 0.6262
  duty_w             : 2427.14 kW
S-101 (Splitter)
  fractions : product 0.5000, recycle 0.5000
  flows     : product 4.9812 kg/s, recycle 4.9812 kg/s

Streams
-------
Stream        From            To              Phase        T, C   P, bar       kg/s      mol/s  Composition
-----------------------------------------------------------------------------------------------------------
feed          -               M-101:in1       liquid      25.00   1.0132     8.5126        100  Benzene 0.5000, Toluene 0.5000
mixed         M-101:out       V-101:in        liquid      51.82   1.0132     13.494     157.62  Benzene 0.4656, Toluene 0.5344
liquid        V-101:liquid    S-101:in        liquid      95.00   1.0132     9.9624     115.24  Benzene 0.4059, Toluene 0.5941
recycle       S-101:recycle   M-101:in2       liquid      95.00   1.0132     4.9812     57.622  Benzene 0.4059, Toluene 0.5941
vapor         V-101:vapor     -               gas         95.00   1.0132     3.5314     42.378  Benzene 0.6280, Toluene 0.3720
product       S-101:product   -               liquid      95.00   1.0132     4.9812     57.622  Benzene 0.4059, Toluene 0.5941
```

Single values come from the results directly:

```python
print(results.converged, results["run_order"][0]["iterations"])
print(f"{results.unit('V-101')['vapor_fraction']:.4f}")
print(f"{results.stream('vapor')['molar_flow'].to('mol/s').original_value:.3f} mol/s")
```

```text
True 4
0.2689
42.378 mol/s
```

**Check.** At steady state the vapour and the product leave with the drum's
equilibrium compositions, so together they are one flash of the fresh feed at
95 C. A single `FlashDrum` on the feed alone gives 42.378 mol/s of vapour,
the same as the loop's `vapor` stream, and needs 2426.87 kW against the
2427.14 kW of the drum here (0.01 %: the mixer and the drum integrate the
heat capacity along different paths). The recycle changes what the drum
holds, not what the plant makes.
