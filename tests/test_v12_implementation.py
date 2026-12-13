from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from datetime import date, datetime, timezone
from random import Random

import pytest

from engine.capture import Draft, approve
from engine.geography import DATA, locality
from engine.models import Observation, Record, SmartSearch, Source
from engine.model_provider import openai_configured, openai_model
from engine.postal_address import AddressWindow, unit_conflicts
from engine.resolve import discard_address_windows, identity_pair, paired_components, phonetic_surname
from engine.storage import Storage


def test_county_zip_sweep_and_unverified_fallback():
    rng = Random(33498)
    for fips in sorted(DATA["counties"]):
        choices = [zip5 for zip5, counties in DATA["postal_counties"].items() if fips in counties]
        place = locality(SmartSearch(zip_code=rng.choice(choices), county=fips, state="FL"))
        assert place.fips == fips and place.county_options
    west = locality(SmartSearch(city="West Boca", zip_code="33498", state="FL"))
    assert west.fips == "12099" and west.neighborhood == "West Boca"
    fallback = locality(SmartSearch(zip_code="34997", state="FL"))
    assert fallback.zip_code == "34997"
    assert DATA["active_usps_inventory_verified"] is False
    print("V12-G1 fixture: 67/67 county-scoped Census ZIP samples with seed 33498; 33498 Palm Beach; USPS denominator unverified.")


def test_unit_veto_blocks_shared_authority_and_does_not_emit_address():
    left = AddressWindow("123 North Example Street Apartment 01-B", "33131", date(2026, 1, 1), date(2026, 6, 1))
    different = replace(left, line="123 N Example ST APT 02-B")
    assert unit_conflicts(left, different)
    assert not unit_conflicts(left, replace(different, valid_from=date(2026, 6, 2), valid_to=date(2026, 7, 2)))
    assert not unit_conflicts(left, replace(different, line="123 N Example ST # 02-B"))
    assert not unit_conflicts(left, replace(different, line="123 N Example ST STE 02-B"))
    assert not unit_conflicts(left, replace(different, line="123 N Example ST BLDG 2 APT 02-B"))
    assert phonetic_surname("Smith", "Schmidt")
    source = Source(provider="Synthetic", url="https://example.org/record", retrieved_at=datetime.now(timezone.utc),
                    kind="official")
    a = Observation(Record(key="a", source=source, name="Thomas A. Example"), "license", 1, "a", authority=("test", "1"))
    b = replace(a, record=a.record.model_copy(update={"key": "b"}), lineage="b")
    assert identity_pair(a, b)
    veto, other = discard_address_windows([replace(a, address_window=left), replace(b, address_window=different)])
    assert not identity_pair(veto, other) and sorted(map(len, paired_components([other, veto]))) == [1, 1]
    assert veto.address_window is None and other.address_window is None
    print("V12-G3 fixture: Pub 28 unit conflict defeats shared authority; unknown unit, differing designator/building and move do not corroborate.")


def test_operator_hub_observation_has_no_identity_authority():
    record = approve(Draft(url="https://www.snapchat.com/add/sample-user", hub_url="https://sample.carrd.co/",
                           observed_public=True))
    assert record["canonical_key"] == "Snapchat:sample-user"
    assert record["relationship"] == "operator-observed outbound link"
    with pytest.raises(ValueError):
        approve(Draft(url="https://www.snapchat.com/add/sample-user", hub_url="https://linktr.ee.evil.example/sample",
                      observed_public=True))
    with pytest.raises(ValueError):
        approve(Draft(url="https://www.linkedin.com/in/sample?redirect=https://evil.example", observed_public=True))


def test_local_shelf_and_atomic_open_ceiling(tmp_path):
    desk = Storage(tmp_path)
    desk.desk_searches("recent", "33498 West Boca")
    desk.desk_searches("bookmark", "33498 West Boca")
    desk.desk_searches("recent", "33498 West Boca")
    assert desk.desk_searches("list")[0]["bookmarked"]
    assert desk.desk_searches("purge") == []
    with ThreadPoolExecutor(8) as pool:
        assert sum(pool.map(desk.reserve_social_open, ["a"] * 16 + ["b"] * 16 + ["c"] * 16)) == 24


def test_openai_configuration_uses_current_process_environment(monkeypatch):
    monkeypatch.delenv("PUBLICSCOPE_OPENAI_MODEL", raising=False)
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    assert openai_model() == "gpt-6.1-terra" and not openai_configured()
    monkeypatch.setenv("PUBLICSCOPE_OPENAI_MODEL", "gpt-6.1-terra-2026-10-28")
    assert openai_model() == "gpt-6.1-terra-2026-10-28"
    monkeypatch.setenv("PUBLICSCOPE_OPENAI_MODEL", "unrecognized model text")
    assert openai_model() == "gpt-6.1-terra"
