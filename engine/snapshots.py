"""Reviewed publisher files enter local snapshots through a bounded, network-free reader."""

import argparse
import csv
import hashlib
import json
import re
import stat
import zipfile
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone
from pathlib import Path, PurePosixPath
from typing import Literal
from urllib.parse import urlsplit

from pydantic import BaseModel, ConfigDict, Field, model_validator

from .geography import DATA, DOR_COUNTIES, county_key, place_key
from .postal_address import street_parts
from .record_policy import PROTECTED, allowed_value
from .resolve import property_owner_kind

DBPR_ROOT = "https://www2.myfloridalicense.com/sto/file_download/extracts/"
DBPR_FILES = {**{f"RE_rgn{i}.csv": "Real estate licensee" for i in range(1, 15)},
              "cilb_certified.csv": "Certified contractor", "cilb_registered.csv": "Registered contractor",
              "lic38cam.csv": "Community association manager", "lic08el.csv": "Electrical contractor",
              "lic48auc.csv": "Auctioneer"}
LAYOUTS = {"dbpr": {"dbpr-license-v1"}, "sunbiz": {"sunbiz-corporate-1440"},
           "dor": {"dor-public-nal-v1", "dor-public-sdf-v1"}}
MAX_BYTES = {"dbpr": 40_000_000, "sunbiz": 3_000_000_000, "dor": 650_000_000}
# The Sunbiz quarterly archive contains ten shards. Read just the reviewed member.
MAX_ARCHIVE_EXPANDED = {**MAX_BYTES, "sunbiz": 10 * MAX_BYTES["sunbiz"]}
ID = re.compile(r"[A-Z0-9][A-Z0-9 ._/-]{0,64}", re.ASCII)
ADDR_LABELS = {"STREET": "ST", "AVENUE": "AVE", "ROAD": "RD", "BOULEVARD": "BLVD", "DRIVE": "DR"}
PROTECTION = {"CONFID_FLG", "CONFIDENTIAL", "PROTECTED", "IS_PROTECTED", "EXEMPT_OWNER"}


def now_utc():
    return datetime.now(timezone.utc)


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
    row_limit: int = Field(gt=0, le=2_000_000, strict=True)
    member: str | None = Field(default=None, max_length=100)
    encoding: Literal["cp1252", "utf-8-sig"] = "cp1252"
    public_distribution_confirmed: Literal[True]
    previous_sha256: str | None = Field(default=None, pattern=r"^[a-f0-9]{64}$")
    expected_records: int | None = Field(default=None, gt=0, le=2_000_000, strict=True)
    legal_entity_fields: tuple[str, str] | None = None

    @property
    def family(self):
        return self.unit.partition(":")[0]

    @property
    def publisher(self):
        return {"dbpr": "Florida DBPR", "sunbiz": "Florida Sunbiz", "dor": "Florida DOR"}[self.family]

    @model_validator(mode="after")
    def approved_unit(self):
        family, _, unit = self.unit.partition(":")
        url = urlsplit(self.artifact_url)
        if (not self.artifact_url.isascii() or any(ord(char) < 33 or ord(char) == 127 for char in self.artifact_url)
                or "\\" in self.artifact_url or url.query or url.fragment or url.scheme != "https"
                or any(part in {".", ".."} for part in url.path.split("/"))
                or self.layout not in LAYOUTS.get(family, ()) or self.bytes > MAX_BYTES.get(family, 0)):
            raise ValueError("Use an approved, bounded public snapshot manifest.")
        allowed = (
            family == "dbpr" and unit in DBPR_FILES and self.artifact_url == DBPR_ROOT + unit
            or family == "sunbiz" and url.netloc == "sftp.floridados.gov" and (
                re.fullmatch(r"[0-9]", unit) and re.fullmatch(r"/(?:public/)?doc/quarterly/cor/cordata[0-9]?\.zip", url.path, re.I)
                or unit == "daily" and url.path in {f"/doc/cor/{self.publication:%Y%m%d}c.txt",
                                                      f"/public/doc/cor/{self.publication:%Y%m%d}c.txt"}
            )
            or family == "dor" and unit.partition(":")[0] in DATA["counties"]
            and unit.partition(":")[2] == self.layout.split("-")[2]
            and url.netloc in {"www.floridarevenue.com", "floridarevenue.com"}
            and re.fullmatch(r"/property/(?:[A-Za-z0-9_ .%-]+/)*[A-Za-z0-9_ .%-]+\.(?:csv|zip)", url.path, re.I)
            and re.fullmatch(r"[A-Za-z0-9_./-]+", url.path.replace("%20", "_"))
        )
        if not allowed or bool(self.member) != url.path.lower().endswith(".zip"):
            raise ValueError("Use the official artifact URL and name the data member of a ZIP.")
        if self.legal_entity_fields is not None and (self.layout != "dor-public-nal-v1"
                or len(set(self.legal_entity_fields)) != 2
                or any(not re.fullmatch(r"[A-Z][A-Z0-9_]{0,23}", item) for item in self.legal_entity_fields)):
            raise ValueError("Pin separate publisher legal entity type and ID fields for the NAL format.")
        if (self.retrieved_at.tzinfo is None or self.expires_at.tzinfo is None or self.retrieved_at > now_utc() + timedelta(minutes=1)
                or self.expires_at <= max(now_utc(), self.retrieved_at)
                or self.expires_at - self.retrieved_at > timedelta(days={"dbpr": 28, "sunbiz": 125, "dor": 395}[family])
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
        if raw[9].strip().upper() != "FL" or any(PROTECTED.search(value) for value in raw[2:11]):
            continue
        identifier = raw[20].strip() if len(raw) > 20 and raw[20].strip() else raw[12].strip()
        yield Row(identifier.upper(), DBPR_FILES[unit], clean(raw[2]), clean(raw[8]), status=clean(raw[13]),
                  locator=f"CSV record {line}", organization=clean(raw[3]),
                  street_key=snapshot_street(raw[5:8], raw[8], raw[9], raw[10]))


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
        if not selected.filename.lower().endswith((".csv", ".txt")):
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
        rows = {"dbpr": lambda: dbpr_rows(lines(), unit, statistics), "sunbiz": lambda: sunbiz_rows(lines(), unit),
                "dor": lambda: dor_rows(lines(), manifest)}[manifest.family]()
        for row in rows:
            if (row.name or row.role == "Reported sale") and ID.fullmatch(row.identifier) and allowed_value(row.identifier):
                yield row
        if manifest.family == "dbpr" and (statistics["validated_rows"] == 0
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
    revoke = sub.add_parser("revoke")
    revoke.add_argument("unit")
    revoke.add_argument("identifier", nargs="?")
    args = parser.parse_args()
    storage = Storage(args.runtime)
    try:
        if args.operation == "import":
            with args.manifest.open("rb") as file:
                manifest = Manifest.model_validate_json(file.read(8193))
            with args.artifact.open("rb") as file:
                output = storage.import_snapshot(manifest, read_artifact(file, manifest))
        elif args.operation == "revoke":
            output = {"removed": storage.revoke_snapshot(args.unit, args.identifier)}
        else:
            output = storage.snapshot_inventory()
        print(json.dumps(output, ensure_ascii=True, indent=2))
    except (ValueError, OSError, csv.Error, UnicodeError, zipfile.BadZipFile) as error:
        parser.exit(1, f"Snapshot operation refused ({type(error).__name__}). Verify the manifest and publisher layout.\n")


if __name__ == "__main__":
    main()
