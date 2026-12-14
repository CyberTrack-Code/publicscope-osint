from __future__ import annotations

import asyncio
import csv
import hashlib
import io
import json
import os
import re
import time
import unicodedata
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import datetime, timezone
from html import unescape
from pathlib import Path
from urllib.parse import quote, urlencode, urlsplit
from xml.etree import ElementTree

from pydantic import ValidationError

from .geography import CLERK_DIRECTORY, CLERK_PORTALS, DATA, DOR_COUNTIES, Place, county_key, place_key
from .postal_address import street_parts
from .models import (COUNTY_NUMBERS, DEVELOPER_PROVIDERS, DISCOVERY_POLICY, Coverage, EvidenceField, IndexLead, Observation,
                     Provenance, Record, Search, SmartSearch, Source, folded, normalized, public_url)
from .record_policy import allowed_value, public_record
from .resolve import NICKNAMES, county_name, middle_conflicts, name_similarity, parts, smart_criteria
from .storage import Storage
from .transport import DISPATCH, Page, RegistryClient, UpstreamBlocked, UpstreamCapped, UpstreamError, UpstreamNotFound

SUNBIZ = "https://search.sunbiz.org"
PARCEL = "https://services9.arcgis.com/Gh9awoU677aKree0/ArcGIS/rest/services/Florida_Statewide_Cadastral/FeatureServer/0"
ORANGE_PARCEL = "https://vgispublic.ocpafl.org/server/rest/services/Nearby_Amenities_MIL1/MapServer/14"
MIAMI_PARCEL = "https://gisweb.miamidade.gov/arcgis/rest/services/MD_LandInformation/MapServer/24"
POLK_PARCEL = "https://gis.polkfl.gov/hosting/rest/services/Accela/APO_Layer_Map/MapServer/7"
PINELLAS_PARCEL = "https://maps.pinellas.gov/gis/rest/services/PublicWebGIS/Parcels/MapServer/1"
PALM_BEACH_PARCEL = "https://gis.pbcgov.org/hosting/rest/services/Parcels/PARCELS_DETAILS/MapServer/14"
PALM_BEACH_SITUS = "https://gis.pbcgov.org/hosting/rest/services/Parcels/PARCEL_Data/MapServer/7"
HILLSBOROUGH_PARCEL = "https://gisdextweb1.hillsboroughcounty.org/arcgis/rest/services/Accela_GIS/MapServer/1"
LEE_PARCEL = "https://gismapserver.leegov.com/gisserver910/rest/services/Layers/ParcelAddress/MapServer/0"
VOLUSIA_PARCEL = "https://maps5.vcgov.org/arcgis/rest/services/MarketAreaMap/MapServer/6"
CMS = "https://npiregistry.cms.hhs.gov"
FL_ELECTIONS = "https://dos.elections.myflorida.com"
GITHUB = "https://api.github.com"
DBPR = "https://www2.myfloridalicense.com"
OPEN_FEC = "https://api.open.fec.gov/v1/schedules/schedule_a/"
ORCID = "https://pub.orcid.org/v3.0/expanded-search"
COURTLISTENER = "https://www.courtlistener.com"
GDELT = "https://api.gdeltproject.org/api/v2/doc/doc"
MAX_ROWS = 12

CORPORATIONS = "Corporations"
PROPERTY = "Property"
LICENSES = "Licenses and identifiers"
FINANCE = "Campaign finance"
INDEXES = "Open indexes"


def text(value: object, limit=400) -> str:
    if not isinstance(value, (str, int, float)) or isinstance(value, bool):
        return ""
    return " ".join("".join(char if char.isprintable() else " " for char in str(value)).split())[:limit]


def entry(section: str, label: str, value, relation=None) -> EvidenceField | None:
    cleaned = text(value) if isinstance(value, str) else value
    if cleaned is None or cleaned == "" or not isinstance(cleaned, (str, int, float, bool)):
        return None
    return EvidenceField(section=section, label=label, value=cleaned, relation=relation)


def fields(section: str, pairs) -> tuple[EvidenceField, ...]:
    return tuple(item for label, value in pairs if (item := entry(section, label, value)) is not None)


def names(query: Search) -> tuple[str, str]:
    if isinstance(query, SmartSearch):
        return query.given, query.surname
    words = query.full_name.split()
    if not words:
        return "", ""
    surname, comma, rest = query.full_name.partition(",")
    if comma and rest.strip() and normalized(rest) not in {"jr", "sr", "ii", "iii", "iv"}:
        return rest.strip().split()[0], surname.strip()
    surname = words[-2].rstrip(",.") if normalized(words[-1]) in {"jr", "sr", "ii", "iii", "iv"} and len(words) > 2 else words[-1]
    return words[0].rstrip(",."), surname


def matching(query: Search, name: str) -> bool:
    if not query.full_name:
        return False
    first, last, _ = name_similarity(query.full_name, name)
    return first >= 0.79 and last >= 0.86


def surname_first(query: Search, name: str) -> str:
    words = name.split()
    if "," not in name and len(words) > 1 and not matching(query, name):
        return f"{words[0]}, {' '.join(words[1:])}"
    return name


def objects(items, *, limit=MAX_ROWS):
    if not isinstance(items, list):
        raise UpstreamError("The provider response did not contain the expected record list.")
    return [item for item in items[:limit] if isinstance(item, dict)]


def source(provider: str, page: Page, *, url=None, kind="official", record_id="") -> Source:
    return Source(provider=provider, url=url or page.url, record_id=str(record_id),
                  retrieval_url=page.url if url and url != page.url else None,
                  retrieved_at=page.retrieved_at, response_sha256=page.sha256, kind=kind)


async def edgar(client: RegistryClient, query: Search) -> list[Record]:
    # Form 3/4/5 reporting-owner names can be used as identity evidence. Issuer keyword is an explicit scope.
    keyword = normalized(query.keyword)
    if not keyword:
        return []
    index_page, ticker = None, ""
    if match := re.fullmatch(r"cik ([0-9]{1,10})", keyword):
        cik = match[1].zfill(10)
    else:
        index_page = await client.get("https://www.sec.gov/files/company_tickers.json")
        companies = [item for item in index_page.json().values() if isinstance(item, dict)]
        if not companies:
            raise UpstreamError("EDGAR returned an unrecognized issuer index.")
        exact = [item for item in companies
                 if keyword in (normalized(text(item.get("ticker"))), normalized(text(item.get("title"))))]
        companies = exact or [item for item in companies if len(keyword) >= 3 and
                              f" {keyword} " in f" {normalized(text(item.get('title')))} "]
        if not companies:
            return []
        if len(companies) != 1:
            raise UpstreamError("EDGAR lists multiple matching issuers. Enter an exact ticker or CIK.")
        cik = str(companies[0].get("cik_str", "")).zfill(10)
        ticker = text(companies[0].get("ticker"))
    if not re.fullmatch(r"0*[1-9][0-9]*", cik) or len(cik) != 10:
        raise UpstreamError("EDGAR returned an invalid issuer identifier.")
    if query.full_name:
        return await edgar_ownership(client, query, cik)
    page = await client.get(f"https://data.sec.gov/submissions/CIK{cik}.json")
    data = page.json()
    issuer = text(data.get("name"))
    if not issuer or str(data.get("cik")).zfill(10) != cik:
        raise UpstreamError("EDGAR returned an unrecognized issuer submission.")
    recent = (data.get("filings") or {}).get("recent") or {}
    reports = []
    for accession, form, date, document in zip(*(recent.get(key, [])[:5] for key in
            ("accessionNumber", "form", "filingDate", "primaryDocument"))):
        if not re.fullmatch(r"[0-9]{10}-[0-9]{2}-[0-9]{6}", str(accession)):
            continue
        url = f"https://www.sec.gov/Archives/edgar/data/{int(cik)}/{accession.replace('-', '')}/{accession}-index.htm"
        public_fields = fields("businesses", [("Issuer", issuer), ("Issuer CIK", cik), ("Filing form", form),
                                               ("Filing date", date), ("Accession number", accession),
                                               ("Primary document as filed", document), ("Issuer ticker", ticker)])
        reports.append(Record(key=f"edgar:{accession}", name=issuer, subject_kind="organization", stable_id=cik, fields=public_fields,
                              source=source("SEC EDGAR", page, url=url, record_id=accession),
                              field_sources={"Issuer ticker": source("SEC EDGAR", index_page)} if ticker and index_page else {}))
    return reports


async def edgar_ownership(client: RegistryClient, query: Search, cik: str, limit=3) -> list[Record]:
    page = await client.get(f"https://data.sec.gov/submissions/CIK{cik}.json")
    submission_source = source("SEC EDGAR", page)
    data = page.json()
    recent = (data.get("filings") or {}).get("recent") or {}
    forms = recent.get("form") or []
    accessions = recent.get("accessionNumber") or []
    files = recent.get("primaryDocument") or []
    dates = recent.get("filingDate") or []
    count = min(len(forms), len(accessions), len(files), len(dates), 100)
    records = []
    for i in [j for j in range(count) if forms[j] in {"3", "4", "5", "3/A", "4/A", "5/A"}][:limit]:
        accession, filename = accessions[i], str(files[i]).removeprefix("xslF345X03/").rsplit("/", 1)[-1]
        if not re.fullmatch(r"\d{10}-\d{2}-\d{6}", accession) or not re.fullmatch(r"[A-Za-z0-9_.-]+\.xml", filename):
            continue
        archive = f"https://www.sec.gov/Archives/edgar/data/{int(cik)}/{accession.replace('-', '')}/{filename}"
        filing = await client.get(archive)
        if b"<!DOCTYPE" in filing.body.upper():
            raise UpstreamError("EDGAR returned an unsupported XML declaration.")
        try:
            root = ElementTree.fromstring(filing.body)
        except ElementTree.ParseError:
            raise UpstreamError("EDGAR returned an unrecognized ownership form.") from None
        owners = root.findall("./reportingOwner")
        for owner in owners:
            reported = text(owner.findtext("./reportingOwnerId/rptOwnerName"))
            name = surname_first(query, reported)
            if not matching(query, name):
                continue
            owner_id = text(owner.findtext("./reportingOwnerId/rptOwnerCik"))
            reports = fields("businesses", [
                ("Issuer", root.findtext("./issuer/issuerName")), ("Filing form", forms[i]),
                ("Officer title", owner.findtext("./reportingOwnerRelationship/officerTitle")),
                ("Filing date", dates[i]), ("Accession number", accession), ("SEC reporting owner CIK", owner_id),
            ])
            co_filers = []
            for peer in owners:
                if peer is owner:
                    continue
                peer_name = text(peer.findtext("./reportingOwnerId/rptOwnerName"))
                if not peer_name:
                    continue
                officer = all(item.findtext("./reportingOwnerRelationship/isOfficer", "").strip().lower() in {"true", "1"}
                              for item in (owner, peer))
                co_filers.append(entry("relationships", "Co-officer on ownership filing" if officer else
                                      "Co-reporting owner on filing", peer_name, "co-officer" if officer else "co-filer"))
            records.append(Record(key=f"edgar:{accession}:{owner_id or len(records)}",
                                  source=source("SEC EDGAR", filing), name=name, reported_name=reported,
                                  stable_id=owner_id, fields=(*reports, *co_filers), field_sources={
                                      label: submission_source
                                      for label in ("Filing form", "Filing date", "Accession number")
                                  }))
    return records


def parse_parcels(page: Page, query: Search) -> list[Record]:
    data = page.json()
    county_lookup = {value: key.title().replace("Miami Dade", "Miami-Dade") for key, value in COUNTY_NUMBERS.items()}
    records = []
    for feature in objects(data.get("features")):
        row = feature.get("attributes")
        if not isinstance(row, dict):
            continue
        parcel_id = text(row.get("PARCEL_ID"))
        oid = row.get("OBJECTID")
        owner_names = [name.strip() for name in re.split(r"\s+&\s+", text(row.get("OWN_NAME"))) if name.strip()]
        if not parcel_id or not isinstance(oid, int):
            continue
        for index, reported in enumerate(owner_names):
            # DOR publishes last-name-first without a comma. Preserve it as an additional fact.
            display_name = surname_first(query, reported)
            if not matching(query, display_name):
                continue
            registry = source("Florida DOR · County parcel roll", page, url=f"{PARCEL}/{oid}?f=pjson")
            county = county_lookup.get(row.get("CO_NO"), "")
            props = fields("properties", [
                ("Parcel ID", parcel_id), ("Owner on tax roll", reported), ("Roll year", row.get("ASMNT_YR")),
                ("School assessed value (USD)", row.get("AV_SD")), ("Non-school assessed value (USD)", row.get("AV_NSD")),
                ("Homestead assessed value (USD)", row.get("AV_HMSTD")),
                ("Parcel situs", " ".join(filter(None, (text(row.get("PHY_ADDR1")), text(row.get("PHY_CITY")), text(row.get("PHY_ZIPCD")))))),
                ("Most recent recorded sale month", sale_month(row.get("SALE_YR1"), row.get("SALE_MO1"))),
                ("Earlier recorded sale month", sale_month(row.get("SALE_YR2"), row.get("SALE_MO2"))),
                ("Official records book", row.get("OR_BOOK1")), ("Official records page", row.get("OR_PAGE1")),
            ])
            related = tuple(entry("relationships", "Co-owner on tax roll", other, "co-owner")
                            for i, other in enumerate(owner_names) if i != index)
            address = " ".join(filter(None, (text(row.get("OWN_ADDR1")), text(row.get("OWN_ADDR2")))))
            records.append(Record(key=f"parcel:{oid}:{index}", source=registry, name=display_name,
                                  reported_name=reported,
                                  city=text(row.get("OWN_CITY")), county=county, state=text(row.get("OWN_STATE")),
                                  zip_code=text(row.get("OWN_ZIPCD")), address=address, address_kind="mailing",
                                  fields=(*props, *related)))
    return records


