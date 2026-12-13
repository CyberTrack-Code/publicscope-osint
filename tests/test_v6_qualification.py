"""Deterministic release gates. Fault responses never leave the mock transport."""

import asyncio
from dataclasses import replace
from datetime import datetime, timezone
from hashlib import sha256
from io import BytesIO
import json
import platform
from random import Random
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from threading import Event
from statistics import median
from time import perf_counter

import httpx
import pytest
from fastapi.testclient import TestClient
from PIL import Image

from engine.ai_strategist import deterministic_plan
from engine.geography import CROSSWALK_SHA256, DATA
from engine.main import create_app
from engine.models import Candidate, Fact, Observation, Provenance, Record, ResearchRequest, Search, Source, DISCOVERY_POLICY
from engine.resolve import identity_pair, paired_components
from engine.run_stream import OWNER_LEASE_SECONDS, RunStream
from engine.storage import Storage
from engine.transport import (ROBOTS_TTL, ROUTE_POLICY_EXPIRES, RegistryClient, UpstreamBlocked, UpstreamError,
                              UpstreamRateLimited)

NOW = datetime(2026, 12, 8, tzinfo=timezone.utc)
SOURCE = Source(provider="Synthetic authority", record_id="TEST", url="https://publicscope-fixture.invalid/v6",
                retrieved_at=NOW, kind="synthetic fixture")


def observation(index, namespace="Synthetic", identifier="1", middle="Ann", **changes):
    key = f"v6-{index:04d}"
    row = Record(key=key, name=f"Alex {middle} Examplefern".replace("  ", " "),
                 source=SOURCE.model_copy(update={"record_id": key, "url": SOURCE.url + "/" + key}))
    return Observation(row, "publisher record", 1, key, authority=(namespace, identifier), **changes)


def test_g1_ambiguous_command_can_never_dispatch_without_selection(tmp_path, monkeypatch):
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    _, _, plan = deterministic_plan(ResearchRequest(query="Vance Boca", mode="live"))
    assert plan.live_blocked and plan.locality_choices == (("Boca Raton", "12099", "Palm Beach"),
                                                          ("Boca Grande", "12071", "Lee"))
    _, place, selected = deterministic_plan(ResearchRequest(query="Vance Boca", county="12071", mode="live"))
    assert (place.name, place.fips, selected.live_blocked) == ("Boca Grande", "12071", False)
    assert len(DATA["counties"]) == 67
    _, boynton, boynton_plan = deterministic_plan(ResearchRequest(query="Alex in Boynton"))
    assert (boynton.name, boynton.fips, boynton_plan.live_blocked) == ("Boynton Beach", "12099", False)
    assert deterministic_plan(ResearchRequest(query="@synthetic"))[0].handle == "synthetic"
    assert deterministic_plan(ResearchRequest(query="Miami LLC"))[0].keyword == "Miami LLC"
    for command, expected in [("parcel 12-34-56", "12-34-56"), ("license BK123456", "BK123456")]:
        assert deterministic_plan(ResearchRequest(query=command))[0].keyword == expected
    token = "k" * 64
    with TestClient(create_app(tmp_path, token, worker_host="testserver"), headers={"X-PublicScope-Internal": token}) as app:
        preview = app.post("/research-plan", json={"query": "Vance Boca", "mode": "live", "confirm_public_research": True}).json()
        denied = app.post("/search-stream", json={"run_id": preview["id"], "owner_token": preview["owner_token"]})
        assert denied.status_code == 422 and not app.post("/active-discovery", json={}).json()["run_id"]
    print(f"V6-G1 keyless Boca Raton 12099 ranks before Boca Grande 12071, live blocked until explicit selection; Boynton Beach 12099 direct; handle, LLC, parcel and license drafts; 67 counties; crosswalk {CROSSWALK_SHA256}")


