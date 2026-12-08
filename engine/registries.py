from __future__ import annotations

import asyncio
import csv
import hashlib
import json
import io
import re
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import quote, urljoin, urlsplit

from bs4 import BeautifulSoup, Tag
from pydantic import ValidationError

from .models import COUNTY_NUMBERS, Coverage, EvidenceField, Record, Search, Source, normalized
from .resolve import NICKNAMES, county_name, name_similarity, parts
from .storage import Storage
from .transport import Page, RegistryClient, UpstreamError

SUNBIZ = "https://search.sunbiz.org"
SUN_DETAIL = "/Inquiry/CorporationSearch/SearchResultDetail"
PARCEL = "https://services9.arcgis.com/Gh9awoU677aKree0/ArcGIS/rest/services/Florida_Statewide_Cadastral/FeatureServer/0"
CMS = "https://npiregistry.cms.hhs.gov"
FL_ELECTIONS = "https://dos.elections.myflorida.com"
GITHUB = "https://api.github.com"
DBPR = "https://www2.myfloridalicense.com"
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
    first, last, _ = name_similarity(query.full_name, name)
    return first >= 0.79 and last >= 0.86


def objects(items, *, limit=MAX_ROWS):
    if not isinstance(items, list):
        raise UpstreamError("The provider response did not contain the expected record list.")
    return [item for item in items[:limit] if isinstance(item, dict)]


def source(provider: str, page: Page, *, url=None, kind="official") -> Source:
    return Source(provider=provider, url=url or page.url, retrieval_url=page.url if url and url != page.url else None,
                  retrieved_at=page.retrieved_at, response_sha256=page.sha256, kind=kind)


def street_and_place(address: str) -> tuple[str, str, str, str]:
    match = re.fullmatch(r"(.*?)\s*,\s*([^,]+?)\s*,?\s+([A-Z]{2})\s+(\d{5}(?:-\d{4})?)", address)
    return match.groups() if match else (address, "", "", "")


def parse_sunbiz_detail(page: Page, query: Search) -> list[Record]:
    soup = BeautifulSoup(page.body, "html.parser")
    detail = soup.select_one(".detailSection")
    if detail is None:
        raise UpstreamError("Sunbiz returned an unrecognized corporate detail page.")
    title_node = soup.select_one(".corporationName p:last-child")
    company = title_node.get_text(" ", strip=True) if title_node else ""
    facts_by_label = {}
    for label in soup.select(".filingInformation label"):
        sibling = label.find_next_sibling()
        if sibling:
            facts_by_label[label.get_text(" ", strip=True).casefold()] = sibling.get_text(" ", strip=True)
    principal = soup.select_one(".principalAddress .detailSection div, .principalAddress div")
    principal_text = " ".join(principal.stripped_strings) if principal else ""
    agent_panel = soup.select_one(".registeredAgentName")
    agent_name = ""
    roles: list[tuple[str, str, str]] = []
    if agent_panel:
        agent_label = agent_panel.find(["span", "h2", "h3"])
        if agent_label:
            direct = " ".join(
                line.strip() for line in agent_label.next_siblings
                if isinstance(line, str) and line.strip()
            )
            agent_name = direct
            agent_address = agent_panel.find("div", recursive=False)
            if agent_name:
                roles.append(("Registered agent", agent_name, agent_address.get_text(", ", strip=True) if agent_address else ""))
    for panel in soup.select(".officerDirector"):
        for descriptor in panel.find_all("span", recursive=False):
            role = descriptor.get_text(" ", strip=True)
            if not role.casefold().startswith("title "):
                continue
            name_lines = []
            address = ""
            for sibling in descriptor.next_siblings:
                if isinstance(sibling, Tag):
                    if sibling.name == "div":
                        address = sibling.get_text(", ", strip=True)
                        break
                    if sibling.name == "span":
                        break
                elif sibling.strip():
                    name_lines.append(sibling.strip())
            if name_lines:
                roles.append((role[6:], " ".join(name_lines), address))
    doc_id = facts_by_label.get("document number", "")
    output = []
    for index, (role, name, address) in enumerate(roles):
        if not matching(query, name):
            continue
        street, city, state, postal = street_and_place(address)
        company_fields = fields("businesses", [
            ("Business name", company), ("Filing status", facts_by_label.get("status")),
            ("Role or title", role), ("Registered agent", agent_name),
            ("Principal address", principal_text), ("Filing date", facts_by_label.get("date filed")),
            ("Document number", doc_id),
        ])
        relationships = tuple(entry("relationships", "Co-officer on filing", other, "co-officer")
                              for other_role, other, _ in roles
                              if other_role != "Registered agent" and role != "Registered agent"
                              and normalized(other) != normalized(name))
        detail_id = hashlib.sha256(page.url.encode()).hexdigest()[:20]
        output.append(Record(key=f"sunbiz:{doc_id or detail_id}:{index}", source=source("Florida Sunbiz", page),
                             name=name, city=city, state=state, zip_code=postal, address=street,
                             address_kind="business", co_officers=tuple(str(f.value) for f in relationships),
                             fields=(*company_fields, *relationships)))
    return output