def sale_month(year, month) -> str:
    try:
        year, month = int(year or 0), int(month or 0)
    except (ValueError, TypeError):
        return ""
    if 1800 <= year <= 2100 and 1 <= month <= 12:
        return f"{year:04d}-{month:02d}"
    return ""


async def parcels(client: RegistryClient, query: Search) -> list[Record]:
    first, last = names(query)
    last, first = normalized(last).upper(), normalized(first)
    aliases = (first, NICKNAMES.get(first, first))
    county_label = county_name(query.county)
    # Broward publishes surname and given name separated by a comma without a space.
    separator = "," if county_label == "broward" else " "
    prefixes = tuple(dict.fromkeys(f"{last}{separator}{alias.upper()}" for alias in aliases))
    where = "(" + " OR ".join(f"OWN_NAME LIKE '{prefix}%'" for prefix in prefixes) + ")"
    county = COUNTY_NUMBERS.get(county_label)
    if county is not None:
        where = f"CO_NO={county} AND {where}"
    page = await client.get(f"{PARCEL}/query", params={
        "where": where, "outFields": "OBJECTID,PARCEL_ID,CO_NO,ASMNT_YR,AV_SD,AV_NSD,AV_HMSTD,OWN_NAME,OWN_ADDR1,OWN_ADDR2,OWN_CITY,OWN_STATE,OWN_ZIPCD,PHY_ADDR1,PHY_CITY,PHY_ZIPCD,SALE_YR1,SALE_MO1,SALE_YR2,SALE_MO2,OR_BOOK1,OR_PAGE1",
        "resultRecordCount": MAX_ROWS, "returnGeometry": "false", "f": "json",
    })
    return parse_parcels(page, query)


def parse_npi(page: Page, query: Search, place: Place | None = None, *, location_match=None) -> list[Record]:
    data = page.json()
    if data.get("Errors"):
        raise UpstreamError("CMS rejected the search parameters.")
    for_row = []
    for row in objects(data.get("results")):
        kind = row.get("enumeration_type")
        if kind != "NPI-1" and (location_match is None or kind != "NPI-2"):
            continue
        basic = row.get("basic") or {}
        name = (text(basic.get("organization_name")) if kind == "NPI-2" else
                " ".join(filter(None, (text(basic.get(key)) for key in ("first_name", "middle_name", "last_name")))))
        number = text(row.get("number"))
        if not re.fullmatch(r"\d{10}", number) or (not isinstance(query, SmartSearch) and not matching(query, name)):
            continue
        addresses = list(objects(row.get("addresses") or []))
        if location_match is not None:
            addresses.extend(objects(row.get("practiceLocations") or []))
        practice = next((item for item in addresses if (location_match(item) if location_match else item.get("address_purpose") == "LOCATION")
                         and (not place or (
                             (not place.name or place_key(text(item.get("city"))) == place_key(place.name))
                             and (not place.state or text(item.get("state")).upper() == place.state)
                             and (not place.zip_code or text(item.get("postal_code")).startswith(place.zip_code))
                         ))), None)
        if (place or location_match is not None) and practice is None:
            continue
        practice = practice or {}
        address = " ".join(filter(None, (text(practice.get("address_1")), text(practice.get("address_2")))))
        specialties = []
        for taxonomy in objects(row.get("taxonomies") or []):
            for title, value in (
                ("Reported taxonomy", taxonomy.get("desc")),
                ("Self-reported license number", taxonomy.get("license")),
                ("Self-reported license state", taxonomy.get("state")),
            ):
                if item := entry("licenses", title, value):
                    specialties.append(item)
        identifiers = fields("licenses", [
            ("National Provider Identifier", number), ("NPI registry status", {"A": "Active", "D": "Deactivated"}.get(basic.get("status"), basic.get("status"))),
            ("NPI enumeration date", basic.get("enumeration_date")), ("NPI last update", basic.get("last_updated")),
            ("Credential as reported", basic.get("credential")),
        ])
        for_row.append(Record(key=f"npi:{number}", source=source("CMS NPI Registry", page, record_id=number,
                              url=f"{CMS}/api/?version=2.1&number={number}"),
                              name=name, subject_kind="organization" if kind == "NPI-2" else "person",
                              city=text(practice.get("city")), state=text(practice.get("state")),
                              zip_code=text(practice.get("postal_code")), address=address,
                              address_kind="business", stable_id=number, fields=(*identifiers, *specialties)))
    return for_row


async def npi(client: RegistryClient, query: Search) -> list[Record]:
    first, last = names(query)
    params = npi_params(first, last, query.city, query.state, query.zip_code)
    page = await client.get(f"{CMS}/api/", params=params)
    return parse_npi(page, query)


def npi_params(first, last, city, state, zip_code, *, aliases=True):
    params = {"version": "2.1", "enumeration_type": "NPI-1", "limit": MAX_ROWS}
    if first:
        params.update(first_name=first, use_first_name_alias=str(aliases))
    params.update({key: value for key, value in (("last_name", last), ("city", city), ("state", state),
                                                ("postal_code", zip_code)) if value})
    if city or state or zip_code:
        params["address_purpose"] = "LOCATION"
    return params


async def smart_npi(client, query: SmartSearch, place: Place):
    if not (query.given or query.surname or re.fullmatch(r"[0-9]{10}", query.keyword)):
        return DiscoveryBatch(status="skipped", detail="Use a name or a ten-digit provider identifier.")
    params = npi_params(query.given, query.surname, place.name, place.state, place.zip_code,
                        aliases=not query.excluded_aliases)
    if re.fullmatch(r"[0-9]{10}", query.keyword):
        params["number"] = query.keyword
    page = await client.get(f"{CMS}/api/", params=params)
    rows = parse_npi(page, query, place)
    return batch([Observation(row, "practice", 1, row.key) for row in rows
                  if smart_criteria(query, row) and place.match(row, role="practice")],
                 capped=len(page.json()["results"]) >= MAX_ROWS)


async def npi_street_context(client, city, zip_code, street_keys):
    query = SmartSearch(city=city, state="FL", zip_code=zip_code, mode="live")
    params = {"version": "2.1", "state": "FL", "city": city, "postal_code": zip_code,
              "address_purpose": "LOCATION", "limit": MAX_ROWS}
    page = await client.get(f"{CMS}/api/", params=params)

    def match(address):
        line = " ".join(filter(None, (text(address.get("address_1")), text(address.get("address_2")))))
        return (address.get("address_purpose") == "LOCATION" and text(address.get("state")) == "FL"
                and place_key(text(address.get("city"))) == place_key(city)
                and text(address.get("postal_code"))[:5] == zip_code
                and (parsed := street_parts(line)) and parsed[0] in street_keys)

    rows = parse_npi(page, query, location_match=match)
    return batch([Observation(row, "practice", 2, row.key) for row in rows],
                 capped=len(page.json().get("results", [])) >= MAX_ROWS,
                 detail="Bounded ZIP and city practice search with exact street comparison on this workstation.")


def parse_dbpr(page: Page, query: Search, specialty: str) -> list[Record]:
    reports = []
    reader = csv.reader(io.StringIO(page.body.decode("windows-1252", errors="replace")))
    first = next(reader, [])
    if len(first) < 21 or not first[0].isdecimal():
        raise UpstreamError("DBPR returned an unrecognized public extract.")
    from itertools import chain
    for row in chain([first], reader):
        if len(row) < 21 or not matching(query, row[2]):
            continue
        number = text(row[20] or row[12])
        if not number:
            continue
        license_fields = fields("licenses", [
            ("DBPR occupation code", row[1]), ("DBPR license number", number),
            ("Specialty", specialty), ("Primary status code", row[13]), ("Secondary status code", row[14]),
            ("Original issue date", row[15]), ("Effective date", row[16]), ("Expiration date", row[17]),
            ("Doing business as", row[3]),
        ])
        address = " ".join(filter(None, (text(line) for line in row[5:8])))
        reports.append(Record(key=f"dbpr:{row[0]}:{number}", source=source("Florida DBPR", page),
                              name=text(row[2]), city=text(row[8]), state=text(row[9]), zip_code=text(row[10]),
                              address=address, address_kind="mailing", stable_id=f"{row[0]}:{number}", fields=license_fields))
        if len(reports) == MAX_ROWS:
            break
    return reports


async def dbpr(client: RegistryClient, query: Search) -> list[Record]:
    directory = f"{DBPR}/sto/file_download/extracts"
    name = normalized(query.keyword)
    if "electrical" in name or "electrician" in name:
        dataset, specialty = "lic08el.csv", "Electrical contractors"
    else:
        dataset, specialty = "lic48auc.csv", "Auctioneers"
    return await asyncio.to_thread(parse_dbpr, await client.get(f"{directory}/{dataset}"), query, specialty)


async def fec_page(client, name, state, city, zip_code, *, limit):
    key = os.environ.get("OPENFEC_API_KEY", "").strip() or "DEMO_KEY"
    params = {"contributor_name": name, "per_page": limit, "is_individual": "true"}
    params.update({field: value for field, value in (("contributor_state", state), ("contributor_city", city),
                                                      ("contributor_zip", zip_code)) if value})
    return await client.get(OPEN_FEC, params=params, headers={"X-Api-Key": key})


async def open_fec(client: RegistryClient, query: Search) -> list[Record]:
    page = await fec_page(client, query.full_name, query.state, query.city, query.zip_code, limit=MAX_ROWS)
    return parse_open_fec(page, query)


def parse_open_fec(page: Page, query: Search) -> list[Record]:
    records = []
    for row in objects(page.json().get("results")):
        reported, filing = text(row.get("contributor_name")), text(row.get("file_number"))
        name = surname_first(query, reported)
        item = text(row.get("sub_id"))
        if not matching(query, name) or not item.isdecimal() or not filing.isdecimal():
            continue
        original = source("Federal Election Commission", page, url=f"https://www.fec.gov/data/filings/?file_number={filing}")
        reports = fields("finance", [
            ("Contribution amount (USD)", row.get("contribution_receipt_amount")),
            ("Contribution date", row.get("contribution_receipt_date")), ("Filing ID", filing),
            ("FEC transaction ID", row.get("transaction_id")), ("Employer as filed", row.get("contributor_employer")),
            ("Occupation as filed", row.get("contributor_occupation")),
        ])
        records.append(Record(key=f"fec:{item}", source=original, name=name, reported_name=reported, city=text(row.get("contributor_city")),
                              state=text(row.get("contributor_state")), zip_code=text(row.get("contributor_zip")), fields=reports))
    return records


async def github(client: RegistryClient, query: Search) -> list[Record]:
    if query.handle:
        if not re.fullmatch(r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,38})", query.handle):
            return []
        page = await client.get(f"{GITHUB}/users/{query.handle}")
        row = page.json()
        if text(row.get("login")).casefold() != query.handle.casefold() or row.get("type") != "User":
            return []
        return [github_profile(page, row)]
    page = await client.get(f"{GITHUB}/search/users", params={"q": f'"{query.full_name}" in:fullname type:user', "per_page": 3})
    output = []
    for item in objects(page.json().get("items"), limit=3):
        login = text(item.get("login"))
        if not re.fullmatch(r"[A-Za-z\d][A-Za-z\d-]{0,38}", login) or item.get("type") != "User":
            continue
        try:
            profile = await client.get(f"{GITHUB}/users/{login}")
        except UpstreamNotFound:
            continue
        except UpstreamError:
            if output:
                break
            raise
        data = profile.json()
        name = text(data.get("name"))
        if not matching(query, name):
            continue
        if text(data.get("login")).casefold() == login.casefold() and data.get("type") == "User":
            output.append(github_profile(profile, data))
    return output


def optional_url(value: object) -> str:
    url = text(value, 800)
    try:
        return public_url(url)
    except ValueError:
        return ""


