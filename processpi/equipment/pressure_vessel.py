"""
ProcessPI Pressure Vessel Module
--------------------------------

Preliminary pressure-vessel sizing module.

The module supports:
- Supplied ASME-style preliminary allowable-stress data in ksi / °F.
- Supplied IS 2825:1969 reference-scan data originally expressed in
  kgf/mm² / °C, converted once to ksi / °F and stored in the same dictionary.
- Material-specific temperature grids.
- Conservative selection of the first available temperature point at or above
  the design temperature.
- Cylindrical and spherical shell sizing.
- Preliminary 2:1 ellipsoidal, hemispherical and flat-head sizing.
- Volume and volume-check calculations, and the liquid volume at a level
  for horizontal, vertical and spherical vessels with their heads.
- Nozzle / manhole storage.
- Hydrotest pressure, UG-99(b) with the stress ratio for ASME.
- Maximum allowable working pressure (MAWP) of the thickness provided: the
  pressure the shell and the heads can each carry, and the lowest of them.
- Estimated external area and weight.
- CalculationBase compatibility.

IMPORTANT:
These data and equations are preliminary engineering aids. They are not a
replacement for the applicable ASME Section II, Part D / Section VIII or
other governing code requirements. The supplied historical IS 2825 values
must be independently verified against the governing edition and product
form before design/fabrication use.
"""

from __future__ import annotations

from dataclasses import dataclass
from math import acos, asin, cos, log, pi, radians, sin, sqrt, tan
from typing import Any, Dict, List, Optional

from processpi.calculations.base import CalculationBase
from processpi.units import Area, Diameter, Length, Pressure, Temperature, Volume


# ============================================================================
# UNIT CONVERSION CONSTANTS
# ============================================================================

# 1 kgf/mm² = 9.80665 MPa; 1 ksi = 6.894757293 MPa.
# Therefore 1 kgf/mm² = 1.4223343307 ksi.
# This correction is important: the earlier project draft used 14.223...
# which is 10x too high and materially understates required thickness.
KGF_MM2_TO_KSI = 1.4223343307

# The IS 2825 values supplied in the project are printed in kgf/mm².
# Keep the explicit conversion here so the database is auditable.


# ============================================================================
# UNIFIED MATERIAL ALLOWABLE-STRESS DATABASE
# ============================================================================
#
# ALL entries are stored in:
#
#     temperature -> °F
#     allowable stress -> ksi
#
# This is intentionally one dictionary, as requested.
#
# For the original ProcessPI/ASME preliminary entries, the supplied values
# are already ksi / °F.
#
# For the IS 2825 entries, the source table is kgf/mm² / °C and the values
# are converted to ksi / °F.
#
# Zero stress values are retained exactly where they were supplied.
# A zero value is treated as "no allowable stress available".
# ============================================================================

asme_material_stress_data: Dict[str, Dict[int, float]] = {

    # ------------------------------------------------------------------------
    # ASME / ProcessPI preliminary data originally supplied
    # ------------------------------------------------------------------------

    "SA515-55": {
        100: 13.7, 200: 13.7, 300: 13.7, 400: 13.7,
        500: 13.7, 600: 13.7, 700: 13.2, 800: 10.2,
    },

    "SA515-70": {
        100: 17.5, 200: 17.5, 300: 17.5, 400: 17.5,
        500: 17.5, 600: 17.5, 700: 16.6, 800: 12.0,
    },

    "SA516-55": {
        100: 13.7, 200: 13.7, 300: 13.7, 400: 13.7,
        500: 13.7, 600: 13.7, 700: 13.2, 800: 10.2,
    },

    "SA516-70": {
        100: 20.0, 200: 20.0, 300: 20.0, 400: 20.0,
        500: 20.0, 600: 19.4, 700: 18.1, 800: 12.0,
    },

    "SA256-A": {
        100: 11.2, 200: 11.2, 300: 11.2, 400: 11.2,
        500: 11.2, 600: 11.2, 700: 11.0, 800: 9.0,
    },

    
    "SA285-B": {
        100: 12.4, 200: 12.4, 300: 12.4, 400: 12.4,
        500: 12.4, 600: 12.4, 700: 12.1, 800: 9.6,
    },

    "SA285-C": {
        100: 13.7, 200: 13.7, 300: 13.7, 400: 13.7,
        500: 13.7, 600: 13.7, 700: 13.2, 800: 10.2,
    },

    "SA202-A": {
        100: 18.7, 200: 18.7, 300: 18.7, 400: 18.7,
        500: 18.7, 600: 18.7, 700: 17.7, 800: 12.6,
    },

    "SA202-B": {
        100: 21.2, 200: 21.2, 300: 21.2, 400: 21.2,
        500: 21.2, 600: 21.2, 700: 19.8, 800: 12.9,
    },

    "SA387-D": {
        100: 15.0, 200: 15.0, 300: 15.0, 400: 15.0,
        500: 15.0, 600: 15.0, 700: 15.0, 800: 15.0,
    },

    "SA240-304": {
        100: 20.0, 200: 20.0, 300: 18.9, 400: 18.3,
        500: 17.5, 600: 16.6, 700: 15.8, 800: 15.2,
    },

    "SA240-304L": {
        100: 16.7, 200: 16.7, 300: 16.7, 400: 15.8,
        500: 14.7, 600: 14.0, 700: 13.5, 800: 13.0,
    },

    "SA240-309S": {
        100: 20.0, 200: 20.0, 300: 20.0, 400: 20.0,
        500: 19.4, 600: 18.8, 700: 18.2, 800: 17.7,
    },

    "SA240-310": {
        100: 20.0, 200: 20.0, 300: 20.0, 400: 19.9,
        500: 19.3, 600: 18.5, 700: 17.9, 800: 17.4,
    },

    "SA240-316": {
        100: 20.0, 200: 20.0, 300: 20.0, 400: 19.3,
        500: 18.0, 600: 17.0, 700: 16.3, 800: 15.9,
    },

    "SA240-316L": {
        100: 16.7, 200: 16.7, 300: 16.7, 400: 15.7,
        500: 14.8, 600: 14.0, 700: 13.5, 800: 12.9,
    },

    "SA240-317L": {
        100: 20.0, 200: 20.0, 300: 19.6, 400: 18.9,
        500: 17.7, 600: 16.9, 700: 16.2, 800: 15.5,
    },

    "SA240-347": {
        100: 20.0, 200: 20.0, 300: 18.8, 400: 17.8,
        500: 17.2, 600: 16.9, 700: 16.8, 800: 16.8,
    },

    "B162": {
        100: 10.0, 200: 10.0, 300: 10.0, 400: 10.0,
        500: 10.0, 600: 10.0, 700: 0.0, 800: 0.0,
    },

    "201": {
        100: 8.0, 200: 7.7, 300: 7.5, 400: 7.5,
        500: 7.5, 600: 7.5, 700: 7.4, 800: 7.2,
    },

    "B127": {
        100: 18.7, 200: 16.4, 300: 15.2, 400: 14.7,
        500: 14.7, 600: 14.7, 700: 14.6, 800: 14.3,
    },

    "B168": {
        100: 22.9, 200: 22.9, 300: 22.9, 400: 22.9,
        500: 22.9, 600: 22.9, 700: 22.9, 800: 22.9,
    },

    "B443": {
        100: 34.3, 200: 34.3, 300: 34.3, 400: 33.6,
        500: 32.9, 600: 32.4, 700: 31.8, 800: 31.2,
    },

    "C-22 alloy": {
        100: 28.6, 200: 28.6, 300: 28.2, 400: 27.2,
        500: 26.5, 600: 26.0, 700: 25.6, 800: 25.3,
    },

    "B575": {
        100: 27.3, 200: 27.3, 300: 27.3, 400: 27.3,
        500: 26.5, 600: 26.0, 700: 25.6, 800: 25.3,
    },

    "B333": {
        100: 31.4, 200: 31.4, 300: 31.4, 400: 31.4,
        500: 31.4, 600: 31.2, 700: 30.9, 800: 30.6,
    },

    "B463": {
        100: 22.9, 200: 22.9, 300: 22.6, 400: 22.2,
        500: 22.1, 600: 22.1, 700: 21.9, 800: 21.8,
    },

    "B409": {
        100: 20.0, 200: 20.0, 300: 20.0, 400: 20.0,
        500: 20.0, 600: 20.0, 700: 20.0, 800: 20.0,
    },

    "B424": {
        100: 23.3, 200: 23.3, 300: 23.3, 400: 23.3,
        500: 23.3, 600: 23.3, 700: 23.2, 800: 23.0,
    },

    "B688": {
        100: 27.1, 200: 27.1, 300: 25.7, 400: 24.6,
        500: 23.8, 600: 23.3, 700: 22.9, 800: 22.6,
    },

    "A240 904": {
        100: 20.3, 200: 16.7, 300: 15.1, 400: 13.8,
        500: 12.7, 600: 11.9, 700: 11.4, 800: 0.0,
    },

    "G-30 Alloy": {
        100: 23.3, 200: 23.3, 300: 23.2, 400: 22.5,
        500: 21.9, 600: 21.3, 700: 20.5, 800: 19.7,
    },

    "Titanium Grade 2": {
        100: 14.3, 200: 12.4, 300: 10.3, 400: 8.8,
        500: 7.6, 600: 6.5, 700: 0.0, 800: 0.0,
    },

    "Zinccronium 702": {
        100: 15.7, 200: 13.7, 300: 11.2, 400: 9.1,
        500: 7.4, 600: 6.4, 700: 5.2, 800: 0.0,
    },

    # ------------------------------------------------------------------------
    # IS 2825:1969 TABLE A.1 / A.2 REFERENCE DATA SUPPLIED BY USER
    #
    # Source units: kgf/mm² at °C.
    # Stored units: ksi at °F.
    #
    # IMPORTANT: the conversion factor is 1.4223343307 ksi per kgf/mm².
    # ------------------------------------------------------------------------

    "IS 2002-1962 Grade I": {
        482: 9.5 * KGF_MM2_TO_KSI,
        572: 8.7 * KGF_MM2_TO_KSI,
        662: 7.8 * KGF_MM2_TO_KSI,
        707: 7.5 * KGF_MM2_TO_KSI,
        752: 7.2 * KGF_MM2_TO_KSI,
        797: 5.9 * KGF_MM2_TO_KSI,
        842: 4.3 * KGF_MM2_TO_KSI,
        887: 3.6 * KGF_MM2_TO_KSI,
    },

    "IS 2002-1962 Grade 2A": {
        482: 9.0 * KGF_MM2_TO_KSI,
        572: 9.0 * KGF_MM2_TO_KSI,
        662: 8.0 * KGF_MM2_TO_KSI,
        707: 7.7 * KGF_MM2_TO_KSI,
        752: 7.7 * KGF_MM2_TO_KSI,
        797: 5.9 * KGF_MM2_TO_KSI,
        842: 4.3 * KGF_MM2_TO_KSI,
        887: 3.6 * KGF_MM2_TO_KSI,
    },

    "IS 2002-1962 Grade 2B": {
        482: 12.1 * KGF_MM2_TO_KSI,
        572: 11.1 * KGF_MM2_TO_KSI,
        662: 10.0 * KGF_MM2_TO_KSI,
        707: 9.5 * KGF_MM2_TO_KSI,
        752: 8.3 * KGF_MM2_TO_KSI,
        797: 5.9 * KGF_MM2_TO_KSI,
        842: 4.3 * KGF_MM2_TO_KSI,
        887: 3.6 * KGF_MM2_TO_KSI,
    },

    "IS 2004-1962 Class 1": {
        482: 8.6 * KGF_MM2_TO_KSI,
        572: 7.9 * KGF_MM2_TO_KSI,
        662: 7.1 * KGF_MM2_TO_KSI,
        707: 6.8 * KGF_MM2_TO_KSI,
        752: 6.5 * KGF_MM2_TO_KSI,
        797: 5.9 * KGF_MM2_TO_KSI,
        842: 4.3 * KGF_MM2_TO_KSI,
        887: 3.6 * KGF_MM2_TO_KSI,
    },

    "IS 2004-1962 Class 2": {
        482: 10.2 * KGF_MM2_TO_KSI,
        572: 9.3 * KGF_MM2_TO_KSI,
        662: 8.5 * KGF_MM2_TO_KSI,
        707: 8.0 * KGF_MM2_TO_KSI,
        752: 7.7 * KGF_MM2_TO_KSI,
        797: 5.9 * KGF_MM2_TO_KSI,
        842: 4.3 * KGF_MM2_TO_KSI,
        887: 3.6 * KGF_MM2_TO_KSI,
    },

    "IS 2004-1962 Class 3": {
        482: 11.7 * KGF_MM2_TO_KSI,
        572: 10.7 * KGF_MM2_TO_KSI,
        662: 9.6 * KGF_MM2_TO_KSI,
        707: 9.1 * KGF_MM2_TO_KSI,
        752: 8.3 * KGF_MM2_TO_KSI,
        797: 5.9 * KGF_MM2_TO_KSI,
        842: 4.3 * KGF_MM2_TO_KSI,
        887: 3.6 * KGF_MM2_TO_KSI,
    },

    "IS 2004-1962 Class 4": {
        482: 14.7 * KGF_MM2_TO_KSI,
        572: 13.4 * KGF_MM2_TO_KSI,
        662: 12.2 * KGF_MM2_TO_KSI,
        707: 11.9 * KGF_MM2_TO_KSI,
        752: 11.5 * KGF_MM2_TO_KSI,
        797: 5.9 * KGF_MM2_TO_KSI,
        842: 4.3 * KGF_MM2_TO_KSI,
        887: 3.6 * KGF_MM2_TO_KSI,
    },

    "IS 1570-1961 04Cr19Ni9": {
        122: 16.00 * KGF_MM2_TO_KSI,
        212: 14.20 * KGF_MM2_TO_KSI,
        302: 12.40 * KGF_MM2_TO_KSI,
        392: 10.60 * KGF_MM2_TO_KSI,
        482: 9.97 * KGF_MM2_TO_KSI,
        572: 9.35 * KGF_MM2_TO_KSI,
        662: 8.70 * KGF_MM2_TO_KSI,
        752: 8.07 * KGF_MM2_TO_KSI,
    },
}


