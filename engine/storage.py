from __future__ import annotations

import hashlib
import hmac
import json
import os
import re
import sqlite3
import threading
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Literal
from uuid import uuid4

from pydantic import ValidationError

from .models import (DISCOVERY_POLICY, BriefingLine, Candidate, ContextRecord, Coverage, ExecutiveBriefing, Fact, Record, ResearchPivot, Search,
                     SearchResult, SparseSearch)
from .social import POLICY as SOCIAL_POLICY
from .record_policy import public_record
from .geography import county_key, place_key
from .resolve import corporate_key, display_person_name
from .snapshots import DBPR_FILES, ID, PHONE_LABEL, format_phone, phone_digits

ROOT = Path(__file__).resolve().parents[1]
SESSION_STREET_ROWS = 100_000
SCHEMA = f"""
BEGIN IMMEDIATE;
CREATE TABLE IF NOT EXISTS queries (
  id TEXT PRIMARY KEY, created_at TEXT NOT NULL, mode TEXT NOT NULL CHECK (mode IN ('live','offline')),
  input TEXT NOT NULL, coverage TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS raw_records (
  query_id TEXT NOT NULL REFERENCES queries ON DELETE CASCADE, record_key TEXT NOT NULL,
  source_url TEXT NOT NULL, retrieved_at TEXT NOT NULL, payload TEXT NOT NULL,
  PRIMARY KEY(query_id, record_key)
);
CREATE TABLE IF NOT EXISTS resolved_entities (
  id TEXT PRIMARY KEY, query_id TEXT NOT NULL REFERENCES queries ON DELETE CASCADE,
  confidence INTEGER NOT NULL CHECK (confidence BETWEEN 0 AND 100), payload TEXT NOT NULL,
  UNIQUE(id, query_id)
);
CREATE TABLE IF NOT EXISTS entity_attributes (
  entity_id TEXT NOT NULL, query_id TEXT NOT NULL, position INTEGER NOT NULL,
  record_key TEXT NOT NULL, payload TEXT NOT NULL, PRIMARY KEY(entity_id, position),
  FOREIGN KEY(entity_id, query_id) REFERENCES resolved_entities(id, query_id) ON DELETE CASCADE,
  FOREIGN KEY(query_id, record_key) REFERENCES raw_records ON DELETE CASCADE
);
CREATE TABLE IF NOT EXISTS entity_links (
  entity_id TEXT NOT NULL, position INTEGER NOT NULL, relation TEXT NOT NULL, reported_name TEXT NOT NULL,
  PRIMARY KEY(entity_id, position),
  FOREIGN KEY(entity_id, position) REFERENCES entity_attributes ON DELETE CASCADE
);
CREATE TABLE IF NOT EXISTS dossiers (
  id TEXT PRIMARY KEY, entity_id TEXT NOT NULL REFERENCES resolved_entities ON DELETE CASCADE,
  format TEXT NOT NULL CHECK (format IN ('md','json')), created_at TEXT NOT NULL, content TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS social_observations (
  id TEXT PRIMARY KEY, entity_id TEXT NOT NULL REFERENCES resolved_entities ON DELETE CASCADE,
  url TEXT NOT NULL, platform TEXT NOT NULL, locator TEXT NOT NULL, observed_at REAL NOT NULL,
  policy TEXT NOT NULL, action TEXT NOT NULL CHECK(action IN ('pin','revoke'))
);
CREATE INDEX IF NOT EXISTS social_entity_url ON social_observations(entity_id,url);
CREATE TABLE IF NOT EXISTS dossier_social (
  dossier_id TEXT NOT NULL REFERENCES dossiers ON DELETE CASCADE,
  observation_id TEXT NOT NULL REFERENCES social_observations ON DELETE CASCADE,
  PRIMARY KEY(dossier_id,observation_id)
);
CREATE TABLE IF NOT EXISTS reference_photos (
  entity_id TEXT PRIMARY KEY REFERENCES resolved_entities ON DELETE CASCADE,
  file_id TEXT NOT NULL, metadata TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS registry_cache (
  cache_key TEXT PRIMARY KEY, stored_at INTEGER NOT NULL, payload TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS provider_cooldown (
  provider TEXT PRIMARY KEY, until REAL NOT NULL, limited INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS provider_dispatch (
  provider TEXT NOT NULL, at REAL NOT NULL, demo INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS provider_bucket (
  provider TEXT PRIMARY KEY, at REAL NOT NULL, tokens REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS provider_route_block (
  route TEXT PRIMARY KEY, at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS provider_failures (
  provider TEXT NOT NULL, at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS provider_breaker (
  provider TEXT PRIMARY KEY, until REAL NOT NULL, probe_until REAL NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS provider_dispatch_provider_at ON provider_dispatch(provider, at);
CREATE TABLE IF NOT EXISTS discovery_snapshots (
  query_id TEXT PRIMARY KEY REFERENCES queries ON DELETE CASCADE, summary TEXT NOT NULL, policy TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS run_terminal (
  query_id TEXT PRIMARY KEY REFERENCES queries ON DELETE CASCADE,
  sequence INTEGER NOT NULL, owner_digest TEXT, epoch INTEGER NOT NULL, owner_epoch INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS parcel_slices (
  scope TEXT PRIMARY KEY, policy TEXT NOT NULL, expires REAL NOT NULL, capped INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS parcel_slice_owners (
  scope TEXT REFERENCES parcel_slices ON DELETE CASCADE, given TEXT NOT NULL, record_key TEXT NOT NULL,
  payload TEXT NOT NULL, PRIMARY KEY(scope, given, record_key)
);
CREATE INDEX IF NOT EXISTS resolved_query ON resolved_entities(query_id);
CREATE INDEX IF NOT EXISTS raw_retrieved ON raw_records(retrieved_at);
CREATE VIRTUAL TABLE IF NOT EXISTS evidence_fts USING fts5(
  value, entity_id UNINDEXED, tokenize='unicode61'
);
CREATE TABLE IF NOT EXISTS index_migrations(name TEXT PRIMARY KEY);
CREATE TABLE IF NOT EXISTS snapshot_watermark(unit TEXT PRIMARY KEY, publication TEXT NOT NULL, sha256 TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS official_snapshot(unit TEXT PRIMARY KEY, family TEXT NOT NULL, publication TEXT NOT NULL,
  expires REAL NOT NULL, receipt TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS official_record(
  rowid INTEGER PRIMARY KEY, unit TEXT NOT NULL REFERENCES official_snapshot ON DELETE CASCADE,
  family TEXT NOT NULL, publisher_id TEXT NOT NULL, role TEXT NOT NULL, name TEXT NOT NULL,
  city TEXT NOT NULL, city_key TEXT NOT NULL, county TEXT NOT NULL, county_key TEXT NOT NULL,
  status TEXT NOT NULL, locator TEXT NOT NULL, organization TEXT NOT NULL, entity_key TEXT,
  context TEXT NOT NULL, UNIQUE(unit,publisher_id,role,locator));
CREATE INDEX IF NOT EXISTS official_exact ON official_record(publisher_id,unit,role,name);
CREATE INDEX IF NOT EXISTS official_unit_city ON official_record(unit,city_key,publisher_id);
CREATE INDEX IF NOT EXISTS official_latest_entity ON official_record(family,publisher_id);
CREATE INDEX IF NOT EXISTS official_legal_name ON official_record(family,entity_key);
CREATE INDEX IF NOT EXISTS official_entity_name ON official_record(family,role,name COLLATE NOCASE);
CREATE INDEX IF NOT EXISTS official_roll_street ON official_record(county_key,city_key,json_extract(context,'$.street'))
  WHERE family='dor' AND role='Owner as listed on assessment roll';
CREATE INDEX IF NOT EXISTS official_roll_subdivision ON official_record(county_key,city_key,json_extract(context,'$.subdivision'))
  WHERE family='dor' AND role='Owner as listed on assessment roll';
CREATE TABLE IF NOT EXISTS sunbiz_versions(publisher_id TEXT PRIMARY KEY, unit TEXT NOT NULL, publication TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS official_revocation(scope TEXT NOT NULL, publisher_id TEXT NOT NULL, PRIMARY KEY(scope,publisher_id));
CREATE VIRTUAL TABLE IF NOT EXISTS official_fts USING fts5(name,organization,content='official_record',content_rowid='rowid',
  tokenize='unicode61 remove_diacritics 2',prefix='2 3 4');
CREATE TRIGGER IF NOT EXISTS official_insert AFTER INSERT ON official_record BEGIN
  INSERT INTO official_fts(rowid,name,organization) VALUES(new.rowid,new.name,new.organization);
END;
CREATE TRIGGER IF NOT EXISTS official_delete AFTER DELETE ON official_record BEGIN
  INSERT INTO official_fts(official_fts,rowid,name,organization) VALUES('delete',old.rowid,old.name,old.organization);
END;
CREATE TABLE IF NOT EXISTS official_phone(
  record_id INTEGER PRIMARY KEY REFERENCES official_record(rowid) ON DELETE CASCADE, digits TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS official_phone_exact ON official_phone(digits,record_id);
CREATE VIRTUAL TABLE IF NOT EXISTS official_phone_fts USING fts5(digits,content='official_phone',content_rowid='record_id');
CREATE TRIGGER IF NOT EXISTS official_phone_record_insert AFTER INSERT ON official_record
  WHEN json_extract(new.context,'$.business_phone') IS NOT NULL BEGIN
    INSERT INTO official_phone(record_id,digits) VALUES(new.rowid,json_extract(new.context,'$.business_phone'));
  END;
CREATE TRIGGER IF NOT EXISTS official_phone_insert AFTER INSERT ON official_phone BEGIN
  INSERT INTO official_phone_fts(rowid,digits) VALUES(new.record_id,new.digits);
END;
CREATE TRIGGER IF NOT EXISTS official_phone_delete AFTER DELETE ON official_phone BEGIN
  INSERT INTO official_phone_fts(official_phone_fts,rowid,digits) VALUES('delete',old.record_id,old.digits);
END;
CREATE INDEX IF NOT EXISTS official_corporate_ref ON official_record(json_extract(context,'$.corporate_filing'))
  WHERE family IN ('dor','sunbiz');
CREATE INDEX IF NOT EXISTS official_nonprofit_ein ON official_record(json_extract(context,'$.ein')) WHERE family='irs';
CREATE TABLE IF NOT EXISTS nppes_deactivation(npi TEXT PRIMARY KEY, publication TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS capture_owner(entity_id TEXT PRIMARY KEY REFERENCES resolved_entities ON DELETE CASCADE,digest TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS capture_pin(id TEXT PRIMARY KEY,entity_id TEXT NOT NULL REFERENCES capture_owner ON DELETE CASCADE,
  payload TEXT NOT NULL,expires REAL NOT NULL,revoked INTEGER NOT NULL DEFAULT 0);
CREATE INDEX IF NOT EXISTS capture_entity ON capture_pin(entity_id);
CREATE TABLE IF NOT EXISTS dossier_capture(dossier_id TEXT NOT NULL REFERENCES dossiers ON DELETE CASCADE,
  capture_id TEXT NOT NULL REFERENCES capture_pin ON DELETE CASCADE,PRIMARY KEY(dossier_id,capture_id));
CREATE TABLE IF NOT EXISTS artifact_retire(id TEXT PRIMARY KEY,format TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS licensed_dispatch(provider TEXT NOT NULL,trial INTEGER NOT NULL,at REAL NOT NULL);
CREATE TABLE IF NOT EXISTS desk_search (
  query TEXT PRIMARY KEY, opened_at TEXT NOT NULL, bookmarked INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS social_open_budget (
  day TEXT NOT NULL, tab TEXT NOT NULL, opens INTEGER NOT NULL, PRIMARY KEY(day,tab)
);
CREATE INDEX IF NOT EXISTS licensed_provider_at ON licensed_dispatch(provider,at);
CREATE VIEW IF NOT EXISTS indexable_evidence AS
SELECT a.rowid AS attribute_id, a.entity_id, a.payload FROM entity_attributes a
LEFT JOIN discovery_snapshots s ON s.query_id=a.query_id
WHERE (s.policy IS NULL OR s.policy='{DISCOVERY_POLICY}')
  AND COALESCE(json_extract(a.payload,'$.provenance.policy'),'{DISCOVERY_POLICY}')='{DISCOVERY_POLICY}'
  AND json_extract(a.payload,'$.source.provider')!='Federal Election Commission'
  AND json_extract(a.payload,'$.section')!='finance'
  AND COALESCE(json_extract(a.payload,'$.provenance.export'),1)=1;
CREATE TRIGGER IF NOT EXISTS remove_revoked_evidence AFTER UPDATE OF policy ON discovery_snapshots
WHEN old.policy != new.policy BEGIN
    DELETE FROM evidence_fts WHERE rowid IN (SELECT rowid FROM entity_attributes WHERE query_id=new.query_id);
END;
DROP TRIGGER IF EXISTS evidence_fts_insert;
CREATE TRIGGER evidence_fts_insert AFTER INSERT ON entity_attributes BEGIN
  INSERT INTO evidence_fts(rowid,value,entity_id)
  SELECT attribute_id,json_extract(payload,'$.value'),entity_id FROM indexable_evidence
  WHERE attribute_id=new.rowid;
END;
CREATE TRIGGER IF NOT EXISTS evidence_fts_delete AFTER DELETE ON entity_attributes BEGIN
  DELETE FROM evidence_fts WHERE rowid=old.rowid;
END;
DROP TRIGGER IF EXISTS evidence_fts_update;
CREATE TRIGGER evidence_fts_update AFTER UPDATE ON entity_attributes BEGIN
  DELETE FROM evidence_fts WHERE rowid=old.rowid;
  INSERT INTO evidence_fts(rowid,value,entity_id)
  SELECT attribute_id,json_extract(payload,'$.value'),entity_id FROM indexable_evidence
  WHERE attribute_id=new.rowid;
END;
"""


