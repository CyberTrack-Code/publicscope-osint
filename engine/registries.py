from __future__ import annotations

import asyncio
import csv
import hashlib
import io
import json
import os
import re
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import quote, urlsplit
from xml.etree import ElementTree

from pydantic import ValidationError

from .geography import Place
from .models import (COUNTY_NUMBERS, DISCOVERY_POLICY, Coverage, EvidenceField, IndexLead, Observation,
                     Provenance, Record, Search, Source, folded, normalized, public_url)
from .resolve import NICKNAMES, county_name, middle_conflicts, name_similarity, parts
from .storage import Storage
from .transport import Page, RegistryClient, UpstreamBlocked, UpstreamError, UpstreamNotFound

SUNBIZ = "https://search.sunbiz.org"
PARCEL = "https://services9.arcgis.com/Gh9awoU677aKree0/ArcGIS/rest/services/Florida_Statewide_Cadastral/FeatureServer/0"
CMS = "https://npiregistry.cms.hhs.gov"
FL_ELECTIONS = "https://dos.elections.myflorida.com"
GITHUB = "https://api.github.com"
DBPR = "https://www2.myfloridalicense.com"
OPEN_FEC = "https://api.open.fec.gov/v1/schedules/schedule_a/"
ORCID = "https://pub.orcid.org/v3.0/expanded-search"
COURTLISTENER = "https://www.courtlistener.com"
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
    words = query.full_name.split()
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


def source(provider: str, page: Page, *, url=None, kind="official") -> Source:
    return Source(provider=provider, url=url or page.url, retrieval_url=page.url if url and url != page.url else None,
                  retrieved_at=page.retrieved_at, response_sha256=page.sha256, kind=kind)


async def edgar(client: RegistryClient, query: Search) -> list[Record]:
    # Form 3/4/5 reporting-owner names can be used as identity evidence. Issuer keyword is an explicit scope.
    ticker_index = (await client.get("https://www.sec.gov/files/company_tickers.json")).json()
    keyword = normalized(query.keyword)
    companies = [item for item in ticker_index.values() if isinstance(item, dict)
                 and keyword in (normalized(text(item.get("ticker"))), normalized(text(item.get("title"))))]
    if not companies:
        return []
    cik = str(companies[0].get("cik_str", "")).zfill(10)
    if not re.fullmatch(r"0*[1-9][0-9]*", cik) or len(cik) != 10:
        raise UpstreamError("EDGAR returned an invalid issuer identifier.")
    return await edgar_ownership(client, query, cik)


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
                ("Filing date", dates[i]), ("Accession number", accession),
            ])
            co_filers = tuple(fact for peer in owners if peer is not owner
                              if (fact := entry("relationships", "Co-reporting owner on filing",
                                                text(peer.findtext("./reportingOwnerId/rptOwnerName")), "co-filer")))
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


def parse_npi(page: Page, query: Search) -> list[Record]:
    data = page.json()
    if data.get("Errors"):
        raise UpstreamError("CMS rejected the search parameters.")
    for_row = []
    for row in objects(data.get("results")):
        if row.get("enumeration_type") != "NPI-1":
            continue
        basic = row.get("basic") or {}
        name = " ".join(filter(None, (text(basic.get(key)) for key in ("first_name", "middle_name", "last_name"))))
        number = text(row.get("number"))
        if not matching(query, name) or not re.fullmatch(r"\d{10}", number):
            continue
        addresses = objects(row.get("addresses") or [])
        practice = next((item for item in addresses if item.get("address_purpose") == "LOCATION"), {})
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
        for_row.append(Record(key=f"npi:{number}", source=source("CMS NPI Registry", page,
                              url=f"{CMS}/api/?version=2.1&number={number}"),
                              name=name, city=text(practice.get("city")), state=text(practice.get("state")),
                              zip_code=text(practice.get("postal_code")), address=address,
                              address_kind="business", stable_id=number, fields=(*identifiers, *specialties)))
    return for_row


async def npi(client: RegistryClient, query: Search) -> list[Record]:
    first, last = names(query)
    page = await client.get(f"{CMS}/api/", params={
        "version": "2.1", "enumeration_type": "NPI-1", "first_name": NICKNAMES.get(first.casefold(), first),
        "last_name": last, "use_first_name_alias": "True", "state": query.state, "limit": MAX_ROWS,
    })
    return parse_npi(page, query)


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


