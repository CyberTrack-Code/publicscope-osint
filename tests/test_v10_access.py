import asyncio
import hashlib
import io
import json
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urlsplit

import httpx
import pytest
from fastapi.testclient import TestClient

from engine.ai_strategist import deterministic_plan
from engine.capture import Draft, approve
from engine.discovery import Discovery
from engine.licensed import CONTROL, LicensedRequest, LicensedSearch, WindowsCredentials, organization_terms
from engine.main import create_app
from engine.models import Observation, Record, ResearchRequest, Source
from engine.resolve import corporate_key, identity_pair, property_owner_kind
from engine.snapshots import Manifest, SnapshotQuery, read_artifact
from engine.storage import Storage
from engine.transport import RegistryClient


def license_bytes(name="EXAMPLEFORK, DANA", identifier="BK123", protected=""):
    return f'25,RE,"{name}",,,{protected},,,BOYNTON BEACH,FL,33435,,{identifier},A,,,01/01/2020,01/01/2028,,,BK123,\n'.encode()


def manifest(raw, *, unit="dbpr:RE_rgn8.csv", publication=None, layout="dbpr-license-v1", url=None):
    now = datetime.now(timezone.utc)
    return Manifest(unit=unit, layout=layout, artifact_url=url or "https://www2.myfloridalicense.com/sto/file_download/extracts/RE_rgn8.csv",
                    publication=publication or now.date(), retrieved_at=now, expires_at=now + timedelta(days=7),
                    sha256=hashlib.sha256(raw).hexdigest(), bytes=len(raw), row_limit=1000, public_distribution_confirmed=True)


def test_snapshot_activation_rollback_and_revocation(tmp_path):
    store = Storage(tmp_path)
    baseline = license_bytes() + license_bytes("HIDDEN, DEBRA", protected="CONFIDENTIAL")
    old = manifest(baseline, publication=datetime.now(timezone.utc).date() - timedelta(days=1))
    store.import_snapshot(old, read_artifact(io.BytesIO(baseline), old))
    spec = SnapshotQuery(text="BK123", exact_id=True)
    baseline_row, = store.search_snapshots(spec)
    assert baseline_row["name"] == "Dana Examplefork"
    assert baseline_row["source"]["reported_name"] == "EXAMPLEFORK, DANA"
    assert not store.search_snapshots(SnapshotQuery(text="Hidden"))
    changed = license_bytes("EXAMPLEFORK, LEE")
    new = manifest(changed)
    with pytest.raises(ValueError, match="SHA-256"):
        store.import_snapshot(new, read_artifact(io.BytesIO(changed.replace(b"LEE", b"KAI")), new))
    assert store.search_snapshots(spec)[0]["name"] == "Dana Examplefork"
    store.import_snapshot(new, read_artifact(io.BytesIO(changed), new))
    assert store.search_snapshots(spec)[0]["name"] == "Lee Examplefork"
    assert store.revoke_snapshot("dbpr:RE_rgn8.csv", "BK123") == 1
    assert not Storage(tmp_path).search_snapshots(SnapshotQuery(text="EXAMPLEFORK"))
    with pytest.raises(ValueError, match="watermark"):
        store.import_snapshot(old, read_artifact(io.BytesIO(baseline), old))


def corporate(id_value, name, role_name):
    row = list(" " * 1440)
    for start, value in ((0, id_value), (12, name), (204, "A"), (544, "AGENCY SERVICE"), (586, "C"),
                         (668, "D"), (672, "P"), (673, role_name), (715, "15 EXAMPLE PRIVATE WAY")):
        row[start:start + len(value)] = value
    return ("".join(row) + "\n").encode()