def timestamp() -> str:
    return datetime.now(timezone.utc).isoformat()


def markdown_escape(value: object) -> str:
    text = " ".join(str(value).split())
    return re.sub(r"([!#$%&()*+,./:;<=>?@\[\]\\^`_{|}~\-])", r"\\\1", text)


def fact_identity(fact: Fact):
    return (fact.record_key, fact.section, fact.label, fact.value, fact.relation, fact.source.provider,
            fact.source.record_id, fact.source.url, fact.source.retrieval_url, fact.source.retrieved_at,
            fact.source.response_sha256, fact.provenance.locator if fact.provenance else None)


def cited_briefing(payload: dict, facts: list[Fact]) -> ExecutiveBriefing:
    now = datetime.now(timezone.utc)
    available = {fact_identity(fact): fact for fact in facts if fact.source.record_id
                 and fact.source.provider != "Federal Election Commission"
                 and (not fact.provenance or fact.provenance.allowed(now, exporting=True))}
    lines = []
    follow_ups = []
    for entry in payload["lines"]:
        # Earlier snapshots may have multi-field comparison text. Rebuild atomic lines from canonical fields.
        if len(entry["evidence"]) != 1:
            continue
        embedded = Fact.model_validate(entry["evidence"][0])
        if fact := available.get(fact_identity(embedded)):
            lines.append(BriefingLine.from_fact(fact))
    for entry in payload["follow_ups"]:
        pivot = ResearchPivot.model_validate(entry)
        if fact := available.get(fact_identity(pivot.evidence)):
            follow_ups.append(pivot.model_copy(update={"evidence": fact}))
    return ExecutiveBriefing.model_validate({**payload, "lines": lines, "follow_ups": follow_ups})


