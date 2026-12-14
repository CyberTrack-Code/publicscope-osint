import asyncio
import json
import sqlite3
from pathlib import Path

import httpx
import pytest

from engine.main import FIXTURE
from engine.models import Search
from engine.registries import (
    COURTLISTENER, OPEN_FEC, ORCID, PROVIDERS, Registries, courtlistener, edgar, open_fec, orcid, parcels,
)
from engine.storage import Storage
from engine.transport import RegistryClient, SEC_USER_AGENT, UpstreamBlocked, UpstreamError

QUERY = Search(full_name="Robert Valefinch", state="FL", mode="live")


def run_with_transport(adapter, handler, query=QUERY):
    async def run():
        client = RegistryClient(transport=httpx.MockTransport(handler))
        try:
            return await adapter(client, query)
        finally:
            await client.close()
    return asyncio.run(run())


@pytest.fixture(autouse=True)
def no_pacing(monkeypatch):
    async def dont_sleep(seconds):
        pass
    monkeypatch.setattr("engine.transport.asyncio.sleep", dont_sleep)


def test_edgar_custom_agent_on_policy_index_submissions_and_archives(monkeypatch):
    from engine.resolve import resolve

    trace = []
    monkeypatch.setenv("PUBLICSCOPE_SEC_CONTACT", "research@example.invalid")

    def handler(request):
        trace.append((request.url.host, request.url.path, request.headers["user-agent"]))
        if request.url.path == "/robots.txt":
            return httpx.Response(200, text="User-agent: *\nAllow: /")
        if request.url.path.endswith("/company_tickers.json"):
            return httpx.Response(200, json={"0": {"cik_str": 123, "ticker": "HERON", "title": "Example Heron"}})
        if request.url.path == "/submissions/CIK0000000123.json":
            return httpx.Response(200, json={"filings": {"recent": {
                "form": ["4"], "accessionNumber": ["0000000123-26-000001"],
                "primaryDocument": ["xslF345X03/form4.xml"], "filingDate": ["2026-12-07"],
            }}})
        assert request.url.path == "/Archives/edgar/data/123/000000012326000001/form4.xml"
        return httpx.Response(200, content=b"""
        <ownershipDocument><issuer><issuerName>Example Heron</issuerName></issuer>
          <reportingOwner><reportingOwnerId><rptOwnerName>Valefinch Robert Miles</rptOwnerName>
          <rptOwnerCik>123456</rptOwnerCik></reportingOwnerId>
          <reportingOwnerRelationship><officerTitle>Director</officerTitle></reportingOwnerRelationship>
          </reportingOwner>
        </ownershipDocument>""")

    record, = run_with_transport(edgar, handler, QUERY.model_copy(update={"keyword": "HERON"}))
    assert len(trace) == 5 and {user_agent for _, _, user_agent in trace} == {
        f"{SEC_USER_AGENT} (contact: research@example.invalid)"
    }
    assert record.name == "Valefinch, Robert Miles"
    assert record.reported_name == "Valefinch Robert Miles"
    assert record.source.url.endswith("/form4.xml") and record.source.response_sha256
    assert {field.value for field in record.fields} >= {"2026-12-07", "Example Heron", "Director"}
    (candidate, _), = resolve(QUERY, [record], year=2026)
    facts = {fact.label: fact for fact in candidate.facts}
    assert facts["Filing date"].source.url == "https://data.sec.gov/submissions/CIK0000000123.json"
    assert facts["Officer title"].source == record.source


def test_parcel_lookup_covers_county_specific_owner_separators():
    def handler(request):
        if request.url.path == "/robots.txt":
            return httpx.Response(404)
        where = request.url.params["where"]
        assert where.startswith("CO_NO=16 AND")
        assert "OWN_NAME LIKE 'VALEFINCH,ROBERT%'" in where
        return httpx.Response(200, json={"features": [{"attributes": {
            "OBJECTID": 11, "CO_NO": 16, "PARCEL_ID": "EX-BROWARD", "OWN_NAME": "VALEFINCH,ROBERT M",
        }}]})

    record, = run_with_transport(parcels, handler, QUERY.model_copy(update={"county": "Broward"}))
    assert record.county == "Broward" and record.reported_name == "VALEFINCH,ROBERT M"


