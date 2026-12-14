import asyncio
import hashlib
import io
import time
import zipfile
from datetime import datetime, timezone
from email.utils import format_datetime
from functools import partial

import httpx
import pytest
from fastapi.testclient import TestClient

from engine import main
from engine.bootstrap import Bootstrap
from engine.snapshots import DBPR_AUTO, DBPR_REGIONAL, DBPR_ROOT, SnapshotQuery, bootstrap_artifacts, bootstrap_manifests, read_artifact
from engine.discovery import Discovery
from engine.main import DISCOVERY_FIXTURE
from engine.models import SmartSearch
from engine.storage import Storage
from engine.transport import Page, RegistryClient


DBPR_URL = DBPR_ROOT + "lic48auc.csv"
TOKEN = "b" * 64
HEADERS = {"Host": "127.0.0.1:4320", "X-PublicScope-Internal": TOKEN}
PUBLIC_LICENSE = b'25,RE,"SYNCSAMPLE, ARIADNE",,,,,,BOYNTON BEACH,FL,33435,,BK543,A,,,01/01/2020,01/01/2028,,,BK543,\n'


def only_dbpr(today):
    return [spec for spec in bootstrap_artifacts(today) if spec.url == DBPR_URL]


def test_dbpr_auto_catalog_uses_the_construction_licensee_release():
    specs = bootstrap_artifacts(datetime.now(timezone.utc).date())
    urls = {spec.url for spec in specs}
    assert DBPR_ROOT + "CONSTRUCTIONLICENSE_1.csv" in urls
    assert DBPR_ROOT + "cilb_certified.csv" not in urls
    assert DBPR_ROOT + "cilb_registered.csv" not in urls
    assert set(DBPR_REGIONAL) | {"COSMETOLOGYLICENSE_1.csv", "lic03bb.csv", "lic38cam.csv", "lic08el.csv", "lic48auc.csv"} <= DBPR_AUTO


def test_every_dbpr_release_syncs_and_local_fts_searches_boca_across_regions(tmp_path):
    store = Storage(tmp_path)
    urls = set()

    def publisher(request):
        if request.url.path == "/robots.txt":
            return httpx.Response(200, text="User-agent: *\nAllow: /sto/file_download/extracts/")
        filename = request.url.path.rsplit("/", 1)[1]
        urls.add(filename)
        city = b"BOCA RATON" if filename in {"RE_rgn8.csv", "COSMETOLOGYLICENSE_1.csv"} else b"MIAMI"
        state = b"GA" if filename == "RE_rgn14.csv" else b"FL"
        row = PUBLIC_LICENSE.replace(b"BOYNTON BEACH,FL", city + b"," + state)
        return httpx.Response(200, content=row, headers={
            "Content-Type": "text/csv", "Last-Modified": format_datetime(datetime.now(timezone.utc), usegmt=True),
        })

    async def no_delay(_):
        pass

    async def sync():
        client = RegistryClient(transport=httpx.MockTransport(publisher), sleep=no_delay)
        worker = Bootstrap(store, client, asyncio.Lock(), artifacts=lambda today: [
            spec for spec in bootstrap_artifacts(today) if spec.url.startswith(DBPR_ROOT)])
        try:
            await worker.sync()
            assert (await worker.status())["sources"][0]["active_snapshots"] == len(DBPR_AUTO)
        finally:
            await client.close()

    asyncio.run(sync())
    assert urls == DBPR_AUTO
    terms = SnapshotQuery(text="Ariadne Syncsample", city="Boca Raton")
    units = tuple(f"dbpr:{name}" for name in DBPR_AUTO)
    assert {row["source"]["unit"] for row in store.search_snapshots(terms, units=units)} == {
        "dbpr:RE_rgn8.csv", "dbpr:COSMETOLOGYLICENSE_1.csv"}
    discovery = Discovery(None, store, DISCOVERY_FIXTURE)
    plan = discovery.prepare(SmartSearch(full_name=terms.text, city=terms.city, state="FL", mode="live"))
    matches, receipts = discovery._local_sweep(discovery.plans[plan["id"]])
    assert len(matches) == 2
    assert len([row for row in receipts if row.status == "cached"]) == 1


