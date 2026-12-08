"""Bounded, single-workstation sparse discovery. Replay and live share admission and resolution."""

from __future__ import annotations

import asyncio
import hashlib
import json
import os
import time
from collections import Counter, deque
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Awaitable, Callable, Literal
from urllib.parse import urlsplit
from uuid import uuid4

from pydantic import ValidationError

from .geography import VERSION as GEOGRAPHY_VERSION, Place, locality
from .models import (DISCOVERY_POLICY, NICKNAME_VERSION, Coverage, EvidenceField, IndexLead, Observation, Record,
                     Search, SearchResult, Source, SparseSearch, folded)
from .registries import (DISCOVERY_SOURCES, DiscoveryBatch, batch, brave_policy, courtlistener, devto, github,
                         orcid, sparse_brave, sparse_dbpr, sparse_edgar, sparse_fec, sparse_parcels)
from .resolve import discovery_tokens, identity_pair, paired_components, sparse_cards
from .storage import Storage
from .transport import DISPATCH, QUEUE, RegistryClient, UpstreamBlocked, UpstreamCapped, UpstreamError, UpstreamNotFound, UpstreamRateLimited

CAPS = {1: 12, 2: 8, 3: 4}
STAGES = {1: "Seed", 2: "Corroborate", 3: "Expand"}
H2 = ("sec", "github", "orcid", "court")


class RunBusy(Exception):
    pass


class PlanMissing(Exception):
    pass


@dataclass(frozen=True)
class Job:
    provider: str
    execute: Callable[[], Awaitable[DiscoveryBatch]]
    parent: str | None = None


@dataclass
class Run:
    query: SparseSearch
    place: Place
    created: float
    as_of: datetime
    id: str = field(default_factory=lambda: uuid4().hex)
    stop: asyncio.Event = field(default_factory=asyncio.Event)
    coverage: list[Coverage] = field(default_factory=list)
    outgoing: list[dict] = field(default_factory=list)
    leads: list[IndexLead] = field(default_factory=list)
    calls: Counter = field(default_factory=Counter)
    pages: Counter = field(default_factory=Counter)
    seen: set[tuple[str, str]] = field(default_factory=set)
    stage: str = "Validate"
    partial: Literal["cancelled", "deadline"] | None = None
    deadline: float = 0

    def note(self, hop: int, provider: str, url: str):
        if len(self.outgoing) < 48 and not any(entry["url"] == url for entry in self.outgoing):
            self.outgoing.append({"hop": hop, "provider": DISCOVERY_SOURCES[provider][0], "url": url, "state": "queued"})

    def charge(self, hop: int, provider: str, url: str, robots: bool, *, replay=False):
        if self.stop.is_set() or time.monotonic() >= self.deadline:
            raise UpstreamCapped("Dispatch closed by Stop or deadline.")
        key = (provider, url)
        if key in self.seen:
            raise UpstreamCapped("Identical request already attempted; it will not be repeated.")
        if self.calls[hop] >= CAPS[hop]:
            raise UpstreamCapped(f"Hop {hop} dispatch budget exhausted.")
        path = urlsplit(url).path
        # Exact SEC filing and person submissions are bounded direct lookups, not listing pages.
        if not robots and not (provider == "sec" and (path.startswith("/submissions/") or "/edgar/data/" in path)):
            page_key = (hop, provider)
            if self.pages[page_key] >= 2:
                raise UpstreamCapped(f"Hop {hop} provider page budget exhausted.")
            self.pages[page_key] += 1
        self.calls[hop] += 1
        self.seen.add(key)
        if not replay:
            for entry in self.outgoing:
                if entry["url"] == url:
                    entry["state"] = "dispatched"
                    break


