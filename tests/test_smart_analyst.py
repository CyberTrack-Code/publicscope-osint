import asyncio
import json

import httpx
import pytest
from fastapi.testclient import TestClient

from engine.ai_ranker import analyze, provider_choice
from engine.discovery import Discovery, Job
from engine.geography import DOR_COUNTIES, locality
from engine.main import DISCOVERY_FIXTURE, FIXTURE, create_app
from engine.models import SmartSearch
from engine.registries import DiscoveryBatch, Registries, smart_dbpr, smart_fec, smart_parcels
from engine.storage import Storage
from engine.transport import RegistryClient


def sse(response):
    assert response.headers["content-type"].startswith("text/event-stream")
    return [(header.removeprefix("event: "), json.loads(data.removeprefix("data: ")))
            for header, data in (frame.splitlines() for frame in response.text.strip().split("\n\n"))]


def test_frozen_smart_cases_and_duplicate_lineage_round_trip(tmp_path):
    store = Storage(tmp_path)
    engine = Discovery(None, store, DISCOVERY_FIXTURE)

    async def run():
        for case in engine.smart_cases:
            query = SmartSearch.model_validate(case["query"])
            result = await engine.run(engine.prepare(query)["id"], fixture_case=case, analyze=analyze)
            assert {fact.record_key for card in result.candidates for fact in card.facts} == set(case["expected_keys"])
            assert all(card.records == 1 for card in result.candidates)
            shared = [edge for card in result.candidates for edge in card.graph if edge.label == "Shared reported practice address"]
            assert len(shared) == case.get("expected_shared_practice", 0)
            assert all(len(edge.evidence) == 2 for edge in shared)
            if "expected_duplicates" not in case:
                continue
            card, = result.candidates
            duplicates = card.facts[0].provenance.duplicates
            assert [peer.record_key for peer in duplicates] == case["expected_duplicates"]
            assert store.read_discovery(result.id) == result
            with store.connect() as db:
                assert db.execute("SELECT COUNT(*) FROM raw_records WHERE query_id=?", (result.id,)).fetchone() == (2,)
            _, contents = store.export(card.id, "json")
            assert json.loads(contents)["candidate"]["facts"][0]["provenance"]["duplicates"][0]["record_key"] == "copy-b"
            _, markdown = store.export(card.id, "md")
            assert r"Duplicate observation copy\-b" in markdown and duplicates[0].source.url in markdown
    asyncio.run(run())
    print("PS3 duplicate lineage: exact URL/UTC in raw SQLite, snapshot, JSON and Markdown; shared practice has both citations")


@pytest.mark.parametrize("terms", [
    {"first_name": "Ｂｏｂ", "locality": "Boca Raton, FL"},
    {"last_name": "Valefinch", "county": "12099"},
    {"full_name": "Robert Miles Valefinch", "zip_code": "33432"},
    {"handle": "@publicscope-example"},
    {"keyword": "PB-EX-2308"},
])
def test_smart_stream_receipts_and_grounded_offline_analyst(tmp_path, terms):
    token = "a" * 48
    with TestClient(create_app(tmp_path, token, worker_host="testserver")) as browser:
        auth = {"X-PublicScope-Internal": token}
        denied = browser.post("/search-stream", json={"run_id": "a" * 32})
        assert denied.status_code == 403
        assert browser.post("/smart-plan", headers=auth, json={**terms, "analyst_mode": "openrouter"}).status_code == 422
        prepared = browser.post("/smart-plan", headers=auth, json=terms)
        assert prepared.status_code == 200, prepared.text
        run_id = prepared.json()["id"]
        events = sse(browser.post("/search-stream", headers=auth, json={"run_id": run_id}))
        assert any(name == "coverage" for name, _ in events[:-1])
        assert events[-1][0] == "result"
        result = events[-1][1]
        assert result["candidates"], terms
        assert result["analyst"] == {"requested": "offline", "used": "offline", "fallback": False}
        assert [card["ai_rank"] for card in result["candidates"]] == list(range(1, len(result["candidates"]) + 1))
        for card in result["candidates"]:
            facts = {(fact["record_key"], fact["label"], fact["source"]["url"]) for fact in card["facts"]}
            assert card["ai_rationale"].endswith(".")
            for citation in (*card["ai_citations"], *(pivot["citation"] for pivot in card["next_best_pivots"])):
                assert (citation["record_key"], citation["label"], citation["source"]["url"]) in facts
            for reference in card["ai_citations"]:
                assert f"[{reference['record_key']}]" in card["ai_rationale"]
            assert len(card["next_best_pivots"]) <= 2
    print(f"PS1/PS2/PS4 offline smart {next(iter(terms))}: pre-result SSE, authenticated POST, ranked grounded citations")


