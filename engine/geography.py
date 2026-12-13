"""Pinned Florida Census geographies and search aliases."""

import hashlib
import json
import re
from dataclasses import dataclass, replace
from pathlib import Path

from .models import STATES, Record, SmartSearch, SparseSearch, folded

DATA = json.loads(Path(__file__).with_name("florida_geography.json").read_text(encoding="utf-8"))
VERSION = DATA["version"]
CROSSWALK_SHA256 = "b7167372513a90f3452472a7ac116aab1a9d31ff9af22792e743b2cc3ff52785"
if hashlib.sha256(json.dumps(DATA, sort_keys=True, separators=(",", ":")).encode()).hexdigest() != CROSSWALK_SHA256:
    raise RuntimeError("The pinned Florida crosswalk did not match its release digest.")
# Boca Grande is a Lee County postal locality, not a Census municipality in the pinned place layer.
# https://www.leegov.com/parks/Documents/CompleteLeeCoParksMapbook2013.pdf
DATA["places"].append(("lee-postal-33921", "Boca Grande", ["12071"], ["33921"]))
DATA["postal_counties"].setdefault("33921", ["12071"])
AMBIGUOUS_ALIASES = {"boca": ("Boca Raton", "Boca Grande")}
ALIASES = {"ft lauderdale": "fort lauderdale", "ft myers": "fort myers", "st petersburg": "st. petersburg",
           "saint petersburg": "st. petersburg", "st augustine": "st. augustine", "saint augustine": "st. augustine",
           "st cloud": "st. cloud", "ft pierce": "fort pierce", "saint cloud": "st. cloud",
           "st pete": "st. petersburg", "west palm": "west palm beach", "ft walton beach": "fort walton beach",
           "saint augustine beach": "st. augustine beach", "st pete beach": "st. pete beach",
           "boynton": "boynton beach", "boca": "boca raton", "delray": "delray beach",
           "lauderdale": "fort lauderdale", "fll": "fort lauderdale", "wpb": "west palm beach",
           "jax": "jacksonville", "jax beach": "jacksonville beach", "jville": "jacksonville",
           "ft laud": "fort lauderdale", "st aug": "st. augustine", "st lucie": "port st. lucie",
           "port st lucie": "port st. lucie", "psl": "port st. lucie", "pcola": "pensacola",
           "tally": "tallahassee", "daytona": "daytona beach", "pcb": "panama city beach",
           "deerfield": "deerfield beach", "hallandale": "hallandale beach", "pompano": "pompano beach",
           "new smyrna": "new smyrna beach", "np richey": "new port richey", "merritt is": "merritt island",
           "ft lauderdale beach": "fort lauderdale"}
# Miami neighborhood GIS and the Miami-Dade District 5 city description. These
# are parent-city search hints, never a determination of neighborhood boundaries.
NEIGHBORHOODS = {
    "west boca": "Boca Raton", "west boca raton": "Boca Raton",
    "brickell": "Miami", "little havana": "Miami", "wynwood": "Miami", "little haiti": "Miami",
    "overtown": "Miami", "coconut grove": "Miami", "south beach": "Miami Beach",
    "design district": "Miami", "allapattah": "Miami", "miami design district": "Miami",
    "las olas": "Fort Lauderdale", "flagler village": "Fort Lauderdale",
    "northwood village": "West Palm Beach", "clematis": "West Palm Beach",
    "mizner park": "Boca Raton", "ybor city": "Tampa", "hyde park tampa": "Tampa",
    "lake nona": "Orlando", "college park orlando": "Orlando",
    "riverside jacksonville": "Jacksonville", "san marco jacksonville": "Jacksonville",
}

BOYNTON_POSTAL_HINTS = ("33424", "33425", "33426", "33435", "33436", "33437")

def alias_choices(value, county="", zip_code="", state=""):
    if state and state != "FL":
        return ()
    preferred = AMBIGUOUS_ALIASES.get(folded(value), ())
    return tuple((name, code, DATA["counties"][code]) for selected in preferred
                 for _, name, codes, zips in DATA["places"] if name == selected
                 for code in codes if county_matches(county, code, DATA["counties"][code])
                 and (not zip_code or zip_code in zips))


def place_key(value: str) -> str:
    key = folded(value)
    return ALIASES.get(key.replace(".", ""), key)


# Use longest phrases first so Palm Beach never overrides West Palm Beach.
_CITY_KEYS = {name.casefold().replace(".", ""): name for _, name, _, _ in DATA["places"]}
_CITY_KEYS.update({alias: _CITY_KEYS[canonical.replace(".", "")] for alias, canonical in ALIASES.items()
                   if canonical.replace(".", "") in _CITY_KEYS})
_CITY_KEYS.update({name: name.title() for name in NEIGHBORHOODS})
_COUNTY_KEYS = {f"{name.casefold()} county": name for name in DATA["counties"].values()}
_COUNTY_KEYS.update({"dade county": "Miami-Dade", "miami dade county": "Miami-Dade", "pbc": "Palm Beach"})
_PLACE_PHRASE = re.compile(r"(?<![\w@-])(?:" + "|".join(
    re.escape(key).replace(r"\ ", r"[\s,-]+").replace(r"\.", r"\.?")
    for key in sorted({*_CITY_KEYS, *_COUNTY_KEYS}, key=lambda item: (-len(item), item))
) + r")(?![\w.-])", re.I)


