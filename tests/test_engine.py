import asyncio
import json
import sqlite3
from datetime import datetime, timezone
from itertools import combinations
from random import Random
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

from engine.main import FIXTURE, create_app
from engine.models import Record, Search, Source
from engine.registries import (
    CMS, DBPR, GITHUB, PARCEL, Registries, parse_dbpr, parse_npi, parse_parcels,
)
from engine.resolve import jaro_winkler, name_similarity, resolve
from engine.storage import Storage, markdown_escape
from engine.transport import Page, RegistryClient, UpstreamError

TOKEN = "test-token-" + "x" * 32
HEADERS = {"X-PublicScope-Internal": TOKEN}
NOW = datetime(2026, 11, 22, 15, 10, tzinfo=timezone.utc)
QUERY = Search(full_name="Robert Valefinch", city="Boca Raton", state="FL", county="Palm Beach",
               zip_code="33432", middle="M", age_min=44, age_max=48)


def page(url, body):
    data = body.encode() if isinstance(body, str) else json.dumps(body).encode()
    return Page(url, NOW, data, 200, "text/plain")


@pytest.fixture
def client(tmp_path):
    app = create_app(tmp_path, TOKEN)
    with TestClient(app, base_url="http://127.0.0.1:4320", headers=HEADERS) as connection:
        yield connection


def fixture_records():
    return [Record.model_validate(row) for row in json.loads(FIXTURE.read_text(encoding="utf-8"))]


@pytest.mark.parametrize("left,right", [
    ("Bob M Valefinch", "Robert Miles Valefinch"),
    ("Bill Larkbriar", "William Larkbriar"),
    ("Smith, Mike R.", "Michael R Smith"),
    ("Anne O’Connor", "Anne O'Connor"),
])
def test_nickname_and_punctuation(left, right):
    assert name_similarity(left, right)[:2] == (1, 1)


def test_jaro_winkler_reference_pairs():
    assert jaro_winkler("martha", "marhta") == pytest.approx(0.961111)
    assert jaro_winkler("dwayne", "duane") == pytest.approx(0.84)
    assert jaro_winkler("", "anne") == 0
    assert jaro_winkler("abc", "xyz") == 0


def test_resolution_separates_actor_with_same_name_and_vague_index():
    result = resolve(QUERY, fixture_records(), year=2026)
    best, same_name_index, tampa = [candidate for candidate, _ in result]
    assert best.confidence == 100
    assert best.records == 10
    assert same_name_index.records == 1
    assert tampa.records == 4
    assert best.confidence > same_name_index.confidence > tampa.confidence
    assert any(factor.label == "Age bracket alignment" for factor in best.factors)
    assert not any("relative" in fact.label.casefold() for fact in best.facts)
    assert {fact.relation for fact in best.facts if fact.relation} >= {"co-owner", "co-officer", "public-handle"}
    assert all(edge.evidence and all(fact.source.url and fact.source.retrieved_at for fact in edge.evidence)
               for edge in best.graph)
    assert all(fact.source.url and fact.source.retrieved_at and fact.factors for fact in best.facts)


def test_incompatible_middle_birth_year_and_geography_block_bridging():
    base = dict(city="Boca Raton", state="FL", zip_code="33432", address="17 Example Heron Lane", address_kind="mailing")
    fictional = Source(provider="Fixture", url="https://publicscope.example/test", retrieved_at=NOW,
                       kind="synthetic fixture")
    records = [
        Record(key="a", name="Robert Miles Valefinch", source=fictional, birth_year=1979, **base),
        Record(key="b", name="Robert James Valefinch", source=fictional, birth_year=1993, **base),
        Record(key="c", name="Bob Valefinch", source=fictional, **base),
        Record(key="d", name="Robert Miles Valefinch", source=fictional, birth_year=1993, **base),
    ]
    results = resolve(QUERY, records, year=2026)
    assert all(not {"a", "b"} <= {r.key for r in group} and not {"a", "d"} <= {r.key for r in group}
               for _, group in results)
    assert max(c.confidence for c, _ in results) <= 100


