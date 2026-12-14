import asyncio
import hashlib
import io
import time
import zipfile
from datetime import datetime, timedelta, timezone
from email.utils import format_datetime
from functools import partial

import httpx
import pytest
from fastapi.testclient import TestClient

from engine import main
from engine.bootstrap import Bootstrap
from engine.snapshots import (DBPR_AUTO, DBPR_REGIONAL, DBPR_ROOT, SnapshotQuery, bootstrap_artifacts, bootstrap_manifests,
                              faa_airmen_artifact, read_artifact)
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
        deadline = time.monotonic() + 12
        while True:
            receipt = client.post("/bootstrap-status", json={}, headers=HEADERS).json()
            if receipt["active_snapshots"] or time.monotonic() >= deadline:
                break
            time.sleep(.05)
        assert receipt["active_snapshots"] == 1, receipt["sources"][0]["sync"]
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


def test_bootstrap_waits_for_the_publisher_quota_when_a_windows_timer_wakes_early(tmp_path):
    store = Storage(tmp_path)
    start = time.time()
    clock = start
    attempts = []

    def publisher(request):
        attempts.append((request.url.path, clock))
        if request.url.path == "/robots.txt":
            return httpx.Response(200, text="User-agent: *\nAllow: /sto/file_download/extracts/")
        return httpx.Response(200, content=PUBLIC_LICENSE, headers={
            "Content-Type": "text/csv", "Last-Modified": format_datetime(datetime.now(timezone.utc), usegmt=True)})

    async def early_sleep(seconds):
        nonlocal clock
        clock += max(0, seconds - .01)

    async def exercise():
        client = RegistryClient(quota=store, transport=httpx.MockTransport(publisher), sleep=early_sleep,
                                wall=lambda: clock, steady=lambda: clock - start)
        worker = Bootstrap(store, client, asyncio.Lock(), artifacts=only_dbpr)
        try:
            await worker.sync()
            assert (await worker.status())["active_snapshots"] == 1
        finally:
            await client.close()

    asyncio.run(exercise())
    assert len(attempts) == 2 and attempts[1][1] - attempts[0][1] >= 1


def zipped(member, text):
    data = io.BytesIO()
    with zipfile.ZipFile(data, "w") as archive:
        archive.writestr(member, text)
    return data.getvalue()


@pytest.mark.parametrize("status", [404, 429])
def test_airmen_month_rollover_uses_the_previous_public_archive_only_when_absent(tmp_path, status):
    store = Storage(tmp_path)
    current = datetime.now(timezone.utc)
    previous_month = current.date().replace(day=1) - timedelta(days=1)
    previous = faa_airmen_artifact(previous_month)
    primary = faa_airmen_artifact(current.date())
    access = []
    archive = io.BytesIO()
    with zipfile.ZipFile(archive, "w") as file:
        for index, member in enumerate(("PILOT_BASIC.csv", "NONPILOT_BASIC.csv")):
            file.writestr(member, "UNIQUE ID,FIRST & MIDDLE NAME,LAST NAME & SUFFIX,CITY,STATE\n"
                          f"A123456{index},Ariadne,Syncsample,MIAMI,FL\n")

    def publisher(request):
        if request.url.path == "/robots.txt":
            return httpx.Response(200, text="User-agent: *\nAllow: /database/")
        access.append(str(request.url))
        if str(request.url) == primary.url:
            return httpx.Response(status)
        assert str(request.url) == previous.url and status == 404
        return httpx.Response(200, content=archive.getvalue(), headers={
            "Content-Type": "application/zip", "Last-Modified": format_datetime(current, usegmt=True)})

    async def exercise():
        async def no_delay(_):
            pass
        client = RegistryClient(transport=httpx.MockTransport(publisher), sleep=no_delay)
        worker = Bootstrap(store, client, asyncio.Lock(), artifacts=lambda _: (primary,))
        try:
            await worker.sync()
            source = next(row for row in (await worker.status())["sources"] if row["key"] == "faa-airmen")
            assert source["active_snapshots"] == (2 if status == 404 else 0)
            assert source["sync"] == ({"active": 2} if status == 404 else {"rate-limited": 2})
        finally:
            await client.close()

    asyncio.run(exercise())
    assert access == ([primary.url, previous.url] if status == 404 else [primary.url])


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