def profile_record(provider: str, page: Page, url: str, handle: str, name: str, *,
                   bio="", location="", website="", avatar="", links=(), extra=(), record_id="") -> Record:
    hashtags = tuple(dict.fromkeys(re.findall(r"(?<![\w#])#[\w]{1,60}\b", text(bio))))[:5]
    profile_facts = list(fields("indexes", [
        ("Public bio", bio), ("Self-reported location", location), *extra, *(("Published hashtag", tag) for tag in hashtags),
    ]))
    for label, value, relation in (
        ("Public handle", f"@{handle}" if handle else "", "public-handle"),
        ("Published website", optional_url(website), "published-website"),
        ("Public avatar URL", optional_url(avatar), "public-avatar"),
        *(("Published profile link", optional_url(link), "published-profile") for link in links),
    ):
        if fact := entry("indexes", label, value, relation):
            profile_facts.append(fact)
    identifier = hashlib.sha256(url.encode("utf-8")).hexdigest()[:24]
    return Record(
        key=f"profile:{provider}:{identifier}", source=source(provider, page, url=url, kind="open index",
                                                            record_id=record_id or handle or urlsplit(url).path.strip("/")),
        name=name or f"@{handle}", handle=handle, stable_id=handle if provider == "ORCID" else identifier,
        fields=tuple(profile_facts),
    )


def github_profile(page: Page, row: dict) -> Record:
    login = text(row.get("login"))
    return profile_record("GitHub public profiles", page, f"https://github.com/{login}", login,
                          text(row.get("name")), bio=row.get("bio"), location=row.get("location"),
                          website=row.get("blog"), avatar=row.get("avatar_url"), record_id=text(row.get("id")),
                          extra=(("GitHub username", login), ("Self-reported affiliation", row.get("company")),
                                 ("Profile created", row.get("created_at"))))


async def gravatar(client: RegistryClient, query: Search) -> list[Record]:
    page = await client.get(f"https://api.gravatar.com/v3/profiles/{query.handle}")
    row = page.json()
    profile_url = optional_url(row.get("profile_url"))
    parsed = urlsplit(profile_url)
    if (parsed.hostname not in {"gravatar.com", "www.gravatar.com"}
            or parsed.path.strip("/").casefold() != query.handle.casefold()):
        return []
    links = [item.get("url") for item in objects(row.get("verified_accounts") or [], limit=6)]
    return [profile_record("Gravatar", page, profile_url, parsed.path.strip("/"), text(row.get("display_name")),
                           bio=row.get("description"), location=row.get("location"),
                           website=row.get("website"),
                           avatar=row.get("avatar_url"), links=links)]


async def devto(client: RegistryClient, query: Search) -> list[Record]:
    page = await client.get("https://dev.to/api/users/by_username", params={"url": query.handle},
                            headers={"Accept": "application/json"})
    row = page.json()
    handle = text(row.get("username"))
    if handle.casefold() != query.handle.casefold():
        return []
    return [profile_record("DEV Community", page, f"https://dev.to/{handle}", handle, text(row.get("name")),
                           bio=row.get("summary"), location=row.get("location"), website=row.get("website_url"),
                           avatar=row.get("profile_image"))]


async def wiki_account(client: RegistryClient, query: Search, host: str, provider: str) -> list[Record]:
    page = await client.get(f"https://{host}/w/api.php", params={
        "action": "query", "list": "users", "ususers": query.handle, "format": "json", "formatversion": "2",
    })
    rows = objects((page.json().get("query") or {}).get("users"), limit=1)
    for row in rows:
        name = text(row.get("name"))
        if "missing" not in row and "invalid" not in row and name.replace(" ", "_").casefold() == query.handle.casefold():
            user_page = quote("User:" + name.replace(" ", "_"), safe=":")
            return [profile_record(provider, page, f"https://{host}/wiki/{user_page}", query.handle, "",
                                   extra=(("Account name as published", name),))]
    return []


async def wikipedia(client: RegistryClient, query: Search) -> list[Record]:
    if query.handle:
        return await wiki_account(client, query, "en.wikipedia.org", "Wikipedia")
    page = await client.get("https://en.wikipedia.org/w/api.php", params={
        "action": "query", "prop": "pageprops|info", "inprop": "url", "titles": query.full_name,
        "format": "json", "formatversion": "2",
    })
    rows = objects((page.json().get("query") or {}).get("pages"), limit=1)
    for row in rows:
        title = text(row.get("title"))
        props = row.get("pageprops") or {}
        url = optional_url(row.get("canonicalurl"))
        if row.get("ns") == 0 and "missing" not in row and normalized(title) == normalized(query.full_name) \
                and urlsplit(url).hostname == "en.wikipedia.org" and "disambiguation" not in props:
            return [profile_record("Wikipedia", page, url, "", title, record_id=text(row.get("pageid")),
                                   extra=(("Exact article title", title),))]
    return []


async def wikidata(client: RegistryClient, query: Search) -> list[Record]:
    if query.handle:
        return await wiki_account(client, query, "www.wikidata.org", "Wikidata")
    page = await client.get("https://www.wikidata.org/w/api.php", params={
        "action": "wbsearchentities", "search": query.full_name, "language": "en", "limit": 5, "format": "json",
    })
    output = []
    for row in objects(page.json().get("search"), limit=5):
        name, identifier = text(row.get("label")), text(row.get("id"))
        if re.fullmatch(r"Q[1-9][0-9]*", identifier) and normalized(name) == normalized(query.full_name):
            output.append(profile_record("Wikidata", page, f"https://www.wikidata.org/wiki/{identifier}",
                                         "", name, extra=(("Wikidata item", identifier), ("Item description", row.get("description")))))
    return output


def parse_orcid(page: Page, query: Search) -> list[Record]:
    data = page.json()
    rows = data.get("expanded-result")
    if rows is None and data.get("num-found") == 0:
        return []
    output = []
    for row in objects(rows):
        identifier = text(row.get("orcid-id"))
        if not re.fullmatch(r"[0-9]{4}(?:-[0-9]{4}){2}-[0-9]{3}[0-9X]", identifier):
            continue
        given, family = text(row.get("given-names")), text(row.get("family-names"))
        credited = text(row.get("credit-name"))
        name = f"{given} {family}" if given and family else credited
        if isinstance(query, SmartSearch):
            if not name or query.given and folded(given) not in set(map(folded, query.variants())) \
                    or query.surname and folded(family) != folded(query.surname):
                continue
        elif not matching(query, name):
            continue
        affiliations = row.get("institution-name")
        institutions = affiliations[:6] if isinstance(affiliations, list) else []
        public_fields = fields("indexes", [
            ("ORCID iD", identifier), ("Credit name as reported", credited),
            *(("Self-reported institution", item) for item in institutions if isinstance(item, str)),
        ])
        output.append(Record(key=f"orcid:{identifier}", name=name, stable_id=identifier, fields=public_fields,
                             source=source("ORCID", page, url=f"https://orcid.org/{identifier}", kind="open index", record_id=identifier)))
    return output


async def orcid(client: RegistryClient, query: Search) -> list[Record]:
    headers = {"Accept": "application/vnd.orcid+json"}
    if re.fullmatch(r"[0-9]{4}(?:-[0-9]{4}){2}-[0-9]{3}[0-9Xx]", query.handle):
        identifier = query.handle.upper()
        page = await client.get(f"https://pub.orcid.org/v3.0/{identifier}/person", headers=headers)
        row = page.json()
        name = row.get("name") or {}
        given = text((name.get("given-names") or {}).get("value"))
        family = text((name.get("family-name") or {}).get("value"))
        bio = text((row.get("biography") or {}).get("content"))
        return [profile_record("ORCID", page, "https://orcid.org/" + identifier, identifier,
                               " ".join(filter(None, (given, family))), bio=bio, extra=(("ORCID iD", identifier),))]
    first, last = names(query)
    if not (first or last):
        return []
    page = await client.get(ORCID, headers=headers, params={
        "q": " AND ".join(f'{field}:"{value}"' for field, value in (("given-names", first), ("family-name", last)) if value),
        "rows": MAX_ROWS,
    })
    return parse_orcid(page, query)


def parse_courtlistener(page: Page, query: Search) -> list[Record]:
    output = []
    for row in objects(page.json().get("results")):
        identifier = row.get("docket_id")
        caption, number = text(row.get("caseName")), text(row.get("docketNumber"))
        if not isinstance(identifier, int) or identifier <= 0 or not re.search(r"\bcv[-: ]", number, re.I):
            continue
        parties = re.split(r"\s+v(?:\.|s\.?)?\s+", caption, maxsplit=1, flags=re.I)
        for name in parties if len(parties) == 2 else ():
            name = re.sub(r",?\s+et al\.?$", "", name, flags=re.I)
            first, last, _ = name_similarity(query.full_name, name)
            expected_middle = normalized(query.middle) or parts(query.full_name)[1]
            if first != 1 or last != 1 or middle_conflicts(expected_middle, parts(name)[1]):
                continue
            public_fields = fields("indexes", [
                ("Civil docket caption", caption), ("Docket number", number),
                ("Court as listed", row.get("court_citation_string") or row.get("court")),
                ("Docket filing date", row.get("dateFiled")),
            ])
            direct = f"{COURTLISTENER}/docket/{identifier}/"
            output.append(Record(key=f"courtlistener:{identifier}", source=source("CourtListener", page, url=direct,
                                 kind="open index", record_id=identifier),
                                 name=name, fields=public_fields))
            break
    return output


async def courtlistener(client: RegistryClient, query: Search) -> list[Record]:
    headers = {"Accept": "application/json"}
    page = await client.get(f"{COURTLISTENER}/api/rest/v4/search/", headers=headers, params={
        "type": "d", "q": "caseName:" + index_terms(query.full_name), "page_size": MAX_ROWS,
    })
    return parse_courtlistener(page, query)


@dataclass(frozen=True)
class Provider:
    name: str
    family: str
    url: str
    search: Callable[[RegistryClient, Search], Awaitable[list[Record]]] | None = None
    limitation: str = ""
    handles: bool = False
    handle_required: bool = False


PROVIDERS = (
    Provider("Florida Sunbiz", CORPORATIONS, SUNBIZ + "/Inquiry/CorporationSearch/ByOfficerOrRegisteredAgent",
             limitation="Open the official officer or registered agent lookup in your browser."),
    Provider("SEC EDGAR", CORPORATIONS, "https://www.sec.gov/edgar/search/", edgar),
    Provider("Florida DOR · County parcel roll", PROPERTY, PARCEL, parcels),
    Provider("CMS NPI Registry", LICENSES, CMS + "/search", npi),
    Provider("Florida DBPR", LICENSES, "https://www.myfloridalicense.com/portalsearches/VerifyLicensee", dbpr),
    Provider("FAA Airmen Certification", LICENSES, "https://www.faa.gov/licenses_certificates/airmen_certification/releasable_airmen_download",
             limitation="Open the official download. FAA omits certificate numbers and nonreleasable addresses."),
    Provider("FCC ULS", LICENSES, "https://www.fcc.gov/wireless/data/public-access-files-database-downloads",
             limitation="Open the official ULS public files in your browser."),
    Provider("Federal Election Commission", FINANCE, "https://www.fec.gov/data/receipts/individual-contributions/", open_fec),
    Provider("Florida Division of Elections", FINANCE, FL_ELECTIONS + "/campaign-finance/contributions/?vm=r",
             limitation="Open the official contribution search form in your browser."),
    Provider("GitHub public profiles", INDEXES, "https://github.com/search?type=users", github, handles=True),
    Provider("ORCID", INDEXES, "https://orcid.org/orcid-search/search", orcid, handles=True),
    Provider("CourtListener", INDEXES, "https://www.courtlistener.com/recap/", courtlistener),
    Provider("Gravatar", INDEXES, "https://gravatar.com/", gravatar, handles=True, handle_required=True),
    Provider("DEV Community", INDEXES, "https://dev.to/", devto, handles=True, handle_required=True),
    Provider("Wikipedia", INDEXES, "https://en.wikipedia.org/", wikipedia, handles=True),
    Provider("Wikidata", INDEXES, "https://www.wikidata.org/", wikidata, handles=True),
)