def test_g1_g5_photo_only_draft_orientation_metadata_and_size(tmp_path):
    token = "k" * 64
    headers = {"X-PublicScope-Internal": token, "Content-Type": "image/jpeg"}
    image = Image.new("RGB", (8, 4))
    exif = Image.Exif()
    exif[274] = 6
    exif[270] = "Synthetic reference"
    source = BytesIO()
    image.save(source, format="JPEG", exif=exif)
    with TestClient(create_app(tmp_path, token, worker_host="testserver")) as app:
        draft = app.post("/photo-draft", content=source.getvalue(), headers=headers)
        assert draft.status_code == 200 and draft.headers["Content-Type"] == "image/png"
        with Image.open(BytesIO(draft.content)) as clean:
            assert clean.size == (4, 8) and clean.info == {}
        big = BytesIO()
        Image.new("1", (4001, 4000)).save(big, format="PNG")
        over_limit = app.post("/photo-draft", content=big.getvalue(), headers={**headers, "Content-Type": "image/png"})
        assert over_limit.status_code == 422 and "16 million pixels" in over_limit.json()["detail"]
        assert app.post("/photo-draft", content=b"invalid image", headers=headers).status_code == 422
    print("V6-G1/G5 photo-only draft without a candidate: orientation honored, metadata stripped, malformed and over-16MP headers rejected")


