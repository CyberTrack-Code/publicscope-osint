"""Bounded, single-workstation sparse discovery. Replay and live share admission and resolution."""

from __future__ import annotations

import asyncio
import hashlib
import json
import os
import time
from collections import Counter, deque
from dataclasses import dataclass, field, replace
from datetime import datetime, timezone
from pathlib import Path
from typing import Awaitable, Callable, Literal
from urllib.parse import urlsplit
from uuid import uuid4

from pydantic import ValidationError

from . import ai_strategist as strategist
from .deduction import reconstruct
from .geography import VERSION as GEOGRAPHY_VERSION, Place, locality
from .models import (DEVELOPER_PROVIDERS, DISCOVERY_POLICY, NICKNAME_VERSION, Coverage, EvidenceField, IndexLead, Observation, Record,
                     ResearchPivot, ResearchPlan, Search, SearchResult, SmartSearch, Source, SparseSearch, folded)
from .registries import (COUNTY_LAYERS, COUNTY_PORTALS, DISCOVERY_SOURCES, DiscoveryBatch, batch,
                         brave_policy, county_parcels, courtlistener, devto, github, live_news, smart_npi,
                         edgar, gravatar, npi, orange_parcels, orcid, palm_beach_situs,
                         smart_dbpr, smart_dbpr_extracts, smart_fec, smart_parcels,
                         sparse_brave, sparse_dbpr, sparse_edgar, sparse_fec, sparse_parcels, wikidata, wikipedia)
from .resolve import discovery_tokens, identity_pair, paired_components, smart_criteria, sparse_cards
from .record_policy import public_record
from .storage import Storage
from .transport import (DISPATCH, DISPATCH_RETRY, QUEUE, RegistryClient, UpstreamBlocked, UpstreamCapped,
                        UpstreamError, UpstreamNotFound, UpstreamRateLimited)