def test_parcel_to_sunbiz_is_a_one_hop_suggestion(tmp_path):
    store = Storage(tmp_path)
    sunbiz = corporate("L00000000001", "EXAMPLE COMPANY LLC", "EXAMPLE, PAT")
    now = datetime.now(timezone.utc)
    sun_manifest = manifest(sunbiz, unit="sunbiz:daily", layout="sunbiz-corporate-1440",
                            url=f"https://sftp.floridados.gov/doc/cor/{now:%Y%m%d}c.txt")
    store.import_snapshot(sun_manifest, read_artifact(io.BytesIO(sunbiz), sun_manifest))
    year = now.year
    nal = ("CO_NO,PARCEL_ID,ASMNT_YR,OWN_NAME,PHY_CITY,DOR_UC,PHY_ADDR1,PHY_ZIPCD,OWN_ADDR1,OWN_CITY,OWN_ZIPCD,OWN_STATE,CONFID_FLG\n"
           f"60,P1,{year},EXAMPLE COMPANY L.L.C.,BOYNTON BEACH,01,1 TEST WAY,33435,PO BOX 11,BOYNTON BEACH,33435,FL,N\n"
           f"60,P2,{year},EXAMPLE TRUST,BOYNTON BEACH,01,2 TEST WAY,33435,2 TEST WAY,BOYNTON BEACH,33435,FL,N\n"
           f"60,P3,{year},WITHHELD,BOYNTON BEACH,01,3 TEST WAY,33435,4 TEST WAY,BOYNTON BEACH,33435,FL,Y\n").encode()
    dor = manifest(nal, unit="dor:12099:nal", layout="dor-public-nal-v1", url="https://floridarevenue.com/property/roll/palm.csv")
    store.import_snapshot(dor, read_artifact(io.BytesIO(nal), dor))
    result, = store.search_snapshots(SnapshotQuery(text="P1", exact_id=True))
    assert "situs_mailing" not in result["context"]
    suggested = store.snapshot_roles("P1", "Palm Beach", dor.unit)
    assert {row["role"] for row in suggested["roles"]} == {"Sunbiz entity"}
    assert suggested["related_role_count"] == 2
    assert "PRIVATE WAY" not in json.dumps(suggested)
    serialized = json.dumps([result, suggested])
    assert all(street not in serialized for street in ("1 TEST WAY", "PO BOX 11"))
    assert store.snapshot_roles("P2", "Palm Beach", dor.unit)["roles"] == []
    assert store.search_snapshots(SnapshotQuery(text="P3", exact_id=True)) == []
    print("V12-G5 synthetic role boundary: entity-only one-hop suggestion, separate role count, "
          "private streets withheld, trust abstained, protected parcel excluded.")


@pytest.mark.parametrize("name,kind", [("FAIR TRUST", "trust label"), ("FAIR REVOCABLE", "trust label"),
    ("FAIR HOLDINGS", "ambiguous"), ("FAIR HOLDINGS LLC", "corporate label"), ("FAIR TRUST LLC", "ambiguous"),
    ("NOTRUST HOME", "unclassified"), ("FAIR L.L.C.", "corporate label"), ("FAIR INC", "corporate label")])
def test_owner_cues(name, kind):
    assert property_owner_kind(name) == kind


def test_coarse_overlap_never_provides_identity_authority():
    source = Source(provider="Example public publisher", url="https://example.org/records", kind="official",
                    retrieved_at=datetime.now(timezone.utc))
    a = Record(key="one", name="Dana Example", city="Miami", zip_code="33131", source=source)
    b = a.model_copy(update={"key": "two"})
    assert not identity_pair(Observation(a, "owner mailing", 1, "one"), Observation(b, "reported locality", 1, "two"))
    assert corporate_key("EXAMPLE COMPANY L.L.C.") == "EXAMPLE COMPANY LLC"
    assert corporate_key("EXAMPLE COMPANY LLP") is None
    assert not organization_terms("Example 33131") and not organization_terms("10 Main Street")


@pytest.mark.parametrize("name", [f"EXAMPLEHOLDINGS {i} {suffix}" for i in range(10)
                               for suffix in ("TRUST", "REVOCABLE TRUST", "HOLDINGS", "TRUST LLC")])
def test_trust_and_ambiguous_labels_cannot_pivot(name):
    from engine.deduction import roll_entity_lookup

    assert roll_entity_lookup([(name, json.dumps({"owner_kind": property_owner_kind(name)}))]) is None
    assert roll_entity_lookup([("EXAMPLE LLC", '{"owner_kind":"corporate label"}')] * 2) is None


@pytest.mark.skipif(sys.platform != "win32", reason="Windows Credential Manager is platform-specific")
def test_native_credential_manager_with_disposable_value(tmp_path):
    vault = WindowsCredentials(str(tmp_path))
    try:
        assert vault.read("brave") is None
        value = {"key": "disposable-test-value", "approval": {"example": "reviewed"}, "tested": False}
        vault.write("brave", value)
        assert vault.read("brave") == value
        assert list(tmp_path.iterdir()) == []
    finally:
        vault.delete("brave")
    assert vault.read("brave") is None


