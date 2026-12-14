"""Reviewed publisher files enter local snapshots through a bounded, network-free reader."""

import argparse
import asyncio
import csv
import hashlib
import json
import re
import stat
import tempfile
import zipfile
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path, PurePosixPath
from typing import Literal
from urllib.parse import urlsplit
from xml.etree import ElementTree

from pydantic import BaseModel, ConfigDict, Field, ValidationInfo, model_validator

from .geography import DATA, DOR_COUNTIES, county_key, place_key
from .postal_address import street_parts
from .record_policy import PROTECTED, allowed_value
from .resolve import property_owner_kind

DBPR_ROOT = "https://www2.myfloridalicense.com/sto/file_download/extracts/"
DBPR_CONSTRUCTION = "CONSTRUCTIONLICENSE_1.csv"
DBPR_REGIONAL = tuple(f"RE_rgn{i}.csv" for i in range(1, 15))
DBPR_COSMETOLOGY = "COSMETOLOGYLICENSE_1.csv"
DBPR_FILES = {**dict.fromkeys(DBPR_REGIONAL, "Real estate licensee"),
              "cilb_certified.csv": "Certified contractor", "cilb_registered.csv": "Registered contractor",
              "lic38cam.csv": "Community association manager", "lic08el.csv": "Electrical contractor",
              "lic48auc.csv": "Auctioneer", DBPR_CONSTRUCTION: "Construction licensee"}
DBPR_LEGACY = frozenset(DBPR_FILES)
DBPR_AUTO = (DBPR_LEGACY - {"cilb_certified.csv", "cilb_registered.csv"}) | {DBPR_COSMETOLOGY, "lic03bb.csv"}
DBPR_FILES.update({DBPR_COSMETOLOGY: "Cosmetology licensee", "lic03bb.csv": "Barber licensee",
                   "accountancy": "Accountancy licensee",
                   **{f"hrfood{i}.csv": "Food service establishment" for i in range(1, 8)},
                   **{f"hrlodge{i}.csv": "Lodging establishment" for i in range(1, 8)}})
FAA_AIRCRAFT_ZIP = "https://registry.faa.gov/database/ReleasableAircraft.zip"
FAA_AIRMEN_ROOT = "https://registry.faa.gov/database/"
FCC_AMATEUR_ZIP = "https://data.fcc.gov/download/pub/uls/complete/l_amat.zip"
DBPR_DOWNLOAD_POLICY = "https://www2.myfloridalicense.com/public-records-read-medisclaimer/"
DBPR_CONSTRUCTION_POLICY = "https://www2.myfloridalicense.com/construction-industry/public-records/"
DBPR_POLICIES = {**dict.fromkeys(DBPR_REGIONAL, "https://www2.myfloridalicense.com/real-estate-commission/public-records/"),
                 DBPR_CONSTRUCTION: DBPR_CONSTRUCTION_POLICY,
                 DBPR_COSMETOLOGY: "https://www2.myfloridalicense.com/cosmetology/public-records/",
                 "lic03bb.csv": "https://www2.myfloridalicense.com/barbers/public-records/"}
FAA_AIRCRAFT_POLICY = "https://www.faa.gov/licenses_certificates/aircraft_certification/aircraft_registry/releasable_aircraft_download"
FAA_AIRMEN_POLICY = "https://www.faa.gov/licenses_certificates/airmen_certification/releasable_airmen_download"
FCC_DOWNLOAD_POLICY = "https://opendata.fcc.gov/Wireless/FCC-Universal-Licensing-System-ULS-/x28i-i4z4"
PROFESSION_HOSTS = {"mqa": {"floridahealth.gov", "www.floridahealth.gov", "mqa-internet.doh.state.fl.us",
                            "mqa-flhealth.hydra.ondemand.com"},
                    "bar": {"www.floridabar.org", "floridabar.org"},
                    "dfs": {"licenseesearch.fldfs.com", "www.myfloridacfo.com"},
                    "ofr": {"flofr.gov", "www.flofr.gov"},
                    "education": {"flcertify.fldoe.org", "www.fldoe.org"}}
LAYOUTS = {"dbpr": {"dbpr-license-v1", "dbpr-accountancy-17", "dbpr-hospitality", "publisher-license-csv"},
           "sunbiz": {"sunbiz-corporate-1440", "sunbiz-dba-fixed", "sunbiz-event-fixed"},
           "dor": {"dor-public-nal-v1", "dor-public-sdf-v1"}, "irs": {"irs-990-xml"},
           "nppes": {"nppes-v2", "nppes-deactivation-v2"},
           "faa-airmen": {"faa-airmen-basic"}, "faa-aircraft": {"faa-aircraft-master"},
           "fcc": {"fcc-uls-amateur-en"},
           **{family: {"publisher-license-csv"} for family in PROFESSION_HOSTS}}
MAX_BYTES = {"dbpr": 250_000_000, "sunbiz": 3_000_000_000, "dor": 650_000_000,
             "irs": 2_000_000_000, "nppes": 4_000_000_000, "faa-airmen": 100_000_000,
             "faa-aircraft": 180_000_000, "fcc": 350_000_000, **dict.fromkeys(PROFESSION_HOSTS, 250_000_000)}
# The Sunbiz quarterly archive contains ten shards. Read just the reviewed member.
MAX_ARCHIVE_EXPANDED = {**MAX_BYTES, "sunbiz": 10 * MAX_BYTES["sunbiz"], "nppes": 12_000_000_000,
                        "faa-airmen": 750_000_000, "faa-aircraft": 600_000_000, "fcc": 1_800_000_000}
ID = re.compile(r"[A-Z0-9][A-Z0-9 ._/-]{0,64}", re.ASCII)
ADDR_LABELS = {"STREET": "ST", "AVENUE": "AVE", "ROAD": "RD", "BOULEVARD": "BLVD", "DRIVE": "DR"}
PROTECTION = {"CONFID_FLG", "CONFIDENTIAL", "PROTECTED", "IS_PROTECTED", "EXEMPT_OWNER"}


