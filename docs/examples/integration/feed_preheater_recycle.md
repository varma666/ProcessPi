# Feed preheater inside a recycle loop

The flash drum of [Flash drum with liquid recycle](flash_liquid_recycle.md)
gets a preheater: the mixed feed is heated to 85 C by 20 kg/s of hot water
at 150 C and 6 bar before it enters the drum. The exchanger sits inside the
recycle loop, so its duty is solved again on every pass, as the recycled
flow settles.

```python
from processpi.components import Benzene, Mixture, Toluene, Water
from processpi.equipment import FlashDrum, Mixer, ShellAndTubeHX, Splitter
from processpi.integration import FlowsheetEngine
from processpi.streams import MaterialStream
from processpi.units import MassFlowRate, MolarFlowRate, Pressure, Temperature

t, p = Temperature(25, "C"), Pressure(1, "atm")
feed = MaterialStream(
    "feed",
    component=Mixture({Benzene: 0.5, Toluene: 0.5}, temperature=t, pressure=p, phase="liquid"),
    temperature=t, pressure=p, molar_flow=MolarFlowRate(100, "mol/s"), phase="liquid",
)
tw, pw = Temperature(150, "C"), Pressure(6, "bar")
hot_water = MaterialStream(
    "hot_water", component=Water(temperature=tw, pressure=pw),
    temperature=tw, pressure=pw, mass_flow=MassFlowRate(20, "kg/s"), phase="liquid",
)
mixed, heated, hot_water_out = MaterialStream("mixed"), MaterialStream("heated"), MaterialStream("hot_water_out")
vapor, liquid = MaterialStream("vapor"), MaterialStream("liquid")
product, recycle = MaterialStream("product"), MaterialStream("recycle")

mixer = Mixer("M-101")
preheater = ShellAndTubeHX(name="E-101", cold_out_temperature=Temperature(85, "C"))
drum = FlashDrum("V-101", temperature=Temperature(95, "C"))
split = Splitter("S-101", {"product": 0.5, "recycle": 0.5})

model = FlowsheetEngine("Feed preheater with liquid recycle")
model.fit(connections=[
    (feed, mixer, "in1"),
    (mixed, mixer, "out", preheater, "cold_in"),
    (hot_water, preheater, "hot_in"),
    (heated, preheater, "cold_out", drum, "in"),
    (liquid, drum, "liquid", split, "in"),
    (recycle, split, "recycle", mixer, "in2"),   # closes the loop
    (hot_water_out, preheater, "hot_out"),
    (vapor, drum, "vapor"),
    (product, split, "product"),
])
results = model.run()
print(results.summary())
```

```text
=============================================
FLOWSHEET: Feed preheater with liquid recycle
=============================================
Status   : converged
Units    : 4
Streams  : 9

Run order
---------
1. Recycle loop M-101 -> E-101 -> V-101 -> S-101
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
E-101 (ShellAndTubeHX)
  Q                    : 806.14 kW
  hot_out_temperature  : 140.65 C
  cold_out_temperature : 85.00 C
  effectiveness        : 0.338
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
  duty_w             : 1596.16 kW
S-101 (Splitter)
  fractions : product 0.5000, recycle 0.5000
  flows     : product 4.9812 kg/s, recycle 4.9812 kg/s

Streams
-------
Stream         From            To              Phase        T, C   P, bar       kg/s      mol/s  Composition
------------------------------------------------------------------------------------------------------------
feed           -               M-101:in1       liquid      25.00   1.0132     8.5126        100  Benzene 0.5000, Toluene 0.5000
mixed          M-101:out       E-101:cold_in   liquid      51.82   1.0132     13.494     157.62  Benzene 0.4656, Toluene 0.5344
hot_water      -               E-101:hot_in    liquid     150.00   6.0000         20     1110.2  Water 1.0000
heated         E-101:cold_out  V-101:in        liquid      85.00   1.0132     13.494     157.62  Benzene 0.4656, Toluene 0.5344
liquid         V-101:liquid    S-101:in        liquid      95.00   1.0132     9.9624     115.24  Benzene 0.4059, Toluene 0.5941
recycle        S-101:recycle   M-101:in2       liquid      95.00   1.0132     4.9812     57.622  Benzene 0.4059, Toluene 0.5941
hot_water_out  E-101:hot_out   -               liquid     140.65   6.0000         20     1110.2  Water 1.0000
vapor          V-101:vapor     -               gas         95.00   1.0132     3.5314     42.378  Benzene 0.6280, Toluene 0.3720
product        S-101:product   -               liquid      95.00   1.0132     4.9812     57.622  Benzene 0.4059, Toluene 0.5941
```

**Checks.**

- The streams leaving the plant are those of the example without the
  preheater (42.378 mol/s of vapour, 57.622 mol/s of product): the drum is
  still at 95 C and 1 atm, and the preheater only moves part of the heating
  out of the drum.
- Benzene balance: 50 mol/s in the feed, 42.378 x 0.6280 + 57.622 x 0.4059
  = 26.61 + 23.39 = 50.00 mol/s out.
- Heat: the preheater (806.14 kW) and the drum (1596.16 kW) add 2402.30 kW,
  against 2427.14 kW for the drum alone in the example without the preheater.
  The exchanger's `simulate()` uses one heat capacity, its inlet stream's at
  51.82 C, for the whole rise to 85 C, while the drum integrates the heat
  capacity over temperature. A `FlashDrum` heating the same `mixed` stream
  to 85 C needs 830.17 kW, 24.0 kW more than the exchanger: that is most of
  the 24.8 kW gap.
- The 85 C outlet is below the blend's bubble point at 1 atm, so the
  exchanger sees liquid only, which is what its sensible-heat `simulate()`
  handles.
