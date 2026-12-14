"""Run the production ASGI app with one controllably slow fixture for stream tests."""

import asyncio
from dataclasses import replace
from datetime import datetime, timezone
import os
from pathlib import Path
import sys
from uuid import uuid4

import uvicorn

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from engine.chrome_copilot import ChromeSession, NEEDS_HUMAN
from engine.deduction import contextual_record
from engine.discovery import Discovery, Job, Replay
from engine.main import create_app
from engine.models import ChromeEvidence, EvidenceField, Observation, Record, Source
from engine.registries import batch


jobs = Replay.jobs
research_jobs = Discovery._research_jobs
parcel_followups = Discovery._parcel_followups
pivot_jobs = Discovery._pivot_jobs
OWNER_KEY = "browser-fixture-parcel"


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

    return [Job("palm-beach-parcel", seed)]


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
        server = uvicorn.Server(uvicorn.Config(create_app(chrome_factory=BrowserReplay), host="127.0.0.1", port=4320, access_log=False,
                                               proxy_headers=False, timeout_graceful_shutdown=0))
        worker = asyncio.create_task(server.serve())
        while not worker.done() and not marker.is_file():
            await asyncio.sleep(0.05)
        restarting = marker.is_file() and not worker.done()
        if restarting:
            server.should_exit = True
        await worker
        if not restarting:
            break
        marker.unlink()


if __name__ == "__main__":
    Replay.jobs = fixture_jobs
    Discovery._research_jobs = browser_fixture_jobs
    Discovery._parcel_followups = browser_fixture_context
    Discovery._pivot_jobs = browser_fixture_pivots
    asyncio.run(serve())