async def sunbiz(client: RegistryClient, query: Search) -> list[Record]:
    first, last = names(query)
    path = "/Inquiry/CorporationSearch/SearchResults/OfficerRegisteredAgentName/" + quote(f"{last} {first}", safe="")
    results = await client.get(SUNBIZ + path)
    soup = BeautifulSoup(results.body, "html.parser")
    links = {}
    for anchor in soup.select("a[href]"):
        url = urljoin(SUNBIZ, anchor["href"])
        parsed = urlsplit(url)
        if parsed.netloc == urlsplit(SUNBIZ).netloc and parsed.path == SUN_DETAIL:
            links[url] = None
    if not links and not any(phrase in soup.get_text(" ", strip=True).casefold()
                             for phrase in ("no records", "no results", "not found", "no matching")):
        raise UpstreamError("Sunbiz returned an unrecognized search results page.")
    records = []
    for url in list(links)[:3]:
        records.extend(parse_sunbiz_detail(await client.get(url), query))
    return records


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
    page = await client.get(f"https://data.sec.gov/submissions/CIK{cik}.json")
    data = page.json()
    recent = (data.get("filings") or {}).get("recent") or {}
    forms = recent.get("form") or []
    accessions = recent.get("accessionNumber") or []
    files = recent.get("primaryDocument") or []
    dates = recent.get("filingDate") or []
    count = min(len(forms), len(accessions), len(files), len(dates), 100)
    records = []
    for i in [j for j in range(count) if forms[j] in {"3", "4", "5", "3/A", "4/A", "5/A"}][:3]:
        accession, filename = accessions[i], str(files[i]).removeprefix("xslF345X03/").rsplit("/", 1)[-1]
        if not re.fullmatch(r"\d{10}-\d{2}-\d{6}", accession) or not re.fullmatch(r"[A-Za-z0-9_.-]+\.xml", filename):
            continue
        archive = f"https://www.sec.gov/Archives/edgar/data/{int(cik)}/{accession.replace('-', '')}/{filename}"
        filing = await client.get(archive)
        from xml.etree import ElementTree
        if b"<!DOCTYPE" in filing.body.upper():
            raise UpstreamError("EDGAR returned an unsupported XML declaration.")
        try:
            root = ElementTree.fromstring(filing.body)
        except ElementTree.ParseError:
            raise UpstreamError("EDGAR returned an unrecognized ownership form.") from None
        for owner in root.findall("./reportingOwner"):
            name = text(owner.findtext("./reportingOwnerId/rptOwnerName"))
            if not matching(query, name):
                continue
            owner_id = text(owner.findtext("./reportingOwnerId/rptOwnerCik"))
            reports = fields("businesses", [
                ("Issuer", root.findtext("./issuer/issuerName")), ("Filing form", forms[i]),
                ("Officer title", owner.findtext("./reportingOwnerRelationship/officerTitle")),
                ("Filing date", dates[i]), ("Accession number", accession),
            ])
            records.append(Record(key=f"edgar:{accession}:{owner_id or len(records)}",
                                  source=source("SEC EDGAR", filing), name=name, stable_id=owner_id, fields=reports))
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
            words = reported.split()
            if not matching(query, reported) and "," not in reported and len(words) > 1:
                display_name = f"{words[0]}, {' '.join(words[1:])}"
            else:
                display_name = reported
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
    prefixes = tuple(dict.fromkeys((f"{last} {alias.upper()}" for alias in aliases)))
    where = "(" + " OR ".join(f"OWN_NAME LIKE '{prefix}%'" for prefix in prefixes) + ")"
    county = COUNTY_NUMBERS.get(county_name(query.county))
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