# ============================================================================
# MATERIAL DENSITIES
# ============================================================================

MATERIAL_DENSITIES: Dict[str, float] = {
    "SA515-55": 7850.0,
    "SA515-70": 7850.0,
    "SA516-55": 7850.0,
    "SA516-70": 7850.0,
    "SA256-A": 7850.0,
    "SA285-B": 7850.0,
    "SA285-C": 7850.0,
    "SA202-A": 7850.0,
    "SA202-B": 7850.0,
    "SA387-D": 7850.0,

    "SA240-304": 8000.0,
    "SA240-304L": 8000.0,
    "SA240-309S": 8000.0,
    "SA240-310": 8000.0,
    "SA240-316": 8000.0,
    "SA240-316L": 8000.0,
    "SA240-317L": 8000.0,
    "SA240-347": 8000.0,

    "B162": 8900.0,
    "201": 8000.0,
    "B127": 8850.0,
    "B168": 8900.0,
    "B443": 8440.0,
    "C-22 alloy": 8690.0,
    "B575": 8690.0,
    "B333": 8890.0,
    "B463": 8000.0,
    "B409": 8000.0,
    "B424": 8000.0,
    "B688": 8900.0,
    "A240 904": 8000.0,
    "G-30 Alloy": 8690.0,

    "Titanium Grade 2": 4510.0,
    "Zinccronium 702": 6500.0,

    "IS 2002-1962 Grade I": 7850.0,
    "IS 2002-1962 Grade 2A": 7850.0,
    "IS 2002-1962 Grade 2B": 7850.0,
    "IS 2004-1962 Class 1": 7850.0,
    "IS 2004-1962 Class 2": 7850.0,
    "IS 2004-1962 Class 3": 7850.0,
    "IS 2004-1962 Class 4": 7850.0,
    "IS 1570-1961 04Cr19Ni9": 8000.0,
}


# ============================================================================
# MATERIAL ALIASES
# ============================================================================

MATERIAL_ALIASES: Dict[str, str] = {
    "sa515-55": "SA515-55",
    "sa515-70": "SA515-70",
    "sa516": "SA516-70",
    "sa516-55": "SA516-55",
    "sa516-70": "SA516-70",
    "sa-516-70": "SA516-70",

    "sa256-a": "SA256-A",
    "sa285-b": "SA285-B",
    "sa285-c": "SA285-C",
    "sa202-a": "SA202-A",
    "sa202-b": "SA202-B",
    "sa387-d": "SA387-D",

    "carbon_steel": "SA516-70",
    "carbon steel": "SA516-70",
    "cs": "SA516-70",

    "sa240-304": "SA240-304",
    "304": "SA240-304",
    "304 stainless": "SA240-304",
    "ss304": "SA240-304",
    "stainless_304": "SA240-304",
    "stainless 304": "SA240-304",

    "sa240-304l": "SA240-304L",
    "304l": "SA240-304L",
    "304l stainless": "SA240-304L",
    "ss304l": "SA240-304L",

    "sa240-309s": "SA240-309S",
    "309s": "SA240-309S",

    "sa240-310": "SA240-310",
    "310": "SA240-310",

    "sa240-316": "SA240-316",
    "316": "SA240-316",
    "316 stainless": "SA240-316",
    "ss316": "SA240-316",
    "stainless_316": "SA240-316",
    "stainless 316": "SA240-316",

    "sa240-316l": "SA240-316L",
    "316l": "SA240-316L",
    "316l stainless": "SA240-316L",
    "ss316l": "SA240-316L",

    "sa240-317l": "SA240-317L",
    "317l": "SA240-317L",
    "sa240-347": "SA240-347",

    "b162": "B162",
    "201": "201",
    "b127": "B127",
    "b168": "B168",
    "b443": "B443",
    "c-22 alloy": "C-22 alloy",
    "c22 alloy": "C-22 alloy",
    "b575": "B575",
    "b333": "B333",
    "b463": "B463",
    "b409": "B409",
    "b424": "B424",
    "b688": "B688",

    "a240 904": "A240 904",
    "a240-904": "A240 904",
    "g-30 alloy": "G-30 Alloy",
    "g30 alloy": "G-30 Alloy",
    "titanium grade 2": "Titanium Grade 2",
    "zirconium 702": "Zinccronium 702",
    "zinccronium 702": "Zinccronium 702",

    # IS 2825 / historical material aliases
    "is 2002-1962 grade i": "IS 2002-1962 Grade I",
    "is2002 grade i": "IS 2002-1962 Grade I",
    "is 2002-1962 grade 2a": "IS 2002-1962 Grade 2A",
    "is2002 grade 2a": "IS 2002-1962 Grade 2A",
    "is 2002-1962 grade 2b": "IS 2002-1962 Grade 2B",
    "is2002 grade 2b": "IS 2002-1962 Grade 2B",

    "is 2004-1962 class 1": "IS 2004-1962 Class 1",
    "is 2004-1962 class 2": "IS 2004-1962 Class 2",
    "is 2004-1962 class 3": "IS 2004-1962 Class 3",
    "is 2004-1962 class 4": "IS 2004-1962 Class 4",

    "is 1570-1961 04cr19ni9": "IS 1570-1961 04Cr19Ni9",
    "is1570 04cr19ni9": "IS 1570-1961 04Cr19Ni9",
}


# ============================================================================
# DESIGN-STANDARD SELECTION
# ============================================================================

STANDARD_ALIASES: Dict[str, str] = {
    "asme": "ASME",
    "asme viii": "ASME",
    "asme viii-1": "ASME",
    "asme section viii": "ASME",
    "asme section viii division 1": "ASME",
    "is2825": "IS2825",
    "is 2825": "IS2825",
    "is 2825:1969": "IS2825",
}

SUPPORTED_STANDARDS = {
    "ASME": "ASME Section VIII Division 1",
    "IS2825": "IS 2825:1969",
}

# The unified stress dictionary above stores every temperature key in °F.
# IS 2825 source temperatures are converted from °C to °F once when the
# dictionary is built. The standard selector below determines which grid is
# applicable; it does not mix ASME and IS 2825 material families.
MATERIAL_STANDARD: Dict[str, str] = {
    key: ("IS2825" if key.startswith("IS ") else "ASME")
    for key in asme_material_stress_data
}


# ============================================================================
# TEMPERATURE CONSTANTS
# ============================================================================

ASME_STRESS_TEMPERATURES_F = (
    100, 200, 300, 400, 500, 600, 700, 800
)

ASME_TEMPERATURE_BANDS = ASME_STRESS_TEMPERATURES_F

MIN_SUPPORTED_TEMPERATURE_F = -20.0
MAX_SUPPORTED_TEMPERATURE_F = 800.0
TEMPERATURE_TOLERANCE_F = 1.0e-6


# ============================================================================
# GENERAL HELPERS
# ============================================================================

def _value(
    value: Any,
    name: str,
    unit: Optional[str] = None,
) -> float:
    """Extract a numeric magnitude from a ProcessPI unit or plain number."""

    converted = value

    if hasattr(converted, "to") and unit:
        converted = converted.to(unit)

    converted = getattr(
        converted,
        "original_value",
        getattr(converted, "value", converted),
    )

    try:
        return float(converted)
    except (TypeError, ValueError) as exc:
        raise TypeError(
            f"{name} must be numeric or a compatible ProcessPI unit value"
        ) from exc


# UG-32(g) applies to a conical head or section whose half apex angle does
# not exceed 30 degrees. Above that a toriconical transition or a special
# analysis is required.
MAX_CONE_HALF_ANGLE_DEG = 30.0


def _cone_half_angle_degrees(angle: Any) -> float:
    """Validate and return a conical-head half apex angle in degrees."""

    if angle is None:
        raise ValueError(
            "cone_half_angle must be provided, in degrees, for a conical "
            "head (ASME VIII-1 UG-32(g))."
        )

    alpha = _value(angle, "cone_half_angle")

    if not 0.0 < alpha <= MAX_CONE_HALF_ANGLE_DEG:
        raise ValueError(
            "cone_half_angle must be greater than zero and no more than "
            f"{MAX_CONE_HALF_ANGLE_DEG:g} degrees. UG-32(g) does not cover "
            "a larger half apex angle: use a toriconical transition or a "
            "special analysis."
        )

    return alpha


HYDROTEST_BASES = ("design_pressure", "mawp")


def _normalize_hydrotest_basis(basis: Any = "design_pressure") -> str:
    """Pressure the hydrotest factor multiplies: design pressure or MAWP."""

    text = str(
        "design_pressure" if basis is None else basis
    ).strip().lower().replace(" ", "_")

    if text not in HYDROTEST_BASES:
        raise ValueError(
            f"hydrotest_basis must be one of {list(HYDROTEST_BASES)}, "
            f"got {basis!r}."
        )

    return text


def _normalize_standard(std: Any = "ASME") -> str:
    """Normalize a pressure-vessel design standard name."""

    if std is None:
        std = "ASME"

    text = str(std).strip()
    if not text:
        raise ValueError(
            "Design standard must be specified as 'ASME' or 'IS2825'."
        )

    if text in SUPPORTED_STANDARDS:
        return text

    lowered = text.lower()
    if lowered in STANDARD_ALIASES:
        return STANDARD_ALIASES[lowered]

    raise ValueError(
        f"Unsupported pressure-vessel design standard {std!r}. "
        "Supported standards: ASME, IS2825."
    )


def normalize_standard(std: Any = "ASME") -> str:
    """Public design-standard normalization helper."""
    return _normalize_standard(std)


def _validate_standard_material(material_key: str, std: Any) -> str:
    """Validate that a material belongs to the selected design standard."""

    standard = _normalize_standard(std)
    material_standard = MATERIAL_STANDARD.get(material_key)

    if material_standard is None:
        raise ValueError(
            f"No design-standard mapping is available for material "
            f"'{material_key}'."
        )

    if material_standard != standard:
        expected = SUPPORTED_STANDARDS[material_standard]
        selected = SUPPORTED_STANDARDS[standard]
        raise ValueError(
            f"Material '{material_key}' belongs to {expected}, but std="
            f"'{standard}' selects {selected}. Select a material compatible "
            f"with the chosen design standard."
        )

    return standard


def _normalize_material_key(material: Any) -> str:
    """Resolve material names and aliases to the canonical dictionary key."""

    if material is None:
        raise ValueError("Material must be specified.")

    text = str(material).strip()

    if not text:
        raise ValueError("Material must not be empty.")

    if text in asme_material_stress_data:
        return text

    lowered = text.lower()

    if lowered in MATERIAL_ALIASES:
        return MATERIAL_ALIASES[lowered]

    for key in asme_material_stress_data:
        if key.lower() == lowered:
            return key

    raise ValueError(
        f"Unsupported pressure-vessel material: {material!r}. "
        f"Available materials: {', '.join(asme_material_stress_data.keys())}"
    )


def normalize_material(material: Any) -> str:
    """Public material normalization helper."""
    return _normalize_material_key(material)


def _temperature_to_f(temperature: Any) -> float:
    if not isinstance(temperature, Temperature):
        raise TypeError("Design temperature must be a Temperature object.")

    return round(
        _value(temperature, "temperature", "F"),
        6,
    )


def _material_temperature_bands(material_key: str) -> List[int]:
    return sorted(
        int(key)
        for key in asme_material_stress_data[material_key].keys()
    )


# ============================================================================
# TEMPERATURE-BAND SELECTION
# ============================================================================

def set_temperature_range(
    temperature: Any,
    material: Optional[Any] = None,
    std: Any = "ASME",
) -> Temperature:
    """
    Select the first applicable allowable-stress temperature point at or
    above the design temperature.

    ASME uses the supplied ProcessPI preliminary 100°F grid.
    IS2825 uses the actual material-specific temperature points represented
    in the unified dictionary. The selected standard is explicit when the
    class is used and may be supplied directly to this helper.
    """

    standard = _normalize_standard(std)
    temperature_f = _temperature_to_f(temperature)

    if material is None:
        if standard != "ASME":
            raise ValueError(
                "material must be provided when std='IS2825' is selected."
            )
        bands = list(ASME_STRESS_TEMPERATURES_F)
        minimum = MIN_SUPPORTED_TEMPERATURE_F
        maximum = MAX_SUPPORTED_TEMPERATURE_F
    else:
        material_key = _normalize_material_key(material)
        _validate_standard_material(material_key, standard)
        bands = _material_temperature_bands(material_key)
        if not bands:
            raise ValueError(
                f"No allowable-stress temperature data exists for material "
                f"'{material_key}'."
            )
        minimum = bands[0]
        maximum = bands[-1]
        # The first ASME column of ASME Section II, Part D, Table 1A is
        # "-20 to 100°F" (metric edition: "-30 to 40°C"): the 100°F value
        # holds down to -20°F. Taking 100°F as the floor made every ambient
        # or chilled vessel undesignable, including the 20°C default.
        if standard == "ASME" and minimum <= 100.0:
            minimum = MIN_SUPPORTED_TEMPERATURE_F

    if temperature_f < minimum - TEMPERATURE_TOLERANCE_F:
        raise ValueError(
            f"Design temperature is below the available allowable-stress "
            f"database. Minimum supported temperature is {minimum:g}°F."
            + (
                " Below -20°F the minimum design metal temperature rules "
                "(UCS-66, impact testing) apply, which are not evaluated."
                if standard == "ASME" else ""
            )
        )

    for band in bands:
        if temperature_f <= band + TEMPERATURE_TOLERANCE_F:
            return Temperature(band, "F")

    raise ValueError(
        "Design temperature exceeds the available allowable-stress "
        f"database. Maximum supported temperature is {maximum:g}°F."
    )


