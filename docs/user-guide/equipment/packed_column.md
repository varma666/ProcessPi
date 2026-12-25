# Packed Column Hydraulics

`PackedColumnEngine` sizes or rates one bed of a packed column (distillation,
absorption or stripping): the pressure drop per metre of packing, the flood
pressure drop, the flood velocity and how close the bed runs to flood. It
works for random and structured packings whose packing factors are known.

It answers three questions:

- How large must the column be to run at a given fraction of flood?
- How large must it be for a given pressure drop per metre?
- What are the pressure drop and the approach to flood in a column I already have?

It does not give the height of packing (no HETP or mass transfer here).

## Example

Air and water through 50 mm (2 in) metal Pall rings, the case of Example 13 in
Perry's Chemical Engineers' Handbook (8th ed., p. 14-62): 2.03 kg/(s m2) of
air and 12.20 kg/(s m2) of water. A column of 1.1284 m has a cross section of
1 m2, so the mass flows below are those mass velocities.

```python
from processpi.equipment import PackedColumnEngine
from processpi.units import Density, Diameter, Length, MassFlowRate, Pressure, Viscosity

model = PackedColumnEngine(name="T-201")
model.fit(
    gas_mass_flow=MassFlowRate(2.03, "kg/s"),
    liquid_mass_flow=MassFlowRate(12.20, "kg/s"),
    gas_density=Density(1.185, "kg/m3"),
    liquid_density=Density(999.6, "kg/m3"),
    liquid_viscosity=Viscosity(1.0, "cP"),
    pressure=Pressure(1, "atm"),
    packing="Pall rings, metal, 50 mm",
    diameter=Diameter(1.1284, "m"),
    bed_height=Length(6, "m"),
)
results = model.run()
print(results.summary())
```

```text
===============================
PACKED COLUMN HYDRAULICS: T-201
===============================
Packing             : Pall rings, metal, 50 mm (random; Perry 8th ed. Table 14-13)
Packing factors     : F_p 89 1/m, dry F_pd 79 1/m
Gas                 : 2.0300 kg/s, 1.1850 kg/m3
Liquid              : 12.2000 kg/s, 999.60 kg/m3, 1.0000 mPa.s
Pressure            : 1.0132 bar
Flow parameter      : 0.2069

Column
------
Diameter            : 1.128 m (given)
Cross section       : 1.0000 m2
Gas velocity        : 1.713 m/s (F-factor 1.865 m/s (kg/m3)^0.5)
Mass velocities     : gas 2.030, liquid 12.200 kg/(s m2)

Pressure drop (Robbins)
-----------------------
Dry term            : 305.5 Pa/m (3.055 mbar/m, 0.374 in H2O/ft)
Liquid term         : 5.9 Pa/m (0.059 mbar/m, 0.007 in H2O/ft)
Total               : 311.4 Pa/m (3.114 mbar/m, 0.381 in H2O/ft)
Bed pressure drop   : 1.869 kPa over 6 m of packing

Flooding (Kister and Gill flood pressure drop)
----------------------------------------------
Flood pressure drop : 988.3 Pa/m (9.883 mbar/m, 1.209 in H2O/ft)
Pressure drop       : 31.5 % of the flood pressure drop
Flood velocity      : 2.389 m/s at the design liquid-to-gas ratio
Gas velocity        : 71.7 % of flood
Max. operational    : 2.269 m/s (95 % of flood)

Assumptions
-----------
- Pressure drop by Robbins (Perry 8th ed., eqs. 14-145 to 14-151); flood pressure drop by Kister and Gill (eq. 14-142).
- Flood point: the gas rate at which the Robbins pressure drop reaches the flood pressure drop, at the design liquid-to-gas ratio.
- Pressure at or below one atmosphere: gas loading factor by eq. (14-148).
```

The book reads 0.40 in H2O/ft for this case off the Robbins chart, and 0.38
off the generalized pressure drop chart; the Robbins equations give 0.381.