def now_utc():
    return datetime.now(timezone.utc)


@dataclass(frozen=True)
class BootstrapArtifact:
    url: str
    layout: str
    units: tuple[tuple[str, str | None], ...]
    policy_url: str
    max_bytes: int
    refresh_days: int
    lifetime_days: int


def faa_airmen_artifact(month: date):
    return BootstrapArtifact(f"{FAA_AIRMEN_ROOT}CS{month:%m%Y}.zip", "faa-airmen-basic",
                             (("faa-airmen:pilot", "PILOT_BASIC.csv"), ("faa-airmen:nonpilot", "NONPILOT_BASIC.csv")),
                             FAA_AIRMEN_POLICY, 100_000_000, 7, 45)


def bootstrap_artifacts(today: date):
    dbpr = tuple(BootstrapArtifact(DBPR_ROOT + name, "dbpr-license-v1", ((f"dbpr:{name}", None),),
                                   DBPR_POLICIES.get(name, DBPR_DOWNLOAD_POLICY),
                                   MAX_BYTES["dbpr"], 7, 21)
                 for name in DBPR_FILES if name in DBPR_AUTO)
    return (*dbpr,
            BootstrapArtifact(FAA_AIRCRAFT_ZIP, "faa-aircraft-master", (("faa-aircraft:fl", "MASTER.txt"),),
                              FAA_AIRCRAFT_POLICY, 100_000_000, 3, 10),
            faa_airmen_artifact(today),
            BootstrapArtifact(FCC_AMATEUR_ZIP, "fcc-uls-amateur-en", (("fcc:amateur", "EN.dat"),),
                              FCC_DOWNLOAD_POLICY, 275_000_000, 7, 21))


def bootstrap_artifact(url, today=None):
    today = today or now_utc().date()
    previous_airmen = faa_airmen_artifact(today.replace(day=1) - timedelta(days=1))
    return next((item for item in (*bootstrap_artifacts(today), previous_airmen) if item.url == url), None)


def bootstrap_manifests(spec, page):
    if page.url != spec.url:
        raise ValueError("The publisher redirected the reviewed artifact.")
    if not page.last_modified:
        raise ValueError("The publisher did not date the artifact.")
    modified = parsedate_to_datetime(page.last_modified)
    if modified.tzinfo is None:
        raise ValueError("The publisher artifact date has no timezone.")
    retrieved = page.retrieved_at.astimezone(timezone.utc)
    modified = modified.astimezone(timezone.utc)
    if modified > retrieved + timedelta(minutes=1):
        raise ValueError("The publisher artifact date is in the future.")
    return [Manifest.model_validate(dict(unit=unit, layout=spec.layout, artifact_url=page.url, member=member,
                     publication=modified.date(), retrieved_at=retrieved,
                     expires_at=min(retrieved, modified) + timedelta(days=spec.lifetime_days),
                     sha256=page.artifact_sha256, bytes=page.artifact_size, row_limit=3_000_000,
                     public_distribution_confirmed=True), context={"bootstrap": spec})
            for unit, member in spec.units]


