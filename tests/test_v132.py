import asyncio
from datetime import datetime, timedelta, timezone
from hashlib import sha256
from io import BytesIO
from types import SimpleNamespace

import httpx
import pytest

from engine.geography import DATA, DOR_COUNTIES, county_key
from engine.licensed import licensed_tavily_rows
from engine.model_provider import TerraConnection, TerraRequest, VERIFIED_USAGE
from engine.models import Observation, Record, Source
from engine.registries import nonprofit_organizations
from engine.resolve import discovery_facts, display_person_name, identity_pair
from engine.snapshots import DBPR_ROOT, Manifest, SnapshotQuery, irs_officers, phone_digits, read_artifact
from engine.storage import Storage
from engine.transport import RegistryClient, UpstreamBlocked


def manifest(data, unit, layout, url, *, count=1, **extra):
    now = datetime.now(timezone.utc)
    return Manifest(unit=unit, layout=layout, artifact_url=url, publication=now.date(),
                    retrieved_at=now, expires_at=now + timedelta(days=1), sha256=sha256(data).hexdigest(),
                    bytes=len(data), row_limit=5000, public_distribution_confirmed=True, expected_records=count,
                    approval={"authority": "Synthetic test authorization", "evidence_url": "https://example.org/approval",
                              "reviewed_on": now.date(), "fields": ["id", "name", "role", "status", "locality", "business_phone"],
                              "acquisition": True, "display": True, "local_retention": True, "local_export": True}, **extra)


@pytest.mark.parametrize("number", ["5615550199", "+1 (561) 555-0199", "1-561-555-0199", "561.555.0199", "561-555-0199"])
def test_business_phone_formats(number):
    assert phone_digits(number) == "5615550199"
    assert not phone_digits("561-555-0199 ext 3")
    assert not phone_digits("561abc5550199")


@pytest.mark.parametrize("family,host", [("mqa", "mqa-internet.doh.state.fl.us"), ("bar", "www.floridabar.org"),
                                          ("dfs", "licenseesearch.fldfs.com")])
def test_reviewed_license_and_phone_admission(tmp_path, family, host):
    data = b"License,Name,Role,State,Status,Office Phone,Protected\nABC123,DIAZ,Practitioner,FL,Active,+1 (561) 555-0199,N\n"
    columns = {"id": "License", "name": "Name", "role": "Role", "state": "State", "status": "Status", "protected": "Protected"}
    if family != "dfs":
        columns["business_phone"] = "Office Phone"
    source = manifest(data, f"{family}:license", "publisher-license-csv", f"https://{host}/fixture.csv", columns=columns)
    store = Storage(tmp_path)
    store.import_snapshot(source, read_artifact(BytesIO(data), source))
    assert store.search_snapshots(SnapshotQuery(text="ABC123", exact_id=True))[0]["source"]["artifact_url"] == source.artifact_url
    found = store.search_registry_phone("+15615550199")
    if family == "dfs":
        assert not found
    else:
        assert found[0]["phone"] == "(561) 555-0199"
        assert found[0]["phone_label"] == "Published Business / Registry Phone"
        assert found[0]["publisher_id"] == "ABC123"
        store.revoke_snapshot(source.unit, "ABC123")
        assert not store.search_registry_phone("5615550199")
        with store.connect() as db:
            assert not db.execute("SELECT rowid FROM official_phone_fts WHERE official_phone_fts MATCH ?", ("5615550199",)).fetchall()


@pytest.mark.parametrize("filename", ["COSMETOLOGYLICENSE_1.csv", "lic03bb.csv", "cilb_registered.csv", "lic38cam.csv", "RE_rgn14.csv"])
def test_dbpr_license_layout(filename):
    values = ["5", "501", "RIVERA, JANE", "", "", "", "", "", "Miami", "FL", "33101", "23",
              "AB123", "20", "", "", "", "", "", "", "AB123", ""]
    data = (";".join(values).replace("RIVERA, JANE", '"RIVERA, JANE"').replace(";", ",") + "\n").encode()
    spec = manifest(data, f"dbpr:{filename}", "dbpr-license-v1", DBPR_ROOT + filename)
    row, = list(read_artifact(BytesIO(data), spec))
    assert row.identifier == "AB123"
    assert display_person_name(row.name) == "Jane Rivera"