@pytest.mark.parametrize("configured,key", [(None, "DEMO_KEY"), ("unit-test-secret", "unit-test-secret")])
def test_fec_credential_header_and_source_urls(monkeypatch, configured, key):
    monkeypatch.delenv("OPENFEC_API_KEY", raising=False)
    if configured is not None:
        monkeypatch.setenv("OPENFEC_API_KEY", configured)

    def handler(request):
        if request.url.path == "/robots.txt":
            assert "x-api-key" not in request.headers
            return httpx.Response(200, text="User-agent: *\nAllow: /v1/")
        assert request.url.path == "/v1/schedules/schedule_a/"
        assert request.headers["x-api-key"] == key
        assert request.url.params["contributor_name"] == QUERY.full_name
        assert "api_key" not in request.url.params
        return httpx.Response(200, json={"results": [{
            "contributor_name": "Valefinch, Robert Miles", "file_number": 45, "sub_id": "214",
            "contribution_receipt_amount": 75, "contributor_state": "FL", "contributor_occupation": "Analyst",
        }]})

    record, = run_with_transport(open_fec, handler)
    assert record.source.url == "https://www.fec.gov/data/filings/?file_number=45"
    assert record.source.retrieval_url.startswith(OPEN_FEC)
    assert key not in record.model_dump_json()
    assert record.source.retrieved_at.utcoffset().total_seconds() == 0


@pytest.mark.parametrize("adapter,display,policy", [
    (open_fec, "Federal Election Commission", "Disallow: /v1/*"),
    (orcid, "ORCID", "Disallow: /"),
    (courtlistener, "CourtListener", "Disallow: /api/"),
])
def test_blocked_robots_are_not_retried_and_no_fixtures_mix_into_live(tmp_path, adapter, display, policy, monkeypatch):
    requested = []

    def handler(request):
        requested.append(request.url.path)
        assert request.url.path == "/robots.txt"
        assert "authorization" not in request.headers and "x-api-key" not in request.headers
        return httpx.Response(200, text=f"User-agent: *\n{policy}")

    async def lookup(client, query):
        if adapter is open_fec:
            from engine.geography import locality
            from engine.models import SmartSearch
            from engine.registries import smart_fec
            monkeypatch.setenv("PUBLICSCOPE_FEC_EVALUATION", "1")
            spec = SmartSearch(full_name=query.full_name, city="Boca Raton", mode="live")
            with pytest.raises(UpstreamBlocked, match="robots.txt"):
                await smart_fec(client, spec, locality(spec))
            return None
        registries = Registries(client, Storage(tmp_path), FIXTURE)
        provider = next(provider for provider in PROVIDERS if provider.search is adapter)
        return await registries._lookup_provider(provider, query)

    result = run_with_transport(lookup, handler)
    if adapter is not open_fec:
        data, status = result
        assert data == [] and status.provider == display and status.status == "blocked"
        assert status.url.startswith("https://") and "robots.txt" in status.detail
    assert requested == ["/robots.txt"]


