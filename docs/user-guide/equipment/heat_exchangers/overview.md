# HeatExchanger Engine

The **`HeatExchangerEngine`** is the central interface for all heat
exchanger calculations in **ProcessPI**. It provides a unified workflow
for designing, rating, and analyzing multiple classes of heat exchangers
while maintaining a consistent API.

The engine automatically selects an appropriate exchanger type when one
is not explicitly specified, performs thermal and hydraulic
calculations, validates engineering inputs, and returns structured
engineering reports suitable for design studies and troubleshooting.

------------------------------------------------------------------------

# Capabilities

## Unified Engineering Interface

-   Single API for all supported heat exchangers
-   Design and Rating modes
-   Automatic exchanger selection
-   Multiple design methodologies
-   Structured engineering reports
-   Automatic unit handling
-   Engineering validation and warnings

------------------------------------------------------------------------

## Supported Heat Exchanger Types

The engine currently supports:

-   Shell & Tube Heat Exchangers
-   Double Pipe Heat Exchangers
-   Condensers
-   Evaporators
-   Reboilers

Future releases will add Plate, Air-Cooled, Spiral and Compact Heat
Exchangers.

------------------------------------------------------------------------

# Design Methodologies

## Kern Method

Suitable for preliminary thermal design and sizing.

## Bell--Delaware Method

Improved shell-side analysis accounting for leakage, bypass streams and
shell-side correction factors.

------------------------------------------------------------------------

# Engine Workflow

## `fit()`

Configures the engine by accepting inlet and outlet material streams
together with equipment specifications.

### Parameters

-   `hot_in`
-   `cold_in`
-   `hot_out`
-   `cold_out`
-   `hx_type`
-   Additional design specifications

### Overall heat-transfer coefficient

A U can be given in one of two ways (a `HeatTransferCoefficient`, or a
number in W/m²·K):

-   `assumed_U`: a starting guess only. The design iterates U from the
    film coefficients, fouling and wall, and resizes the area until U
    converges, exactly as when no U is given (the starting value then
    comes from the table of typical U values).
-   `specified_U`: U is fixed. The area is sized at it and U is not
    iterated. The U calculated from the film coefficients is still
    reported, together with the area the duty would need at it, and a
    `U_BASIS_WARNING` says when the exchanger falls short of that area or
    exceeds it by more than 35 %.

Passing both is an error. The older `U` keyword is read as `assumed_U`
and raises a `DeprecationWarning`. The results report the basis used in
`u_basis`: `"specified"`, `"assumed"` or `"calculated"` (no U given).
The double-pipe design has no film-coefficient model, so it uses either
keyword as the design U (350 W/m²·K, `u_basis` `"default"`, when none is
given).

### Condensate properties of a condenser