CAPS = {1: 12, 2: 8, 3: 4}
SMART_CAPS = {1: 24, 2: 16, 3: 8}
STAGES = {1: "Seed", 2: "Corroborate", 3: "Expand"}
PHASE_SECONDS = {1: 14, 2: 10, 3: 8}
MAX_ROWS = 500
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
    query: SparseSearch | SmartSearch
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
    retried: set[tuple[str, str]] = field(default_factory=set)
    stage: str = "Validate"
    partial: Literal["cancelled", "deadline"] | None = None
    deadline: float = 0
    network_deadline: float = 0
    epoch: int = 0
    sealed: bool = False
    admitted: int = 0
    emit: Callable[[str, object], None] | None = None
    duplicates: dict[str, list[Observation]] = field(default_factory=dict)
    research: ResearchPlan | None = None
    pivots: list[ResearchPivot] = field(default_factory=list)

    def progress_event(self):
        if self.emit:
            self.emit("progress", {"stage": self.stage, "outgoing": self.outgoing, "leads": self.leads,
                                   "pivots": self.pivots})

    def note(self, hop: int, provider: str, url: str):
        if len(self.outgoing) < 48 and not any(entry["url"] == url for entry in self.outgoing):
            self.outgoing.append({"hop": hop, "provider": DISCOVERY_SOURCES[provider][0], "url": url, "state": "queued"})
            self.progress_event()

    def charge(self, hop: int, provider: str, url: str, robots: bool, *, replay=False):
        if self.stop.is_set() or time.monotonic() >= min(self.deadline, self.network_deadline or self.deadline):
            raise UpstreamCapped("Dispatch closed by Stop or deadline.")
        key = (provider, url)
        retry = DISPATCH_RETRY.get()
        if key in self.seen and (not retry or key in self.retried):
            raise UpstreamCapped("Identical request already attempted; it will not be repeated.")
        if sum(self.calls.values()) >= 40 or self.calls[hop] >= (SMART_CAPS if isinstance(self.query, SmartSearch) else CAPS)[hop]:
            raise UpstreamCapped(f"Hop {hop} dispatch budget exhausted.")
        path = urlsplit(url).path
        # Exact SEC filing and person submissions are bounded direct lookups, not listing pages.
        if not robots and not (provider == "sec" and (path.startswith("/submissions/") or "/edgar/data/" in path)):
            page_key = (hop, provider)
            more_pages = ((provider == "dbpr" and isinstance(self.query, SmartSearch))
                          or (provider == "github" and self.research))
            page_budget = 3 if more_pages else 2
            if self.pages[page_key] >= page_budget:
                raise UpstreamCapped(f"Hop {hop} provider page budget exhausted.")
            self.pages[page_key] += 1
        self.calls[hop] += 1
        if retry:
            self.retried.add(key)
        self.seen.add(key)
        if not replay:
            for entry in self.outgoing:
                if entry["url"] == url:
                    entry["state"] = "dispatched"
                    self.progress_event()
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
                observations = (self.observation(item, hop) for item in group[:50])
                return DiscoveryBatch(tuple(replace(row, standalone=True) if run.research else row for row in observations),
                                      "fixture", "Synthetic replay.")
            return Job(provider, replay, parent)
        return [job(provider, parent, group) for (provider, parent), group in sorted(groups.items())]

    def observation(self, row, hop) -> Observation:
        key, provider = row["id"], row["publisher"]
        uri = f"https://publicscope-fixture.invalid/{provider}/{key}"
        citation = Source(provider=DISCOVERY_SOURCES[provider][0], url=uri, retrieval_url=uri, record_id=key,
                          kind="synthetic fixture", retrieved_at=self.instant,
                          response_sha256=hashlib.sha256(json.dumps(row, sort_keys=True).encode()).hexdigest())
        fields = []
        for label, value, relation, section in (
            ("Observed date", row.get("observed"), None, "identity"),
            ("Subject-bound record reference", ", ".join(row.get("references", ())), None, "identity"),
            ("Published linked account identifier", (row.get("handle_link") or [None])[-1], "public-handle", "indexes"),
            ("Shared instrument", row.get("instrument"), None, "businesses"),
            ("Co-reporting owner on filing", row.get("associate"), "co-filer", "relationships"),
            ("Co-grantee on deed", row.get("co_grantee"), "co-grantee", "relationships"),
            ("Public handle", row.get("handle"), "public-handle", "indexes"),
            ("Profile created", row.get("created"), None, "indexes"),
            ("ORCID iD", row.get("orcid"), None, "indexes"),
            ("Parcel ID", row.get("parcel"), None, "properties"),
            ("Filing date", row.get("filed"), None, "businesses"),
            ("Original issue date", row.get("issued"), None, "licenses"),
            ("Public registry identifier", row.get("public_id"), None, "licenses"),
            ("DBPR license number", (row.get("authority") or [None])[-1], None, "licenses"),
        ):
            if value:
                fields.append(EvidenceField(label=label, section=section, value=value, relation=relation))
        role = row.get("role", "parcel situs" if provider in {"parcel", "palm-beach-parcel"} else "reported locality")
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
    def __init__(self, client: RegistryClient, store: Storage, fixture: Path, *, live=False, classic=()):
        self.client, self.store, self.replay, self.live = client, store, Replay(fixture), live
        self.plans: dict[str, Run] = {}
        self.active: Run | None = None
        self.classic = classic
        self.smart_cases = json.loads(fixture.with_name("smart-resolution.json").read_text(encoding="utf-8"))["cases"]
        self.deductive_cases = json.loads(fixture.with_name("deductive-replay.json").read_text(encoding="utf-8"))["cases"]
        self.research_cases = json.loads(fixture.with_name("research-replay.json").read_text(encoding="utf-8"))["cases"]

    def prepare(self, query: SparseSearch | SmartSearch, *, place=None, research=None) -> dict:
        place = locality(query) if place is None else place
        if self.active:
            raise RunBusy()
        if isinstance(query, SparseSearch) and query.mode == "live" and not self.live:
            raise PermissionError("Sparse live discovery is disabled. Use offline fixtures until the local live scope is enabled.")
        now = datetime.now(timezone.utc) if query.mode == "live" else self.replay.instant
        started = time.monotonic()
        self.plans = {key: plan for key, plan in self.plans.items() if started - plan.created <= 120}
        while len(self.plans) >= 16:
            self.plans.pop(next(iter(self.plans)))
        run = Run(query, place, started, now, research=research)
        self.plans[run.id] = run
        permissions = {
            "parcel": "H1 county, exact parcel-situs city and optional ZIP", "dbpr": "H1 official CSV paths only",
            "fec": "H1 given name, state and ZIP when evaluation is enabled", "sec": "H2 public CIK and filing ID",
            "github": "H2 reported full name; H3 explicit public handle", "orcid": "H2 reported name; H3 explicit ORCID iD",
            "court": "H2 reported full name in the civil case-name filter", "dev": "H3 explicit public handle",
        }
        if isinstance(query, SmartSearch):
            permissions.update(parcel="Parcel situs and bounded tax-roll owner / keyword filters",
                               dbpr="Official CSV downloads; name and locality filtered locally",
                               fec="Entered contributor name, state, city and ZIP; local display only",
                               sec="Issuer keyword or full name, followed by bounded public filings",
                               github="Entered handle or full name; bounded publisher profile lookups",
                               wikipedia="Entered name or handle", wikidata="Entered name or handle",
                               gravatar="Entered handle", npi="Entered given name, surname, city, state and ZIP")
            if place.fips == "12095" and query.keyword and not (query.given or query.surname or query.handle):
                permissions["orange-parcel"] = "Entered street or parcel keyword and Orange County locality"
            if place.fips in COUNTY_LAYERS:
                permissions[COUNTY_LAYERS[place.fips].provider] = "Entered name or parcel keyword and locality"
        if research:
            permissions.update(
                parcel="Locality, entered name or keyword, and exact parcel IDs from admitted public records",
                github="Entered public handle or an entered or admitted full name",
                orcid="Entered or admitted name, or an exact published ORCID iD",
                wikipedia="Entered name, keyword or handle, or a full name from an admitted public record",
                dev="Entered handle or a publisher-specific handle from an admitted record",
                court="Civil docket captions for the entered subject or an admitted full name",
            )
            if place.fips in COUNTY_LAYERS:
                permissions[COUNTY_LAYERS[place.fips].provider] = "Locality, name or keyword, and admitted parcel IDs"
            if query.handle_provider:
                permissions = {query.handle_provider: "Exact public identifier from the selected publisher"}
        selected = getattr(query, "handle_provider", "")
        if isinstance(query, SmartSearch) and not selected and place.name and self._index_subject(query):
            permissions["gdelt"] = "Entered subject and city for published news coverage"
            if brave_policy(now) == "ok":
                permissions["brave"] = "Entered subject and city for authorized transient index display"
        permissions = {key: value for key, value in permissions.items()
                       if (key not in DEVELOPER_PROVIDERS or key == selected)
                       and (place.fips or key != "parcel")}
        return {"id": run.id, "variants": query.variants(), "city": place.name, "county": place.county, "state": place.state,
                "county_fips": place.fips, "zip_code": place.zip_code, "geography": GEOGRAPHY_VERSION,
                "neighborhood": place.neighborhood,
                "nicknames": NICKNAME_VERSION, "policy": DISCOVERY_POLICY, "research": research,
                "selected_profile_provider": selected,
                "developer_choices": strategist.developer_choices(query, research) if isinstance(query, SmartSearch) else [],
                "preview_bounds": {"hops": 3, "pivots_per_followup": 2, "requests": 40},
                "recipients": [{"provider": DISCOVERY_SOURCES[key][0], "fields": value}
                               for key, value in permissions.items()] if query.mode == "live" else []}

    def stop(self, run_id: str) -> bool:
        for run in (self.active, self.plans.get(run_id)):
            if run and run.id == run_id:
                if not run.stop.is_set() and not run.sealed:
                    run.epoch += 1
                    run.stop.set()
                return True
        return False

    def progress(self, run_id: str) -> dict | None:
        run = self.active
        if not run or run.id != run_id:
            return None
        return {"stage": run.stage, "outgoing": run.outgoing, "leads": run.leads, "pivots": run.pivots}

    @staticmethod
    def coverage(provider, status, detail="", count=0):
        name, family, url = DISCOVERY_SOURCES[provider]
        return Coverage(provider=name, family=family, url=url, status=status, count=count, detail=detail)

    async def _job(self, run, hop, job):
        policy = DISPATCH.set(lambda url, robots: run.charge(hop, job.provider, url, robots))
        queued = QUEUE.set(lambda url: run.note(hop, job.provider, url))
        try:
            async with asyncio.timeout(9 if run.research else None):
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

    async def _phase(self, run: Run, hop: int, jobs: list[Job], *, until=None):
        run.stage = STAGES[hop]
        run.progress_event()
        queue = deque()
        counts = Counter()
        for job in jobs:
            selected = getattr(run.query, "handle_provider", "")
            if (selected and selected != job.provider) or (
                    job.provider in DEVELOPER_PROVIDERS and not selected
                    and (isinstance(run.query, SmartSearch) or run.query.mode == "live")):
                continue
            if len(queue) < 48 and counts[job.provider] < 12:
                queue.append(job)
                counts[job.provider] += 1
            else:
                self._coverage_event(run, job.provider, "capped", "Provider queue capacity reached.")
        accepted = []
        pending = {}
        phase_deadline = (min(run.network_deadline, until or time.monotonic() + PHASE_SECONDS[hop])
                          if run.query.mode == "live" and run.network_deadline else run.deadline)
        epoch = run.epoch
        phase_capped = False
        stopper = asyncio.create_task(run.stop.wait())
        try:
            while queue or pending:
                if run.stop.is_set() or time.monotonic() >= phase_deadline:
                    phase_capped = self._phase_timeout(run, phase_deadline)
                    break
                busy = {job.provider for job in pending.values()}
                for job in tuple(queue):
                    if len(pending) == (6 if run.research else 2):
                        break
                    if job.provider in busy:
                        continue
                    queue.remove(job)
                    busy.add(job.provider)
                    pending[asyncio.create_task(self._job(run, hop, job))] = job
                done, _ = await asyncio.wait(set(pending) | {stopper}, timeout=max(0, phase_deadline - time.monotonic()),
                                             return_when=asyncio.FIRST_COMPLETED)
                if not done or stopper in done or run.epoch != epoch:
                    phase_capped = self._phase_timeout(run, phase_deadline)
                    break
                for task in tuple(pending):
                    if task not in done:
                        continue
                    job = pending.pop(task)
                    result = task.result()
                    rows = [row for row in result.observations if (row.record.source.kind == "synthetic fixture") ==
                            (run.query.mode == "offline")]
                    if run.query.mode == "live" or run.research:
                        rows = [replace(row, record=record) for row in rows if (record := public_record(row.record, run.as_of))]
                    rows = rows[:MAX_ROWS - run.admitted]
                    run.admitted += len(rows)
                    accepted.extend(rows)
                    run.leads.extend(result.leads)
                    self._coverage_event(run, job.provider, result.status, f"Hop {hop}. {result.detail}".strip(),
                                         len(rows) + len(result.leads))
                    if result.leads:
                        run.progress_event()
                if stopper in done:
                    run.partial = "cancelled"
                    break
        finally:
            for task in (*pending, stopper):
                if not task.done():
                    task.cancel()
            await asyncio.gather(*pending, stopper, return_exceptions=True)
        queue.extendleft(reversed(pending.values()))
        for job in queue:
            if phase_capped:
                self._coverage_event(run, job.provider, "capped", f"Hop {hop} ended at its time budget.")
            else:
                self._coverage_event(run, job.provider, "skipped", f"Hop {hop} not completed: {run.partial}.")
        return accepted

    @staticmethod
    def _phase_timeout(run, phase_deadline):
        if run.stop.is_set():
            run.partial = "cancelled"
        elif phase_deadline == run.deadline:
            run.partial = "deadline"
        else:
            return True
        return False

    def _coverage_event(self, run, provider, status, detail="", count=0):
        row = self.coverage(provider, status, detail, count)
        run.coverage.append(row)
        if run.emit:
            run.emit("coverage", row)

    def _seed_jobs(self, run):
        variants = run.query.variants()
        return [Job("parcel", lambda: sparse_parcels(self.client, self.store, run.place, variants, run.as_of)),
                Job("dbpr", lambda: sparse_dbpr(self.client, run.place, variants)),
                Job("fec", lambda: sparse_fec(self.client, run.place, variants))]

    @staticmethod
    def _index_subject(query: SmartSearch):
        return query.person or query.given or query.surname or query.keyword or query.handle

    def _smart_jobs(self, run):
        query, place = run.query, run.place
        if query.handle_provider:
            return [self._direct_job(query, query.handle_provider)]
        jobs = []
        if not (query.given or query.surname or query.keyword or place.scoped):
            return jobs
        if place.fips:
            jobs.append(Job("parcel", lambda: smart_parcels(self.client, query, place, pages=1 if run.research else 2)))
        if place.fips == "12095" and query.keyword and not (query.given or query.surname or query.handle):
            jobs.insert(0, Job("orange-parcel", lambda: orange_parcels(self.client, query, place)))
        if place.fips in COUNTY_LAYERS:
            jobs.insert(0, Job(COUNTY_LAYERS[place.fips].provider, lambda: county_parcels(self.client, query, place)))
        files = smart_dbpr_extracts(query, place)
        if files:
            jobs.append(Job("dbpr", lambda: smart_dbpr(self.client, query, place, *files[0])))
        else:
            self._coverage_event(run, "dbpr", "manual", "Official license verification is available.")
        for filename, specialty in files[1:]:
            jobs.append(Job("dbpr", lambda filename=filename, specialty=specialty:
                            smart_dbpr(self.client, query, place, filename, specialty)))
        jobs.append(Job("fec", lambda: smart_fec(self.client, query, place)))
        jobs.append(Job("npi", lambda: smart_npi(self.client, query, place)))
        if subject := self._index_subject(query):
            if place.name:
                jobs.insert(0, Job("gdelt", lambda: live_news(self.client, subject, place.name)))
                status = brave_policy(run.as_of)
                if status == "ok":
                    jobs.insert(1, Job("brave", lambda: sparse_brave(self.client, subject, place.name, run.as_of, hop=1)))
                else:
                    self._coverage_event(run, "brave", status, "Requires a free plan, operator key and provider authorization.")
        if query.keyword:
            jobs.append(self._direct_job(query, "sec"))
        elif run.research and query.person:
            jobs.extend(self._direct_job(query, provider) for provider in ("sec", "court"))
        return jobs

    def _research_jobs(self, run):
        query, place = run.query, run.place
        if query.handle_provider:
            return [self._direct_job(query, query.handle_provider)]
        jobs = self._smart_jobs(run)
        if run.research.alternate_surname and place.fips:
            other = query.model_copy(update={"first_name": "", "last_name": run.research.alternate_surname, "excluded_aliases": ()})
            jobs.append(Job("parcel", lambda: smart_parcels(self.client, other, place, pages=1)))
            if place.fips in COUNTY_LAYERS:
                jobs.append(Job(COUNTY_LAYERS[place.fips].provider, lambda: county_parcels(self.client, other, place)))
        angles = {"Property": strategist.PROPERTY, "Licenses and identifiers": strategist.LICENSES,
                  "Corporations": strategist.BUSINESS, "Campaign finance": strategist.FINANCE, "Open indexes": strategist.PROFILES}
        priorities = {angle: index for index, angle in enumerate(run.research.angles)}
        def priority(job):
            angle = {"brave": strategist.WEB, "gdelt": strategist.WEB, "court": strategist.DOCKETS}.get(job.provider,
                         angles[DISCOVERY_SOURCES[job.provider][1]])
            return priorities.get(angle, len(priorities))
        return sorted(jobs, key=priority)

    def _pivot_jobs(self, option, hop):
        query = SmartSearch.model_validate({**option.pivot.query, "mode": "live"})
        place = locality(query)
        if option.kind == "name":
            providers = ("court",)
            base = [self._direct_job(query, provider) for provider in providers]
        elif option.kind == "handle":
            base = [self._direct_job(query, option.publisher)]
        else:
            base = [Job("parcel", lambda: smart_parcels(self.client, query, place, pages=1))]
            if place.fips == "12099" and option.parent.record.source.provider == DISCOVERY_SOURCES["palm-beach-parcel"][0]:
                base.insert(0, Job("palm-beach-parcel", lambda: palm_beach_situs(self.client, option.target, place)))
            elif place.fips in COUNTY_LAYERS:
                base.insert(0, Job(COUNTY_LAYERS[place.fips].provider, lambda: county_parcels(self.client, query, place)))
        def routed(job):
            async def lookup():
                batch = await job.execute()
                return replace(batch, observations=tuple(replace(row, hop=hop, parent=option.parent.record.key,
                                                                 standalone=True, pivot_ceiling=option.pivot.score)
                                                         for row in batch.observations))
            return Job(job.provider, lookup, option.parent.record.key)
        return [routed(job) for job in base]

    async def _model_step(self, run, execute, fallback, *, until=None):
        deadline = min(run.deadline, until if until is not None else run.deadline)
        if run.stop.is_set() or time.monotonic() >= deadline:
            return await fallback()
        choice = asyncio.create_task(execute())
        stop = asyncio.create_task(run.stop.wait())
        try:
            done, _ = await asyncio.wait({choice, stop}, timeout=max(0, deadline - time.monotonic()),
                                         return_when=asyncio.FIRST_COMPLETED)
            return choice.result() if choice in done else await fallback()
        finally:
            for task in (choice, stop):
                if not task.done():
                    task.cancel()
            await asyncio.gather(choice, stop, return_exceptions=True)

    async def _research_pivots(self, run, seeds, candidates, fixture, blocked):
        options = []
        seen = set()
        current = seeds
        for hop in (2, 3):
            if run.stop.is_set() or time.monotonic() >= run.network_deadline:
                break
            until = min(run.network_deadline, time.monotonic() + PHASE_SECONDS[hop])
            run.stage = f"Plan follow-ups for hop {hop}"
            run.progress_event()
            offered = strategist.pivot_options(run.query, run.place, current, hop, seen, dispatched=run.seen)
            if hop == 3 and len(offered) < 2 and current is not seeds:
                remaining = seen | {option.signature for option in offered}
                offered.extend(strategist.pivot_options(run.query, run.place, seeds, hop, remaining, dispatched=run.seen))
            offered = [option for option in offered if option.kind != "name" or option.parent.record.key not in blocked]
            offered = [option for option in offered if option.publisher not in DEVELOPER_PROVIDERS]
            offline_query = run.query.model_copy(update={"analyst_mode": "offline"})
            chosen = await self._model_step(run, lambda: strategist.choose_pivots(run.query, offered),
                                            lambda: strategist.choose_pivots(offline_query, offered), until=until)
            if run.stop.is_set() or time.monotonic() >= until:
                break
            options.extend(chosen)
            seen.update(option.signature for option in chosen)
            run.pivots.extend(option.pivot for option in chosen)
            run.progress_event()
            jobs = (self.replay.jobs(run, fixture, hop, {option.parent.record.key for option in chosen})
                    if run.query.mode == "offline" else [job for option in chosen for job in self._pivot_jobs(option, hop)])
            rows = await self._phase(run, hop, jobs, until=until)
            if run.query.mode == "offline":
                caps = {}
                for option in chosen:
                    key = option.parent.record.key
                    caps[key] = min(caps.get(key, 100), option.pivot.score)
                rows = [replace(row, pivot_ceiling=caps.get(row.parent, 0)) for row in rows]
            before = set(candidates)
            self._admit(candidates, rows, run.duplicates)
            # A parallel source may be capped or return the seed again. Untried admitted
            # seeds can still supply a final bounded comparison.
            current = [row for key, row in candidates.items() if key not in before] or seeds
        return options

    def _direct_job(self, query: SmartSearch, provider, *, partial=False):
        async def lookup():
            adapter = {"sec": edgar if query.keyword else sparse_edgar, "github": github, "dev": devto, "gravatar": gravatar, "orcid": orcid,
                       "wikipedia": wikipedia, "wikidata": wikidata, "court": courtlistener, "npi": npi}[provider]
            name = query.person or (query.keyword if provider in {"wikipedia", "wikidata", "court"} else "")
            spec = Search.model_construct(full_name=name, keyword=query.keyword, middle=query.middle,
                                          state=query.state, handle=query.handle if provider in
                                          {"github", "dev", "gravatar", "orcid", "wikipedia", "wikidata"} else "", mode="live")
            rows = await adapter(self.client, query if partial else spec)
            return batch(Observation(row, "practice" if provider == "npi" else "publisher record", 1, row.key,
                         authority=("sec-reporting-owner", row.stable_id) if provider == "sec" and query.person and row.stable_id
                         else None) for row in rows)
        return Job(provider, lookup)

    def _smart_fixture(self, query, place, research=False):
        def match(raw):
            if query.handle_provider and raw["publisher"] != query.handle_provider:
                return False
            row = self.replay.observation(raw, 1)
            return self._smart_match(query, place, row)
        if query.handle_provider:
            hits = [raw for case in self.research_cases for stage in ("seed", "corroborate", "expand")
                    for raw in case.get(stage, ()) if match(raw)]
            return {"seed": hits}
        # Benchmark cases are independent scenarios, including near-identical distractors.
        # A workstation replay exposes a single scenario rather than pooling them.
        cases = (*self.research_cases, *self.replay.cases, *self.smart_cases, *self.deductive_cases) if research else (
            *self.replay.cases, *self.smart_cases, *self.deductive_cases)
        return next((case for case in cases
                     if any(map(match, case.get("seed", ())))), {})

    def _classic_jobs(self, query, place):
        providers = {info[0]: key for key, info in DISCOVERY_SOURCES.items()}
        groups: dict[str, list[Observation]] = {}
        for record in self.classic:
            provider = providers.get(record.source.provider, "index")
            if provider in DEVELOPER_PROVIDERS and query.handle_provider != provider:
                continue
            if query.handle_provider and provider != query.handle_provider:
                continue
            role = "practice" if provider == "npi" else "fixture record"
            row = Observation(record, role, 1, record.key)
            if self._smart_match(query, place, row):
                groups.setdefault(provider, []).append(row)

        def job(provider, rows):
            async def replay():
                return DiscoveryBatch(tuple(rows[:50]), "fixture", "Synthetic replay.")
            return Job(provider, replay)
        return [job(provider, rows) for provider, rows in groups.items()]

    @staticmethod
    def _smart_match(query, place, row):
        if not smart_criteria(query, row.record):
            return False
        record = row.record
        if not place.scoped or place.match(record, role=row.role):
            return True
        # Public indexes often omit locality. Admit these separately as unverified leads.
        if record.source.kind == "open index" or record.handle or record.source.provider == "SEC EDGAR":
            return not (record.state and place.state and record.state != place.state or
                        record.zip_code and place.zip_code and record.zip_code != place.zip_code or
                        record.city and place.name and folded(record.city) != folded(place.name))
        return False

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
            if isinstance(run.query, SmartSearch):
                matches = Discovery._smart_match(run.query, run.place, row)
                if not matches and run.research and run.research.alternate_surname:
                    alternative = run.query.model_copy(update={"first_name": "", "last_name": run.research.alternate_surname,
                                                               "excluded_aliases": ()})
                    matches = Discovery._smart_match(alternative, run.place, row)
                if not matches:
                    continue
            elif not surname or given not in variants or not locality_strength:
                continue
            tier = 1 if not row.egress else 0
            rank = (tier, int(bool(variants) and given != variants[0]), -locality_strength)
            key = (rank, row.record.source.provider, row.record.key)
            lineage = (row.lineage or row.record.key, row.record.key if not row.lineage else "")
            prior = by_lineage.get(lineage)
            if prior and prior[1].record.key != row.record.key:
                keep, copy = (row, prior[1]) if key < prior[0] else (prior[1], row)
                run.duplicates.setdefault(keep.record.key, []).extend([copy, *run.duplicates.pop(copy.record.key, [])])
            if prior is None or key < prior[0]:
                by_lineage[lineage] = (key, row)
        ranked = sorted(by_lineage.values(), key=lambda pair: pair[0])
        eligible = [(key, row) for key, row in ranked if row.egress and row.record.subject_kind == "person"
                    and discovery_tokens(row.record.name)[2]
                    and (not isinstance(run.query, SmartSearch) or
                         (not row.record.handle and row.record.source.kind != "open index"))]
        blocked = set()
        if len(eligible) > 5 and eligible[4][0][0] == eligible[5][0][0]:
            tied = eligible[4][0][0]
            blocked = {row.record.key for key, row in eligible if key[0] == tied}
        candidates = [row for _, row in ranked][:MAX_ROWS]
        branches = [row for _, row in eligible[:5] if row.record.key not in blocked]
        return candidates, branches, blocked

    async def run(self, run_id, *, fixture_case=None, seconds=35, emit=None, analyze=None, terminal=None) -> SearchResult:
        if self.active:
            raise RunBusy()
        run = self.plans.pop(run_id, None)
        if not run or run.id != run_id or time.monotonic() - run.created > 120:
            raise PlanMissing()
        if run.query.mode == "live" and run.research and run.research.live_blocked:
            raise PlanMissing()
        self.active = run
        run.emit = emit
        run.deadline = time.monotonic() + seconds
        run.network_deadline = run.deadline - min(3, seconds / 4) if run.query.mode == "live" else run.deadline
        try:
            await asyncio.to_thread(self.store.purge, expired_only=True)
            offline = run.query.mode == "offline"
            smart = isinstance(run.query, SmartSearch)
            fixture = {}
            if offline:
                fixture = fixture_case if fixture_case is not None else (
                    self._smart_fixture(run.query, run.place, bool(run.research)) if smart else self.replay.select(run.query, run.place))
                jobs = self.replay.jobs(run, fixture, 1, set())
                if smart and fixture_case is None and (run.query.handle or run.query.keyword or run.query.person):
                    jobs.extend(self._classic_jobs(run.query, run.place))
            else:
                jobs = self._research_jobs(run) if run.research else self._smart_jobs(run) if smart else self._seed_jobs(run)
            initial = await self._phase(run, 1, jobs)
            run.stage = "Select"
            run.progress_event()
            seeds, frontier, blocked = self._select(run, initial)
            candidates = {row.record.key: row for row in seeds}
            seed_order = {row.record.key: i for i, row in enumerate(seeds)}
            if blocked and not run.research:
                self._coverage_event(run, "candidate-selection", "capped", "Equally ranked records crossed the five-branch cap.")
            research_options = []
            if run.research and not run.query.handle_provider:
                research_options = await self._research_pivots(run, seeds, candidates, fixture, blocked)
            elif not run.research and not getattr(run.query, "handle_provider", ""):
                h2 = self.replay.jobs(run, fixture, 2, {row.record.key for row in frontier}) if offline else [
                    self._provider_job(provider, seed) for seed in frontier for provider in
                    (*H2, "dev") if provider != "dev" or seed.handle_link and seed.handle_link[0] == "dev"]
                if smart and not offline and run.query.person:
                    direct = ("github", "sec", "orcid", "wikipedia", "wikidata", "court") if not run.query.handle else ("sec", "court")
                    if not run.query.keyword:
                        direct_jobs = [self._direct_job(run.query, provider) for provider in direct]
                        explicit = await self._phase(run, 2, direct_jobs)
                        for row in explicit:
                            if len(candidates) < MAX_ROWS and self._smart_match(run.query, run.place, row):
                                self._admit_observation(candidates, row, run.duplicates)
                corroboration = await self._phase(run, 2, h2)
                self._admit(candidates, corroboration, run.duplicates)
                parents = self._h3_frontier(candidates, seed_order)
                h3 = self.replay.jobs(run, fixture, 3, {row.record.key for row in parents}) if offline else self._expand_jobs(parents)
                self._admit(candidates, await self._phase(run, 3, h3), run.duplicates)
            run.stage = "Resolve"
            run.progress_event()
            cards = await asyncio.to_thread(sparse_cards, run.query, run.place, list(candidates.values()),
                                            seed_order, blocked, run.duplicates)
            ambiguous = bool(blocked) or (smart and bool(run.query.handle) and
                         sum(any(fact.relation == "public-handle" and folded(str(fact.value).removeprefix("@")) ==
                                 folded(run.query.handle) for fact in card.facts) for card, _ in cards) > 1)
            status = ("abstained no-match" if not cards else "abstained ambiguous" if ambiguous else
                      "corroborated" if any(card.status == "corroborated" for card, _ in cards) else "provisional")
            self._coverage_event(run, "index", "manual", "Open the previewed search terms in your browser.")
            if smart:
                for provider, detail in (
                    ("clerk-directory", "Choose the county for deeds, mortgages, public marriage indexes and eligible civil or traffic dockets."),
                    ("dbpr-directory", "Official public real estate, contractor, cosmetology and trade records."),
                    ("fdacs-security", "Official Chapter 493 private security licensing."),
                    ("sunbiz-officer", "Official corporation and LLC officer or registered agent lookup."),
                ):
                    self._coverage_event(run, provider, "manual", detail)
                if run.place.fips in COUNTY_PORTALS:
                    self._coverage_event(run, f"county-{run.place.fips}", "manual", "Official county property portal.")
                elif run.place.fips:
                    self._coverage_event(run, "county-directory", "manual", "Use the official directory for this county's appraiser.")
                for provider, hint in (("faa-airmen", "Name or certificate number"), ("faa-aircraft", "Aircraft N-number"),
                                       ("fcc", "Licensee name or call sign")):
                    if not any(item.provider == DISCOVERY_SOURCES[provider][0] for item in run.coverage):
                        self._coverage_event(run, provider, "manual", f"Open the official public lookup. {hint}.")
            if smart and (run.query.person or run.query.keyword):
                self._coverage_event(run, "sunbiz", "manual", "Open the official Florida business search.")
            if run.stop.is_set() or time.monotonic() >= run.deadline:
                run.partial = "cancelled" if run.stop.is_set() else "deadline"
            summary = {"status": status, "partial": run.partial}
            if analyze:
                run.stage = "Analyze"
                run.progress_event()
                summary["analyst"] = await self._model_step(run,
                    lambda: analyze(run.query, run.place, cards, status, allow_provider=not run.partial),
                    lambda: analyze(run.query, run.place, cards, status, allow_provider=False))
            if smart:
                loop = asyncio.get_running_loop()
                def stage(name):
                    def report():
                        run.stage = name
                        run.progress_event()
                    loop.call_soon_threadsafe(report)
                await asyncio.to_thread(reconstruct, run.query, run.place, cards, list(candidates.values()), status, stage=stage)
            if smart:
                run.stage = "Build executive briefing"
                run.progress_event()
                options = strategist.pivot_options(run.query, run.place, candidates.values(), 2)
                briefing = await self._model_step(run,
                    lambda: strategist.brief(run.query, cards, options),
                    lambda: strategist.brief(run.query, cards, options, allow_provider=False))
                summary["briefing"] = briefing.model_dump(mode="json")
                if run.research:
                    summary.update(research=run.research.model_dump(mode="json"),
                                   pivots=[option.pivot.model_dump(mode="json") for option in research_options])
            if run.stop.is_set() or time.monotonic() >= run.deadline:
                summary["partial"] = "cancelled" if run.stop.is_set() else "deadline"
            run.stage = "Commit"
            run.progress_event()
            run.sealed = True
            records = {row.record.key: row.record for row in candidates.values()}
            records.update((row.record.key, row.record) for rows in run.duplicates.values() for row in rows)
            return await asyncio.to_thread(self.store.save_search, run.query, list(records.values()),
                                           cards, run.coverage, run_id=run.id, summary=summary, policy=DISCOVERY_POLICY,
                                           terminal=terminal(run.epoch) if terminal else None)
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
    def _admit_observation(candidates, row, duplicates):
        if row.record.key in candidates:
            return
        if row.lineage and (row.hop < 3 or row.standalone):
            original = next((peer for peer in candidates.values()
                             if peer.lineage == row.lineage and (peer.hop < 3 or peer.standalone)), None)
            if original is not None:
                duplicates.setdefault(original.record.key, []).append(row)
                return
        candidates[row.record.key] = row

    @staticmethod
    def _admit(candidates, rows, duplicates=None):
        if duplicates is None:
            duplicates = {}
        for row in sorted(rows, key=lambda item: (item.parent or "", item.record.source.provider, item.record.key)):
            if len(candidates) < MAX_ROWS and (parent := candidates.get(row.parent)):
                # Destination permission is intersected with the entire derivation path.
                if parent.egress and (parent.export or not row.export):
                    Discovery._admit_observation(candidates, row, duplicates)