def test_labeled_shared_office_and_household_benchmark():
    identity = Source(provider="Evidence A", url="https://publicscope.example/test/a",
                      retrieved_at=NOW, kind="synthetic fixture")
    alternate = identity.model_copy(update={"provider": "Evidence B", "url": "https://publicscope.example/test/b"})
    office = {"city": "Boca Raton", "state": "FL", "zip_code": "33432",
              "address": "17 Example Heron Lane", "address_kind": "business"}
    rows = [
        ("a1", "A", "Robert Miles Valefinch Jr", identity, 1979),
        ("a2", "A", "Bob Miles Valefinch Jr", alternate, 1979),
        ("a3", "A", "Bob M Valefinch", alternate, None),
        ("b1", "B", "Robert Valefinch", identity, None),
        ("b2", "B", "Robert Valefinch", alternate, None),
        ("c1", "C", "Robert Miles Valefinch Sr", identity, 1951),
        ("c2", "C", "Bob Miles Valefinch Sr", alternate, 1951),
        ("d1", "D", "Robert James Valefinch", alternate, 1993),
    ]
    records = [Record(key=key, name=name, source=src, birth_year=birth, **office)
               for key, _, name, src, birth in rows]
    expected = {tuple(sorted((a[0], b[0]))) for a, b in combinations(rows, 2) if a[1] == b[1]}

    def pairs(inputs):
        return {
            tuple(sorted((a.key, b.key)))
            for _, group in resolve(QUERY, inputs, year=2026)
            for a, b in combinations(group, 2)
        }

    observed = pairs(records)
    true_positives = len(expected & observed)
    assert (true_positives, len(observed - expected), len(expected - observed)) == (2, 0, 3)
    permuted = records[:]
    for seed in range(20):
        Random(seed).shuffle(permuted)
        assert pairs(permuted) == observed


def test_labeled_nickname_and_shared_address_cohorts():
    names = (
        ("Robert", "Bob", "Valefinch"), ("William", "Bill", "Larkbriar"),
        ("Michael", "Mike", "Brightquill"), ("Elizabeth", "Liz", "Willowcote"),
        ("James", "Jim", "Wrenfield"), ("Richard", "Rick", "Finchwood"),
        ("Joseph", "Joe", "Birchvale"), ("Margaret", "Meg", "Reedway"),
        ("Jennifer", "Jen", "Petaltree"), ("Patrick", "Pat", "Ashcroft"),
        ("Thomas", "Tom", "Fieldwell"), ("Katherine", "Kate", "Rosebriar"),
    )
    true_links = false_links = missed_links = 0
    for formal, nickname, surname in names:
        label = Source(provider="Example initial publisher", url="https://publicscope.example/golden/initial",
                       retrieved_at=NOW, kind="synthetic fixture")
        second = label.model_copy(update={"provider": "Example second publisher", "url": "https://publicscope.example/golden/second"})
        common = dict(address="8 Example Road", address_kind="business", city="Orlando", state="FL", zip_code="32801")
        data = [
            ("a1", "A", f"{formal} Harper {surname} Jr", label, 1980, "", common),
            ("a2", "A", f"{nickname} Harper {surname} Jr", second, 1980, "", common),
            ("a3", "A", f"{formal} H {surname}", second, None, "", common),
            ("b1", "B", f"{formal} Harper {surname} Sr", label, 1950, "", common),
            ("b2", "B", f"{nickname} Harper {surname} Sr", second, 1950, "", common),
            ("c1", "C", f"{formal} {surname}", label, None, "", common),
            ("d1", "D", f"{formal} Jordan {surname}", label, 1985, f"example-{surname}", {}),
            ("d2", "D", f"{nickname} J {surname}", label, 1985, f"example-{surname}", {}),
        ]
        query = Search(full_name=f"{formal} {surname}", city="Orlando", state="FL")
        rows = [Record(key=k, source=s, name=n, birth_year=y, stable_id=i, **context)
                for k, _, n, s, y, i, context in data]
        expected = {frozenset((a[0], b[0])) for a, b in combinations(data, 2) if a[1] == b[1]}
        observed = {frozenset((a.key, b.key)) for _, cluster in resolve(query, rows, year=2026)
                    for a, b in combinations(cluster, 2)}
        true_links += len(expected & observed)
        false_links += len(observed - expected)
        missed_links += len(expected - observed)
        assert observed == {frozenset((a.key, b.key)) for _, cluster in resolve(query, rows[::-1], year=2026)
                            for a, b in combinations(cluster, 2)}
    assert (true_links, false_links, missed_links) == (36, 0, 24)


def test_offline_does_not_use_registry_network(tmp_path):
    calls = []
    mock = httpx.MockTransport(lambda request: calls.append(request) or httpx.Response(404))
    async def run():
        net = RegistryClient(transport=mock)
        try:
            registries = Registries(net, Storage(tmp_path), FIXTURE)
            return await registries.lookup(QUERY)
        finally:
            await net.close()
    rows, coverage = asyncio.run(run())
    assert not calls
    assert len(rows) >= 12
    assert {item.family for item in coverage} == {
        "Corporations", "Property", "Licenses and identifiers", "Campaign finance", "Open indexes",
    }
    assert all(item.status == "fixture" for item in coverage)
    assert any(item.count for item in coverage)