def test_orcid_expanded_search_replay_without_email(monkeypatch):
    monkeypatch.setenv("ORCID_ACCESS_TOKEN", "unit-test-bearer")

    def handler(request):
        if request.url.path == "/robots.txt":
            assert "authorization" not in request.headers
            return httpx.Response(404)
        assert request.url.path == "/v3.0/expanded-search"
        assert "authorization" not in request.headers
        assert request.headers["accept"] == "application/vnd.orcid+json"
        assert request.url.params["q"] == 'given-names:"Robert" AND family-name:"Valefinch"'
        return httpx.Response(200, json={"expanded-result": [
            {"orcid-id": "0000-0000-0000-0001", "given-names": "Robert M.", "family-names": "Valefinch",
             "institution-name": ["Example Institute"], "email": ["hidden@example.invalid"]},
            {"orcid-id": "https://elsewhere.example/bad", "given-names": "Robert", "family-names": "Valefinch"},
        ], "num-found": 2})

    record, = run_with_transport(orcid, handler)
    assert record.source.kind == "open index"
    assert record.source.url == "https://orcid.org/0000-0000-0000-0001"
    assert record.source.retrieval_url.startswith(ORCID)
    assert "Example Institute" in [field.value for field in record.fields]
    assert "unit-test-bearer" not in record.model_dump_json() and "hidden@example.invalid" not in record.model_dump_json()


def test_courtlistener_replay_only_reads_explicit_civil_captions(monkeypatch):
    monkeypatch.setenv("COURTLISTENER_API_TOKEN", "unit-test-court")

    def handler(request):
        if request.url.path == "/robots.txt":
            assert "authorization" not in request.headers
            return httpx.Response(404)
        assert request.url.path == "/api/rest/v4/search/"
        assert request.url.params["type"] == "d" and request.url.params["q"] == f'caseName:"{QUERY.full_name}"'
        assert "authorization" not in request.headers
        return httpx.Response(200, json={"results": [
            {"docket_id": 1, "docketNumber": "1:24-cv-00001", "caseName": "Robert M. Valefinch v. Example Services",
             "court_citation_string": "S.D. Fla.", "absolute_url": "https://elsewhere.example/wrong"},
            {"docket_id": 2, "docketNumber": "1:24-cr-00001", "caseName": "United States v. Robert Valefinch"},
            {"docket_id": 3, "docketNumber": "1:24-cv-00002", "caseName": "Example v. Another Company",
             "snippet": "Robert Valefinch"},
        ]})

    record, = run_with_transport(courtlistener, handler)
    assert record.name == "Robert M. Valefinch" and record.stable_id == ""
    assert record.source.url == f"{COURTLISTENER}/docket/1/"
    assert record.source.kind == "open index"
    assert "unit-test-court" not in record.model_dump_json()


def test_portal_fixtures_and_distinct_zero_hit_status(tmp_path):
    async def inspect(client, query):
        registries = Registries(client, Storage(tmp_path), FIXTURE)
        portals = [provider for provider in PROVIDERS if provider.search is None]
        manual = [await registries._lookup_provider(provider, query) for provider in portals]
        rows, fixtures = await registries.lookup(query.model_copy(update={"mode": "offline"}))
        no_hits = await registries._lookup_provider(next(p for p in PROVIDERS if p.search is orcid), query)
        return manual, rows, fixtures, no_hits

    def handler(request):
        if request.url.path == "/robots.txt":
            return httpx.Response(404)
        assert request.url.host == "pub.orcid.org"
        return httpx.Response(200, json={"num-found": 0})

    manual, rows, fixtures, no_hits = run_with_transport(inspect, handler)
    assert {status.provider for _, status in manual} == {
        "Florida Sunbiz", "Florida Division of Elections", "FAA Airmen Certification", "FCC ULS",
    }
    assert all(not data and status.status == "manual" for data, status in manual)
    assert "CourtListener" in {row.source.provider for row in rows}
    assert "ORCID" not in {row.source.provider for row in rows}
    assert all(status.status == "fixture" for status in fixtures)
    assert no_hits[0] == [] and no_hits[1].status == "empty"