def test_sunbiz_dba_uses_publisher_ranges():
    data = f"{'G123456789':<12}{'Example Shop':<25}{'Example LLC':<24}\n".encode()
    spec = manifest(data, "sunbiz:dba", "sunbiz-dba-fixed", "https://sftp.floridados.gov/doc/quarterly/fic/ficdata.zip",
                    fixed_width={"width": 61, "columns": {"id": (1, 12), "name": (13, 37), "owner": (38, 61)}},
                    count=2, member="fixture.txt")
    import zipfile
    spool = BytesIO()
    with zipfile.ZipFile(spool, "w") as archive:
        archive.writestr("fixture.txt", data)
    spec = spec.model_copy(update={"bytes": len(spool.getvalue()), "sha256": sha256(spool.getvalue()).hexdigest()})
    spool.seek(0)
    assert [(row.role, row.name) for row in read_artifact(spool, spec)] == [
        ("Fictitious name", "Example Shop"), ("Registrant as filed", "Example LLC")]


def test_all_florida_roll_counties_have_validated_nal_and_sdf_layouts():
    now = datetime.now(timezone.utc)
    for fips, county in DATA["counties"].items():
        county_no = DOR_COUNTIES[county_key(county)]
        for layout, header, fields in (
                ("nal", "CO_NO,PARCEL_ID,ASMNT_YR,OWN_NAME,PHY_CITY,DOR_UC", f"{county_no},A12,{now.year},Example LLC,Miami,01"),
                ("sdf", "CO_NO,PARCEL_ID,SALE_YR,SALE_MO", f"{county_no},A12,{now.year},02")):
            data = f"{header}\n{fields}\n".encode()
            spec = manifest(data, f"dor:{fips}:{layout}", f"dor-public-{layout}-v1",
                            f"https://www.floridarevenue.com/property/{fips}.csv")
            row, = list(read_artifact(BytesIO(data), spec))
            assert row.county == county
    assert len(DATA["counties"]) == 67


def test_990_officer_keeps_filing_and_role():
    xml = b"""<Return xmlns="http://www.irs.gov/efile"><ReturnHeader><ReturnTypeCd>990</ReturnTypeCd>
    <TaxPeriodEndDt>2025-12-31</TaxPeriodEndDt><Filer><EIN>123456789</EIN><BusinessName>
    <BusinessNameLine1Txt>Example Foundation</BusinessNameLine1Txt></BusinessName><USAddress>
    <StateAbbreviationCd>FL</StateAbbreviationCd></USAddress></Filer></ReturnHeader><ReturnData><IRS990>
    <Form990PartVIISectionAGrp><PersonNm>Avery Example</PersonNm><TitleTxt>Treasurer</TitleTxt>
    <OfficerInd>1</OfficerInd></Form990PartVIISectionAGrp></IRS990></ReturnData></Return>"""
    officer, = irs_officers(xml, "202612340000000001")
    assert officer.context["ein"] == "123456789" and officer.context["tax_period"] == "2025-12-31"
    assert officer.role == "Form 990 Part VII: Treasurer"
    with pytest.raises(ValueError):
        irs_officers(b'<!DOCTYPE x [<!ENTITY x SYSTEM "file:///secret">]><x/>', officer.identifier)


def test_nonprofit_route_and_robots_default_deny():
    asyncio.run(nonprofit_probe())


async def nonprofit_probe():
    paths = []
    def handler(request):
        paths.append(request.url.path)
        if request.url.path == "/robots.txt":
            return httpx.Response(200, text="User-agent: *\nAllow: /nonprofits/api/v2/", headers={"Content-Type": "text/plain"})
        return httpx.Response(200, json={"organizations": [{"ein": 123456789, "name": "Example Foundation", "city": "Miami",
                                                            "state": "FL"}]})
    client = RegistryClient(transport=httpx.MockTransport(handler))
    try:
        with pytest.raises(UpstreamBlocked):
            await nonprofit_organizations(client, "Example Foundation", None)
        assert not paths
        result, = await nonprofit_organizations(client, "Example Foundation", lambda: True)
        assert result["source"].record_id == "123456789"
        assert paths == ["/robots.txt", "/nonprofits/api/v2/search.json"]
    finally:
        await client.close()


def test_tavily_phone_egress_and_broker_result_filter():
    allow = SimpleNamespace(written_business_phone_scope=True, fields="title-url-snippet")
    publisher = "https://www.floridabar.org/directories/test/"
    raw = [{"url": "https://www.whitepages.com/example", "content": "Office phone: 5615550199"},
           {"url": publisher, "content": "Office phone: +1 (561) 555-0199. Personal cell 561-555-0122."},
           {"url": "https://broker.example.org", "content": "Office phone: 561-555-0199."}]
    rows, phones = licensed_tavily_rows(raw, allow, phone="5615550199")
    assert [row["url"] for row in rows] == [publisher]
    assert phones == {publisher: ["(561) 555-0199"]}