def test_parcel_preserves_roll_subject_and_address_semantics():
    record, = parse_parcels(page(PARCEL + "/query", {"features": [{"attributes": {
        "OBJECTID": 19, "CO_NO": 60, "PARCEL_ID": "EX-P19", "OWN_NAME": "VALEFINCH ROBERT M & BRIGHTQUILL EVELYN",
        "OWN_CITY": "Boca Raton", "OWN_STATE": "FL", "OWN_ZIPCD": "33432", "OWN_ADDR1": "17 Example Heron Lane",
        "SALE_YR1": 2021, "SALE_MO1": 6, "AV_SD": 473000, "AV_HMSTD": 0,
    }}]}), QUERY)
    assert record.source.url == f"{PARCEL}/19?f=pjson"
    assert record.address_kind == "mailing" and not record.current_address
    assert record.county == "Palm Beach"
    assert {fact.value for fact in record.fields} >= {"EX-P19", "2021-06", "BRIGHTQUILL EVELYN", 0, 473000}


def test_npi_and_dbpr_preserve_different_verification_semantics():
    found, = parse_npi(page(CMS + "/api", {"results": [{
        "enumeration_type": "NPI-1", "number": "1234567890",
        "basic": {"first_name": "Robert", "middle_name": "M", "last_name": "Valefinch", "status": "A"},
        "taxonomies": [{"desc": "Family Medicine", "license": "EX001", "state": "FL"}],
        "addresses": [{"address_purpose": "LOCATION", "city": "Boca Raton", "state": "FL",
                       "postal_code": "334320012", "address_1": "17 Example Heron Lane"}],
    }]}), QUERY)
    assert found.source.url.endswith("number=1234567890")
    assert found.zip_code == "33432"
    assert any(item.label == "Self-reported license number" for item in found.fields)
    csv_row = "48,AE,\"Valefinch, Robert M\",,,17 Example Heron Lane,,,Boca Raton,FL,33432,60,EX01,C,A,02/01/2020,,09/20/2027,,,AE888,"
    dbpr_record, = parse_dbpr(page(f"{DBPR}/extracts/example.csv", csv_row), QUERY, "Auctioneers")
    assert {fact.value for fact in dbpr_record.fields} >= {"AE888", "Auctioneers", "09/20/2027"}


def test_public_index_parser_ignores_profile_url_from_untrusted_payload():
    from engine.registries import github

    class MockClient:
        async def get(self, url, **options):
            if url.endswith("/search/users"):
                return page(url, {"items": [{"type": "User", "login": "valefinch", "url": "https://elsewhere.example"}]})
            assert url == f"{GITHUB}/users/valefinch"
            return page(url, {"login": "valefinch", "type": "User", "name": "Robert M Valefinch",
                              "company": "<img src=x", "location": "Boca Raton"})

    result, = asyncio.run(github(MockClient(), QUERY))
    assert result.source.kind == "open index"
    assert result.source.url == "https://github.com/valefinch"
    assert result.source.retrieval_url == f"{GITHUB}/users/valefinch"
    assert any(field.value == "<img src=x" for field in result.fields)


def test_robots_disallow_no_network_followup_and_allowlist():
    calls = []

    def handler(request):
        calls.append(str(request.url))
        return httpx.Response(200, text="User-agent: *\nDisallow: /api", headers={"content-type": "text/plain"})

    async def run():
        network = RegistryClient(transport=httpx.MockTransport(handler))
        try:
            with pytest.raises(UpstreamError, match="disallows"):
                await network.get(f"{CMS}/api/?q=hello")
            with pytest.raises(UpstreamError, match="allowlist"):
                await network.get(f"{CMS}/private?q=hello")
            with pytest.raises(UpstreamError, match="allowlist"):
                await network.get("https://localhost.example/")
        finally:
            await network.close()

    asyncio.run(run())
    assert calls == [f"{CMS}/robots.txt"]


def test_transport_rejects_redirect_and_blocks_challenge(monkeypatch):
    async def no_wait(*args, **kwargs):
        return None
    monkeypatch.setattr("engine.transport.asyncio.sleep", no_wait)
    called = []

    def handler(request):
        called.append(str(request.url))
        if request.url.host == "www.courtlistener.com":
            return httpx.Response(403, headers={"cf-mitigated": "challenge"})
        if request.url.path == "/robots.txt":
            return httpx.Response(404)
        return httpx.Response(302, headers={"Location": "https://elsewhere.example/secret"})

    async def run():
        network = RegistryClient(transport=httpx.MockTransport(handler))
        try:
            with pytest.raises(UpstreamError, match="HTTP 302"):
                await network.get(f"{CMS}/api")
            with pytest.raises(UpstreamError, match="challenge"):
                await network.get("https://www.courtlistener.com/api/rest/v4/search/")
        finally:
            await network.close()
    asyncio.run(run())
    assert called == [f"{CMS}/robots.txt", f"{CMS}/api", "https://www.courtlistener.com/robots.txt"]


