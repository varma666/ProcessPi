"""Ordering and hashing of the unit classes.

docs/user-guide/units/variable.md says that <, <=, >, >= are defined for two
objects of the same unit class and compare their base values, and that
__hash__ lets unit objects be used in sets and as dictionary keys.

Both only worked for Pressure, Diameter and Velocity:

- Variable.__lt__ and friends call to_base(), which the base class left as
  NotImplementedError and only those three classes overrode;
- the other classes define their own __eq__, and Python sets __hash__ to None
  on a class that defines __eq__ without __hash__.

So `Temperature(10, "C") < Temperature(20, "C")` raised NotImplementedError
and `hash(Length(1))` raised "unhashable type".
"""

import pytest

from processpi.units import (
    Area,
    Density,
    Diameter,
    Dimensionless,
    HeatFlow,
    HeatFlux,
    HeatOfVaporization,
    HeatTransferCoefficient,
    Length,
    Mass,
    MassFlowRate,
    MolarFlowRate,
    Power,
    Pressure,
    SpecificHeat,
    StringUnit,
    Temperature,
    ThermalConductivity,
    ThermalResistance,
    Velocity,
    Viscosity,
    Volume,
    VolumetricFlowRate,
)

NUMERIC_CLASSES = [
    Area,
    Density,
    Diameter,
    Dimensionless,
    HeatFlow,
    HeatFlux,
    HeatOfVaporization,
    HeatTransferCoefficient,
    Length,
    Mass,
    MassFlowRate,
    MolarFlowRate,
    Power,
    Pressure,
    SpecificHeat,
    Temperature,
    ThermalConductivity,
    ThermalResistance,
    Velocity,
    Viscosity,
    Volume,
    VolumetricFlowRate,
]


# ---------------------------------------------------------------------------
# Ordering
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("cls", NUMERIC_CLASSES, ids=lambda c: c.__name__)
def test_two_objects_of_one_class_are_ordered_by_base_value(cls):
    small, large = cls(1), cls(2)
    assert small < large
    assert small <= large
    assert large > small
    assert large >= small
    assert not large < small
    assert not small > large
    assert small <= cls(1)
    assert small >= cls(1)
    assert not small < cls(1)


@pytest.mark.parametrize(
    "smaller, larger",
    [
        # 50 cm = 0.5 m
        (Length(50, "cm"), Length(1, "m")),
        # 10 C = 283.15 K; 60 F = (60 - 32) * 5/9 = 15.56 C = 288.71 K
        (Temperature(10, "C"), Temperature(60, "F")),
        # 14 psi = 14 * 6894.76 = 96 527 Pa; 1 bar = 100 000 Pa
        (Pressure(14, "psi"), Pressure(1, "bar")),
        # 900 g/h = 0.00025 kg/s; 1 kg/h = 0.000278 kg/s
        (MassFlowRate(900, "g/h"), MassFlowRate(1, "kg/h")),
        # 4 kJ/kg.K = 4000 J/kg.K
        (SpecificHeat(4000 - 1, "J/kgK"), SpecificHeat(4, "kJ/kgK")),
        # 0.9 cP = 0.0009 Pa.s
        (Viscosity(0.9, "cP"), Viscosity(0.001, "Pa·s")),
        # 0.9 cSt = 9e-7 m2/s
        (Viscosity(0.9, "cSt"), Viscosity(1e-6, "m2/s")),
    ],
    ids=["length", "temperature", "pressure", "mass_flow", "specific_heat",
         "dynamic_viscosity", "kinematic_viscosity"],
)
def test_ordering_compares_base_values_across_units(smaller, larger):
    assert smaller < larger
    assert larger > smaller
    assert max(smaller, larger) is larger
    assert min(larger, smaller) is smaller


def test_sorted_works_on_a_list_of_temperatures():
    temps = [Temperature(100, "C"), Temperature(300, "K"), Temperature(32, "F")]
    # 32 F = 273.15 K, 300 K, 100 C = 373.15 K
    assert [t.value for t in sorted(temps)] == [273.15, 300.0, 373.15]


def test_dynamic_and_kinematic_viscosity_have_no_order():
    """Pa.s against m2/s is not a comparison; `+` already refuses the pair."""
    mu, nu = Viscosity(1, "cP"), Viscosity(1, "cSt")
    for compare in (lambda: mu < nu, lambda: mu <= nu, lambda: mu > nu, lambda: mu >= nu):
        with pytest.raises(ValueError, match="different types"):
            compare()


def test_ordering_stays_within_one_class():
    """Unchanged: a Length is not ordered against a Mass or a bare number."""
    with pytest.raises(TypeError):
        Length(1) < Mass(1)
    with pytest.raises(TypeError):
        Length(1) <= 0


# ---------------------------------------------------------------------------
# Hashing
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("cls", NUMERIC_CLASSES, ids=lambda c: c.__name__)
def test_equal_objects_hash_equal(cls):
    a, b = cls(1), cls(1)
    assert a == b
    assert hash(a) == hash(b)
    assert len({a, b, cls(2)}) == 2
    assert {a: "x"}[b] == "x"


def test_hash_follows_the_base_value_not_the_unit_given():
    # 100 cm * 0.01 = 1.0 m exactly; 1 kJ/kg.K = 1000 J/kg.K
    assert Length(100, "cm") == Length(1, "m")
    assert hash(Length(100, "cm")) == hash(Length(1, "m"))
    assert hash(SpecificHeat(1, "kJ/kgK")) == hash(SpecificHeat(1000, "J/kgK"))
    assert len({Temperature(0, "C"), Temperature(273.15, "K"), Temperature(32, "F")}) == 1


def test_equal_values_of_different_classes_stay_distinct_keys():
    table = {Length(1): "length", Mass(1): "mass", Dimensionless(1): "number"}
    assert table[Length(1)] == "length"
    assert table[Mass(1)] == "mass"
    assert table[Dimensionless(1)] == "number"


def test_viscosity_types_stay_distinct_keys():
    # Same base number, different quantity: __eq__ already tells them apart.
    mu, nu = Viscosity(1, "Pa·s"), Viscosity(1, "m2/s")
    assert mu != nu
    assert len({mu, nu}) == 2


def test_string_unit_is_hashable():
    assert hash(StringUnit("Laminar", "flow_type")) == hash(StringUnit("Laminar", "flow_type"))
    assert len({StringUnit("Laminar"), StringUnit("Laminar"), StringUnit("Turbulent")}) == 2


def test_a_new_unit_class_with_its_own_eq_is_hashable():
    """The repair is on Variable, so a unit class added later gets it too."""
    from processpi.units import Variable

    class Torque(Variable):
        def __init__(self, value, units="Nm"):
            super().__init__(value, "Nm")

        def __eq__(self, other):
            return isinstance(other, Torque) and self.value == other.value

    assert hash(Torque(5)) == hash(Torque(5))
    assert Torque(5) < Torque(6)


def test_a_class_that_sets_its_own_hash_keeps_it():
    """Diameter rounds its base value to 9 decimals before hashing; unchanged."""
    d = Diameter(0.1, "m")
    assert hash(d) == hash(("Diameter", round(d.to_base(), 9)))