BAD_CAPTURE = [
    {"url": "http://127.0.0.1:4320/"}, {"url": "https://x.com@evil.example/abc"},
    {"url": "https://x.com.evil.example/abc"}, {"url": "https://www.instagram.com/p/abc"},
    {"url": "https://x.com/account?session=abc"}, {"url": "https://x.com/visitor#fragment"},
    {"url": "https://x.com/%2faccount"}, {"url": "https://www.linkedin.com/login"},
    {"url": "https://www.youtube.com/@example", "value": "profile content"},
    {"url": "https://www.mypalmbeachclerk.com/records/court-records", "record_id": "2024CA123456", "field": "Civil docket caption", "value": "Sealed minor child"},
    {"observed_public": False}, {"value": "x" * 401},
]


@pytest.mark.parametrize("patch", BAD_CAPTURE)
def test_capture_refuses_twelve_hostile_or_restricted_pastes(tmp_path, patch):
    with TestClient(create_app(tmp_path, "a" * 64)) as worker:
        response = worker.post("/capture-record", headers={"Host": "127.0.0.1:4320", "X-PublicScope-Internal": "a" * 64},
                               json={"operation": "preview", "entity_id": "b" * 32, "owner_token": "c" * 64,
                                     "draft": {"url": "https://x.com/example_account", "observed_public": True, **patch}})
        assert response.status_code == 422 and response.headers["cache-control"] == "no-store"
        with worker.app.state.store.connect() as db:
            assert db.execute("SELECT count(*) FROM capture_pin").fetchone()[0] == 0
            assert db.execute("SELECT count(*) FROM capture_owner").fetchone()[0] == 0


class MemoryCredentials:
    value = None

    def read(self, provider):
        return self.value

    def write(self, provider, value):
        self.value = value


def test_licensed_preview_budget_and_isolation(tmp_path):
    store = Storage(tmp_path)
    calls = []
    request_key = "mock-v10-key-1234"
    now = datetime.now(timezone.utc)

    def handler(request):
        calls.append(request)
        if request.url.path == "/robots.txt":
            assert "authorization" not in request.headers
            return httpx.Response(200, text="User-agent: *\nAllow: /\n")
        assert request.headers["authorization"] == f"Bearer {request_key}"
        assert json.loads(request.content) == {
            "query": CONTROL, "search_depth": "basic", "auto_parameters": False, "max_results": 5,
            "include_answer": False, "include_images": False, "include_raw_content": False,
        }
        return httpx.Response(200, json={"results": [{"url": "https://example.org/receipt", "title": "transient-v10-title"}]})

    async def exercise():
        async def no_delay(_):
            pass
        credentials = MemoryCredentials()
        client = RegistryClient(transport=httpx.MockTransport(handler), sleep=no_delay)
        broker = LicensedSearch(store, client, b"a" * 32, credentials)
        approval = {"account": "Test", "plan": "Free", "agreement": "Test agreement", "terms_version": "1",
                    "approval_url": "https://example.org/approval", "jurisdiction": "US", "fields": "title-url",
                    "expires_at": now + timedelta(hours=4), "balance_verified_at": now, "free_remaining": 1,
                    "written_organization_scope": True, "downstream_and_retention_reviewed": True,
                    "zero_charge_no_topup": True, "upstream_rights": True}
        try:
            await broker.operate(LicensedRequest(operation="connect", provider="tavily", key=request_key, approval=approval))
            request = {"provider": "tavily", "owner_token": "b" * 64}
            preview = await broker.operate(LicensedRequest(operation="preview", **request))
            assert calls == []
            send = LicensedRequest(operation="search", consent=True, preview_token=preview["preview_token"], **request)
            result = await broker.operate(send)
            assert result["leads"][0].title == "transient-v10-title"
            with pytest.raises(ValueError, match="Preview"):
                await broker.operate(send)
            request["query"] = "Florida public records"
            another = await broker.operate(LicensedRequest(operation="preview", **request))
            result = await broker.operate(LicensedRequest(operation="search", consent=True, preview_token=another["preview_token"], **request))
            assert result["status"] == "rate-limited" and len(calls) == 2
            assert urlsplit(str(calls[1].url)).query == ""
        finally:
            await client.close()

    asyncio.run(exercise())
    for path in tmp_path.glob("publicscope.db*"):
        assert b"transient-v10-title" not in path.read_bytes() and request_key.encode() not in path.read_bytes()