@pytest.mark.parametrize("fault", ["timeout", "network", "truncation", "malformed-json"])
def test_provider_faults_are_bounded_and_do_not_cache(tmp_path, fault):
    def handler(request):
        if request.url.path == "/robots.txt":
            return httpx.Response(404)
        errors = {"timeout": httpx.ReadTimeout, "network": httpx.ConnectError, "truncation": httpx.RemoteProtocolError}
        if fault in errors:
            raise errors[fault]("Synthetic transport fault", request=request)
        return httpx.Response(200, content=b'{"results": [')

    async def lookup(client, query):
        cache = Storage(tmp_path)
        registries = Registries(client, cache, FIXTURE)
        result = await registries._lookup_provider(next(p for p in PROVIDERS if p.search is orcid), query)
        with cache.connect() as db:
            assert db.execute("SELECT COUNT(*) FROM registry_cache").fetchone() == (0,)
        return result

    rows, status = run_with_transport(lookup, handler)
    assert rows == [] and status.status == "unavailable" and status.detail


@pytest.mark.parametrize("http_status,error", [(429, UpstreamBlocked), (503, UpstreamError)])
def test_retry_after_blocks_repeated_remote_requests(http_status, error):
    calls = []

    def handler(request):
        calls.append(request.url.path)
        if request.url.path == "/robots.txt":
            return httpx.Response(404)
        return httpx.Response(http_status, headers={"Retry-After": "91"})

    async def inspect(client, query):
        with pytest.raises(error):
            await open_fec(client, query)
        with pytest.raises(error, match="cooldown"):
            await open_fec(client, query)

    run_with_transport(inspect, handler)
    assert calls == ["/robots.txt", "/v1/schedules/schedule_a/"]


def test_cache_rejects_future_and_changed_payload(tmp_path):
    store = Storage(tmp_path)
    records = list(Registries(None, store, FIXTURE).fixture[:1])
    store.cache("first", 100, records)
    assert store.find_cache("first", 99) is None
    assert store.find_cache("first", 100) == records
    with store.connect() as db:
        payload, = db.execute("SELECT payload FROM registry_cache WHERE cache_key='first'").fetchone()
        changed = json.loads(payload)
        changed["records"] = changed["records"].replace("Valefinch", "Different")
        db.execute("UPDATE registry_cache SET payload=? WHERE cache_key='first'", (json.dumps(changed),))
    assert store.find_cache("first", 101) is None
    with store.connect() as db:
        assert db.execute("SELECT COUNT(*) FROM registry_cache").fetchone() == (0,)


def test_worker_returns_retry_after_when_sqlite_writer_is_locked(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient
    from engine.main import create_app

    token = "local-test-key-" + "x" * 32
    connect = sqlite3.connect
    with TestClient(create_app(tmp_path, token), base_url="http://127.0.0.1:4320") as api:
        lock = connect(tmp_path / "publicscope.db")
        lock.execute("BEGIN IMMEDIATE")
        monkeypatch.setattr(sqlite3, "connect", lambda *args, **kw: connect(*args, **{**kw, "timeout": 0.04}))
        try:
            response = api.post("/search", headers={"X-PublicScope-Internal": token},
                                json=QUERY.model_copy(update={"mode": "offline"}).model_dump())
            assert response.status_code == 503 and response.headers["retry-after"] == "2"
        finally:
            lock.rollback()
            lock.close()
        with connect(tmp_path / "publicscope.db") as db:
            assert db.execute("SELECT COUNT(*) FROM queries").fetchone() == (0,)


def test_export_rename_failure_preserves_sqlite_and_cleans_staging(tmp_path, monkeypatch):
    from engine.resolve import resolve

    store = Storage(tmp_path)
    sample = list(Registries(None, store, FIXTURE).fixture[:1])
    query = QUERY.model_copy(update={"mode": "offline"})
    result = store.save_search(query, sample, resolve(query, sample, year=2026), [])

    def fail_rename(staging, destination):
        raise OSError("Synthetic disk write or permission failure.")

    monkeypatch.setattr(Path, "replace", fail_rename)
    with pytest.raises(OSError, match="Synthetic disk"):
        store.export(result.candidates[0].id, "json")
    assert list((tmp_path / "dossiers").iterdir()) == []
    with store.connect() as db:
        assert db.execute("SELECT COUNT(*) FROM dossiers").fetchone() == (0,)