class Storage:
    def desk_searches(self, operation, query=""):
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            if operation == "purge":
                db.execute("DELETE FROM desk_search")
            if operation in {"recent", "bookmark"}:
                db.execute("""INSERT INTO desk_search VALUES (?,?,?)
                    ON CONFLICT(query) DO UPDATE SET opened_at=excluded.opened_at,
                    bookmarked=MAX(desk_search.bookmarked,excluded.bookmarked)""",
                           (query, timestamp(), int(operation == "bookmark")))
                db.execute("""DELETE FROM desk_search WHERE query NOT IN
                    (SELECT query FROM desk_search ORDER BY bookmarked DESC, opened_at DESC, query LIMIT 24)""")
            if operation == "remove":
                db.execute("DELETE FROM desk_search WHERE query=?", (query,))
            return [{"query": text, "opened_at": opened, "bookmarked": bool(bookmark)}
                    for text, opened, bookmark in db.execute("SELECT * FROM desk_search ORDER BY opened_at DESC,query")]

    def reserve_social_open(self, tab):
        day = datetime.now(timezone.utc).date().isoformat()
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            db.execute("DELETE FROM social_open_budget WHERE day<>?", (day,))
            total, seen = db.execute("""SELECT COALESCE(SUM(opens),0),
                COALESCE(SUM(CASE WHEN tab=? THEN opens ELSE 0 END),0)
                FROM social_open_budget WHERE day=?""", (tab, day)).fetchone()
            if total >= 24 or seen >= 12:
                return False
            db.execute("""INSERT INTO social_open_budget VALUES (?,?,1)
                ON CONFLICT(day,tab) DO UPDATE SET opens=opens+1""", (day, tab))
            return True

    def __init__(self, directory: Path):
        self.directory = directory
        self._street_index = {}
        self._street_lock = threading.Lock()
        directory.mkdir(parents=True, exist_ok=True)
        self.database = directory / "publicscope.db"
        with self.connect() as db:
            db.execute("PRAGMA journal_mode = WAL")
            db.executescript(SCHEMA)
            if "owner_epoch" not in {row[1] for row in db.execute("PRAGMA table_info(run_terminal)")}:
                db.execute("ALTER TABLE run_terminal ADD COLUMN owner_epoch INTEGER NOT NULL DEFAULT 0")
            db.execute("INSERT INTO evidence_fts(evidence_fts,rank) VALUES ('secure-delete',1)")
            db.execute("INSERT INTO official_fts(official_fts,rank) VALUES ('secure-delete',1)")
            if not db.execute("SELECT 1 FROM index_migrations WHERE name='v6-evidence'").fetchone():
                db.execute("""INSERT INTO evidence_fts(rowid,value,entity_id)
                    SELECT attribute_id,json_extract(payload,'$.value'),entity_id FROM indexable_evidence
                    WHERE attribute_id NOT IN (SELECT rowid FROM evidence_fts)""")
                db.execute("INSERT INTO index_migrations VALUES ('v6-evidence')")
            # Remove interrupted publications before the server accepts requests.
            directory = self.directory / "dossiers"
            if directory.is_dir() and directory.resolve().parent == self.directory.resolve():
                for artifact in directory.iterdir():
                    if re.fullmatch(r"\.[a-f0-9]{32}\.part", artifact.name):
                        artifact.unlink(missing_ok=True)
                    elif match := re.fullmatch(r"publicscope-([a-f0-9]{32})\.(md|json)", artifact.name):
                        if not db.execute("SELECT 1 FROM dossiers WHERE id=? AND format=?", match.groups()).fetchone():
                            artifact.unlink(missing_ok=True)
            self._expire_index(db, timestamp())
            self._invalidate_social_dossiers(db, datetime.now(timezone.utc).timestamp())
            if not db.execute("SELECT 1 FROM index_migrations WHERE name='v7-public-cache'").fetchone():
                db.execute("DELETE FROM registry_cache")
                db.execute("DELETE FROM parcel_slices")
                db.execute("INSERT INTO index_migrations VALUES ('v7-public-cache')")
        self._drain_retired()

    @staticmethod
    def _expire_index(db, now):
        db.execute("""DELETE FROM evidence_fts WHERE rowid IN (
            SELECT rowid FROM entity_attributes
            WHERE julianday(json_extract(payload,'$.provenance.expires_at'))<=julianday(?)
        ) OR rowid NOT IN (SELECT attribute_id FROM indexable_evidence)""", (now,))

    def full_text(self, text: str):
        terms = re.findall(r"[^\W_]+", text[:280], re.UNICODE)[:12]
        if not terms:
            return []
        expression = " AND ".join(f'"{term}"' for term in terms)
        self.purge(expired_only=True)
        with self.connect() as db:
            rows = db.execute("""SELECT a.entity_id, a.payload FROM evidence_fts
                JOIN indexable_evidence a ON a.attribute_id=evidence_fts.rowid
                WHERE evidence_fts MATCH ?
                ORDER BY bm25(evidence_fts), a.entity_id, a.attribute_id LIMIT 50""",
                (expression,)).fetchall()
        return [{"entity_id": entity, "fact": Fact.model_validate_json(payload)} for entity, payload in rows]

    def import_snapshot(self, manifest, values, *, automatic_policy=""):
        receipt = manifest.model_dump(mode="json", exclude={"public_distribution_confirmed"})
        receipt.update(provenance="operator_attested_artifact", imported_at=timestamp(), publisher=manifest.publisher,
                       retrieved_at=manifest.retrieved_at.astimezone(timezone.utc).isoformat(),
                       expires_at=manifest.expires_at.astimezone(timezone.utc).isoformat())
        if automatic_policy:
            receipt.update(provenance="automatic_public_artifact", authorization_url=automatic_policy,
                           integrity="SHA-256 computed on download and verified on read")
        publication = manifest.publication.isoformat()
        family = manifest.family
        scope = manifest.unit
        corporate = manifest.layout == "sunbiz-corporate-1440"
        delta = scope in {"sunbiz:daily", "nppes:fl-weekly", "nppes:fl-deactivation"}
        unit = f"{scope}-{publication}" if delta else scope
        street_index = {}
        street_rows = 0

        def remember(row):
            nonlocal street_rows
            if row.street_key and street_rows < SESSION_STREET_ROWS:
                street_index.setdefault(row.street_key, []).append((row.identifier, row.locator))
                street_rows += 1

        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            previous = db.execute("SELECT publication,sha256 FROM snapshot_watermark WHERE unit=?", (scope,)).fetchone()
            if previous and previous[0] >= publication:
                same = previous == (publication, manifest.sha256)
                if same and db.execute(
                    "SELECT 1 FROM official_snapshot WHERE unit=? AND expires>?", (unit, datetime.now(timezone.utc).timestamp()),
                ).fetchone():
                    for row in values:
                        remember(row)
                    self._activate_street_index(unit, manifest, street_rows, street_index)
                    return {"unit": unit, "status": "already active"}
                if not (same and automatic_policy):
                    raise ValueError("Publication is not newer than the watermark.")
            if delta and previous and manifest.previous_sha256 != previous[1]:
                raise ValueError("Daily publication continuity is unverified. Replay the missing artifact or refresh the baseline.")
            if family == "nppes" and delta:
                baseline = db.execute("SELECT publication,receipt FROM official_snapshot WHERE unit='nppes:fl' AND expires>?",
                                      (datetime.now(timezone.utc).timestamp(),)).fetchone()
                if not baseline or publication < baseline[0] or (not previous and
                        manifest.previous_sha256 != json.loads(baseline[1])["sha256"]):
                    raise ValueError("Apply NPPES deltas to a reviewed current baseline.")
            old_count = db.execute("SELECT count(*) FROM official_record WHERE unit=?", (unit,)).fetchone()[0]
            denied = {row[0] for row in db.execute("SELECT publisher_id FROM official_revocation WHERE scope IN (?,?)", (scope, family))}
            if "" in denied:
                raise ValueError("This source is revoked.")
            db.execute("DELETE FROM official_snapshot WHERE unit=?", (unit,))
            db.execute("INSERT INTO official_snapshot VALUES(?,?,?,?,?)",
                       (unit, family, publication, manifest.expires_at.timestamp(), json.dumps(receipt)))

            def admitted():
                eligible = False
                for row in values:
                    if corporate and row.role == "Sunbiz entity":
                        eligible = row.identifier not in denied and db.execute("""INSERT INTO sunbiz_versions VALUES(?,?,?)
                            ON CONFLICT(publisher_id) DO UPDATE SET unit=excluded.unit,publication=excluded.publication
                            WHERE excluded.publication>sunbiz_versions.publication RETURNING publisher_id""",
                            (row.identifier, unit, publication)).fetchone() is not None
                        if eligible:
                            db.execute("""DELETE FROM official_record WHERE family='sunbiz' AND publisher_id=? AND unit!=?
                                AND (unit GLOB 'sunbiz:[0-9]' OR unit GLOB 'sunbiz:daily-*')""",
                                       (row.identifier, unit))
                    if row.identifier in denied or corporate and not eligible:
                        continue
                    if family == "nppes":
                        if row.role == "NPI deactivation as published":
                            db.execute("""INSERT INTO nppes_deactivation VALUES (?,?) ON CONFLICT(npi) DO UPDATE
                                SET publication=MAX(publication,excluded.publication)""", (row.identifier, publication))
                        else:
                            if db.execute("SELECT 1 FROM nppes_deactivation WHERE npi=?", (row.identifier,)).fetchone():
                                continue
                        if db.execute("""SELECT 1 FROM official_record r JOIN official_snapshot s USING(unit)
                            WHERE r.family='nppes' AND r.publisher_id=? AND s.publication>?""",
                                      (row.identifier, publication)).fetchone():
                            continue
                        db.execute("DELETE FROM official_record WHERE family='nppes' AND publisher_id=? AND unit!=?",
                                   (row.identifier, unit))
                    remember(row)
                    fields = set(manifest.approval.fields) if manifest.approval else None
                    context = dict(row.context or {})
                    if fields is not None:
                        if "taxonomy" not in fields:
                            context.pop("taxonomy", None)
                        if "period" not in fields:
                            for field in ("tax_period", "event_date"):
                                context.pop(field, None)
                        if "official_links" not in fields:
                            context.pop("corporate_filing", None)
                        if "business_phone" in fields and row.business_phone:
                            context["business_phone"] = row.business_phone
                    city = row.city if fields is None or "locality" in fields else ""
                    status = row.status if fields is None or "status" in fields else ""
                    yield (unit, family, row.identifier, row.role, row.name, city, place_key(city), row.county,
                           county_key(row.county), status, row.locator, row.organization,
                           corporate_key(row.name) if row.role == "Sunbiz entity" else None, json.dumps(context))

            db.executemany("""INSERT INTO official_record
                (unit,family,publisher_id,role,name,city,city_key,county,county_key,status,locator,organization,entity_key,context)
                VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)""", admitted())
            count = db.execute("SELECT count(*) FROM official_record WHERE unit=?", (unit,)).fetchone()[0]
            statistics = getattr(values, "statistics", {})
            # The publisher's unknown/out-of-state release can lack primary IDs for every Florida row.
            empty_unknown_region = (scope == "dbpr:RE_rgn14.csv" and automatic_policy and not old_count
                                    and statistics.get("validated_rows", 0) > 0 and not statistics.get("florida_primary_ids"))
            if not count and not empty_unknown_region:
                raise ValueError("Snapshot contained no admissible records.")
            if manifest.expected_records is not None and count != manifest.expected_records:
                raise ValueError("Admitted row count differs from the verified manifest.")
            if old_count >= 100 and abs(count - old_count) > old_count * .05 and manifest.expected_records is None:
                raise ValueError("Unexpected snapshot size change. Provide a verified expected row count before activation.")
            db.execute("INSERT INTO official_fts(official_fts,rank) VALUES('integrity-check',1)")
            db.execute("INSERT INTO official_phone_fts(official_phone_fts,rank) VALUES('integrity-check',1)")
            if family == "dbpr" and hasattr(values, "statistics"):
                receipt.update(values.statistics)
                db.execute("UPDATE official_snapshot SET receipt=? WHERE unit=?", (json.dumps(receipt), unit))
            db.execute("INSERT OR REPLACE INTO snapshot_watermark VALUES(?,?,?)", (scope, publication, manifest.sha256))
        self._activate_street_index(unit, manifest, street_rows, street_index)
        return {"unit": unit, "status": "active", "records": count, "source": receipt}

    def bootstrap_inventory(self):
        with self.connect() as db:
            metadata = db.execute("SELECT unit,expires,receipt FROM official_snapshot ORDER BY unit").fetchall()
            revoked = {scope for scope, in db.execute("SELECT scope FROM official_revocation WHERE publisher_id=''")}
        return {unit: (expires, json.loads(receipt)) for unit, expires, receipt in metadata}, revoked

    def _activate_street_index(self, unit, manifest, street_rows, street_index):
        with self._street_lock:
            self._street_index.pop(unit, None)
            if street_index:
                self._street_index[unit] = (manifest.sha256, manifest.expires_at.timestamp(), street_rows, street_index)
            rows = sum(item[2] for item in self._street_index.values())
            while rows > SESSION_STREET_ROWS:
                rows -= self._street_index.pop(next(iter(self._street_index)))[2]

    def snapshot_inventory(self, *, connection=None, include_counts=True):
        if connection is None:
            with self.connect() as db:
                return self.snapshot_inventory(connection=db, include_counts=include_counts)
        count = "(SELECT count(*) FROM official_record r WHERE r.unit=s.unit)" if include_counts else "0"
        rows = connection.execute(f"SELECT s.unit,s.expires,s.receipt,{count} FROM official_snapshot s ORDER BY s.unit").fetchall()
        now = datetime.now(timezone.utc).timestamp()
        loaded = {unit: {"unit": unit, "status": "active" if expires > now else "expired", "records": count,
                         "source": json.loads(receipt)} for unit, expires, receipt, count in rows}
        return [loaded.get(f"dbpr:{name}", {"unit": f"dbpr:{name}", "status": "listed, no local snapshot"})
                for name in DBPR_FILES] + [row for unit, row in loaded.items()
                                         if unit.removeprefix("dbpr:") not in DBPR_FILES]

    def search_registry_phone(self, number, *, connection=None):
        digits = phone_digits(number)
        if not digits:
            return []
        if connection is None:
            with self.connect() as db:
                return self.search_registry_phone(digits, connection=db)
        rows = connection.execute("""SELECT r.publisher_id,r.role,r.name,r.city,r.county,r.status,r.locator,r.organization,
            r.context,s.receipt FROM official_phone p JOIN official_record r ON p.record_id=r.rowid
            JOIN official_snapshot s USING(unit) WHERE p.digits=? AND s.expires>?
            ORDER BY p.record_id LIMIT 50""", (digits, datetime.now(timezone.utc).timestamp()))
        return [self._snapshot_row(row) for row in rows]

    def nonprofit_roles(self, ein):
        with self.connect() as db:
            rows = db.execute("""SELECT r.publisher_id,r.role,r.name,r.city,r.county,r.status,r.locator,r.organization,
                r.context,s.receipt FROM official_record r JOIN official_snapshot s USING(unit)
                WHERE r.family='irs' AND json_extract(r.context,'$.ein')=? AND s.expires>?
                ORDER BY json_extract(r.context,'$.tax_period') DESC,s.publication DESC,r.publisher_id,r.locator LIMIT 20""",
                              (ein, datetime.now(timezone.utc).timestamp()))
            return [self._snapshot_row(row) for row in rows]

    def search_snapshots(self, query, *, connection=None, unit="", units=(), limit=50, allow_unknown_city=False, locality_only=False):
        if connection is None:
            with self.connect() as db:
                return self.search_snapshots(query, connection=db, unit=unit, units=units, limit=limit,
                                             allow_unknown_city=allow_unknown_city, locality_only=locality_only)
        terms = re.findall(r"[^\W_]+", query.text, re.UNICODE)
        if not terms or len(terms) > 12 or (query.prefix and (query.exact_id or len(terms[-1]) < 3)):
            return []
        clauses = ["s.expires>?"]
        args = [datetime.now(timezone.utc).timestamp()]
        clauses.append("""(r.unit NOT IN ('sunbiz:dba','sunbiz:dba-events') OR EXISTS (
            SELECT 1 FROM official_snapshot pair WHERE pair.unit=CASE r.unit WHEN 'sunbiz:dba'
                THEN 'sunbiz:dba-events' ELSE 'sunbiz:dba' END AND pair.publication=s.publication
                AND pair.expires>?))""")
        args.append(args[0])
        if unit:
            clauses.append("s.unit=?")
            args.append(unit)
        if units:
            clauses.append(f"s.unit IN ({','.join('?' for _ in units)})")
            args.extend(units)
        for field, value in (("city_key", place_key(query.city)), ("county_key", county_key(query.county))):
            if value:
                clauses.append(f"(r.{field}=? OR r.{field}='')" if field == "city_key" and allow_unknown_city else f"r.{field}=?")
                args.append(value)
        ordering_args = []
        if locality_only:
            if not unit or not (query.city or query.county):
                return []
            join = "official_record r"
            order = "r.publisher_id,r.role,r.locator"
        elif query.exact_id:
            join = "official_record r"
            clauses.append("r.publisher_id=?")
            args.append(query.text.upper())
            order = "s.unit,r.publisher_id,r.role,r.locator"
        else:
            join = "official_fts JOIN official_record r ON r.rowid=official_fts.rowid"
            clauses.append("official_fts MATCH ?")
            args.append(" AND ".join(f'"{term}"' for term in terms) + ("*" if query.prefix else ""))
            # BM25 can scan a common term's entire posting list even when the FTS match is selective.
            # Prioritize exact published labels, then give equally eligible records a stable order.
            order = """CASE WHEN r.name=? COLLATE NOCASE THEN 0 WHEN r.organization=? COLLATE NOCASE
                THEN 1 ELSE 2 END,s.unit,r.publisher_id,r.role,r.locator"""
            ordering_args = [query.text, query.text]
        rows = connection.execute(f"""SELECT r.publisher_id,r.role,r.name,r.city,r.county,r.status,r.locator,r.organization,
            r.context,s.receipt FROM {join} JOIN official_snapshot s ON s.unit=r.unit
            WHERE {' AND '.join(clauses)} ORDER BY {order} LIMIT ?""", (*args, *ordering_args, limit))
        return [self._snapshot_row(row) for row in rows]

    def snapshot_entities(self, name, *, connection):
        normalized = corporate_key(name)
        criteria = "r.entity_key=?" if normalized else "r.name=? COLLATE NOCASE"
        rows = connection.execute(f"""SELECT DISTINCT r.publisher_id FROM official_record r
            JOIN official_snapshot s USING(unit) WHERE r.family='sunbiz' AND r.role='Sunbiz entity' AND {criteria}
            AND s.expires>? ORDER BY r.publisher_id LIMIT 2""", (normalized or name, datetime.now(timezone.utc).timestamp())).fetchall()
        return [row[0] for row in rows]

    def corporate_filing_context(self, identifier, *, connection):
        now = datetime.now(timezone.utc).timestamp()
        predicates = """r.family='sunbiz' AND s.expires>? AND
            ((r.publisher_id=? AND (r.unit GLOB 'sunbiz:[0-9]' OR r.unit GLOB 'sunbiz:daily-*'))
            OR (json_extract(r.context,'$.corporate_filing')=? AND r.unit IN ('sunbiz:dba','sunbiz:dba-events')
                AND EXISTS (SELECT 1 FROM official_snapshot pair WHERE pair.unit=CASE r.unit WHEN 'sunbiz:dba'
                    THEN 'sunbiz:dba-events' ELSE 'sunbiz:dba' END AND pair.publication=s.publication AND pair.expires>?)))"""
        params = (now, identifier, identifier, now)
        degree = connection.execute(f"""SELECT count(*) FROM (
            SELECT r.rowid FROM official_record r JOIN official_snapshot s USING(unit) WHERE {predicates} LIMIT 501)""",
                                    params).fetchone()[0]
        if degree > 500:
            return []
        rows = connection.execute(f"""SELECT r.publisher_id,r.role,r.name,r.city,r.county,r.status,r.locator,r.organization,
            r.context,s.receipt FROM official_record r JOIN official_snapshot s USING(unit) WHERE {predicates}
            ORDER BY CASE WHEN r.publisher_id=? THEN 0 ELSE 1 END,
            CASE r.role WHEN 'Sunbiz entity' THEN 0 WHEN 'Fictitious name' THEN 1 WHEN 'Registered agent' THEN 2 ELSE 3 END,
            s.publication DESC,r.publisher_id,r.unit,r.locator LIMIT 20""", (*params, identifier))
        return [self._snapshot_row(row) for row in rows]

    def snapshot_street_matches(self, street, *, connection):
        now = datetime.now(timezone.utc).timestamp()
        with self._street_lock:
            for unit in tuple(self._street_index):
                if self._street_index[unit][1] <= now:
                    del self._street_index[unit]
            refs = [(unit, digest, pair) for unit, (digest, _, _, index) in self._street_index.items()
                    for pair in index.get(street, ())[:8]]
        matches = []
        for unit, digest, (pid, locator) in refs:
            row = connection.execute("""SELECT r.publisher_id,r.role,r.name,r.city,r.county,r.status,r.locator,r.organization,
                r.context,s.receipt FROM official_record r JOIN official_snapshot s USING(unit)
                WHERE r.unit=? AND r.publisher_id=? AND r.locator=? AND s.expires>?
                AND json_extract(s.receipt,'$.sha256')=? LIMIT 1""", (unit, pid, locator, now, digest)).fetchone()
            if row:
                matches.append(self._snapshot_row(row))
        return matches[:16]

    def snapshot_parcel_context(self, parcel, county, city, street, subdivision, *, connection):
        rows = connection.execute("""SELECT r.publisher_id,r.role,'',r.city,r.county,'',r.locator,'',
            r.context,s.receipt FROM official_record r JOIN official_snapshot s USING(unit)
            WHERE r.family='dor' AND r.role='Owner as listed on assessment roll' AND r.county_key=?
            AND r.city_key=? AND s.expires>? AND r.publisher_id<>?
            AND (json_extract(r.context,'$.street')=? OR json_extract(r.context,'$.subdivision')=?)
            ORDER BY r.publisher_id LIMIT 8""", (county_key(county), place_key(city),
                    datetime.now(timezone.utc).timestamp(), parcel, street or None, subdivision or None)).fetchall()
        return [self._snapshot_row(row) for row in rows]

    @staticmethod
    def _snapshot_row(row):
        pid, role, name, city, county, status, locator, org, context, receipt = row
        fields = json.loads(context)
        phone = fields.pop("business_phone", "")
        provenance = json.loads(receipt)
        person_role = not re.search(r"entity|establishment|type 2|fictitious name|accountancy firm", role, re.I)
        if person_role and name and (formatted := display_person_name(name)) != name:
            provenance["reported_name"] = name
            name = formatted
        if not fields.pop("entity_comparison_approved", False):
            fields.pop("situs_mailing", None)
        fields.pop("homestead_code", None)
        return {"publisher_id": pid, "role": role, "name": name, "city": city, "county": county, "status": status,
                "locator": locator, "organization": org, "context": fields, "source": provenance,
                **({"phone": format_phone(phone), "phone_label": PHONE_LABEL} if phone_digits(phone) else {})}

    def snapshot_roles(self, parcel_id, county, roll_unit):
        from .deduction import roll_entity_lookup

        with self.connect() as db:
            db.execute("BEGIN")
            now = datetime.now(timezone.utc).timestamp()
            owner = db.execute("""SELECT r.name,r.context FROM official_record r JOIN official_snapshot s USING(unit)
                WHERE r.unit=? AND r.publisher_id=? AND r.county_key=? AND r.family='dor'
                AND r.role='Owner as listed on assessment roll' AND s.expires>? LIMIT 2""",
                (roll_unit, parcel_id.upper(), county_key(county), now)).fetchall()
            key = roll_entity_lookup(owner)
            if not key:
                return {"status": "abstained", "roles": []}
            entities = db.execute("""SELECT DISTINCT r.publisher_id FROM official_record r JOIN official_snapshot s USING(unit)
                WHERE r.family='sunbiz' AND r.entity_key=? AND s.expires>? LIMIT 2""", (key, now)).fetchall()
            if len(entities) != 1:
                return {"status": "ambiguous" if entities else "no exact entity", "roles": []}
            count = db.execute("""SELECT count(*) FROM official_record r JOIN official_snapshot s USING(unit)
                WHERE r.family='sunbiz' AND r.publisher_id=? AND r.role!='Sunbiz entity' AND s.expires>?""",
                (entities[0][0], now)).fetchone()[0]
            rows = db.execute("""SELECT r.publisher_id,r.role,r.name,r.city,r.county,r.status,r.locator,r.organization,
                r.context,s.receipt FROM official_record r JOIN official_snapshot s USING(unit)
                WHERE r.family='sunbiz' AND r.role='Sunbiz entity' AND r.publisher_id=? AND s.expires>?
                ORDER BY r.locator LIMIT 1""", (entities[0][0], now)).fetchall()
            return {"status": "exact name suggestion", "related_role_count": count,
                    "truncated": False, "roles": [self._snapshot_row(row) for row in rows]}

    def revoke_snapshot(self, unit, identifier=None):
        if not re.fullmatch(r"(?:dbpr|sunbiz|dor|irs|nppes|mqa|bar|dfs|ofr|education|faa-airmen|faa-aircraft|fcc)(?::[A-Za-z0-9_:.-]{1,60})?", unit) or identifier and not ID.fullmatch(identifier.upper()):
            raise ValueError("Invalid snapshot scope or publisher ID.")
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            pid = identifier.upper() if identifier else ""
            db.execute("INSERT OR IGNORE INTO official_revocation VALUES(?,?)", (unit, pid))
            query = "(unit=? OR family=? OR ( ?='sunbiz:daily' AND unit GLOB 'sunbiz:daily-*'))"
            args = (unit, unit, unit)
            targets = db.execute(f"""SELECT DISTINCT json_extract(s.receipt,'$.artifact_url')
                FROM official_record JOIN official_snapshot s USING(unit) WHERE
                (official_record.unit=? OR official_record.family=? OR
                (?='sunbiz:daily' AND official_record.unit GLOB 'sunbiz:daily-*'))
                AND (?='' OR official_record.publisher_id=?)""", (*args, pid, pid)).fetchall()
            if pid:
                removed = db.execute(f"DELETE FROM official_record WHERE {query} AND publisher_id=?", (*args, pid)).rowcount
            else:
                removed = db.execute(f"DELETE FROM official_record WHERE {query}", args).rowcount
                db.execute(f"DELETE FROM official_snapshot WHERE {query}", args)
            for url, in targets:
                db.execute("""INSERT OR IGNORE INTO artifact_retire
                    SELECT id,format FROM dossiers WHERE instr(content,?)>0""", (url,))
                db.execute("DELETE FROM dossiers WHERE instr(content,?)>0", (url,))
        self._drain_retired()
        with self._street_lock:
            for scope in tuple(self._street_index):
                if scope == unit or scope.split(":")[0] == unit or unit == "sunbiz:daily" and scope.startswith(unit + "-"):
                    if not pid:
                        del self._street_index[scope]
                        continue
                    digest, expiry, _, index = self._street_index[scope]
                    filtered = {key: kept for key, pairs in index.items() if (kept := [pair for pair in pairs if pair[0] != pid])}
                    self._street_index[scope] = (digest, expiry, sum(map(len, filtered.values())), filtered)
        return removed

    def reserve_licensed(self, provider, trial, now, verified, balance, trial_ceiling, count=1):
        if not 1 <= count <= (3 if provider == "tavily" else 1):
            return False
        day = now.replace(hour=0, minute=0, second=0, microsecond=0)
        monthly_limit = 250 if provider == "tavily" else 50
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            future, daily, monthly, since, lifetime = db.execute("""SELECT max(at),count(CASE WHEN at>=? THEN 1 END),
                count(CASE WHEN at>=? THEN 1 END),count(CASE WHEN at>=? THEN 1 END),count(CASE WHEN trial=1 THEN 1 END)
                FROM licensed_dispatch WHERE provider=?""", (day.timestamp(), day.replace(day=1).timestamp(), verified.timestamp(), provider)).fetchone()
            if ((future is not None and future > now.timestamp()) or daily + count > 10 or monthly + count > monthly_limit
                    or since + count > balance or trial and lifetime + count > trial_ceiling):
                return False
            db.executemany("INSERT INTO licensed_dispatch VALUES(?,?,?)",
                           [(provider, int(trial), now.timestamp())] * count)
            return True

    @staticmethod
    def _capture_current(db, entity, now):
        return [json.loads(row[0]) for row in db.execute("""SELECT payload FROM capture_pin
            WHERE entity_id=? AND revoked=0 AND expires>? ORDER BY rowid DESC""", (entity, now))]

    @staticmethod
    def _invalidate_capture_exports(db):
        db.execute("""INSERT OR IGNORE INTO artifact_retire SELECT d.id,d.format FROM dossiers d
            JOIN dossier_capture dc ON dc.dossier_id=d.id JOIN capture_pin p ON p.id=dc.capture_id WHERE p.revoked=1""")
        db.execute("DELETE FROM dossiers WHERE id IN (SELECT id FROM artifact_retire)")

    def _drain_retired(self):
        folders = {"md": "dossiers", "json": "dossiers", "png": "photos"}
        if any((self.directory / folder).resolve().parent != self.directory.resolve() for folder in set(folders.values())):
            raise ValueError("An artifact directory resolves outside the workspace runtime.")
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            for identifier, extension in db.execute("SELECT id,format FROM artifact_retire").fetchall():
                if not re.fullmatch(r"[a-f0-9]{32}", identifier) or extension not in folders:
                    continue
                name = f"{identifier}.png" if extension == "png" else f"publicscope-{identifier}.{extension}"
                try:
                    (self.directory / folders[extension] / name).unlink(missing_ok=True)
                except OSError:
                    continue
                db.execute("DELETE FROM artifact_retire WHERE id=?", (identifier,))

    def delete_run(self, run_id: str) -> bool:
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            db.execute("""INSERT OR IGNORE INTO artifact_retire
                SELECT d.id,d.format FROM dossiers d JOIN resolved_entities e ON e.id=d.entity_id WHERE e.query_id=?
                UNION ALL SELECT p.file_id,'png' FROM reference_photos p JOIN resolved_entities e ON e.id=p.entity_id
                WHERE e.query_id=?""", (run_id, run_id))
            db.execute("DELETE FROM queries WHERE id=?", (run_id,))
        self._drain_retired()
        with self.connect() as db:
            return not db.execute("SELECT 1 FROM artifact_retire LIMIT 1").fetchone()

    def capture_records(self, spec, approved=None):
        from .capture import POLICY
        from .run_stream import owns_run

        entity = spec.entity_id
        digest = hashlib.sha256(f"capture:{entity}:{spec.owner_token}".encode()).hexdigest()
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            candidate = self._candidate(db, entity, exporting=True)
            if not candidate or any(fact.provenance and not fact.provenance.export for fact in candidate.facts):
                return None
            run = db.execute("""SELECT r.query_id,r.owner_digest FROM resolved_entities e
                JOIN run_terminal r ON r.query_id=e.query_id WHERE e.id=?""", (entity,)).fetchone()
            if run and not owns_run(*run, spec.owner_token):
                raise PermissionError("The active search owner is required for capture.")
            if approved and approved.get("deed_parcel") and not any(
                fact.label == "Parcel ID" and str(fact.value).upper() == approved["deed_parcel"].upper()
                for fact in candidate.facts
            ):
                raise ValueError("The deed parcel is outside the cited Evidence Board parcel scope.")
            owner = db.execute("SELECT digest FROM capture_owner WHERE entity_id=?", (entity,)).fetchone()
            if owner and not hmac.compare_digest(owner[0], digest):
                raise PermissionError("This Evidence Board belongs to another capture session.")
            if spec.operation == "preview":
                return []
            now = datetime.now(timezone.utc)
            if spec.operation == "pin":
                identifier = hashlib.sha256(f"{entity}:{spec.preview_token}".encode()).hexdigest()[:32]
                if not db.execute("SELECT 1 FROM capture_pin WHERE id=? AND entity_id=?", (identifier, entity)).fetchone():
                    if len(self._capture_current(db, entity, now.timestamp())) >= 32:
                        raise ValueError("Revoke a capture before adding another record.")
                    if not owner:
                        db.execute("INSERT INTO capture_owner VALUES(?,?)", (entity, digest))
                    payload = {**approved, "id": identifier, "observed_at": now.isoformat(), "policy": POLICY,
                               "provenance": "operator_attested", "identity_weight": 0, "hops": 0}
                    if "hub_url" in payload:
                        payload["hub_observed_at"] = now.isoformat()
                    payload["revision_sha256"] = hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest()
                    db.execute("INSERT INTO capture_pin(id,entity_id,payload,expires) VALUES (?,?,?,?)",
                               (identifier, entity, json.dumps(payload), (now + timedelta(days=7)).timestamp()))
            elif spec.operation == "revoke" and owner:
                db.execute("UPDATE capture_pin SET revoked=1,payload='{}' WHERE id=? AND entity_id=?", (spec.observation_id, entity))
                self._invalidate_capture_exports(db)
            pins = self._capture_current(db, entity, now.timestamp())
        if spec.operation == "revoke":
            self._drain_retired()
        return pins

    def terminal(self, run_id):
        with self.connect() as db:
            return db.execute("SELECT sequence, owner_digest, epoch FROM run_terminal WHERE query_id=?", (run_id,)).fetchone()

    def terminal_owner(self, run_id):
        with self.connect() as db:
            return db.execute("SELECT sequence,owner_digest,owner_epoch FROM run_terminal WHERE query_id=?", (run_id,)).fetchone()

    def expire_run_owners(self):
        """Preserve committed replay cursors and end capabilities from the prior worker."""
        with self.connect() as db:
            db.execute("UPDATE run_terminal SET owner_digest=NULL WHERE owner_digest IS NOT NULL")

    @contextmanager
    def connect(self):
        connection = sqlite3.connect(self.database, timeout=6)
        try:
            connection.execute("PRAGMA foreign_keys = ON")
            connection.execute("PRAGMA secure_delete = ON")
            with connection:
                yield connection
        finally:
            connection.close()

    def find_cache(self, key: str, now: int) -> list[Record] | None:
        with self.connect() as db:
            row = db.execute("SELECT payload FROM registry_cache WHERE cache_key=? AND stored_at>? AND stored_at<=?",
                             (key, now - 900, now)).fetchone()
            if row is None:
                return None
            try:
                envelope = json.loads(row[0])
                payload = envelope["records"]
                expected = hashlib.sha256(payload.encode("utf-8")).hexdigest()
                if hmac.compare_digest(envelope["sha256"], expected):
                    records = [Record.model_validate(item) for item in json.loads(payload)]
                    if records:
                        return records
            except (ValueError, AttributeError, KeyError, TypeError, ValidationError, RecursionError):
                pass
            db.execute("DELETE FROM registry_cache WHERE cache_key=? AND payload=?", (key, row[0]))
            return None

    def cache(self, key: str, now: int, records: list[Record]):
        if not records:
            return
        payload = json.dumps([record.model_dump(mode="json") for record in records])
        envelope = json.dumps({"records": payload, "sha256": hashlib.sha256(payload.encode()).hexdigest()})
        with self.connect() as db:
            db.execute("DELETE FROM registry_cache WHERE stored_at<=?", (now - 900,))
            db.execute("INSERT OR REPLACE INTO registry_cache VALUES (?, ?, ?)", (key, now, envelope))
            db.execute("""DELETE FROM registry_cache WHERE cache_key IN (
                SELECT cache_key FROM registry_cache ORDER BY stored_at DESC, cache_key LIMIT -1 OFFSET 256
            )""")

    def take(self, provider: str, now: float, delay: float, demo: bool) -> tuple[bool, bool]:
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            db.execute("DELETE FROM provider_dispatch WHERE at<=?", (now - 86400,))
            row = db.execute("SELECT until, limited FROM provider_cooldown WHERE provider=?", (provider,)).fetchone()
            if row and row[0] > now:
                return False, bool(row[1])
            bucket = db.execute("SELECT at,tokens FROM provider_bucket WHERE provider=?", (provider,)).fetchone()
            if bucket and bucket[0] > now:
                return False, True
            # A one-token bucket also honors the minimum gap declared by robots.
            tokens = min(1, bucket[1] + (now - bucket[0]) / delay) if bucket else 1
            if tokens < 1:
                return False, True
            if demo:
                hour, day = db.execute("SELECT count(CASE WHEN at>? THEN 1 END), count(*) FROM provider_dispatch "
                                       "WHERE provider=? AND demo=1", (now - 3600, provider)).fetchone()
                if hour >= 30 or day >= 50:
                    return False, True
            db.execute("INSERT INTO provider_dispatch VALUES (?,?,?)", (provider, now, int(demo)))
            db.execute("INSERT OR REPLACE INTO provider_bucket VALUES (?,?,?)", (provider, now, tokens - 1))
        return True, False

    def next_dispatch(self, provider: str, now: float, delay: float) -> tuple[bool, bool, float]:
        with self.connect() as db:
            row = db.execute("SELECT until, limited FROM provider_cooldown WHERE provider=?", (provider,)).fetchone()
            bucket = db.execute("SELECT at,tokens FROM provider_bucket WHERE provider=?", (provider,)).fetchone()
        if bucket and bucket[0] > now:
            return True, True, bucket[0]
        available = bucket[0] + delay * (1 - bucket[1]) if bucket else now
        return bool(row and row[0] > now), bool(row and row[1]), available

    def route_blocked(self, route, now=None):
        with self.connect() as db:
            if now is not None:
                db.execute("INSERT OR IGNORE INTO provider_route_block VALUES (?,?)", (route, now))
            return bool(db.execute("SELECT 1 FROM provider_route_block WHERE route=?", (route,)).fetchone())

    def breaker_permit(self, provider, now):
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT until,probe_until FROM provider_breaker WHERE provider=?", (provider,)).fetchone()
            if not row:
                return 0
            if max(row) > now:
                return None
            lease = now + 18  # Covers two bounded requests and their minimum pacing.
            db.execute("UPDATE provider_breaker SET probe_until=? WHERE provider=?", (lease, provider))
            return lease

    def breaker_outcome(self, provider, now, transient, probe=0):
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT probe_until FROM provider_breaker WHERE provider=?", (provider,)).fetchone()
            if row and row[0] != probe:
                return True
            if not transient:
                if probe:
                    db.execute("DELETE FROM provider_failures WHERE provider=?", (provider,))
                    db.execute("DELETE FROM provider_breaker WHERE provider=?", (provider,))
                return False
            db.execute("DELETE FROM provider_failures WHERE at<=?", (now - 30,))
            db.execute("INSERT INTO provider_failures VALUES (?,?)", (provider, now))
            count, = db.execute("SELECT count(*) FROM provider_failures WHERE provider=?", (provider,)).fetchone()
            if row or count >= 3:
                db.execute("INSERT OR REPLACE INTO provider_breaker VALUES (?,?,0)", (provider, now + 60))
                return True
            return False

    def breaker_release(self, provider, probe):
        with self.connect() as db:
            db.execute("UPDATE provider_breaker SET probe_until=0 WHERE provider=? AND probe_until=?", (provider, probe))

    def defer(self, provider: str, until: float, limited: bool) -> None:
        with self.connect() as db:
            db.execute("INSERT INTO provider_cooldown VALUES (?,?,?) ON CONFLICT(provider) DO UPDATE "
                       "SET until=excluded.until, limited=excluded.limited WHERE excluded.until>provider_cooldown.until",
                       (provider, until, int(limited)))

    def read_parcels(self, scope, variants, now, policy):
        with self.connect() as db:
            row = db.execute("SELECT capped FROM parcel_slices WHERE scope=? AND policy=? AND expires>?",
                             (scope, policy, now)).fetchone()
            if row is None:
                return None
            slots = ",".join("?" for _ in variants)
            payloads = db.execute(f"SELECT payload FROM parcel_slice_owners WHERE scope=? AND given IN ({slots}) "
                                  "ORDER BY record_key LIMIT 200", (scope, *variants)).fetchall()
            return [Record.model_validate_json(payload) for payload, in payloads], bool(row[0])

    def save_parcels(self, scope, policy, expires, capped, owners):
        owners = [(given, clean) for given, record in owners if (clean := public_record(record))]
        with self.connect() as db:
            db.execute("DELETE FROM parcel_slices WHERE scope=? OR expires<=?", (scope, expires - 900))
            db.execute("INSERT INTO parcel_slices VALUES (?,?,?,?)", (scope, policy, expires, capped))
            db.executemany("INSERT OR IGNORE INTO parcel_slice_owners VALUES (?,?,?,?)",
                           ((scope, given, record.key, record.model_dump_json()) for given, record in owners))

    def save_search(self, query: Search | SparseSearch, records: list[Record],
                    candidates: list[tuple[Candidate, list[Record]]], coverage: list[Coverage], *,
                    run_id=None, summary=None, policy=None, terminal=None) -> SearchResult:
        query_id = run_id or uuid4().hex
        if summary and summary.get("briefing"):
            facts = [fact for candidate, _ in candidates for fact in candidate.facts]
            summary = {**summary, "briefing": cited_briefing(summary["briefing"], facts).model_dump(mode="json")}
        with self.connect() as db:
            db.execute("INSERT INTO queries VALUES (?, ?, ?, ?, ?)", (
                query_id, timestamp(), query.mode, query.model_dump_json(),
                json.dumps([row.model_dump(mode="json") for row in coverage]),
            ))
            db.executemany("INSERT INTO raw_records VALUES (?, ?, ?, ?, ?)", (
                (query_id, record.key, record.source.url, record.source.retrieved_at.isoformat(), record.model_dump_json())
                for record in records
            ))
            if summary is not None:
                db.execute("INSERT INTO discovery_snapshots VALUES (?,?,?)", (query_id, json.dumps(summary), policy))
            if terminal:
                sequence, digest, epoch, *ownership = terminal
                db.execute("INSERT INTO run_terminal VALUES (?,?,?,?,?)",
                           (query_id, sequence, digest, epoch, ownership[0] if ownership else 0))
            for candidate, _ in candidates:
                candidate_summary = candidate.model_dump(mode="json", exclude={"facts"})
                db.execute("INSERT INTO resolved_entities VALUES (?, ?, ?, ?)",
                           (candidate.id, query_id, candidate.confidence, json.dumps(candidate_summary)))
                for position, fact in enumerate(candidate.facts):
                    db.execute("INSERT INTO entity_attributes VALUES (?, ?, ?, ?, ?)",
                               (candidate.id, query_id, position, fact.record_key, fact.model_dump_json()))
                    if fact.relation:
                        db.execute("INSERT INTO entity_links VALUES (?, ?, ?, ?)",
                                   (candidate.id, position, fact.relation, str(fact.value)))
        return SearchResult(id=query_id, mode=query.mode, coverage=coverage, **(summary or {}),
                            candidates=[candidate for candidate, _ in candidates])

    @staticmethod
    def _context_visible(db, item, now, *, exporting=False):
        if not all(fact.provenance and fact.provenance.allowed(now, exporting=exporting) for fact in item.facts):
            return False
        if not item.snapshot_unit:
            return True
        fact = item.facts[0]
        return bool(db.execute("""SELECT 1 FROM official_record r JOIN official_snapshot s USING(unit)
            WHERE r.publisher_id=? AND s.expires>? AND json_extract(s.receipt,'$.unit')=?
            AND json_extract(s.receipt,'$.sha256')=? AND (r.locator=? OR r.locator || ' · archive member ' ||
            json_extract(s.receipt,'$.member')=?) LIMIT 1""", (fact.source.record_id, now.timestamp(), item.snapshot_unit,
                fact.source.response_sha256, fact.provenance.locator, fact.provenance.locator)).fetchone())

    @staticmethod
    def _candidate(db, entity_id, *, exporting=False):
        row = db.execute("SELECT payload,query_id FROM resolved_entities WHERE id=?", (entity_id,)).fetchone()
        if not row:
            return None
        attributes = db.execute("SELECT payload FROM entity_attributes WHERE entity_id=? ORDER BY position",
                                (entity_id,)).fetchall()
        candidate = Candidate.model_validate({**json.loads(row[0]),
                                              "facts": [Fact.model_validate_json(value) for value, in attributes]})
        if candidate.status is None and not exporting:
            return candidate
        now = datetime.now(timezone.utc)
        def visible(fact):
            if (fact.source.kind != "synthetic fixture" and fact.source.provider == "Federal Election Commission"
                    and (exporting or os.getenv("PUBLICSCOPE_FEC_EVALUATION") != "1")):
                return False
            return fact.provenance.allowed(now, exporting=exporting) if fact.provenance else candidate.status is None

        facts = [fact for fact in candidate.facts if visible(fact)]
        allowed = {fact_identity(fact): fact for fact in facts}
        known_records = {fact.record_key for fact in candidate.facts}
        def lookup(embedded):
            if embedded.record_key not in known_records:
                known_records.add(embedded.record_key)
                related = db.execute("SELECT payload FROM entity_attributes WHERE query_id=? AND record_key=?",
                                     (row[1], embedded.record_key)).fetchall()
                for payload, in related:
                    fact = Fact.model_validate_json(payload)
                    if visible(fact):
                        allowed[fact_identity(fact)] = fact
            return allowed.get(fact_identity(embedded))

        graph = []
        for edge in candidate.graph:
            citations = [cite for embedded in edge.evidence if (cite := lookup(embedded))]
            if len(citations) == len(edge.evidence):
                graph.append(edge.model_copy(update={"evidence": citations}))
        deduction = candidate.deduction
        if deduction and not all(lookup(fact) for fact in (
            *(pin.fact for pin in deduction.pins), *(move.fact for move in deduction.next_moves),
            *(fact for item in (*deduction.narrative, *deduction.timeline, *deduction.threads) for fact in item.evidence),
        )):
            deduction = None
        intelligence = [BriefingLine.from_fact(fact) for line in candidate.intelligence if (fact := lookup(line.evidence[0]))]
        contexts = []
        for context in candidate.parcel_context:
            if not lookup(context.parcel):
                continue
            contexts.append(context.model_copy(update={
                field: [item for item in getattr(context, field) if Storage._context_visible(db, item, now, exporting=exporting)]
                for field in ("nearby", "address_records", "entity_records", "deed_records")
            } | {"links": [link for link in context.links if lookup(link.fact)],
                 "signals": [fact for fact in context.signals if visible(fact)]}))
        if len(facts) == len(candidate.facts) and len(graph) == len(candidate.graph):
            return candidate.model_copy(update={"graph": graph, "deduction": deduction, "intelligence": intelligence,
                                                "parcel_context": contexts})
        if not any(fact.label == "Name as reported" and fact.value == candidate.name for fact in facts):
            return None
        return candidate.model_copy(update={
            "facts": facts, "graph": graph, "status": "provisional", "confidence": 0, "factors": [],
            "records": len({fact.record_key for fact in facts}),
            "handles": [str(fact.value).removeprefix("@") for fact in facts if fact.relation == "public-handle"],
            "reasons": ["Some evidence is withheld by current retention or export policy."],
            "ai_rank": None, "ai_signal_badge": None, "ai_rationale": None, "ai_citations": [], "next_best_pivots": [],
            "deduction": None, "intelligence": intelligence, "parcel_context": contexts,
        })

    def read_discovery(self, run_id: str) -> SearchResult | None:
        with self.connect() as db:
            db.execute("BEGIN")
            row = db.execute("SELECT q.mode,q.coverage,s.summary FROM discovery_snapshots s JOIN queries q "
                             "ON q.id=s.query_id WHERE q.id=? AND s.policy=?", (run_id, DISCOVERY_POLICY)).fetchone()
            if not row:
                return None
            entities = db.execute("SELECT id FROM resolved_entities WHERE query_id=? ORDER BY rowid", (run_id,)).fetchall()
            candidates = [result for entity, in entities if (result := self._candidate(db, entity))]
            summary = json.loads(row[2])
            if summary.get("local_matches"):
                now = datetime.now(timezone.utc)
                summary["local_matches"] = [item for value in summary["local_matches"]
                                            if self._context_visible(db, item := ContextRecord.model_validate(value), now)]
        coverage = json.loads(row[1])
        if len(entities) != len(candidates) or any(candidate.reasons == ["Some evidence is withheld by current retention or export policy."]
                                                   for candidate in candidates):
            summary["status"] = "provisional" if candidates else "abstained no-match"
            for item in coverage:
                if item['count']:
                    item.update(count=0, status='policy disabled', detail='Previously retrieved evidence is now withheld.')
        if summary.get("briefing") or summary.get("pivots"):
            facts = [fact for candidate in candidates for fact in candidate.facts]
            if summary.get("briefing"):
                summary["briefing"] = cited_briefing(summary["briefing"], facts)
            if summary.get("pivots"):
                available = {fact_identity(fact) for fact in facts}
                summary["pivots"] = [pivot for entry in summary["pivots"] if
                                     fact_identity((pivot := ResearchPivot.model_validate(entry)).evidence) in available]
        return SearchResult(id=run_id, mode=row[0], coverage=coverage, candidates=candidates, **summary)

    def save_chrome_pins(self, run_id, pins):
        if not pins:
            return
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT summary FROM discovery_snapshots WHERE query_id=? AND policy=?",
                             (run_id, DISCOVERY_POLICY)).fetchone()
            if row:
                summary = json.loads(row[0])
                current = {entry["id"]: entry for entry in summary.get("chrome_evidence", [])}
                current.update((item.id, item.model_dump(mode="json")) for item in pins)
                summary["chrome_evidence"] = list(current.values())[:5]
                db.execute("UPDATE discovery_snapshots SET summary=? WHERE query_id=?", (json.dumps(summary), run_id))

    def purge(self, *, expired_only=False) -> None:
        if not expired_only:
            with self._street_lock:
                self._street_index.clear()
        now = datetime.now(timezone.utc)
        cutoff = (now - timedelta(days=30)).isoformat()
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            db.execute("UPDATE capture_pin SET revoked=1,payload='{}' WHERE revoked=0 AND expires<=?", (now.timestamp(),))
            self._invalidate_capture_exports(db)
            criterion, args = ("WHERE created_at<=?", (cutoff,)) if expired_only else ("", ())
            query_ids = f"SELECT id FROM queries {criterion}"
            entities = f"SELECT id FROM resolved_entities WHERE query_id IN ({query_ids})"
            dossiers = db.execute(f"SELECT id,format FROM dossiers WHERE entity_id IN ({entities})", args).fetchall()
            photos = db.execute(f"SELECT file_id FROM reference_photos WHERE entity_id IN ({entities})", args).fetchall()
            for child in ("dossiers", "photos"):
                if (self.directory / child).resolve().parent != self.directory.resolve():
                    raise ValueError("The local artifact directory resolves outside the workstation data directory.")
            self._invalidate_social_dossiers(db, now.timestamp())
            for identifier, extension in dossiers:
                if re.fullmatch(r"[a-f0-9]{32}", identifier) and extension in {"md", "json"}:
                    (self.directory / "dossiers" / f"publicscope-{identifier}.{extension}").unlink(missing_ok=True)
            for identifier, in photos:
                if re.fullmatch(r"[a-f0-9]{32}", identifier):
                    (self.directory / "photos" / f"{identifier}.png").unlink(missing_ok=True)
            db.execute(f"DELETE FROM queries {criterion}", args)
            self._expire_index(db, now.isoformat())
            if expired_only:
                db.execute("DELETE FROM registry_cache WHERE stored_at<=?", (int(now.timestamp()) - 900,))
                db.execute("DELETE FROM parcel_slices WHERE expires<=?", (now.timestamp(),))
                db.execute("DELETE FROM official_snapshot WHERE expires<=?", (now.timestamp(),))
            else:
                db.execute("DELETE FROM registry_cache")
                db.execute("DELETE FROM desk_search")
                db.execute("DELETE FROM parcel_slices")
                db.execute("DELETE FROM official_snapshot")
        self._drain_retired()
        if not expired_only:
            with self.connect() as db:
                db.execute("PRAGMA wal_checkpoint(TRUNCATE)")

    @staticmethod
    def _current_social(db, entity_id, now):
        rows = db.execute("""SELECT p.id,p.url,p.platform,p.locator,p.observed_at,p.policy
            FROM social_observations p WHERE p.entity_id=? AND p.action='pin' AND p.policy=?
            AND p.observed_at>? AND p.observed_at<=?
            AND NOT EXISTS (SELECT 1 FROM social_observations newer
                WHERE newer.entity_id=p.entity_id AND newer.url=p.url AND newer.rowid>p.rowid)
            ORDER BY p.observed_at,p.id""", (entity_id, SOCIAL_POLICY, now - 604800, now))
        return [
            {"observation_id": identifier, "url": url, "platform": platform, "locator": locator,
             "observed_at": datetime.fromtimestamp(observed, timezone.utc).isoformat(),
             "expires_at": datetime.fromtimestamp(observed + 604800, timezone.utc).isoformat(),
             "policy": policy, "source": "operator", "field": "public_profile_url"}
            for identifier, url, platform, locator, observed, policy in rows
        ]

    def _invalidate_social_dossiers(self, db, now):
        dossiers = db.execute("""SELECT DISTINCT d.id,d.format FROM dossiers d
            JOIN dossier_social ds ON ds.dossier_id=d.id JOIN social_observations p ON p.id=ds.observation_id
            WHERE p.observed_at<=? OR p.observed_at>? OR p.policy!=? OR EXISTS (
                SELECT 1 FROM social_observations newer WHERE newer.entity_id=p.entity_id
                AND newer.url=p.url AND newer.rowid>p.rowid)
            OR EXISTS (SELECT 1 FROM resolved_entities e JOIN discovery_snapshots s ON s.query_id=e.query_id
                WHERE e.id=p.entity_id AND s.policy!=?)""", (now - 604800, now, SOCIAL_POLICY, DISCOVERY_POLICY)).fetchall()
        directory = self.directory / "dossiers"
        if directory.resolve().parent != self.directory.resolve():
            raise ValueError("The local dossiers directory must stay inside the runtime directory.")
        for identifier, extension in dossiers:
            if re.fullmatch(r"[a-f0-9]{32}", identifier) and extension in {"md", "json"}:
                (directory / f"publicscope-{identifier}.{extension}").unlink(missing_ok=True)
            db.execute("DELETE FROM dossiers WHERE id=?", (identifier,))

    def social_observations(self, entity_id, operation, profile=None, observation_id=None):
        self.purge(expired_only=True)
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            subject = db.execute("""SELECT s.policy FROM resolved_entities e LEFT JOIN discovery_snapshots s
                ON s.query_id=e.query_id WHERE e.id=?""", (entity_id,)).fetchone()
            if not subject or subject[0] not in (None, DISCOVERY_POLICY):
                return None
            candidate = self._candidate(db, entity_id, exporting=True)
            if not candidate or any(fact.provenance and not fact.provenance.export for fact in candidate.facts):
                return None
            now = datetime.now(timezone.utc).timestamp()
            current = self._current_social(db, entity_id, now)
            if operation == "revoke":
                prior = next((pin for pin in current
                              if pin["observation_id"] == observation_id), None)
                if prior is None:
                    return current
                profile = (prior["url"], prior["platform"], prior["locator"])
            if profile:
                if operation == "pin" and len(current) >= 32 and not any(pin["url"] == profile[0] for pin in current):
                    raise ValueError("Revoke an existing observation before adding another profile.")
                db.execute("INSERT INTO social_observations VALUES (?,?,?,?,?,?,?,?)",
                           (uuid4().hex, entity_id, *profile, now, SOCIAL_POLICY, operation))
                self._invalidate_social_dossiers(db, now)
                return self._current_social(db, entity_id, now)
            return current

    def export(self, entity_id: str, format: Literal["md", "json"]) -> tuple[str, str] | None:
        self.purge(expired_only=True)
        with self.connect() as db:
            db.execute("BEGIN")
            row = db.execute("""SELECT e.payload, q.mode, q.coverage, s.summary, s.policy FROM resolved_entities e
                             JOIN queries q ON e.query_id=q.id LEFT JOIN discovery_snapshots s ON s.query_id=q.id
                             WHERE e.id=?""", (entity_id,)).fetchone()
            if not row or (row[4] is not None and row[4] != DISCOVERY_POLICY):
                return None
            candidate = self._candidate(db, entity_id, exporting=True)
            photo = db.execute("SELECT metadata FROM reference_photos WHERE entity_id=?", (entity_id,)).fetchone()
            social = self._current_social(db, entity_id, datetime.now(timezone.utc).timestamp())
            captures = self._capture_current(db, entity_id, datetime.now(timezone.utc).timestamp())
        if candidate is None:
            return None
        metadata = json.loads(photo[0]) if photo else None
        snapshot = json.loads(row[3]) if row[3] else {}
        briefing = (cited_briefing(snapshot["briefing"], candidate.facts)
                    if snapshot.get("briefing") else None)
        created_at = timestamp()
        if format == "json":
            content = json.dumps({
                "schema_version": 2, "created_at": created_at, "mode": row[1],
                "candidate": candidate.model_dump(mode="json"), "coverage": json.loads(row[2]),
                **({"briefing": briefing.model_dump(mode="json")} if briefing else {}),
                "reference_photo": metadata,
                "social_observations": social,
                "operator_attested_records": captures,
                "score_interpretation": "Heuristic match estimate. Source evidence and identity linkage are distinct.",
            }, ensure_ascii=False, indent=2) + "\n"
        else:
            lines = [
                f"# {markdown_escape(candidate.name)}", "", f"Search mode: {row[1]}",
                f"Match estimate: {candidate.confidence}%", f"Exported (UTC): {created_at}", "",
                "Match estimates are heuristic. The facts below come from their cited records.", "",
                "## Confidence factors", "",
                *(f"- {markdown_escape(f.label)} ({f.weight:+g} points)" for f in candidate.factors),
                "", "## Cited facts", "",
            ]
            if candidate.ai_rationale:
                lines[lines.index("## Confidence factors"):lines.index("## Confidence factors")] = [
                    "## AI evidence summary", "",
                    f"Rank {candidate.ai_rank} · {candidate.ai_signal_badge}",
                    markdown_escape(candidate.ai_rationale),
                    *(f"- {markdown_escape(item.record_key)} · <{item.source.url}> · {item.source.retrieved_at.isoformat()}"
                      for item in candidate.ai_citations), "",
                    *(f"- {markdown_escape(pivot.label)} · {markdown_escape(pivot.citation.record_key)} · "
                      f"{markdown_escape(pivot.citation.label)} · <{pivot.citation.source.url}> · "
                      f"{pivot.citation.source.retrieved_at.isoformat()}" for pivot in candidate.next_best_pivots), "",
                ]
            if briefing and briefing.lines:
                block = ["## Executive briefing", ""]
                for line in briefing.lines:
                    fact, = line.evidence
                    block.append(f"- {markdown_escape(line.text)} · {markdown_escape(fact.source.record_id)} · "
                                 f"{markdown_escape(fact.label)} · <{fact.source.url}> · "
                                 f"{fact.source.retrieved_at.isoformat()}")
                offset = lines.index("## Confidence factors")
                lines[offset:offset] = [*block, ""]
            for fact in candidate.facts:
                lines.append(
                    f"- **{markdown_escape(fact.label)}** — {markdown_escape(fact.value)}  \n"
                    f"  {markdown_escape(fact.source.provider)} ({fact.source.kind}) · "
                    f"<{fact.source.url.replace('<', '%3C').replace('>', '%3E')}> · "
                    f"{fact.source.retrieved_at.isoformat()} · Record match score {fact.weight:g}%"
                )
                if fact.source.record_id:
                    lines[-1] += f" · Record {markdown_escape(fact.source.record_id)}"
                if fact.source.retrieval_url:
                    retrieval = fact.source.retrieval_url.replace("<", "%3C").replace(">", "%3E")
                    lines[-1] += f" · Retrieved from <{retrieval}>"
                if fact.provenance:
                    p = fact.provenance
                    lines[-1] += " · " + markdown_escape(
                        f"Hop {p.hop} · {p.status} · {p.locator} · {p.policy} · {p.lineage} · "
                        f"Parent {p.parent or 'seed'} · Observed {p.observed or 'unspecified'} · {fact.source.response_sha256}")
                    for peer in p.duplicates:
                        lines[-1] += (f" · Duplicate observation {markdown_escape(peer.record_key)} "
                                      f"<{peer.source.url}> · {peer.source.retrieved_at.isoformat()}"
                                      f" · Hop {peer.hop} · Parent {markdown_escape(peer.parent or 'seed')}"
                                      f" · SHA-256 {peer.source.response_sha256}")
            lines.extend(["", "## Public handle observations", "",
                          *(f"- @{markdown_escape(handle)}" for handle in candidate.handles),
                          "", "## Connect the Dots", "",
                          "| Link | Evidence strength | Citations |", "| --- | --- | --- |"])
            for edge in candidate.graph:
                citations = "<br>".join(
                    f"<{fact.source.url.replace('<', '%3C').replace('>', '%3E').replace('|', '%7C')}> ({fact.source.retrieved_at.isoformat()})"
                    for fact in edge.evidence
                )
                lines.append(f"| {markdown_escape(edge.label)} · {markdown_escape(edge.target)} | {edge.strength} | {citations} |")
            if candidate.intelligence:
                lines.extend(["", "## AI Intelligence Summary", ""])
                for line in candidate.intelligence:
                    fact, = line.evidence
                    lines.append(f"- {markdown_escape(line.text)} · {markdown_escape(fact.source.record_id)} · "
                                 f"<{fact.source.url}> · {fact.source.retrieved_at.isoformat()}")
            if candidate.parcel_context:
                lines.extend(["", "## Same-Street & Subdivision Roll Context", "",
                              "Independent publisher observations carry zero identity weight."])
                for context in candidate.parcel_context:
                    for fact in (context.parcel, *context.signals, *(fact for item in
                            (*context.nearby, *context.address_records, *context.entity_records, *context.deed_records) for fact in item.facts)):
                        lines.append(f"- {markdown_escape(fact.label)} · {markdown_escape(fact.value)} · "
                                     f"{markdown_escape(fact.source.record_id)} · <{fact.source.url}> · "
                                     f"{fact.source.retrieved_at.isoformat()}")
            if case := candidate.deduction:
                def cites(evidence):
                    return "; ".join(f"{markdown_escape(fact.record_key)} · {markdown_escape(fact.label)}"
                                     f" · <{fact.source.url}> · {fact.source.retrieved_at.isoformat()}" for fact in evidence)
                lines.extend(["", "## Deductive case narrative", "", f"Confidence: {case.confidence}", ""])
                lines.extend(f"- **{step.stage}** · {markdown_escape(step.explanation)} · {cites(step.evidence)}"
                             for step in case.narrative)
                lines.extend(["", "## Chronological timeline", ""])
                lines.extend(f"- {event.date} ({event.precision}) · {markdown_escape(event.label)}"
                             f"{' · ' + markdown_escape(event.detail) if event.detail else ''} · {cites(event.evidence)}"
                             for event in case.timeline)
                lines.extend(["", "## Deductive threads", ""])
                lines.extend(f"- {thread.kind} · {markdown_escape(thread.explanation)} · {cites(thread.evidence)}"
                             for thread in case.threads)
                lines.extend(["", "## Investigative next moves", ""])
                lines.extend(f"- {markdown_escape(move.label)}{' · <' + move.url + '>' if move.url else ''} · {cites([move.fact])}"
                             for move in case.next_moves)
            if social:
                lines.extend(["", "## Public social profile observations", ""])
                lines.extend(
                    f"- {pin['platform']} public profile · <{pin['url']}> · Operator observation "
                    f"{pin['observation_id']} · {pin['observed_at']} UTC · Policy {pin['policy']}"
                    for pin in social
                )
            if captures:
                lines.extend(["", "## Operator-attested public records", ""])
                for item in captures:
                    details = " · ".join(markdown_escape(item[key]) for key in
                                         ("publisher", "record_id", "field", "value", "publisher_date", "deed_parcel", "signed_date")
                                         if item.get(key))
                    lines.append(f"- {details} · <{item['url']}> · {item['observed_at']} · Operator attestation {item['revision_sha256']}")
            lines.extend(["", "## Reference photo metadata", ""])
            if metadata:
                lines.extend(f"- {markdown_escape(key.replace('_', ' ').title())} — {markdown_escape(value)}"
                             for key, value in metadata.items())
            else:
                lines.append("No photo attached.")
            lines.extend(["", "## Coverage", ""])
            for status in json.loads(row[2]):
                lines.append(f"- {markdown_escape(status['provider'])} — {status['status']} ({status['count']} records)")
                if detail := status.get("detail"):
                    lines[-1] += f" · {markdown_escape(detail)}"
            content = "\n".join(lines) + "\n"
        dossier_id = uuid4().hex
        filename = f"publicscope-{dossier_id}.{format}"
        directory = self.directory / "dossiers"
        directory.mkdir(exist_ok=True)
        if directory.resolve().parent != self.directory.resolve():
            raise ValueError("The local dossiers directory must stay inside the runtime directory.")
        destination = directory / filename
        staging = directory / f".{dossier_id}.part"
        try:
            with staging.open("x", encoding="utf-8", newline="\n") as handle:
                handle.write(content)
                handle.flush()
                os.fsync(handle.fileno())
            with self.connect() as db:
                db.execute("BEGIN IMMEDIATE")
                current = self._candidate(db, entity_id, exporting=True)
                current_snapshot = db.execute("""SELECT s.summary,s.policy FROM resolved_entities e
                    LEFT JOIN discovery_snapshots s ON s.query_id=e.query_id WHERE e.id=?""", (entity_id,)).fetchone()
                if (current != candidate or current_snapshot != row[3:]
                        or db.execute("SELECT 1 FROM artifact_retire LIMIT 1").fetchone()
                        or self._capture_current(db, entity_id, datetime.now(timezone.utc).timestamp()) != captures
                        or self._current_social(db, entity_id, datetime.now(timezone.utc).timestamp()) != social):
                    staging.unlink(missing_ok=True)
                    return None
                db.execute("INSERT INTO dossiers VALUES (?, ?, ?, ?, ?)",
                           (dossier_id, entity_id, format, created_at, content))
                db.executemany("INSERT INTO dossier_social VALUES (?,?)",
                               ((dossier_id, pin["observation_id"]) for pin in social))
                db.executemany("INSERT INTO dossier_capture VALUES (?,?)", ((dossier_id, item["id"]) for item in captures))
                staging.replace(destination)
        except BaseException:
            staging.unlink(missing_ok=True)
            destination.unlink(missing_ok=True)
            raise
        return filename, content

    def attach_photo(self, entity: str, contents: bytes, metadata: dict) -> dict | None:
        directory = self.directory / "photos"
        directory.mkdir(exist_ok=True)
        if directory.resolve().parent != self.directory.resolve():
            raise ValueError("The local photos directory must stay inside the runtime directory.")
        identifier = uuid4().hex
        path = directory / f"{identifier}.png"
        old = None
        committed = False
        created = False
        try:
            with self.connect() as db:
                db.execute("BEGIN IMMEDIATE")
                if not db.execute("SELECT 1 FROM resolved_entities WHERE id=?", (entity,)).fetchone():
                    return None
                prior = db.execute("SELECT file_id FROM reference_photos WHERE entity_id=?", (entity,)).fetchone()
                old = prior[0] if prior else None
                with path.open("xb") as stream:
                    created = True
                    stream.write(contents)
                    stream.flush()
                    os.fsync(stream.fileno())
                metadata = {**metadata, "attached_at": timestamp(), "attachment_id": identifier,
                            "source_url": "http://127.0.0.1:4319/api/photo-preview", "comparison": "Manual visual comparison"}
                db.execute("INSERT OR REPLACE INTO reference_photos VALUES (?, ?, ?)", (entity, identifier, json.dumps(metadata)))
            committed = True
        finally:
            if created and not committed:
                path.unlink(missing_ok=True)
        if old and re.fullmatch(r"[a-f0-9]{32}", old):
            try:
                (directory / f"{old}.png").unlink(missing_ok=True)
            except OSError:
                pass
        return metadata

    def photo_evidence(self, entity: str) -> dict | None:
        with self.connect() as db:
            row = db.execute("SELECT file_id, metadata FROM reference_photos WHERE entity_id=?", (entity,)).fetchone()
        if not row or not re.fullmatch(r"[a-f0-9]{32}", row[0]):
            return None
        return {"id": row[0], "attached_at": json.loads(row[1])["attached_at"]}

    def read_photo(self, entity: str) -> tuple[bytes, dict] | None:
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT file_id, metadata FROM reference_photos WHERE entity_id=?", (entity,)).fetchone()
            if not row or not re.fullmatch(r"[a-f0-9]{32}", row[0]):
                return None
            directory = self.directory / "photos"
            path = directory / f"{row[0]}.png"
            if directory.resolve().parent != self.directory.resolve() or path.is_symlink() or not path.is_file():
                return None
            metadata = json.loads(row[1])
            with path.open("rb") as stream:
                contents = stream.read(8 * 1024 * 1024 + 1)
            if hashlib.sha256(contents).hexdigest() != metadata.get("sha256"):
                return None
            return contents, metadata

    def avatar_facts(self, entity: str) -> list[Fact]:
        with self.connect() as db:
            candidate = self._candidate(db, entity)
        return [fact for fact in candidate.facts if fact.relation == "public-avatar" and fact.source.kind == "open index"] if candidate else []