## Inputs

All inputs go to `fit()`. Unit objects, or plain numbers in SI.

**Loads**, either the five values or a designed distillation column:

| Input | Meaning |
|-------|---------|
| `gas_mass_flow`, `liquid_mass_flow` | `MassFlowRate` or kg/s. The liquid flow may be zero. |
| `gas_density`, `liquid_density` | `Density` or kg/m3. |
| `liquid_viscosity` | Dynamic `Viscosity` or Pa s. |
| `pressure` | `Pressure` or Pa. Optional; read as atmospheric or below when left out. It only selects the equation for the gas loading factor (see "Method"). |
| `column`, `section` | A `DistillationEngine` that has run (or a designed `DistillationColumn`) and `"top"` or `"bottom"`: takes the loads of that section. See below. |

**Packing**, either a name or the two packing factors:

| Input | Meaning |
|-------|---------|
| `packing` | A name from the table below, for example `"Pall rings, metal, 50 mm"`. Case, spaces and commas do not matter. |
| `packing_factor`, `dry_packing_factor` | F<sub>p</sub> and F<sub>pd</sub> in 1/m, for a packing that is not in the table. A factor in 1/ft times 3.2808 is in 1/m. |

**Basis**, exactly one of:

| Input | Meaning |
|-------|---------|
| `flood_fraction` | Gas velocity over flood velocity, above 0 and not above 1. Sizes the column. |
| `pressure_drop` | Pa per metre of packing. Sizes the column. |
| `diameter` | `Diameter`, `Length` or m. Rates an existing column. |

**Optional**: `bed_height` (`Length` or m), for the pressure drop over the bed.

There is no default approach to flood: the pages of the source used here give
none, so the basis is always stated by the user.

## Results

`run()` returns `PackedColumnResults`; `results["key"]` reads one value and
`results.summary()` prints them all.

| Key | Value |
|-----|-------|
| `diameter`, `area` | Column diameter and cross section. |
| `gas_velocity`, `f_factor` | Superficial gas velocity, and velocity times the square root of the gas density, m/s (kg/m3)<sup>0.5</sup>. |
| `gas_mass_velocity`, `liquid_mass_velocity` | kg/(s m2) of cross section. |
| `flow_parameter` | (L / G) (&rho;<sub>G</sub> / &rho;<sub>L</sub>)<sup>0.5</sup>. |
| `dry_pressure_drop`, `liquid_pressure_drop`, `pressure_drop` | The two Robbins terms and their sum, Pa per m of packing. |
| `pressure_drop_in_h2o_per_ft` | The same total in the unit of the source. |
| `flood_pressure_drop` | Kister and Gill flood pressure drop, Pa per m. |
| `pressure_drop_fraction` | Pressure drop over flood pressure drop. |
| `flood_velocity`, `flood_fraction` | Gas velocity at flood, and gas velocity over it. `None` without liquid. |
| `moc_velocity` | Maximum operational capacity, 0.95 of the flood velocity. |
| `flooded` | `True` when the pressure drop reaches the flood pressure drop. |
| `gas_loading_factor`, `liquid_loading_factor` | Robbins G<sub>f</sub> and L<sub>f</sub>, in lb/(h ft2) as in the source. |
| `bed_height`, `bed_pressure_drop` | When `bed_height` is given. |
| `assumptions`, `warnings` | Lists of sentences. |

`pressure_drop_fraction` and `flood_fraction` are different numbers. The
pressure drop rises much faster than the gas rate near flood, so a bed at 70 %
of the flood velocity runs at about 30 % of the flood pressure drop.

## The packed alternative of a tray column

`fit(column=..., section=...)` takes the vapour and liquid of one section of a
designed distillation column, with the densities the column used for its own
diameter, so the same service can be seen in packing:

