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

from .models import Candidate, Coverage, Fact, Record, Search, SearchResult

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
CREATE TABLE IF NOT EXISTS registry_cache (
  cache_key TEXT PRIMARY KEY, stored_at INTEGER NOT NULL, payload TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS resolved_query ON resolved_entities(query_id);
CREATE INDEX IF NOT EXISTS raw_retrieved ON raw_records(retrieved_at);
"""


def timestamp() -> str:
    return datetime.now(timezone.utc).isoformat()


def markdown_escape(value: object) -> str:
    text = " ".join(str(value).split())
    return re.sub(r"([!#$%&()*+,./:;<=>?@\[\]\\^`_{|}~\-])", r"\\\1", text)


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

    def save_search(self, query: Search, records: list[Record],
                    candidates: list[tuple[Candidate, list[Record]]], coverage: list[Coverage]) -> SearchResult:
        query_id = uuid4().hex
        with self.connect() as db:
            db.execute("INSERT INTO queries VALUES (?, ?, ?, ?, ?)", (
                query_id, timestamp(), query.mode, query.model_dump_json(),
                json.dumps([row.model_dump(mode="json") for row in coverage]),
            ))
            db.executemany("INSERT INTO raw_records VALUES (?, ?, ?, ?, ?)", (
                (query_id, record.key, record.source.url, record.source.retrieved_at.isoformat(), record.model_dump_json())
                for record in records
            ))
            for candidate, _ in candidates:
                summary = candidate.model_dump(mode="json", exclude={"facts"})
                db.execute("INSERT INTO resolved_entities VALUES (?, ?, ?, ?)",
                           (candidate.id, query_id, candidate.confidence, json.dumps(summary)))
                for position, fact in enumerate(candidate.facts):
                    db.execute("INSERT INTO entity_attributes VALUES (?, ?, ?, ?, ?)",
                               (candidate.id, query_id, position, fact.record_key, fact.model_dump_json()))
                    if fact.relation:
                        db.execute("INSERT INTO entity_links VALUES (?, ?, ?, ?)",
                                   (candidate.id, position, fact.relation, str(fact.value)))
        return SearchResult(id=query_id, mode=query.mode, coverage=coverage,
                            candidates=[candidate for candidate, _ in candidates])

    def export(self, entity_id: str, format: Literal["md", "json"]) -> tuple[str, str] | None:
        with self.connect() as db:
            row = db.execute("""SELECT e.payload, q.mode, q.coverage FROM resolved_entities e
                             JOIN queries q ON e.query_id=q.id WHERE e.id=?""", (entity_id,)).fetchone()
            if not row:
                return None
            attributes = db.execute("SELECT payload FROM entity_attributes WHERE entity_id=? ORDER BY position",
                                    (entity_id,)).fetchall()
        candidate = Candidate.model_validate({
            **json.loads(row[0]), "facts": [Fact.model_validate_json(value) for value, in attributes],
        })
        created_at = timestamp()
        if format == "json":
            content = json.dumps({
                "schema_version": 1, "created_at": created_at, "mode": row[1],
                "candidate": candidate.model_dump(mode="json"), "coverage": json.loads(row[2]),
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
            for fact in candidate.facts:
                lines.append(
                    f"- **{markdown_escape(fact.label)}** — {markdown_escape(fact.value)}  \n"
                    f"  {markdown_escape(fact.source.provider)} ({fact.source.kind}) · "
                    f"<{fact.source.url.replace('<', '%3C').replace('>', '%3E')}> · "
                    f"{fact.source.retrieved_at.isoformat()} · Record match score {fact.weight:g}%"
                )
                if fact.source.retrieval_url:
                    retrieval = fact.source.retrieval_url.replace("<", "%3C").replace(">", "%3E")
                    lines[-1] += f" · Retrieved from <{retrieval}>"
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