The condensing film coefficient of a `condenser` is the Nusselt equation
for a vertical surface (Perry's 8th ed., p. 5-12, Eq. 5-79). It needs the
density, viscosity and thermal conductivity of the condensate. Each one
is taken from the first of these that gives it:

-   the `condensate_density` (kg/m³), `condensate_viscosity` (Pa·s) and
    `condensate_k` (W/m·K) specifications;
-   the hot stream's component as a liquid at the condensing temperature
    and the stream pressure;
-   a guess (50 times the vapour density, 3e-4 Pa·s, 0.1 W/m·K), reported
    with an `ASSUMPTION_WARNING`.

The component is used when it describes a liquid: denser, more viscous
and more conductive than the same component as a gas. The placeholders
(`Gas`, `Vapor`, `Oil`, `OrganicLiquid`, `InorganicLiquid`) do not, and
neither does `Steam`, which returns the CoolProp values at the stream
temperature and pressure whatever the phase. The hot stream must also be
given as a vapour (`phase="vapor"`). For those cases give the three
specifications. The results report the values used and where each came
from (`"given"`, `"component"` or `"default"`) in
`condensate_properties`.

``` python
from processpi.components import Steam, Water
from processpi.equipment.heatexchangers import HeatExchangerEngine
from processpi.streams import MaterialStream
from processpi.units import MassFlowRate, Pressure, Temperature


def condenser(component, **specs):
    steam = MaterialStream("steam", component=component, phase="vapor", temperature=Temperature(120, "C"),
                           pressure=Pressure(1.9, "bar"), mass_flow=MassFlowRate(2, "kg/s"))
    water = MaterialStream("cw", component=Water(), phase="liquid", temperature=Temperature(25, "C"),
                           pressure=Pressure(1, "bar"), mass_flow=MassFlowRate(40, "kg/s"))
    engine = HeatExchangerEngine().fit(hx_type="condenser", hot_in=steam, cold_in=water,
                                       latent_heat=2_135_500, mode="design", **specs)
    return engine.run().data


for label, data in (
    ("Water", condenser(Water())),
    ("Steam", condenser(Steam())),
    ("Steam, given", condenser(Steam(), condensate_density=943.1, condensate_viscosity=2.32e-4, condensate_k=0.682)),
):
    basis = data["condensate_properties"]
    print(f"{label:13s} h = {data['h_shell']:6.0f} W/m2K, area = {data['Area'].to('m2').value:5.1f} m2, "
          f"rho = {basis['density_kg_m3']:6.1f} kg/m3, mu = {basis['viscosity_Pa_s']:.3e} Pa s, "
          f"k = {basis['k_W_mK']:.4f} W/m K, {basis['source']['density']}")
```

``` text
Water         h =   4550 W/m2K, area =  43.3 m2, rho =  942.6 kg/m3, mu = 2.287e-04 Pa s, k = 0.6835 W/m K, component
Steam         h =   1200 W/m2K, area =  76.4 m2, rho =   53.6 kg/m3, mu = 3.000e-04 Pa s, k = 0.1000 W/m K, default
Steam, given  h =   4528 W/m2K, area =  37.9 m2, rho =  943.1 kg/m3, mu = 2.320e-04 Pa s, k = 0.6820 W/m K, given
```

The film coefficient is held between 1200 and 20 000 W/m²·K. The
benzene condenser of the examples gives 718 W/m²·K from this equation
(horizontal, 5 m tubes), so it is reported at the 1200 floor with or
without its liquid properties.

### Functionality

-   Validates MaterialStream objects
-   Stores process specifications
-   Selects calculation method
-   Supports Design and Rating workflows
-   Enables method chaining

Returns:

``` python
HeatExchangerEngine
```

------------------------------------------------------------------------

## Automatic Heat Exchanger Selection

When `hx_type` is omitted, the engine automatically determines the most
appropriate exchanger.

Decision logic includes:

-   Vapor → Liquid → Condenser
-   Liquid → Vapor → Reboiler
-   Small flowrates → Double Pipe
-   Otherwise → Shell & Tube

This allows rapid preliminary studies with minimal user input.

------------------------------------------------------------------------

## `run()`

Executes the complete engineering calculation.

### Design Mode

Performs:

-   Heat duty calculations
-   LMTD evaluation
-   Overall heat transfer coefficient estimation
-   Area sizing
-   Tube count estimation
-   Tube length estimation
-   Tube and shell velocities
-   Tube-side pressure drop
-   Shell-side pressure drop
-   Engineering assessment
-   Design recommendations

### Rating Mode

Evaluates existing equipment using known geometry.

Required geometry typically includes:

-   Tube OD
-   Tube ID
-   Tube Length

Returns a `HeatExchangerResults` object.

------------------------------------------------------------------------

## `summary()`

Produces a concise engineering report including:

-   Heat Duty
-   Area
-   U Value and U basis
-   Velocities
-   Pressure Drops
-   Tube Count
-   Tube Length
-   Engineering Status
-   Assessment
-   Warnings
-   Recommendations

------------------------------------------------------------------------

# HeatExchangerResults

The engine returns a structured results object providing several
reporting utilities.

## `summary()`

Human-readable engineering report.

## `detailed_summary()`

Returns the complete calculation dictionary.

## `trace()`

Displays the engineering calculation trace grouped into sections:

-   Thermal
-   Geometry
-   Hydraulics
-   Dimensionless Numbers
-   Phase Change
-   General

Useful for debugging and validation.

## `debug_summary()`

Returns diagnostic information including:

-   Solver status
-   Iteration count
-   U-values
-   Velocities
-   Pressure drops
-   Warning count
-   Optimization actions

------------------------------------------------------------------------

# Engineering Capabilities

Current capabilities include:

## Thermal Design

-   Heat Duty
-   LMTD
-   Overall Heat Transfer Coefficient
-   Required Area
-   Heat Balance

## Hydraulic Design

-   Tube-side velocity
-   Shell-side velocity
-   Tube pressure drop
-   Shell pressure drop

## Geometry

-   Tube sizing
-   Tube count
-   Tube length
-   Bundle sizing

## Phase Change

-   Condensation
-   Evaporation
-   Reboiling

## Engineering Validation

The engine performs automatic validation and generates:

-   Engineering warnings
-   Design assessments
-   Recommendations
-   Calculation trace

------------------------------------------------------------------------

# Integration

The HeatExchangerEngine integrates directly with:

-   Streams Module
-   Components Module
-   Units Module
-   Calculation Engine
-   Equipment Module

Material properties are obtained directly from `MaterialStream` objects,
allowing realistic process simulations.

## Fluid service data from the component

Every component supplies `hx_data()` and `httype()`, which the exchanger
reads for fouling factors, corrosion severity (which fluid goes in the
tubes), velocity bands and the U category:

``` python
from processpi.components import AceticAcid
from processpi.units import Temperature

AceticAcid(temperature=Temperature(70, "C")).hx_data()
# {'family': 'organic', 'phase': 'liquid', 'velocity_key': 'acetic_acid',
#  'u_key': 'organic', 'fouling_key': 'hydrocarbons', 'corrosion_key': 'acid'}
```

Each component file sets a few class attributes; `Component` turns them
into the dictionary at the stream's phase:

| Attribute | Meaning | Rows it names |
|---|---|---|
| `_hx_family` | `organic` or `inorganic` | |
| `_hx_liquid_type` | U category as a liquid | `HX_U_STANDARDS` |
| `_hx_vapor_type` | U category as a vapour, if fixed (`steam`) | `HX_U_STANDARDS` |
| `_hx_fouling_key` | fouling row | `FOULING_FACTOR_DATABASE` |
| `_hx_corrosion_key` | corrosion row (`acid`, `amine`, `inert_gas`, ...) | `CORROSION_SEVERITY_DATABASE` |
| `_hx_velocity_key` | velocity row, when the fluid has its own | `RECOMMENDED_VELOCITIES` |

`httype()` gives the liquid type for a liquid, `vapor` for a vapour below
its critical temperature, and `gas_low_pressure` (up to 3 bar) or
`gas_high_pressure` above it.

------------------------------------------------------------------------

# Flowsheet simulation: condensing and boiling

As a `Flowsheet` unit, an exchanger's `simulate()` closes its energy balance and
writes the outlet streams. One or both sides may condense or boil.

A side that changes phase leaves at a molar vapour fraction (0 = saturated
liquid, 1 = saturated vapour) at its inlet pressure, so its outlet is at the
bubble point, the dew point or in between (Raoult's law). Its heat is the
enthalpy change to that state: sensible heat in the inlet phase, then the heat of
vaporisation of the moles that change phase. A side that stays in its phase
takes the duty as sensible heat with the cp of its inlet. Steam is a `Steam`
stream (CoolProp) or a `Water` stream.

| Spec | Meaning |
|---|---|
| `hot_out_vapor_fraction`, `cold_out_vapor_fraction` | outlet vapour fraction of a side that changes phase |
| `hot_out_phase="liquid"`, `cold_out_phase="gas"` | the same as a vapour fraction of 0 or 1 |
| `hot_out_temperature`, `cold_out_temperature` | outlet of a side that stays in its phase |

A `CondenserHX` with `condensation_mode="total"` (the default) condenses its hot
side to 0; a `ReboilerHX` or `EvaporatorHX` needs `cold_out_vapor_fraction`.

There is one energy balance, so exactly one quantity is left open and solved:
the flow of one side (its inlet has no flow) or the outlet temperature of a side
that stays in its phase. A solved flow is written to the outlet stream; the
inlet is left as given. Nothing open, or two things open, is refused with a
message, and so is a temperature cross at either end.

``` python
from processpi.components import Benzene, Mixture, Steam, Toluene
from processpi.equipment.heatexchangers import CondenserHX, ReboilerHX
from processpi.streams import MaterialStream
from processpi.units import MolarFlowRate, Pressure, SpecificHeat, Temperature


def btx(name, t, phase):
    return MaterialStream(
        name,
        component=Mixture({Benzene: 0.5, Toluene: 0.5}, temperature=Temperature(t, "C"),
                          pressure=Pressure(1, "atm"), phase=phase),
        temperature=Temperature(t, "C"), pressure=Pressure(1, "atm"),
        molar_flow=MolarFlowRate(100, "mol/s"), phase=phase,
    )


# Total condenser: vapour at 105 C to saturated liquid, cooling water 25 -> 35 C.
cw = MaterialStream("CW", temperature=Temperature(25, "C"), pressure=Pressure(3, "bar"),
                    specific_heat=SpecificHeat(4180, "J/kgK"))      # no flow: it is solved
condenser = CondenserHX(name="E-101", cold_out_temperature=Temperature(35, "C"))
condenser.connect_inlet("hot_in", btx("overhead", 105, "gas"))
condenser.connect_inlet("cold_in", cw)
condenser.connect_outlet("hot_out", MaterialStream("condensate"))
condenser.connect_outlet("cold_out", MaterialStream("CW return"))
r = condenser.simulate()
print(f"Q          {r['Q'].to('kW').original_value:.1f} kW")
print(f"condensate {condenser.hot_out.temperature.to('C').original_value:.2f} C, {condenser.hot_out.phase}")
print(f"water      {r['cold_mass_flow'].to('kg/s').original_value:.2f} kg/s")

# Kettle reboiler: 40 % of the bottoms liquid boiled by 3 bar steam.
steam = MaterialStream(
    "LP steam",
    component=Steam(temperature=Temperature(140, "C"), pressure=Pressure(3, "bar"), phase="gas"),
    temperature=Temperature(140, "C"), pressure=Pressure(3, "bar"), phase="gas",
)                                                                    # no flow: it is solved
reboiler = ReboilerHX(name="E-102", hot_out_phase="liquid", cold_out_vapor_fraction=0.4)
reboiler.connect_inlet("hot_in", steam)
reboiler.connect_inlet("cold_in", btx("bottoms", 92.15, "liquid"))
reboiler.connect_outlet("hot_out", MaterialStream("condensate"))
reboiler.connect_outlet("cold_out", MaterialStream("boil-up"))
r = reboiler.simulate()
print(f"Q          {r['Q'].to('kW').original_value:.1f} kW")
print(f"boil-up    {reboiler.cold_out.temperature.to('C').original_value:.2f} C, {reboiler.cold_out.phase}")
print(f"steam      {r['hot_mass_flow'].to('kg/h').original_value:.0f} kg/h, condensate at "
      f"{reboiler.hot_out.temperature.to('C').original_value:.2f} C")
```

``` text
Q          3379.9 kW
condensate 92.15 C, liquid
water      80.86 kg/s
Q          1305.7 kW
boil-up    94.83 C, two-phase
steam      2158 kg/h, condensate at 133.52 C
```

The boil-up leaves two-phase; a `FlashDrum` at its temperature and pressure
splits it into the 40 % vapour and the liquid. Not modelled: subcooling or
superheating at the outlet, pressure drop, and a pinch inside the exchanger.

------------------------------------------------------------------------

# Key Features

-   Unified API
-   Automatic exchanger selection
-   Design & Rating modes
-   Kern and Bell--Delaware methods
-   Multiple exchanger types
-   Engineering validation
-   Structured reporting
-   Calculation tracing
-   Debug summaries
-   Unit-aware calculations
-   Extensible architecture

------------------------------------------------------------------------

# Current Limitations

-   Steady-state calculations only
-   Single-pass design focus
-   No mechanical design calculations
-   No vibration analysis
-   No fouling lifecycle prediction
-   Limited optimization algorithms

------------------------------------------------------------------------

# Future Roadmap

Short Term

-   Plate Heat Exchangers
-   Air-Cooled Heat Exchangers
-   Extended optimization

Mid Term

-   Mechanical design utilities
-   Cost estimation
-   Automatic exchanger selection improvements

Long Term

-   Multi-stream exchangers
-   Dynamic simulation
-   Fouling prediction
-   Pinch-analysis integration
-   AI-assisted design optimization

------------------------------------------------------------------------

# Example

``` python
from processpi.equipment import HeatExchangerEngine

hx = HeatExchangerEngine(method="kern")

hx.fit(
    hot_in=hot_stream,
    cold_in=cold_stream,
    mode="design"
)

results = hx.run()

print(results.summary())
```
