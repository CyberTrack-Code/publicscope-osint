from __future__ import annotations

import hashlib
import hmac
import json
import os
import re
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Literal
from uuid import uuid4

from pydantic import ValidationError

from .models import Candidate, Coverage, ExecutiveBriefing, Fact, Record, ResearchPivot, Search, SearchResult, SparseSearch

ROOT = Path(__file__).resolve().parents[1]
SCHEMA = """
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
CREATE INDEX IF NOT EXISTS provider_dispatch_provider_at ON provider_dispatch(provider, at);
CREATE TABLE IF NOT EXISTS discovery_snapshots (
  query_id TEXT PRIMARY KEY REFERENCES queries ON DELETE CASCADE, summary TEXT NOT NULL, policy TEXT NOT NULL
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
"""


def timestamp() -> str:
    return datetime.now(timezone.utc).isoformat()


def markdown_escape(value: object) -> str:
    text = " ".join(str(value).split())
    return re.sub(r"([!#$%&()*+,./:;<=>?@\[\]\\^`_{|}~\-])", r"\\\1", text)


def fact_identity(fact: Fact):
    return fact.record_key, fact.label, fact.value, fact.source.url, fact.source.retrieved_at


def cited_briefing(briefing: ExecutiveBriefing, facts: list[Fact]) -> ExecutiveBriefing:
    available = {fact_identity(fact) for fact in facts}
    return briefing.model_copy(update={
        "lines": [line for line in briefing.lines if all(fact_identity(fact) in available for fact in line.evidence)],
        "follow_ups": [pivot for pivot in briefing.follow_ups if fact_identity(pivot.evidence) in available],
    })


