# Pressure Vessels

`PressureVessel` is a native ProcessPI equipment module for preliminary ASME
Section VIII, Division 1 internal-pressure sizing.

## With the engine

`PressureVesselEngine` has the same fit/run interface as the other ProcessPI
engines:

```python
from processpi.equipment import PressureVesselEngine
from processpi.units import Diameter, Length, Pressure, Temperature

model = PressureVesselEngine(name="V-101")
model.fit(
    vessel_type="horizontal",
    head_type="ellipsoidal",
    design_pressure=Pressure(10, "bar"),
    design_temperature=Temperature(150, "C"),
    diameter=Diameter(1.2),
    length=Length(4),
    corrosion_allowance=Length(3, "mm"),
    material="sa-516-70",
    joint_efficiency=0.85,
    nozzles=[{"name": "N1", "diameter": Length(0.1, "m")}],
)
results = model.run()
print(results.summary())
print(results["selected_thickness"])
```

`fit()` takes every `PressureVessel` input, plus optional `nozzles` and
`manholes` lists of keyword dicts for `add_nozzle` / `add_manhole`. `run()`
returns `PressureVesselResults`; `summary()` and `results()` return the last run.

## With the class

```python
from processpi.equipment import PressureVessel
from processpi.units import Diameter, Length, Pressure, Temperature

vessel = PressureVessel(
    vessel_type="horizontal",
    head_type="ellipsoidal",
    design_pressure=Pressure(10, "bar"),
    design_temperature=Temperature(150, "C"),
    diameter=Diameter(1.2),
    length=Length(4),
    corrosion_allowance=Length(3, "mm"),
    material="sa-516-70",
    joint_efficiency=0.85,
)
result = vessel.design()
```

The result includes shell/head thicknesses, a selected standard thickness,
the MAWP of that thickness, volume, estimated shell weight, hydrotest
pressure, nozzle/manhole records, and design warnings. `PressureVessels`
remains an alias for backwards compatibility.

## Maximum allowable working pressure (MAWP)

The design gives the thickness a pressure needs. The MAWP is the reverse:
the pressure a given thickness can carry. The MAWP of a vessel is the lowest
of the values found for its parts, and the pressure of a part is found with
the corrosion allowance left out of its thickness (46 CFR 54.10-5, which
reproduces UG-98).

Every run reports it for the selected standard thickness. For the engine
example above, `print(results.summary())` includes:

```text
Shell thickness req : 8.145 mm
Head thickness req  : 8.123 mm
Selected thickness  : 10 mm
MAWP hot, corroded  : 13.58 bar (shell governs, 10 mm plate)
MAWP new, cold      : 19.34 bar (shell governs)
Hydrotest pressure  : 13 bar (stress ratio 1)
```

The 10 mm plate is thicker than the 8.145 mm the shell needs, so the vessel
can carry 13.58 bar, not only the 10 bar it was designed for.

| Result key | Meaning | Example |
|---|---|---|
| `mawp` (`mawp_bar`, `mawp_psi`) | hot and corroded: stress at the design temperature, corrosion allowance removed | 13.58 bar |
| `mawp_shell`, `mawp_head` | the pressure each part can carry | 13.58 bar, 13.66 bar |
| `mawp_limiting_component` | the part with the lowest pressure | `shell` |
| `mawp_new_cold` (`_bar`, `_psi`) | new and cold: stress at `test_temperature` (default 20 °C), full thickness | 19.34 bar |
| `mawp_thickness`, `mawp_head_thickness` | the nominal thicknesses used | 10 mm, 10 mm |
| `mawp_details` | both conditions in full | |

To rate a vessel whose thickness you know, give `provided_thickness` (shell,
new, corrosion allowance included) and, if the heads differ,
`provided_head_thickness`:

```python
model.fit(
    vessel_type="horizontal",
    head_type="ellipsoidal",
    design_pressure=Pressure(10, "bar"),
    design_temperature=Temperature(150, "C"),
    diameter=Diameter(1.2),
    length=Length(4),
    corrosion_allowance=Length(3, "mm"),
    material="sa-516-70",
    joint_efficiency=0.85,
    provided_thickness=Length(12, "mm"),
    provided_head_thickness=Length(10, "mm"),
    hydrotest_basis="mawp",
)
print(model.run().summary())
```

```text
Selected thickness  : 10 mm
Provided thickness  : 12 mm (heads 10 mm)
MAWP hot, corroded  : 13.66 bar (head governs, 10 mm plate)
MAWP new, cold      : 19.5 bar (head governs)
Hydrotest pressure  : 17.76 bar (stress ratio 1), on the MAWP
```

A thickness below the required one gives a MAWP below the design pressure,
and a warning says so. For a quick what-if after a run,
`model.vessel.mawp(thickness=Length(16, "mm"))` returns both conditions for
another thickness (for the first example: 25.07 bar hot and corroded,
30.76 bar new and cold).

How it is calculated:

- Each part uses the thickness formula of the design, solved for the
  pressure, with the same joint efficiency and inside dimensions. So the
  thickness required at the MAWP is exactly the thickness provided. For the
  cylinder, `t = P R / (S E - 0.6 P)` gives `P = S E t / (R + 0.6 t)`. The
  same pressure forms are in Couper, Penney, Fair and Walas, *Chemical
  Process Equipment: Selection and Design*, 2nd ed., Table 18.4.
- The new and cold figure keeps the corrosion allowance in the thickness.
  It is the pressure the new vessel can carry cold, not the MAWP for
  service. It is `None` for IS 2825 materials (no ambient stress value).