def test_stream_progress_is_emitted_while_peer_is_waiting(tmp_path, monkeypatch):
    discovery = Discovery(None, Storage(tmp_path), DISCOVERY_FIXTURE)
    query = SmartSearch(first_name="Bob", city="Boca Raton", mode="live")

    async def run():
        slow = asyncio.Event()
        fast = asyncio.Event()
        async def blocked():
            slow.set()
            await asyncio.Future()
        async def hits():
            await slow.wait()
            return DiscoveryBatch(status="empty", detail="Fast provider")
        monkeypatch.setattr(discovery, "_smart_jobs", lambda run: [Job("dbpr", blocked), Job("parcel", hits)])
        def emit(name, data):
            if name == "coverage" and data.provider == "Florida DOR · County parcel roll":
                fast.set()
        run_id = discovery.prepare(query)["id"]
        task = asyncio.create_task(discovery.run(run_id, emit=emit))
        await asyncio.wait_for(fast.wait(), 2)
        assert not task.done()
        assert discovery.stop(run_id)
        assert (await asyncio.wait_for(task, 2)).partial == "cancelled"
    asyncio.run(run())
    print("PS2 streaming receipt delivered while second provider pending; Stop committed partial snapshot")


def test_models_are_bounded_and_cannot_invent_or_override(tmp_path):
    store = Storage(tmp_path)
    classic = Registries(None, store, FIXTURE).fixture
    discovery = Discovery(None, store, DISCOVERY_FIXTURE, classic=classic)
    query = SmartSearch(first_name="Bob", city="Boca Raton", analyst_mode="openrouter", allow_remote_analyst=True)
    saw = []

    async def invented(mode, options, compact):
        assert mode == "openrouter"
        assert set(compact[0]) == {"candidate", "corroborated", "options"}
        encoded = json.dumps(compact)
        assert all(term not in encoded for term in ("Robert", "Boca Raton", "https://", "Filing-A10"))
        saw.append(encoded)
        return list(reversed(range(len(options)))), [999] * len(options)

    async def exercise():
        baseline = await discovery.run(discovery.prepare(query.model_copy(update={"analyst_mode": "offline"}))["id"],
                                      analyze=analyze)
        async def with_model(*args, **kwargs):
            return await analyze(*args, **kwargs, choose=invented)
        fallback = await discovery.run(discovery.prepare(query)["id"], analyze=with_model)
        assert fallback.analyst.fallback and fallback.analyst.used == "offline" and len(saw) == 1
        def canonical(result):
            return [(card.name, card.confidence, card.status, card.ai_rank, card.ai_rationale, card.ai_citations,
                     card.next_best_pivots) for card in result.candidates]
        assert canonical(fallback) == canonical(baseline)
        async def valid(mode, options, compact):
            return list(reversed(range(len(options)))), [len(item) - 1 for item in options]
        async def with_valid_model(*args, **kwargs):
            return await analyze(*args, **kwargs, choose=valid)
        accepted = await discovery.run(discovery.prepare(query.model_copy(update={"analyst_mode": "ollama"}))["id"],
                                       analyze=with_valid_model)
        assert accepted.analyst.used == "ollama"
        assert sorted((c.name, c.confidence, c.status) for c in fallback.candidates) == sorted(
            (c.name, c.confidence, c.status) for c in accepted.candidates)
    asyncio.run(exercise())
    print("PS1/PS4 model inputs are anonymous ordinals/categories; invented IDs fall back; accepted output preserves vetoes and scores")