def research_places(value: str):
    """Yield original text spans with normalized Florida place or county hints."""
    # Keep offsets from the operator's input while accepting St./Ft. abbreviations.
    scrubbed = re.sub(r"(?i)\b(st|ft)\.(?=\s)", r"\1 ", value)
    for match in _PLACE_PHRASE.finditer(scrubbed):
        key = " ".join(re.split(r"[\s,-]+", match.group().casefold()))
        if key in _COUNTY_KEYS:
            yield match.span(), "", _COUNTY_KEYS[key]
        else:
            city = _CITY_KEYS.get(key, _CITY_KEYS.get(match.group().casefold()))
            if city:
                yield match.span(), city, ""

def county_key(value: str) -> str:
    key = folded(value).replace("-", " ").replace(".", "").removesuffix(" county")
    return {"dade": "miami dade", "saint johns": "st johns", "saint lucie": "st lucie"}.get(key, key)


def county_matches(value: str, code: str, name: str) -> bool:
    return not value or value in {code, code[2:]} or county_key(value) == county_key(name)


# The DOR numbering predates the Miami-Dade rename. See the Florida DOR NAL
# User's Guide, Field 1 (CO_NO). Census FIPS and DOR numbers are distinct.
DOR_COUNTIES = {
    county_key(name): number for number, name in enumerate(sorted(
        DATA["counties"].values(), key=lambda name: {"Miami-Dade": "Dade", "St. Johns": "Saint Johns",
                                                     "St. Lucie": "Saint Lucie"}.get(name, name).casefold()
    ), start=11)
}

CLERK_DIRECTORY = "https://www.flclerks.com/page/PublicRecords"
CLERK_PORTALS = {
    "12009": "https://www.brevardclerk.us/", "12011": "https://www.browardclerk.org/",
    "12031": "https://www.duvalclerk.com/", "12057": "https://www.hillsclerk.com/",
    "12071": "https://www.leeclerk.org/", "12086": "https://www.miamidadeclerk.gov/",
    "12095": "https://www.occompt.com/", "12099": "https://www.mypalmbeachclerk.com/",
    "12103": "https://www.mypinellasclerk.gov/", "12105": "https://www.polkcountyclerk.net/",
    "12127": "https://www.clerk.org/",
}


@dataclass(frozen=True)
class Place:
    name: str
    fips: str
    county: str
    zip_code: str
    zctas: tuple[str, ...]
    state: str = "FL"
    neighborhood: str = ""
    county_options: tuple[str, ...] = ()
    postal_status: str = ""

    @property
    def scoped(self) -> bool:
        return bool(self.state or self.name or self.county or self.zip_code)

    def match(self, record: Record, *, role: str) -> int:
        if self.state and record.state.upper() != self.state:
            return 0
        if self.name and place_key(record.city) != place_key(self.name):
            return 0
        if self.zip_code and record.zip_code != self.zip_code:
            return 0
        if self.fips and record.zip_code and record.zip_code in DATA["postal_counties"]:
            if self.fips not in DATA["postal_counties"][record.zip_code]:
                return 0
        # Parcel county describes the property and cannot be used for an owner's mailing locality.
        if self.county and role != "owner mailing" and record.county and county_key(record.county) != county_key(self.county):
            return 0
        if role == "parcel situs" and not record.county:
            return 0
        # A postal code spanning multiple counties cannot establish the county of a mailing or practice address.
        counties = DATA["postal_counties"].get(record.zip_code, [])
        if (self.fips and role != "parcel situs" and not (record.county and role != "owner mailing")
                and counties != [self.fips] and not single_county_city(record.city, self.fips)):
            return 0
        if self.county and not self.fips and (not record.county or role == "owner mailing"):
            return 0
        return 2 if record.zip_code and (record.zip_code == self.zip_code or record.zip_code in self.zctas) else 1


def single_county_city(city: str, fips: str) -> bool:
    return {code for _, name, counties, _ in DATA["places"] if place_key(name) == place_key(city)
            for code in counties} == {fips}


class LocalityError(ValueError):
    def __init__(self, message: str, options: tuple[str, ...] = ()):
        super().__init__(message)
        self.options = options


def florida_zip_scope(zip_code: str, county: str = "", *, neighborhood: str = "") -> Place:
    """Keep postal and geographic hints distinct from a verified delivery inventory."""
    mapped = tuple(sorted(DATA["postal_counties"].get(zip_code, ())))
    selected = tuple(code for code in mapped if county_matches(county, code, DATA["counties"][code]))
    if not mapped and county:
        selected = tuple(code for code, name in DATA["counties"].items() if county_matches(county, code, name))
    fips = selected[0] if len(selected) == 1 else ""
    postal = DATA["postal_context"].get(zip_code, {})
    status = "geographic context" if mapped and selected else "fallback"
    return Place("", fips, DATA["counties"].get(fips, ""), zip_code, (zip_code,), "FL",
                 neighborhood or postal.get("community", ""), mapped, status)


