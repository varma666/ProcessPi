# Absorbers and Strippers

`AbsorptionEngine` is a shortcut design of a countercurrent gas absorber or
stripper for a dilute solute, with the same `fit()` / `run()` interface as the
pipeline, heat exchanger and distillation engines.

The liquid enters at the top and the gas at the bottom. The equilibrium line
is straight, y = m x, and so is the operating line. The Kremser equation then
gives the theoretical stages for a required recovery, or the recovery of a
given number of stages, in closed form. Colburn's equation gives the overall
transfer units of a packed column, and with the height of a transfer unit as
an input, the packed height.

```python
from processpi.equipment import AbsorptionEngine
from processpi.units import Length, MolarFlowRate

model = AbsorptionEngine(name="T-201")
model.fit(
    operation="absorber",
    m=2.09,                              # acetone in water at 25 C and 1 atm
    gas=MolarFlowRate(100, "kmol/h"),
    y_in=0.02,                           # 2 mole % acetone in air
    y_out=0.00005,                       # 50 ppm by volume
    rate_factor=1.5,                     # water at 1.5 times the minimum
    htu=Length(0.70, "m"),
)
result = model.run()
print(result.summary())
```

```text
===============
ABSORBER: T-201
===============
Method              : Kremser equation (theoretical stages), Colburn equation (transfer units)
Basis               : mole fractions, total flows constant
Equilibrium         : y = 2.09 x
Specified           : y_out = 5e-05; rate_factor = 1.5

Solute balance
--------------
Stream            In         Out   (solute mole fraction)
Gas             0.02       5e-05
Liquid             0  0.00637959
Recovery            : 99.75 % of the solute in the entering gas (absorbed)
Limit               : 100.00 % with infinite stages at this solvent rate

Rates
-----
Gas                 : 100.000 kmol/h
Liquid              : 312.716 kmol/h
Solute transferred  : 1.9950 kmol/h
Minimum liquid      : 208.477 kmol/h (infinite stages)
L / G               : 3.1272 mol/mol
Minimum L / G       : 2.0848 (operating at 1.50 x minimum)
Absorption factor   : A = L / (m G) = 1.4962
  at the tower ends : 1.5267 top, 1.5058 bottom (with the transfer counted in the total flows)

Stages and transfer units
-------------------------
Theoretical stages  : 12.14
Transfer units      : N_OG = 14.75 (1.215 per theoretical stage)
Packed height       : 10.327 m (height of a transfer unit 0.700 m, HETP 0.850 m)

Assumptions
-----------
- Dilute solute: straight operating line and straight equilibrium line y = m x.
- Isothermal: no heat of solution, no solvent evaporation, no chemical reaction.
- Theoretical stages; a packed height needs the height of a transfer unit as an input.
- Mole-fraction basis: the total gas and liquid flows are taken as constant in the balance.
- The entering liquid is solute-free (x_in = 0).
```

The equilibrium slope 2.09 is the value Perry's Handbook tabulates for acetone
in water at 25 °C and 760 mmHg (8th ed., p. 14-18).

Every number is also in `result.data` (or `result["key"]`), as ProcessPI unit
objects where the quantity has a unit: `result["stages"]`,
`result["liquid_in"].to("kmol/h")`, `result["packed_height"].to("m")`,
`result["x_out"]`. `model.summary()` and `model.results()` return the last
run, as in the other engines.

## Specifications

These are the keyword arguments of `fit()`.