# ============================================================================
# ALLOWABLE STRESS
# ============================================================================

def get_allowable_stress(
    material: Any,
    temperature: Any = Temperature(20, "C"),
    std: Any = "ASME",
) -> Pressure:
    """
    Return allowable stress as a ProcessPI Pressure in psi.

    ``std`` explicitly selects the design standard. Numeric material values
    remain supported as an explicit allowable stress in ksi for backward
    compatibility; standard validation is not applicable to that form.
    """

    if isinstance(material, (int, float)):
        stress_ksi = float(material)
        if stress_ksi <= 0:
            raise ValueError("Allowable stress must be greater than zero.")
        return Pressure(stress_ksi * 1000.0, "psi")

    standard = _normalize_standard(std)
    material_key = _normalize_material_key(material)
    _validate_standard_material(material_key, standard)

    temperature_band = set_temperature_range(
        temperature,
        material_key,
        standard,
    )

    temperature_f = int(round(_value(temperature_band, "temperature band", "F")))
    stress_table = asme_material_stress_data[material_key]

    if temperature_f not in stress_table:
        raise ValueError(
            f"No allowable stress temperature band is available for "
            f"material '{material_key}' at {temperature_f}°F."
        )

    stress_ksi = float(stress_table[temperature_f])

    if stress_ksi <= 0.0:
        raise ValueError(
            f"No allowable stress is available for material "
            f"'{material_key}' at {temperature_f}°F."
        )

    return Pressure(stress_ksi * 1000.0, "psi")


# ============================================================================
# RESULTS
# ============================================================================

@dataclass
class PressureVesselResults:
    """Structured results returned by the pressure-vessel design workflow."""

    data: Dict[str, Any]

    def to_dict(self) -> Dict[str, Any]:
        return self.data.copy()

    @property
    def warnings(self) -> List[str]:
        return self.data["warnings"]

    def __getitem__(self, key: str) -> Any:
        return self.data[key]

    def summary(self) -> str:
        """A short text report of the design."""
        d = self.data

        def fmt(key: str, unit: str) -> str:
            value = d.get(key)
            if value is None:
                return "-"
            return f"{_value(value, key, unit):.4g} {unit}"

        lines = [
            "Pressure vessel design",
            "-" * 40,
            f"Standard            : {d.get('design_standard', d.get('std'))}",
            f"Vessel / head       : {d.get('vessel_type')} / {d.get('head_type')}",
            f"Material            : {d.get('material')}",
            f"Design pressure     : {fmt('design_pressure', 'bar')}",
            f"Design temperature  : {fmt('design_temperature', 'C')}",
            f"Allowable stress    : {fmt('allowable_stress', 'MPa')}",
            f"Shell thickness req : {fmt('shell_required_thickness', 'mm')}",
            f"Head thickness req  : {fmt('head_required_thickness', 'mm')}",
            f"Selected thickness  : {fmt('selected_thickness', 'mm')}",
        ]
        if d.get("provided_thickness") is not None:
            lines.append(
                f"Provided thickness  : {fmt('provided_thickness', 'mm')}"
                + (
                    f" (heads {fmt('provided_head_thickness', 'mm')})"
                    if d.get("provided_head_thickness") is not None
                    else ""
                )
            )
        if d.get("mawp") is not None:
            governing_plate = (
                "mawp_head_thickness"
                if d.get("mawp_limiting_component") == "head"
                else "mawp_thickness"
            )
            lines.append(
                f"MAWP hot, corroded  : {fmt('mawp', 'bar')}"
                f" ({d.get('mawp_limiting_component')} governs,"
                f" {fmt(governing_plate, 'mm')} plate)"
            )
        if d.get("mawp_new_cold") is not None:
            lines.append(
                f"MAWP new, cold      : {fmt('mawp_new_cold', 'bar')}"
                f" ({d.get('mawp_new_cold_limiting_component')} governs)"
            )
        lines += [
            f"Hydrotest pressure  : {fmt('hydrotest_pressure', 'bar')}"
            + (
                f" (stress ratio {d['hydrotest_stress_ratio']:.4g})"
                if d.get("hydrotest_stress_ratio") is not None
                else ""
            )
            + (
                ", on the MAWP"
                if d.get("hydrotest_basis") == "mawp"
                else ""
            ),
            f"Internal volume     : {fmt('internal_volume', 'm3')}",
        ]
        if d.get("liquid_volume") is not None:
            lines.append(
                f"Liquid volume       : {fmt('liquid_volume', 'm3')}"
                f" at a level of {fmt('liquid_level', 'm')}"
                f" ({100.0 * d['liquid_fill_fraction']:.4g}% full)"
            )
        lines += [
            f"Estimated weight    : {d.get('estimated_weight_kg', 0.0):.0f} kg",
        ]
        validity = d.get("ug27_validity")
        if validity is not None:
            lines.append(
                "UG-27(c)(1) validity: " + ("within limits" if validity["valid"] else "OUTSIDE limits")
            )
        warnings = d.get("warnings") or []
        if warnings:
            lines.append("Warnings:")
            lines.extend(f"  - {w}" for w in warnings)
        return "\n".join(lines)


# ============================================================================
# PRESSURE VESSEL
# ============================================================================

