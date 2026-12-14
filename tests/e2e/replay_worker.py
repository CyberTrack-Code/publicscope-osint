"""Run the production ASGI app with one controllably slow fixture for stream tests."""

import asyncio
from copy import deepcopy
from dataclasses import replace
from datetime import datetime, timezone
from email.utils import format_datetime
from functools import partial
import os
from pathlib import Path
import sys
from uuid import uuid4

import uvicorn
import httpx

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from engine.chrome_copilot import ChromeSession, NEEDS_HUMAN
from engine.deduction import contextual_record
from engine.discovery import Discovery, Job, Replay
from engine.main import create_app
from engine import ai_strategist, main, model_provider
from engine.models import ChromeEvidence, EvidenceField, Observation, Record, Source
from engine.registries import DiscoveryBatch, batch
from engine.snapshots import DBPR_ROOT, bootstrap_artifacts
from engine.transport import RegistryClient


jobs = Replay.jobs
research_jobs = Discovery._research_jobs
parcel_followups = Discovery._parcel_followups
pivot_jobs = Discovery._pivot_jobs
OWNER_KEY = "browser-fixture-parcel"


class ReplayVault:
    records = {}

    def __init__(self, namespace):
        self.namespace = namespace

    def read(self, provider):
        return deepcopy(self.records.get((self.namespace, provider)))

    def write(self, provider, value):
        self.records[self.namespace, provider] = deepcopy(value)

    def delete(self, provider):
        self.records.pop((self.namespace, provider), None)


def publisher_reply(request):
    if request.url.host == "www2.myfloridalicense.com":
        if request.url.path == "/robots.txt":
            return httpx.Response(200, text="User-agent: *\nAllow: /sto/file_download/extracts/")
        if str(request.url) == DBPR_ROOT + "lic48auc.csv":
            return httpx.Response(200, content=b'25,RE,"SYNCSAMPLE, ARIADNE",,,,,,BOYNTON BEACH,FL,33435,,BK543,A,,,01/01/2020,01/01/2028,,,BK543,\n',
                                  headers={"Content-Type": "text/csv", "Last-Modified": format_datetime(datetime.now(timezone.utc), usegmt=True)})
    if request.url.host != "api.tavily.com":
        return httpx.Response(403)
    if request.url.path == "/robots.txt":
        return httpx.Response(200, text="User-agent: *\nAllow: /search")
    import json
    body = json.loads(request.content)
    if request.headers.get("Authorization") != "Bearer fixture-tavily-2026":
        return httpx.Response(401)
    terms = body.get("query")
    assert body.get("search_depth") == "basic" and not body.get("include_raw_content")
    assert terms in {"Florida Department of Business and Professional Regulation", "Browser Fixture Boynton Beach"}
    if body.get("topic") == "news":
        assert terms == "Browser Fixture Boynton Beach" and body.get("max_age_hours") == -1
        return httpx.Response(200, json={"results": [{"url": "https://example.org/licensed-news",
                                                      "title": "Licensed news fixture"}]})
    return httpx.Response(200, json={"results": [{"url": "https://example.org/licensed-fixture",
                                                  "title": "Licensed publisher fixture"}]})


async def model_reply(provider, name, _instructions, signals, properties, *, probe_key=None):
    assert provider == "openai"
    assert all(key in {"order"} for key in properties)
    if name == "publicscope_probe":
        assert probe_key == "fixture-terra-2026" and signals == ["public index lead", 0]
        order = [0]
    else:
        assert name in {"publicscope_steering", "publicscope_briefing"}
        assert "fixture-terra" not in str(signals) and "Boynton" not in str(signals)
        order = list(range(len(signals)))
    model_provider.VERIFIED_MODEL.set(model_provider.OPENAI_MODEL)
    model_provider.VERIFIED_USAGE.set((98, 12, "stop"))
    return {"order": order}


class BrowserReplay(ChromeSession):
    async def run(self):
        self.publish("navigating", "Opening the WUSF native search in Chrome.")
        self.publish("needs_human", NEEDS_HUMAN)
        await self.resume.wait()
        self.receipt = ChromeEvidence(id=uuid4().hex, title="Public browser fixture headline",
            source=Source(provider="WUSF", kind="open index", url="https://www.wusf.org/local/2025-06-14/browser-fixture",
                          record_id="browser-fixture", retrieved_at=datetime.now(timezone.utc)))
        self.pending = False
        self.publish("ready", "Review this public headline and pin it to the search.")
        await asyncio.Event().wait()

    async def pin(self, receipt_id):
        if not self.receipt or self.receipt.id != receipt_id:
            return None
        self.pins[:] = [self.receipt]
        self.publish("pinned", "The reviewed public page is pinned to this search.")
        return self.receipt