| Spec | Meaning |
|------|---------|
| `operation` | `"absorber"` (default) or `"stripper"`. |
| `m` | Slope of the equilibrium line y = m x, in mole fractions. Always an input: see [The equilibrium slope](#the-equilibrium-slope). |
| `gas`, `liquid` | Entering molar flows, `MolarFlowRate` or mol/s. |
| `y_in`, `x_in` | Solute mole fraction in the entering gas and the entering liquid. The solvent of an absorber and the gas of a stripper are solute-free unless given. |
| `recovery` | Fraction of the solute in the entering gas (absorber) or liquid (stripper) that is transferred. |
| `y_out` or `x_out` | Instead of `recovery`: the outlet mole fraction of the gas (absorber) or of the liquid (stripper). |
| `stages` | Instead of a recovery: theoretical stages of an existing column. The recovery is the result. |
| `transfer_units` | The same for a packed column: N<sub>OG</sub> of an absorber, N<sub>OL</sub> of a stripper. |
| `packed_height` with `htu` | The same, as N = packed height / height of a transfer unit. |
| `rate_factor` | In place of the solvent flow of an absorber or the gas flow of a stripper: that flow as a multiple of the minimum. Needs a recovery or an outlet composition. |
| `absorption_factor`, `stripping_factor` | In place of that flow: A = L / (m G) or S = m G / L. |
| `htu` | Height of an overall transfer unit, H<sub>OG</sub> (absorber) or H<sub>OL</sub> (stripper), `Length` or m. Gives the packed height and the HETP. |
| `tray_efficiency` | Overall tray efficiency. Gives the actual trays, rounded up. |
| `basis` | `"mole_fraction"` (default) or `"mole_ratio"`: see [Mole fractions or mole ratios](#mole-fractions-or-mole-ratios). |

Give one separation spec (`recovery`, `y_out` / `x_out`, `stages`,
`transfer_units` or `packed_height`) and one rate spec (both flows, or
`rate_factor`, or a factor). The gas flow of an absorber and the liquid flow of
a stripper are optional when a factor or a `rate_factor` is given; without
them the result has the ratios and compositions but no absolute rates.

There is no default solvent rate. Perry's Handbook suggests a liquid-to-gas
ratio 1.2 to 1.5 times the minimum for an absorber, and m G / L = 1.4 as a rule
of thumb for a stripper (8th ed., pp. 14-9, 14-10).

## The equations

Subscript 1 is the bottom of the tower and 2 the top, as in Perry's Handbook.
All equation numbers are those of the 8th edition, Section 14; the 9th edition
uses the same numbers.

| Quantity | Relation | Source |
|---|---|---|
| Absorption factor | A = L / (m G) | p. 14-14 |
| Stripping factor | S = m G / L = 1 / A | p. 14-15 |
| Fraction absorbed in N stages | (y<sub>1</sub> - y<sub>2</sub>) / (y<sub>1</sub> - m x<sub>2</sub>) = (A<sup>N+1</sup> - A) / (A<sup>N+1</sup> - 1) | Eq. (14-31) |
| The same at A = 1 | N / (N + 1) | Eq. (14-32) |
| Stages of an absorber | N = ln[(1 - 1/A) (y<sub>1</sub> - m x<sub>2</sub>) / (y<sub>2</sub> - m x<sub>2</sub>) + 1/A] / ln A | Eq. (14-33) |
| Fraction stripped in N stages | (x<sub>2</sub> - x<sub>1</sub>) / (x<sub>2</sub> - y<sub>1</sub>/m) = (S<sup>N+1</sup> - S) / (S<sup>N+1</sup> - 1) | Eq. (14-39) |
| Stages of a stripper | N = ln[(1 - A) (x<sub>2</sub> - y<sub>1</sub>/m) / (x<sub>1</sub> - y<sub>1</sub>/m) + A] / ln S | Eq. (14-40) |
| Limit for many stages, factor below 1 | fraction = A (or S) | Eqs. (14-50), (14-56) |
| Transfer units, absorber | N<sub>OG</sub> = ln[(1 - 1/A) (y<sub>1</sub> - m x<sub>2</sub>) / (y<sub>2</sub> - m x<sub>2</sub>) + 1/A] / (1 - 1/A) | Eq. (14-23) |
| Transfer units, stripper | N<sub>OL</sub>, the same with S and the liquid compositions | Eq. (14-28) |
| Transfer units per stage | N<sub>OG</sub> / N = ln A / (1 - 1/A) | Eq. (14-34) |
| Packed height | h = H<sub>OG</sub> N<sub>OG</sub> = HETP x N | Eq. (14-35) |
| Minimum liquid rate | (L / G)<sub>min</sub> = m x fraction: the liquid leaves in equilibrium with the entering gas | p. 14-9; Ludwig, vol. 2, p. 109 |
| Actual trays | N / overall efficiency | Eq. (14-44) |

The Kremser equation is also Eq. (13.143) of Couper et al., *Chemical Process
Equipment: Selection and Design* (2nd ed., p. 423), and Eq. (8-195) of Ludwig,
*Applied Process Design for Chemical and Petrochemical Plants* (vol. 2, 3rd
ed., p. 108).

At a factor of exactly 1 the general expressions are 0/0. The code uses their
limits there: N / (N + 1), and fraction / (1 - fraction) for both the stages and
the transfer units. Close to 1 it evaluates the same expressions in a form
that does not lose digits.

The minimum stripping gas rate, (G / L)<sub>min</sub> = fraction / m, is the
mirror of the minimum liquid rate: the gas leaves in equilibrium with the
entering liquid.

## Rating a column

Give `stages`, or `packed_height` and `htu`, in place of the recovery:

```python
rated = AbsorptionEngine(name="T-201").fit(
    m=2.09, gas=MolarFlowRate(100, "kmol/h"), liquid=MolarFlowRate(349, "kmol/h"),
    y_in=0.02, stages=10,
).run()
rated["y_out"], rated["recovery"]            # 4.78e-05, 0.9976

packed = AbsorptionEngine(name="T-201").fit(
    m=2.09, gas=MolarFlowRate(100, "kmol/h"), liquid=MolarFlowRate(349, "kmol/h"),
    y_in=0.02, packed_height=Length(8, "m"), htu=Length(0.70, "m"),
).run()
packed["transfer_units"], packed["y_out"]    # 11.43, 8.24e-05
```

When the absorption factor is below 1, no number of stages recovers more than
the factor itself: the solvent is saturated first. The result gives that limit
as `maximum_recovery`, and asking for more raises a `ValueError`.

## A stripper

Example 4 of Perry's Section 14: acetone is steam-stripped from water,
y = 33 x, 99.9 % recovery, m G / L = 1.4, tray efficiency 30 %.

```python
stripper = AbsorptionEngine(name="T-301").fit(
    operation="stripper", m=33, x_in=0.00573, recovery=0.999,
    stripping_factor=1.4, tray_efficiency=0.30,
)
result = stripper.run()
result["stages"], result["actual_trays"]     # 16.81, 57
```

The book gets 16.8 theoretical trays and 16.8 / 0.3 = 56 actual trays; the
engine rounds 16.81 / 0.30 = 56.05 up to 57.

The summary of this run ends with a warning:

```text
Warnings
--------
- The stripping factor changes by 12.9 % between the ends of the tower once the transfer is counted in the total flows; the Kremser equation takes it as constant, which holds for a dilute solute.
```

The liquid is dilute (0.57 mole %) but the equilibrium line is steep, so the
gas leaves with 13 mole % acetone. A system is dilute for this method only
when both streams are.

## The equilibrium slope

`m` is always an input. The package's vapour-liquid equilibrium is Raoult's
law, K = P<sub>sat</sub> / P, and that is not valid for a gas dissolving in a
solvent: a gas above its critical temperature has no vapour pressure, and
below it the liquid-phase activity coefficient of a dilute solute is far from
1 (6.9 for acetone in water at 25 °C in Perry's table, p. 14-18). Use a
Henry's-law constant divided by the total pressure, m = H / P, or a measured
K value.

## Mole fractions or mole ratios

Perry's Eqs. (14-31) to (14-40) are written in mole fractions with the total
flows L and G taken as constant. That is the default basis. It keeps the
equilibrium line y = m x exact and treats the operating line as straight.

`basis="mole_ratio"` works with moles of solute per mole of solute-free gas
and liquid, Y = y / (1 - y) and X = x / (1 - x), and with the solute-free flows.
The solute balance is then exact (Perry's Eq. 14-12), and the equilibrium line
is taken as Y = m X. Inputs and results stay in mole fractions and total
flows.

The two bases agree when the solute is dilute, and only then. For an absorber
with m = 1.2, L / G = 1.8 and 99 % recovery:

| y<sub>in</sub> | Stages, mole fractions | Stages, mole ratios | Difference |
|---|---|---|---|
| 0.0001 | 8.70 | 8.70 | 0.02 % |
| 0.01 | 8.70 | 8.53 | 1.9 % |
| 0.05 | 8.70 | 7.92 | 8.9 % |
| 0.20 | 8.70 | 6.13 | 29 % |

Against stages solved with nothing taken as dilute (six stages, the same
column, 1 mole % in the feed gas), the mole-fraction basis leaves 3.3 % more
solute in the exit gas and the mole-ratio basis 0.2 % less. For a stripper
with a steep equilibrium line neither basis helps: see the warning above.

Each result lists the factor at the two ends of the tower, with the transfer
counted in the total flows, and warns when they differ by more than 5 %.

## Plain functions

The engine is built on plain functions of floats in
`processpi.equipment.absorption.kremser`. The "fraction" is
(y<sub>in</sub> - y<sub>out</sub>) / (y<sub>in</sub> - m x<sub>in</sub>) for an
absorber and (x<sub>in</sub> - x<sub>out</sub>) / (x<sub>in</sub> -
y<sub>in</sub> / m) for a stripper; the "factor" is A or S.

```python
from processpi.equipment.absorption import kremser

kremser.kremser_stages(1.4, 0.999)               # 16.81   stages for a fraction
kremser.kremser_fraction(1.4, 16.8)              # 0.99900 fraction in N stages
kremser.kremser_factor(0.75, 4)                  # 0.888   factor for a fraction in N stages
kremser.limiting_fraction(3.1 / 8.2)             # 0.378   infinite stages
kremser.transfer_units(1.4, 0.999)               # 19.80   N_OG or N_OL
kremser.minimum_liquid_to_gas(2.09, 0.9975)      # 2.085   (L/G)min
```

Also there: `absorption_factor`, `stripping_factor`,
`transfer_units_fraction`, `transfer_units_per_stage`,
`minimum_gas_to_liquid`, Edmister's `effective_absorption_factor` and
`effective_stripping_factor` for a tower along which the factor changes
(Eqs. 14-37 and 14-42), and `transfer_units_curved_equilibrium`.

### Heat of solution

The engine is isothermal. When the heat of solution warms the liquid, the
equilibrium line steepens toward the bottom of the tower and more transfer
units are needed. Perry's Example 6 is the absorber at the top of this page
with 349 kmol/h of water: the adiabatic balance gives K G / L = 0.799 at the
bottom against m G / L = 0.599 at the top, and Colburn's Eq. (14-46) then
gives 14.4 transfer units.

```python
kremser.transfer_units_curved_equilibrium(a_top=1 / 0.599, a_bottom=1 / 0.799, fraction=1 - 1 / 400)   # 14.39

iso = AbsorptionEngine().fit(m=2.09, gas=MolarFlowRate(100, "kmol/h"), liquid=MolarFlowRate(349, "kmol/h"),
                             y_in=0.02, y_out=0.02 / 400).run()
iso["transfer_units"]                                                                                  # 12.67
```

The isothermal engine gives 12.67 for the same column, 12 % fewer. The energy
balance that finds the bottom K value is not part of the package.

## Limits

- Dilute solute, one solute at a time. For several solutes run each with its
  own m; they share L / G.
- Isothermal, no chemical reaction, no solvent evaporation.
- Theoretical stages and transfer units only. There is no tray efficiency
  correlation, no height-of-transfer-unit correlation and no column diameter.
- The inputs are flows and mole fractions, not `MaterialStream` objects, and
  the column is not yet a flowsheet unit.