def simple_table(page: Page, required_headers: set[str]):
    root = BeautifulSoup(page.body, "html.parser")
    for table in root.select("table"):
        rows = table.find_all("tr", recursive=True)
        for row_index, row in enumerate(rows):
            header = [normalized(cell.get_text(" ", strip=True)) for cell in row.find_all(["th", "td"], recursive=False)]
            if required_headers <= set(header):
                for item in rows[row_index + 1:row_index + 1 + MAX_ROWS]:
                    cells = item.find_all("td", recursive=False)
                    if len(cells) == len(header):
                        yield dict(zip(header, cells, strict=True))
                return
    if not re.search(r"no (?:records|contributions|results|matches)|0 records", root.get_text(" ", strip=True), re.I):
        raise UpstreamError("The provider returned an unrecognized results table.")


def parse_florida_finance(page: Page, query: Search) -> list[Record]:
    rows = []
    for i, cells in enumerate(simple_table(page, {"contributor name", "amount"})):
        val = lambda key: cells[key].get_text(" ", strip=True) if key in cells else ""
        name = val("contributor name")
        if not matching(query, name):
            continue
        reports = fields("finance", [
            ("Contribution amount as filed", val("amount")), ("Contribution date", val("date")),
            ("Recipient as filed", val("candidate committee")), ("Filing ID", val("filing id")),
            ("Reported occupation", val("occupation")), ("Reported employer", val("employer")),
        ])
        digest = hashlib.sha256(f"{page.url}|{name}|{i}".encode()).hexdigest()[:20]
        rows.append(Record(key=f"flelections:{digest}", source=source("Florida Division of Elections", page),
                           name=name, city=val("city"), state=val("state"), zip_code=val("zip"), fields=reports))
    return rows


async def florida_finance(client: RegistryClient, query: Search) -> list[Record]:
    first, last = names(query)
    page = await client.post_form(FL_ELECTIONS + "/cgi-bin/contrib.exe", data={
        "search_on": "4", "cfname": first, "clname": last, "namesearch": "1", "cstate": query.state,
        "ccity": query.city, "czipcode": query.zip_code, "rowlimit": str(MAX_ROWS), "queryformat": "1", "Submit": "Submit",
    })
    return parse_florida_finance(page, query)


async def open_fec(client: RegistryClient, query: Search) -> list[Record]:
    page = await client.get("https://api.open.fec.gov/v1/schedules/schedule_a/", params={
        "api_key": "DEMO_KEY", "contributor_name": query.full_name,
        "contributor_state": query.state, "per_page": MAX_ROWS,
    })
    records = []
    for row in objects(page.json().get("results")):
        name, filing = text(row.get("contributor_name")), text(row.get("file_number"))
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
        records.append(Record(key=f"fec:{item}", source=original, name=name, city=text(row.get("contributor_city")),
                              state=text(row.get("contributor_state")), zip_code=text(row.get("contributor_zip")), fields=reports))
    return records


async def github(client: RegistryClient, query: Search) -> list[Record]:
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
        index_facts = fields("indexes", [
            ("GitHub username", login), ("Public bio", data.get("bio")),
            ("Self-reported affiliation", data.get("company")), ("Self-reported location", data.get("location")),
        ])
        output.append(Record(key=f"github:{login.casefold()}", source=source("GitHub public profiles", profile, kind="open index"),
                             name=name, stable_id=login.casefold(), fields=index_facts))
    return output


@dataclass(frozen=True)
class Provider:
    name: str
    family: str
    url: str
    search: Callable[[RegistryClient, Search], Awaitable[list[Record]]] | None = None
    limitation: str = ""