def locality(query: SparseSearch | SmartSearch) -> Place:
    if isinstance(query, SmartSearch):
        return smart_locality(query)
    if query.state and query.state != "FL":
        raise LocalityError("Sparse discovery uses the Florida crosswalk. Select FL for a Florida city.")
    if query.zip_code and query.zip_code not in DATA["postal_counties"]:
        return florida_zip_scope(query.zip_code, query.county)
    places = [
        (name, code, tuple(zips))
        for _, name, counties, zips in DATA["places"] if place_key(name) == place_key(query.city)
        for code in counties
        if county_matches(query.county, code, DATA["counties"][code])
        and (not query.zip_code or query.zip_code in zips and code in DATA["postal_counties"][query.zip_code])
    ]
    if not places:
        if query.zip_code and query.city and query.county and not any(
            place_key(name) == place_key(query.city) for _, name, _, _ in DATA["places"]
        ):
            raise LocalityError("This city is unrecognized. Clear the city to continue with the ZIP and county.")
        if query.zip_code:
            return florida_zip_scope(query.zip_code, query.county)
        raise LocalityError("City, county and ZIP do not identify a supported Florida locality. Check the Census place name or omit the ZIP.")
    options = tuple(sorted({f"{name}, {DATA['counties'][code]} County, FL ({code})" for name, code, _ in places}))
    if len(places) != 1 or query.zip_code and len(DATA["postal_counties"][query.zip_code]) > 1 and not query.county:
        if query.zip_code:
            return florida_zip_scope(query.zip_code, query.county)
        raise LocalityError("This place or ZIP spans possible jurisdictions. Enter the county name or FIPS to select the locality.", options)
    name, code, zips = places[0]
    return Place(name, code, DATA["counties"][code], query.zip_code, zips,
                 county_options=tuple(sorted(DATA["postal_counties"].get(query.zip_code, ()))),
                 postal_status="geographic context" if query.zip_code else "")


def smart_locality(query: SmartSearch) -> Place:
    city, county, state, zip_code = query.city, query.county, query.state, query.zip_code
    if query.locality:
        if city or county or state or zip_code:
            raise LocalityError("Use the combined locality or separate locality fields.")
        for part in (value.strip() for value in query.locality.split(",")):
            if part.upper() in STATES and not state:
                state = part.upper()
            elif re.fullmatch(r"12[0-9]{3}", part) and part in DATA["counties"] and not county:
                county = part
            elif re.fullmatch(r"[0-9]{5}", part) and not zip_code:
                zip_code = part
            elif part.casefold().endswith(" county") and not county:
                county = part
            elif part and not city:
                city = part
            else:
                raise LocalityError("Use a city, county, state or ZIP separated by commas.")
    if not county and not state and not zip_code and city and any(
        county_key(city) == county_key(name) for name in DATA["counties"].values()
    ) and not any(place_key(city) == place_key(name) for _, name, _, _ in DATA["places"]):
        city, county = "", city
    if state and state != "FL":
        return Place(city, "", county, zip_code, (), state)
    if not state and not county and zip_code and zip_code not in DATA["postal_counties"] and not ("32003" <= zip_code <= "34997"):
        return Place(city, "", "", zip_code, (), "")
    if not (city or county or zip_code):
        return Place("", "", "", "", (), state)
    if city:
        choices = alias_choices(city, county, zip_code, state)
        if len(choices) > 1 and zip_code:
            return florida_zip_scope(zip_code, county)
        if len(choices) > 1:
            raise LocalityError("Choose a county or enter the full locality.",
                                tuple(f"{name}, {label} County, FL ({code})" for name, code, label in choices))
        if choices:
            city, county, _ = choices[0]
        parent = NEIGHBORHOODS.get(folded(city))
        if place_key(parent or city) == "boynton beach" and zip_code in BOYNTON_POSTAL_HINTS:
            result = locality(SparseSearch(first_name="Lookup", city=parent or city, county=county, state="FL"))
            return replace(result, zip_code=zip_code, neighborhood=city if parent else "")
        result = locality(SparseSearch(first_name="Lookup", city=parent or city, county=county, state="FL", zip_code=zip_code))
        return replace(result, neighborhood=city) if parent else result
    if zip_code:
        return florida_zip_scope(zip_code, county)
    matches = [(code, name) for code, name in DATA["counties"].items()
               if county_matches(county, code, name)
               and (not zip_code or code in DATA["postal_counties"][zip_code])]
    if len(matches) > 1:
        raise LocalityError("This ZIP spans possible jurisdictions. Enter the county name or FIPS.",
                            tuple(f"{name} County, FL ({code})" for code, name in matches))
    if not matches:
        raise LocalityError("County and ZIP do not identify a supported Florida locality.")
    code, name = matches[0]
    zctas = tuple(zip5 for zip5, counties in DATA["postal_counties"].items() if code in counties)
    return Place("", code, name, zip_code, zctas)