async def open_fec(client: RegistryClient, query: Search) -> list[Record]:
    key = os.environ.get("OPENFEC_API_KEY", "").strip() or "DEMO_KEY"
    params = {"contributor_name": query.full_name, "per_page": MAX_ROWS}
    if query.state:
        params["contributor_state"] = query.state
    page = await client.get(OPEN_FEC, params=params, headers={"X-Api-Key": key})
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
        profile = await client.get(f"{GITHUB}/users/{login}")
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
                   bio="", location="", website="", avatar="", links=(), extra=()) -> Record:
    profile_facts = list(fields("indexes", [
        ("Public bio", bio), ("Self-reported location", location), *extra,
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
        key=f"profile:{provider}:{identifier}", source=source(provider, page, url=url, kind="open index"),
        name=name or f"@{handle}", handle=handle, stable_id=identifier, fields=tuple(profile_facts),
    )


def github_profile(page: Page, row: dict) -> Record:
    login = text(row.get("login"))
    return profile_record("GitHub public profiles", page, f"https://github.com/{login}", login,
                          text(row.get("name")), bio=row.get("bio"), location=row.get("location"),
                          website=row.get("blog"), avatar=row.get("avatar_url"),
                          extra=(("GitHub username", login), ("Self-reported affiliation", row.get("company"))))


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
            return [profile_record("Wikipedia", page, url, "", title, extra=(("Exact article title", title),))]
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
        if not matching(query, name):
            continue
        affiliations = row.get("institution-name")
        institutions = affiliations[:6] if isinstance(affiliations, list) else []
        public_fields = fields("indexes", [
            ("ORCID iD", identifier), ("Credit name as reported", credited),
            *(("Self-reported institution", item) for item in institutions if isinstance(item, str)),
        ])
        output.append(Record(key=f"orcid:{identifier}", name=name, stable_id=identifier, fields=public_fields,
                             source=source("ORCID", page, url=f"https://orcid.org/{identifier}", kind="open index")))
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
        return [profile_record("ORCID", page, "https://orcid.org/" + identifier, identifier, " ".join(filter(None, (given, family))), bio=bio)]
    first, last = names(query)
    page = await client.get(ORCID, headers=headers, params={
        "q": f'given-names:"{first}" AND family-name:"{last}"', "rows": MAX_ROWS,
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
            output.append(Record(key=f"courtlistener:{identifier}", source=source("CourtListener", page, url=direct, kind="open index"),
                                 name=name, fields=public_fields))
            break
    return output


async def courtlistener(client: RegistryClient, query: Search) -> list[Record]:
    headers = {"Accept": "application/json"}
    page = await client.get(f"{COURTLISTENER}/api/rest/v4/search/", headers=headers, params={
        "type": "r", "case_name": query.full_name, "page_size": MAX_ROWS,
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
        if query.mode == "offline":
            records = [record for record in self.fixture if matching(query, record.name)
                       or query.handle and record.handle.casefold() == query.handle.casefold()]
            coverage = [Coverage(provider=p.name, family=p.family, url=p.url, status="fixture",
                                 count=sum(record.source.provider == p.name for record in records),
                                 detail="Synthetic source citation. No network request.") for p in PROVIDERS]
            return records, coverage
        results = await asyncio.gather(*(self._lookup_provider(provider, query) for provider in PROVIDERS))
        return list({record.key: record for batch, _ in results for record in batch}.values()), [status for _, status in results]

    async def _lookup_provider(self, provider: Provider, query: Search) -> tuple[list[Record], Coverage]:
        base = {"provider": provider.name, "family": provider.family, "url": provider.url}
        if provider.search is None:
            return [], Coverage(**base, status="manual", detail=provider.limitation)
        if provider.handle_required and not query.handle:
            return [], Coverage(**base, status="skipped", detail="Enter a public handle for this lookup.")
        if not query.full_name and (not provider.handles or (
            provider.search is orcid and not re.fullmatch(r"[0-9]{4}(?:-[0-9]{4}){2}-[0-9]{3}[0-9Xx]", query.handle)
        )):
            return [], Coverage(**base, status="skipped", detail="This lookup needs a full name or a supported registry identifier.")
        if provider.search is edgar and not query.keyword:
            return [], Coverage(**base, status="skipped", detail="Enter the exact issuer name or ticker to search recent ownership forms.")
        if provider.search is parcels and query.state and query.state != "FL":
            return [], Coverage(**base, status="skipped", detail="This parcel roll covers Florida.")
        key = hashlib.sha256(("publicscope-1.3:" + provider.name + ":" + query.model_dump_json()).encode()).hexdigest()
        now = int(time.time())
        data = await asyncio.to_thread(self.storage.find_cache, key, now)
        if data is not None:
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
        if records:
            await asyncio.to_thread(self.storage.cache, key, int(time.time()), records)
        detail = "Bounded search of the available index."
        if provider.search is dbpr:
            detail = "Searches the auctioneer extract by default, or the electrical contractor extract with an electrical keyword."
        return records, Coverage(**base, status="ok" if records else "empty", count=len(records), detail=detail)


PARCEL_FIELDS = "OBJECTID,PARCEL_ID,OWN_NAME,PHY_ADDR1,PHY_CITY,PHY_ZIPCD,CO_NO,ASMNT_YR"
DISCOVERY_SOURCES = {
    "parcel": ("Florida DOR · County parcel roll", PROPERTY, PARCEL),
    "dbpr": ("Florida DBPR", LICENSES, "https://www.myfloridalicense.com/portalsearches/VerifyLicensee"),
    "fec": ("Federal Election Commission", FINANCE, "https://www.fec.gov/data/receipts/individual-contributions/"),
    "sec": ("SEC EDGAR", CORPORATIONS, "https://www.sec.gov/edgar/search/"),
    "github": ("GitHub public profiles", INDEXES, "https://github.com/search?type=users"),
    "dev": ("DEV Community", INDEXES, "https://dev.to/"),
    "orcid": ("ORCID", INDEXES, "https://orcid.org/orcid-search/search"),
    "court": ("CourtListener", INDEXES, "https://www.courtlistener.com/recap/"),
    "brave": ("Brave Search", INDEXES, "https://brave.com/search/api/"),
    "index": ("Public web search", INDEXES, "https://duckduckgo.com/"),
}


def person_name(value: str, *, surname_leads=False) -> str:
    """Admit only a single structured person name; applicant organizations are omitted."""
    if not value or re.search(r"\b(?:LLC|LLP|INC|CORP|TRUST|ESTATE|COMPANY|COUNTY|LIMITED|LLLP|HOLDINGS|SERVICES|FOUNDATION)\b|[&\d]", value, re.I):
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
    return DiscoveryBatch(tuple(rows), "capped" if capped else "cached" if cached else "ok" if rows else "empty", detail)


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
    if cached is not None:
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
                            address_kind="mailing", stable_id=number, fields=fields("licenses", [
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
        page = await client.get(OPEN_FEC, params={"contributor_name": alias, "contributor_state": "FL",
            "contributor_zip": place.zip_code, "per_page": 50}, headers={"X-Api-Key": "DEMO_KEY"})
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
    for line in page.body.decode("latin-1").splitlines():
        match = re.fullmatch(r"(.+):([0-9]{10}):", line)
        if not match:
            continue
        candidate = person_name(match[1], surname_leads=True)
        if candidate and parts(candidate) == want:
            found.add(match[2])
    if len(found) > 1:
        raise UpstreamError("SEC lists multiple exact CIKs; use the official lookup to disambiguate.")
    return await edgar_ownership(client, query, next(iter(found)), limit=1) if found else []


BRAVE = "https://api.search.brave.com/res/v1/web/search"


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


async def sparse_brave(client, name, city, now):
    status = brave_policy(now)
    if status == "ok":
        status = brave_policy(datetime.now(timezone.utc))
    if status != "ok":
        return DiscoveryBatch(status=status, detail="Operator-opened searches are available. A key alone grants no permission.")
    terms = '"' + name.replace('"', '') + '" "' + city.replace('"', '') + '"'
    page = await client.get(BRAVE, params={"q": terms, "count": 5, "result_filter": "web"},
                            headers={"X-Subscription-Token": os.environ["BRAVE_SEARCH_API_KEY"]})
    results = (page.json().get("web") or {}).get("results")
    lead_source = source("Brave Search", page, kind="open index").model_copy(update={"retrieval_url": page.url})
    leads = tuple(IndexLead(url=url, source=lead_source,
                            provenance=Provenance(hop=2, locator=f"web.results[{i}].url", policy=DISCOVERY_POLICY,
                                                  lineage=page.sha256, status="live", export=False))
                  for i, row in enumerate(objects(results, limit=5)) if (url := optional_url(row.get("url"))))
    return DiscoveryBatch(status="ok" if leads else "empty", detail="Transient index links; absent from SQLite and dossiers.", leads=leads)