def test_cache_preserves_retrieval_timestamp_and_expiration(tmp_path):
    storage = Storage(tmp_path)
    record = fixture_records()[0]
    storage.cache("test", 6000, [record])
    match, = storage.find_cache("test", 6100)
    assert match.source == record.source
    assert storage.find_cache("test", 6901) is None


@pytest.mark.parametrize("payload", [
    {"full_name": "Robert", "mode": "offline"},
    {"full_name": "<script>Valefinch", "mode": "offline"},
    {"full_name": "Robert Valefinch", "age_min": 55, "age_max": 30},
    {"full_name": "Robert Valefinch", "age_min": "25"},
    {"full_name": "Robert Valefinch", "mode": "invalid"},
    {"full_name": "Robert Valefinch", "zip_code": "B0000"},
    {"full_name": "Robert Valefinch", "middle": "2"},
    {"full_name": "Robert Valefinch", "irrelevant": "source URL"},
])
def test_invalid_search(client, payload):
    assert client.post("/search", json=payload).status_code == 422


def test_worker_boundary(client):
    assert client.get("/health").status_code == 200
    assert client.get("/health", headers={"Host": "example.com"}).status_code == 403
    assert client.get("/health", headers={"Origin": "http://127.0.0.1:4319"}).status_code == 403
    assert client.get("/health", headers={"X-PublicScope-Internal": "bad"}).status_code == 403
    assert client.get("/health", headers={"X-Forwarded-Host": "127.0.0.1:4320"}).status_code == 403
    too_big = client.post("/search", json={"full_name": "x" * 4100})
    assert too_big.status_code == 413
    assert client.post("/search", data={"full_name": "Robert Valefinch"}).status_code == 415
    assert client.post("/dossier", json={"entity_id": "../file", "format": "md"}).status_code == 422


def test_sqlite_snapshot_source_edges_and_dossiers(client, tmp_path: Path):
    result = client.post("/search", json=QUERY.model_dump(mode="json"))
    assert result.status_code == 200, result.text
    data = result.json()
    entity = data["candidates"][0]
    responses = [client.post("/dossier", json={"entity_id": entity["id"], "format": fmt}) for fmt in ("md", "json")]
    assert all(response.status_code == 200 for response in responses)
    assert "synthetic fixture" in responses[0].text
    assert responses[1].json()["candidate"] == entity
    assert client.post("/dossier", json={"entity_id": "f" * 32, "format": "md"}).status_code == 404
    with sqlite3.connect(tmp_path / "publicscope.db") as db:
        assert db.execute("PRAGMA integrity_check").fetchone() == ("ok",)
        assert db.execute("PRAGMA foreign_key_check").fetchall() == []
        assert db.execute("SELECT COUNT(*) FROM queries").fetchone() == (1,)
        assert db.execute("SELECT COUNT(*) FROM entity_links").fetchone()[0] >= 3
        downloads = sorted(db.execute("SELECT id, format, content FROM dossiers"))
        assert len(downloads) == 2
        for dossier_id, fmt, content in downloads:
            saved = tmp_path / "dossiers" / f"publicscope-{dossier_id}.{fmt}"
            assert saved.read_text(encoding="utf-8") == content
    assert markdown_escape("<img src=x> [bad](javascript:x)").startswith(r"\<img")


def test_live_observation_provenance_survives_storage_cache_and_exports(tmp_path):
    url = CMS + "/api/?version=2.1&first_name=Robert"
    sample = page(url, {"results": [{
        "enumeration_type": "NPI-1", "number": "1234567890",
        "basic": {"first_name": "Robert", "last_name": "Valefinch", "credential": "<img src=x onerror=alert(1)>"},
    }]})
    cache = Storage(tmp_path)
    record, = parse_npi(sample, QUERY)
    cache.cache("test", 2000, [record])
    cached, = cache.find_cache("test", 2005)
    assert cached.source.retrieval_url == url
    assert cached.source.response_sha256 == sample.sha256
    assert cached.source.retrieved_at == NOW
    query = QUERY.model_copy(update={"mode": "live"})
    result = cache.save_search(query, [cached], resolve(query, [cached]), [])
    candidate, = result.candidates
    assert all(item.source == cached.source for item in candidate.facts)
    _, markdown = cache.export(candidate.id, "md")
    assert f"<{url}>" in markdown and "2026-11-22T15:10:00+00:00" in markdown
    assert " — <img" not in markdown and r"\<img" in markdown
    _, structured = cache.export(candidate.id, "json")
    assert all(fact["source"]["response_sha256"] == sample.sha256
               for fact in json.loads(structured)["candidate"]["facts"])
