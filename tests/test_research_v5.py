import asyncio
import csv
import io
import json
from dataclasses import replace
from datetime import timezone
from hashlib import sha256
from time import monotonic

import httpx
import pytest
from fastapi.testclient import TestClient

from engine.ai_ranker import analyze
from engine.ai_strategist import deterministic_plan, plan_research
from engine.discovery import Discovery, Job
from engine.main import DISCOVERY_FIXTURE, create_app
from engine.models import ResearchRequest
from engine.registries import PALM_BEACH_PARCEL, PALM_BEACH_SITUS, batch, county_parcels, smart_dbpr, smart_dbpr_extracts
from engine.storage import Storage
from engine.transport import RegistryClient


@pytest.mark.parametrize(("command", "city", "kind", "subject"), [
    ("Boynton", "Boynton Beach", "locality", ""),
    ("Alex in Boynton", "Boynton Beach", "person", "Alex"),
    ("Vance Boca", "Boca Raton", "person", "Vance"),
    ("Vance Palm Beach", "Palm Beach", "person", "Vance"),
    ("Look up Alex near Ft. Lauderdale", "Fort Lauderdale", "person", "Alex"),
    ("Lauderdale", "Fort Lauderdale", "locality", ""),
    ("West Palm", "West Palm Beach", "locality", ""),
    ("WPB", "West Palm Beach", "locality", ""),
    ("Delray", "Delray Beach", "locality", ""),
    ("St Pete", "St. Petersburg", "locality", ""),
    ("Jax", "Jacksonville", "locality", ""),
    ("@publicscope-example", "", "handle", "@publicscope-example"),
    ("Miami real estate LLC", "Miami", "keyword", "real estate LLC"),
    ("Examplefern Holdings LLC", "", "keyword", "Examplefern Holdings LLC"),
    ("Examplefern", "", "keyword", "Examplefern"),
    ("Alex in Mystery Township", "", "person", "Alex"),
    ("Alex in Austin, TX", "Austin", "person", "Alex"),
])
def test_casual_queries_have_bounded_vectors(command, city, kind, subject):
    _, place, plan = deterministic_plan(ResearchRequest(query=command))
    assert (place.name, plan.intent, plan.subject) == (city, kind, subject)
    if city == "Boynton Beach":
        assert (place.county, place.fips) == ("Palm Beach", "12099")
        assert set(plan.zip_hints) >= {"33424", "33425", "33426", "33435", "33436", "33437"}
    if command == "Alex in Mystery Township":
        assert plan.location_hint == "Mystery Township" and plan.note


def test_research_plan_timeout_discards_late_model_order(monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "mock-openai-key")
    monkeypatch.delenv("PUBLICSCOPE_OPENAI_MODEL", raising=False)
    original = httpx.AsyncClient
    interrupted = []

    async def late(request):
        assert request.url.host == "api.openai.com"
        choices = json.loads(json.loads(request.content)["messages"][-1]["content"])
        try:
            await asyncio.sleep(6.5)
        except asyncio.CancelledError:
            interrupted.append(True)
            raise
        return httpx.Response(200, json={"model": "gpt-6.1-terra", "choices": [
            {"finish_reason": "stop", "message": {"content": json.dumps({"order": list(reversed(range(len(choices))))})}}
        ]})

    monkeypatch.setattr(httpx, "AsyncClient", lambda **options:
                        original(**{**options, "transport": httpx.MockTransport(late)}))
    request = ResearchRequest(query="Alex in Boynton", analyst_mode="auto")
    _, _, fallback = deterministic_plan(request)
    start = monotonic()
    _, _, result = asyncio.run(plan_research(request))
    elapsed = monotonic() - start
    assert 5.8 <= elapsed < 6.5 and interrupted == [True]
    assert result == fallback and not result.model_id
    print(f"V6-G1 mocked model timeout after {elapsed:.3f}s, cancelled late response, 0 late ordinals applied, deterministic offline plan")