class Registries:
    def __init__(self, client: RegistryClient, storage: Storage, fixture: Path):
        self.client, self.storage = client, storage
        self.fixture = tuple(Record.model_validate(row) for row in json.loads(fixture.read_text(encoding="utf-8")))
        if any(record.source.kind != "synthetic fixture" for record in self.fixture):
            raise ValueError("Offline test data must be marked as synthetic.")

    async def lookup(self, query: Search) -> tuple[list[Record], list[Coverage]]:
        developer_labels = set(DEVELOPER_PROVIDERS.values())
        selected = DISCOVERY_SOURCES[query.handle_provider][0] if query.handle_provider else None
        providers = [provider for provider in PROVIDERS if provider.name == selected or
                     (selected is None and provider.name not in developer_labels)]
        labels = {provider.name for provider in providers}
        if query.mode == "offline":
            records = [record for record in self.fixture if (matching(query, record.name)
                       or query.handle and record.handle.casefold() == query.handle.casefold())
                       and record.source.provider in labels
                       and (not selected or record.handle.casefold() == query.handle.casefold())]
            coverage = [Coverage(provider=p.name, family=p.family, url=p.url, status="fixture",
                                 count=sum(record.source.provider == p.name for record in records),
                                 detail="Synthetic source citation. No network request.") for p in providers]
            return records, coverage
        if query.handle and selected is None:
            if not query.full_name:
                providers = [provider for provider in providers if provider.search is None]
            else:
                query = query.model_copy(update={"handle": ""})
        attempts = 0
        def charge(_url, _robots):
            nonlocal attempts
            if attempts >= 40:
                raise UpstreamCapped("The live search exhausted its 40-attempt budget.")
            attempts += 1
        boundary = DISPATCH.set(charge)
        try:
            results = await asyncio.gather(*(self._lookup_provider(provider, query) for provider in providers))
        finally:
            DISPATCH.reset(boundary)
        return list({record.key: record for batch, _ in results for record in batch}.values()), [status for _, status in results]

    async def _lookup_provider(self, provider: Provider, query: Search) -> tuple[list[Record], Coverage]:
        base = {"provider": provider.name, "family": provider.family, "url": provider.url}
        if provider.search is None:
            return [], Coverage(**base, status="manual", detail=provider.limitation)
        if provider.search is open_fec:
            return [], Coverage(**base, status="manual", detail="Use the purpose-scoped discovery workflow for Schedule A.")
        if provider.handle_required and not query.handle:
            return [], Coverage(**base, status="skipped", detail="Enter a public handle for this lookup.")
        if not query.full_name and (not provider.handles or (
            provider.search is orcid and not re.fullmatch(r"[0-9]{4}(?:-[0-9]{4}){2}-[0-9]{3}[0-9Xx]", query.handle)
        )):
            return [], Coverage(**base, status="skipped", detail="This lookup needs a full name or a supported registry identifier.")
        if provider.search is edgar and not query.keyword:
            return [], Coverage(**base, status="skipped", detail="Enter the exact issuer name or ticker to search recent ownership forms.")
        if provider.search is parcels and (query.state not in ("", "FL") or county_name(query.county) not in COUNTY_NUMBERS):
            return [], Coverage(**base, status="manual", detail="Select a supported Florida county before parcel dispatch.")
        key = hashlib.sha256(("publicscope-1.3:" + provider.name + ":" + query.model_dump_json()).encode()).hexdigest()
        now = int(time.time())
        data = await asyncio.to_thread(self.storage.find_cache, key, now)
        if data and all([await self.client.cached_allowed(record.source.retrieval_url or record.source.url) for record in data]):
            return data, Coverage(**base, status="cached", count=len(data), detail="Original retrieval timestamps preserved.")
        try:
            async with asyncio.timeout(24):
                records = await provider.search(self.client, query)
        except UpstreamNotFound as error:
            return [], Coverage(**base, status="empty" if provider.handles else "unavailable", detail=str(error))
        except UpstreamBlocked as error:
            return [], Coverage(**base, status="blocked", detail=str(error))
        except (UpstreamError, TimeoutError, ValidationError, KeyError, TypeError, ValueError, AttributeError) as error:
            detail = str(error) if isinstance(error, UpstreamError) else (
                "The provider exceeded the search deadline." if isinstance(error, TimeoutError)
                else "The provider returned an unrecognized record format."
            )
            return [], Coverage(**base, status="unavailable", detail=detail)
        records = [clean for row in records if (clean := public_record(row))]
        if records:
            await asyncio.to_thread(self.storage.cache, key, int(time.time()), records)
        detail = "Bounded search of the available index."
        if provider.search is dbpr:
            detail = "Searches the auctioneer extract by default, or the electrical contractor extract with an electrical keyword."
        return records, Coverage(**base, status="ok" if records else "empty", count=len(records), detail=detail)


PARCEL_FIELDS = "OBJECTID,PARCEL_ID,OWN_NAME,PHY_ADDR1,PHY_CITY,PHY_ZIPCD,CO_NO,ASMNT_YR"
DISCOVERY_SOURCES = {
    "parcel": ("Florida DOR · County parcel roll", PROPERTY, PARCEL),
    "orange-parcel": ("Orange County Property Appraiser", PROPERTY, ORANGE_PARCEL),
    "miami-parcel": ("Miami-Dade County Property GIS", PROPERTY, MIAMI_PARCEL),
    "polk-parcel": ("Polk County Property GIS", PROPERTY, POLK_PARCEL),
    "pinellas-public-parcel": ("Pinellas County Property GIS", PROPERTY, PINELLAS_PARCEL),
    "palm-beach-parcel": ("Palm Beach County Property Appraiser", PROPERTY, PALM_BEACH_PARCEL),
    "hillsborough-parcel": ("Hillsborough County Property GIS", PROPERTY, HILLSBOROUGH_PARCEL),
    "lee-parcel": ("Lee County Property GIS", PROPERTY, LEE_PARCEL),
    "volusia-parcel": ("Volusia County Property GIS", PROPERTY, VOLUSIA_PARCEL),
    "dbpr": ("Florida DBPR", LICENSES, "https://www.myfloridalicense.com/portalsearches/VerifyLicensee"),
    "fec": ("Federal Election Commission", FINANCE, "https://www.fec.gov/data/receipts/individual-contributions/"),
    "sec": ("SEC EDGAR", CORPORATIONS, "https://www.sec.gov/edgar/search/"),
    "github": ("GitHub public profiles", INDEXES, "https://github.com/search?type=users"),
    "dev": ("DEV Community", INDEXES, "https://dev.to/"),
    "gravatar": ("Gravatar", INDEXES, "https://gravatar.com/"),
    "wikipedia": ("Wikipedia", INDEXES, "https://en.wikipedia.org/"),
    "wikidata": ("Wikidata", INDEXES, "https://www.wikidata.org/"),
    "orcid": ("ORCID", INDEXES, "https://orcid.org/orcid-search/search"),
    "court": ("CourtListener", INDEXES, "https://www.courtlistener.com/recap/"),
    "brave": ("Brave Search", INDEXES, "https://brave.com/search/api/"),
    "gdelt": ("GDELT Project news index", INDEXES, "https://www.gdeltproject.org/"),
    "index": ("Public web search", INDEXES, "https://www.google.com/search"),
    "candidate-selection": ("Candidate selection", "Local analysis",
                            "https://github.com/CyberTrack-Code/publicscope-osint/blob/main/PUBLICSCOPE_V6_MASTERPLAN.md"),
    "npi": ("CMS NPI Registry", LICENSES, CMS + "/search"),
    "sunbiz": ("Florida Sunbiz", CORPORATIONS, SUNBIZ + "/Inquiry/CorporationSearch/ByName"),
    "faa-airmen": ("FAA Airmen", LICENSES, "https://amsrvs.registry.faa.gov/airmeninquiry/"),
    "faa-aircraft": ("FAA Aircraft", LICENSES, "https://registry.faa.gov/aircraftinquiry/Search/NNumberInquiry"),
    "fcc": ("FCC ULS", LICENSES, "https://www.fcc.gov/wireless/universal-licensing-system"),
    "county-directory": ("Florida county property appraisers", PROPERTY,
                         "https://www.floridarevenue.com/property/Pages/LocalOfficials.aspx"),
}

COUNTY_PORTALS = {
    "12009": ("Brevard", "https://www.bcpao.us/"), "12011": ("Broward", "https://bcpa.net/"),
    "12031": ("Duval", "https://www.jacksonville.gov/departments/property-appraiser"),
    "12057": ("Hillsborough", "https://www.hcpafl.org/"), "12071": ("Lee", "https://www.leepa.org/"),
    "12086": ("Miami-Dade", "https://www.miamidade.gov/pa/"), "12095": ("Orange", "https://ocpaweb.ocpafl.org/"),
    "12099": ("Palm Beach", "https://pbcpao.gov/"), "12103": ("Pinellas", "https://www.pcpao.gov/quick-search"),
    "12105": ("Polk", "https://www.polkpa.org/"), "12127": ("Volusia", "https://vcpa.vcgov.org/"),
}
DISCOVERY_SOURCES.update({f"county-{code}": (f"{name} County Property Search", PROPERTY, url)
                          for code, (name, url) in COUNTY_PORTALS.items()})
DISCOVERY_SOURCES.update({
    "clerk-directory": ("Florida County Clerk Official Records", PROPERTY, CLERK_DIRECTORY),
    "dbpr-directory": ("DBPR license and trade records", LICENSES, "https://www2.myfloridalicense.com/instant-public-records/"),
    "fdacs-security": ("FDACS private security licensing", LICENSES,
                       "https://www.fdacs.gov/Business-Services/Private-Security/Search-for-a-Licensee"),
    "sunbiz-officer": ("Sunbiz officer and registered agent lookup", CORPORATIONS,
                       SUNBIZ + "/Inquiry/CorporationSearch/ByOfficerOrRegisteredAgent"),
})


@dataclass(frozen=True)
class SearchLane:
    key: str
    label: str
    url: str
    connectors: tuple[str, ...] = ()
    snapshots: tuple[str, ...] = ()
    availability: str = "on search"
    detail: str = "Eligible queries are checked through the publisher API."
    lookup: str = ""

    def matches(self, receipt):
        return (receipt.provider in self.snapshots or
                any(receipt.provider == DISCOVERY_SOURCES[key][0] for key in self.connectors))


SEARCH_LANES = (
    SearchLane("dbpr", "Florida DBPR (All 14 Regions + Trades)", DISCOVERY_SOURCES["dbpr-directory"][2],
               ("dbpr", "dbpr-directory"), ("Florida DBPR",), "sync",
               "Current regional and trade extracts are searched locally as they finish syncing.",
               DISCOVERY_SOURCES["dbpr"][2]),
    SearchLane("sunbiz", "Florida Sunbiz", "https://dos.fl.gov/sunbiz/other-services/data-downloads/quarterly-data/",
               ("sunbiz", "sunbiz-officer"), ("Florida Sunbiz",), "publisher access",
               "The bulk portal requires its published sign-in workflow.", DISCOVERY_SOURCES["sunbiz"][2]),
    SearchLane("faa-airmen", "FAA Airmen", DISCOVERY_SOURCES["faa-airmen"][2],
               ("faa-airmen",), ("FAA Airmen",), "sync", "Florida records from the FAA releasable airmen files.",
               DISCOVERY_SOURCES["faa-airmen"][2]),
    SearchLane("faa-aircraft", "FAA Aircraft", DISCOVERY_SOURCES["faa-aircraft"][2],
               ("faa-aircraft",), ("FAA Aircraft",), "sync", "Florida registrants from the FAA releasable aircraft file.",
               "https://registry.faa.gov/aircraftinquiry/Search/NameInquiry"),
    SearchLane("fcc", "FCC ULS", DISCOVERY_SOURCES["fcc"][2],
               ("fcc",), ("FCC ULS",), "sync", "Florida licensee records from the FCC amateur radio archive.",
               "https://wireless2.fcc.gov/UlsSearch/searchLicense.jsp"),
    SearchLane("cms", "CMS NPI / NPPES", DISCOVERY_SOURCES["npi"][2], ("npi",), ("CMS NPPES",),
               detail="The live NPI API and any current approved Florida NPPES snapshot.", lookup=DISCOVERY_SOURCES["npi"][2]),
    SearchLane("dor", "Florida DOR", "https://floridarevenue.com/property/Pages/DataPortal_RequestAssessmentRollGISData.aspx",
               (), ("Florida DOR",), "source review", "A current, redacted roll release and its schema must be reviewed for automation.",
               DISCOVERY_SOURCES["county-directory"][2]),
    SearchLane("bar", "The Florida Bar", "https://www.floridabar.org/about/faq/rec-request/",
               (), ("The Florida Bar",), "publisher request", "The Bar provides non-exempt membership extracts by request.",
               "https://www.floridabar.org/directories/find-mbr/"),
    SearchLane("mqa", "Florida Health MQA", "https://flhealthsource.gov/data-portal/",
               (), ("Florida Health MQA",), "publisher access", "The publisher's licensure download portal requires sign-in.",
               "https://mqa-internet.doh.state.fl.us/MQASearchServices/healthcareproviders/PractitionerProfileSearch"),
    SearchLane("fdacs", "Florida FDACS", "https://www.fdacs.gov/divisions-offices/licensing/statistical-reports",
               ("fdacs-security",), (), "source review", "The Chapter 493 bulk route needs permitted automated access and a reviewed schema.",
               DISCOVERY_SOURCES["fdacs-security"][2]),
    SearchLane("fec", "OpenFEC", DISCOVERY_SOURCES["fec"][2], ("fec",), (), "restricted",
               "Schedule A requires eligible noncommercial, non-solicitation use and publisher access.", DISCOVERY_SOURCES["fec"][2]),
    SearchLane("gdelt", "GDELT news", DISCOVERY_SOURCES["gdelt"][2], ("gdelt",),
               lookup="https://api.gdeltproject.org/api/v2/summary/summary"),
    SearchLane("tavily", "Tavily", "https://docs.tavily.com/documentation/api-reference/endpoint/search",
               (), (), "restricted", "Enable Tavily with a saved public subject scope and a verified zero-charge account."),
    SearchLane("gis", "Florida property GIS", DISCOVERY_SOURCES["county-directory"][2],
               ("parcel", "orange-parcel", "miami-parcel", "polk-parcel", "pinellas-public-parcel",
                "palm-beach-parcel", "hillsborough-parcel", "lee-parcel", "volusia-parcel", "county-directory",
                *(f"county-{code}" for code in COUNTY_PORTALS)),
               detail="The statewide layer and any supported county layer are checked for the query locality.",
               lookup=DISCOVERY_SOURCES["county-directory"][2]),
    SearchLane("sec", "SEC EDGAR", DISCOVERY_SOURCES["sec"][2], ("sec",), lookup=DISCOVERY_SOURCES["sec"][2]),
    SearchLane("court", "CourtListener", DISCOVERY_SOURCES["court"][2], ("court",), lookup=DISCOVERY_SOURCES["court"][2]),
    SearchLane("profiles", "Public Profile APIs", DISCOVERY_SOURCES["github"][2],
               ("github", "dev", "gravatar", "wikipedia", "wikidata", "orcid"),
               detail="Name indexes are checked by name. DEV Community and Gravatar use exact handles.",
               lookup=DISCOVERY_SOURCES["github"][2]),
)