class Replay:
    def __init__(self, fixture: Path):
        payload = json.loads(fixture.read_text(encoding="utf-8"))
        self.instant = datetime.fromisoformat(payload["as_of"])
        self.cases = payload["cases"]

    def select(self, query: SparseSearch, place: Place) -> dict:
        return next((case for case in self.cases if folded(case["query"]["first_name"]) == folded(query.first_name)
                     and folded(case["query"]["city"]) == folded(place.name)
                     and (not query.zip_code or case["query"]["zip_code"] == query.zip_code)), {})

    def jobs(self, run: Run, case: dict, hop: int, parents: set[str]) -> list[Job]:
        name = {1: "seed", 2: "corroborate", 3: "expand"}[hop]
        rows = [row for row in case.get(name, ()) if hop == 1 or row.get("trigger") in parents]
        groups = {}
        for row in rows:
            groups.setdefault((row["publisher"], row.get("trigger")), []).append(row)
        if not groups and hop == 1:
            groups["dbpr", None] = []

        def job(provider, parent, group):
            async def replay():
                run.charge(hop, provider, f"replay:{hop}:{provider}:{parent}", False, replay=True)
                return DiscoveryBatch(tuple(self.observation(item, hop) for item in group[:50]), "fixture", "Synthetic replay.")
            return Job(provider, replay, parent)
        return [job(provider, parent, group) for (provider, parent), group in sorted(groups.items())]

    def observation(self, row, hop) -> Observation:
        key, provider = row["id"], row["publisher"]
        uri = f"https://publicscope-fixture.invalid/{provider}/{key}"
        citation = Source(provider=DISCOVERY_SOURCES[provider][0], url=uri, retrieval_url=uri,
                          kind="synthetic fixture", retrieved_at=self.instant,
                          response_sha256=hashlib.sha256(json.dumps(row, sort_keys=True).encode()).hexdigest())
        fields = []
        for label, value, relation, section in (
            ("Observed date", row.get("observed"), None, "identity"),
            ("Subject-bound record reference", ", ".join(row.get("references", ())), None, "identity"),
            ("Published linked account identifier", (row.get("handle_link") or [None])[-1], "public-handle", "indexes"),
            ("Shared instrument", row.get("instrument"), None, "businesses"),
            ("Co-reporting owner on filing", row.get("associate"), "co-filer", "relationships"),
            ("Public handle", row.get("handle"), "public-handle", "indexes"),
            ("DBPR license number", (row.get("authority") or [None])[-1], None, "licenses"),
        ):
            if value:
                fields.append(EvidenceField(label=label, section=section, value=value, relation=relation))
        role = row.get("role", "parcel situs" if provider == "parcel" else "reported locality")
        record = Record(key=key, name=row["name"], reported_name=row["name"], source=citation,
                        city=row.get("city", ""), county=row.get("county", ""), state="FL" if row.get("city") else "",
                        zip_code=row.get("zip", ""), address=row.get("address", ""),
                        address_kind="business" if role == "practice" else "parcel" if role == "parcel situs" else "",
                        handle=row.get("handle", ""), fields=tuple(fields), birth_year=row.get("birth_year"))
        return Observation(record, role, hop, row.get("lineage", f"{provider}:{key}"), row.get("trigger"),
                           tuple(row["authority"]) if row.get("authority") else None, tuple(row.get("references", ())),
                           tuple(row["handle_link"]) if row.get("handle_link") else None, row.get("instrument"),
                           egress=provider != "fec", export=provider != "fec")


