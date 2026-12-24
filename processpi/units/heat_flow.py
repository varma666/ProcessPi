from .base import Variable

class HeatFlow(Variable):
    """
    Represents Heat Flow (total heat transfer rate).
    Default SI unit: W (Watts)

    The value is signed: the sign is the direction of the heat flow. A
    negative value is heat flowing the other way, for example heat removed
    where a positive value means heat added, or a surface colder than its
    surroundings in Q = h A (Ts - Tf).

    Example:
        Q = HeatFlow(5000, "W")
        Q.to("kW")  # -> 5.0 kW
    """

    _conversion = {
        "W": 1,
        "kW": 1000,
        "MW": 1e6,
        "BTU/h": 0.29307107,   # 1 BTU/h ≈ 0.29307107 W
        "cal/s": 4.184,        # 1 cal/s = 4.184 W
        "kcal/h": 1.163,       # 1 kcal/h ≈ 1.163 W
    }

    def __init__(self, value, units="W"):
        # The sign check that used to be here (`if value < 0`) also turned away
        # anything that cannot be compared with a number (a unit object, a
        # string). The comparison is kept for that effect only, so the values
        # accepted are the ones accepted before plus the negative ones.
        try:
            bool(value < 0)
        except TypeError:
            raise TypeError(f"Heat flow must be a number, got {type(value).__name__}") from None
        if units not in self._conversion:
            raise TypeError(f"{units} is not a valid unit for HeatFlow")

        base_value = value * self._conversion[units]
        super().__init__(base_value, "W")

        self.original_value = value
        self.original_unit = units

    def to(self, target_unit):
        if target_unit not in self._conversion:
            raise TypeError(f"{target_unit} is not a valid unit for HeatFlow")
        converted_value = self.value / self._conversion[target_unit]
        return HeatFlow(converted_value, target_unit)

    def __add__(self, other):
        if not isinstance(other, HeatFlow):
            raise TypeError("Addition only supported between HeatFlow instances")
        total = self.value + other.value
        return HeatFlow(total, "W")

    def __eq__(self, other):
        return isinstance(other, HeatFlow) and self.value == other.value

    def __repr__(self):
        return f"{self.original_value} {self.original_unit}"

    def __str__(self):
        return f"{round(self.original_value, 6)} {self.original_unit}"
