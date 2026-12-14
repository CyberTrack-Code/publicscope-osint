import asyncio
import json

import httpx
import pytest
from fastapi.testclient import TestClient

from engine.deduction import MAX_COMPARISONS, MAX_EVENTS, MAX_RECORDS_PER_CARD, MAX_THREADS, event_date
from engine.geography import DATA, DOR_COUNTIES, locality
from engine.main import create_app
from engine.models import SmartSearch
from engine.registries import COUNTY_LAYERS, COUNTY_PORTALS, county_parcels, smart_parcels
from engine.transport import RegistryClient

TOKEN = "e" * 48
HEADERS = {"X-PublicScope-Internal": TOKEN}
POLK = {"first_name": "Cora", "last_name": "Meridian", "city": "Lakeland", "zip_code": "33801"}


def search(workstation, terms):
    preview = workstation.post("/smart-plan", headers=HEADERS, json=terms)
    assert preview.status_code == 200, preview.text
    run_id = preview.json()["id"]
    response = workstation.post("/search-stream", headers=HEADERS,
                                json={"run_id": run_id, "owner_token": preview.json()["owner_token"]})
    assert response.status_code == 200
    events = [(lines[0].removeprefix("event: "), json.loads(lines[1].removeprefix("data: ")))
              for frame in response.text.strip().split("\n\n") if (lines := frame.splitlines()[-2:])]
    assert events[-1][0] == "result", events[-1]
    return events[-1][1], events


def test_all_counties_and_neighborhood_scope():
    assert len(DATA["counties"]) == len(DOR_COUNTIES) == 67
    for fips, name in DATA["counties"].items():
        for identifier in (fips, fips[-3:], name):
            place = locality(SmartSearch(last_name="Examplefern", county=identifier))
            assert (place.fips, place.county, place.state) == (fips, name, "FL")
    south = locality(SmartSearch(last_name="Examplefern", locality="South Beach, FL"))
    assert (south.name, south.neighborhood, south.fips) == ("Miami Beach", "South Beach", "12086")
    wynwood = locality(SmartSearch(last_name="Examplefern", locality="Wynwood, FL"))
    assert (wynwood.name, wynwood.neighborhood) == ("Miami", "Wynwood")
    assert locality(SmartSearch(last_name="Examplefern", city="St. Pete")).fips == "12103"
    with pytest.raises(ValueError):
        locality(SmartSearch(last_name="Examplefern", city="South Beach", county="Broward"))
    print("All 67 county names, full and short FIPS codes, city aliases and jurisdiction conflicts passed")


@pytest.mark.parametrize("fips", sorted(COUNTY_PORTALS))
def test_statewide_property_dispatch_uses_official_county_code(fips):
    query = SmartSearch(last_name="Examplefern", county=fips, mode="live")
    place = locality(query)
    calls = []
    async def run():
        def reply(request):
            calls.append(request)
            if request.url.path == "/robots.txt":
                return httpx.Response(200, text="User-agent: *\nAllow: /")
            assert f"CO_NO={DOR_COUNTIES[place.county.casefold().replace('-', ' ')]}" in request.url.params["where"]
            assert request.url.params["returnGeometry"] == "true"
            assert request.url.params["outSR"] == "4326"
            return httpx.Response(200, json={"features": []})
        client = RegistryClient(transport=httpx.MockTransport(reply))
        try:
            result = await smart_parcels(client, query, place)
            assert result.status == "empty"
        finally:
            await client.close()
    asyncio.run(run())
    assert len(calls) == 2


@pytest.mark.parametrize("fips", sorted(COUNTY_LAYERS))
def test_county_gis_primary_receipt(fips):
    query = SmartSearch(last_name="Examplefern", county=fips)
    place = locality(query)
    layer = COUNTY_LAYERS[fips]
    def reply(request):
        if request.url.path == "/robots.txt":
            return httpx.Response(404)
        assert layer.owners[0] in request.url.params["where"]
        assert request.url.params["outFields"].split(",")[0] == layer.object_id
        attributes = {layer.object_id: 170, layer.parcel: "SAMPLE-1", layer.owners[0]: "EXAMPLEFERN, TESS",
                      layer.street[-1]: "EXAMPLE WAY", layer.mailing[0]: "PO BOX 100"}
        features = [attributes]
        if layer.protected:
            features.extend(({**attributes, layer.object_id: 171},
                             {**attributes, layer.object_id: 172, layer.protected: "Y"}))
            attributes[layer.protected] = None
        return httpx.Response(200, json={"features": [{"attributes": row} for row in features]})
    async def run():
        client = RegistryClient(transport=httpx.MockTransport(reply))
        try:
            result = await county_parcels(client, query, place)
            row, = result.observations
            assert row.role == "parcel situs" and row.record.address == "EXAMPLE WAY"
            assert row.record.source.url.endswith("/170?f=json")
            assert row.record.source.retrieval_url and row.record.source.response_sha256
            assert any(field.label == "Owner mailing address on roll" for field in row.record.fields)
        finally:
            await client.close()
    asyncio.run(run())


