import asyncio
import json
from datetime import datetime, timezone
from hashlib import sha256
from random import Random

import httpx
import pytest
from fastapi.testclient import TestClient

from engine.ai_strategist import deterministic_plan
from engine.discovery import Discovery, Job
from engine.main import DISCOVERY_FIXTURE, create_app
from engine.models import EvidenceField, Observation, Record, ResearchRequest, Source
from engine.registries import batch, florida_county_directory
from engine.resolve import sparse_cards
from engine.social import public_profile
from engine.storage import Storage
from engine.transport import RegistryClient, UpstreamError, UpstreamRateLimited

TOKEN = "v" * 64
AUTH = {"X-PublicScope-Internal": TOKEN}
PROFILES = [
    ("www.instagram.com", "/Example", "Instagram"),
    ("www.tiktok.com", "/@Example", "TikTok"),
    ("x.com", "/Example", "X"),
    ("www.facebook.com", "/Example", "Facebook"),
    ("www.linkedin.com", "/in/Example", "LinkedIn"),
    ("www.youtube.com", "/@Example", "YouTube"),
    ("www.reddit.com", "/user/Example", "Reddit"),
]


@pytest.mark.parametrize(("host", "path", "platform"), PROFILES)
def test_v7_profile_grammar_is_local_and_preserves_case(host, path, platform):
    base = "https://" + host
    assert public_profile(base + path + "?tracking=1#bio") == (base + path, platform, "Example")
    for url in (base + path + "/video", base + path.replace("Example", "LoGiN"), base + path + "%2fabc",
                base + path.replace("Example", "%2E%2E"), "https://" + host + ":443" + path,
                "https://agent@" + host + path, "https://xn--example-9za.com" + path, "https://bit.ly" + path):
        with pytest.raises(ValueError):
            public_profile(url)


def test_v7_pin_snapshot_exports_revocation_and_expiry(tmp_path, monkeypatch):
    async def forbidden(*_args, **_kwargs):
        pytest.fail("Profile pinning must never call a publisher")

    monkeypatch.setattr(RegistryClient, "get", forbidden)
    with TestClient(create_app(tmp_path, TOKEN, worker_host="testserver"), headers=AUTH) as browser:
        query = browser.post("/research-plan", json={"query": "Alex in Boynton"}).json()
        stream = browser.post("/search-stream", json={"run_id": query["id"], "owner_token": query["owner_token"]})
        run = json.loads(stream.text.split("event: result\ndata: ", 1)[1])
        entity = {"entity_id": run["candidates"][0]["id"]}
        route = "/pin-social"
        host = "https://www.facebook.com/"
        bad = {"url": host + "profile.php?id=1", "public_profile_observed": True}
        assert browser.post(route, json={**entity, **bad}).status_code == 422
        good = {"url": host + "Example", "public_profile_observed": True}
        assert browser.post(route, json={**entity, "url": good["url"]}).status_code == 422
        assert browser.post(route, json={**entity, **good, "value": "raw biography"}).status_code == 422
        assert browser.post(route, json={**entity, **good}, headers={"Origin": "https://outside.invalid"}).status_code == 403
        observation, = browser.post(route, json={**entity, **good}).json()
        assert observation["source"] == "operator" and observation["field"] == "public_profile_url"
        assert datetime.fromisoformat(observation["observed_at"]).tzinfo == timezone.utc
        md = browser.post("/dossier", json={**entity, "format": "md"}).text
        assert all(observation[key] in md for key in ("url", "observation_id", "observed_at", "policy"))
        dossier = browser.post("/dossier", json={**entity, "format": "json"}).json()
        assert dossier["social_observations"] == [observation]
        assert dossier["candidate"]["component_id"] == run["candidates"][0]["component_id"]
        assert len(list((tmp_path / "dossiers").glob("publicscope-*"))) == 2
        assert browser.post(route, json={**entity, "operation": "revoke",
                                         "observation_id": observation["observation_id"]}).json() == []
        assert list((tmp_path / "dossiers").glob("publicscope-*")) == []
        revised, = browser.post(route, json={**entity, **good}).json()
        assert revised["observation_id"] != observation["observation_id"]
        browser.post("/dossier", json={**entity, "format": "json"})
        with Storage(tmp_path).connect() as db:
            assert db.execute("SELECT action FROM social_observations ORDER BY rowid").fetchall() == [
                ("pin",), ("revoke",), ("pin",)]
            db.execute("UPDATE social_observations SET observed_at=0 WHERE id=?", (revised["observation_id"],))
        assert browser.post(route, json={**entity, "operation": "list"}).json() == []
        assert list((tmp_path / "dossiers").glob("publicscope-*")) == []
    print("V7-G2 operator URL/UTC/ID policy parity in both formats, zero social fetches, immutable revision, expiry and revocation passed")