def official_lookup(lane, query: SmartSearch, place: Place):
    url = lane.lookup
    if not url:
        return ""
    subject = query.person or " ".join(filter(None, (query.given, query.surname))) or query.keyword
    if lane.key in {"gis", "dor"}:
        if place.fips == "12099":
            return "https://pbcpao.gov/AdvSearch/AdvanceSearch"
        return COUNTY_PORTALS.get(place.fips, ("", url))[1]
    if lane.key == "sunbiz" and subject:
        owner = ", ".join(filter(None, (query.surname, query.given)))
        params = {"InquiryType": "OfficerRegisteredAgentName" if owner else "EntityName", "SearchTerm": owner or subject}
        return SUNBIZ + "/Inquiry/CorporationSearch/SearchResults?" + urlencode(params)
    if lane.key == "bar" and (query.given or query.surname):
        return url + "?" + urlencode({key: value for key, value in (
            ("fName", query.given), ("lName", query.surname), ("cName", place.name)) if value})
    if lane.key == "fdacs" and subject:
        if query.given or query.surname:
            return "https://licensing.fdacs.gov/access/individual.aspx"
        return "https://licensing.fdacs.gov/access/agency.aspx"
    if lane.key == "cms" and (query.given or query.surname or re.fullmatch(r"[0-9]{10}", query.keyword)):
        params = {"version": "2.1", "limit": 12}
        params.update({key: value for key, value in (
            ("first_name", query.given), ("last_name", query.surname), ("city", place.name),
            ("state", place.state), ("postal_code", place.zip_code)) if value})
        if not (query.given or query.surname):
            params = {"version": "2.1", "number": query.keyword}
        return CMS + "/api/?" + urlencode(params)
    if lane.key == "fec" and subject and query.fec_evaluation:
        params = {"contributor_name": subject}
        if place.state:
            params["contributor_state"] = place.state
        if place.name:
            params["contributor_city"] = place.name
        if place.zip_code:
            params["contributor_zip"] = place.zip_code
        return url + "?" + urlencode(params)
    if lane.key == "court" and subject:
        return COURTLISTENER + "/?" + urlencode({"type": "d", "q": "caseName:" + index_terms(subject)})
    if lane.key == "sec" and subject:
        return url + "?" + urlencode({"q": subject})
    if lane.key == "profiles" and (query.handle or subject):
        provider = query.handle_provider or "github"
        if provider == "github":
            params = {"type": "users", "q": query.handle or f'"{subject}" in:fullname'}
            return "https://github.com/search?" + urlencode(params)
        return DISCOVERY_SOURCES[provider][2]
    if lane.key == "faa-aircraft" and re.fullmatch(r"N[0-9][A-Z0-9]{0,4}", query.keyword.upper()):
        return DISCOVERY_SOURCES["faa-aircraft"][2]
    return url


def florida_county_directory():
    appraisers = DISCOVERY_SOURCES["county-directory"][2]
    return [{"fips": code, "county": name, "appraiser": COUNTY_PORTALS.get(code, ("", appraisers))[1],
             "clerk": CLERK_PORTALS.get(code, CLERK_DIRECTORY)}
            for code, name in sorted(DATA["counties"].items(), key=lambda row: row[1])]


def person_name(value: str, *, surname_leads=False) -> str:
    """Admit only a single structured person name; applicant organizations are omitted."""
    if not value or re.search(r"\b(?:LLC|LLP|INC|CORP|TRUST|ESTATE|COMPANY|COUNTY|LIMITED|LLLP|HOLDINGS|SERVICES|FOUNDATION|"
                              r"CITY OF|STATE OF|BOARD OF|DISTRICT|ASSOCIATION|CONDOMINIUM)\b|[&\d]", value, re.I):
        return ""
    if surname_leads and "," not in value:
        first, _, rest = value.partition(" ")
        value = f"{first}, {rest.strip()}" if rest.strip() else ""
    tokens = value.replace(",", " ").split()
    return value if 2 <= len(tokens) <= 7 and len(value) <= 100 else ""


def observed_given(value: str) -> str:
    ordered = value.split(",", 1)
    tail = ordered[-1] if len(ordered) == 2 and len(ordered[1].strip().split()) > 0 else value
    words = tail.split()
    return folded(words[0].strip(".")) if words else ""


def safe_street(value: str) -> str:
    if re.search(r"\b(exempt|redacted|confidential|withheld|protected)\b", value, re.I):
        return ""
    return value


@dataclass(frozen=True)
class DiscoveryBatch:
    observations: tuple[Observation, ...] = ()
    status: str = "empty"
    detail: str = ""
    leads: tuple[IndexLead, ...] = ()


def batch(rows, *, capped=False, cached=False, detail=""):
    rows = tuple(rows)
    return DiscoveryBatch(rows, "capped" if capped else "cached" if cached else "ok" if rows else "empty", detail)


async def sparse_parcels(client, store, place: Place, variants: tuple[str, ...], now: datetime):
    county = COUNTY_NUMBERS.get(county_name(place.county))
    if county is None:
        return DiscoveryBatch(status="manual", detail="No approved bounded parcel slice for this county.")
    # The county layer publishes an unstructured owner field. Query only an exact situs slice, then index locally.
    city = place.name.upper().replace("'", "''")
    if not re.fullmatch(r"[\w .''-]{1,64}", city):
        return DiscoveryBatch(status="manual", detail="The provider does not support safe exact lookup for this place.")
    where = f"CO_NO={county} AND PHY_CITY='{city}'"
    if place.zip_code:
        where += f" AND PHY_ZIPCD='{place.zip_code}'"
    cache_key = f"{county}:{place.name}:{place.zip_code}"
    selected = tuple(folded(value) for value in variants)
    cached = store.read_parcels(cache_key, selected, now.timestamp(), DISCOVERY_POLICY)
    if cached is not None and await client.cached_allowed(f"{PARCEL}/query"):
        found, capped = cached
        return batch([Observation(row, "parcel situs", 1, row.key, cached=True) for row in found],
                     capped=capped, cached=True, detail="Reused a bounded local slice with original retrieval timestamps.")
    owners = []
    more = False
    for offset in (0, 50):
        page = await client.get(f"{PARCEL}/query", params={"where": where, "outFields": PARCEL_FIELDS,
            "orderByFields": "OBJECTID ASC", "resultRecordCount": 50, "resultOffset": offset,
            "returnGeometry": "false", "f": "json"})
        payload = page.json()
        if not isinstance(payload.get("features"), list):
            raise UpstreamError("Parcel service rejected this bounded slice.")
        features = objects(payload["features"], limit=50)
        for feature in features:
            raw = feature.get("attributes") or {}
            oid, parcel = raw.get("OBJECTID"), text(raw.get("PARCEL_ID"))
            if type(oid) is not int or oid < 0 or not parcel or raw.get("CO_NO") != county:
                continue
            # Split only the publisher's explicit joint-owner delimiter.
            names = [person_name(name, surname_leads=True) for name in re.split(r"\s+&\s+", text(raw.get("OWN_NAME")))]
            reported_names = re.split(r"\s+&\s+", text(raw.get("OWN_NAME")))[:8]
            for index, name in enumerate(names[:8]):
                if not name:
                    continue
                values = fields("properties", [("Parcel ID", parcel), ("Roll year", raw.get("ASMNT_YR"))])
                peers = tuple(entry("relationships", "Co-owner on tax roll", peer, "co-owner")
                              for j, peer in enumerate(names[:8]) if peer and j != index)
                record = Record(key=f"parcel:{oid}:{index}", source=source(DISCOVERY_SOURCES['parcel'][0], page,
                                url=f"{PARCEL}/{oid}?f=pjson"), name=name, reported_name=reported_names[index].strip(),
                                city=text(raw.get("PHY_CITY")), county=place.county, state="FL", zip_code=text(raw.get("PHY_ZIPCD")),
                                address=safe_street(text(raw.get("PHY_ADDR1"))), address_kind="parcel", fields=(*values, *peers))
                if place.match(record, role="parcel situs"):
                    owners.append((observed_given(name), record))
        more = bool(payload.get("exceededTransferLimit")) or len(features) == 50
        if not more:
            break
    store.save_parcels(cache_key, DISCOVERY_POLICY, now.timestamp() + 900, more, owners[:800])
    return batch([Observation(row, "parcel situs", 1, row.key) for given, row in owners if given in selected],
                 capped=more, detail="County/city situs slice. Additional pages may contain other owners." if more else "")


async def sparse_dbpr(client, place, variants):
    records = []
    capped = False
    selected = {folded(value) for value in variants}
    for filename, specialty in (("lic48auc.csv", "Auctioneers"), ("lic08el.csv", "Electrical contractors")):
        page = await client.get(f"{DBPR}/sto/file_download/extracts/{filename}")
        rows = csv.reader(io.StringIO(page.body.decode("windows-1252", errors="replace")))
        count = 0
        for row in rows:
            if len(row) < 21 or not row[0].isdecimal():
                raise UpstreamError("DBPR returned an unrecognized public extract.")
            reported = text(row[2])
            name = person_name(reported)
            if not name or observed_given(name) not in selected:
                continue
            number = text(row[20] or row[12])
            if not number:
                continue
            if count >= 50:
                capped = True
                break
            origin = f"dbpr:{row[0]}:{number}"
            record = Record(key=origin, source=source(DISCOVERY_SOURCES['dbpr'][0], page), name=name,
                            reported_name=reported, city=text(row[8]), state=text(row[9]), zip_code=text(row[10]),
                            address=safe_street(" ".join(filter(None, (text(line) for line in row[5:8])))),
                            address_kind="mailing", stable_id=f"{row[0]}:{number}", fields=fields("licenses", [
                                ("DBPR license number", number), ("Specialty", specialty), ("Effective date", row[16]),
                                ("Expiration date", row[17]), ("Primary status code", row[13]),
                            ]))
            if place.match(record, role="owner mailing"):
                records.append(Observation(record, "owner mailing", 1, origin))
                count += 1
    return batch(records, capped=capped, detail="Selected auctioneer and electrical-contractor extracts only.")


async def sparse_fec(client, place, variants):
    if os.getenv("PUBLICSCOPE_FEC_EVALUATION") != "1" or not place.zip_code:
        return DiscoveryBatch(status="manual", detail="Schedule A evaluation requires an explicit ZIP and permitted evaluation mode.")
    records = []
    capped = len(variants) > 2
    for alias in variants[:2]:
        page = await fec_page(client, alias, "FL", "", place.zip_code, limit=50)
        payload = page.json()
        if not isinstance(payload.get("results"), list):
            raise UpstreamError("OpenFEC returned an unrecognized Schedule A response.")
        rows = objects(payload["results"], limit=50)
        capped |= len(rows) == 50
        for row in rows:
            item, filing = text(row.get("sub_id")), text(row.get("file_number"))
            reported = text(row.get("contributor_name"))
            name = person_name(reported, surname_leads=True)
            if not item.isdecimal() or not filing.isdecimal() or row.get("is_individual") is not True or not name:
                continue
            origin = f"fec:{item}"
            record = Record(key=origin, source=source(DISCOVERY_SOURCES['fec'][0], page,
                            url=f"https://www.fec.gov/data/filings/?file_number={filing}"), name=name, reported_name=reported,
                            city=text(row.get("contributor_city")), state=text(row.get("contributor_state")),
                            zip_code=text(row.get("contributor_zip")), fields=fields("finance", [
                                ("Contribution date", row.get("contribution_receipt_date")), ("FEC item", item),
                            ]))
            if observed_given(name) in {folded(v) for v in variants} and place.match(record, role="reported locality"):
                records.append(Observation(record, "reported locality", 1, origin, egress=False, export=False))
    return batch(records, capped=capped, detail="Evaluation only. FEC data stays local and is omitted from dossiers and pivots.")