class PressureVessel(CalculationBase):
    """
    Preliminary pressure vessel with explicit design-standard selection.

    Use ``std="ASME"`` for the supplied ASME preliminary database or
    ``std="IS2825"`` for the supplied IS 2825:1969 reference data.

    Plain numeric dimensions use SI:
        diameter -> m
        length -> m
        pressure -> Pa
        density -> kg/m³

    ProcessPI Pressure, Temperature, Length, Diameter and Volume objects are
    also accepted.
    """

    STANDARD_THICKNESSES_MM = (
        3, 4, 5, 6, 8, 10, 12, 16, 20, 25, 32, 40, 50
    )

    _HEADS = {
        "flat",
        "ellipsoidal",
        "torispherical",
        "hemispherical",
        "conical",
    }

    _TYPES = {
        "horizontal",
        "vertical",
        "spherical",
    }

    def __init__(self, **kwargs: Any) -> None:
        super().__init__(**kwargs)

        self.nozzles: Dict[str, Dict[str, Any]] = {}
        self.manholes: Dict[str, Dict[str, Any]] = {}

    # ------------------------------------------------------------------------
    # INPUT VALIDATION
    # ------------------------------------------------------------------------

    def validate_inputs(self) -> None:
        inputs = self.inputs

        vessel_type = str(
            inputs.get(
                "vessel_type",
                inputs.get("orientation", "horizontal"),
            )
        ).strip().lower()

        if vessel_type not in self._TYPES:
            raise ValueError(
                f"vessel_type must be one of {sorted(self._TYPES)}"
            )

        pressure = inputs.get(
            "design_pressure",
            inputs.get("pressure"),
        )

        if pressure is None:
            raise ValueError("design_pressure must be provided.")

        if _value(pressure, "design_pressure", "Pa") <= 0.0:
            raise ValueError(
                "design_pressure must be greater than zero."
            )

        diameter = inputs.get(
            "diameter",
            inputs.get("inside_diameter"),
        )

        if diameter is None:
            raise ValueError("diameter must be provided.")

        if _value(diameter, "diameter", "m") <= 0.0:
            raise ValueError(
                "diameter must be greater than zero."
            )

        if vessel_type != "spherical":
            length = inputs.get(
                "length",
                inputs.get("tangent_to_tangent_length"),
            )

            if length is None:
                raise ValueError(
                    "length must be provided for cylindrical vessels."
                )

            if _value(length, "length", "m") <= 0.0:
                raise ValueError(
                    "length must be greater than zero for cylindrical vessels."
                )

        joint_efficiency = float(
            inputs.get("joint_efficiency", 1.0)
        )

        if not 0.0 < joint_efficiency <= 1.0:
            raise ValueError(
                "joint_efficiency must be greater than zero and no more "
                "than one."
            )

        corrosion_allowance = _value(
            inputs.get(
                "corrosion_allowance",
                Length(0, "mm"),
            ),
            "corrosion_allowance",
            "m",
        )

        if corrosion_allowance < 0.0:
            raise ValueError(
                "corrosion_allowance must be non-negative."
            )

        design_temperature = inputs.get(
            "design_temperature",
            Temperature(20, "C"),
        )

        if not isinstance(design_temperature, Temperature):
            raise TypeError(
                "design_temperature must be a Temperature object."
            )

        std = _normalize_standard(
            inputs.get("std", "ASME")
        )

        material = inputs.get(
            "material",
            "SA516-70",
        )

        material_key = _normalize_material_key(material)

        # Validate standard/material compatibility and the selected
        # temperature-specific allowable stress now.
        _validate_standard_material(
            material_key,
            std,
        )

        get_allowable_stress(
            material_key,
            design_temperature,
            std,
        )

        test_temperature = inputs.get(
            "test_temperature",
            Temperature(20, "C"),
        )

        if not isinstance(test_temperature, Temperature):
            raise TypeError(
                "test_temperature must be a Temperature object."
            )

        if std == "ASME":
            # UG-99(b) needs the stress value at the test temperature.
            get_allowable_stress(
                material_key,
                test_temperature,
                std,
            )

        head_type = str(
            inputs.get(
                "head_type",
                "2:1_ellipsoidal",
            )
        ).strip().lower()

        head_aliases = {
            "2:1_ellipsoidal": "ellipsoidal",
            "2:1 ellipsoidal": "ellipsoidal",
            "elliptical": "ellipsoidal",
            "hemisphere": "hemispherical",
            "flat_head": "flat",
        }

        normalized_head = head_aliases.get(
            head_type,
            head_type,
        )

        if normalized_head not in self._HEADS:
            raise ValueError(
                f"Unsupported head_type '{head_type}'. "
                f"Supported types: {sorted(self._HEADS)}"
            )

        if normalized_head == "conical":
            _cone_half_angle_degrees(
                inputs.get("cone_half_angle")
            )

        crown_radius = inputs.get("crown_radius")

        if crown_radius is not None and _value(
            crown_radius,
            "crown_radius",
            "m",
        ) <= 0.0:
            raise ValueError(
                "crown_radius must be greater than zero."
            )

        # Thickness actually provided, for the MAWP (optional).
        for key in ("provided_thickness", "provided_head_thickness"):
            provided = inputs.get(key)

            if provided is not None and _value(
                provided,
                key,
                "m",
            ) <= corrosion_allowance:
                raise ValueError(
                    f"{key} must be greater than the corrosion allowance."
                )

        hydrotest_basis = _normalize_hydrotest_basis(
            inputs.get("hydrotest_basis", "design_pressure")
        )

        if hydrotest_basis == "mawp" and std != "ASME":
            raise ValueError(
                "hydrotest_basis='mawp' is the UG-99(b) basis and needs "
                "std='ASME'. The IS 2825 test-pressure rule is not evaluated."
            )

        density = float(
            inputs.get(
                "material_density",
                MATERIAL_DENSITIES.get(
                    _normalize_material_key(material),
                    7850.0,
                ),
            )
        )

        if density <= 0.0:
            raise ValueError(
                "material_density must be greater than zero."
            )

        if inputs.get("liquid_level") is not None:
            # Range and datum of the liquid level, checked now.
            self.volume(
                inputs["liquid_level"],
                inputs.get("liquid_level_datum", "bottom"),
            )

    # ------------------------------------------------------------------------
    # PROPERTIES
    # ------------------------------------------------------------------------

    @property
    def vessel_type(self) -> str:
        return str(
            self.inputs.get(
                "vessel_type",
                self.inputs.get("orientation", "horizontal"),
            )
        ).strip().lower()

    @property
    def head_type(self) -> str:
        return str(
            self.inputs.get(
                "head_type",
                "2:1_ellipsoidal",
            )
        ).strip().lower()

    @property
    def material(self) -> str:
        return _normalize_material_key(
            self.inputs.get(
                "material",
                "SA516-70",
            )
        )

    @property
    def std(self) -> str:
        """Normalized design standard selected for this vessel."""
        return _normalize_standard(
            self.inputs.get("std", "ASME")
        )

    @property
    def design_temperature(self) -> Temperature:
        return self.inputs.get(
            "design_temperature",
            Temperature(20, "C"),
        )

    @property
    def test_temperature(self) -> Temperature:
        """Metal temperature during the hydrostatic test (default 20 C)."""
        return self.inputs.get(
            "test_temperature",
            Temperature(20, "C"),
        )

    # ------------------------------------------------------------------------
    # ATTACHMENTS
    # ------------------------------------------------------------------------

    def add_nozzle(
        self,
        name: str,
        diameter: Any,
        **details: Any,
    ) -> None:
        if not name:
            raise ValueError(
                "Nozzle name must not be empty."
            )

        diameter_m = _value(
            diameter,
            "nozzle diameter",
            "m",
        )

        if diameter_m <= 0.0:
            raise ValueError(
                "nozzle diameter must be greater than zero."
            )

        self.nozzles[str(name)] = {
            "diameter": Diameter(
                diameter_m,
                "m",
            ),
            **details,
        }

    def add_manhole(
        self,
        name: str,
        diameter: Any,
        **details: Any,
    ) -> None:
        if not name:
            raise ValueError(
                "Manhole name must not be empty."
            )

        diameter_m = _value(
            diameter,
            "manhole diameter",
            "m",
        )

        if diameter_m <= 0.0:
            raise ValueError(
                "manhole diameter must be greater than zero."
            )

        self.manholes[str(name)] = {
            "diameter": Diameter(
                diameter_m,
                "m",
            ),
            **details,
        }

    # ------------------------------------------------------------------------
    # ALLOWABLE STRESS
    # ------------------------------------------------------------------------

    def allowable_stress(self) -> Pressure:
        return get_allowable_stress(
            self.material,
            self.design_temperature,
            self.std,
        )

    def hydrotest_stress_ratio(self) -> Dict[str, Any]:
        """
        Stress ratio of the UG-99(b) standard hydrostatic test.

        UG-99(b): test pressure = 1.3 x MAWP x LSR, where the stress ratio
        of a material is its allowable stress S at the test temperature over
        S at the design temperature, and LSR is the lowest ratio of the
        pressure-boundary materials. A vessel here has one material, so LSR
        is that material's ratio. A ratio below one is not used (46 CFR
        54.10-10(b), which restates UG-99(b)).

        Only applied for ``std="ASME"``; for IS 2825 the ratio is reported
        as None and the test pressure stays 1.3 x design pressure.
        """

        if self.std != "ASME":
            return {
                "ratio": None,
                "allowable_stress_test": None,
                "allowable_stress_design": self.allowable_stress(),
                "test_temperature": self.test_temperature,
            }

        stress_design = self.allowable_stress()
        stress_test = get_allowable_stress(
            self.material,
            self.test_temperature,
            self.std,
        )

        ratio = max(
            1.0,
            _value(stress_test, "allowable stress", "psi")
            / _value(stress_design, "allowable stress", "psi"),
        )

        return {
            "ratio": ratio,
            "allowable_stress_test": stress_test,
            "allowable_stress_design": stress_design,
            "test_temperature": self.test_temperature,
        }

    # ------------------------------------------------------------------------
    # SHELL THICKNESS
    # ------------------------------------------------------------------------

    def shell_thickness(self) -> Length:
        """
        Preliminary cylindrical-shell internal-pressure thickness.

        UG-27(c)(1) form:

            t = P R / (S E - 0.6 P)

        Corrosion allowance is added after pressure thickness.
        """

        pressure = _value(
            self.inputs.get(
                "design_pressure",
                self.inputs.get("pressure"),
            ),
            "design_pressure",
            "Pa",
        )

        diameter = _value(
            self.inputs.get(
                "diameter",
                self.inputs.get("inside_diameter"),
            ),
            "diameter",
            "m",
        )

        allowable_stress_psi = _value(
            self.allowable_stress(),
            "allowable stress",
            "psi",
        )

        allowable_stress_pa = (
            allowable_stress_psi
            * 6894.757293168
        )

        joint_efficiency = float(
            self.inputs.get(
                "joint_efficiency",
                1.0,
            )
        )

        corrosion_allowance = _value(
            self.inputs.get(
                "corrosion_allowance",
                Length(0, "mm"),
            ),
            "corrosion_allowance",
            "m",
        )

        radius = diameter / 2.0

        denominator = (
            allowable_stress_pa
            * joint_efficiency
            - 0.6 * pressure
        )

        if denominator <= 0.0:
            raise ValueError(
                "Shell thickness equation has a non-positive denominator. "
                "Check pressure, allowable stress, and joint efficiency."
            )

        pressure_thickness = (
            pressure
            * radius
            / denominator
        )

        return Length(
            pressure_thickness
            + corrosion_allowance,
            "m",
        )

    def spherical_shell_thickness(self) -> Length:
        """
        Preliminary spherical-shell internal-pressure thickness.

        UG-27(d) form:

            t = P R / (2 S E - 0.2 P)

        A spherical vessel has no heads, so this governs the whole shell
        and does not depend on head_type.

        Corrosion allowance is added after pressure thickness.
        """

        pressure = _value(
            self.inputs.get(
                "design_pressure",
                self.inputs.get("pressure"),
            ),
            "design_pressure",
            "Pa",
        )

        diameter = _value(
            self.inputs.get(
                "diameter",
                self.inputs.get("inside_diameter"),
            ),
            "diameter",
            "m",
        )

        allowable_stress_psi = _value(
            self.allowable_stress(),
            "allowable stress",
            "psi",
        )

        allowable_stress_pa = (
            allowable_stress_psi
            * 6894.757293168
        )

        joint_efficiency = float(
            self.inputs.get(
                "joint_efficiency",
                1.0,
            )
        )

        corrosion_allowance = _value(
            self.inputs.get(
                "corrosion_allowance",
                Length(0, "mm"),
            ),
            "corrosion_allowance",
            "m",
        )

        radius = diameter / 2.0

        denominator = (
            2.0
            * allowable_stress_pa
            * joint_efficiency
            - 0.2 * pressure
        )

        if denominator <= 0.0:
            raise ValueError(
                "Spherical-shell thickness equation has a non-positive "
                "denominator. Check pressure, allowable stress, and joint "
                "efficiency."
            )

        pressure_thickness = (
            pressure
            * radius
            / denominator
        )

        return Length(
            pressure_thickness
            + corrosion_allowance,
            "m",
        )

    # ------------------------------------------------------------------------
    # HEAD THICKNESS
    # ------------------------------------------------------------------------

    def head_thickness(self) -> Length:
        """
        Preliminary pressure thickness for vessel heads.

        2:1 ellipsoidal:
            t = P D / (2 S E - 0.2 P)

        Hemispherical:
            t = P R / (2 S E - 0.2 P)

        Torispherical, UG-32(e) standard flanged-and-dished head with a
        knuckle radius r = 0.06 L:
            t = 0.885 P L / (S E - 0.1 P)

        Conical, UG-32(g), with alpha the half apex angle:
            t = P D / (2 cos(alpha) (S E - 0.6 P))

        Flat:
            preliminary screening expression only.
        """

        pressure = _value(
            self.inputs.get(
                "design_pressure",
                self.inputs.get("pressure"),
            ),
            "design_pressure",
            "Pa",
        )

        diameter = _value(
            self.inputs.get(
                "diameter",
                self.inputs.get("inside_diameter"),
            ),
            "diameter",
            "m",
        )

        allowable_stress_psi = _value(
            self.allowable_stress(),
            "allowable stress",
            "psi",
        )

        allowable_stress_pa = (
            allowable_stress_psi
            * 6894.757293168
        )

        joint_efficiency = float(
            self.inputs.get(
                "joint_efficiency",
                1.0,
            )
        )

        corrosion_allowance = _value(
            self.inputs.get(
                "corrosion_allowance",
                Length(0, "mm"),
            ),
            "corrosion_allowance",
            "m",
        )

        head = self.head_type

        normalized = {
            "2:1_ellipsoidal": "ellipsoidal",
            "2:1 ellipsoidal": "ellipsoidal",
            "elliptical": "ellipsoidal",
            "hemisphere": "hemispherical",
            "flat_head": "flat",
        }.get(
            head,
            head,
        )

        radius = diameter / 2.0

        if normalized == "ellipsoidal":

            denominator = (
                2.0
                * allowable_stress_pa
                * joint_efficiency
                - 0.2 * pressure
            )

            if denominator <= 0.0:
                raise ValueError(
                    "Ellipsoidal-head thickness equation has a "
                    "non-positive denominator."
                )

            pressure_thickness = (
                pressure
                * diameter
                / denominator
            )

        elif normalized == "hemispherical":

            denominator = (
                2.0
                * allowable_stress_pa
                * joint_efficiency
                - 0.2 * pressure
            )

            if denominator <= 0.0:
                raise ValueError(
                    "Hemispherical-head thickness equation has a "
                    "non-positive denominator."
                )

            pressure_thickness = (
                pressure
                * radius
                / denominator
            )

        elif normalized == "flat":

            denominator = (
                allowable_stress_pa
                * joint_efficiency
            )

            if denominator <= 0.0:
                raise ValueError(
                    "Flat-head thickness calculation has a "
                    "non-positive denominator."
                )

            pressure_thickness = (
                0.55
                * diameter
                * sqrt(
                    pressure
                    / denominator
                )
            )

        elif normalized == "torispherical":

            # UG-32(e) standard ASME flanged-and-dished head, with a crown
            # radius L and a knuckle radius r = 0.06 L:
            #
            #     t = 0.885 P L / (S E - 0.1 P)
            #
            # The crown radius defaults to the inside diameter, which is the
            # geometry the preliminary equation already assumed.
            crown_radius = _value(
                self.inputs.get(
                    "crown_radius",
                    Length(diameter, "m"),
                ),
                "crown_radius",
                "m",
            )

            denominator = (
                allowable_stress_pa
                * joint_efficiency
                - 0.1 * pressure
            )

            if denominator <= 0.0:
                raise ValueError(
                    "Torispherical-head thickness equation has a "
                    "non-positive denominator."
                )

            pressure_thickness = (
                0.885
                * pressure
                * crown_radius
                / denominator
            )

        elif normalized == "conical":

            # UG-32(g), with alpha the half apex angle of the cone:
            #
            #     t = P D / (2 cos(alpha) (S E - 0.6 P))
            cone_half_angle = _cone_half_angle_degrees(
                self.inputs.get("cone_half_angle")
            )

            denominator = (
                2.0
                * cos(radians(cone_half_angle))
                * (
                    allowable_stress_pa
                    * joint_efficiency
                    - 0.6 * pressure
                )
            )

            if denominator <= 0.0:
                raise ValueError(
                    "Conical-head thickness equation has a "
                    "non-positive denominator."
                )

            pressure_thickness = (
                pressure
                * diameter
                / denominator
            )

        else:
            raise ValueError(
                f"Unsupported head type '{self.head_type}'."
            )

        return Length(
            pressure_thickness
            + corrosion_allowance,
            "m",
        )

    # ------------------------------------------------------------------------
    # MAXIMUM ALLOWABLE WORKING PRESSURE
    # ------------------------------------------------------------------------

    def _normalized_head_type(self) -> str:
        head = self.head_type

        return {
            "2:1_ellipsoidal": "ellipsoidal",
            "2:1 ellipsoidal": "ellipsoidal",
            "elliptical": "ellipsoidal",
            "hemisphere": "hemispherical",
            "flat_head": "flat",
        }.get(
            head,
            head,
        )

    def _shell_pressure_capacity(
        self,
        thickness_m: float,
        stress_pa: float,
    ) -> float:
        """
        Pressure (Pa) the shell carries with a pressure thickness t: the
        thickness formula of `shell_thickness` (cylinder) or
        `spherical_shell_thickness` (sphere) solved for P.

        Cylinder:
            t = P R / (S E - 0.6 P)
            t S E - 0.6 P t = P R
            P = S E t / (R + 0.6 t)

        Sphere:
            t = P R / (2 S E - 0.2 P)
            2 S E t - 0.2 P t = P R
            P = 2 S E t / (R + 0.2 t)

        R is the inside radius the thickness formulas use.
        """

        radius = _value(
            self.inputs.get(
                "diameter",
                self.inputs.get("inside_diameter"),
            ),
            "diameter",
            "m",
        ) / 2.0

        stress_efficiency = stress_pa * float(
            self.inputs.get(
                "joint_efficiency",
                1.0,
            )
        )

        if self.vessel_type == "spherical":
            return (
                2.0
                * stress_efficiency
                * thickness_m
                / (radius + 0.2 * thickness_m)
            )

        return (
            stress_efficiency
            * thickness_m
            / (radius + 0.6 * thickness_m)
        )

    def _head_pressure_capacity(
        self,
        thickness_m: float,
        stress_pa: float,
    ) -> float:
        """
        Pressure (Pa) a head carries with a pressure thickness t: each
        branch of `head_thickness` solved for P.

        2:1 ellipsoidal:
            t = P D / (2 S E - 0.2 P)      ->  P = 2 S E t / (D + 0.2 t)

        Hemispherical:
            t = P R / (2 S E - 0.2 P)      ->  P = 2 S E t / (R + 0.2 t)

        Torispherical (crown radius L, knuckle radius 0.06 L):
            t = 0.885 P L / (S E - 0.1 P)
            t S E - 0.1 P t = 0.885 P L    ->  P = S E t / (0.885 L + 0.1 t)

        Conical (half apex angle a):
            t = P D / (2 cos(a) (S E - 0.6 P))
            2 t cos(a) S E - 1.2 t cos(a) P = P D
                                           ->  P = 2 S E t cos(a)
                                                   / (D + 1.2 t cos(a))

        Flat (the screening expression of `head_thickness`):
            t = 0.55 D sqrt(P / (S E))     ->  P = S E (t / (0.55 D))^2

        D, R and L are the inside dimensions the thickness formulas use.
        """

        diameter = _value(
            self.inputs.get(
                "diameter",
                self.inputs.get("inside_diameter"),
            ),
            "diameter",
            "m",
        )

        stress_efficiency = stress_pa * float(
            self.inputs.get(
                "joint_efficiency",
                1.0,
            )
        )

        normalized = self._normalized_head_type()

        if normalized == "ellipsoidal":
            return (
                2.0
                * stress_efficiency
                * thickness_m
                / (diameter + 0.2 * thickness_m)
            )

        if normalized == "hemispherical":
            return (
                2.0
                * stress_efficiency
                * thickness_m
                / (diameter / 2.0 + 0.2 * thickness_m)
            )

        if normalized == "flat":
            return (
                stress_efficiency
                * (thickness_m / (0.55 * diameter)) ** 2
            )

        if normalized == "torispherical":
            crown_radius = _value(
                self.inputs.get(
                    "crown_radius",
                    Length(diameter, "m"),
                ),
                "crown_radius",
                "m",
            )

            return (
                stress_efficiency
                * thickness_m
                / (0.885 * crown_radius + 0.1 * thickness_m)
            )

        if normalized == "conical":
            cos_alpha = cos(
                radians(
                    _cone_half_angle_degrees(
                        self.inputs.get("cone_half_angle")
                    )
                )
            )

            return (
                2.0
                * stress_efficiency
                * thickness_m
                * cos_alpha
                / (diameter + 1.2 * thickness_m * cos_alpha)
            )

        raise ValueError(
            f"Unsupported head type '{self.head_type}'."
        )

    def _selected_standard_thickness(self) -> Length:
        """The standard thickness `design()` selects for shell and heads."""

        if self.vessel_type == "spherical":
            shell_required = self.spherical_shell_thickness()
            head_required = shell_required
        else:
            shell_required = self.shell_thickness()
            head_required = self.head_thickness()

        return self.select_standard_thickness(
            Length(
                max(
                    _value(
                        shell_required,
                        "shell required thickness",
                        "mm",
                    ),
                    _value(
                        head_required,
                        "head required thickness",
                        "mm",
                    ),
                ),
                "mm",
            )
        )

    def _mawp_condition(
        self,
        stress: Pressure,
        temperature: Temperature,
        shell_thickness_m: float,
        head_thickness_m: Optional[float],
    ) -> Dict[str, Any]:
        """Component pressures and their minimum for one condition."""

        stress_pa = (
            _value(
                stress,
                "allowable stress",
                "psi",
            )
            * 6894.757293168
        )

        components = {
            "shell": self._shell_pressure_capacity(
                shell_thickness_m,
                stress_pa,
            ),
        }

        if head_thickness_m is not None:
            components["head"] = self._head_pressure_capacity(
                head_thickness_m,
                stress_pa,
            )

        limiting = min(
            components,
            key=components.get,
        )

        # The cylinder formula holds while t <= R/2, which is the same
        # limit as P <= 0.385 S E (see `ug27_cylinder_validity`).
        within_ug27_range = None

        if self.vessel_type != "spherical" and self.std == "ASME":
            radius = _value(
                self.inputs.get(
                    "diameter",
                    self.inputs.get("inside_diameter"),
                ),
                "diameter",
                "m",
            ) / 2.0

            within_ug27_range = shell_thickness_m <= radius / 2.0

        return {
            "temperature": temperature,
            "allowable_stress": stress,
            "shell_pressure_thickness": Length(
                shell_thickness_m * 1000.0,
                "mm",
            ),
            "head_pressure_thickness": (
                Length(
                    head_thickness_m * 1000.0,
                    "mm",
                )
                if head_thickness_m is not None
                else None
            ),
            "shell": Pressure(
                components["shell"],
                "Pa",
            ),
            "head": (
                Pressure(
                    components["head"],
                    "Pa",
                )
                if "head" in components
                else None
            ),
            "mawp": Pressure(
                components[limiting],
                "Pa",
            ),
            "limiting_component": limiting,
            "shell_within_ug27_range": within_ug27_range,
        }

    def mawp(
        self,
        thickness: Any = None,
        head_thickness: Any = None,
    ) -> Dict[str, Any]:
        """
        Maximum allowable working pressure (MAWP) of the thickness provided.

        The MAWP of a vessel is the maximum pressure permissible at its top
        at the designated temperature. It is the least of the values found
        for its parts, and the pressure of a part is found by the design
        formulas with the corrosion allowance left out of the metal
        thickness (46 CFR 54.10-5(a) and (b), which reproduces UG-98).

        ``thickness`` is the nominal (new) thickness of the shell, corrosion
        allowance included. It defaults to the ``provided_thickness`` input
        and, without one, to the standard thickness `design()` selects.
        ``head_thickness`` is the nominal thickness of the heads and
        defaults to the ``provided_head_thickness`` input, then to the
        shell thickness. Plain numbers are metres.

        The pressure of each part is the thickness formula this module
        already uses for it, solved for P (the algebra is in
        `_shell_pressure_capacity` and `_head_pressure_capacity`). So the
        thickness required at P = MAWP is the thickness provided, with the
        same joint efficiency, inside dimensions and corrosion allowance.

        Two conditions are reported:

        - ``hot_corroded``: allowable stress at the design temperature,
          corrosion allowance removed from the thickness. This is the MAWP.
        - ``new_cold``: allowable stress at ``test_temperature`` (default
          20 C), full nominal thickness. 46 CFR 54.10-5(c): an MAWP may be
          found for more than one temperature, each with its own stress
          value. It keeps the corrosion allowance in the thickness, so it
          is the pressure the new vessel can carry cold, not the MAWP for
          service. ``None`` for IS 2825 materials, whose tables have no
          ambient value.

        Not included: the static head of the contents (the module has no
        liquid density or elevation, so the parts are not adjusted to the
        top of the vessel), loadings other than pressure, nozzles and
        flanges, and external pressure.
        """

        corrosion_allowance = _value(
            self.inputs.get(
                "corrosion_allowance",
                Length(0, "mm"),
            ),
            "corrosion_allowance",
            "m",
        )

        if thickness is None:
            thickness = self.inputs.get("provided_thickness")

        if thickness is None:
            thickness = self._selected_standard_thickness()
            basis = "selected standard thickness"
        else:
            basis = "provided thickness"

        shell_nominal = _value(
            thickness,
            "thickness",
            "m",
        )

        if self.vessel_type == "spherical":
            # A sphere has no heads: the shell is the only part.
            head_nominal = None
        else:
            if head_thickness is None:
                head_thickness = self.inputs.get("provided_head_thickness")

            head_nominal = (
                shell_nominal
                if head_thickness is None
                else _value(
                    head_thickness,
                    "head_thickness",
                    "m",
                )
            )

        for label, nominal in (
            ("thickness", shell_nominal),
            ("head_thickness", head_nominal),
        ):
            if nominal is not None and nominal <= corrosion_allowance:
                raise ValueError(
                    f"{label} must be greater than the corrosion allowance."
                )

        hot_corroded = self._mawp_condition(
            self.allowable_stress(),
            self.design_temperature,
            shell_nominal - corrosion_allowance,
            (
                head_nominal - corrosion_allowance
                if head_nominal is not None
                else None
            ),
        )

        if self.std == "ASME":
            new_cold = self._mawp_condition(
                get_allowable_stress(
                    self.material,
                    self.test_temperature,
                    self.std,
                ),
                self.test_temperature,
                shell_nominal,
                head_nominal,
            )
        else:
            new_cold = None

        return {
            "thickness": Length(
                shell_nominal * 1000.0,
                "mm",
            ),
            "head_thickness": (
                Length(
                    head_nominal * 1000.0,
                    "mm",
                )
                if head_nominal is not None
                else None
            ),
            "thickness_basis": basis,
            "corrosion_allowance": Length(
                corrosion_allowance,
                "m",
            ),
            "hot_corroded": hot_corroded,
            "new_cold": new_cold,
        }

    # ------------------------------------------------------------------------
    # VOLUME
    # ------------------------------------------------------------------------

    def _torispherical_geometry(
        self,
        radius_m: float,
    ) -> Dict[str, float]:
        """
        Inside shape of a torispherical head, as `head_thickness` and
        `_head_surface_area` take it: crown radius L (the ``crown_radius``
        input, the inside diameter by default) and knuckle radius
        r = 0.06 L.

        The centre of the crown is on the vessel axis. The centre of the
        knuckle is on the tangent line, (R - r) from the axis. The two
        arcs touch, so their centres are (L - r) apart, and the line
        through both centres makes an angle b with the axis:

            sin(b) = (R - r) / (L - r)

        b is the half angle of the crown cap. The knuckle turns through
        pi/2 - b, from the tangent line to the cap.

        The head exists for R <= L (at L = R it is a hemisphere) and
        r <= R; outside that a ValueError is raised.
        """
        crown = self.inputs.get("crown_radius")
        crown_m = (
            _value(crown, "crown_radius", "m")
            if crown is not None
            else 2.0 * radius_m
        )
        knuckle_m = 0.06 * crown_m

        if crown_m < radius_m or knuckle_m > radius_m:
            raise ValueError(
                "crown_radius must be between the inside radius of the "
                "vessel and the inside radius divided by 0.06 for a "
                "torispherical head with a knuckle radius of 0.06 times "
                "the crown radius."
            )

        return {
            "crown_radius": crown_m,
            "knuckle_radius": knuckle_m,
            "beta": asin(
                min(1.0, (radius_m - knuckle_m) / (crown_m - knuckle_m))
            ),
        }

    @staticmethod
    def _knuckle_volume(
        radius_m: float,
        knuckle_m: float,
        distance_m: float,
    ) -> float:
        """
        Volume inside the knuckle of a torispherical head between the
        tangent line and a parallel plane a distance ``w`` into the head.

        The knuckle is an arc of radius r whose centre sits on the tangent
        line, (R - r) from the vessel axis. A distance w from the tangent
        line the inside radius is (R - r) + sqrt(r^2 - w^2), so

            V(w) = pi Int_0^w [(R - r) + sqrt(r^2 - x^2)]^2 dx
                 = pi { [(R - r)^2 + r^2] w - w^3 / 3
                        + (R - r) [w sqrt(r^2 - w^2) + r^2 asin(w / r)] }

        using Int sqrt(r^2 - x^2) dx
        = [x sqrt(r^2 - x^2) + r^2 asin(x / r)] / 2.
        """
        offset = radius_m - knuckle_m
        w = distance_m

        return pi * (
            (offset ** 2 + knuckle_m ** 2) * w
            - w ** 3 / 3.0
            + offset * (
                w * sqrt(max(0.0, knuckle_m ** 2 - w ** 2))
                + knuckle_m ** 2 * asin(min(1.0, w / knuckle_m))
            )
        )

    def _head_volume(
        self,
        radius_m: float,
        head_type: str,
    ) -> float:
        """
        Volume of BOTH heads on the inside radius R.

        Each head has the shape that `head_thickness` and
        `_head_surface_area` assume. No straight flange is counted: the
        vessel length is the straight length between the tangent lines.

        Per head:

        - flat: 0
        - hemispherical: 2 pi R^3 / 3
        - 2:1 ellipsoidal (depth R / 2): pi R^3 / 3
        - conical (half apex angle a, the ``cone_half_angle`` input): a
          cone of base radius R and height R / tan(a),

              V = pi R^2 (R / tan a) / 3 = pi R^3 / (3 tan a)

        - torispherical (crown radius L, knuckle radius r = 0.06 L and
          cap half angle b from `_torispherical_geometry`): the crown is
          a cap of a sphere of radius L, h = L (1 - cos b) high. A plane
          u above the apex cuts the sphere at radius^2 = 2 L u - u^2, so

              V_cap = pi Int_0^h (2 L u - u^2) du = pi h^2 (3 L - h) / 3

          The knuckle runs from the tangent line to the cap, r cos(b)
          deep, and its volume is `_knuckle_volume` at w = r cos(b).
          For L = D this gives 0.080999 D^3 per head and a head
          0.169338 D deep.

        The conical and torispherical heads used fixed factors before:
        pi R^3 / 6 and pi R^3 / 4 per head. The first is a cone as deep
        as a 2:1 ellipsoidal head (R / 2), a half apex angle of 63.4
        degrees, whatever ``cone_half_angle`` was; `head_thickness`
        accepts 30 degrees at most. The second is 0.0982 D^3, 21% above
        the L = D, r = 0.06 L head.
        """
        normalized = {
            "2:1_ellipsoidal": "ellipsoidal",
            "2:1 ellipsoidal": "ellipsoidal",
            "elliptical": "ellipsoidal",
            "hemisphere": "hemispherical",
            "flat_head": "flat",
        }.get(
            str(head_type).strip().lower(),
            str(head_type).strip().lower(),
        )

        if normalized == "conical":
            alpha = radians(
                _cone_half_angle_degrees(self.inputs.get("cone_half_angle"))
            )

            return 2.0 * pi * radius_m ** 3 / (3.0 * tan(alpha))

        if normalized == "torispherical":
            shape = self._torispherical_geometry(radius_m)
            crown_m = shape["crown_radius"]
            knuckle_m = shape["knuckle_radius"]
            beta = shape["beta"]
            cap_height = crown_m * (1.0 - cos(beta))
            cap = pi * cap_height ** 2 * (3.0 * crown_m - cap_height) / 3.0
            knuckle = self._knuckle_volume(
                radius_m,
                knuckle_m,
                knuckle_m * cos(beta),
            )

            return 2.0 * (cap + knuckle)

        # Flat, 2:1 ellipsoidal and hemispherical heads: unchanged.
        factors = {
            "flat": 0.0,
            "ellipsoidal": 2.0 / 3.0,
            "hemispherical": 4.0 / 3.0,
        }

        return (
            factors.get(normalized, 2.0 / 3.0)
            * pi
            * radius_m ** 3
        )

    def _head_geometry(
        self,
        radius_m: float,
        head_type: str,
    ) -> Dict[str, Any]:
        """
        Inside shape of one head, as the thickness formulas assume it.

        ``depth`` is the distance from the tangent line to the apex:

        - flat: 0
        - hemispherical: R
        - 2:1 ellipsoidal: R / 2
        - conical (half apex angle a): R / tan(a)
        - torispherical (crown radius L, knuckle radius r = 0.06 L and
          cap half angle b from `_torispherical_geometry`): the crown is
          L (1 - cos b) deep (``crown_depth``) and the knuckle adds
          r cos b (``knuckle_depth``), so depth = L - (L - r) cos b.
        """
        normalized = {
            "2:1_ellipsoidal": "ellipsoidal",
            "2:1 ellipsoidal": "ellipsoidal",
            "elliptical": "ellipsoidal",
            "hemisphere": "hemispherical",
            "flat_head": "flat",
        }.get(
            str(head_type).strip().lower(),
            str(head_type).strip().lower(),
        )

        geometry: Dict[str, Any] = {"type": normalized}

        if normalized == "flat":
            geometry["depth"] = 0.0
        elif normalized == "hemispherical":
            geometry["depth"] = radius_m
        elif normalized == "conical":
            alpha = radians(
                _cone_half_angle_degrees(self.inputs.get("cone_half_angle"))
            )
            geometry["tan_alpha"] = tan(alpha)
            geometry["depth"] = radius_m / tan(alpha)
        elif normalized == "torispherical":
            shape = self._torispherical_geometry(radius_m)
            crown_m = shape["crown_radius"]
            knuckle_m = shape["knuckle_radius"]
            beta = shape["beta"]
            geometry["crown_radius"] = crown_m
            geometry["knuckle_radius"] = knuckle_m
            geometry["crown_depth"] = crown_m * (1.0 - cos(beta))
            geometry["knuckle_depth"] = knuckle_m * cos(beta)
            geometry["depth"] = (
                geometry["crown_depth"] + geometry["knuckle_depth"]
            )
        else:
            # 2:1 ellipsoidal, the default head.
            geometry["type"] = "ellipsoidal"
            geometry["depth"] = radius_m / 2.0

        return geometry

    def _head_volume_from_apex(
        self,
        radius_m: float,
        head_type: str,
        distance_m: float,
    ) -> float:
        """
        Volume of ONE head between its apex and a plane perpendicular to
        the vessel axis, a distance ``u`` from the apex (0 <= u <= depth).

        This is the liquid in the bottom head of a vertical vessel filled
        to a height u. Each is pi Int r(u)^2 du over the head's meridian:

        - hemispherical (a spherical cap):  pi u^2 (3 R - u) / 3
        - 2:1 ellipsoidal (depth c = R/2):  r^2 = R^2 (2 c u - u^2) / c^2,
          so V = pi R^2 u^2 (3 c - u) / (3 c^2)
        - conical (half apex angle a):      r = u tan(a),
          so V = pi tan(a)^2 u^3 / 3
        - torispherical: in the crown (u up to L (1 - cos b)) the cap of a
          sphere of radius L, pi u^2 (3 L - u) / 3; above it the full
          crown cap plus the knuckle between the plane and the crown,
          from `_knuckle_volume`
        - flat: no depth, 0

        At u = depth this is the whole head.
        """
        geometry = self._head_geometry(radius_m, head_type)
        kind = geometry["type"]
        depth = geometry["depth"]
        u = min(max(distance_m, 0.0), depth)

        if kind == "flat":
            return 0.0

        if kind == "hemispherical":
            return pi * u ** 2 * (3.0 * radius_m - u) / 3.0

        if kind == "conical":
            return pi * geometry["tan_alpha"] ** 2 * u ** 3 / 3.0

        if kind == "torispherical":
            crown_m = geometry["crown_radius"]
            crown_depth = geometry["crown_depth"]

            if u <= crown_depth:
                return pi * u ** 2 * (3.0 * crown_m - u) / 3.0

            knuckle_m = geometry["knuckle_radius"]

            return (
                pi * crown_depth ** 2 * (3.0 * crown_m - crown_depth) / 3.0
                + self._knuckle_volume(
                    radius_m,
                    knuckle_m,
                    geometry["knuckle_depth"],
                )
                - self._knuckle_volume(
                    radius_m,
                    knuckle_m,
                    depth - u,
                )
            )

        # 2:1 ellipsoidal
        return (
            pi * radius_m ** 2 * u ** 2 * (3.0 * depth - u)
            / (3.0 * depth ** 2)
        )

    def _head_surface_area(
        self,
        radius_m: float,
        head_type: str,
    ) -> float:
        """
        Surface area of ONE head on the inside radius, for the weight estimate.

        Geometry of each head as the thickness formulas assume it:

        - flat: the disc, pi R^2
        - hemispherical: 2 pi R^2
        - 2:1 ellipsoidal (half an oblate spheroid, depth R/2):
          pi R^2 [1 + ln((1 + e) / (1 - e)) / (8 e)], e = sqrt(3)/2,
          about 1.380 pi R^2 (1.084 D^2)
        - torispherical (crown radius L, knuckle radius r = 0.06 L, as in
          `head_thickness`): crown cap 2 pi L^2 (1 - cos b) plus knuckle
          2 pi r [(R - r) t + r sin t], with sin b = (R - r) / (L - r) and
          t = pi/2 - b
        - conical (half apex angle a): the lateral area pi R^2 / sin a

        Both heads used to be counted as flat discs, which put the weight
        5% (ellipsoidal) to 11% (hemispherical) low.
        """
        normalized = {
            "2:1_ellipsoidal": "ellipsoidal",
            "2:1 ellipsoidal": "ellipsoidal",
            "elliptical": "ellipsoidal",
            "hemisphere": "hemispherical",
            "flat_head": "flat",
        }.get(
            str(head_type).strip().lower(),
            str(head_type).strip().lower(),
        )

        if normalized == "flat":
            return pi * radius_m ** 2
        if normalized == "hemispherical":
            return 2.0 * pi * radius_m ** 2
        if normalized == "torispherical":
            crown = self.inputs.get("crown_radius")
            crown_m = (
                _value(crown, "crown_radius", "m")
                if crown is not None
                else 2.0 * radius_m
            )
            knuckle_m = 0.06 * crown_m
            beta = asin((radius_m - knuckle_m) / (crown_m - knuckle_m))
            theta = pi / 2.0 - beta
            cap = 2.0 * pi * crown_m ** 2 * (1.0 - cos(beta))
            knuckle = 2.0 * pi * knuckle_m * (
                (radius_m - knuckle_m) * theta + knuckle_m * sin(theta)
            )
            return cap + knuckle
        if normalized == "conical":
            alpha = _cone_half_angle_degrees(self.inputs.get("cone_half_angle"))
            return pi * radius_m ** 2 / sin(radians(alpha))
        # 2:1 ellipsoidal, the default head.
        e = sqrt(3.0) / 2.0
        return pi * radius_m ** 2 * (1.0 + log((1.0 + e) / (1.0 - e)) / (8.0 * e))

    def ug27_cylinder_validity(self) -> Dict[str, Any]:
        """
        Range of the UG-27(c)(1) circumferential-stress formula
        t = P R / (S E - 0.6 P): it applies while t <= R/2 and P <= 0.385 S E;
        beyond either, the thick-wall rules of Appendix 1-2 apply. Checked on
        the pressure thickness (corrosion allowance excluded) and the inside
        radius, as the formula is used here.
        """
        pressure = _value(
            self.inputs.get("design_pressure", self.inputs.get("pressure")),
            "design_pressure",
            "Pa",
        )
        diameter = _value(
            self.inputs.get("diameter", self.inputs.get("inside_diameter")),
            "diameter",
            "m",
        )
        stress_pa = _value(self.allowable_stress(), "allowable stress", "psi") * 6894.757293168
        joint_efficiency = float(self.inputs.get("joint_efficiency", 1.0))
        corrosion = _value(
            self.inputs.get("corrosion_allowance", Length(0, "mm")),
            "corrosion_allowance",
            "m",
        )
        radius = diameter / 2.0
        pressure_thickness = _value(self.shell_thickness(), "shell thickness", "m") - corrosion
        pressure_limit = 0.385 * stress_pa * joint_efficiency
        return {
            "pressure_Pa": pressure,
            "pressure_limit_Pa": pressure_limit,
            "pressure_thickness_m": pressure_thickness,
            "thickness_limit_m": radius / 2.0,
            "valid": pressure <= pressure_limit and pressure_thickness <= radius / 2.0,
        }

    def _calculate_internal_volume(
        self,
        diameter_m: float,
        length_m: float,
        head_type: str,
    ) -> float:
        radius = diameter_m / 2.0

        if self.vessel_type == "spherical":
            return (
                4.0
                / 3.0
                * pi
                * radius ** 3
            )

        cylindrical_volume = (
            pi
            * radius ** 2
            * length_m
        )

        total_head_volume = self._head_volume(
            radius,
            head_type,
        )

        return (
            cylindrical_volume
            + total_head_volume
        )

    @staticmethod
    def _circle_area_below(
        radius_m: float,
        depth_m: float,
    ) -> float:
        """
        Area of a circle of radius r under a chord a depth h above its
        lowest point (0 <= h <= 2 r), the wetted cross-section of a
        horizontal cylinder.

        The chord is (r - h) from the centre and half of it is
        sqrt(r^2 - (r - h)^2). The sector over it has the half angle
        acos((r - h) / r), so its area is r^2 acos((r - h) / r), and the
        triangle between the chord and the centre is
        (r - h) sqrt(r^2 - (r - h)^2). The area under the chord is the
        sector less the triangle:

            A = r^2 acos((r - h) / r) - (r - h) sqrt(2 r h - h^2)

        For h > r the triangle term changes sign and the same expression
        holds.
        """
        if radius_m <= 0.0 or depth_m <= 0.0:
            return 0.0

        if depth_m >= 2.0 * radius_m:
            return pi * radius_m ** 2

        offset = radius_m - depth_m

        return (
            radius_m ** 2 * acos(offset / radius_m)
            - offset * sqrt(max(0.0, radius_m ** 2 - offset ** 2))
        )

    def _torispherical_radius_at(
        self,
        radius_m: float,
        geometry: Dict[str, Any],
        distance_m: float,
    ) -> float:
        """
        Inside radius of a torispherical head a distance x from the tangent
        line: the knuckle arc (R - r) + sqrt(r^2 - x^2) up to r cos b, then
        the crown sphere sqrt(L^2 - (x + L - depth)^2), whose centre is
        (L - depth) behind the tangent line.
        """
        knuckle_m = geometry["knuckle_radius"]

        if distance_m <= geometry["knuckle_depth"]:
            return (
                radius_m
                - knuckle_m
                + sqrt(max(0.0, knuckle_m ** 2 - distance_m ** 2))
            )

        crown_m = geometry["crown_radius"]

        return sqrt(
            max(
                0.0,
                crown_m ** 2
                - (distance_m + crown_m - geometry["depth"]) ** 2,
            )
        )

    def _horizontal_head_minor_volume(
        self,
        radius_m: float,
        head_type: str,
        offset_m: float,
    ) -> float:
        """
        Volume of ONE head of a horizontal vessel on one side of a
        horizontal plane a distance ``a`` from the vessel axis
        (0 <= a <= R): the smaller part, which is the liquid when the
        level is below the axis.

        Slicing the head across the axis, a slice of radius p holds the
        circular segment S(p) = p^2 acos(a / p) - a sqrt(p^2 - a^2) where
        p > a, and nothing where p <= a.

        - hemispherical: half the cap of height (R - a) of a sphere,
          pi (R - a)^2 (2 R + a) / 6
        - 2:1 ellipsoidal: the hemisphere squeezed along the axis by
          (R/2) / R. That keeps horizontal planes horizontal and halves
          every volume, so pi (R - a)^2 (2 R + a) / 12
        - conical (length H = R / tan(alpha)): p falls linearly from R to
          0, so dx = (H / R) dp and

              V = (H / R) Int_a^R S(p) dp

          With s = sqrt(R^2 - a^2):
              Int_a^R p^2 acos(a/p) dp
                  = (R^3 / 3) acos(a/R) - (a / 3) Int_a^R p^2 / sqrt(p^2 - a^2) dp
                  (by parts; d/dp acos(a/p) = a / (p sqrt(p^2 - a^2)))
              Int_a^R p^2 / sqrt(p^2 - a^2) dp = R s / 2 + (a^2 / 2) ln((R + s) / a)
              Int_a^R a sqrt(p^2 - a^2) dp     = a R s / 2 - (a^3 / 2) ln((R + s) / a)
          which add up to

              V = (H / R) [ (R^3 / 3) acos(a / R) - (2 / 3) a R s
                            + (a^3 / 3) ln((R + s) / a) ]

        - torispherical: the knuckle has no closed form here, so S is
          integrated numerically along the axis over the exact profile
          (`_torispherical_radius_at`), by Simpson's rule with 400
          intervals a piece. The piece that ends where p = a uses
          x = x_a - (x_a - x_0) q^2, which removes the square-root start
          of S there. This is the only numerical result in the volume.
          Tolerance: for a 2 m by 6 m vessel the liquid volume was within
          1e-11 (relative) of a 400,001 point integration of the same
          slices, at 14 levels and three crown radii; the tests hold it
          to 2e-6 against an independent two-dimensional integration.
        - flat: 0
        """
        geometry = self._head_geometry(radius_m, head_type)
        kind = geometry["type"]
        a = min(max(offset_m, 0.0), radius_m)

        if kind == "flat" or a >= radius_m:
            return 0.0

        if kind == "hemispherical":
            return pi * (radius_m - a) ** 2 * (2.0 * radius_m + a) / 6.0

        if kind == "ellipsoidal":
            return pi * (radius_m - a) ** 2 * (2.0 * radius_m + a) / 12.0

        if kind == "conical":
            s = sqrt(max(0.0, radius_m ** 2 - a ** 2))
            log_term = (
                a ** 3 / 3.0 * log((radius_m + s) / a)
                if a > 0.0
                else 0.0
            )

            return geometry["depth"] / radius_m * (
                radius_m ** 3 / 3.0 * acos(a / radius_m)
                - 2.0 / 3.0 * a * radius_m * s
                + log_term
            )

        # Torispherical: where the head radius has fallen to a.
        knuckle_m = geometry["knuckle_radius"]
        crown_m = geometry["crown_radius"]
        knuckle_depth = geometry["knuckle_depth"]
        junction_radius = self._torispherical_radius_at(
            radius_m,
            geometry,
            knuckle_depth,
        )

        if a >= junction_radius:
            reach = sqrt(
                max(0.0, knuckle_m ** 2 - (a - radius_m + knuckle_m) ** 2)
            )
        else:
            reach = (
                sqrt(crown_m ** 2 - a ** 2)
                - (crown_m - geometry["depth"])
            )

        def segment(distance_m: float) -> float:
            p = self._torispherical_radius_at(radius_m, geometry, distance_m)

            if p <= a:
                return 0.0

            return (
                p ** 2 * acos(a / p)
                - a * sqrt(max(0.0, p ** 2 - a ** 2))
            )

        intervals = 400
        total = 0.0

        if reach > knuckle_depth:
            # Smooth piece over the knuckle.
            step = knuckle_depth / intervals
            total += step / 3.0 * sum(
                (1 if i in (0, intervals) else 4 if i % 2 else 2)
                * segment(i * step)
                for i in range(intervals + 1)
            )
            start = knuckle_depth
        else:
            start = 0.0

        # Last piece, ending where the head radius equals a.
        span = reach - start
        step = 1.0 / intervals
        total += step / 3.0 * sum(
            (1 if i in (0, intervals) else 4 if i % 2 else 2)
            * segment(reach - span * (i * step) ** 2)
            * 2.0 * span * (i * step)
            for i in range(intervals + 1)
        )

        return total

    def _horizontal_liquid_volume(
        self,
        radius_m: float,
        length_m: float,
        head_type: str,
        level_m: float,
    ) -> float:
        """
        Liquid in a horizontal vessel to a depth h above the bottom of the
        shell: the circular segment times the straight length, plus both
        heads. Below the axis each head holds its minor part
        (`_horizontal_head_minor_volume`); above the axis it holds the
        whole head less the minor part on the vapour side, so a half-full
        vessel holds exactly half.
        """
        cylinder = self._circle_area_below(radius_m, level_m) * length_m

        minor = self._horizontal_head_minor_volume(
            radius_m,
            head_type,
            abs(radius_m - level_m),
        )

        if level_m <= radius_m:
            heads = 2.0 * minor
        else:
            heads = self._head_volume(radius_m, head_type) - 2.0 * minor

        return cylinder + heads

    def _vertical_liquid_volume(
        self,
        radius_m: float,
        length_m: float,
        head_type: str,
        level_m: float,
    ) -> float:
        """
        Liquid in a vertical vessel to a height z above the lowest point of
        the bottom head: the bottom head up to z (`_head_volume_from_apex`),
        then the cylinder pi R^2 (z - depth), then the top head, which is
        the whole head less the part between the liquid and its apex.
        """
        depth = self._head_geometry(radius_m, head_type)["depth"]
        one_head = self._head_volume_from_apex(radius_m, head_type, depth)

        if level_m <= depth:
            return self._head_volume_from_apex(radius_m, head_type, level_m)

        if level_m <= depth + length_m:
            return one_head + pi * radius_m ** 2 * (level_m - depth)

        empty_above = 2.0 * depth + length_m - level_m

        return (
            one_head
            + pi * radius_m ** 2 * length_m
            + one_head
            - self._head_volume_from_apex(radius_m, head_type, empty_above)
        )

    def internal_height(self) -> Length:
        """
        Inside height the liquid level can reach: the diameter of a
        horizontal or spherical vessel, and for a vertical vessel the
        straight length plus the depth of both heads.
        """
        diameter_m = _value(
            self.inputs.get(
                "diameter",
                self.inputs.get("inside_diameter"),
            ),
            "diameter",
            "m",
        )

        if self.vessel_type != "vertical":
            return Length(diameter_m, "m")

        length_m = _value(
            self.inputs.get(
                "length",
                self.inputs.get("tangent_to_tangent_length"),
            ),
            "length",
            "m",
        )

        return Length(
            length_m
            + 2.0 * self._head_geometry(
                diameter_m / 2.0,
                self.head_type,
            )["depth"],
            "m",
        )

    def volume(
        self,
        liquid_level: Any = None,
        datum: str = "bottom",
    ) -> Volume:
        """
        Internal volume of the vessel, or of the liquid up to a level.

        For cylindrical vessels the supplied length is the straight
        (tangent to tangent) length and the two heads are added, each from
        its geometry (`_head_geometry`).

        ``liquid_level`` is measured from the lowest inside point:

        - horizontal vessel: from the bottom of the shell, 0 to the
          diameter (`_horizontal_liquid_volume`)
        - vertical vessel: from the bottom of the bottom head, 0 to the
          straight length plus both head depths
          (`_vertical_liquid_volume`). With ``datum="tangent"`` it is
          measured from the bottom tangent line instead, and the bottom
          head is full.
        - spherical vessel: from the bottom, the spherical cap
          pi h^2 (3 R - h) / 3

        `internal_height()` gives the highest level. Every part is exact
        geometry in closed form, except the heads of a horizontal vessel
        with torispherical heads, which are integrated numerically.
        """

        diameter_m = _value(
            self.inputs.get(
                "diameter",
                self.inputs.get("inside_diameter"),
            ),
            "diameter",
            "m",
        )

        radius = diameter_m / 2.0

        if self.vessel_type == "spherical":
            length_m = 0.0
            full_volume = (
                4.0
                / 3.0
                * pi
                * radius ** 3
            )
        else:
            length_m = _value(
                self.inputs.get(
                    "length",
                    self.inputs.get("tangent_to_tangent_length"),
                ),
                "length",
                "m",
            )

            full_volume = self._calculate_internal_volume(
                diameter_m,
                length_m,
                self.head_type,
            )

        datum_key = str(datum).strip().lower().replace(" ", "_")

        if datum_key in ("tangent_line", "bottom_tangent", "bottom_tangent_line"):
            datum_key = "tangent"

        if datum_key not in ("bottom", "tangent"):
            raise ValueError(
                "datum must be 'bottom' or 'tangent'."
            )

        if datum_key == "tangent" and self.vessel_type != "vertical":
            raise ValueError(
                "datum='tangent' is for vertical vessels. The level of a "
                "horizontal or spherical vessel is measured from its bottom."
            )

        if liquid_level is None:
            return Volume(
                full_volume,
                "m3",
            )

        level = _value(
            liquid_level,
            "liquid_level",
            "m",
        )

        if self.vessel_type == "vertical" and datum_key == "tangent":
            level += self._head_geometry(radius, self.head_type)["depth"]

        maximum = _value(
            self.internal_height(),
            "internal height",
            "m",
        )

        tolerance = 1.0e-9 * maximum

        if not -tolerance <= level <= maximum + tolerance:
            if self.vessel_type == "vertical":
                raise ValueError(
                    "liquid_level must be between zero and the inside "
                    f"height of the vessel, {maximum:.6g} m above the "
                    "bottom of the bottom head (see internal_height())."
                )
            raise ValueError(
                "liquid_level must be between zero and vessel diameter."
            )

        level = min(max(level, 0.0), maximum)

        if level >= maximum:
            liquid_volume = full_volume
        elif self.vessel_type == "spherical":
            liquid_volume = (
                pi * level ** 2 * (3.0 * radius - level) / 3.0
            )
        elif self.vessel_type == "vertical":
            liquid_volume = self._vertical_liquid_volume(
                radius,
                length_m,
                self.head_type,
                level,
            )
        else:
            liquid_volume = self._horizontal_liquid_volume(
                radius,
                length_m,
                self.head_type,
                level,
            )

        return Volume(
            liquid_volume,
            "m3",
        )

    # ------------------------------------------------------------------------
    # STANDARD THICKNESS
    # ------------------------------------------------------------------------

    def select_standard_thickness(
        self,
        required: Any,
    ) -> Length:
        required_mm = _value(
            required,
            "required thickness",
            "mm",
        )

        for thickness in self.STANDARD_THICKNESSES_MM:
            if thickness >= required_mm:
                return Length(
                    thickness,
                    "mm",
                )

        return Length(
            required_mm,
            "mm",
        )

    # ------------------------------------------------------------------------
    # DESIGN
    # ------------------------------------------------------------------------

    def design(self) -> Dict[str, Any]:

        if self.vessel_type == "spherical":
            # A sphere has no heads: UG-27(d) governs the whole shell.
            shell_required = self.spherical_shell_thickness()
            head_required = shell_required
        else:
            shell_required = self.shell_thickness()
            head_required = self.head_thickness()

        governing_required_mm = max(
            _value(
                shell_required,
                "shell required thickness",
                "mm",
            ),
            _value(
                head_required,
                "head required thickness",
                "mm",
            ),
        )

        selected = self.select_standard_thickness(
            Length(
                governing_required_mm,
                "mm",
            )
        )

        pressure = _value(
            self.inputs.get(
                "design_pressure",
                self.inputs.get("pressure"),
            ),
            "design_pressure",
            "Pa",
        )

        pressure_bar = pressure / 100000.0
        pressure_psi = pressure / 6894.757293168

        # MAWP of the thickness provided (the selected standard thickness
        # unless `provided_thickness` is given).
        mawp = self.mawp()
        mawp_hot = mawp["hot_corroded"]
        mawp_cold = mawp["new_cold"]

        mawp_pa = _value(
            mawp_hot["mawp"],
            "MAWP",
            "Pa",
        )

        mawp_cold_pa = (
            _value(
                mawp_cold["mawp"],
                "MAWP",
                "Pa",
            )
            if mawp_cold is not None
            else None
        )

        # UG-99(b): 1.3 x MAWP x lowest stress ratio (S test / S design).
        # By default the design pressure stands in for the MAWP, as before;
        # hydrotest_basis="mawp" uses the MAWP calculated above.
        hydrotest_basis = _normalize_hydrotest_basis(
            self.inputs.get("hydrotest_basis", "design_pressure")
        )

        hydrotest = self.hydrotest_stress_ratio()
        hydrotest_factor = 1.3 * (
            hydrotest["ratio"] if hydrotest["ratio"] is not None else 1.0
        )

        if hydrotest_basis == "mawp":
            hydrotest_pressure = Pressure(
                hydrotest_factor * mawp_pa,
                "Pa",
            )

            hydrotest_pressure_bar = (
                hydrotest_factor * mawp_pa / 100000.0
            )

            hydrotest_pressure_psi = (
                hydrotest_factor * mawp_pa / 6894.757293168
            )
        else:
            hydrotest_pressure = Pressure(
                hydrotest_factor * pressure,
                "Pa",
            )

            hydrotest_pressure_bar = (
                hydrotest_factor * pressure_bar
            )

            hydrotest_pressure_psi = (
                hydrotest_factor * pressure_psi
            )

        diameter_m = _value(
            self.inputs.get(
                "diameter",
                self.inputs.get("inside_diameter"),
            ),
            "diameter",
            "m",
        )

        length_m = (
            0.0
            if self.vessel_type == "spherical"
            else _value(
                self.inputs.get(
                    "length",
                    self.inputs.get("tangent_to_tangent_length"),
                ),
                "length",
                "m",
            )
        )

        head_type = self.head_type

        if self.vessel_type == "spherical":
            external_area = (
                4.0
                * pi
                * (diameter_m / 2.0) ** 2
            )
        else:
            external_area = (
                pi
                * diameter_m
                * length_m
                + 2.0
                * self._head_surface_area(diameter_m / 2.0, head_type)
            )

        density = float(
            self.inputs.get(
                "material_density",
                MATERIAL_DENSITIES.get(
                    self.material,
                    7850.0,
                ),
            )
        )

        selected_thickness_m = _value(
            selected,
            "selected thickness",
            "m",
        )

        estimated_weight_kg = (
            external_area
            * selected_thickness_m
            * density
        )

        internal_volume = self.volume()

        liquid_level_input = self.inputs.get("liquid_level")
        liquid_level_datum = self.inputs.get("liquid_level_datum", "bottom")

        if liquid_level_input is None:
            liquid_level = None
            liquid_volume = None
            liquid_fill_fraction = None
        else:
            liquid_level = Length(
                _value(
                    liquid_level_input,
                    "liquid_level",
                    "m",
                ),
                "m",
            )

            liquid_volume = self.volume(
                liquid_level,
                liquid_level_datum,
            )

            liquid_fill_fraction = (
                _value(liquid_volume, "liquid volume", "m3")
                / _value(internal_volume, "internal volume", "m3")
            )

        specified_volume_input = self.inputs.get(
            "volume",
            None,
        )

        if specified_volume_input is None:
            specified_volume = None
            volume_check = None
            volume_margin_m3 = None
            volume_margin_percent = None
        else:
            specified_volume_m3 = _value(
                specified_volume_input,
                "volume",
                "m3",
            )

            specified_volume = Volume(
                specified_volume_m3,
                "m3",
            )

            internal_volume_m3 = _value(
                internal_volume,
                "internal volume",
                "m3",
            )

            volume_margin_m3 = (
                internal_volume_m3
                - specified_volume_m3
            )

            volume_check = (
                internal_volume_m3
                >= specified_volume_m3
            )

            if specified_volume_m3 > 0.0:
                volume_margin_percent = (
                    volume_margin_m3
                    / specified_volume_m3
                    * 100.0
                )
            else:
                volume_margin_percent = None

        temperature_band = set_temperature_range(
            self.design_temperature,
            self.material,
            self.std,
        )

        allowable_stress = self.allowable_stress()

        allowable_stress_psi = _value(
            allowable_stress,
            "allowable stress",
            "psi",
        )

        allowable_stress_ksi = (
            allowable_stress_psi / 1000.0
        )

        design_temperature_f = _value(
            self.design_temperature,
            "design temperature",
            "F",
        )

        selected_temperature_band_f = _value(
            temperature_band,
            "temperature band",
            "F",
        )

        source_note = (
            "Supplied ProcessPI preliminary stress database."
        )

        if self.material.startswith("IS "):
            source_note = (
                "Supplied IS 2825:1969 reference-scan data; "
                "original kgf/mm² values converted to ksi."
            )

        warnings = [
            "Preliminary pressure-vessel internal-pressure sizing only.",
            "Allowable stresses are taken from the supplied "
            "temperature-specific preliminary material database for the "
            f"selected standard ({self.std}).",
            "Verify allowable stresses against the applicable governing "
            "code/material tables before code-stamped design or fabrication.",
            "External pressure/vacuum, complete nozzle reinforcement, "
            "supports, wind, seismic, fatigue, MDMT, PWHT, and flanges "
            "are not evaluated.",
        ]

        if self.material.startswith("IS "):
            warnings.append(
                "IS 2825 values are historical reference-scan data supplied "
                "for ProcessPI development and must be independently verified "
                "against the applicable material/product form and edition."
            )

        if self.nozzles or self.manholes:
            warnings.append(
                "Nozzle and manhole reinforcement calculations are not included."
            )

        if self.std != "ASME":
            warnings.append(
                "Hydrotest pressure is 1.3 x design pressure; the IS 2825 "
                "test-pressure rule is not evaluated."
            )

        ug27_validity = None
        if self.vessel_type != "spherical" and self.std == "ASME":
            ug27_validity = self.ug27_cylinder_validity()
            if not ug27_validity["valid"]:
                warnings.append(
                    "Shell outside the UG-27(c)(1) range (t <= R/2 and "
                    "P <= 0.385 S E): pressure "
                    f"{ug27_validity['pressure_Pa'] / 1e5:.4g} bar against "
                    f"{ug27_validity['pressure_limit_Pa'] / 1e5:.4g} bar, "
                    "pressure thickness "
                    f"{ug27_validity['pressure_thickness_m'] * 1000:.4g} mm against "
                    f"{ug27_validity['thickness_limit_m'] * 1000:.4g} mm. The "
                    "thick-wall formulas of Appendix 1-2 apply; this shell "
                    "thickness is not valid."
                )

        if mawp_pa < pressure * (1.0 - 1.0e-9):
            warnings.append(
                "The thickness provided gives a MAWP of "
                f"{mawp_pa / 1e5:.4g} bar "
                f"({mawp_hot['limiting_component']} governs), below the "
                f"design pressure of {pressure_bar:.4g} bar."
            )

        if (
            mawp_hot["shell_within_ug27_range"] is False
            and (ug27_validity is None or ug27_validity["valid"])
        ):
            warnings.append(
                "The shell thickness provided is above half the inside "
                "radius, outside the UG-27(c)(1) range (t <= R/2): the "
                "shell MAWP is not valid, the thick-wall formulas of "
                "Appendix 1-2 apply."
            )

        if self.std == "ASME":
            design_basis = (
                "Preliminary ASME VIII-1 internal-pressure screening: "
                "UG-27(c)(1), UG-32, UG-34, UG-99(b)."
            )
        else:
            design_basis = (
                "Preliminary pressure-vessel internal-pressure screening "
                "using the supplied IS 2825:1969 material allowable-stress "
                "data. Geometry equations remain preliminary ProcessPI "
                "screening equations and are not a complete IS 2825 code check."
            )

        result = {
            "std": self.std,
            "design_standard": self.std,
            "design_standard_reference": SUPPORTED_STANDARDS[self.std],
            "vessel_type": self.vessel_type,
            "head_type": head_type,
            "material": self.material,

            "design_pressure": Pressure(
                pressure,
                "Pa",
            ),
            "design_pressure_bar": pressure_bar,
            "design_pressure_psi": pressure_psi,

            "design_temperature": self.design_temperature,
            "design_temperature_F": Temperature(
                design_temperature_f,
                "F",
            ),

            "allowable_stress_temperature_band": temperature_band,
            "allowable_stress_temperature_band_F": selected_temperature_band_f,
            "allowable_stress_temperature_band_C": (
                (selected_temperature_band_f - 32.0) * 5.0 / 9.0
                if self.std == "IS2825"
                else None
            ),

            "allowable_stress": allowable_stress,
            "allowable_stress_ksi": allowable_stress_ksi,

            "allowable_stress_source": source_note,

            "diameter": Diameter(
                diameter_m,
                "m",
            ),

            "length": (
                Length(
                    length_m,
                    "m",
                )
                if self.vessel_type != "spherical"
                else Length(
                    0.0,
                    "m",
                )
            ),

            "joint_efficiency": float(
                self.inputs.get(
                    "joint_efficiency",
                    1.0,
                )
            ),

            "corrosion_allowance": Length(
                _value(
                    self.inputs.get(
                        "corrosion_allowance",
                        Length(0, "mm"),
                    ),
                    "corrosion_allowance",
                    "m",
                ),
                "m",
            ),

            "shell_required_thickness": shell_required,
            "head_required_thickness": head_required,

            "governing_required_thickness": Length(
                governing_required_mm,
                "mm",
            ),

            "selected_thickness": selected,

            "provided_thickness": (
                mawp["thickness"]
                if mawp["thickness_basis"] == "provided thickness"
                else None
            ),
            "provided_head_thickness": (
                mawp["head_thickness"]
                if self.inputs.get("provided_head_thickness") is not None
                and mawp["head_thickness"] is not None
                else None
            ),

            "mawp": mawp_hot["mawp"],
            "mawp_bar": mawp_pa / 100000.0,
            "mawp_psi": mawp_pa / 6894.757293168,
            "mawp_limiting_component": mawp_hot["limiting_component"],
            "mawp_shell": mawp_hot["shell"],
            "mawp_head": mawp_hot["head"],
            "mawp_thickness": mawp["thickness"],
            "mawp_head_thickness": mawp["head_thickness"],
            "mawp_thickness_basis": mawp["thickness_basis"],

            "mawp_new_cold": (
                mawp_cold["mawp"]
                if mawp_cold is not None
                else None
            ),
            "mawp_new_cold_bar": (
                mawp_cold_pa / 100000.0
                if mawp_cold_pa is not None
                else None
            ),
            "mawp_new_cold_psi": (
                mawp_cold_pa / 6894.757293168
                if mawp_cold_pa is not None
                else None
            ),
            "mawp_new_cold_limiting_component": (
                mawp_cold["limiting_component"]
                if mawp_cold is not None
                else None
            ),
            "mawp_new_cold_shell": (
                mawp_cold["shell"]
                if mawp_cold is not None
                else None
            ),
            "mawp_new_cold_head": (
                mawp_cold["head"]
                if mawp_cold is not None
                else None
            ),
            "mawp_details": mawp,

            "specified_volume": specified_volume,
            "internal_volume": internal_volume,
            "volume_check": volume_check,

            "volume_margin": (
                Volume(
                    volume_margin_m3,
                    "m3",
                )
                if volume_margin_m3 is not None
                else None
            ),

            "volume_margin_percent": volume_margin_percent,

            "internal_height": self.internal_height(),
            "liquid_level": liquid_level,
            "liquid_level_datum": (
                liquid_level_datum
                if liquid_level is not None
                else None
            ),
            "liquid_volume": liquid_volume,
            "liquid_fill_fraction": liquid_fill_fraction,

            "external_area": Area(
                external_area,
                "m2",
            ),

            "material_density_kg_m3": density,
            "estimated_weight_kg": estimated_weight_kg,

            "hydrotest_pressure": hydrotest_pressure,
            "hydrotest_pressure_bar": hydrotest_pressure_bar,
            "hydrotest_pressure_psi": hydrotest_pressure_psi,
            "hydrotest_basis": hydrotest_basis,
            "hydrotest_test_temperature": hydrotest["test_temperature"],
            "hydrotest_stress_ratio": hydrotest["ratio"],
            "hydrotest_allowable_stress_test": hydrotest["allowable_stress_test"],

            "nozzles": self.nozzles.copy(),
            "manholes": self.manholes.copy(),

            "ug27_validity": ug27_validity,
            "warnings": warnings,
            "design_basis": design_basis,
        }

        return PressureVesselResults(result).to_dict()

    # ------------------------------------------------------------------------
    # CALCULATIONBASE COMPATIBILITY
    # ------------------------------------------------------------------------

    def calculate(self) -> Dict[str, Any]:
        """Concrete CalculationBase implementation."""
        return self.design()