def test_research_rejects_extra_hop_and_model_pivot_overflow(tmp_path, monkeypatch):
    from engine import ai_strategist

    monkeypatch.setenv("OPENAI_API_KEY", "mock-openai-key")
    attempts = []
    async def propose_three(_provider, task, _instruction, _signals, _properties):
        if task == "publicscope_follow_up":
            attempts.append(task)
        return {"order": [2, 1, 0]}
    monkeypatch.setattr(ai_strategist, "model_json", propose_three)
    query, place, plan = deterministic_plan(ResearchRequest(query="Alex in Boynton", analyst_mode="auto"))
    store = Storage(tmp_path)
    discovery = Discovery(None, store, DISCOVERY_FIXTURE)
    run = asyncio.run(discovery.run(discovery.prepare(query, place=place, research=plan)["id"]))
    assert attempts and run.pivots
    assert max(pivot.hop for pivot in run.pivots) <= 3
    assert all(sum(pivot.hop == hop for pivot in run.pivots) <= 2 for hop in (2, 3))

    token = "k" * 64
    with TestClient(create_app(tmp_path, token, worker_host="testserver"),
                    headers={"X-PublicScope-Internal": token}) as browser:
        response = browser.post("/research-plan", json={"query": "Alex in Boynton", "mode": "live", "hops": 4})
        assert response.status_code == 422
        assert browser.post("/active-discovery", json={}).json() == {"run_id": None}
    print("V6-G1 fixture fourth hop rejected with 422 before dispatch, 3-pivot model answer discarded, max 2 pivots in each of H2/H3")


def csv_receipt():
    row = [""] * 21
    for index, value in {0: "2501", 2: "Alex Rowan Fenford", 5: "19 Example Fern Way", 8: "BOYNTON BEACH",
                         9: "FL", 10: "33426", 13: "A", 16: "2021-04-09", 17: "2030-01-01",
                         20: "SYNTH-RE-004"}.items():
        row[index] = value
    data = io.StringIO()
    csv.writer(data).writerow(row)
    return data.getvalue()


def test_papa_and_dbpr_replay_follow_live_provider_boundary(monkeypatch):
    requests = []
    query, place, _ = deterministic_plan(ResearchRequest(query="Alex in Boynton 33426", mode="live"))
    def provider(request):
        requests.append(request)
        assert not request.headers.get("Cookie")
        if request.url.path == "/robots.txt":
            return httpx.Response(200, text="User-agent: *\nAllow: /",
                                  headers={"Set-Cookie": "example=1"})
        if str(request.url).startswith(PALM_BEACH_PARCEL + "/query"):
            where = request.url.params["where"]
            assert "UPPER(MUNICIPALITY)='BOYNTON BEACH'" in where and "UPPER(OWNER_NAME1) LIKE '%ALEX%'" in where
            assert "CONFID_FLG" in where and request.url.params["returnGeometry"] == "true"
            assert request.url.params["outSR"] == "4326"
            return httpx.Response(200, json={"features": [{"attributes": {
                "OBJECTID": oid, "PARID": f"P-{oid}", "OWNER_NAME1": "FENFORD, ALEX ROWAN",
                "SITE_ADDR_STR": "19 Example Fern Way", "MUNICIPALITY": "BOYNTON BEACH",
                "CITYNAME": "DELRAY BEACH", "ZIP1": "33444", "CONFID_FLG": flag,
            }} for oid, flag in [(17, "N"), (18, "Y")]]})
        if str(request.url).startswith(PALM_BEACH_SITUS + "/query"):
            assert "ZIP_CODE='33426'" in request.url.params["where"]
            return httpx.Response(200, json={"features": [{"attributes": {
                "OBJECTID": 961, "PARID": "P-17", "ZIP_CODE": "33426", "ZIP_CITY": "BOYNTON BEACH",
            }}]})
        assert request.url.path.endswith("/" + smart_dbpr_extracts(query, place)[0][0])
        return httpx.Response(200, text=csv_receipt())

    async def exercise():
        client = RegistryClient(transport=httpx.MockTransport(provider))
        try:
            parcels, licenses = await asyncio.gather(county_parcels(client, query, place),
                smart_dbpr(client, query, place, *smart_dbpr_extracts(query, place)[0]))
        finally:
            await client.close()
        parcel, = parcels.observations
        licensee, = licenses.observations
        assert parcel.record.source.url == PALM_BEACH_PARCEL + "/17?f=json"
        assert parcel.record.source.record_id == "17" and parcel.record.zip_code == "33426"
        assert parcel.record.field_sources["Reported ZIP"].url == PALM_BEACH_SITUS + "/961?f=json"
        assert licensee.role == "owner mailing" and licensee.record.source.record_id == "SYNTH-RE-004"
        assert all(row.record.source.retrieved_at.tzinfo == timezone.utc and row.record.source.response_sha256
                   for row in (parcel, licensee))
    asyncio.run(exercise())
    assert len(requests) == 5


