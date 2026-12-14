"""Conservative Pub 28 normalization for an authorized, in-memory unit veto."""

import re
import unicodedata
from dataclasses import dataclass
from datetime import date

DIRECTIONS = {
    "NORTH": "N", "SOUTH": "S", "EAST": "E", "WEST": "W",
    "NORTHEAST": "NE", "NORTHWEST": "NW", "SOUTHEAST": "SE", "SOUTHWEST": "SW",
}
SUFFIXES = {
    "STREET": "ST", "AVENUE": "AVE", "BOULEVARD": "BLVD", "ROAD": "RD", "DRIVE": "DR",
    "COURT": "CT", "LANE": "LN", "PLACE": "PL", "TERRACE": "TER", "CIRCLE": "CIR",
    "PARKWAY": "PKWY", "WAY": "WAY", "TRAIL": "TRL", "HIGHWAY": "HWY", "SQUARE": "SQ",
    "CRESCENT": "CRES", "CROSSING": "XING", "LOOP": "LOOP", "POINT": "PT", "PLAZA": "PLZ",
}
SECONDARY = {
    "APARTMENT": "APT", "SUITE": "STE", "BUILDING": "BLDG", "FLOOR": "FL", "ROOM": "RM",
    "DEPARTMENT": "DEPT", "LOT": "LOT", "OFFICE": "OFC", "PENTHOUSE": "PH", "UNIT": "UNIT",
    "TRAILER": "TRLR", "SPACE": "SPC",
}
SECONDARY.update({value: value for value in tuple(SECONDARY.values())})


def street_parts(value: str):
    """Return an exact street key and a number-free street label, or abstain."""
    words = unicodedata.normalize("NFKC", value).upper().replace(".", " ").replace(",", " ").split()
    if not 3 <= len(words) <= 20 or not re.fullmatch(r"[0-9][A-Z0-9-]*", words[0], re.ASCII):
        return None
    if any(not re.fullmatch(r"[A-Z0-9]+(?:[-/][A-Z0-9]+)*", word, re.ASCII) for word in words):
        return None
    boundary = next((i for i in range(3, len(words)) if words[i] in SECONDARY), len(words))
    primary, unit = words[:boundary], words[boundary:]
    if len(unit) % 2 or any(unit[i] not in SECONDARY or unit[i + 1] in SECONDARY for i in range(0, len(unit), 2)):
        return None
    primary[1] = DIRECTIONS.get(primary[1], primary[1])
    primary[-1] = DIRECTIONS.get(primary[-1], primary[-1])
    suffix = -2 if primary[-1] in DIRECTIONS.values() else -1
    primary[suffix] = SUFFIXES.get(primary[suffix], primary[suffix])
    if primary[suffix] not in SUFFIXES.values() or len(primary[1:suffix]) < 1:
        return None
    for i in range(0, len(unit), 2):
        unit[i] = SECONDARY[unit[i]]
    return tuple((*primary, *unit)), " ".join(primary[1:])


@dataclass(frozen=True, repr=False)
class AddressWindow:
    line: str
    zip_code: str
    valid_from: date
    valid_to: date


def parse_unit(window: AddressWindow):
    if len(window.line) > 160 or not re.fullmatch(r"[0-9]{5}", window.zip_code):
        return None
    value = unicodedata.normalize("NFKC", window.line).upper().replace(".", " ").replace(",", " ")
    words = value.split()
    if (len(words) < 4 or not re.fullmatch(r"[0-9][A-Z0-9-]*", words[0], re.ASCII)
            or any(not re.fullmatch(r"[A-Z0-9]+(?:[-/][A-Z0-9]+)*", word, re.ASCII) for word in words)):
        return None
    start = next((index for index in range(2, len(words)) if words[index] in SECONDARY), len(words))
    primary, parts = words[:start], words[start:]
    if len(primary) < 3 or not parts or len(parts) % 2:
        return None
    if primary[1] in DIRECTIONS:
        primary[1] = DIRECTIONS[primary[1]]
    if primary[-1] in DIRECTIONS:
        primary[-1] = DIRECTIONS[primary[-1]]
    suffix = -2 if primary[-1] in DIRECTIONS.values() else -1
    primary[suffix] = SUFFIXES.get(primary[suffix], primary[suffix])
    if primary[suffix] not in SUFFIXES.values():
        return None
    secondary = {}
    for designator, identifier in zip(parts[::2], parts[1::2], strict=True):
        key = SECONDARY.get(designator)
        if not key or key in secondary or identifier in SECONDARY:
            return None
        secondary[key] = identifier
    units = [(key, identifier) for key, identifier in secondary.items() if key not in {"BLDG", "FL"}]
    if len(units) != 1:
        return None
    return (window.zip_code, tuple(primary), secondary.get("BLDG"), secondary.get("FL")), units[0]


def unit_conflicts(left: AddressWindow, right: AddressWindow) -> bool:
    """Never return positive identity evidence, including when units agree."""
    if max(left.valid_from, right.valid_from) > min(left.valid_to, right.valid_to):
        return False
    first, second = parse_unit(left), parse_unit(right)
    return bool(first and second and first[0] == second[0] and first[1][0] == second[1][0]
                and first[1][1] != second[1][1])