# ============================================================================
# BACKWARD-COMPATIBLE CLASSES
# ============================================================================

class CylindricalHorizontalFlatEnd(PressureVessel):
    """Backward-compatible horizontal cylindrical vessel with flat heads."""

    def __init__(self, **kwargs: Any) -> None:
        kwargs.setdefault("vessel_type", "horizontal")
        kwargs.setdefault("head_type", "flat")
        super().__init__(**kwargs)


class CylindricalHorizontalDishEnd(PressureVessel):
    """Backward-compatible horizontal cylindrical vessel with ellipsoidal heads."""

    def __init__(self, **kwargs: Any) -> None:
        kwargs.setdefault("vessel_type", "horizontal")
        kwargs.setdefault("head_type", "ellipsoidal")
        super().__init__(**kwargs)


# Expected by processpi.equipment.__init__
PressureVessels = PressureVessel


# ============================================================================
# ENGINE
# ============================================================================

class PressureVesselEngine:
    """
    Pressure-vessel design with the fit/run interface of the other ProcessPI
    engines (PipelineEngine, HeatExchangerEngine, DistillationEngine):

        model = PressureVesselEngine()
        model.fit(design_pressure=Pressure(10, "bar"),
                  design_temperature=Temperature(150, "C"),
                  diameter=Length(2, "m"), length=Length(6, "m"),
                  material="SA516-70", joint_efficiency=0.85,
                  corrosion_allowance=Length(3, "mm"))
        results = model.run()
        print(results.summary())

    `fit()` takes every PressureVessel input, plus optional ``nozzles`` and
    ``manholes`` lists of keyword dicts for `add_nozzle` / `add_manhole`.
    """

    def __init__(self, name: Optional[str] = None, **kwargs: Any) -> None:
        self.name = name or "PressureVessel"
        self.data: Dict[str, Any] = {}
        self.vessel: Optional[PressureVessel] = None
        self._results: Optional[PressureVesselResults] = None
        if kwargs:
            self.fit(**kwargs)

    def fit(self, **inputs: Any) -> "PressureVesselEngine":
        """Store the inputs for the next run(); they are checked by PressureVessel."""
        if not inputs:
            raise ValueError("fit() needs the vessel inputs.")
        if "name" in inputs:
            self.name = inputs.pop("name")
        nozzles = list(inputs.pop("nozzles", None) or [])
        manholes = list(inputs.pop("manholes", None) or [])
        for label, items in (("nozzles", nozzles), ("manholes", manholes)):
            if any(not isinstance(item, dict) for item in items):
                raise TypeError(f"{label} must be a list of keyword dicts.")
        self.data = {"inputs": inputs, "nozzles": nozzles, "manholes": manholes}
        self.vessel = None
        self._results = None
        return self

    def run(self) -> PressureVesselResults:
        """Design the vessel from the fitted inputs and return the results."""
        if not self.data:
            raise RuntimeError("Configure the model first using model.fit(...).")
        vessel = PressureVessel(**self.data["inputs"])
        for nozzle in self.data["nozzles"]:
            vessel.add_nozzle(**nozzle)
        for manhole in self.data["manholes"]:
            vessel.add_manhole(**manhole)
        self.vessel = vessel
        self._results = PressureVesselResults(vessel.design())
        return self._results

    def summary(self) -> Optional[str]:
        if self._results is None:
            return None
        return self._results.summary()

    def results(self) -> PressureVesselResults:
        if self._results is None:
            raise RuntimeError("Run the model first using model.run().")
        return self._results


# ============================================================================
# PUBLIC API
# ============================================================================

__all__ = [
    "PressureVessel",
    "PressureVessels",
    "PressureVesselResults",
    "PressureVesselEngine",
    "CylindricalHorizontalFlatEnd",
    "CylindricalHorizontalDishEnd",
    "asme_material_stress_data",
    "MATERIAL_DENSITIES",
    "MATERIAL_ALIASES",
    "ASME_STRESS_TEMPERATURES_F",
    "ASME_TEMPERATURE_BANDS",
    "MIN_SUPPORTED_TEMPERATURE_F",
    "MAX_SUPPORTED_TEMPERATURE_F",
    "normalize_material",
    "get_allowable_stress",
    "set_temperature_range",
    "KGF_MM2_TO_KSI",
    "SUPPORTED_STANDARDS",
    "STANDARD_ALIASES",
    "MATERIAL_STANDARD",
    "normalize_standard",
    "HYDROTEST_BASES",
]