def test_v7_developer_jobs_are_filtered_before_execution_and_previews(tmp_path):
    directory = florida_county_directory()
    assert len(directory) == len({entry["fips"] for entry in directory}) == 67
    discovery = Discovery(None, Storage(tmp_path), DISCOVERY_FIXTURE)

    async def run():
        async def forbidden():
            pytest.fail("Everyday plan ran a developer connector")

        def plan(**updates):
            request = ResearchRequest(query="Alex in Boynton", mode="live", **updates)
            parsed, place, research = deterministic_plan(request)
            preview = discovery.prepare(parsed, place=place, research=research)
            return preview, discovery.plans[preview["id"]]

        preview, prepared = plan()
        names = {recipient["provider"] for recipient in preview["recipients"]}
        assert not names.intersection({"GitHub public profiles", "ORCID", "DEV Community"})
        assert not preview["developer_choices"]
        assert await discovery._phase(prepared, 1, [Job(provider, forbidden) for provider in ("github", "orcid", "dev")]) == []
        for provider, handle in (("github", "synthetic"), ("dev", "synthetic"), ("orcid", "0000-0000-0000-0000")):
            _, selected = plan(handle=handle, handle_provider=provider)
            assert [job.provider for job in discovery._research_jobs(selected)] == [provider]
        query, place, research = deterministic_plan(ResearchRequest(query="Alex in Unknown Township"))
        assert not place.fips and research.live_blocked
        unknown = discovery.prepare(query, place=place, research=research)
        assert not any("parcel" in job.provider for job in discovery._smart_jobs(discovery.plans[unknown["id"]]))
    asyncio.run(run())
    print("V7-G1/G3 zero default developer previews/dispatch, three independent typed opt-ins, unknown county blocked, 67 directory entries")


@pytest.mark.parametrize("invalid", ["Alex\u0001", "Alex\u200b", "a" * 281, "ﬃ" * 100])
def test_v7_query_refuses_controls_and_post_normalization_overflow(invalid):
    with pytest.raises(ValueError):
        ResearchRequest(query=invalid)


def test_v7_worker_caps_and_literal_boundary(tmp_path):
    token = "v" * 64
    with TestClient(create_app(tmp_path, token)) as browser:
        headers = {**AUTH, "Host": "127.0.0.1:4320", "Content-Type": "application/json"}
        draft = b'{"query":"Boynton"}'
        padded = draft.ljust(4096)
        assert browser.post("/research-plan", content=padded, headers=headers).status_code == 200
        for body, status in ((padded + b" ", 413), (b" " * 100000, 413), (b'{"query":"\xff"}', 422)):
            assert browser.post("/research-plan", content=body, headers=headers).status_code == status
        assert browser.post("/research-plan", json={"query": "Boynton", "mode": "live"},
                            headers=headers).status_code == 422
        for forged in ({"Host": "localhost:4320"}, {"Host": "[::1]:4320"}, {"Host": "127.0.0.1.example:4320"},
                       {"X-PublicScope-Internal": "wrong"}, {"Origin": "http://127.0.0.1:4319"},
                       {"Forwarded": "host=outside.invalid"}, {"X-Forwarded-Host": "outside.invalid"}):
            assert browser.post("/research-plan", content=draft, headers={**headers, **forged}).status_code == 403
        assert browser.options("/search-stream", headers=headers).status_code == 403
        for stream, forged in (("/search-stream?owner_token=ignored", {}),
                               ("/search-stream", {"X-PublicScope-Owner-Token": "ignored"})):
            assert browser.post(stream, content=b"{}", headers={**headers, **forged}).status_code == 403
        assert browser.post("/active-discovery", json={}, headers=headers).json() == {"run_id": None}
    print("V7-G5/G6 literal authority, worker Origin/forwarding/preflight, adult attestation and 4096/4097-byte limits passed")


@pytest.mark.parametrize("mode", ["offline", "live"])
def test_v7_restricted_evidence_is_missing_from_storage_index_and_exports(tmp_path, monkeypatch, mode):
    store = Storage(tmp_path)
    discovery = Discovery(None, store, DISCOVERY_FIXTURE)
    query, place, plan = deterministic_plan(ResearchRequest(query="Alex in Boynton", analyst_mode="offline", mode=mode))
    kind = "synthetic fixture" if mode == "offline" else "official"
    source = Source(provider="Palm Beach County Property Appraiser", record_id="SYNTH-1",
                    url="https://fixture.invalid/property/1", retrieved_at=discovery.replay.instant, kind=kind)
    street = "14 Confidentiality Road"
    ordinary = Record(key="kept", source=source, name="Alex Stonefern", city=place.name, county=place.county,
                      state="FL", address=street, address_kind="parcel", fields=(
                          EvidenceField(section="properties", label="Parcel ID", value="SYNTH-1"),
                          EvidenceField(section="properties", label="Parcel situs", value=street),
                          EvidenceField(section="identity", label="Other information", value=street),
                      ))
    rows = [ordinary]
    for key, changes in (
        ("withheld", {"address": "Protected person"}),
        ("minor", {"birth_year": 2017}),
        ("sealed", {"fields": (EvidenceField(section="identity", label="Status", value="sealed"),)}),
    ):
        rows.append(ordinary.model_copy(update={"key": key, "name": f"Alex {key}fern", **changes}))

    async def feed():
        return batch([Observation(row, "parcel situs", 1, row.key) for row in rows])

    monkeypatch.setattr(discovery, "_research_jobs", lambda _run: [Job("palm-beach-parcel", feed)])
    monkeypatch.setattr(discovery.replay, "jobs", lambda _run, _case, hop, _: [Job("palm-beach-parcel", feed)] if hop == 1 else [])
    plan_id = discovery.prepare(query, place=place, research=plan)["id"]
    outcome = asyncio.run(discovery.run(plan_id))
    candidate, = outcome.candidates
    assert candidate.name == ordinary.name
    with store.connect() as db:
        saved, = db.execute("SELECT payload FROM raw_records WHERE query_id=?", (plan_id,)).fetchall()
    assert street not in saved[0]
    assert store.full_text("Stonefern") and not store.full_text("Confidentiality")
    for format in ("md", "json"):
        _, content = store.export(candidate.id, format)
        assert street not in content and "sealedfern" not in content
        assert ("SYNTH-1" if format == "json" else r"SYNTH\-1") in content
    print(f"V7-G3 {mode} protected, sealed and minor rows refused; street stripped before SQLite, FTS and both exports")