- The static head of the contents is not taken off: the module has no
  liquid density or elevation. Nozzles, flanges, loadings other than
  pressure and external pressure are not part of it either.
- `hydrotest_basis="mawp"` bases the hydrotest on the MAWP instead of the
  design pressure (ASME only). The default is unchanged.

## Notes

- Design temperatures down to -20°F (-29°C) use the first allowable-stress
  column of ASME Section II, Part D, Table 1A ("-20 to 100°F"; metric
  "-30 to 40°C"). Below that, the MDMT rules (UCS-66) apply and are not
  evaluated.
- `ug27_validity` reports whether the cylindrical shell is inside the range of
  the UG-27(c)(1) formula (t <= R/2 and P <= 0.385 S E); outside it a warning
  says the Appendix 1-2 thick-wall rules apply.
- The internal volume is the cylinder plus two heads of the shape the
  thickness formulas assume, without a straight flange. A conical head is a
  cone of the given `cone_half_angle`, pi R^3 / (3 tan a) per head. A
  torispherical head has the crown radius (`crown_radius`, default the
  inside diameter) and a knuckle radius of 0.06 times it: 0.0810 D^3 per
  head for the default.
- The weight estimate uses the surface area of the chosen heads (flat,
  ellipsoidal, torispherical, hemispherical or conical).
- The hydrotest pressure follows UG-99(b): 1.3 x pressure x the stress ratio,
  the allowable stress at the test temperature over the allowable stress at
  the design temperature (never below 1). `test_temperature` is the metal
  temperature during the test, default 20 °C. By default the design pressure
  is used in place of the MAWP; `hydrotest_basis="mawp"` uses the calculated
  MAWP instead. A hot vessel gets a
  higher test pressure: SA516-70 at 10 bar and 400 °C has a ratio of
  20.0 / 12.0 ksi = 1.667 and tests at 21.67 bar, not 13 bar. The result
  reports `hydrotest_stress_ratio`, `hydrotest_test_temperature` and
  `hydrotest_allowable_stress_test`. With `std="IS2825"` the ratio is not
  applied (1.3 x design pressure, with a warning).

## Liquid volume at a level

`volume()` gives the whole inside volume. With a liquid level it gives the
liquid up to that level:

```python
vessel = PressureVessel(
    vessel_type="horizontal",
    head_type="ellipsoidal",
    design_pressure=Pressure(10, "bar"),
    design_temperature=Temperature(150, "C"),
    diameter=Diameter(1.2),
    length=Length(4),
    corrosion_allowance=Length(3, "mm"),
    material="sa-516-70",
    joint_efficiency=0.85,
)
print(vessel.volume())                    # 4.976283 m3
print(vessel.volume(Length(0.4, "m")))    # 1.437319 m3
print(vessel.volume(Length(0.6, "m")))    # 2.488141 m3, half full
print(vessel.internal_height())           # 1.2 m, the highest level
```

Where the level is measured from:

| Vessel | Level is measured from | Highest level |
|---|---|---|
| horizontal | the bottom of the shell | the diameter |
| vertical | the bottom of the bottom head | the straight length plus both head depths |
| spherical | the bottom | the diameter |

For a vertical vessel, `datum="tangent"` measures the level from the bottom
tangent line instead (the bottom head is then full):

```python
tower = PressureVessel(
    vessel_type="vertical",
    head_type="ellipsoidal",
    design_pressure=Pressure(10, "bar"),
    design_temperature=Temperature(150, "C"),
    diameter=Diameter(1.2),
    length=Length(4),
    material="sa-516-70",
)
print(tower.internal_height())                           # 4.6 m
print(tower.volume(Length(0.2, "m")))                    # 0.117286 m3, inside the bottom head
print(tower.volume(Length(1.5, "m")))                    # 1.583363 m3
print(tower.volume(Length(1.2, "m"), datum="tangent"))   # 1.583363 m3, the same level
```

With the engine, give `liquid_level` (and `liquid_level_datum` if needed) to
`fit()`. The results then have `liquid_volume`, `liquid_fill_fraction` and
`internal_height`, and the summary has one more line:

```text
Internal volume     : 4.976 m3
Liquid volume       : 1.437 m3 at a level of 0.4 m (28.88% full)
```

The heads are counted from their real shape, the same shape the thickness
and weight calculations use:

| Head | Depth | Volume of one head |
|---|---|---|
| flat | 0 | 0 |
| hemispherical | R | 2 π R³ / 3 |
| 2:1 ellipsoidal | R / 2 | π R³ / 3 |
| conical, half apex angle α | R / tan α | π R³ / (3 tan α) |
| torispherical, crown radius L, knuckle r = 0.06 L | L - (L - r) cos β, with sin β = (R - r) / (L - r) | crown cap plus knuckle (0.0810 D³ for L = D) |

Every case is exact geometry in closed form, with one exception: the heads
of a horizontal vessel with torispherical heads have no closed form, so
they are integrated numerically over the exact head profile (Simpson's rule,
400 intervals; within 1e-11 of a much finer integration in the checks made
for a 2 m by 6 m vessel).

## Scope

The implementation is preliminary internal-pressure sizing based on UG-27(c)(1),
UG-34, UG-32, and UG-99(b). It does **not** complete external-pressure/vacuum,
nozzle reinforcement, support, wind, seismic, fatigue, MDMT, PWHT, or flange
design. Those limitations are also returned in the result warnings.