@pytest.mark.parametrize(("command", "expected"), [
    ("Kalvaitis Boca Raton", "Kalvaitis Boca Raton"),
    ("Taylor Example Boca Raton FL", "Taylor Example Boca Raton FL"),
    ("@sample_handle 33432", "@sample_handle 33432"),
])
def test_tavily_sends_the_confirmed_subject_query(tmp_path, command, expected):
    store = Storage(tmp_path)
    discovery = Discovery(None, store, Path(__file__).parent / "fixtures" / "discovery.json")
    query, place, research = deterministic_plan(ResearchRequest(query=command, mode="live"))
    prepared = discovery.prepare(query, place=place, research=research)
    assert prepared["tavily_query"] == expected
    now = datetime.now(timezone.utc)
    sent = []

    def handler(request):
        if request.url.path == "/robots.txt":
            return httpx.Response(200, text="User-agent: *\nAllow: /\n")
        assert str(request.url) == "https://api.tavily.com/search"
        assert request.method == "POST"
        sent.append(json.loads(request.content)["query"])
        return httpx.Response(200, json={"results": [{"url": "https://example.org/mention", "title": "Transient mention"}]})

    async def exercise():
        async def no_delay(_):
            pass
        credentials = MemoryCredentials()
        client = RegistryClient(transport=httpx.MockTransport(handler), sleep=no_delay)
        broker = LicensedSearch(store, client, b"a" * 32, credentials)
        approval = {"account": "Test", "plan": "Free", "agreement": "Test agreement", "terms_version": "1",
                    "approval_url": "https://example.org/approval", "jurisdiction": "US", "fields": "title-url",
                    "expires_at": (now + timedelta(hours=4)).isoformat(), "balance_verified_at": now.isoformat(),
                    "free_remaining": 1,
                    "written_organization_scope": True, "downstream_and_retention_reviewed": True,
                    "zero_charge_no_topup": True, "upstream_rights": True}
        credentials.write("tavily", {"approval": approval, "key": "mock-tavily-key", "tested": True})
        request = {"provider": "tavily", "owner_token": "b" * 64, "query": prepared["tavily_query"], "purpose": "subject"}
        try:
            preview = await broker.operate(LicensedRequest(operation="preview", **request))
            assert preview["status"] == "policy disabled"
            approval["written_subject_scope"] = True
            preview = await broker.operate(LicensedRequest(operation="preview", **request))
            assert preview["query"] == expected and not preview["control"]
            assert sent == []
            consent = {"operation": "search", "consent": True, "preview_token": preview["preview_token"]}
            with pytest.raises(ValueError, match="Preview"):
                await broker.operate(LicensedRequest(**consent, **{**request, "query": "Other Name Boca Raton"}))
            result = await broker.operate(LicensedRequest(**consent, **request))
            assert sent == [expected]
            lead, = result["leads"]
            assert lead.url == "https://example.org/mention" and lead.source.url == "https://api.tavily.com/search"
            assert lead.source.retrieved_at >= now and lead.provenance.export is False
        finally:
            await client.close()

    asyncio.run(exercise())
    for path in tmp_path.glob("publicscope.db*"):
        data = path.read_bytes()
        assert expected.encode() not in data and b"Transient mention" not in data


def test_daily_monthly_and_trial_caps(tmp_path):
    store = Storage(tmp_path)
    now = datetime(2026, 12, 1, tzinfo=timezone.utc)
    for day in range(5):
        for i in range(10):
            ts = now + timedelta(days=day, seconds=i)
            assert store.reserve_licensed("brave", False, ts, now, 1000, 0)
        assert not store.reserve_licensed("brave", False, ts, now, 1000, 0)
    assert not store.reserve_licensed("brave", False, ts + timedelta(days=1), now, 1000, 0)
    for day in range(25):
        for i in range(10):
            ts = now + timedelta(days=day, seconds=i)
            assert store.reserve_licensed("tavily", False, ts, now, 1000, 0)
        assert not store.reserve_licensed("tavily", False, ts, now, 1000, 0)
    assert not store.reserve_licensed("tavily", False, ts + timedelta(days=1), now, 1000, 0)
    assert store.reserve_licensed("tavily", False, datetime(2027, 1, 1, tzinfo=timezone.utc), now, 1000, 0)
    assert store.reserve_licensed("serper", True, now, now, 1000, 1)
    assert not store.reserve_licensed("serper", True, now + timedelta(days=35), now, 1000, 1)