```python
from processpi.components import Benzene, Toluene
from processpi.equipment import DistillationEngine, PackedColumnEngine
from processpi.streams import MaterialStream
from processpi.units import MolarFlowRate, Pressure, Temperature

feed = MaterialStream(
    "Feed",
    composition={"Benzene": 0.4, "Toluene": 0.6},
    molar_flow=MolarFlowRate(100, "kmol/h"),
    temperature=Temperature(95, "C"),
    pressure=Pressure(1.01325, "bar"),
)
column = DistillationEngine(name="T-101")
column.fit(
    feed=feed,
    components=[Benzene(), Toluene()],
    light_key="Benzene",
    heavy_key="Toluene",
    distillate_lk_fraction=0.97,
    bottoms_lk_fraction=0.02,
)
column.run()

for section in ("top", "bottom"):
    packed = PackedColumnEngine(name=f"T-101 {section}")
    packed.fit(column=column, section=section, packing="Pall rings, metal, 50 mm", flood_fraction=0.7)
    r = packed.run()
    print(f"{section:<6}: gas {r['gas_mass_flow'].value:.3f} kg/s, liquid {r['liquid_mass_flow'].value:.3f} kg/s, "
          f"diameter {r['diameter'].value:.3f} m, {r['pressure_drop']:.0f} Pa/m, "
          f"flood at {r['flood_velocity'].value:.2f} m/s")
print(f"Tray column diameter: {column.results()['diameter'].value:.3f} m")
```

```text
top   : gas 2.648 kg/s, liquid 1.775 kg/s, diameter 0.901 m, 363 Pa/m, flood at 2.20 m/s
bottom: gas 3.087 kg/s, liquid 4.630 kg/s, diameter 1.016 m, 333 Pa/m, flood at 1.87 m/s
Tray column diameter: 1.116 m
```

The column's own results are not changed. The top section is taken at the
top-tray loads and the bottom section at the reboiler loads, as in the tray
sizing. The column needs `components` (a design from relative volatilities has
no densities).

## Method

The correlations are those of Perry's Chemical Engineers' Handbook, 8th ed.,
Section 14. They are written in US units; the engine converts at the boundary.

**Pressure drop (Robbins)**, in inches of water per foot of packing:

| Quantity | Relation |
|----------|----------|
| Total | &Delta;P<sub>t</sub> = &Delta;P<sub>d</sub> + &Delta;P<sub>L</sub> |
| Dry term | &Delta;P<sub>d</sub> = C<sub>3</sub> G<sub>f</sub><sup>2</sup> 10<sup>C<sub>4</sub> L<sub>f</sub></sup>, C<sub>3</sub> = 7.4 x 10<sup>-8</sup>, C<sub>4</sub> = 2.7 x 10<sup>-5</sup> |
| Liquid term | &Delta;P<sub>L</sub> = 0.4 (L<sub>f</sub> / 20,000)<sup>0.1</sup> &Delta;P<sub>d</sub><sup>4</sup> |
| Gas loading factor | G<sub>f</sub> = 986 F<sub>s</sub> (F<sub>pd</sub> / 20)<sup>0.5</sup>; above one atmosphere, times 10<sup>0.3 &rho;<sub>G</sub></sup> |
| Liquid loading factor | L<sub>f</sub> = L (62.4 / &rho;<sub>L</sub>) (F<sub>pd</sub> / 20)<sup>0.5</sup> &mu;<sub>L</sub><sup>0.1</sup>; with &mu;<sub>L</sub><sup>0.2</sup> for F<sub>pd</sub> above 200, and with (20 / F<sub>pd</sub>)<sup>0.5</sup> for F<sub>pd</sub> below 15 |

F<sub>s</sub> is the gas velocity times the square root of the gas density in
ft/s (lb/ft3)<sup>0.5</sup>, L the liquid mass velocity in lb/(h ft2),
densities in lb/ft3, &mu;<sub>L</sub> in cP and the dry packing factor
F<sub>pd</sub> in 1/ft.