async def sparse_edgar(client: RegistryClient, query: Search) -> list[Record]:
    url = "https://www.sec.gov/Archives/edgar/cik-lookup-data.txt"
    page = await client.get(url)
    if "html" in page.content_type:
        raise UpstreamError("SEC returned an unrecognized CIK list.")
    want = parts(query.full_name)
    found = set()
    valid = 0
    for line in io.StringIO(page.body.decode("latin-1")):
        line = line.rstrip("\r\n")
        match = re.fullmatch(r"(.+):([0-9]{10}):", line)
        if not match:
            continue
        valid += 1
        candidate = person_name(match[1], surname_leads=True)
        if candidate and parts(candidate) == want:
            found.add(match[2])
    if not valid:
        raise UpstreamError("SEC returned an unrecognized CIK list.")
    if len(found) > 1:
        raise UpstreamError("SEC lists multiple exact CIKs; use the official lookup to disambiguate.")
    return await edgar_ownership(client, query, next(iter(found)), limit=1) if found else []


def sql_literal(value: str) -> str:
    return value.upper().replace("'", "''").replace("%", "").replace("_", "")


SMART_PARCEL_FIELDS = ",".join((PARCEL_FIELDS, "OWN_ADDR1,OWN_ADDR2,OWN_CITY,OWN_STATE_,OWN_ZIPCD,PHY_ADDR2",
    "SALE_YR1,SALE_MO1,SALE_YR2,SALE_MO2,OR_BOOK1,OR_PAGE1,OR_BOOK2,OR_PAGE2,CLERK_NO1,CLERK_NO2,AV_HMSTD,JV_HMSTD"))
PARCEL_GEOMETRY = {"returnGeometry": "true", "outSR": 4326, "geometryPrecision": 5, "maxAllowableOffset": 0.00002}


def map_point(feature):
    geometry = feature.get("geometry") or {}
    if not isinstance(geometry, dict):
        return None
    centroid = feature.get("centroid") or geometry.get("centroid")
    if isinstance(centroid, dict):
        points = [(centroid.get("x"), centroid.get("y"))]
    else:
        rings = geometry.get("rings") or []
        if not isinstance(rings, list) or any(not isinstance(ring, list) for ring in rings):
            return None
        if sum(map(len, rings)) > 8000:
            return None
        points = [pair[:2] for ring in rings for pair in ring if isinstance(pair, list) and len(pair) >= 2]
    if not points or not all(type(x) in {int, float} and type(y) in {int, float} and -88 <= x <= -79 and 24 <= y <= 31.1
                             for x, y in points):
        return None
    west, east = min(pair[0] for pair in points), max(pair[0] for pair in points)
    south, north = min(pair[1] for pair in points), max(pair[1] for pair in points)
    if east - west > 0.1 or north - south > 0.1:
        return None
    return round((south + north) / 2, 5), round((west + east) / 2, 5)


async def same_street_parcels(client, county, city, street):
    code = DOR_COUNTIES[county_key(county)]
    terms = street.split()
    # Match the street name across expanded and abbreviated suffixes, then verify the whole label locally.
    direction = {"N", "S", "W", "E", "NE", "NW", "SE", "SW"}
    stem = terms[int(terms[0] in direction): -2 if terms[-1] in direction else -1]
    if not stem:
        return batch(())
    page = await client.get(f"{PARCEL}/query", params={
        "where": f"CO_NO={code} AND UPPER(PHY_CITY)='{sql_literal(city)}' AND UPPER(PHY_ADDR1) LIKE '% {' '.join(stem)} %'",
        "outFields": "OBJECTID,PARCEL_ID,PHY_ADDR1,PHY_CITY,CO_NO,SALE_YR1,OWN_NAME", "orderByFields": "OBJECTID ASC",
        "resultRecordCount": 25, "f": "json", **PARCEL_GEOMETRY,
    })
    data = page.json()
    features = arcgis_features(data, 25)
    rows = []
    for feature in features:
        raw = feature.get("attributes") or {}
        parcel, oid = text(raw.get("PARCEL_ID")), raw.get("OBJECTID")
        street_text = safe_street(text(raw.get("PHY_ADDR1")))
        if (type(oid) is not int or oid < 0 or not parcel or raw.get("CO_NO") != code
                or place_key(text(raw.get("PHY_CITY"))) != place_key(city)
                or not (parsed := street_parts(street_text)) or parsed[1] != street):
            continue
        year = text(raw.get("SALE_YR1"))
        values = fields("properties", [("Parcel ID", parcel), ("Situs street name", street),
                                       ("Owner on tax roll", safe_street(text(raw.get("OWN_NAME")))),
                                       ("Deed year", year if re.fullmatch(r"(?:19|20)\d{2}", year) else "")])
        record = Record(key=f"parcel-context:{oid}", name=parcel, subject_kind="parcel", state="FL", county=county,
                        source=source(DISCOVERY_SOURCES["parcel"][0], page, url=f"{PARCEL}/{oid}?f=pjson", record_id=oid),
                        fields=values)
        rows.append(Observation(record, "parcel context", 2, record.key, parcel_point=map_point(feature)))
    return batch(rows, capped=len(features) == 25 or bool(data.get("exceededTransferLimit")),
                 detail="Bounded same-street roll context. Owner fields are excluded.")


async def smart_parcels(client, query: SmartSearch, place: Place, *, pages=2) -> DiscoveryBatch:
    if place.state not in {"", "FL"}:
        return DiscoveryBatch(status="skipped", detail="The assessment roll covers Florida.")
    clauses = []
    if place.fips:
        clauses.append(f"CO_NO={DOR_COUNTIES[county_key(place.county)]}")
    if place.name:
        clauses.append(f"UPPER(PHY_CITY)='{sql_literal(place.name)}'")
    if place.zip_code:
        clauses.append(f"PHY_ZIPCD={int(place.zip_code)}")
    if query.surname:
        surname = sql_literal(query.surname)
        clauses.append(f"(UPPER(OWN_NAME) LIKE '{surname} %' OR UPPER(OWN_NAME) LIKE '{surname},%'"
                       f" OR UPPER(OWN_NAME) LIKE '% & {surname} %' OR UPPER(OWN_NAME) LIKE '% & {surname},%')")
    elif query.given and (place.fips or place.zip_code):
        possibilities = []
        for value in map(sql_literal, query.variants()):
            possibilities.extend(f"UPPER(OWN_NAME) LIKE '{pattern}'" for pattern in
                                 (f'% {value}', f'% {value} %', f'%,{value}', f'%,{value} %'))
        clauses.append("(" + " OR ".join(possibilities) + ")")
    if query.keyword:
        keyword = sql_literal(query.keyword)
        clauses.append("(" + " OR ".join(f"UPPER({field}) LIKE '%{keyword}%'" for field in
                       ("PHY_ADDR1", "OWN_NAME", "PARCEL_ID")) + ")")
    location_only = not (query.given or query.surname or query.keyword or query.handle) and bool(place.name or place.zip_code)
    if not (query.surname or query.keyword or query.given and (place.fips or place.zip_code) or location_only):
        return DiscoveryBatch(status="skipped", detail="Use a name, parcel, street, city or ZIP to scope the roll.")
    rows = []
    more = False
    for offset in range(0, 50 * (1 if location_only else pages), 50):
        page = await client.get(f"{PARCEL}/query", params={"where": " AND ".join(clauses), "outFields": SMART_PARCEL_FIELDS,
            "orderByFields": "OBJECTID ASC", "resultRecordCount": 50, "resultOffset": offset,
            "f": "json", **PARCEL_GEOMETRY})
        data = page.json()
        features = arcgis_features(data, 50)
        for feature in features:
            raw = feature.get("attributes") or {}
            parcel, oid, number = text(raw.get("PARCEL_ID")), raw.get("OBJECTID"), raw.get("CO_NO")
            county = next((name for name, code in DOR_COUNTIES.items() if code == number), "").title()
            if type(oid) is not int or not parcel or not county:
                continue
            reported = re.split(r"\s+&\s+", text(raw.get("OWN_NAME")))
            for index, label in enumerate(reported):
                person = person_name(label, surname_leads=True)
                name = person or (label if query.keyword or location_only else "")
                if not name or not safe_street(label):
                    continue
                values = fields("properties", [
                    ("Parcel ID", parcel), ("Roll year", raw.get("ASMNT_YR")), ("Owner on tax roll", label),
                    ("Homestead assessed value", raw.get("AV_HMSTD")), ("Homestead just value", raw.get("JV_HMSTD")),
                    *((f"{prefix} recorded sale month", sale_month(raw.get(f"SALE_YR{i}"), raw.get(f"SALE_MO{i}")))
                      for i, prefix in ((1, "Latest"), (2, "Earlier"))),
                    *((f"{prefix} deed instrument", text(raw.get(f"CLERK_NO{i}")))
                      for i, prefix in ((1, "Latest"), (2, "Earlier"))),
                    *((f"{prefix} official records book and page", "/".join((book, leaf)))
                      for i, prefix in ((1, "Latest"), (2, "Earlier"))
                      if (book := text(raw.get(f"OR_BOOK{i}"))) and (leaf := text(raw.get(f"OR_PAGE{i}")))),
                ])
                mailing = safe_street(", ".join(filter(None, (
                    " ".join(filter(None, (text(raw.get("OWN_ADDR1")), text(raw.get("OWN_ADDR2"))))),
                    *(text(raw.get(field)) for field in ("OWN_CITY", "OWN_STATE_", "OWN_ZIPCD"))))))
                peers = tuple(item for i, other in enumerate(reported) if i != index and safe_street(other)
                              if (item := entry("relationships", "Co-owner on tax roll", other, "co-owner")))
                record = Record(key=f"parcel:{oid}:{index}", source=source(DISCOVERY_SOURCES["parcel"][0], page,
                                url=f"{PARCEL}/{oid}?f=pjson", record_id=oid), name=name, reported_name=label,
                                subject_kind="person" if person else "organization",
                                state="FL", county=county, city=text(raw.get("PHY_CITY")), zip_code=text(raw.get("PHY_ZIPCD")),
                                address=safe_street(" ".join(filter(None, (text(raw.get(field))
                                                    for field in ("PHY_ADDR1", "PHY_ADDR2"))))), address_kind="parcel",
                                fields=(*values, *fields("addresses", [("Owner mailing address on roll", mailing)]), *peers))
                if smart_criteria(query, record) and place.match(record, role="parcel situs"):
                    rows.append(Observation(record, "parcel situs", 1, record.key, parcel_point=map_point(feature)))
        more = bool(data.get("exceededTransferLimit")) or len(features) == 50
        if not more:
            break
    return batch(rows[:50], capped=more or len(rows) > 50,
                 detail="County-submitted assessment roll. Sales and instrument references are limited to the fields published.")


async def orange_parcels(client, query: SmartSearch, place: Place) -> DiscoveryBatch:
    keyword = sql_literal(query.keyword)
    clauses = [f"(UPPER(SITUS) LIKE '%{keyword}%' OR UPPER(PARCEL)='{keyword}')"]
    if place.name:
        clauses.append(f"UPPER(SITUS_CITY)='{sql_literal(place.name)}'")
    if place.zip_code:
        clauses.append(f"SITUS_ZIP='{place.zip_code}'")
    page = await client.get(ORANGE_PARCEL + "/query", params={"where": " AND ".join(clauses),
        "outFields": "OBJECTID,PARCEL,SITUS,SITUS_CITY,SITUS_ZIP,DEEDED_SQFT", "returnGeometry": "false",
        "orderByFields": "OBJECTID ASC", "resultRecordCount": 25, "f": "json"})
    data = page.json()
    features = objects(data.get("features"), limit=25)
    records = []
    for feature in features:
        row = feature.get("attributes") or {}
        identifier, oid = text(row.get("PARCEL")), row.get("OBJECTID")
        if not identifier or type(oid) is not int:
            continue
        record = Record(key=f"orange-parcel:{oid}", name=identifier, subject_kind="parcel",
                        source=source("Orange County Property Appraiser", page, url=f"{ORANGE_PARCEL}/{oid}?f=json"),
                        county="Orange", city=text(row.get("SITUS_CITY")), state="FL", zip_code=text(row.get("SITUS_ZIP")),
                        address=safe_street(text(row.get("SITUS"))), address_kind="parcel", fields=fields("properties", [
                            ("Parcel ID", identifier), ("Deeded area (sq ft)", row.get("DEEDED_SQFT")),
                        ]))
        if smart_criteria(query, record) and place.match(record, role="parcel situs"):
            records.append(Observation(record, "parcel situs", 1, record.key))
    return batch(records, capped=bool(data.get("exceededTransferLimit")) or len(features) == 25,
                 detail="Orange County publishes situs and parcel identifier for this layer.")