@pytest.mark.parametrize("api_key", ["", "mock-openai-key"])
def test_automatic_strategist_never_calls_ollama_and_openai_schema_is_private(monkeypatch, tmp_path, api_key):
    monkeypatch.delenv("PUBLICSCOPE_OPENAI_MODEL", raising=False)
    monkeypatch.setenv("OPENAI_API_KEY", api_key)
    monkeypatch.setenv("OPENROUTER_API_KEY", "a-council-only-placeholder")
    monkeypatch.setenv("PUBLICSCOPE_OPENAI_INPUT_USD_MTOK", "1")
    monkeypatch.setenv("PUBLICSCOPE_OPENAI_OUTPUT_USD_MTOK", "5")
    monkeypatch.setenv("PUBLICSCOPE_RUNTIME", str(tmp_path))
    (tmp_path / "openai-tokenizer.tiktoken").write_bytes(b"synthetic test pin")
    monkeypatch.setenv("PUBLICSCOPE_OPENAI_TOKENIZER_SHA256", sha256(b"synthetic test pin").hexdigest())
    original = httpx.AsyncClient
    schemas = []
    def respond(request):
        assert api_key and str(request.url) == "https://api.openai.com/v1/chat/completions"
        assert request.headers["Authorization"] == "Bearer " + api_key
        body = json.loads(request.content)
        assert body["model"] == "gpt-6.1-terra"
        assert body["store"] is False and body["max_completion_tokens"] == 1024 and "tools" not in body
        envelope = body["response_format"]
        assert envelope["type"] == "json_schema"
        schema = envelope["json_schema"]
        assert schema["strict"] is True and schema["schema"]["additionalProperties"] is False
        assert set(schema["schema"]["required"]) == set(schema["schema"]["properties"])
        schemas.append(schema["name"])
        categories = json.loads(body["messages"][-1]["content"])
        limit = 2 if schema["name"] == "publicscope_follow_up" else 6 if schema["name"] == "publicscope_briefing" else len(categories)
        selected = {"order": list(range(min(limit, len(categories))))}
        if schema["name"] == "publicscope_evidence_ranking":
            selected["evidence"] = [0] * len(categories)
        serialized = json.dumps(categories)
        assert not any(value in serialized for value in ("Boynton", "Alex", "Fenford", "12099", "SYNTH", "https://", "Example Fern"))
        return httpx.Response(200, json={"model": body["model"], "choices": [
            {"finish_reason": "stop", "message": {"content": json.dumps(selected)}}]})

    def client(**options):
        assert not options["follow_redirects"] and not options["trust_env"]
        return original(**{**options, "transport": httpx.MockTransport(respond)})

    monkeypatch.setattr(httpx, "AsyncClient", client)
    store = Storage(tmp_path)
    discovery = Discovery(None, store, DISCOVERY_FIXTURE)
    progress = []
    async def exercise():
        query, place, plan = await plan_research(ResearchRequest(query="Alex in Boynton", analyst_mode="offline"))
        assert plan.strategist == "offline"
        query = query.model_copy(update={"analyst_mode": "openai" if api_key else "offline",
                                         "allow_remote_analyst": bool(api_key)})
        return await discovery.run(discovery.prepare(query, place=place, research=plan)["id"], analyze=analyze,
                                   emit=lambda event, data: progress.append(data["stage"]) if event == "progress" else None)
    result = asyncio.run(exercise())
    assert result.analyst.used == "offline"
    assert result.briefing.strategist == ("openai" if api_key else "offline")
    assert bool(schemas) == bool(api_key)
    if api_key:
        assert schemas == ["publicscope_steering"]
        assert result.steering.strategist == "openai"
        assert 2 <= len(result.steering.questions) <= 4
    assert {item.hop for item in result.pivots} == {2, 3}
    assert sum(pivot.hop == 2 for pivot in result.pivots) == 2
    assert {"Seed", "Corroborate", "Expand", "Build executive briefing"} <= set(progress)
    assert all(card.status != "corroborated" for card in result.candidates)
    known = {fact.record_key for card in result.candidates for fact in card.facts}
    assert result.briefing.lines and result.briefing.follow_ups
    assert all(fact.record_key in known and fact.source.record_id and fact.source.url.startswith("https://")
               and fact.source.retrieved_at.tzinfo == timezone.utc
               for line in result.briefing.lines for fact in line.evidence)
    snapshot = store.read_discovery(result.id)
    assert snapshot.briefing == result.briefing
    with store.connect() as db:
        saved, = db.execute("SELECT summary FROM discovery_snapshots WHERE query_id=?", (result.id,)).fetchone()
        assert json.loads(saved)["briefing"] == result.briefing.model_dump(mode="json")
        assert all(len(line.evidence) == 1 for line in result.briefing.lines)
        db.execute("DELETE FROM entity_attributes WHERE record_key = ?", ("BB-PAPA-001",))
    snapshot = store.read_discovery(result.id)
    assert all(fact.record_key != "BB-PAPA-001" for entry in snapshot.briefing.lines for fact in entry.evidence)
    with store.connect() as db:
        assert db.execute("SELECT summary FROM discovery_snapshots WHERE query_id=?", (result.id,)).fetchone() == (saved,)
    digest = sha256(saved.encode("utf-8")).hexdigest()
    if api_key:
        assert result.briefing.model_id == "gpt-6.1-terra"
        print("V12.3 mocked opt-in gpt-6.1-terra: one anonymous steering and briefing call; model ID verified")
    else:
        print("V6-G1 key unset: offline strategist, 0 model calls ($0), no automatic Ollama")
    print("V6-G4 SQLite stores canonical atomic briefing lines; withdrawn source fields drop from reloaded claims")
    print(f"V6-G4 stored briefing snapshot unchanged by withdrawal, SHA-256 {digest}; policy-filtered reads omit withdrawn citations")