**Flood pressure drop (Kister and Gill)**: &Delta;P<sub>flood</sub> = 0.12
F<sub>p</sub><sup>0.7</sup>, inches of water per foot, with the packing factor
F<sub>p</sub> in 1/ft.

**Flood point**: the gas rate at which the Robbins pressure drop reaches the
flood pressure drop. The liquid-to-gas ratio is held at its design value, so
both flows rise together, as in a column at a fixed reflux ratio. The maximum
operational capacity is 0.95 of the flood velocity.

| What | Source |
|------|--------|
| Robbins pressure drop | Perry 8th ed., eqs. (14-145) to (14-151), p. 14-59; limits on p. 14-61 |
| Flood pressure drop | Eq. (14-142), p. 14-58 |
| Flood point from the two | p. 14-61: "For flood and MOC predictions, Robbins recommends his pressure drop method together with Eqs. (14-142) (flood) and (14-139) (MOC)" |
| Maximum operational capacity | Eq. (14-139), p. 14-57 |
| Flow parameter | Eq. (14-141), p. 14-58 |
| Packing factors | Table 14-13, pp. 14-60 and 14-61; Table 14-14, p. 14-62 |
| Worked example | Example 13, pp. 14-62 and 14-63 |
| Unit conversions | Table 1-5, p. 1-12 |

Example 13 is reproduced in `tests/test_distillation_packed_hydraulics.py`, in
the book's units and in SI.

## Packings

Every row of Perry's Tables 14-13 (random packings) and 14-14 (structured
packings) that prints both packing factors. Sizes without `#` are in mm.

| `packing` | Type | F<sub>p</sub>, 1/m | Dry F<sub>pd</sub>, 1/m | Perry table |
|-----------|------|-----|-----|-------|
| `Pall rings, metal, 16 mm` | random | 256 | 262 | 14-13 |
| `Pall rings, metal, 25 mm` | random | 183 | 174 | 14-13 |
| `Pall rings, metal, 38 mm` | random | 131 | 91 | 14-13 |
| `Pall rings, metal, 50 mm` | random | 89 | 79 | 14-13 |
| `Pall rings, metal, 90 mm` | random | 59 | 46 | 14-13 |
| `Metal Intalox (IMTP), metal, 25 mm` | random | 134 | 141 | 14-13 |
| `Metal Intalox (IMTP), metal, 40 mm` | random | 79 | 85 | 14-13 |
| `Metal Intalox (IMTP), metal, 50 mm` | random | 59 | 56 | 14-13 |
| `Nutter rings, metal, #1` | random | 98 | 89 | 14-13 |
| `Nutter rings, metal, #1.5` | random | 79 | 66 | 14-13 |
| `Nutter rings, metal, #2` | random | 59 | 56 | 14-13 |
| `Nutter rings, metal, #2.5` | random | 52 | 49 | 14-13 |
| `Nutter rings, metal, #3.0` | random | 43 | 36 | 14-13 |
| `Cascade mini-rings (CMR), metal, #1` | random | 131 | 102 | 14-13 |
| `Cascade mini-rings (CMR), metal, #2` | random | 72 | 79 | 14-13 |
| `Cascade mini-rings (CMR), metal, #3` | random | 46 | 43 | 14-13 |
| `Cascade mini-rings (CMR), metal, #4` | random | 33 | 32 | 14-13 |
| `Raschig rings (1/16 in wall), metal, 25 mm` | random | 472 | 492 | 14-13 |
| `Raschig rings (1/16 in wall), metal, 50 mm` | random | 187 | 223 | 14-13 |
| `Berl saddles, ceramic, 13 mm` | random | 790 | 900 | 14-13 |
| `Berl saddles, ceramic, 25 mm` | random | 360 | 308 | 14-13 |
| `Berl saddles, ceramic, 38 mm` | random | 215 | 154 | 14-13 |
| `Berl saddles, ceramic, 50 mm` | random | 150 | 102 | 14-13 |
| `Intalox saddles, ceramic, 13 mm` | random | 660 | 613 | 14-13 |
| `Intalox saddles, ceramic, 25 mm` | random | 302 | 308 | 14-13 |
| `Intalox saddles, ceramic, 50 mm` | random | 131 | 121 | 14-13 |
| `Intalox saddles, ceramic, 75 mm` | random | 72 | 66 | 14-13 |
| `Raschig rings, ceramic, 13 mm` | random | 1900 | 1705 | 14-13 |
| `Raschig rings, ceramic, 25 mm` | random | 587 | 492 | 14-13 |
| `Raschig rings, ceramic, 50 mm` | random | 213 | 230 | 14-13 |
| `Pall rings, plastic, 15 mm` | random | 320 | 348 | 14-13 |
| `Pall rings, plastic, 25 mm` | random | 180 | 180 | 14-13 |
| `Pall rings, plastic, 40 mm` | random | 131 | 131 | 14-13 |
| `Pall rings, plastic, 50 mm` | random | 85 | 82 | 14-13 |
| `Pall rings, plastic, 90 mm` | random | 56 | 39 | 14-13 |
| `Super Intalox, plastic, 25 mm` | random | 131 | 131 | 14-13 |
| `Super Intalox, plastic, 50 mm` | random | 92 | 85 | 14-13 |
| `Super Intalox, plastic, 75 mm` | random | 59 | 46 | 14-13 |
| `Cascade mini-rings (CMR), plastic, #1A` | random | 98 | 92 | 14-13 |
| `Cascade mini-rings (CMR), plastic, #3A` | random | 39 | 33 | 14-13 |
| `Tri-Packs (Hacketten), plastic, #2` | random | 39 | 43 | 14-13 |
| `Flexipac, metal, 1Y` | structured | 98 | 105 | 14-14 |
| `Flexipac, metal, 2Y` | structured | 49 | 36 | 14-14 |
| `Flexipac, metal, 3.5Y` | structured | 30 | 15 | 14-14 |
| `Flexipac, metal, 4Y` | structured | 23 | 10.5 | 14-14 |
| `Sulzer BX, wire mesh, BX` | structured | 69 | 52.5 | 14-14 |

