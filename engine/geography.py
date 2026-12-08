"""Pinned 2020 Census place, county and ZCTA relationships for Florida."""

import json
import re
from dataclasses import dataclass
from pathlib import Path

from .models import Record, SparseSearch, folded

DATA = json.loads(Path(__file__).with_name("florida_geography.json").read_text(encoding="utf-8"))
VERSION = DATA["version"]
ALIASES = {"ft lauderdale": "fort lauderdale", "ft myers": "fort myers", "st petersburg": "st. petersburg",
           "saint petersburg": "st. petersburg", "st augustine": "st. augustine", "saint augustine": "st. augustine",
           "st cloud": "st. cloud", "ft pierce": "fort pierce", "saint cloud": "st. cloud"}


def place_key(value: str) -> str:
    key = folded(value)
    return ALIASES.get(key.replace(".", ""), key)


def county_key(value: str) -> str:
    return folded(value).replace("-", " ").removesuffix(" county")


@dataclass(frozen=True)
class Place:
    name: str
    fips: str
    county: str
    zip_code: str
    zctas: tuple[str, ...]

    def match(self, record: Record, *, role: str) -> int:
        if record.state != "FL" or place_key(record.city) != place_key(self.name):
            return 0
        if self.zip_code and record.zip_code != self.zip_code:
            return 0
        if record.zip_code and record.zip_code in DATA["postal_counties"]:
            if self.fips not in DATA["postal_counties"][record.zip_code]:
                return 0
        # Parcel county describes the property and cannot be used for an owner's mailing locality.
        if role != "owner mailing" and record.county and county_key(record.county) != county_key(self.county):
            return 0
        if role == "parcel situs" and not record.county:
            return 0
        # A postal code spanning multiple counties cannot establish the county of a mailing or practice address.
        counties = DATA["postal_counties"].get(record.zip_code, [])
        if (role != "parcel situs" and not (record.county and role != "owner mailing")
                and counties != [self.fips] and not single_county_city(self.name, self.fips)):
            return 0
        return 2 if record.zip_code and record.zip_code in self.zctas else 1


def single_county_city(city: str, fips: str) -> bool:
    return {code for _, name, counties, _ in DATA["places"] if place_key(name) == place_key(city)
            for code in counties} == {fips}


class LocalityError(ValueError):
    def __init__(self, message: str, options: tuple[str, ...] = ()):
        super().__init__(message)
        self.options = options


def locality(query: SparseSearch) -> Place:
    if query.state and query.state != "FL":
        raise LocalityError("Sparse discovery uses the Florida crosswalk. Select FL for a Florida city.")
    if query.zip_code and query.zip_code not in DATA["postal_counties"]:
        raise LocalityError("This ZIP is absent from the pinned Florida Census ZCTAs. Use city and county instead.")
    places = [
        (name, code, tuple(zips))
        for _, name, counties, zips in DATA["places"] if place_key(name) == place_key(query.city)
        for code in counties
        if (not query.county or query.county == code or county_key(query.county) == county_key(DATA["counties"][code]))
        and (not query.zip_code or query.zip_code in zips and code in DATA["postal_counties"][query.zip_code])
    ]
    if not places:
        raise LocalityError("City, county and ZIP do not identify a supported Florida locality. Check the Census place name or omit the ZIP.")
    options = tuple(sorted({f"{name}, {DATA['counties'][code]} County, FL ({code})" for name, code, _ in places}))
    if len(places) != 1 or query.zip_code and len(DATA["postal_counties"][query.zip_code]) > 1 and not query.county:
        raise LocalityError("This place or ZIP spans possible jurisdictions. Enter the county name or FIPS to select the locality.", options)
    name, code, zips = places[0]
    return Place(name, code, DATA["counties"][code], query.zip_code, zips)