def test_four_stages_timeline_conflicts_and_export_parity(tmp_path, monkeypatch):
    async def no_network(*args, **kwargs):
        raise AssertionError("Offline investigation attempted a network lookup")
    monkeypatch.setattr(RegistryClient, "get", no_network)
    with TestClient(create_app(tmp_path, TOKEN, worker_host="testserver")) as workstation:
        result, events = search(workstation, POLK)
        phases = ("Observe", "Hypothesize", "Cross-Examine", "Reconstruct")
        assert tuple(data["stage"] for name, data in events if name == "progress" and data["stage"] in phases) == phases
        card = next(card for card in result["candidates"] if {"PK-L-17", "PK-F-17"} <= {
            fact["record_key"] for fact in card["facts"]})
        keys = {fact["record_key"] for fact in card["facts"]}
        assert {"PK-L-17", "PK-F-17", "PK-D-17"} <= keys
        assert "PK-A-17" not in keys
        assert {"PK-P-20", "PK-L-43"}.isdisjoint(keys)
        case = card["deduction"]
        assert case["confidence"] == "abstained ambiguous"
        assert {"conflict", "address", "confirmed"} <= {thread["kind"] for thread in case["threads"]}
        ids = {pin["id"] for pin in case["pins"]}
        assert len(case["timeline"]) <= MAX_EVENTS and len(case["threads"]) <= MAX_THREADS
        assert MAX_RECORDS_PER_CARD == 12 and MAX_COMPARISONS == 48
        assert all({thread["left"], thread["right"]} <= ids for thread in case["threads"])
        dates = [event["date"] for event in case["timeline"]]
        assert dates == sorted(dates)
        assert {"2020-02-17", "2023-02-17", "2024-06-03", "2025-06-23"} <= set(dates)
        assert "2021-04-09" not in dates
        assert len(case["next_moves"]) == 2
        assert case["next_moves"][0]["query"] == {"full_name": "Mila Examplefern"}
        records = {(fact["record_key"], fact["label"], fact["source"]["url"], fact["source"]["retrieved_at"])
                   for candidate in result["candidates"] for fact in candidate["facts"]}
        for group in (*case["timeline"], *case["threads"], *case["narrative"]):
            for fact in group["evidence"]:
                assert (fact["record_key"], fact["label"], fact["source"]["url"], fact["source"]["retrieved_at"]) in records
        args = {"entity_id": card["id"]}
        dossier = workstation.post("/dossier", headers=HEADERS, json={**args, "format": "json"}).json()
        assert dossier["candidate"]["deduction"] == case
        markdown = workstation.post("/dossier", headers=HEADERS, json={**args, "format": "md"}).text
        assert all(title in markdown for title in ("Chronological timeline", "Deductive case narrative", "Investigative next moves"))
        assert "<https://publicscope-fixture.invalid/polk-parcel/PK-P-20>" in markdown
        snapshot = workstation.post("/discovery-read", headers=HEADERS, json={"run_id": result["id"]})
        assert snapshot.json()["candidates"] == result["candidates"]
        assert workstation.post("/photo-evidence", json=args).status_code == 403
    print("Four stages, isolated same-name veto, chronological record dates, and sourced case parity across SSE, SQLite, JSON and Markdown passed")


def test_neighborhood_scope_and_federal_sources_are_independent_replay(tmp_path):
    with TestClient(create_app(tmp_path, TOKEN, worker_host="testserver")) as workstation:
        terms = {"first_name": "Elin", "city": "Brickell", "zip_code": "33131"}
        result, _ = search(workstation, terms)
        assert len(result["candidates"]) == 4
        assert all(card["records"] == 1 for card in result["candidates"])
        assert {row["provider"] for row in result["coverage"] if row["status"] == "fixture"} == {
            "FAA Airmen", "FAA Aircraft", "FCC ULS", "Miami-Dade County Property GIS",
        }


def test_partial_and_invalid_dates_preserve_precision():
    assert event_date("2017") == ("2017", "year")
    assert event_date("2018-04") == ("2018-04", "month")
    assert event_date("2020-02-29T11:59:59Z") == ("2020-02-29", "day")
    assert event_date("2021-02-29") is None and event_date("01/02/03") is None