`list_packings()` from `processpi.equipment.distillation` returns these names.
The tables list many more packings with only one of the two factors; for
those, and for any other packing, give `packing_factor` and
`dry_packing_factor`.

## Warnings

The results carry a warning when:

- the pressure drop is at or above the flood pressure drop (the summary marks it `(FLOODS)`);
- the gas velocity is above 95 % of the flood velocity;
- the pressure is above 3 bar absolute, where the source says the Robbins correlation is not suitable;
- the flow parameter is above 0.3, where it "has only been tested with air-water data";
- the packing factor is above 60 1/ft (197 1/m): for such small or first-generation packings the flood pressure drop equation gives too high a value.

## Limits

- Hydraulics only: no HETP, bed height or mass transfer.
- The generalized pressure drop correlation (GPDC) and the Robbins chart are charts in the source and are not digitised here. The Robbins equations, for which the Robbins chart is the source's graphical shortcut, are used instead. The source calls the Robbins method "particularly suitable for lower liquid loads".
- The flood point depends on two empirical correlations and on the packing factors; treat it as an estimate. The source warns that packing "flood and pressure drop correlations should always be used with caution".
- The gas loading factor changes equation at one atmosphere, as the source states it. A pressure just above one atmosphere therefore gives a higher pressure drop than one just at it. Leave `pressure` out, or give one atmosphere, to use the first form.
- Foaming systems are not treated. The source suggests limiting the pressure drop to 0.25 in of water per foot (204 Pa/m) for them; use `pressure_drop=204` to size on that basis.
- One bed at one load. Liquid distribution, minimum wetting and bed supports are not checked.
