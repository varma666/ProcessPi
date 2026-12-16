# Benzene-Toluene Column with its Condenser and Reboiler

A complete column flowsheet, drawn the way Aspen Plus draws one: the
`DistillationColumn` with an external condenser and reboiler, a water-cooled
total condenser, a reflux splitter, a steam reboiler and a flash drum that
splits the boil-up from the bottoms. The reflux and the boil-up go back into the
column, so the flowsheet has a recycle loop, solved with tear streams.

``` text
                 Cooling water
                       |
            +--> [E-101 condenser] --> [S-101 splitter] --> Distillate
   Overhead |                                |
            |            Reflux <------------+
            |              |
  Feed --> [T-101 column] <+
            |              ^
            |              | Boil-up
      Draw  |              +---------------------+
            +--> [E-102 reboiler] --> [V-102 flash drum] --> Bottoms
                       |
                Steam (3 bar)
```

The pages behind each unit:
[distillation column](../../user-guide/equipment/distillation_column.md) (external
condenser and reboiler),
[heat exchangers](../../user-guide/equipment/heat_exchangers/overview.md) (condensing and boiling) and
[flowsheet units and recycle](../../user-guide/equipment/flowsheet_units.md).

## Flowsheet

```python
from processpi.components import Benzene, Steam, Toluene
from processpi.equipment import DistillationColumn, FlashDrum
from processpi.equipment.heatexchangers import CondenserHX, ReboilerHX
from processpi.equipment.mixing import Splitter
from processpi.integration.flowsheet import Flowsheet
from processpi.streams import MaterialStream
from processpi.units import MolarFlowRate, Pressure, SpecificHeat, Temperature

# Feed and column: 100 kmol/h of 40 % benzene, 97 % benzene overhead, 2 % in the bottoms.
feed = MaterialStream(
    "Feed", composition={"Benzene": 0.4, "Toluene": 0.6}, molar_flow=MolarFlowRate(100, "kmol/h"),
    temperature=Temperature(95, "C"), pressure=Pressure(1.01325, "bar"),
)
column = DistillationColumn(
    "T-101", components=[Benzene(), Toluene()], light_key="Benzene", heavy_key="Toluene",
    distillate_lk_fraction=0.97, bottoms_lk_fraction=0.02,
    condenser="external", reboiler="external",
)
column.connect_inlet("feed", feed)
design = column.design()["external"]   # the column sets R: size the splitter and the reboiler from it

# Units around the column.
condenser = CondenserHX(name="E-101", cold_out_temperature=Temperature(35, "C"))   # total condenser, water 25 -> 35 C
splitter = Splitter("S-101", {"reflux": design["reflux_split"], "distillate": 1 - design["reflux_split"]})
reboiler = ReboilerHX(name="E-102", hot_out_phase="liquid", cold_out_vapor_fraction=design["vapor_fraction_reboiler"])
drum = FlashDrum("V-102")   # splits the reboiler outlet into boil-up and bottoms

# Utilities: their flows are left open and solved by the exchangers.
water = MaterialStream("Cooling water", temperature=Temperature(25, "C"), pressure=Pressure(3, "bar"),
                       specific_heat=SpecificHeat(4180, "J/kgK"))
steam = MaterialStream("Steam", component=Steam(temperature=Temperature(140, "C"), pressure=Pressure(3, "bar"), phase="gas"),
                       temperature=Temperature(140, "C"), pressure=Pressure(3, "bar"), phase="gas")
s = {n: MaterialStream(n) for n in ("Overhead", "Condensate", "Reflux", "Distillate", "Water out",
                                    "Draw", "Reboiler out", "Steam condensate", "Boil-up", "Bottoms")}

fs = Flowsheet("BTX column")
fs.connect(feed, column, "feed")
fs.connect(s["Overhead"], column, "overhead", condenser, "hot_in")
fs.connect(water, condenser, "cold_in")
fs.connect(s["Condensate"], condenser, "hot_out", splitter, "in")
fs.connect(s["Reflux"], splitter, "reflux", column, "reflux")
fs.connect(s["Draw"], column, "reboiler_draw", reboiler, "cold_in")
fs.connect(steam, reboiler, "hot_in")
fs.connect(s["Reboiler out"], reboiler, "cold_out", drum, "in")
fs.connect(s["Boil-up"], drum, "vapor", column, "boilup")
condenser.connect_outlet("cold_out", s["Water out"])
splitter.connect_outlet("distillate", s["Distillate"])
reboiler.connect_outlet("hot_out", s["Steam condensate"])
drum.connect_outlet("liquid", s["Bottoms"])

loop = fs.run()["loops"][0]
result = column.results()
duties = column.duty_check(condenser=condenser.data, reboiler=reboiler.data)
print(f"Recycle loop   : {'converged' if loop['converged'] else 'NOT converged'} in {loop['iterations']} passes "
      f"(tear streams {', '.join(loop['tear_streams'])})")
print(f"Column         : R = {result['reflux_ratio']:.3f}, {result['N_theoretical']:.2f} theoretical stages, "
      f"feed on stage {result['feed_stage']}")
for end, utility, flow in (("condenser", "cooling water", condenser.data["cold_mass_flow"].to("kg/s").original_value),
                           ("reboiler", "steam", reboiler.data["hot_mass_flow"].to("kg/h").original_value)):
    d = duties[end]
    unit = "kg/s" if end == "condenser" else "kg/h"
    print(f"{end.capitalize():<15}: {d['unit_duty'].to('kW').original_value:.1f} kW (column {d['column_duty'].to('kW').original_value:.1f} kW, "
          f"{d['error'] * 100:+.2f} %), {utility} {flow:.2f} {unit}")
print(f"Boil-up back   : {result['boilup_check']['flow_error'] * 100:+.4f} % against the design")
print()
fs.print_stream_table()```