def browser_fixture_jobs(self, run):
    if not run.research or run.research.subject != "Browser Fixture":
        return research_jobs(self, run)

    async def seed():
        await asyncio.sleep(1.5)
        record = Record(key=OWNER_KEY, name="Browser Fixture", state="FL", city="Boynton Beach", county="Palm Beach",
            zip_code="33435", address_kind="parcel", address="123 Example Fern Way",
            source=Source(provider="Palm Beach County Property Appraiser", kind="official", record_id="FIXTURE-1",
                          url="https://publicscope-fixture.invalid/parcel/FIXTURE-1", retrieved_at=run.as_of), fields=(
                EvidenceField(section="properties", label="Parcel ID", value="FIXTURE-1"),
                EvidenceField(section="properties", label="Owner on tax roll", value="Browser Fixture")))
        return batch([Observation(record, "parcel situs", 1, record.key, parcel_point=(26.525, -80.070))])

    async def news_outage():
        return DiscoveryBatch(status="unavailable", detail="GDELT fixture timed out.")

    return [Job("palm-beach-parcel", seed), Job("gdelt", news_outage)]


async def browser_fixture_context(self, run, candidates):
    if OWNER_KEY not in candidates:
        return await parcel_followups(self, run, candidates)
    record = Record(key="neighbor-fixture", name="FIXTURE-2", state="FL", subject_kind="parcel",
        source=Source(provider="Palm Beach County Property Appraiser", kind="official", record_id="FIXTURE-2",
                      url="https://publicscope-fixture.invalid/parcel/FIXTURE-2", retrieved_at=run.as_of), fields=(
            EvidenceField(section="properties", label="Parcel ID", value="FIXTURE-2"),
            EvidenceField(section="properties", label="Owner on tax roll", value="Independent Example LLC"),
            EvidenceField(section="properties", label="Situs street name", value="EXAMPLE FERN WAY"),
            EvidenceField(section="properties", label="Subdivision / plat", value="Fable Heights"),
            EvidenceField(section="properties", label="Deed year", value="2022")))
    neighbor = contextual_record(Observation(record, "parcel context", 2, record.key, parcel_point=(26.5253, -80.0698)), run.as_of)
    return run.parcel_inputs, {OWNER_KEY: [neighbor]}, {}, {}, {}


def browser_fixture_pivots(self, option, hop):
    return [] if option.parent.record.key == OWNER_KEY else pivot_jobs(self, option, hop)


def fixture_jobs(self, run, case, hop, parents):
    scheduled = jobs(self, run, case, hop, parents)
    if hop == 1 and run.research and run.research.query == "Research Alex in Boynton":
        def slow(job):
            async def execute():
                await asyncio.sleep(7)
                return await job.execute()
            return replace(job, execute=execute)
        return [slow(job) if job.provider == "dbpr" else job for job in scheduled]
    if hop == 2 and run.research and run.research.query == "Alex In Boynton Beach":
        def slow_follow_up(job):
            async def execute():
                await asyncio.sleep(1.5)
                return await job.execute()
            return replace(job, execute=execute)
        return [slow_follow_up(job) for job in scheduled]
    return scheduled


async def serve():
    runtime = Path(os.environ["PUBLICSCOPE_RUNTIME"])
    marker = runtime / "chromium-restart"
    while True:
        application = create_app(chrome_factory=BrowserReplay)
        server = uvicorn.Server(uvicorn.Config(application, host="127.0.0.1", port=4320, access_log=False,
                                               proxy_headers=False, timeout_graceful_shutdown=2))
        worker = asyncio.create_task(server.serve())
        while not worker.done() and not marker.is_file():
            await asyncio.sleep(0.05)
        restarting = marker.is_file() and not worker.done()
        if restarting:
            for channel in application.state.streams.values():
                if channel.task and not channel.task.done():
                    channel.task.cancel()
                    channel.publish("error", {"detail": "Replay worker restarted."})
            server.should_exit = True
        await worker
        if not restarting:
            break
        marker.unlink()


if __name__ == "__main__":
    main.WindowsCredentials = ReplayVault
    main.open_official_portals = lambda _directory, urls: {"opened": len(urls)}
    main.Bootstrap = partial(main.Bootstrap, artifacts=lambda today: [
        spec for spec in bootstrap_artifacts(today) if spec.url == DBPR_ROOT + "lic48auc.csv"])
    main.RegistryClient = lambda quota: RegistryClient(quota=quota, transport=httpx.MockTransport(publisher_reply))
    model_provider.model_json = ai_strategist.model_json = model_reply
    Replay.jobs = fixture_jobs
    Discovery._research_jobs = browser_fixture_jobs
    Discovery._parcel_followups = browser_fixture_context
    Discovery._pivot_jobs = browser_fixture_pivots
    asyncio.run(serve())