def test_terra_lifecycle_only_passes_anonymous_probe(monkeypatch):
    asyncio.run(terra_probe(monkeypatch))


async def terra_probe(monkeypatch):
    calls = []
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    vault = {}
    credentials = SimpleNamespace(read=vault.get, write=lambda slot, value: vault.update({slot: dict(value)}))
    monkeypatch.setattr("engine.model_provider.terra_pins", lambda: (1, 5))
    async def probe(provider, name, instructions, signals, schema, *, probe_key):
        calls.append((provider, name, signals, schema))
        assert probe_key == "fixture-key-123"
        VERIFIED_USAGE.set((83, 12, "stop"))
        return {"order": [1, 0] if name == "publicscope_lead_order" else [0]}
    monkeypatch.setattr("engine.model_provider.model_json", probe)
    service = TerraConnection(credentials)
    assert service.status()["status"] == "missing-key"
    assert (await service.operate(TerraRequest(operation="connect", key="fixture-key-123", consent=True)))["status"] == "ready"
    assert TerraConnection(credentials).status()["status"] == "ready"
    assert calls[0][2] == ["public index lead", 0]
    ranked = await service.operate(TerraRequest(operation="synthesize", consent=True,
                                               options=["public index lead", "official record"]))
    assert ranked["order"] == [1, 0] and calls[1][2] == ["public index lead", "official record"]
    await service.operate(TerraRequest(operation="disconnect"))
    assert "key" not in vault["openai"]
    assert service.status()["status"] == "disconnected"


def test_dbpr_artifact_streams_past_legacy_ceiling(tmp_path):
    asyncio.run(artifact_probe(tmp_path))


async def artifact_probe(tmp_path):
    chunk = b"A" * 65_536
    chunks = 500
    size = len(chunk) * chunks
    digest = sha256()
    for _ in range(chunks):
        digest.update(chunk)
    spec = manifest(b"seed", "dbpr:RE_rgn14.csv", "dbpr-license-v1", DBPR_ROOT + "RE_rgn14.csv")
    spec = Manifest.model_validate({**spec.model_dump(), "bytes": size, "sha256": digest.hexdigest()})

    class Body(httpx.AsyncByteStream):
        async def __aiter__(self):
            for _ in range(chunks):
                yield chunk

    def handler(request):
        if request.url.path == "/robots.txt":
            return httpx.Response(200, text="User-agent: *\nAllow: /\n", headers={"Content-Type": "text/plain"})
        return httpx.Response(200, stream=Body(), headers={"Content-Type": "text/csv"})

    client = RegistryClient(transport=httpx.MockTransport(handler))
    try:
        with (tmp_path / "fixture.csv").open("w+b") as stream:
            page = await client.download_dbpr(spec, stream)
            assert not page.body
            actual_digest = sha256()
            while piece := stream.read(65_536):
                actual_digest.update(piece)
            assert stream.tell() == size > 30_000_000
            assert actual_digest.hexdigest() == spec.sha256
    finally:
        await client.close()


def test_natural_person_label_preserves_original_in_provenance():
    origin = Source(provider="Florida DBPR", url="https://example.org/sample", record_id="L1", kind="official",
                    retrieved_at=datetime(2026, 1, 1, tzinfo=timezone.utc))
    record = Record(key="dbpr:L1", name="RIVERA, JANE A.", city="Miami", source=origin)
    fact = next(fact for fact in discovery_facts(Observation(record, "", 1, record.key), [])
                if fact.label == "Name as reported")
    assert fact.value == "Jane A. Rivera"
    assert fact.provenance.reported_value == "RIVERA, JANE A."
    assert fact.source.record_id == "L1"
    assert display_person_name("EXAMPLE INVESTMENTS LLC") == "EXAMPLE INVESTMENTS LLC"


def test_resolver_hard_negatives_and_source_authority_controls():
    origin = Source(provider="Florida DBPR", url="https://example.org/sample", record_id="L1", kind="official",
                    retrieved_at=datetime(2026, 1, 1, tzinfo=timezone.utc))
    anchor = Record(key="license:anchor", name="RIVERA, JANE A.", city="Miami", state="FL", source=origin)
    for index in range(3000):
        other = anchor.model_copy(update={"key": f"license:{index}"})
        left = Observation(anchor, "", 1, anchor.key, authority=("dbpr", "L1"))
        right = Observation(other, "", 1, other.key, authority=("dbpr", f"L{index + 2}"))
        assert not identity_pair(left, right)
    for index in range(100):
        other = anchor.model_copy(update={"key": f"license:receipt:{index}"})
        assert identity_pair(left, Observation(other, "", 1, other.key, authority=("dbpr", "L1")))