class Discovery:
    def __init__(self, client: RegistryClient, store: Storage, fixture: Path, *, live=False):
        self.client, self.store, self.replay, self.live = client, store, Replay(fixture), live
        self.plans: dict[str, Run] = {}
        self.active: Run | None = None

    def prepare(self, query: SparseSearch) -> dict:
        place = locality(query)
        if self.active:
            raise RunBusy()
        if query.mode == "live" and not self.live:
            raise PermissionError("Sparse live discovery is disabled. Use offline fixtures until the local live scope is enabled.")
        now = datetime.now(timezone.utc) if query.mode == "live" else self.replay.instant
        started = time.monotonic()
        self.plans = {key: plan for key, plan in self.plans.items() if started - plan.created <= 120}
        while len(self.plans) >= 16:
            self.plans.pop(next(iter(self.plans)))
        run = Run(query, place, started, now)
        self.plans[run.id] = run
        permissions = {
            "parcel": "H1 county, exact parcel-situs city and optional ZIP", "dbpr": "H1 official CSV paths only",
            "fec": "H1 given name, state and ZIP when evaluation is enabled", "sec": "H2 public CIK and filing ID",
            "github": "H2 reported full name; H3 explicit public handle", "orcid": "H2 reported name; H3 explicit ORCID iD",
            "court": "H2 reported full name in the civil case-name filter", "dev": "H3 explicit public handle",
            "brave": "H2 reported full name and city if provider authorization is enabled",
        }
        return {"id": run.id, "variants": query.variants(), "city": place.name, "county": place.county,
                "county_fips": place.fips, "zip_code": place.zip_code, "geography": GEOGRAPHY_VERSION,
                "nicknames": NICKNAME_VERSION, "policy": DISCOVERY_POLICY,
                "recipients": [{"provider": DISCOVERY_SOURCES[key][0], "fields": value}
                               for key, value in permissions.items()] if query.mode == "live" else []}

    def stop(self, run_id: str) -> bool:
        for run in (self.active, self.plans.get(run_id)):
            if run and run.id == run_id:
                run.stop.set()
                return True
        return False

    def progress(self, run_id: str) -> dict | None:
        run = self.active
        if not run or run.id != run_id:
            return None
        return {"stage": run.stage, "outgoing": run.outgoing, "leads": run.leads}

    @staticmethod
    def coverage(provider, status, detail="", count=0):
        name, family, url = DISCOVERY_SOURCES[provider]
        return Coverage(provider=name, family=family, url=url, status=status, count=count, detail=detail)

    async def _job(self, run, hop, job):
        policy = DISPATCH.set(lambda url, robots: run.charge(hop, job.provider, url, robots))
        queued = QUEUE.set(lambda url: run.note(hop, job.provider, url))
        try:
            return await job.execute()
        except UpstreamCapped as error:
            return DiscoveryBatch(status="capped", detail=str(error))
        except UpstreamRateLimited as error:
            return DiscoveryBatch(status="rate-limited", detail=str(error))
        except UpstreamBlocked as error:
            return DiscoveryBatch(status="blocked", detail=str(error))
        except UpstreamNotFound as error:
            return DiscoveryBatch(status="empty", detail=str(error))
        except UpstreamError as error:
            return DiscoveryBatch(status="unavailable", detail=str(error))
        except (ValidationError, TimeoutError, KeyError, TypeError, ValueError, AttributeError):
            return DiscoveryBatch(status="unavailable", detail="Provider returned an unsupported response or timed out.")
        finally:
            QUEUE.reset(queued)
            DISPATCH.reset(policy)

    async def _phase(self, run: Run, hop: int, jobs: list[Job]):
        run.stage = STAGES[hop]
        queue = deque(jobs)
        accepted = []
        while queue:
            if run.stop.is_set() or time.monotonic() >= run.deadline:
                run.partial = "cancelled" if run.stop.is_set() else "deadline"
                break
            wave = [queue.popleft()]
            for other in queue:
                if other.provider != wave[0].provider:
                    queue.remove(other)
                    wave.append(other)
                    break
            tasks = [asyncio.create_task(self._job(run, hop, job)) for job in wave]
            stopper = asyncio.create_task(run.stop.wait())
            try:
                pending = set(tasks)
                while pending:
                    done, _ = await asyncio.wait(pending | {stopper}, timeout=max(0, run.deadline - time.monotonic()),
                                                 return_when=asyncio.FIRST_COMPLETED)
                    if not done or stopper in done:
                        run.partial = "cancelled" if run.stop.is_set() else "deadline"
                        break
                    pending -= done
                for task, job in zip(tasks, wave, strict=True):
                    if not task.done():
                        queue.appendleft(job)
                        continue
                    result = task.result()
                    rows = [row for row in result.observations if (row.record.source.kind == "synthetic fixture") ==
                            (run.query.mode == "offline")]
                    accepted.extend(rows)
                    run.leads.extend(result.leads)
                    run.coverage.append(self.coverage(job.provider, result.status, f"Hop {hop}. {result.detail}".strip(), len(rows) + len(result.leads)))
            finally:
                for task in (*tasks, stopper):
                    if not task.done():
                        task.cancel()
                await asyncio.gather(*tasks, stopper, return_exceptions=True)
            if run.partial:
                break
        for job in queue:
            run.coverage.append(self.coverage(job.provider, "skipped", f"Hop {hop} not completed: {run.partial}."))
        return accepted

    def _seed_jobs(self, run):
        variants = run.query.variants()
        return [Job("parcel", lambda: sparse_parcels(self.client, self.store, run.place, variants, run.as_of)),
                Job("dbpr", lambda: sparse_dbpr(self.client, run.place, variants)),
                Job("fec", lambda: sparse_fec(self.client, run.place, variants))]

    def _provider_job(self, provider, seed):
        adapter = {"sec": sparse_edgar, "github": github, "dev": devto, "orcid": orcid, "court": courtlistener}[provider]
        async def lookup():
            query = Search(full_name=seed.record.name, mode="live")
            if provider == "dev" and seed.handle_link:
                query = Search(handle=seed.handle_link[1], mode="live")
            rows = await adapter(self.client, query)
            return batch([Observation(row, "reported locality", 2, row.key, seed.record.key,
                                      authority=("sec-reporting-owner", row.stable_id) if provider == "sec" and row.stable_id else None,
                                      instrument=row.source.url if provider == "sec" else None) for row in rows])
        return Job(provider, lookup, seed.record.key)

    def _expand_jobs(self, parents):
        jobs = []
        for parent in parents:
            if parent.handle_link:
                provider, handle = parent.handle_link
                adapter = {"github": github, "orcid": orcid, "dev": devto}.get(provider)
                if adapter:
                    def job(adapter, handle, parent):
                        async def lookup():
                            rows = await adapter(self.client, Search(handle=handle, mode="live"))
                            return batch([Observation(row, "account", 3, row.key, parent.record.key) for row in rows[:1]])
                        return lookup
                    jobs.append(Job(provider, job(adapter, handle, parent), parent.record.key))
            if parent.instrument and parent.instrument == parent.record.source.url:
                def instrument_job(parent):
                    async def lookup():
                        # Reuse only the exact, admitted filing receipt. No repeat request or new attribution.
                        key = "instrument:" + parent.record.key
                        fields = tuple(field for field in parent.record.fields if field.relation in {"co-filer", "co-officer"}
                                       or field.label in {"Filing date", "Accession number"})
                        if not fields:
                            return DiscoveryBatch()
                        record = parent.record.model_copy(update={"key": key, "fields": fields})
                        return batch([Observation(record, "shared instrument", 3, parent.lineage, parent.record.key)],
                                     cached=True, detail="Exact filing receipt reused from Hop 2.")
                    return lookup
                jobs.append(Job("sec", instrument_job(parent), parent.record.key))
        return jobs

    @staticmethod
    def _select(run, observations):
        variants = tuple(map(folded, run.query.variants()))
        by_lineage = {}
        for row in observations:
            given, _, surname, _ = discovery_tokens(row.record.name)
            locality_strength = run.place.match(row.record, role=row.role)
            if not surname or given not in variants or not locality_strength:
                continue
            tier = 1 if not row.egress else 0
            rank = (tier, int(given != variants[0]), -locality_strength)
            key = (rank, row.record.source.provider, row.record.key)
            lineage = (row.lineage or row.record.key, row.record.key if not row.lineage else "")
            if lineage not in by_lineage or key < by_lineage[lineage][0]:
                by_lineage[lineage] = (key, row)
        ranked = sorted(by_lineage.values(), key=lambda pair: pair[0])
        eligible = [(key, row) for key, row in ranked if row.egress]
        blocked = set()
        if len(eligible) > 5 and eligible[4][0][0] == eligible[5][0][0]:
            tied = eligible[4][0][0]
            blocked = {row.record.key for key, row in eligible if key[0] == tied}
        candidates = [row for _, row in ranked][:200]
        branches = [row for _, row in eligible[:5] if row.record.key not in blocked]
        return candidates, branches, blocked

    async def run(self, run_id, *, fixture_case=None, seconds=30) -> SearchResult:
        if self.active:
            raise RunBusy()
        run = self.plans.pop(run_id, None)
        if not run or run.id != run_id or time.monotonic() - run.created > 120:
            raise PlanMissing()
        self.active = run
        run.deadline = time.monotonic() + seconds
        try:
            await asyncio.to_thread(self.store.purge, expired_only=True)
            offline = run.query.mode == "offline"
            fixture = (self.replay.select(run.query, run.place) if fixture_case is None else fixture_case) if offline else {}
            initial = await self._phase(run, 1, self.replay.jobs(run, fixture, 1, set()) if offline else self._seed_jobs(run))
            run.stage = "Select"
            seeds, frontier, blocked = self._select(run, initial)
            candidates = {row.record.key: row for row in seeds}
            seed_order = {row.record.key: i for i, row in enumerate(seeds)}
            if blocked:
                run.coverage.append(self.coverage("index", "capped", "Equally ranked leads crossed the five-branch cap."))
            h2 = self.replay.jobs(run, fixture, 2, {row.record.key for row in frontier}) if offline else [
                self._provider_job(provider, seed) for seed in frontier for provider in
                (*H2, "dev") if provider != "dev" or seed.handle_link and seed.handle_link[0] == "dev"]
            if not offline and frontier:
                if brave_policy(run.as_of) == "ok":
                    subject = frontier[0].record
                    h2.insert(0, Job("brave", lambda: sparse_brave(self.client, subject.name, run.place.name, run.as_of)))
                else:
                    run.coverage.append(self.coverage("brave", brave_policy(run.as_of), "Manual search is available."))
            corroboration = await self._phase(run, 2, h2)
            self._admit(candidates, corroboration)
            parents = self._h3_frontier(candidates, seed_order)
            h3 = self.replay.jobs(run, fixture, 3, {row.record.key for row in parents}) if offline else self._expand_jobs(parents)
            self._admit(candidates, await self._phase(run, 3, h3))
            run.leads.clear()
            run.stage = "Resolve"
            cards = await asyncio.to_thread(sparse_cards, run.query, run.place, list(candidates.values()), seed_order, blocked)
            status = ("abstained no-match" if not seeds else "abstained ambiguous" if blocked else
                      "corroborated" if any(card.status == "corroborated" for card, _ in cards) else "provisional")
            run.coverage.append(self.coverage("index", "manual", "Open the previewed search terms in your browser."))
            if run.stop.is_set() or time.monotonic() >= run.deadline:
                run.partial = "cancelled" if run.stop.is_set() else "deadline"
            run.stage = "Commit"
            summary = {"status": status, "partial": run.partial}
            return await asyncio.to_thread(self.store.save_search, run.query, [row.record for row in candidates.values()],
                                           cards, run.coverage, run_id=run.id, summary=summary, policy=DISCOVERY_POLICY)
        finally:
            self.active = None

    @staticmethod
    def _h3_frontier(candidates, seed_order):
        blocks = paired_components(list(candidates.values()))
        assigned = {row.record.key: index for index, block in enumerate(blocks) for row in block}
        seeds = [row for row in candidates.values() if row.hop == 1]
        parents = []
        for row in candidates.values():
            if row.hop != 2 or not row.egress or row.parent not in candidates:
                continue
            block = assigned[row.record.key]
            if assigned[row.parent] != block or not identity_pair(candidates[row.parent], row):
                continue
            if any(identity_pair(seed, row) and assigned[seed.record.key] != block for seed in seeds):
                continue
            parents.append(row)
        return sorted(parents, key=lambda row: (seed_order.get(row.parent, len(seed_order)), row.record.key))[:2]

    @staticmethod
    def _admit(candidates, rows):
        for row in sorted(rows, key=lambda item: (item.parent or "", item.record.source.provider, item.record.key)):
            if len(candidates) < 200 and (parent := candidates.get(row.parent)):
                # Destination permission is intersected with the entire derivation path.
                if parent.egress and (parent.export or not row.export):
                    candidates.setdefault(row.record.key, row)