def test_workstation_starts_bootstrap_and_searches_index_without_upload(tmp_path, monkeypatch):
    calls = []

    def publisher(request):
        calls.append(str(request.url))
        if request.url.path == "/robots.txt":
            return httpx.Response(200, text="User-agent: *\nAllow: /sto/file_download/extracts/")
        assert str(request.url) == DBPR_URL
        return httpx.Response(200, content=PUBLIC_LICENSE, headers={
            "Content-Type": "text/csv", "Last-Modified": format_datetime(datetime.now(timezone.utc), usegmt=True),
        })

    monkeypatch.setattr(main, "RegistryClient", partial(RegistryClient, transport=httpx.MockTransport(publisher)))
    monkeypatch.setattr(main, "Bootstrap", partial(Bootstrap, artifacts=only_dbpr))
    app = main.create_app(tmp_path, TOKEN, bootstrap_enabled=True)
    with TestClient(app) as client:
        assert client.post("/bootstrap-status", json={}, headers={"Host": "127.0.0.1:4320"}).status_code == 403
        for _ in range(150):
            receipt = client.post("/bootstrap-status", json={}, headers=HEADERS).json()
            if receipt["active_snapshots"]:
                break
            time.sleep(.02)
        assert receipt["active_snapshots"] == 1
        assert len({item["key"] for item in receipt["sources"]}) == 17
        assert calls == ["https://www2.myfloridalicense.com/robots.txt", DBPR_URL]
        rows = client.post("/snapshot-search", json={"text": "Ariadne Syncsample"}, headers=HEADERS).json()
        assert [row["publisher_id"] for row in rows] == ["BK543"]
        assert rows[0]["source"]["artifact_url"] == DBPR_URL
        assert rows[0]["source"]["provenance"] == "automatic_public_artifact"
        assert rows[0]["source"]["sha256"] == hashlib.sha256(PUBLIC_LICENSE).hexdigest()
        assert client.post("/purge", json={"confirm": True}, headers=HEADERS).status_code == 200
        status = client.post("/bootstrap-status", json={}, headers=HEADERS).json()
        assert status["paused"] and not status["active_snapshots"]
        assert client.post("/bootstrap-now", json={"url": DBPR_URL}, headers=HEADERS).status_code == 422


def test_robots_denial_initializes_source_state_without_fabricated_records(tmp_path):
    store = Storage(tmp_path)
    calls = []

    def publisher(request):
        calls.append(request.url.path)
        assert request.url.path == "/robots.txt"
        return httpx.Response(200, text="User-agent: *\nDisallow: /sto/")

    async def exercise():
        client = RegistryClient(quota=store, transport=httpx.MockTransport(publisher))
        worker = Bootstrap(store, client, asyncio.Lock(), artifacts=only_dbpr)
        try:
            assert worker.start() and not worker.start()
            await worker.task
            status = await worker.status()
            assert not status["active_snapshots"]
            assert status["sources"][0]["sync"] == {"blocked": 1}
            await worker.sync()
            assert calls == ["/robots.txt"]
        finally:
            await worker.close()
            await client.close()

    asyncio.run(exercise())


def zipped(member, text):
    data = io.BytesIO()
    with zipfile.ZipFile(data, "w") as archive:
        archive.writestr(member, text)
    return data.getvalue()


@pytest.mark.parametrize(("layout", "member", "body", "reference"), [
    ("faa-aircraft-master", "MASTER.txt",
     "N-NUMBER,NAME,CITY,STATE,STREET\n123AB,EXAMPLE AIR LLC,MIAMI,FL,123 PRIVATE STREET\n"
     "999,WITHHELD,MIAMI,FL,REDACTED\n", "N123AB"),
    ("faa-airmen-basic", "PILOT_BASIC.csv",
     "UNIQUE ID,FIRST & MIDDLE NAME,LAST NAME & SUFFIX,CITY,STATE,MEDICAL CLASS\n"
     "A1234567,Ariadne L,Syncsample,MIAMI,FL,3\n", "A1234567"),
    ("fcc-uls-amateur-en", "EN.dat",
     "|".join(("EN", "1234", "", "", "K1ABC", "L", "", "ARIADNE SYNCSAMPLE", "", "", "", "",
               "5555555555", "", "", "123 PRIVATE STREET", "MIAMI", "FL", "", "", "", "", "")) + "\n", "K1ABC"),
])
def test_releasable_archives_are_checked_and_index_only_selected_fields(tmp_path, layout, member, body, reference):
    now = datetime.now(timezone.utc)
    spec = next(item for item in bootstrap_artifacts(now.date()) if item.layout == layout)
    data = zipped(member, body)
    page = Page(spec.url, now, b"", 200, "application/zip", format_datetime(now, usegmt=True),
                len(data), hashlib.sha256(data).hexdigest())
    manifest = next(item for item in bootstrap_manifests(spec, page) if item.member == member)
    storage = Storage(tmp_path)
    storage.import_snapshot(manifest, read_artifact(io.BytesIO(data), manifest), automatic_policy=spec.policy_url)
    inventory, _ = storage.bootstrap_inventory()
    assert inventory[manifest.unit][1]["member"] == member
    with storage.connect() as db:
        assert db.execute("SELECT publisher_id, city, context FROM official_record").fetchall() == [(reference, "MIAMI", "{}")]
    with pytest.raises(ValueError, match="SHA-256"):
        list(read_artifact(io.BytesIO(data[:-1] + b"x"), manifest))