@pytest.mark.parametrize("response", ["valid", "invalid", "rate-limited"])
def test_openai_model_override_and_safe_plan_fallback(monkeypatch, response):
    monkeypatch.setenv("OPENAI_API_KEY", "mock-only")
    monkeypatch.setenv("PUBLICSCOPE_OPENAI_MODEL", "gpt-6.1-terra-test-model")
    original = httpx.AsyncClient
    def provider(request):
        assert request.url.host == "api.openai.com"
        data = json.loads(request.content)
        assert data["model"] == "gpt-6.1-terra-test-model"
        if response == "rate-limited":
            return httpx.Response(429)
        angles = json.loads(data["messages"][-1]["content"])
        indices = list(reversed(range(len(angles)))) if response == "valid" else [9, 9]
        return httpx.Response(200, json={"model": data["model"], "choices": [
            {"message": {"content": json.dumps({"order": indices})}}]})

    monkeypatch.setattr(httpx, "AsyncClient", lambda **options:
        original(**{**options, "transport": httpx.MockTransport(provider)}))
    request = ResearchRequest(query="Alex in Boynton", analyst_mode="auto")
    baseline = deterministic_plan(request)[2]
    _, place, plan = asyncio.run(plan_research(request))
    assert place.fips == "12099"
    assert plan.strategist == ("openai" if response == "valid" else "offline")
    assert plan.angles == (baseline.angles[::-1] if response == "valid" else baseline.angles)


def test_live_stop_keeps_completed_receipts_and_prevents_new_pivots(monkeypatch, tmp_path):
    async def exercise():
        discovery = Discovery(None, Storage(tmp_path), DISCOVERY_FIXTURE)
        query, place, plan = deterministic_plan(ResearchRequest(query="Alex in Boynton", mode="live", analyst_mode="offline"))
        case = discovery.research_cases[0]
        row = discovery.replay.observation(case["seed"][0], 1)
        record = row.record.model_copy(update={"source": row.record.source.model_copy(
            update={"kind": "official", "url": PALM_BEACH_PARCEL + "/17?f=json"})})
        completed = asyncio.Event()
        async def quick():
            return batch([replace(row, record=record)])
        async def stalled():
            await asyncio.Future()
        monkeypatch.setattr(discovery, "_research_jobs", lambda _: [
            Job("palm-beach-parcel", quick), Job("dbpr", stalled)])
        def emit(event, data):
            if event == "coverage" and data.provider == "Palm Beach County Property Appraiser":
                completed.set()
        run_id = discovery.prepare(query, place=place, research=plan)["id"]
        task = asyncio.create_task(discovery.run(run_id, emit=emit))
        await asyncio.wait_for(completed.wait(), 2)
        assert not task.done() and discovery.stop(run_id)
        result = await asyncio.wait_for(task, 2)
        assert result.partial == "cancelled" and not result.pivots
        assert len(result.candidates) == 1
        assert any(item.status == "skipped" and item.provider == "Florida DBPR" for item in result.coverage)
    asyncio.run(exercise())


def test_worker_command_route_can_plan_city_without_any_person(tmp_path, monkeypatch):
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    token = "p" * 32
    with TestClient(create_app(tmp_path, token), base_url="http://127.0.0.1:4320") as browser:
        headers = {"X-PublicScope-Internal": token}
        assert browser.post("/research-plan", json={"query": "Boynton"}).status_code == 403
        assert not browser.post("/discovery-options", json={}, headers=headers).json()["openai_configured"]
        plan = browser.post("/research-plan", json={"query": "Boynton"}, headers=headers).json()
        assert (plan["city"], plan["county"], plan["county_fips"]) == ("Boynton Beach", "Palm Beach", "12099")
        stream = browser.post("/search-stream", json={"run_id": plan["id"], "owner_token": plan["owner_token"]}, headers=headers).text
        result = json.loads(stream.split("event: result\ndata: ", 1)[1])
        assert result["candidates"] and result["research"]["strategist"] == "offline"
