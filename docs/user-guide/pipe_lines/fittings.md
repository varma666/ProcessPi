# Class: `Fitting`

The **`Fitting`** class represents a pipe fitting used in hydraulic calculations.  
It provides access to **equivalent length (Le)** and **K-factor** values for fittings,  
which are essential in computing minor losses in pipelines.

---

## Parameters

- **`fitting_type`** (`str`)  
  The type of fitting (e.g., `"elbow_90"`, `"tee_branch"`, `"valve_gate"`).  
  Must be recognized by the standards database (`processpi.pipelines.standards`).
  **Standard Fitting Strings**

    The following `fitting_type` are supported in **ProcessPI**:
    
    - `gate_valve`  
    - `globe_valve`  
    - `angle_valve`  
    - `ball_valve`  
    - `plug_valve_straightway`  
    - `plug_valve_3_way_through_flow`  
    - `plug_valve_branch_flow`  
    - `swing_check_valve`  
    - `lift_check_valve`  
    - `standard_elbow_90_deg`  
    - `standard_elbow_45_deg`  
    - `long_radius_90_deg`  
    - `standard_tee_through_flow`  
    - `standard_tee_through_branch`  
    - `miter_bends_alpha_0`  
    - `miter_bends_alpha_30`  
    - `miter_bends_alpha_60`  
    - `miter_bends_alpha_90`  
    - `sudden_contraction`  
    - `sudden_expansion`  
    - `entrance_sharp`  
    - `entrance_rounded`  
    - `exit`   

- **`diameter`** (`Optional[Diameter]`, default=`None`)  
  Internal diameter of the pipe associated with this fitting.  
  Required for fittings where loss coefficients depend on pipe size.  

- **`quantity`** (`int`, default=`1`)  
  Number of identical fittings of this type.  
  Must be a positive integer.  

---

## Attributes

- **`fitting_type`** (`str`) – Name/type of fitting.  
- **`diameter`** (`Optional[Diameter]`) – Pipe diameter associated with the fitting.  
- **`quantity`** (`int`) – Count of fittings.  

---

## Methods

**`equivalent_length()`**
Computes the **equivalent length (Le)** of the fitting.  
This is the effective pipe length that produces the same pressure drop as the fitting.

**Returns**  
- `Length` (in meters) if available.  
- `None` if not applicable.  

**Raises**  
- `ValueError`: If the equivalent length requires a diameter but none is provided.  

---

**`k_factor()`**
Retrieves the **K-factor** (dimensionless loss coefficient) of the fitting.  

**Returns**  
- `float`: K-factor value.  
- `None`: If not applicable.  

**Raises**  
- `ValueError`: If diameter is required but not provided.  

---

**`calculate()`**
Returns a **dictionary summary** of the fitting, including geometry and loss data.

**Returns**  
```python
{
  "fitting_type": str,
  "quantity": int,
  "diameter_in": float or None,       # diameter in inches
  "diameter_m": float or None,        # diameter in meters
  "equivalent_length_m": float or None,
  "k_factor": float or None
}
```

✅ Example Usage
```py
from processpi.units import Diameter
from processpi.pipelines.fittings import Fitting

# Define a 90-degree elbow fitting for a 4-inch pipe
elbow = Fitting(fitting_type="standard_elbow_90_deg", diameter=Diameter(4, "in"), quantity=2)

# Get equivalent length and K-factor
print(elbow.equivalent_length())
print(elbow.k_factor())

# Export fitting details
print(elbow.calculate())
```

---

## Fitting loss methods

`PipelineEngine.fit(fitting_method=...)` chooses how the pressure loss of every fitting is calculated. The value is case-insensitive.

| `fitting_method` | Loss of one fitting | Depends on |
|------------------|---------------------|------------|
| `"max"` (default) | the higher of `K * rho v^2 / 2` (`K_FACTORS`) and `f * (Le/D) * rho v^2 / 2` (`EQUIVALENT_LENGTHS`) | fitting type, pipe friction factor |
| `"crane"` | `K * rho v^2 / 2`, `K = n * fT` | fitting type, nominal size |
| `"3k"` (or `"darby"`) | `K * rho v^2 / 2`, `K = K1 / Re + Ki * (1 + Kd / Dn^0.3)` | fitting type, Reynolds number, nominal size |
| `"2k"` (or `"hooper"`) | `K * rho v^2 / 2`, `K = K1 / Re + Kinf * (1 + 1 / ID)` | fitting type, Reynolds number, bore |