PROVIDERS = (
    Provider("Florida Sunbiz", CORPORATIONS, SUNBIZ + "/Inquiry/CorporationSearch/ByOfficerOrRegisteredAgent", sunbiz),
    Provider("SEC EDGAR", CORPORATIONS, "https://www.sec.gov/edgar/search/", edgar),
    Provider("Florida DOR · County parcel roll", PROPERTY, PARCEL, parcels),
    Provider("CMS NPI Registry", LICENSES, CMS + "/search", npi),
    Provider("Florida DBPR", LICENSES, "https://www.myfloridalicense.com/portalsearches/VerifyLicensee", dbpr),
    Provider("FAA Airmen Certification", LICENSES, "https://www.faa.gov/licenses_certificates/airmen_certification/releasable_airmen_download",
             limitation="Manual public download. FAA omits certificate numbers and nonreleasable addresses."),
    Provider("FCC ULS", LICENSES, "https://www.fcc.gov/wireless/data/public-access-files-database-downloads",
             limitation="Manual ULS public files. The workstation does not index the FCC bulk archives."),
    Provider("Federal Election Commission", FINANCE, "https://www.fec.gov/data/receipts/individual-contributions/", open_fec),
    Provider("Florida Division of Elections", FINANCE, FL_ELECTIONS + "/campaign-finance/contributions/?vm=r", florida_finance),
    Provider("GitHub public profiles", INDEXES, "https://github.com/search?type=users", github),
    Provider("ORCID", INDEXES, "https://orcid.org/orcid-search/search",
             limitation="Manual public lookup. ORCID API search requires a token and its robots policy disallows the path."),
    Provider("CourtListener", INDEXES, "https://www.courtlistener.com/",
             limitation="Manual public opinion and docket lookup. API search requires authentication."),
)


class Registries:
    def __init__(self, client: RegistryClient, storage: Storage, fixture: Path):
        self.client, self.storage = client, storage
        self.fixture = tuple(Record.model_validate(row) for row in json.loads(fixture.read_text(encoding="utf-8")))
        if any(record.source.kind != "synthetic fixture" for record in self.fixture):
            raise ValueError("Offline test data must be marked as synthetic.")

    async def lookup(self, query: Search) -> tuple[list[Record], list[Coverage]]:
        if query.mode == "offline":
            records = [record for record in self.fixture if matching(query, record.name)]
            coverage = [Coverage(provider=p.name, family=p.family, url=p.url, status="fixture",
                                 count=sum(record.source.provider == p.name for record in records),
                                 detail="Synthetic source citation. No network request.") for p in PROVIDERS]
            return records, coverage
        results = await asyncio.gather(*(self._lookup_provider(provider, query) for provider in PROVIDERS))
        return list({record.key: record for batch, _ in results for record in batch}.values()), [status for _, status in results]

    async def _lookup_provider(self, provider: Provider, query: Search) -> tuple[list[Record], Coverage]:
        base = {"provider": provider.name, "family": provider.family, "url": provider.url}
        if provider.search is None:
            return [], Coverage(**base, status="unavailable", detail=provider.limitation)
        if provider.search is edgar and not query.keyword:
            return [], Coverage(**base, status="skipped", detail="Enter the exact issuer name or ticker to search recent ownership forms.")
        if provider.search is parcels and query.state and query.state != "FL":
            return [], Coverage(**base, status="skipped", detail="This parcel roll covers Florida.")
        key = hashlib.sha256(("publicscope-1.0:" + provider.name + ":" + query.model_dump_json()).encode()).hexdigest()
        now = int(time.time())
        data = await asyncio.to_thread(self.storage.find_cache, key, now)
        if data is not None:
            return data, Coverage(**base, status="cached", count=len(data), detail="Original retrieval timestamps preserved.")
        try:
            async with asyncio.timeout(24):
                records = await provider.search(self.client, query)
        except (UpstreamError, TimeoutError, ValidationError, KeyError, TypeError, ValueError, AttributeError) as error:
            detail = str(error) if isinstance(error, UpstreamError) else (
                "The provider exceeded the search deadline." if isinstance(error, TimeoutError)
                else "The provider returned an unrecognized record format."
            )
            return [], Coverage(**base, status="unavailable", detail=detail)
        await asyncio.to_thread(self.storage.cache, key, now, records)
        detail = "Bounded search of the available index."
        if provider.search is dbpr:
            detail = "Searches the auctioneer extract by default, or the electrical contractor extract with an electrical keyword."
        return records, Coverage(**base, status="ok", count=len(records), detail=detail)