def test_model_http_routes_and_zero_price_opt_in(monkeypatch):
    calls = []
    original = httpx.AsyncClient

    def provider(request):
        calls.append(request)
        message = {"content": '{"order":[0],"evidence":[0]}'}
        if request.url.host == "127.0.0.1":
            return httpx.Response(200, json={"message": message})
        return httpx.Response(200, json={"choices": [{"message": message}]})

    def client(**options):
        assert options["follow_redirects"] is False and options["trust_env"] is False
        return original(**{**options, "transport": httpx.MockTransport(provider)})

    monkeypatch.setattr(httpx, "AsyncClient", client)
    monkeypatch.setenv("PUBLICSCOPE_OLLAMA_MODEL", "test-model:local")
    monkeypatch.setenv("PUBLICSCOPE_OPENROUTER_MODEL", "example/model:free")
    monkeypatch.setenv("OPENROUTER_API_KEY", "unit-test-placeholder")

    async def exercise():
        for mode in ("ollama", "openrouter"):
            assert await provider_choice(mode, [[object()]], [{"options": ["Parcel ID"]}]) == ([0], [0])
    asyncio.run(exercise())
    local, remote = calls
    assert str(local.url) == "http://127.0.0.1:11434/api/chat" and "Authorization" not in local.headers
    assert str(remote.url) == "https://openrouter.ai/api/v1/chat/completions"
    policy = json.loads(remote.content)["provider"]
    assert policy == {"data_collection": "deny", "allow_fallbacks": False, "max_price": {"prompt": 0, "completion": 0}}
    print("PS1 mocked analyst transport: loopback Ollama; opt-in OpenRouter HTTPS, zero model price, no collection and no redirects")


def test_live_adapter_shapes_typed_fields_and_no_secret_in_urls():
    requests = []
    name = SmartSearch(last_name="Valefinch", locality="Fort Lauderdale, FL", mode="live")
    place = locality(name)
    def respond(request):
        requests.append(request)
        if request.url.path == "/robots.txt":
            return httpx.Response(200, text="User-agent: *\nAllow: /")
        if request.url.host == "services9.arcgis.com":
            assert "CO_NO=16" in request.url.params["where"] and "VALEFINCH" in request.url.params["where"]
            return httpx.Response(200, json={"features": [{"attributes": {
                "CO_NO": 16, "OBJECTID": 10, "PARCEL_ID": "TEST-1", "OWN_NAME": "VALEFINCH ROBERT & VALEFINCH ADA",
                "PHY_CITY": "Fort Lauderdale", "PHY_ZIPCD": 33301, "PHY_ADDR1": "1 EXAMPLE ST",
                "OWN_ADDR1": "PO BOX 99", "CLERK_NO1": "TEST-DEED", "SALE_MO1": "3", "SALE_YR1": 2025,
            }}]})
        if request.url.host == "www2.myfloridalicense.com":
            return httpx.Response(200, text='01,25,"VALEFINCH, Robert",,rank,PO BOX 5,,,Fort Lauderdale,FL,33301,,XX123,A,,,2025-01-01,2027-01-01,,,')
        assert request.url.params["contributor_city"] == "Fort Lauderdale"
        assert request.url.params["contributor_state"] == "FL"
        assert request.headers["x-api-key"]
        assert "api_key" not in request.url.params
        return httpx.Response(200, json={"results": [{"contributor_name": "VALEFINCH, ROBERT", "contributor_city": "Fort Lauderdale",
            "contributor_zip": "33301", "contributor_state": "FL", "sub_id": "123", "file_number": 456, "is_individual": True}]})

    async def run():
        client = RegistryClient(transport=httpx.MockTransport(respond))
        try:
            parcel, dbpr, fec = await asyncio.gather(smart_parcels(client, name, place),
                smart_dbpr(client, name, place, "RE_rgn9.csv", "Real estate licensees"), smart_fec(client, name, place))
            assert len(DOR_COUNTIES) == 67 and DOR_COUNTIES["miami dade"] == 23 and DOR_COUNTIES["walton"] == 76
            assert len(parcel.observations) == 2 and len(dbpr.observations) == len(fec.observations) == 1
            assert {field.label for field in parcel.observations[0].record.fields} >= {
                "Latest deed instrument", "Latest recorded sale month", "Co-owner on tax roll", "Owner mailing address on roll"}
            assert not fec.observations[0].export and not fec.observations[0].egress and not fec.observations[0].record.address
            assert all(request.method == "GET" and not request.headers.get("cookie") for request in requests)
        finally:
            await client.close()
    asyncio.run(run())
    print("PS2 mock receipts: 67 DOR codes; two typed parcels, one DBPR license, one Schedule A row without street; key only in header")
