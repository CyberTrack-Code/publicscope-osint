import asyncio
from datetime import datetime, timedelta, timezone
from hashlib import sha256
from pathlib import Path

import pytest

from engine import discovery as module
from engine.ai_strategist import deterministic_plan
from engine.capture import Draft, approve
from engine.discovery import Discovery, Job
from engine.deduction import parcel_signal
from engine.models import EvidenceField, Observation, Record, ResearchRequest, Source
from engine.registries import batch
from engine.snapshots import DBPR_ROOT, Manifest, Row
from engine.storage import Storage

FIXTURE = Path(__file__).parent / "fixtures" / "discovery.json"


def official(provider, key):
    return Source(provider=provider, record_id=key, url=f"https://example.gov/{key}", kind="official",
                  retrieved_at=datetime.now(timezone.utc))


def artifact(unit, layout, url, *, member=None):
    now = datetime.now(timezone.utc)
    return Manifest(unit=unit, layout=layout, artifact_url=url, retrieved_at=now, expires_at=now + timedelta(days=2),
                    publication=now.date(), sha256=sha256(unit.encode()).hexdigest(), bytes=1, row_limit=10,
                    public_distribution_confirmed=True, member=member)


def fact(section, label, value):
    return EvidenceField(section=section, label=label, value=value)


def test_research_live_sweep_uses_applicable_connectors_and_local_units(tmp_path):
    store = Storage(tmp_path)
    for file_name in ("lic08el.csv", "lic48auc.csv"):
        store.import_snapshot(artifact("dbpr:" + file_name, "dbpr-license-v1", DBPR_ROOT + file_name),
                              [Row("TEST123", "Licensee", "Alex Fable", "Boynton Beach", locator="CSV record 1")])
    discovery = Discovery(None, store, FIXTURE)
    query, place, plan = deterministic_plan(ResearchRequest(query="Alex Fable In Boynton Beach", mode="live"))
    prepared = discovery.prepare(query, place=place, research=plan)
    run = discovery.plans[prepared["id"]]
    providers = [job.provider for job in discovery._research_jobs(run)]
    assert {"parcel", "palm-beach-parcel", "npi", "fec", "sec", "court", "gdelt", "github", "orcid", "wikipedia", "wikidata"} <= set(providers)
    assert not {"dbpr", "dev", "brave"} & set(providers)
    receipts, coverage = discovery._local_sweep(run)
    assert len(receipts) == 1 and len([row for row in coverage if row.status == "cached" and row.count == 1]) == 1
    assert all(item.facts[0].source.record_id == "TEST123" for item in receipts)