def test_v7_everyday_ranked_truth_by_cohort(tmp_path):
    store = Storage(tmp_path)
    discovery = Discovery(None, store, DISCOVERY_FIXTURE)
    query, place, research = deterministic_plan(ResearchRequest(query="Bob in Boca Raton", analyst_mode="offline"))
    preview = discovery.prepare(query, place=place, research=research)
    run = discovery.plans[preview["id"]]
    cohorts = ("Trade license", "Personal services", "Professional license", "Retired property owner")
    corpus = []
    for cohort in cohorts:
        for index in range(10):
            family = "parcel" if cohort.startswith("Retired") else "dbpr"
            prefix = f"v7-{len(corpus):02}"
            truth = {"id": prefix + "-truth", "publisher": family, "name": "Bob Stonefern",
                     "city": "Boca Raton", "county": "Palm Beach", "zip": "33432", "public_id": cohort}
            seed = [truth, {**truth, "id": prefix + "-confirmation", "references": [truth["id"]]}]
            seed.extend({"id": f"{prefix}-decoy-{n}", "publisher": family, "name": "Robert Covefern",
                         "city": "Boca Raton", "county": "Palm Beach", "public_id": f"OTHER-{index}-{n}"}
                        for n in range(6))
            corpus.append(seed)
    digest = sha256(json.dumps(corpus, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
    assert digest == "11688477719fa35ac4a1502f2674714e0d4afd38bc5c42873d4e4e20233bcf9c"
    for seed in (71, 99, 103, 222, None):
        scored = []
        for expected in corpus:
            rows = [discovery.replay.observation(row, 1) for row in expected]
            if seed is None:
                rows.reverse()
            else:
                Random(seed).shuffle(rows)
            admitted, _, blocked = discovery._select(run, rows)
            cards = sparse_cards(query, place, admitted, {}, blocked)
            truth_keys = {expected[0]["id"], expected[1]["id"]}
            for card, records in cards:
                if card.records > 1:
                    assert {record.key for record in records} == truth_keys
            scored.append(any(card.name == "Bob Stonefern" and {row.key for row in records} == truth_keys
                              for card, records in cards[:5]))
        assert all(sum(scored[i:i + 10]) >= 9 for i in range(0, 40, 10))
    print(f"V7-G6 40 positive everyday fixtures across four named cohorts, each >=9/10 top-five, "
          f"zero merges, four permutations plus reversal, SHA-256 {digest}")


def test_v7_fault_states_distinguish_500_and_zero_retry_after(tmp_path):
    async def exercise():
        now = 1_800_000_000.0
        calls = []
        async def sleep(seconds):
            nonlocal now
            now += seconds
        def reply(request):
            calls.append(request.url.path)
            if request.url.path == "/robots.txt":
                return httpx.Response(200, text="User-agent: *\nAllow: /")
            if request.url.path == "/users/limited":
                return httpx.Response(429, headers={"Retry-After": "0"})
            return httpx.Response(500) if calls.count("/users/example") <= 3 else httpx.Response(200, json={})
        store = Storage(tmp_path)
        broker = RegistryClient(transport=httpx.MockTransport(reply), quota=store, wall=lambda: now,
                                steady=lambda: now, sleep=sleep)
        try:
            target = "https://api.github.com/users/example"
            for _ in range(3):
                with pytest.raises(UpstreamError, match="HTTP 500"):
                    await broker.get(target)
            with pytest.raises(UpstreamError, match="circuit breaker"):
                await broker.get(target)
            assert calls.count("/users/example") == 3
            now += 60
            assert (await broker.get(target)).status == 200
            limited = "https://api.github.com/users/limited"
            with pytest.raises(UpstreamRateLimited):
                await broker.get(limited)
            now += 59
            with pytest.raises(UpstreamRateLimited):
                await broker.get(limited)
            assert calls.count("/users/limited") == 1
        finally:
            await broker.close()
    asyncio.run(exercise())
    print("V7-G3/G6 three non-retried HTTP 500s, 60s durable breaker probe and 429 Retry-After: 0 floor passed")