def test_g3_veto_over_id_normalized_cliques_and_500_record_budget():
    a = observation(0)
    b = observation(1, middle=" A.NＮ. ")
    unknown = observation(2, middle="")
    initial = observation(3, middle="A.")
    assert identity_pair(a, b) and identity_pair(a, unknown)
    assert identity_pair(a, initial) and identity_pair(unknown, initial)
    assert len(paired_components([initial, unknown, a])) == 1
    bridge = [
        replace(a, authority=None, references=(b.record.key,)),
        replace(b, authority=None, references=(unknown.record.key,)),
        replace(unknown, authority=None),
    ]
    assert all(len(block) == 1 for block in paired_components(bridge))
    triangle = [*bridge[:2], replace(bridge[2], references=(a.record.key,))]
    joined, = paired_components(triangle)
    assert [sum(identity_pair(vertex, other) for other in joined) for vertex in joined] == [2, 2, 2]
    assert not identity_pair(a, replace(b, lineage=a.lineage))
    print("V6-G3 bridge quarantined A-B/B-C without A-C; complete triangle degrees 2/2/2; repeated copy lineage supplies no edge")
    senior = replace(a, record=a.record.model_copy(update={"name": "Alex Ann Examplefern Senior"}))
    sr = replace(b, record=b.record.model_copy(update={"name": "Alex Ann Examplefern, Sr."}))
    jr = replace(b, record=b.record.model_copy(update={"name": "Alex Ann Examplefern Jr."}))
    assert identity_pair(senior, sr) and not identity_pair(senior, jr)
    organization = replace(b, record=b.record.model_copy(update={"subject_kind": "organization"}))
    assert not identity_pair(a, organization)
    stable_seeds = (71, 99, 103, 222)
    fixtures = {
        "mixed": [observation(index, identifier=str(index // 10)) for index in range(500)],
        "collision": [observation(index, middle=("Ann", "", "B.")[index % 3]) for index in range(500)],
    }
    digests = {
        "mixed": "9db95371a20bfb9a938cce08459e13f3f5f6af0537daf24884745a9453b1309e",
        "collision": "7d69aa85fbaa8758e7781506c6f087dd2146b2f3af5902354e6a3d26792b6266",
    }
    for name, records in fixtures.items():
        digest = sha256(json.dumps([(r.record.key, r.authority, r.record.name) for r in records]).encode()).hexdigest()
        assert digest == digests[name]
        expected = 50 if name == "mixed" else 500
        assert len(paired_components(records)) == expected
        for seed in stable_seeds:
            shuffled = records.copy()
            Random(seed).shuffle(shuffled)
            assert paired_components(shuffled) == paired_components(records)
        for _ in range(10):
            paired_components(records)
        elapsed = []
        for _ in range(100):
            start = perf_counter()
            paired_components(records)
            elapsed.append((perf_counter() - start) * 1000)
        assert max(elapsed) < 250
        print(f"V6-G3/G6 {name} 500 rows, 100 after 10 warmups, p50/p95/max ms "
              f"{median(elapsed):.2f}/{sorted(elapsed)[94]:.2f}/{max(elapsed):.2f}, 4 permutation seeds {stable_seeds}, {digest}")
    print(f"V6-G3 veto Ann vs A. over equal ID; normalized Ann and missing value cases pass; SQLite {sqlite3.sqlite_version} {platform.system()} {platform.machine()}")


def test_g2_thirty_scripted_fault_runs_and_durable_quota(tmp_path, monkeypatch):
    monkeypatch.setenv("PUBLICSCOPE_SEC_CONTACT", "test@example.invalid")

    async def exercise(fault, index):
        store = Storage(tmp_path / str(index))
        now = 1_800_000_000.0
        calls = []
        async def sleep(seconds):
            nonlocal now
            now += seconds
            await asyncio.sleep(0)
        entered = asyncio.Event()
        resume = asyncio.Event()
        probe = False
        rejected_at = None

        async def reply(request):
            nonlocal rejected_at
            calls.append((request.url.host, request.url.path))
            assert "cookie" not in request.headers
            if request.url.path == "/robots.txt":
                return httpx.Response(200, text="User-agent: *\nAllow: /\n")
            if request.url.host == "npiregistry.cms.hhs.gov":
                return httpx.Response(200, json={"results": []})
            if probe:
                entered.set()
                await resume.wait()
                return httpx.Response(200, json={})
            rejected_at = now
            return httpx.Response(fault, headers={"Retry-After": "120"} if fault == 429 else {})
        def client():
            return RegistryClient(transport=httpx.MockTransport(reply), quota=store, sleep=sleep,
                                  wall=lambda: now, steady=lambda: now)
        target, alternate = (("https://api.github.com/search/users", "https://api.github.com/users/synthetic")
                             if index % 2 else ("https://www.sec.gov/files/company_tickers.json",
                             "https://data.sec.gov/submissions/CIK0000000001.json"))
        target_route = (httpx.URL(target).host, httpx.URL(target).path)
        group = RegistryClient.group(target_route[0])
        good = "https://npiregistry.cms.hhs.gov/api/"
        broker = client()
        exception = {403: UpstreamBlocked, 429: UpstreamRateLimited, 503: UpstreamError}[fault]
        try:
            bad, healthy = await asyncio.gather(broker.get(target), broker.get(good), return_exceptions=True)
            assert isinstance(bad, exception) and healthy.status == 200
            assert calls.count(target_route) == (2 if fault == 503 else 1)
            if fault == 503:
                with pytest.raises(UpstreamError):
                    await broker.get(target)
                assert calls.count(target_route) == 3
        finally:
            await broker.close()
        restarted = client()
        try:
            before = list(calls)
            with pytest.raises(exception):
                await restarted.get(target)
            assert calls == before
            assert store.next_dispatch(group, now - 7200, 1)[0]
            if fault == 429:
                now = rejected_at + 119
                with pytest.raises(UpstreamRateLimited):
                    await restarted.get(alternate)
                assert calls == before
            if fault == 503:
                now += 59
                with pytest.raises(UpstreamError, match="circuit breaker"):
                    await restarted.get(alternate)
                assert calls == before
                now += 1
                probe = True
                in_flight = asyncio.create_task(restarted.get(target))
                try:
                    await asyncio.wait_for(entered.wait(), timeout=2)
                    async with asyncio.timeout(2):
                        contender = client()
                        try:
                            with pytest.raises(UpstreamError, match="circuit breaker"):
                                await contender.get(alternate)
                        finally:
                            await contender.close()
                finally:
                    resume.set()
                    assert (await in_flight).status == 200
                assert calls.count(target_route) == 4
        finally:
            await restarted.close()
    async def run():
        for index in range(30):
            await exercise((403, 429, 503)[index % 3], index)
    asyncio.run(run())
    print("V6-G2/G6 30 mock 403/429/503 runs across GitHub and shared SEC origins, 30 healthy controls, 0 forbidden/excess sends, <=1 retry/task, durable 60s breaker/one probe, 429 hold and rollback passed")


def test_g2_robots_revalidation_denies_dispatch_after_policy_changes():
    async def exercise():
        now = 1_800_000_000.0
        calls = []
        allowed = True
        async def sleep(seconds):
            nonlocal now
            now += seconds
        def reply(request):
            path = request.url.path
            calls.append(path)
            if path == "/robots.txt":
                directive = "Allow" if allowed else "Disallow"
                return httpx.Response(200, text=f"User-agent: *\n{directive}: /\n")
            return httpx.Response(200, json={})
        client = RegistryClient(transport=httpx.MockTransport(reply), steady=lambda: now, wall=lambda: now, sleep=sleep)
        target = "https://api.github.com/users/synthetic"
        try:
            assert (await client.get(target)).status == 200
            now += ROBOTS_TTL
            allowed = False
            assert not await client.cached_allowed(target)
            with pytest.raises(UpstreamBlocked, match="disallows"):
                await client.get(target)
            now = ROUTE_POLICY_EXPIRES
            with pytest.raises(UpstreamBlocked, match="review has expired"):
                await client.get(target)
            assert calls == ["/robots.txt", "/users/synthetic", "/robots.txt"]
        finally:
            await client.close()
    asyncio.run(exercise())
    print("V6-G2 mock robots permit expiry rechecked before dispatch, changed denial and expired packaged policy blocked without a target request")


def test_g3_g4_fts_literal_expiry_restart_and_contributor_exclusion(tmp_path):
    from engine.resolve import discovery_facts
    row = observation(19)
    identity = row.record.key
    eligible = Fact(section="identity", label="Published name", value="Moorhen Word", source=row.record.source,
                    record_key=identity, weight=1, factors=[],
                    provenance=Provenance(hop=1, locator="name", lineage=identity, policy=DISCOVERY_POLICY,
                                          status="live", expires_at=datetime(2099, 1, 1, tzinfo=timezone.utc)))
    restricted_record = row.record.model_copy(update={"key": "fec", "source": SOURCE.model_copy(
        update={"provider": "Federal Election Commission", "kind": "official"})})
    restricted = eligible.model_copy(update={"value": "Hiddencontributor",
                                              "source": restricted_record.source, "record_key": "fec"})
    store = Storage(tmp_path)
    card = Candidate(id="c" * 32, name="Moorhen Word", confidence=20, records=2, facts=[eligible, restricted], factors=[])
    store.save_search(Search(full_name="Moorhen Word"), [row.record, restricted_record], [(card, [])], [])
    hits = store.full_text("Moorhen")
    assert hits and hits[0]["fact"] == eligible
    assert store.full_text('"MoOrhen"*') and not store.full_text("Moorhen OR Hiddencontributor")
    assert not store.full_text("Hiddencontributor")
    with store.connect() as db:
        db.execute("""UPDATE entity_attributes SET payload=json_set(payload,'$.provenance.expires_at','2000-01-01T00:00:00Z')
                      WHERE record_key=?""", (identity,))
    assert not Storage(tmp_path).full_text("Moorhen")
    live_card = card.model_copy(update={"id": "f" * 32, "facts": [eligible]})
    run = store.save_search(Search(full_name="Moorhen Word"), [row.record], [(live_card, [])], [],
                            summary={}, policy=DISCOVERY_POLICY)
    assert store.full_text("Moorhen")
    with store.connect() as db:
        db.execute("UPDATE discovery_snapshots SET policy='revoked' WHERE query_id=?", (run.id,))
        assert db.execute("SELECT count(*) FROM evidence_fts WHERE evidence_fts MATCH 'Moorhen'").fetchone() == (0,)
    assert store.read_discovery(run.id) is None
    assert store.export(live_card.id, "json") is None
    store.purge()
    assert not Storage(tmp_path).full_text("Moorhen")
    assert discovery_facts(row, [])[0].source.record_id == identity
    print("V6-G3 transaction-bound WAL/FTS5, literal MATCH, expiry/restart/revocation/purge and contributor exclusion passed")


def test_g3_admission_cap_never_persists_501st_row(tmp_path, monkeypatch):
    from engine.discovery import Discovery, Job
    from engine.main import DISCOVERY_FIXTURE
    from engine.registries import batch

    store = Storage(tmp_path)
    discovery = Discovery(None, store, DISCOVERY_FIXTURE)
    query, place, plan = deterministic_plan(ResearchRequest(query="Alex in Boynton", mode="live", analyst_mode="offline"))
    def official(index, name):
        row = observation(index, identifier=str(index))
        return replace(row, record=row.record.model_copy(update={
            "name": name, "city": "Boynton Beach", "state": "FL", "county": "Palm Beach",
            "source": row.record.source.model_copy(update={"kind": "official"}),
        }))
    rows = [official(index, "Alex Examplefern") for index in range(500)]
    excess = official(500, "Alex Overflowfern")

    async def exercise():
        first_batch = asyncio.Event()
        async def emit_first():
            return batch(rows)
        async def emit_excess():
            await first_batch.wait()
            return batch([excess])
        monkeypatch.setattr(discovery, "_research_jobs", lambda _: [
            Job("palm-beach-parcel", emit_first), Job("dbpr", emit_excess)])
        def emit(event, data):
            if event == "coverage" and data.count == 500:
                first_batch.set()
        identifier = discovery.prepare(query, place=place, research=plan)["id"]
        return await discovery.run(identifier, emit=emit)

    result = asyncio.run(exercise())
    assert len(result.candidates) == 500
    with store.connect() as db:
        assert db.execute("SELECT count(*) FROM raw_records WHERE query_id=?", (result.id,)).fetchone() == (500,)
    assert store.full_text("Examplefern") and not store.full_text("Overflowfern")
    print("V6-G3/G6 mock 501 observations offered, 500 persisted and indexed, excess row absent from SQLite and FTS")


def test_g5_g6_owner_epoch_passive_cursor_and_terminal_barriers():
    class Scheduled:
        def __init__(self, seconds, callback, generation):
            assert seconds == OWNER_LEASE_SECONDS == 2
            self.callback = callback
            self.generation = generation
            self.cancelled = False

        def cancel(self):
            self.cancelled = True

    async def exercise():
        stopped = []
        hub, secret = RunStream.issue("d" * 32, lambda: stopped.append(True))
        assert hub.owns(secret) and not hub.owns("0"*64) and not hub.owns(None)
        first = hub.connect(True)
        for _ in range(7):
            assert hub.connect(False) == 0
        assert hub.connect(False) is None
        hub.disconnect(0)
        assert not stopped
        hub.disconnect(first)
        second = hub.connect(True)
        hub.owner_expired(first)
        assert not stopped
        assert hub.connect(False) == 0
        readers = [hub.frames(0, second, None), *(hub.frames(0, 0, None) for _ in range(7))]
        assert all("event: progress" in frame for frame in await asyncio.gather(*(anext(reader) for reader in readers)))
        from engine.run_stream import HISTORY_LENGTH
        end = HISTORY_LENGTH + 12
        for index in range(end):
            hub.publish("coverage", {"count": index})
        assert len(hub.events) == HISTORY_LENGTH
        assert all(f"id: {end}\nevent: snapshot" in frame for frame in await asyncio.gather(*(anext(reader) for reader in readers)))
        hub.publish("error", {"detail": "test terminal"})
        hub.publish("coverage", {"count": 999})
        assert all(f"id: {end + 1}\nevent: error" in frame for frame in await asyncio.gather(*(anext(reader) for reader in readers)))
        ended = await asyncio.gather(*(anext(reader) for reader in readers), return_exceptions=True)
        assert all(isinstance(result, StopAsyncIteration) for result in ended) and hub.observers == 0
        hub.owner_expired(second)
        assert not stopped
        scheduled = []
        def schedule(*args):
            timer = Scheduled(*args)
            scheduled.append(timer)
            return timer

        next_hub = RunStream("e" * 32, secret, lambda: stopped.append(True), schedule=schedule)
        owner = next_hub.connect(True)
        next_hub.disconnect(owner)
        assert not stopped
        latest = next_hub.connect(True)
        assert scheduled[0].cancelled
        scheduled[0].callback(scheduled[0].generation)
        assert not stopped
        next_hub.disconnect(latest)
        scheduled[1].callback(scheduled[1].generation)
        assert stopped == [True]
    asyncio.run(exercise())
    print("V6-G5/G6 eight SSE subscribers, overflow cursor snapshot, passive disconnect, virtual 2s owner lease expiry/reconnect, stale generation and one terminal passed")


def test_g5_g6_stop_fences_dispatch_and_seals_atomic_terminal(tmp_path, monkeypatch):
    from engine.discovery import Discovery, Job
    from engine.main import DISCOVERY_FIXTURE
    from engine.registries import batch
    from engine.transport import UpstreamCapped

    async def exercise():
        store = Storage(tmp_path)
        discovery = Discovery(None, store, DISCOVERY_FIXTURE)
        query, place, plan = deterministic_plan(ResearchRequest(query="Alex in Boynton", mode="live", analyst_mode="offline"))
        timings = []
        for _ in range(20):
            plan_id = discovery.prepare(query, place=place, research=plan)["id"]
            dispatched = asyncio.Event()
            row = observation(0, identifier="stop")
            record = row.record.model_copy(update={"name": "Alex Examplefern", "city": "Boynton Beach",
                   "state": "FL", "county": "Palm Beach",
                   "source": row.record.source.model_copy(update={"kind": "official"})})
            async def quick():
                return batch([replace(row, record=record)])
            async def blocked():
                active = discovery.active
                dispatched.set()
                try:
                    await asyncio.Future()
                finally:
                    with pytest.raises(UpstreamCapped):
                        active.charge(1, "dbpr", "https://www2.myfloridalicense.com/robots.txt", True)
            monkeypatch.setattr(discovery, "_research_jobs", lambda _: [
                Job("palm-beach-parcel", quick), Job("dbpr", blocked)])
            published = asyncio.Event()
            def emit(event, data):
                if event == "coverage" and data.provider == "Palm Beach County Property Appraiser":
                    published.set()
            task = asyncio.create_task(discovery.run(plan_id, emit=emit, terminal=lambda epoch: (20, "0" * 64, epoch)))
            await asyncio.wait_for(dispatched.wait(), timeout=1)
            await asyncio.wait_for(published.wait(), timeout=1)
            started = perf_counter()
            assert discovery.stop(plan_id)
            result = await asyncio.wait_for(task, timeout=1)
            timings.append((perf_counter() - started) * 1000)
            assert result.partial == "cancelled" and result.candidates and not result.pivots
            assert store.terminal(plan_id)[2] == 1
            assert Storage(tmp_path).read_discovery(plan_id).partial == "cancelled"
        assert sorted(timings)[18] <= 500 and max(timings) <= 1000
        print(f"V6-G5/G6 20 Stop/send barriers, 0 late sends, one durable terminal each, p95/max ms {sorted(timings)[18]:.2f}/{max(timings):.2f}")

        save = store.save_search
        loop = asyncio.get_running_loop()
        for _ in range(5):
            committing = asyncio.Event()
            release = Event()
            def hold_commit(*args, **kwargs):
                loop.call_soon_threadsafe(committing.set)
                assert release.wait(2)
                return save(*args, **kwargs)
            monkeypatch.setattr(store, "save_search", hold_commit)
            monkeypatch.setattr(discovery, "_research_jobs", lambda _: [Job("palm-beach-parcel", quick)])
            plan_id = discovery.prepare(query, place=place, research=plan)["id"]
            task = asyncio.create_task(discovery.run(plan_id, terminal=lambda epoch: (20, "0" * 64, epoch)))
            try:
                await asyncio.wait_for(committing.wait(), timeout=1)
                assert discovery.active.sealed and store.terminal(plan_id) is None
                assert discovery.stop(plan_id)
                assert discovery.active.epoch == 0
            finally:
                release.set()
            result = await asyncio.wait_for(task, timeout=1)
            assert store.terminal(plan_id) == (20, "0" * 64, 0)
            assert store.read_discovery(plan_id) == result
        print("V6-G5/G6 five Stop/terminal commit barrier races, sealed epoch unchanged, one durable result and exact snapshot each")
    asyncio.run(exercise())


@pytest.mark.parametrize("operation", ["purge", "revoke"])
def test_g5_g6_purge_races_export_and_recovers_orphan_publications(tmp_path, monkeypatch, operation):
    import engine.storage as storage_module
    store = Storage(tmp_path)
    record = observation(0).record
    card = Candidate(id="e" * 32, name=record.name, confidence=20, records=1, factors=[], facts=[
        Fact(section="identity", label="Name as reported", value=record.name, source=record.source,
             record_key=record.key, factors=[], weight=20)
    ])
    run = store.save_search(Search(full_name="Alex Examplefern"), [record], [(card, [record])], [],
                            summary={}, policy=DISCOVERY_POLICY)
    rendering, resume = Event(), Event()
    escape = storage_module.markdown_escape
    def pause(value):
        rendering.set()
        assert resume.wait(2)
        return escape(value)
    monkeypatch.setattr(storage_module, "markdown_escape", pause)
    with ThreadPoolExecutor(max_workers=1) as executor:
        export = executor.submit(store.export, card.id, "md")
        try:
            assert rendering.wait(2)
            if operation == "purge":
                store.purge()
            else:
                with store.connect() as db:
                    db.execute("UPDATE discovery_snapshots SET policy='revoked' WHERE query_id=?", (run.id,))
        finally:
            resume.set()
        assert export.result(2) is None
    directory = tmp_path / "dossiers"
    assert not list(directory.iterdir())
    (directory / ("." + "c" * 32 + ".part")).touch()
    (directory / ("publicscope-" + "c" * 32 + ".md")).touch()
    assert not Storage(tmp_path).full_text("Examplefern")
    assert not list(directory.iterdir())
    print(f"V6-G5/G6 export/{operation} publication barrier, crash orphan cleanup and empty FTS after restart passed")