class SourceApproval(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    authority: str = Field(min_length=3, max_length=150)
    evidence_url: str = Field(max_length=400)
    reviewed_on: date
    fields: list[Literal["id", "name", "role", "status", "locality", "period", "practice", "taxonomy", "official_links",
                         "business_phone"]] = Field(min_length=1, max_length=10)
    acquisition: Literal[True]
    display: Literal[True]
    local_retention: Literal[True]
    local_export: Literal[True]

    @model_validator(mode="after")
    def public_source(self):
        url = urlsplit(self.evidence_url)
        if url.scheme != "https" or not url.netloc or url.username or url.password or self.reviewed_on > now_utc().date():
            raise ValueError("Supply a dated authorization reference.")
        return self


class FixedWidth(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    width: int = Field(ge=12, le=4096)
    columns: dict[Literal["id", "name", "owner", "city", "status", "event", "date", "corporation", "business_phone"], tuple[int, int]]

    @model_validator(mode="after")
    def bounds(self):
        positions = sorted(self.columns.values())
        if ("id" not in self.columns or any(not 1 <= start <= end <= self.width for start, end in positions)
                or any(left[1] >= right[0] for left, right in zip(positions, positions[1:]))):
            raise ValueError("Use nonoverlapping one-based publisher byte ranges.")
        return self


class Manifest(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    unit: str = Field(max_length=64)
    layout: str = Field(max_length=48)
    artifact_url: str = Field(max_length=400)
    publication: date
    retrieved_at: datetime
    expires_at: datetime
    sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    bytes: int = Field(gt=0, strict=True)
    row_limit: int = Field(gt=0, le=12_000_000, strict=True)
    member: str | None = Field(default=None, max_length=100)
    encoding: Literal["cp1252", "utf-8-sig"] = "cp1252"
    public_distribution_confirmed: Literal[True]
    previous_sha256: str | None = Field(default=None, pattern=r"^[a-f0-9]{64}$")
    expected_records: int | None = Field(default=None, gt=0, le=2_000_000, strict=True)
    legal_entity_fields: tuple[str, str] | None = None
    legal_entity_registry: Literal["sunbiz"] | None = None
    approval: SourceApproval | None = None
    fixed_width: FixedWidth | None = None
    columns: dict[Literal["id", "name", "given", "surname", "role", "city", "state", "status", "protected", "business_phone"], str] | None = None

    @property
    def family(self):
        return self.unit.partition(":")[0]

    @property
    def publisher(self):
        return {"dbpr": "Florida DBPR", "sunbiz": "Florida Sunbiz", "dor": "Florida DOR",
                "irs": "Internal Revenue Service", "nppes": "CMS NPPES", "mqa": "Florida Health MQA",
                "bar": "The Florida Bar", "dfs": "Florida DFS", "ofr": "Florida OFR",
                "education": "Florida Department of Education", "faa-airmen": "FAA Airmen",
                "faa-aircraft": "FAA Aircraft", "fcc": "FCC ULS"}[self.family]

    @model_validator(mode="after")
    def approved_unit(self, info: ValidationInfo):
        family, _, unit = self.unit.partition(":")
        url = urlsplit(self.artifact_url)
        dba = self.layout in {"sunbiz-dba-fixed", "sunbiz-event-fixed"}
        mapped = self.layout == "publisher-license-csv"
        if mapped != (self.columns is not None) or mapped and (
                not {"id", "role", "state"} <= self.columns.keys()
                or not ("name" in self.columns or {"given", "surname"} <= self.columns.keys())
                or len(set(self.columns.values())) != len(self.columns)
                or any(not re.fullmatch(r"[A-Za-z0-9 _./()#-]{1,100}", value) for value in self.columns.values())):
            raise ValueError("Pin distinct publisher column names for the approved license export.")
        if (dba != (self.fixed_width is not None)
                or dba and (self.encoding != "cp1252" or (
                    "name" if self.layout == "sunbiz-dba-fixed" else "event") not in self.fixed_width.columns)):
            raise ValueError("Pin the reviewed fixed-width publisher layout for this artifact.")
        if (not self.artifact_url.isascii() or any(ord(char) < 33 or ord(char) == 127 for char in self.artifact_url)
                or "\\" in self.artifact_url or url.query or url.fragment or url.scheme != "https"
                or any(part in {".", ".."} for part in url.path.split("/"))
                or self.layout not in LAYOUTS.get(family, ()) or self.bytes > MAX_BYTES.get(family, 0)):
            raise ValueError("Use an approved, bounded public snapshot manifest.")
        allowed = (
            family == "dbpr" and (
                unit in DBPR_FILES and unit != "accountancy" and self.artifact_url == DBPR_ROOT + unit
                and self.layout == ("dbpr-hospitality" if unit.startswith(("hrfood", "hrlodge")) else "dbpr-license-v1")
                or unit == "accountancy" and self.layout == "dbpr-accountancy-17" and url.netloc == "www2.myfloridalicense.com"
                and re.fullmatch(r"/sto/file_download/extracts/[A-Za-z0-9_]{1,80}\.csv", url.path)
                or mapped and unit in {"engineers", "veterinarians"} and url.netloc == "www2.myfloridalicense.com"
                and re.fullmatch(r"/sto/file_download/extracts/[A-Za-z0-9_]{1,80}\.csv", url.path)
            )
            or family == "sunbiz" and url.netloc == "sftp.floridados.gov" and not dba and (
                re.fullmatch(r"[0-9]", unit) and re.fullmatch(r"/(?:public/)?doc/quarterly/cor/cordata[0-9]?\.zip", url.path, re.I)
                or unit == "daily" and url.path in {f"/doc/cor/{self.publication:%Y%m%d}c.txt",
                                                      f"/public/doc/cor/{self.publication:%Y%m%d}c.txt"}
            )
            or family == "sunbiz" and url.netloc == "sftp.floridados.gov" and dba and (
                unit == "dba" and self.layout == "sunbiz-dba-fixed" and url.path in {"/doc/quarterly/fic/ficdata.zip", "/public/doc/quarterly/fic/ficdata.zip"}
                or unit == "dba-events" and self.layout == "sunbiz-event-fixed" and url.path in {"/doc/quarterly/fic/ficevt.zip", "/public/doc/quarterly/fic/ficevt.zip"}
            )
            or family == "dor" and unit.partition(":")[0] in DATA["counties"]
            and unit.partition(":")[2] == self.layout.split("-")[2]
            and url.netloc in {"www.floridarevenue.com", "floridarevenue.com"}
            and re.fullmatch(r"/property/(?:[A-Za-z0-9_ .%-]+/)*[A-Za-z0-9_ .%-]+\.(?:csv|zip)", url.path, re.I)
            and re.fullmatch(r"[A-Za-z0-9_./-]+", url.path.replace("%20", "_"))
            or family == "irs" and re.fullmatch(r"[0-9]{18}", unit) and url.netloc in {"apps.irs.gov", "s3.amazonaws.com"}
            and (url.path in {f"/irs-form-990/{unit}_public.xml", f"/pub/epostcard/990/xml/{self.publication.year}/{unit}_public.xml"}
                 or url.netloc == "apps.irs.gov" and re.fullmatch(r"/pub/epostcard/990/xml/\d{4}/[A-Za-z0-9_]+\.zip", url.path)
                 and self.member == f"{unit}_public.xml")
            or family == "nppes" and unit in {"fl", "fl-weekly", "fl-deactivation"} and url.netloc == "download.cms.gov"
            and re.fullmatch(r"/nppes/[A-Za-z0-9_.-]+\.zip", url.path, re.I) and (unit == "fl-deactivation") == (
                self.layout == "nppes-deactivation-v2") and bool(self.member and re.fullmatch(r"npidata_pfile_[A-Za-z0-9_-]+\.csv", self.member, re.I))
            or family in {"faa-airmen", "faa-aircraft", "fcc"} and (
                (review := bootstrap_artifact(self.artifact_url, self.publication)) is not None
                and self.layout == review.layout and (self.unit, self.member) in review.units
            )
            or family in PROFESSION_HOSTS and mapped and url.netloc in PROFESSION_HOSTS[family]
            and re.fullmatch(r"[a-z0-9-]{1,40}", unit) and re.fullmatch(r"/[A-Za-z0-9_/%.-]+\.(?:csv|zip)", url.path, re.I)
        )
        if not allowed or bool(self.member) != url.path.lower().endswith(".zip"):
            raise ValueError("Use the official artifact URL and name the data member of a ZIP.")
        modern = mapped or family in {"irs", "nppes"} or dba or family == "dbpr" and unit not in DBPR_LEGACY
        automatic = (info.context or {}).get("bootstrap")
        packaged = automatic is not None and automatic == bootstrap_artifact(self.artifact_url) and (
            self.unit, self.member) in automatic.units and self.layout == automatic.layout
        if modern and not packaged and (not self.approval or self.expected_records is None):
            raise ValueError("Provide dated source approval and a verified admitted record count.")
        if self.approval and (
                not {"id", "name", "role"} <= set(self.approval.fields)
                or self.approval.reviewed_on > self.retrieved_at.date()):
            raise ValueError("Approval must cover these fields and predate pickup.")
        if self.columns and "business_phone" in self.columns and (
                family not in {"dbpr", "mqa", "bar"} or "business_phone" not in self.approval.fields):
            raise ValueError("The publisher must explicitly approve its business or practice telephone column.")
        if self.legal_entity_fields is not None and (self.layout != "dor-public-nal-v1"
                or len(set(self.legal_entity_fields)) != 2
                or any(not re.fullmatch(r"[A-Z][A-Z0-9_]{0,23}", item) for item in self.legal_entity_fields)):
            raise ValueError("Pin separate publisher legal entity type and ID fields for the NAL format.")
        if self.legal_entity_registry and (not self.legal_entity_fields or not self.approval
                                           or "official_links" not in self.approval.fields):
            raise ValueError("The publisher's legal entity ID namespace must be approved explicitly.")
        if (self.retrieved_at.tzinfo is None or self.expires_at.tzinfo is None or self.retrieved_at > now_utc() + timedelta(minutes=1)
                or self.expires_at <= max(now_utc(), self.retrieved_at)
                or self.expires_at - self.retrieved_at > timedelta(days={"dbpr": 28, "sunbiz": 125, "dor": 395,
                                                                        "irs": 395, "nppes": 40, "faa-airmen": 45,
                                                                        "faa-aircraft": 10, "fcc": 21,
                                                                        **dict.fromkeys(PROFESSION_HOSTS, 90)}[family])
                or self.publication > self.retrieved_at.astimezone(timezone.utc).date()):
            raise ValueError("Use the UTC pickup time, publication date and an active bounded expiry.")
        return self


class SnapshotQuery(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    text: str = Field(min_length=1, max_length=150)
    city: str = Field(default="", max_length=60)
    county: str = Field(default="", max_length=40)
    exact_id: bool = Field(default=False, strict=True)
    prefix: bool = Field(default=False, strict=True)
    phone: bool = Field(default=False, strict=True)


@dataclass(frozen=True)
class Row:
    identifier: str
    role: str
    name: str
    city: str = ""
    county: str = ""
    status: str = ""
    locator: str = ""
    organization: str = ""
    context: dict | None = None
    street_key: tuple[str, str, tuple[str, ...]] | None = field(default=None, repr=False, compare=False)
    business_phone: str = ""


PHONE_LABEL = "Published Business / Registry Phone"


def phone_digits(value):
    value = value.strip()
    if not re.fullmatch(r"(?:\+?1[ .-]?)?(?:[2-9][0-9]{2}|\([2-9][0-9]{2}\))[ .-]?[2-9][0-9]{2}[ .-]?[0-9]{4}", value):
        return ""
    return "".join(char for char in value if char.isascii() and char.isdecimal())[-10:]


def format_phone(digits):
    return f"({digits[:3]}) {digits[3:6]}-{digits[6:]}"


def snapshot_street(lines, city, state, zip_code):
    street = " ".join(line.strip() for line in lines if line.strip())
    place = place_key(clean(city))
    if (state.strip().upper() == "FL" and place and re.fullmatch(r"\d{5}(?:-?\d{4})?", zip_code.strip())
            and not PROTECTED.search(street) and (parts := street_parts(street))):
        return place, zip_code.strip()[:5], parts[0]
    return None


def clean(value):
    value = " ".join(value.split())
    if (len(value) > 250 or (value and not value.isprintable()) or not allowed_value(value)
            or value.casefold() in {"not available", "not disclosed", "name removed", "unknown"}
            or any(char in value for char in "<>@")):
        return ""
    return value


def dbpr_rows(lines, unit, statistics):
    for line, physical in enumerate(lines, 1):
        try:
            raw = next(csv.reader([physical], strict=True))
        except csv.Error:
            statistics["malformed_rows"] += 1
            continue
        if not raw:
            continue
        if line == 1 and len(raw) > 12 and re.search(r"board|profession|occupation|county|code", raw[0], re.I):
            continue
        if len(raw) not in {21, 22, 23, 24} or not raw[0].strip().isdigit():
            statistics["malformed_rows"] += 1
            continue
        statistics["validated_rows"] += 1
        if raw[9].strip().upper() != "FL":
            continue
        if unit == "RE_rgn14.csv" and raw[12].strip():
            statistics["florida_primary_ids"] = statistics.get("florida_primary_ids", 0) + 1
        if any(PROTECTED.search(value) for value in raw[2:11]):
            continue
        identifier = raw[20].strip() if len(raw) > 20 and raw[20].strip() else raw[12].strip()
        yield Row(identifier.upper(), DBPR_FILES[unit], clean(raw[2]), clean(raw[8]), status=clean(raw[13]),
                  locator=f"CSV record {line}", organization=clean(raw[3]),
                  street_key=snapshot_street(raw[5:8], raw[8], raw[9], raw[10]))


def dbpr_trade_rows(lines, unit, layout, statistics):
    for line, raw in enumerate(csv.reader(lines, strict=True), 1):
        if not raw or line == 1 and re.search(r"license|board", raw[0], re.I):
            continue
        if layout == "dbpr-accountancy-17":
            if len(raw) != 17:
                statistics["malformed_rows"] += 1
                continue
            code, pid, name, dba, city, state, status = (raw[i] for i in (2, 3, 4, 5, 9, 10, 13))
            role = {"0101": "Certified public accountant", "0102": "Accountancy firm"}.get(code.strip(), DBPR_FILES[unit])
        else:
            expected = {33, 34} if unit.startswith("hrfood") else {31, 32}
            if len(raw) not in expected or raw[0].strip() != "200":
                statistics["malformed_rows"] += 1
                continue
            code, pid, name, dba, city, state, status = (raw[i] for i in (1, 26, 2, 14, 19, 20, 27))
            role = DBPR_FILES[unit]
        statistics["validated_rows"] += 1
        if state.strip().upper() == "FL" and not any(PROTECTED.search(value) for value in raw):
            yield Row(pid.strip().upper(), role, clean(dba or name), clean(city), status=clean(status),
                      locator=f"CSV record {line}, license type {clean(code)}", organization=clean(name) if dba else "",
                      business_phone=phone_digits(raw[23]) if layout == "dbpr-hospitality" else "")


def publisher_license_rows(lines, manifest):
    reader = csv.DictReader(lines, strict=True)
    columns = manifest.columns
    if (not reader.fieldnames or len(set(reader.fieldnames)) != len(reader.fieldnames)
            or not set(columns.values()) <= set(reader.fieldnames)):
        raise ValueError("The published license headers differ from the approved schema.")
    guard = {field for field in reader.fieldnames if field.upper() in PROTECTION}
    if columns.get("protected"):
        guard.add(columns["protected"])
    for row in reader:
        if None in row or None in row.values():
            raise ValueError("Unexpected publisher license row width.")
        val = lambda key: row.get(columns.get(key, ""), "").strip()
        if val("state") != "FL" or any(row[field].strip().upper() not in {"", "0", "N", "NO", "FALSE"} for field in guard):
            continue
        name = val("name") or " ".join(filter(None, (val("given"), val("surname"))))
        if clean(name) and clean(val("role")):
            yield Row(val("id").upper(), clean(val("role")), clean(name), clean(val("city")), status=clean(val("status")),
                      locator=f"CSV record {reader.line_num}", business_phone=phone_digits(val("business_phone")))


def faa_rows(lines, layout):
    reader = csv.reader(lines, strict=True)
    header = [re.sub(r"[^A-Z0-9]", "", value.upper()) for value in next(reader, ())]
    aircraft = layout == "faa-aircraft-master"
    required = ("NNUMBER", "NAME", "CITY", "STATE") if aircraft else ("UNIQUEID", "FIRST", "LAST", "CITY", "STATE")
    aliases = {"FIRST": {"FIRSTNAME", "FIRSTMIDDLENAME", "FIRSTANDMIDDLENAME"},
               "LAST": {"LASTNAME", "LASTNAMESUFFIX", "LASTNAMEANDSUFFIX"}}
    positions = []
    for field in required:
        found = [i for i, value in enumerate(header) if value in aliases.get(field, {field})]
        if len(found) != 1:
            raise ValueError("The FAA columns differ from the published layout.")
        positions.append(found[0])
    for raw in reader:
        if not raw:
            continue
        if len(raw) != len(header):
            raise ValueError("Unexpected FAA record width.")
        if any(PROTECTED.search(value) for value in raw):
            continue
        identifier, *names, city, state = (raw[i].strip() for i in positions)
        pattern = r"[1-9][A-Z0-9]{0,4}" if aircraft else r"[AC][0-9]{7}"
        if state == "FL" and re.fullmatch(pattern, identifier):
            yield Row("N" + identifier if aircraft else identifier,
                      "Aircraft registrant as published" if aircraft else "Airman as published",
                      clean(" ".join(names)), clean(city), locator=f"CSV record {reader.line_num}")


def fcc_amateur_rows(lines):
    for number, line in enumerate(lines, 1):
        if not line:
            continue
        raw = line.split("|")
        if not 23 <= len(raw) <= 32 or raw[0] != "EN" or not re.fullmatch(r"[0-9]{1,9}", raw[1]):
            raise ValueError("Unexpected FCC Entity record layout.")
        if raw[5] != "L" or raw[17].strip() != "FL" or any(PROTECTED.search(value) for value in raw):
            continue
        call = raw[4].strip()
        name = raw[7].strip() or " ".join(value.strip() for value in raw[8:12])
        if re.fullmatch(r"[A-Z0-9]{3,10}", call):
            yield Row(call, "Amateur radio licensee as published", clean(name), clean(raw[16]),
                      locator=f"EN record {number}, ULS ID {raw[1]}")


def dba_rows(lines, manifest):
    layout = manifest.fixed_width
    for line, raw in enumerate(lines, 1):
        if len(raw) != layout.width:
            raise ValueError(f"Unexpected Sunbiz fixed-width record at row {line}.")
        if PROTECTED.search(raw):
            continue
        fields = {name: clean(raw[start - 1:end]) for name, (start, end) in layout.columns.items()}
        identifier = fields["id"].upper()
        if not re.fullmatch(r"[A-Z0-9]{6,12}", identifier):
            raise ValueError(f"Unexpected Sunbiz registration ID at row {line}.")
        corporation = fields.get("corporation", "").upper()
        context = {"corporate_filing": corporation} if re.fullmatch(r"[A-Z][A-Z0-9]{5,11}", corporation) else {}
        if manifest.layout == "sunbiz-event-fixed":
            event = fields["event"]
            if not event:
                raise ValueError("The approved event code is absent.")
            yield Row(identifier, "Fictitious name filing event", event, locator=f"Event record {line}",
                      context={**context, "event_date": fields.get("date", "")})
            continue
        name = fields["name"]
        if name:
            yield Row(identifier, "Fictitious name", name, fields.get("city", ""), status=fields.get("status", ""),
                      locator=f"Registration record {line}", context=context,
                      business_phone=phone_digits(fields.get("business_phone", "")))
            if owner := fields.get("owner"):
                yield Row(identifier, "Registrant as filed", owner, locator=f"Registration record {line}, registrant",
                          organization=name, context=context)


def irs_officers(data, object_id):
    if len(data) > 2_000_000 or b"\x00" in data or re.search(rb"<!\s*(?:ENTITY|DOCTYPE)", data, re.I):
        raise ValueError("The IRS filing exceeds the XML policy.")
    root = ElementTree.fromstring(data)
    ns = {"i": "http://www.irs.gov/efile"}
    header = root.find("i:ReturnHeader", ns)
    form = root.find("i:ReturnData/i:IRS990", ns)
    if header is None or form is None or header.findtext("i:ReturnTypeCd", namespaces=ns) != "990":
        return []
    ein = header.findtext("i:Filer/i:EIN", "", ns)
    state = header.findtext("i:Filer/i:USAddress/i:StateAbbreviationCd", "", ns)
    period = header.findtext("i:TaxPeriodEndDt", "", ns)
    if state != "FL" or not re.fullmatch(r"\d{9}", ein) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", period):
        return []
    org = clean(header.findtext("i:Filer/i:BusinessName/i:BusinessNameLine1Txt", "", ns))
    rows = []
    for number, group in enumerate(form.findall("i:Form990PartVIISectionAGrp", ns), 1):
        title = clean(group.findtext("i:TitleTxt", "", ns))
        name = clean(group.findtext("i:PersonNm", "", ns))
        if name and title and any(group.findtext(f"i:{tag}", "", ns) in {"1", "true", "X"} for tag in (
                "IndividualTrusteeOrDirectorInd", "OfficerInd", "InstitutionalTrusteeInd", "FormerOfcrDirectorTrusteeInd")):
            rows.append(Row(object_id, f"Form 990 Part VII: {title}", name, locator=f"Part VII A, row {number}",
                            organization=org, context={"ein": ein, "tax_period": period, "form": "990",
                                "amended": header.findtext("i:AmendedReturnInd", "", ns) in {"1", "true", "X"}}))
    return rows


def nppes_rows(lines, manifest):
    reader = csv.DictReader(lines, strict=True)
    deactivation = manifest.layout == "nppes-deactivation-v2"
    keys = {"NPI", "NPI Deactivation Date"}
    if not deactivation:
        keys |= {"Entity Type Code", "Provider Last Name (Legal Name)", "Provider First Name",
                 "Provider Organization Name (Legal Business Name)", "Provider Business Practice Location Address State Name",
                 "Provider Business Practice Location Address City Name", "Healthcare Provider Taxonomy Code_1"}
    if not reader.fieldnames or not keys <= set(reader.fieldnames) or len(set(reader.fieldnames)) != len(reader.fieldnames):
        raise ValueError("NPPES V2 headers differ from the approved release.")
    for row in reader:
        if None in row or None in row.values() or not re.fullmatch(r"\d{10}", row["NPI"]):
            raise ValueError("Invalid NPPES row.")
        npi = row["NPI"]
        if deactivation or row["NPI Deactivation Date"] and not row.get("NPI Reactivation Date"):
            yield Row(npi, "NPI deactivation as published", "", locator=f"CSV record {reader.line_num}")
            continue
        if row["Provider Business Practice Location Address State Name"] != "FL":
            continue
        kind = row["Entity Type Code"]
        if kind not in {"1", "2"}:
            continue
        name = (row["Provider Organization Name (Legal Business Name)"] if kind == "2" else
                " ".join((row["Provider First Name"], row["Provider Last Name (Legal Name)"])))
        taxonomy = [row.get(f"Healthcare Provider Taxonomy Code_{number}", "") for number in range(1, 16)]
        yield Row(npi, f"NPI Type {kind} enumeration", clean(name),
                  clean(row["Provider Business Practice Location Address City Name"]), locator=f"CSV record {reader.line_num}",
                  context={"taxonomy": [code for code in taxonomy if re.fullmatch(r"[A-Z0-9]{10}", code)]},
                  business_phone=phone_digits(row.get("Provider Business Practice Location Address Telephone Number", "")))


def sunbiz_rows(lines, unit):
    for line, raw in enumerate(lines, 1):
        if len(raw) != 1440 or not re.fullmatch(r"[A-Z0-9]{6,12}", raw[:12].strip()):
            raise ValueError(f"Unexpected Sunbiz layout at record {line}.")
        identifier, name = raw[:12].strip(), clean(raw[12:204])
        if unit != "daily" and not identifier.endswith(unit):
            raise ValueError("Corporation outside the declared publisher shard.")
        if not name or PROTECTED.search(raw[220:472]):
            continue
        city = clean(raw[304:332]) if raw[332:334] == "FL" else ""
        status = {"A": "Active", "I": "Inactive"}.get(raw[204], "")
        # Published Corporate File Definitions positions 221–344 and 588–668, converted to zero-based slices.
        principal = snapshot_street((raw[220:262], raw[262:304]), raw[304:332], raw[332:334], raw[334:343])
        yield Row(identifier, "Sunbiz entity", name, city, status=status, locator=f"Corporate record {line}", street_key=principal)
        agent = clean(raw[544:586])
        if agent and raw[586] in {"P", "C"} and not PROTECTED.search(raw[544:668]):
            street = snapshot_street((raw[587:629],), raw[629:657], raw[657:659], raw[659:668])
            yield Row(identifier, "Registered agent", agent, status=status, locator=f"Corporate record {line}, registered agent",
                      organization=name, street_key=street)
        for slot, start in enumerate(range(668, 1436, 128), 1):
            title, kind = clean(raw[start:start + 4]), raw[start + 4]
            officer = clean(raw[start + 5:start + 47])
            if title and officer and kind in {"P", "C"} and not PROTECTED.search(raw[start:start + 128]):
                role = {"D": "Director", "MGR": "Manager"}.get(title, f"Published officer title {title}")
                yield Row(identifier, role, officer, status=status, locator=f"Corporate record {line}, officer {slot}", organization=name)


def address_comparison(row):
    def address(parts):
        if not all(row.get(part, "").strip() for part in (parts[0], parts[2], parts[3])):
            return ()
        if not re.fullmatch(r"\d{5}(?:-?\d{4})?", row[parts[3]].strip()):
            return ()
        if any(PROTECTED.search(row.get(part, "")) for part in parts):
            return ()
        tokens = re.findall(r"[A-Z0-9]+", " ".join(row.get(part, "").strip() for part in parts[:-1]).upper())
        return tuple(ADDR_LABELS.get(token, token) for token in tokens) + (row[parts[-1]].strip()[:5],)

    situs = address(("PHY_ADDR1", "PHY_ADDR2", "PHY_CITY", "PHY_ZIPCD"))
    mailing = address(("OWN_ADDR1", "OWN_ADDR2", "OWN_CITY", "OWN_ZIPCD"))
    if not situs or not mailing:
        return "unavailable"
    state = row.get("OWN_STATE", row.get("OWN_STATE_", "")).strip().upper()
    if not re.fullmatch(r"[A-Z]{2}", state):
        return "unavailable"
    return "matches" if situs == mailing and state == "FL" else "differs"


def dor_rows(lines, manifest):
    rows = csv.reader(lines, strict=True)
    header = [field.strip().upper() for field in next(rows, [])]
    fips = manifest.unit.split(":")[1]
    county = DATA["counties"][fips]
    sdf = manifest.layout == "dor-public-sdf-v1"
    required = {"CO_NO", "PARCEL_ID"} | ({"SALE_YR", "SALE_MO"} if sdf else {"ASMNT_YR", "OWN_NAME", "PHY_CITY", "DOR_UC"})
    if manifest.legal_entity_fields:
        required.update(manifest.legal_entity_fields)
    if len(set(header)) != len(header) or not required <= set(header):
        raise ValueError("Use the approved public DOR CSV header layout.")
    for line, values in enumerate(rows, 2):
        if len(values) != len(header):
            raise ValueError(f"Unexpected DOR column count at record {line}.")
        row = dict(zip(header, values))
        if row["CO_NO"].strip() != str(DOR_COUNTIES[county_key(county)]):
            raise ValueError("DOR county does not match the manifest.")
        if any(row[flag].strip().upper() not in {"", "0", "NO", "N", "FALSE"} for flag in row.keys() & PROTECTION):
            continue
        identifier = row["PARCEL_ID"].strip().upper()
        instrument = clean(row.get("CLERK_NO", ""))
        book, page = clean(row.get("OR_BOOK", "")), clean(row.get("OR_PAGE", ""))
        refs = {key: value for key, value in {"instrument": instrument, "book": book, "page": page}.items()
                if value and ID.fullmatch(value.upper())}
        if sdf:
            year, month = row["SALE_YR"].strip(), row["SALE_MO"].strip()
            if re.fullmatch(r"(?:19|20)\d{2}", year) and month.isascii() and month.isdecimal() and 1 <= int(month) <= 12:
                yield Row(identifier, "Reported sale", "", county=county, locator=f"SDF record {line}",
                          context={**refs, "sale_month": f"{year}-{int(month):02d}"})
            continue
        if row["ASMNT_YR"].strip() != str(manifest.publication.year):
            raise ValueError("Assessment year does not match the manifest.")
        if not row["DOR_UC"].strip().isdigit() or any(PROTECTED.search(row.get(field, "")) for field in
                                                      ("OWN_NAME", "OWN_ADDR1", "OWN_ADDR2", "PHY_ADDR1", "PHY_ADDR2")):
            continue
        name = clean(row["OWN_NAME"])
        if name:
            context = {**refs, "owner_kind": property_owner_kind(name)}
            situs = row.get("PHY_ADDR1", "")
            if (street := street_parts(situs)) and not PROTECTED.search(situs) and allowed_value(street[1]):
                context["street"] = street[1]
            if subdivision := clean(row.get("SUBDIVISION", "") or row.get("SUBDIV_NAME", "") or row.get("PLAT_NAME", "")):
                context["subdivision"] = subdivision
            year = row.get("SALE_YR1", "").strip()
            if re.fullmatch(r"(?:19|20)\d{2}", year):
                context["deed_year"] = year
            if manifest.legal_entity_fields:
                type_field, id_field = manifest.legal_entity_fields
                if (row[type_field].strip().upper() in {"LEGAL ENTITY", "CORPORATION", "LLC"}
                        and ID.fullmatch(row[id_field].strip().upper()) and allowed_value(row[id_field])):
                    context.update(entity_comparison_approved=True, situs_mailing=address_comparison(row))
                    if manifest.legal_entity_registry == "sunbiz" and re.fullmatch(r"[A-Z0-9]{6,12}", row[id_field].strip().upper()):
                        context["corporate_filing"] = row[id_field].strip().upper()
            flag = row.get("HOMESTEAD", "").strip().upper()
            if flag in {"Y", "YES", "1", "N", "NO", "0"}:
                context["homestead_reported"] = "yes" if flag in {"Y", "YES", "1"} else "no"
            yield Row(identifier, "Owner as listed on assessment roll", name, clean(row["PHY_CITY"]), county, locator=f"NAL record {line}",
                      context=context)


@contextmanager
def member_stream(stream, manifest):
    if not manifest.member:
        yield stream
        return
    with zipfile.ZipFile(stream) as archive:
        entries = archive.infolist()
        names = set()
        if len(entries) > 32 or sum(entry.file_size for entry in entries) > MAX_ARCHIVE_EXPANDED[manifest.family]:
            raise ValueError("The archive exceeds the source bounds.")
        for entry in entries:
            name = PurePosixPath(entry.filename)
            if (name.is_absolute() or ".." in name.parts or "\\" in entry.filename or ":" in entry.filename
                    or entry.filename.casefold() in names or entry.flag_bits & 1
                    or stat.S_ISLNK(entry.external_attr >> 16) or entry.file_size > 300 * max(1, entry.compress_size)):
                raise ValueError("The archive contains an unsupported member.")
            names.add(entry.filename.casefold())
        if manifest.member not in archive.namelist():
            raise ValueError("The reviewed data member is absent.")
        selected = archive.getinfo(manifest.member)
        if selected.is_dir() or selected.file_size > MAX_BYTES[manifest.family]:
            raise ValueError("The reviewed member exceeds the source bounds or is a directory.")
        if (not selected.filename.lower().endswith((".csv", ".txt", ".xml"))
                and not (manifest.layout == "fcc-uls-amateur-en" and selected.filename == "EN.dat")):
            raise ValueError("Select a CSV or fixed-width text member.")
        with archive.open(selected) as member:
            yield member


class ArtifactRows:
    def __init__(self, stream, manifest):
        self.stream = stream
        self.manifest = manifest
        self.statistics = {"malformed_rows": 0, "validated_rows": 0}

    def __iter__(self):
        yield from _read_artifact(self.stream, self.manifest, self.statistics)


def read_artifact(stream, manifest):
    return ArtifactRows(stream, manifest)


def _read_artifact(stream, manifest, statistics):
    digest, size = hashlib.sha256(), 0
    while chunk := stream.read(65_536):
        size += len(chunk)
        if size > manifest.bytes:
            raise ValueError("The file exceeds its approved size.")
        digest.update(chunk)
    if size != manifest.bytes or digest.hexdigest() != manifest.sha256:
        raise ValueError("The file size or SHA-256 does not match.")
    stream.seek(0)
    with member_stream(stream, manifest) as source:
        if manifest.family == "irs":
            try:
                yield from irs_officers(source.read(2_000_001), manifest.unit.split(":")[1])
            except ElementTree.ParseError as error:
                raise ValueError("Malformed IRS return XML.") from error
            return
        def lines():
            byte_count = 0
            for number in range(manifest.row_limit + 2):
                raw = source.readline(16_385)
                if not raw:
                    return
                byte_count += len(raw)
                if byte_count > MAX_BYTES[manifest.family] or len(raw) > 16_384 or b"\0" in raw or number > manifest.row_limit:
                    raise ValueError("The source exceeded its byte, line or row allowance.")
                try:
                    yield raw.decode(manifest.encoding).rstrip("\r\n")
                except UnicodeDecodeError:
                    if manifest.family != "dbpr":
                        raise
                    statistics["malformed_rows"] += 1

        unit = manifest.unit.split(":")[1]
        if manifest.layout == "publisher-license-csv":
            rows = publisher_license_rows(lines(), manifest)
        elif manifest.layout in {"dbpr-accountancy-17", "dbpr-hospitality"}:
            rows = dbpr_trade_rows(lines(), unit, manifest.layout, statistics)
        elif manifest.family in {"faa-airmen", "faa-aircraft"}:
            rows = faa_rows(lines(), manifest.layout)
        elif manifest.layout == "fcc-uls-amateur-en":
            rows = fcc_amateur_rows(lines())
        elif manifest.fixed_width:
            rows = dba_rows(lines(), manifest)
        else:
            rows = {"dbpr": lambda: dbpr_rows(lines(), unit, statistics), "sunbiz": lambda: sunbiz_rows(lines(), unit),
                    "dor": lambda: dor_rows(lines(), manifest), "nppes": lambda: nppes_rows(lines(), manifest)}[manifest.family]()
        for row in rows:
            if (row.name or row.role in {"Reported sale", "NPI deactivation as published"}) and ID.fullmatch(row.identifier) and allowed_value(row.identifier):
                yield row
        if manifest.family == "dbpr" and manifest.layout != "publisher-license-csv" and (statistics["validated_rows"] == 0
                                          or statistics["malformed_rows"] > max(1, statistics["validated_rows"] // 100)):
            raise ValueError("DBPR file structure did not meet its record quality bound.")


def main():
    from .storage import ROOT, Storage

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--runtime", type=Path, default=ROOT / ".runtime")
    sub = parser.add_subparsers(dest="operation", required=True)
    sub.add_parser("inventory")
    load = sub.add_parser("import")
    load.add_argument("manifest", type=Path)
    load.add_argument("artifact", type=Path)
    download = sub.add_parser("download-dbpr")
    download.add_argument("manifest", type=Path)
    revoke = sub.add_parser("revoke")
    revoke.add_argument("unit")
    revoke.add_argument("identifier", nargs="?")
    args = parser.parse_args()
    storage = Storage(args.runtime)
    try:
        if args.operation in {"import", "download-dbpr"}:
            with args.manifest.open("rb") as file:
                encoded = file.read(8193)
                if len(encoded) > 8192:
                    raise ValueError("Manifest exceeds the review size limit.")
                manifest = Manifest.model_validate_json(encoded)
            if args.operation == "import":
                with args.artifact.open("rb") as file:
                    output = storage.import_snapshot(manifest, read_artifact(file, manifest))
            else:
                from .transport import RegistryClient

                async def fetch(stream):
                    client = RegistryClient(quota=storage)
                    try:
                        return await client.download_dbpr(manifest, stream)
                    finally:
                        await client.close()

                with tempfile.TemporaryFile(dir=args.runtime) as stream:
                    page = asyncio.run(fetch(stream))
                    reviewed = Manifest.model_validate({**manifest.model_dump(), "retrieved_at": page.retrieved_at})
                    output = storage.import_snapshot(reviewed, read_artifact(stream, reviewed))
        elif args.operation == "revoke":
            output = {"removed": storage.revoke_snapshot(args.unit, args.identifier)}
        else:
            output = storage.snapshot_inventory()
        print(json.dumps(output, ensure_ascii=True, indent=2))
    except (ValueError, OSError, csv.Error, UnicodeError, zipfile.BadZipFile) as error:
        parser.exit(1, f"Snapshot operation refused ({type(error).__name__}). Verify the manifest and publisher layout.\n")


if __name__ == "__main__":
    main()