@dataclass(frozen=True)
class CountyLayer:
    provider: str
    parcel: str
    owners: tuple[str, ...]
    mailing: tuple[str, ...]
    street: tuple[str, ...]
    city: str
    zip_code: str
    year: str = ""
    object_id: str = "OBJECTID"
    street_search: str = ""
    protected: str = ""
    subdivision: str = ""
    homestead: str = ""
    sale_date: str = ""


COUNTY_LAYERS = {
    "12057": CountyLayer("hillsborough-parcel", "PIN", ("OWNER",), ("ADDR_1", "ADDR_2", "CITY", "STATE", "ZIP"),
                         ("SITE_ADDR",), "SITE_CITY", "SITE_ZIP", protected="acc_Protect"),
    "12071": CountyLayer("lee-parcel", "STRAP", ("O_NAME",), ("O_ADDR1", "O_ADDR2", "O_CITY", "O_STATE", "O_ZIP"),
                         ("SITEADDR",), "SITECITY", "SITEZIP", protected="HIDE_STRAP"),
    "12099": CountyLayer("palm-beach-parcel", "PARID", ("OWNER_NAME1", "OWNER_NAME2"),
                         ("PADDR1", "PADDR2", "PADDR3", "CITYNAME", "STATE", "ZIP1"),
                         ("SITE_ADDR_STR",), "MUNICIPALITY", "", protected="CONFID_FLG",
                         subdivision="SUBDIV_NAME", homestead="HMSTD_FLG", sale_date="SALE_DATE"),
    "12086": CountyLayer("miami-parcel", "FOLIO", ("TRUE_OWNER1", "TRUE_OWNER2", "TRUE_OWNER3"),
                         ("TRUE_MAILING_ADDR1", "TRUE_MAILING_ADDR2", "TRUE_MAILING_ADDR3", "TRUE_MAILING_CITY",
                          "TRUE_MAILING_STATE", "TRUE_MAILING_ZIP_CODE"), ("TRUE_SITE_ADDR",),
                         "TRUE_SITE_CITY", "TRUE_SITE_ZIP_CODE", "ASSESSMENT_YEAR_CUR", subdivision="SUBDIVISION"),
    "12105": CountyLayer("polk-parcel", "PARCELID", ("NAME",), ("MAIL_ADDR_1", "MAIL_ADDR_2", "MAIL_ADDR_3", "MAIL_ZIP"),
                         ("PROP_ADRNO", "PROP_ADRDIR", "PROP_ADRSTR", "PROP_ADRSUF", "PROP_UNITNO"),
                         "PROP_CITY", "PROP_ZIP", street_search="PROP_ADRSTR"),
    "12103": CountyLayer("pinellas-public-parcel", "PARCELID", ("OWNER1", "OWNER2"),
                         ("OWNADD_1", "OWNADD_2", "OWNCITY", "OWNSTATE", "OWNZIP"),
                         ("SITE_ADDRESS",), "SITE_CITY", "SITE_ZIP"),
    "12127": CountyLayer("volusia-parcel", "PARID", ("OWNER1", "OWNER2"),
                         ("MAILADDR1", "MAILADDR2", "MAILADDR3", "MAILCITY", "MAILSTATE", "MAILZIP"),
                         ("ADDRFULL",), "CITYNAME", "ZIP1"),
}


def arcgis_year(value):
    if type(value) not in {int, float} or not 0 < value < 4_102_444_800_000:
        return ""
    return str(datetime.fromtimestamp(value / 1000, timezone.utc).year)


async def subdivision_parcels(client, fips, subdivision):
    layer = COUNTY_LAYERS[fips]
    provider, _, endpoint = DISCOVERY_SOURCES[layer.provider]
    columns = (layer.object_id, layer.parcel, *layer.owners, *layer.street, layer.subdivision, layer.sale_date, layer.protected)
    page = await client.get(endpoint + "/query", params={
        "where": f"UPPER({layer.subdivision})='{sql_literal(subdivision)}'",
        "outFields": ",".join(filter(None, columns)), "resultRecordCount": 15,
        "orderByFields": f"{layer.object_id} ASC", "f": "json", **PARCEL_GEOMETRY,
    })
    data = page.json()
    features = arcgis_features(data, 15)
    rows = []
    for feature in features:
        raw = feature.get("attributes") or {}
        parcel, oid = text(raw.get(layer.parcel)), raw.get(layer.object_id)
        label = text(raw.get(layer.subdivision))
        if (not parcel or type(oid) is not int or oid < 0 or folded(label) != folded(subdivision)
                or layer.protected and (layer.protected not in raw or text(raw[layer.protected]).upper() not in {"", "N"})):
            continue
        street = street_parts(safe_street(" ".join(filter(None, (text(raw.get(field)) for field in layer.street)))))
        values = fields("properties", [("Parcel ID", parcel), ("Subdivision / plat", label),
                                       ("Owner on tax roll", " & ".join(value for field in layer.owners
                                                                       if (value := safe_street(text(raw.get(field))))),),
                                       ("Situs street name", street[1] if street else ""),
                                       ("Deed year", arcgis_year(raw.get(layer.sale_date)))])
        record = Record(key=f"{layer.provider}-context:{oid}", name=parcel, subject_kind="parcel", state="FL",
                        source=source(provider, page, url=f"{endpoint}/{oid}?f=json", record_id=oid), fields=values)
        rows.append(Observation(record, "subdivision context", 2, record.key, parcel_point=map_point(feature)))
    return batch(rows, capped=len(features) == 15 or bool(data.get("exceededTransferLimit")),
                 detail="Bounded subdivision roll context. Owner fields are excluded.")


def arcgis_features(data, limit):
    if not isinstance(data.get("features"), list):
        raise UpstreamError("The GIS provider returned an unsupported or denied query.")
    return objects(data["features"], limit=limit)


async def palm_beach_postal(client, parcels, place):
    if not parcels:
        return {}
    ids = ",".join(f"'{sql_literal(value)}'" for value in sorted(parcels))
    page = await client.get(PALM_BEACH_SITUS + "/query", params={
        "where": f"ZIP_CODE='{place.zip_code}' AND PARID IN ({ids})",
        "outFields": "OBJECTID,PARID,ZIP_CITY,ZIP_CODE", "returnGeometry": "false", "resultRecordCount": 50, "f": "json",
    })
    addresses = {}
    for feature in arcgis_features(page.json(), 50):
        row = feature.get("attributes") or {}
        oid, parcel = row.get("OBJECTID"), text(row.get("PARID"))
        if type(oid) is int and parcel in parcels and text(row.get("ZIP_CODE")) == place.zip_code:
            addresses.setdefault(parcel, (row, source(DISCOVERY_SOURCES["palm-beach-parcel"][0], page, record_id=oid,
                                                       url=f"{PALM_BEACH_SITUS}/{oid}?f=json")))
    return addresses


async def palm_beach_situs(client, parcel: str, place: Place) -> DiscoveryBatch:
    """Look up the county's distinct situs receipt by the PCN published on the owner layer."""
    page = await client.get(PALM_BEACH_SITUS + "/query", params={
        "where": f"PARID='{sql_literal(parcel)}'", "outFields": "OBJECTID,PARID,ZIP_CITY,ZIP_CODE",
        "returnGeometry": "false", "orderByFields": "OBJECTID ASC", "resultRecordCount": 5, "f": "json",
    })
    data = page.json()
    rows = []
    for feature in arcgis_features(data, 5):
        raw = feature.get("attributes") or {}
        oid = raw.get("OBJECTID")
        if type(oid) is not int or oid < 0 or text(raw.get("PARID")) != parcel:
            continue
        provider = DISCOVERY_SOURCES["palm-beach-parcel"][0]
        origin = source(provider, page, url=f"{PALM_BEACH_SITUS}/{oid}?f=json", record_id=oid)
        record = Record(key=f"palm-beach-situs:{oid}", source=origin, name=parcel, subject_kind="parcel",
                        city=text(raw.get("ZIP_CITY")), zip_code=text(raw.get("ZIP_CODE")), state="FL", county=place.county,
                        fields=fields("properties", [("Parcel ID", parcel)]))
        rows.append(Observation(record, "parcel postal situs", 1, record.key))
    return batch(rows, capped=len(rows) == 5 or bool(data.get("exceededTransferLimit")),
                 detail="Official county situs ZIP and postal city for the exact property control number.")


async def county_parcels(client, query: SmartSearch, place: Place) -> DiscoveryBatch:
    layer = COUNTY_LAYERS[place.fips]
    provider, _, endpoint = DISCOVERY_SOURCES[layer.provider]
    clauses = []
    if layer.protected:
        clauses.append(f"({layer.protected} IS NULL OR {layer.protected} IN ('N',' '))")
    postal_join = place.zip_code and not layer.zip_code
    postal_city = postal_join and place.name and place.zip_code not in place.zctas
    if place.name and not postal_city:
        clauses.append(f"UPPER({layer.city})='{sql_literal(place.name)}'")
    if place.zip_code and layer.zip_code:
        clauses.append(f"{layer.zip_code} LIKE '{place.zip_code}%'")
    if query.surname or query.given:
        tokens = (query.surname,) if query.surname else query.variants()
        clauses.append("(" + " OR ".join(f"UPPER({owner}) LIKE '%{sql_literal(token)}%'" for owner in layer.owners
                                        for token in tokens) + ")")
    if query.keyword:
        term = sql_literal(query.keyword)
        street = layer.street_search or layer.street[0]
        search = (layer.parcel, street, *layer.owners)
        # Whole street input is verified against the assembled street; query the street-name field by token.
        clauses.append("(" + " OR ".join(f"UPPER({field}) LIKE '%{term}%'" for field in search)
                       + (f" OR UPPER({street}) LIKE '%{term.split()[1]}%'" if len(layer.street) > 1
                          and len(term.split()) >= 2 and term.split()[0].isdigit() else "") + ")")
    if not (query.surname or query.given or query.keyword or place.name or place.zip_code) or (
            query.handle and not (query.surname or query.given or query.keyword)):
        return DiscoveryBatch(status="skipped", detail="Use a name, street, city, ZIP or parcel identifier.")
    columns = tuple(filter(None, (layer.object_id, layer.parcel, *layer.owners, *layer.street,
                                  layer.city, layer.zip_code, layer.protected, *layer.mailing,
                                  layer.subdivision, layer.homestead, layer.sale_date)))
    if layer.year:
        columns += (layer.year,)
    page = await client.get(endpoint + "/query", params={"where": " AND ".join(clauses) or "1=1", "outFields": ",".join(columns),
        "orderByFields": f"{layer.object_id} ASC", "resultRecordCount": 25, "f": "json", **PARCEL_GEOMETRY})
    data = page.json()
    features = arcgis_features(data, 25)
    postal = await palm_beach_postal(client, {value for feature in features
                   if (value := text((feature.get("attributes") or {}).get(layer.parcel)))}, place) if postal_join else {}
    records = []
    for feature in features:
        row = feature.get("attributes") or {}
        parcel, oid = text(row.get(layer.parcel)), row.get(layer.object_id)
        if (not parcel or type(oid) is not int or oid < 0 or postal_join and parcel not in postal
                or layer.protected and (layer.protected not in row or text(row[layer.protected]).upper() not in {"", "N"})):
            continue
        owners = [(column, text(row.get(column))) for column in layer.owners if safe_street(text(row.get(column)))]
        for slot, (column, label) in enumerate(owners or [("", "")]):
            canonical_name = person_name(label, surname_leads=True)
            if canonical_name and not smart_criteria(query.model_copy(update={"keyword": ""}),
                                                     Record(key="", source=source(provider, page), name=canonical_name)):
                canonical_name = person_name(label)
            name = canonical_name or label or parcel
            if not name:
                continue
            origin = source(provider, page, url=f"{endpoint}/{oid}?f=json", record_id=oid)
            properties = fields("properties", [("Parcel ID", parcel), ("Roll year", row.get(layer.year)),
                                                 ("Owner on tax roll", label), ("Subdivision / plat", row.get(layer.subdivision)),
                                                 ("Homestead flag on roll", row.get(layer.homestead)),
                                                 ("Deed year", arcgis_year(row.get(layer.sale_date)))])
            mailing = safe_street(", ".join(filter(None, (text(row.get(field)) for field in layer.mailing))))
            peers = tuple(entry("relationships", "Co-owner on tax roll", peer, "co-owner")
                          for field, peer in owners if field != column and peer != label)
            address_row, postal_source = postal.get(parcel, ({}, None))
            city = text(address_row.get("ZIP_CITY") if postal_city else row.get(layer.city))
            zip_code = text(address_row.get("ZIP_CODE") if postal_join else row.get(layer.zip_code))
            field_sources = {"Reported ZIP": postal_source} if postal_source else {}
            if postal_source and postal_city:
                field_sources["Reported city"] = postal_source
            record = Record(key=f"{layer.provider}:{oid}:{slot}", source=origin, name=name, reported_name=label,
                            subject_kind="person" if canonical_name else "organization" if label else "parcel",
                            county=place.county, state="FL", city=city, zip_code=zip_code, field_sources=field_sources,
                            address=safe_street(" ".join(filter(None, (text(row.get(field)) for field in layer.street)))),
                            address_kind="parcel",
                            fields=(*properties, *fields("addresses", [("Owner mailing address on roll", mailing)]), *peers))
            if smart_criteria(query, record) and place.match(record, role="parcel situs"):
                records.append(Observation(record, "parcel situs", 1, record.key, parcel_point=map_point(feature)))
    return batch(records[:50], capped=len(records) > 50 or len(features) == 25 or bool(data.get("exceededTransferLimit")),
                 detail="Bounded county GIS report. Situs, mailing address and ownership fields retain separate roles.")