``` text
Recycle loop   : converged in 2 passes (tear streams Reflux, Boil-up)
Column         : R = 2.034, 17.32 theoretical stages, feed on stage 10
Condenser      : 1044.8 kW (column 1041.7 kW, +0.30 %), cooling water 24.99 kg/s
Reboiler       : 1127.9 kW (column 1124.5 kW, +0.31 %), steam 1864.42 kg/h
Boil-up back   : +0.0091 % against the design

Flowsheet: BTX column
Stream            From                 To              Phase           T, C   P, bar       kg/s      mol/s  Composition
-----------------------------------------------------------------------------------------------------------------------
Feed              -                    T-101:feed      -              95.00   1.0132          -     27.778  Benzene 0.4000, Toluene 0.6000
Overhead          T-101:overhead       E-101:hot_in    gas            81.65   1.0132     2.6476     33.713  Benzene 0.9700, Toluene 0.0300
Cooling water     -                    E-101:cold_in   -              25.00   3.0000          -          -  
Condensate        E-101:hot_out        S-101:in        liquid         80.73   1.0132     2.6476     33.713  Benzene 0.9700, Toluene 0.0300
Reflux            S-101:reflux         T-101:reflux    liquid         80.73   1.0132      1.775     22.602  Benzene 0.9700, Toluene 0.0300
Draw              T-101:reboiler_draw  E-102:cold_in   liquid        108.95   1.0132     4.6177     50.403  Benzene 0.0373, Toluene 0.9627
Steam             -                    E-102:hot_in    gas           140.00   3.0000          -          -  Steam 1.0000
Reboiler out      E-102:cold_out       V-102:in        two-phase     109.74   1.0132     4.6177     50.403  Benzene 0.0373, Toluene 0.9627
Boil-up           V-102:vapor          T-101:boilup    gas           109.74   1.0132      3.087      33.74  Benzene 0.0459, Toluene 0.9541
Water out         E-101:cold_out       -               -              35.00   3.0000     24.995          -  
Distillate        S-101:distillate     -               liquid         80.73   1.0132    0.87261     11.111  Benzene 0.9700, Toluene 0.0300
Steam condensate  E-102:hot_out        -               liquid        133.52   3.0000    0.51789     28.748  Steam 1.0000
Bottoms           V-102:liquid         -               liquid        109.74   1.0132     1.5307     16.664  Benzene 0.0200, Toluene 0.9800
```

## Reading the results

- **The loop.** The flowsheet finds one loop (column, condenser, splitter,
  reboiler, flash drum), tears it at the reflux and the boil-up and converges
  in 2 passes: the column keeps its own design (shortcut method, constant
  molar overflow), so its outlets do not change once the units around it have
  run once.
- **Products.** The distillate is exactly the design's 11.111 mol/s at 97 %
  benzene. The bottoms are 16.664 mol/s at 2 % benzene against the design's
  16.667: the boil-up the flash drum sends back is 0.0091 % above the design's
  V', and that is the bottoms' shortfall. Every temperature is held to 0.1 mK,
  and near the toluene end of the column K is close to 1, so the flash
  magnifies that rounding. The overall balance closes exactly once the column's
  `boilup_check` is counted: feed = distillate + bottoms + (boil-up returned -
  boil-up designed), species by species.
- **Duties.** `duty_check()` compares the exchangers with the column's own
  estimate, which counts latent heat only. The condenser is 3.1 kW higher: the
  overhead vapour cools from its dew point (81.65 C) to the bubble point of the
  condensate (80.73 C) before it condenses. The reboiler is 3.5 kW higher: it
  heats the draw from 108.95 C to 109.74 C (7.3 kW), and the boil-up, richer
  in benzene than the bottoms the column takes for its estimate, needs 3.8 kW
  less latent heat.
- **Utilities.** The cooling water and steam flows are left open and solved by
  the exchangers: 24.99 kg/s of water heated by 10 C, and 1864 kg/h of 3 bar
  steam at 140 C condensed to saturated liquid at 133.52 C. A solved flow is
  written on the outlet stream (Water out, Steam condensate), which is why the
  inlet rows show "-": on the next pass of a loop the unit solves it again.
- **Feed.** The feed is given as a molar flow; a stream does not derive a mass
  flow from it, so its kg/s column shows "-".

Not modelled: tray-by-tray (rigorous) column, non-ideal liquids, pressure drop,
a subcooled reflux and the pinch inside the exchangers (only their ends are
checked).