class Storage:
    def __init__(self, directory: Path):
        self.directory = directory
        directory.mkdir(parents=True, exist_ok=True)
        self.database = directory / "publicscope.db"
        with self.connect() as db:
            db.execute("PRAGMA journal_mode = WAL")
            db.executescript(SCHEMA)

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
            last, = db.execute("SELECT max(at) FROM provider_dispatch WHERE provider=?", (provider,)).fetchone()
            if last is not None and last + delay > now:
                return False, True
            if demo:
                hour, day = db.execute("SELECT count(CASE WHEN at>? THEN 1 END), count(*) FROM provider_dispatch "
                                       "WHERE provider=? AND demo=1", (now - 3600, provider)).fetchone()
                if hour >= 30 or day >= 50:
                    return False, True
            db.execute("INSERT INTO provider_dispatch VALUES (?,?,?)", (provider, now, int(demo)))
        return True, False

    def next_dispatch(self, provider: str, now: float, delay: float) -> tuple[bool, bool, float]:
        with self.connect() as db:
            row = db.execute("SELECT until, limited FROM provider_cooldown WHERE provider=?", (provider,)).fetchone()
            last, = db.execute("SELECT max(at) FROM provider_dispatch WHERE provider=?", (provider,)).fetchone()
        return bool(row and row[0] > now), bool(row and row[1]), last + delay if last is not None else now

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
        with self.connect() as db:
            db.execute("DELETE FROM parcel_slices WHERE scope=? OR expires<=?", (scope, expires - 900))
            db.execute("INSERT INTO parcel_slices VALUES (?,?,?,?)", (scope, policy, expires, capped))
            db.executemany("INSERT OR IGNORE INTO parcel_slice_owners VALUES (?,?,?,?)",
                           ((scope, given, record.key, record.model_dump_json()) for given, record in owners))

    def save_search(self, query: Search | SparseSearch, records: list[Record],
                    candidates: list[tuple[Candidate, list[Record]]], coverage: list[Coverage], *,
                    run_id=None, summary=None, policy=None) -> SearchResult:
        query_id = run_id or uuid4().hex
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
            if exporting and fact.source.kind != "synthetic fixture" and fact.source.provider == "Federal Election Commission":
                return False
            return fact.provenance.allowed(now, exporting=exporting) if fact.provenance else candidate.status is None

        facts = [fact for fact in candidate.facts if visible(fact)]
        def identity(fact):
            return fact.record_key, fact.label, str(fact.value), fact.source.url

        allowed = {identity(fact): fact for fact in facts}
        known_records = {fact.record_key for fact in candidate.facts}
        def lookup(embedded):
            if embedded.record_key not in known_records:
                known_records.add(embedded.record_key)
                related = db.execute("SELECT payload FROM entity_attributes WHERE query_id=? AND record_key=?",
                                     (row[1], embedded.record_key)).fetchall()
                for payload, in related:
                    fact = Fact.model_validate_json(payload)
                    if visible(fact):
                        allowed[identity(fact)] = fact
            return allowed.get(identity(embedded))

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
        if len(facts) == len(candidate.facts) and len(graph) == len(candidate.graph):
            return candidate.model_copy(update={"graph": graph, "deduction": deduction})
        if not any(fact.label == "Name as reported" and fact.value == candidate.name for fact in facts):
            return None
        return candidate.model_copy(update={
            "facts": facts, "graph": graph, "status": "provisional", "confidence": 0, "factors": [],
            "records": len({fact.record_key for fact in facts}),
            "handles": [str(fact.value).removeprefix("@") for fact in facts if fact.relation == "public-handle"],
            "reasons": ["Some evidence is withheld by current retention or export policy."],
            "ai_rank": None, "ai_signal_badge": None, "ai_rationale": None, "ai_citations": [], "next_best_pivots": [],
            "deduction": None,
        })

    def read_discovery(self, run_id: str) -> SearchResult | None:
        from .models import DISCOVERY_POLICY

        with self.connect() as db:
            db.execute("BEGIN")
            row = db.execute("SELECT q.mode,q.coverage,s.summary FROM discovery_snapshots s JOIN queries q "
                             "ON q.id=s.query_id WHERE q.id=? AND s.policy=?", (run_id, DISCOVERY_POLICY)).fetchone()
            if not row:
                return None
            entities = db.execute("SELECT id FROM resolved_entities WHERE query_id=? ORDER BY rowid", (run_id,)).fetchall()
            candidates = [result for entity, in entities if (result := self._candidate(db, entity))]
        summary = json.loads(row[2])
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
                summary["briefing"] = cited_briefing(ExecutiveBriefing.model_validate(summary["briefing"]), facts)
            if summary.get("pivots"):
                available = {fact_identity(fact) for fact in facts}
                summary["pivots"] = [pivot for entry in summary["pivots"] if
                                     fact_identity((pivot := ResearchPivot.model_validate(entry)).evidence) in available]
        return SearchResult(id=run_id, mode=row[0], coverage=coverage, candidates=candidates, **summary)

    def purge(self, *, expired_only=False) -> None:
        from datetime import timedelta

        now = datetime.now(timezone.utc)
        cutoff = (now - timedelta(days=30)).isoformat()
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            criterion, args = ("WHERE created_at<=?", (cutoff,)) if expired_only else ("", ())
            query_ids = f"SELECT id FROM queries {criterion}"
            entities = f"SELECT id FROM resolved_entities WHERE query_id IN ({query_ids})"
            dossiers = db.execute(f"SELECT id,format FROM dossiers WHERE entity_id IN ({entities})", args).fetchall()
            photos = db.execute(f"SELECT file_id FROM reference_photos WHERE entity_id IN ({entities})", args).fetchall()
            for child in ("dossiers", "photos"):
                if (self.directory / child).resolve().parent != self.directory.resolve():
                    raise ValueError("The local artifact directory resolves outside the workstation data directory.")
            for identifier, extension in dossiers:
                if re.fullmatch(r"[a-f0-9]{32}", identifier) and extension in {"md", "json"}:
                    (self.directory / "dossiers" / f"publicscope-{identifier}.{extension}").unlink(missing_ok=True)
            for identifier, in photos:
                if re.fullmatch(r"[a-f0-9]{32}", identifier):
                    (self.directory / "photos" / f"{identifier}.png").unlink(missing_ok=True)
            db.execute(f"DELETE FROM queries {criterion}", args)
            if expired_only:
                db.execute("DELETE FROM registry_cache WHERE stored_at<=?", (int(now.timestamp()) - 900,))
                db.execute("DELETE FROM parcel_slices WHERE expires<=?", (now.timestamp(),))
            else:
                db.execute("DELETE FROM registry_cache")
                db.execute("DELETE FROM parcel_slices")
        if not expired_only:
            with self.connect() as db:
                db.execute("PRAGMA wal_checkpoint(TRUNCATE)")

    def export(self, entity_id: str, format: Literal["md", "json"]) -> tuple[str, str] | None:
        self.purge(expired_only=True)
        with self.connect() as db:
            db.execute("BEGIN")
            row = db.execute("""SELECT e.payload, q.mode, q.coverage, s.summary FROM resolved_entities e
                             JOIN queries q ON e.query_id=q.id LEFT JOIN discovery_snapshots s ON s.query_id=q.id
                             WHERE e.id=?""", (entity_id,)).fetchone()
            if not row:
                return None
            candidate = self._candidate(db, entity_id, exporting=True)
            photo = db.execute("SELECT metadata FROM reference_photos WHERE entity_id=?", (entity_id,)).fetchone()
        if candidate is None:
            return None
        metadata = json.loads(photo[0]) if photo else None
        snapshot = json.loads(row[3]) if row[3] else {}
        briefing = (cited_briefing(ExecutiveBriefing.model_validate(snapshot["briefing"]), candidate.facts)
                    if snapshot.get("briefing") else None)
        created_at = timestamp()
        if format == "json":
            content = json.dumps({
                "schema_version": 2, "created_at": created_at, "mode": row[1],
                "candidate": candidate.model_dump(mode="json"), "coverage": json.loads(row[2]),
                **({"briefing": briefing.model_dump(mode="json")} if briefing else {}),
                "reference_photo": metadata,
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
                    citations = " · ".join(
                        f"{markdown_escape(fact.source.record_id or fact.record_key)} · <{fact.source.url}> · "
                        f"{fact.source.retrieved_at.isoformat()}" for fact in line.evidence)
                    block.append(f"- {markdown_escape(line.text)} · {citations}")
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
        destination = directory / filename
        staging = directory / f".{dossier_id}.part"
        try:
            with staging.open("x", encoding="utf-8", newline="\n") as handle:
                handle.write(content)
                handle.flush()
                os.fsync(handle.fileno())
            with self.connect() as db:
                db.execute("INSERT INTO dossiers VALUES (?, ?, ?, ?, ?)",
                           (dossier_id, entity_id, format, created_at, content))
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