- **`"max"`** is the rule of the engine since issue #108 and stays the default: nothing changes unless a method is chosen.
- **`"crane"`**: Crane Technical Paper No. 410M (Metric Edition, SI Units, 1999). `fT` is the friction factor of clean commercial steel pipe of the fitting's nominal size in complete turbulence (page A-26, `CRANE_FRICTION_FACTORS`), `n` the multiple of the "K" Factor Table (pages A-27 to A-29, `CRANE_K_TABLE`). `K` does not change with the Reynolds number: the paper uses the same `K` in laminar flow (page 2-11, and Example 4-8 on page 4-4). The `fT` table covers 1/2 in to 24 in and has no 3 1/2 in size.
- **`"3k"`**: the Darby 3-K method, `Dn` the nominal size in inches (`DARBY_3K_TABLE`; the constants are those two reproductions of Darby's table agree on, see the note above the table in `standards.py`). The `K1 / Re` term raises `K` in laminar flow.
- **`"2k"`**: the Hooper 2-K method, `ID` the internal diameter in inches (`HOOPER_2K_TABLE`; Perry's Chemical Engineers' Handbook, 9th ed., Eq. 6-96 and Table 6-6). It also has the `K1 / Re` term.

The Crane and 3-K methods read the nominal size of the pipe. A pipe given by its bore only takes the standard size whose STD bore is nearest (102.26 mm is 4 in).

**One elbow, four methods.** The case of issue #108: one `standard_elbow_90_deg` in a 4 in STD pipe (bore 102.26 mm), water at 25 C, 50 m3/h (velocity 1.691 m/s, `rho v^2 / 2` = 1422.28 Pa, Re = 188 498, pipe friction factor 0.018617).

```py
from processpi.components import Water
from processpi.pipelines.engine import PipelineEngine
from processpi.pipelines.fittings import Fitting
from processpi.units import Diameter, Length, VolumetricFlowRate

for method in ("max", "crane", "3k", "2k"):
    engine = PipelineEngine().fit(
        fluid=Water(), flowrate=VolumetricFlowRate(50, "m3/h"), length=Length(100, "m"),
        nominal_diameter=Diameter(4, "in"),
        fittings=[Fitting("standard_elbow_90_deg")],
        fitting_method=method,
    )
    loss = engine.run().results["components"][0]["fitting_losses"][0]
    print(f"{method:6s} {loss['fitting_method']:6s} K = {loss['k_factor']:.4f}  dp = {loss['dp_Pa']:8.2f} Pa")
```

```text
max    K      K = 0.9000  dp =  1280.05 Pa
crane  Crane  K = 0.5100  dp =   725.36 Pa
3k     3-K    K = 0.5137  dp =   730.63 Pa
2k     2-K    K = 0.5036  dp =   716.26 Pa
```

| Method | K of the elbow | Loss, Pa | By hand |
|--------|----------------|----------|---------|
| `"max"` | 0.9 | 1280.05 | `K_FACTORS` 0.9 gives 1280.05 Pa; `Le/D` = 30 gives 30 x 0.018617 x 1422.28 = 794.36 Pa; the higher is used |
| `"crane"` | 0.51 | 725.36 | 30 fT = 30 x 0.017 |
| `"3k"` | 0.5137 | 730.63 | 800 / 188498 + 0.14 x (1 + 4.0 / 4^0.3) |
| `"2k"` | 0.5036 | 716.26 | 800 / 188498 + 0.40 x (1 + 1 / 4.026) |

The three published methods lie within 2.1 % of each other here. The default is higher: its `K_FACTORS` value (0.9) is one figure for every size, while the three methods lower `K` as the size grows (Crane's 30 fT is 0.81 at 1/2 in and 0.36 at 24 in).

**What each method covers.** The table shows the constants used for each fitting name: the multiple of `fT` (or a fixed `K`) for Crane, `K1, Ki, Kd` for 3-K, `K1, Kinf` for 2-K. "default rule" means the method has no row that clearly matches the name: that fitting is calculated by the `"max"` rule, with a `UserWarning`.

| Fitting | `"crane"` | `"3k"` | `"2k"` |
|---------|-----------|--------|--------|
| `gate_valve` | 8 fT | 300, 0.037, 3.9 | 300, 0.1 |
| `globe_valve` | 340 fT | 1500, 1.7, 3.6 | 1500, 4 |
| `angle_valve` | 150 fT | 1000, 0.69, 4 | 1000, 2 |
| `ball_valve` | 3 fT | 300, 0.017, 3.5 | 300, 0.1 |
| `plug_valve_straightway` | 18 fT | 300, 0.084, 3.9 | 300, 0.1 |
| `plug_valve_3_way_through_flow` | 30 fT | 300, 0.14, 4 | default rule |
| `plug_valve_branch_flow` | 90 fT | 500, 0.41, 4 | default rule |
| `swing_check_valve` | 100 fT | 1500, 0.46, 4 | 1500, 1.5 |
| `lift_check_valve` | 600 fT | 2000, 2.85, 3.8 | 2000, 10 |
| `standard_elbow_90_deg` | 30 fT | 800, 0.14, 4 | 800, 0.4 |
| `standard_elbow_45_deg` | 16 fT | 500, 0.071, 4.2 | 500, 0.2 |
| `long_radius_90_deg` | 14 fT | 800, 0.071, 4.2 | 800, 0.2 |
| `standard_tee_through_flow` | 20 fT | 200, 0.091, 4 | 200, 0.1 |
| `standard_tee_through_branch` | 60 fT | 500, 0.274, 4 | 500, 0.7 |
| `miter_bends_alpha_0` | 2 fT | default rule | default rule |
| `miter_bends_alpha_30` | 8 fT | default rule | default rule |
| `miter_bends_alpha_60` | 25 fT | default rule | default rule |
| `miter_bends_alpha_90` | 60 fT | 1000, 0.27, 4 | 1000, 1.15 |
| `sudden_contraction` | default rule | default rule | default rule |
| `sudden_expansion` | default rule | default rule | default rule |
| `entrance_sharp` | K = 0.5 | default rule | default rule |
| `entrance_rounded` | K = 0.04 | default rule | default rule |
| `exit` | K = 1 | default rule | default rule |

Notes on the rows chosen:

- "Standard" elbows and tees use the threaded (screwed) rows of the 3-K and 2-K tables, the same fittings as the Crane "standard" rows.
- Where the Crane table shows two designs of a valve, the conventional one is used: angle valve 150 fT (not 55), swing check 100 fT (not 50), lift check 600 fT (not 55). Valves are fully open and full bore.
- `long_radius_90_deg` is the r/d = 1.5 elbow in each table.
- `sudden_contraction` and `sudden_expansion` stay on the default rule: Crane gives them as formulas in the diameter ratio (page A-26), which a fitting name does not carry, and the 3-K and 2-K tables do not list them.
- Pipe entrances and the exit are in the Crane table only.
- The Crane `K` values are for Schedule 40 pipe (Class 300 and lower); the paper's correction for other bores (Equation 2-5) is not applied.

**Reading the result.** Each entry of `fitting_losses` says what was done:

```py
fittings = [Fitting("globe_valve"), Fitting("standard_elbow_90_deg", quantity=4),
            Fitting("sudden_contraction"), Fitting("exit")]
engine = PipelineEngine().fit(
    fluid=Water(), flowrate=VolumetricFlowRate(50, "m3/h"), length=Length(100, "m"),
    nominal_diameter=Diameter(4, "in"), fittings=fittings, fitting_method="3k",
)
for loss in engine.run().results["components"][0]["fitting_losses"]:
    print(f"{loss['fitting_type']:22s} x{loss['quantity']}  {str(loss['fitting_method']):5s} "
          f"K = {loss['k_factor']:.4f}  dp = {loss['dp_Pa']:9.2f} Pa  fallback: {loss['fallback']}")
```

```text
UserWarning: Fitting method '3k': 'sudden_contraction' is not in the 3-K table. The default rule (the higher of the K-factor and equivalent-length losses) is used for this fitting.
UserWarning: Fitting method '3k': 'exit' is not in the 3-K table. The default rule (the higher of the K-factor and equivalent-length losses) is used for this fitting.
globe_valve            x1  3-K   K = 5.7457  dp =   8171.92 Pa  fallback: None
standard_elbow_90_deg  x4  3-K   K = 0.5137  dp =   2922.54 Pa  fallback: None
sudden_contraction     x1  K     K = 0.4200  dp =    597.36 Pa  fallback: 'sudden_contraction' is not in the 3-K table
exit                   x1  K     K = 1.0000  dp =   1422.28 Pa  fallback: 'exit' is not in the 3-K table
```

| Key | Meaning |
|-----|---------|
| `fitting_method` | the method that gave `dp_Pa`: `"K"` or `"Le/D"` (default rule), `"Crane"`, `"3-K"`, `"2-K"` |
| `requested_method` | the `fit()` choice: `"max"`, `"crane"`, `"3k"` or `"2k"` |
| `fallback` | `None`, or why the default rule was used instead of the requested method |
| `table_row` | the row of the method's table that was used |
| `nominal_size_in` | the nominal size (NPS, inches) the Crane or 3-K method used |
| `k_factor` | `K` of one fitting; `dp_Pa` covers the whole `quantity` |

A `K`, `K_factor`, `Le`, `total_K` or `total_Le` set on a fitting is used whatever the method (`data_source` is then `"given"`).

A bad name is refused: `fit(fitting_method="k")` raises `ValueError: Unknown fitting_method 'k'. Valid values: 'max', 'crane', '3k', '2k' ('max' is the default: the higher of the K-factor and equivalent-length losses).`