def test_address_and_trust_pivots_are_cited_and_never_enter_resolution(monkeypatch, tmp_path):
    store = Storage(tmp_path)
    sunbiz = artifact("sunbiz:0", "sunbiz-corporate-1440", "https://sftp.floridados.gov/doc/quarterly/cor/cordata0.zip",
                      member="cordata0.txt")
    symbols = ("SW", "FABLE", "ST")
    store.import_snapshot(sunbiz, [
        Row("L12345678900", "Sunbiz entity", "Fable Holdings LLC", "Boynton Beach", locator="Corporate record 2",
            street_key=("boynton beach", "33435", ("123", *symbols))),
        Row("L12345678900", "Registered agent", "Jordan Example", locator="Corporate record 2, registered agent",
            organization="Fable Holdings LLC"),
    ])
    sales = artifact("dor:12099:sdf", "dor-public-sdf-v1", "https://www.floridarevenue.com/property/public-sales.csv")
    store.import_snapshot(sales, [Row("P1", "Reported sale", "", county="Palm Beach", locator="SDF record 2",
                                     context={"sale_month": "2022-06", "instrument": "SYNTH123"})])
    county_source = "Palm Beach County Property Appraiser"
    record = Record(key="P1", name="Fable Holdings LLC", subject_kind="organization", city="Boynton Beach", county="Palm Beach",
                    state="FL", zip_code="33435", address_kind="parcel", address="123 Southwest Fable Street",
                    source=official(county_source, "P1"), fields=(
                        fact("properties", "Parcel ID", "P1"), fact("properties", "Owner on tax roll", "Fable Holdings LLC"),
                        fact("properties", "Subdivision / plat", "Fable Heights"),
                        fact("addresses", "Owner mailing address on roll", "456 Orchid Lane, Boynton Beach, FL, 33435"),
                        fact("properties", "Latest deed instrument", "SYNTH123")))
    dbpr = Record(key="D1", name="Jordan Example", city=record.city, state="FL", zip_code=record.zip_code,
                  address="123 SW FABLE ST", address_kind="mailing", source=official("Florida DBPR", "D1"),
                  fields=(fact("licenses", "DBPR license number", "D1"),))
    store.import_snapshot(artifact("dbpr:RE_rgn8.csv", "dbpr-license-v1", DBPR_ROOT + "RE_rgn8.csv"), [
        Row("D1", "Real estate licensee", dbpr.name, dbpr.city, locator="CSV record 1",
            street_key=("boynton beach", "33435", ("123", *symbols))),
        Row("D2", "Real estate licensee", dbpr.name, dbpr.city, locator="CSV record 2",
            street_key=("boynton beach", "33435", ("123", *symbols, "APT", "2"))),
    ])
    npi = dbpr.model_copy(update={"key": "N1", "source": official("CMS NPI Registry", "N1"), "address_kind": "business",
                                 "fields": (fact("licenses", "National Provider Identifier", "N1"),)})
    neighbor = Record(key="P2", name="P2", subject_kind="parcel", source=official(county_source, "P2"), fields=(
        fact("properties", "Parcel ID", "P2"), fact("properties", "Situs street name", "SW FABLE ST"),
        fact("properties", "Subdivision / plat", "Fable Heights"), fact("properties", "Deed year", "2022")))
    scheduled = set()

    async def seed():
        return batch([Observation(record, "parcel situs", 1, record.key)])

    async def local_npi(_client, city, zip_code, street_keys):
        scheduled.add("CMS")
        assert (city, zip_code, street_keys) == (record.city, record.zip_code, {("123", *symbols)})
        return batch([Observation(npi, "practice", 2, npi.key)])

    async def same_street(_client, county, city, street):
        scheduled.add("street")
        assert (county, city, street) == (record.county, record.city, "SW FABLE ST")
        return batch([Observation(neighbor, "parcel context", 2, neighbor.key)])

    async def same_subdivision(_client, fips, subdivision):
        scheduled.add("subdivision")
        assert (fips, subdivision) == ("12099", "Fable Heights")
        return batch([Observation(neighbor, "subdivision context", 2, neighbor.key)])

    discovery = Discovery(None, store, FIXTURE)
    monkeypatch.setattr(discovery, "_research_jobs", lambda _: [Job("palm-beach-parcel", seed)])
    monkeypatch.setattr(discovery, "_pivot_jobs", lambda *_: [])
    monkeypatch.setattr(module, "npi_street_context", local_npi)
    monkeypatch.setattr(module, "same_street_parcels", same_street)
    monkeypatch.setattr(module, "subdivision_parcels", same_subdivision)
    query, place, plan = deterministic_plan(ResearchRequest(query="Fable Holdings LLC In Boynton Beach", mode="live"))
    result = asyncio.run(discovery.run(discovery.prepare(query, place=place, research=plan)["id"]))
    assert {"CMS", "street", "subdivision"} == scheduled
    card, = result.candidates
    context, = card.parcel_context
    assert all(fact.record_key == "P1" for fact in card.facts)
    assert "mailing fields differ" in context.signals[0].value
    assert {fact.source.record_id for row in context.address_records for fact in row.facts} == {"D1", "N1", "L12345678900"}
    assert {fact.value for row in context.nearby for fact in row.facts} >= {"P2", "SW FABLE ST", "Fable Heights", "2022"}
    assert all(fact.weight == 0 for row in [*context.nearby, *context.address_records] for fact in row.facts)
    assert len(context.entity_records) == 2 and any("Trustee" in link.label for link in context.links)
    assert any(fact.label == "Clerk instrument" and fact.value == "SYNTH123" for fact in context.deed_records[0].facts)
    assert "123+Southwest+Fable+Street" in result.parcel_links["P1"][0].url
    assert all(line.evidence[0].source.record_id == "P1" for line in card.intelligence)
    restored = store.read_discovery(result.id)
    assert not restored.parcel_links
    assert "123 Southwest Fable Street" not in restored.model_dump_json()
    assert "456 Orchid Lane" not in restored.model_dump_json()
    store.revoke_snapshot("sunbiz", "L12345678900")
    refreshed = store.read_discovery(result.id).candidates[0].parcel_context[0]
    assert not refreshed.entity_records
    assert {item.snapshot_unit for item in refreshed.address_records if item.snapshot_unit} == {"dbpr:RE_rgn8.csv"}

    unknown = record.model_copy(update={"fields": (fact("properties", "Parcel ID", "P1"),)})
    assert parcel_signal(unknown) is None
    negative = unknown.model_copy(update={"fields": (*unknown.fields, fact("properties", "Homestead flag on roll", "N"))})
    assert parcel_signal(negative) == "Publisher reports a negative homestead flag"


def test_signed_out_video_field_capture_accepts_exact_receipts_and_rejects_comment_urls():
    draft = Draft(url="https://www.youtube.com/watch?v=abc123ABC_X", record_id="abc123ABC_X", observed_public=True,
                  field="Public video title", value="Restoring a sailboat #BoatRepair", publisher_date="2025-06")
    assert approve(draft)["value"] == draft.value
    with pytest.raises(ValueError):
        approve(draft.model_copy(update={"url": draft.url + "&lc=comment"}))
    with pytest.raises(ValueError):
        approve(draft.model_copy(update={"url": "https://www.youtube.com/hashtag/BoatRepair", "record_id": "BoatRepair"}))