DBPR_RE_REGIONS = (
    "Bay,Escambia,Holmes,Okaloosa,Santa Rosa,Walton,Washington",
    "Calhoun,Dixie,Franklin,Gadsden,Gulf,Hamilton,Jackson,Jefferson,Lafayette,Leon,Liberty,Madison,Suwannee,Taylor,Wakulla",
    "Baker,Clay,Duval,Flagler,Nassau,St. Johns", "Alachua,Bradford,Citrus,Columbia,Gilchrist,Levy,Marion,Putnam,Sumter,Union",
    "Brevard,Lake,Osceola,Seminole,Volusia", "Hardee,Hernando,Manatee,Pasco,Pinellas,Polk",
    "Charlotte,Collier,DeSoto,Glades,Hendry,Highlands,Lee,Sarasota",
    "Indian River,Martin,Okeechobee,Palm Beach,St. Lucie", "Broward", "Miami-Dade,Monroe",
)
DBPR_REGIONS = {county_key(county): region for region, group in enumerate(DBPR_RE_REGIONS, 1) for county in group.split(",")}
DBPR_REGIONS.update(orange=12, hillsborough=13)


def smart_dbpr_extracts(query: SmartSearch, place: Place):
    if place.state not in {"", "FL"} or not (query.given or query.surname or query.keyword or place.name or place.zip_code):
        return ()
    files = [("lic48auc.csv", "Auctioneers"), ("lic08el.csv", "Electrical contractors")]
    if region := DBPR_REGIONS.get(county_key(place.county)):
        files.insert(0, (f"RE_rgn{region}.csv", "Real estate licensees"))
    elif query.keyword:
        files.insert(0, ("RealEstateCorpLicense.csv", "Real estate businesses"))
    return files


def parse_smart_dbpr(page: Page, query: SmartSearch, place: Place, specialty: str, *, address_match=None) -> DiscoveryBatch:
    dataset = csv.reader(io.StringIO(page.body.decode("windows-1252", errors="replace")))
    records = []
    valid_rows = 0
    locality_key = place_key(place.name)
    for line, row in enumerate(dataset, 1):
        if not row or len(row) < 18 or not row[0].strip().isdecimal():
            continue
        valid_rows += 1
        city, state = text(row[8]), text(row[9]).upper()
        if (place.state and place.state != state) or (locality_key and place_key(city) != locality_key):
            continue
        reported, dba = text(row[2]), text(row[3])
        individual = person_name(reported)
        name = individual or (reported if query.keyword or place.name or place.zip_code else "")
        number = text(row[20] if len(row) > 20 and row[20] else row[12])
        if not name or not number:
            continue
        record = Record(key=f"dbpr:{row[0]}:{number}", source=source("Florida DBPR", page, record_id=number), name=name,
                        reported_name=reported, city=city, state=state,
                        subject_kind="person" if individual else "organization",
                        zip_code=text(row[10]), address_kind="mailing", stable_id=f"{row[0]}:{number}",
                        address=safe_street(" ".join(filter(None, map(text, row[5:8])))),
                        fields=fields("licenses", [("DBPR license number", number), ("Specialty", specialty),
                            ("Primary status code", row[13]), ("Effective date", row[16]),
                            ("Expiration date", row[17]), ("Doing business as", dba),
                            ("Extract row", line)]))
        if (address_match(record) if address_match else smart_criteria(query, record) and place.match(record, role="owner mailing")):
            if len(records) == 50:
                return batch(records, capped=True, detail=f"{specialty}. Fifty matching rows retained.")
            records.append(Observation(record, "owner mailing", 1, record.key))
    if not valid_rows:
        raise UpstreamError("DBPR returned an unrecognized public license extract.")
    return batch(records, detail=f"{specialty} · published mailing locality.")


async def smart_dbpr(client, query, place, filename, specialty, *, address_match=None, pages=None):
    page = pages.get(filename) if pages is not None else None
    if page is None:
        page = await client.get(f"{DBPR}/sto/file_download/extracts/{filename}")
        if pages is not None:
            pages[filename] = page
    return await asyncio.to_thread(parse_smart_dbpr, page, query, place, specialty, address_match=address_match)


async def smart_fec(client, query: SmartSearch, place: Place) -> DiscoveryBatch:
    if not (query.fec_evaluation and query.confirm_public_research or os.getenv("PUBLICSCOPE_FEC_EVALUATION") == "1"):
        return DiscoveryBatch(status="policy disabled", detail="Schedule A requires confirmed noncommercial, non-solicitation use.")
    if not (query.person or query.given or query.surname) or not (place.state or place.zip_code):
        return DiscoveryBatch(status="skipped", detail="Schedule A needs a name and state or ZIP.")
    page = await fec_page(client, query.person or query.given or query.surname, place.state, place.name,
                          place.zip_code, limit=50)
    hits = objects(page.json().get("results"), limit=50)
    rows = []
    for raw in hits:
        item, filing = text(raw.get("sub_id")), text(raw.get("file_number"))
        reported = text(raw.get("contributor_name"))
        name = person_name(reported, surname_leads=True)
        if not item.isdecimal() or not filing.isdecimal() or raw.get("is_individual") is not True or not name:
            continue
        record = Record(key=f"fec:{item}", source=source("Federal Election Commission", page, record_id=item,
                        url=f"https://www.fec.gov/data/filings/?file_number={filing}"), name=name, reported_name=reported,
                        city=text(raw.get("contributor_city")), state=text(raw.get("contributor_state")).upper(),
                        zip_code=text(raw.get("contributor_zip")), fields=fields("finance", [
                            ("FEC item", item), ("Contribution date", raw.get("contribution_receipt_date")),
                            ("Contribution amount (USD)", raw.get("contribution_receipt_amount")),
                        ]))
        if smart_criteria(query, record) and place.match(record, role="reported locality"):
            rows.append(Observation(record, "reported locality", 1, record.key, egress=False, export=False))
    return batch(rows, capped=len(hits) == 50, detail="Schedule A records stay local and are withheld from pivots and dossiers.")


BRAVE = "https://api.search.brave.com/res/v1/web/search"


def index_text(value, limit):
    value = text(re.sub(r"<[^>]*>", " ", unescape(value)), limit) if isinstance(value, str) else ""
    return value if allowed_value(value) else ""


def index_batch(page, rows, provider, locator, *, hop, limit, snippet_field="", show_title=True):
    if not isinstance(rows, list):
        raise UpstreamError("The index response did not contain the expected result list.")
    leads = {}
    for i, row in enumerate(rows[:limit]):
        if not isinstance(row, dict):
            continue
        url = optional_url(row.get("url"))
        title = index_text(row.get("title"), 240) if show_title else ""
        if url and url not in leads:
            leads[url] = IndexLead(
                url=url, title=title, snippet=index_text(row.get(snippet_field), 400) if snippet_field else "",
                source=source(provider, page, kind="open index").model_copy(update={"retrieval_url": page.url}),
                provenance=Provenance(hop=hop, locator=f"{locator}[{i}]", policy=DISCOVERY_POLICY,
                                      lineage=page.sha256, status="live", export=False),
            )
    if rows and not leads:
        raise UpstreamError("The index returned results without usable publisher URLs.")
    return DiscoveryBatch(status="capped" if len(rows) >= limit else "ok" if leads else "empty",
                          detail="Live publisher index leads for operator review.", leads=tuple(leads.values()))


def index_terms(*values):
    return " ".join('"' + value.replace('"', "") + '"' for value in values if value)


NONPROFIT_API = "https://projects.propublica.org/nonprofits/api/v2"


async def nonprofit_organizations(client, terms, permit):
    """Use ProPublica for Florida organizations. IRS filings are the source for officer facts."""
    terms = " ".join(terms.split())
    if re.fullmatch(r"\d{9}", terms):
        page = await client.get(f"{NONPROFIT_API}/organizations/{terms}.json", permit=permit)
        rows = [page.json().get("organization")]
    else:
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9 .&'()-]{2,119}", terms) or not allowed_value(terms):
            raise ValueError("Enter an organization name or a nine-digit EIN.")
        page = await client.get(f"{NONPROFIT_API}/search.json", params={"q": terms, "state[id]": "FL"}, permit=permit)
        rows = page.json().get("organizations")
    if not isinstance(rows, list):
        raise UpstreamError("Nonprofit Explorer returned an unexpected organization list.")
    organizations = {}
    for row in rows[:25]:
        if not isinstance(row, dict):
            continue
        ein = str(row.get("strein") or row.get("ein", "")).replace("-", "")
        name, city = text(row.get("name")), text(row.get("city"))
        if (row.get("state") == "FL" and re.fullmatch(r"\d{9}", ein) and name
                and allowed_value(name) and allowed_value(city)):
            organizations[ein] = {"name": name, "city": city, "ein": ein,
                                  "source": source("ProPublica Nonprofit Explorer", page, record_id=ein)}
    return list(organizations.values())[:10]


def tavily_terms(value):
    terms = (value or "").strip(" ")
    plain = terms.removeprefix("@")
    if (not 3 <= len(terms) <= 180 or not any(char.isalpha() for char in plain)
            or not all(char.isalnum() or unicodedata.category(char).startswith("M") or char in " .,_'’&-"
                       for char in plain) or not allowed_value(terms)):
        return ""
    return " ".join(terms.split())


async def live_news(client, subject, city, *, hop=1):
    if not (subject and city):
        return DiscoveryBatch(status="skipped", detail="Enter a subject and city for the news index.")
    page = await client.get(GDELT, params={"query": index_terms(subject, city), "mode": "artlist",
                                         "format": "json", "maxrecords": 5, "timespan": "3months"})
    return index_batch(page, page.json().get("articles"), "GDELT Project", "articles", hop=hop, limit=5)


def brave_policy(now: datetime) -> str:
    """An opt-in requires a recorded provider authorization, free plan and explicit transient display rights."""
    raw = os.getenv("PUBLICSCOPE_BRAVE_AUTHORIZATION", "")
    if not raw:
        return "terms unreviewed"
    try:
        rule = json.loads(raw)
        approved = datetime.fromisoformat(rule["expires_at"])
        if (approved > now and public_url(rule["approval_url"]) and bool(rule["agreement_id"])
                and rule["purpose"] == "identifiable-person-discovery" and rule["plan_usd"] == 0
                and rule["retention"] == "transient-display" and os.getenv("BRAVE_SEARCH_API_KEY")):
            return "ok"
    except (TypeError, KeyError, ValueError):
        pass
    return "policy disabled"


async def sparse_brave(client, name, city, now, *, hop=2):
    status = brave_policy(now)
    if status == "ok":
        status = brave_policy(datetime.now(timezone.utc))
    if status != "ok":
        return DiscoveryBatch(status=status, detail="Operator-opened searches are available. A key alone grants no permission.")
    terms = index_terms(name, city)
    if not terms:
        return DiscoveryBatch(status="skipped", detail="Enter a subject or locality for the index.")
    page = await client.get(BRAVE, params={"q": terms, "count": 5, "result_filter": "web"},
                            headers={"X-Subscription-Token": os.environ["BRAVE_SEARCH_API_KEY"]},
                            permit=lambda: brave_policy(datetime.now(timezone.utc)) == "ok")
    data = page.json()
    if data.get("type") != "search" and "web" not in data:
        raise UpstreamError("Brave returned an unrecognized search response.")
    results = (data.get("web") or {}).get("results", [])
    # Existing permits cover links. Display provider text only with explicit rights for all three fields.
    display_text = json.loads(os.environ.get("PUBLICSCOPE_BRAVE_AUTHORIZATION", "{}")).get("fields") == "title-url-snippet"
    return index_batch(page, results, "Brave Search", "web.results", hop=hop, limit=5,
                       snippet_field="description" if display_text else "", show_title=display_text)
