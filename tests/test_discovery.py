import asyncio
import json
import time
from datetime import datetime, timezone
from hashlib import sha256
from random import Random

import httpx
import pytest
from fastapi.testclient import TestClient

from engine.discovery import CAPS, Discovery, Job, Run, RunBusy
from engine.geography import DATA, LocalityError, locality
from engine.main import DISCOVERY_FIXTURE, create_app
from engine.models import SmartSearch, SparseSearch
from engine.registries import DiscoveryBatch, SEARCH_LANES, live_news, smart_fec, sparse_brave, sparse_fec, sparse_parcels
from engine.resolve import identity_pair, paired_components
from engine.storage import Storage
from engine.transport import DISPATCH, RegistryClient, UpstreamCapped, UpstreamError, UpstreamRateLimited, public_address

BOCA = SparseSearch(first_name="Bob", city="Boca Raton", county="Palm Beach", zip_code="33432")


def engine(tmp_path, client=None, *, live=False):
    return Discovery(client, Storage(tmp_path), DISCOVERY_FIXTURE, live=live)


def canonical(result):
    return (result.status, [(card.component_id, card.name, card.status, card.confidence,
                            [(f.record_key, f.label, f.value, f.source.url, f.provenance.hop) for f in card.facts],
                            [(e.label, e.target, e.target_kind) for e in card.graph]) for card in result.candidates])


def test_frozen_40_plus_20_benchmark_and_permutations(tmp_path):
    digest = sha256(DISCOVERY_FIXTURE.read_bytes()).hexdigest()
    assert digest == "b39a4e04aa046af432fdd8a10fd7bd40cff41ed700f000e131c61e6db81b06ea"
    discovery = engine(tmp_path)

    async def run():
        positives = negatives = recalled = false_merges = 0
        cohort_hits = [0, 0, 0, 0]
        for case in discovery.replay.cases:
            query = SparseSearch.model_validate(case["query"])
            prepared = discovery.prepare(query)
            result = await discovery.run(prepared["id"], fixture_case=case)
            assert result.status == case["expected_status"], case["id"]
            keys = [{f.record_key for f in card.facts if f.provenance.hop == 1} for card in result.candidates]
            if case["expected_seed"]:
                hit = any(case["expected_seed"] in group for group in keys[:5])
                cohort_hits[positives // 10] += hit
                positives += 1
                recalled += hit
            else:
                negatives += 1
                assert result.status.startswith("abstained")
            false_merges += sum(len(group) > 1 for group in keys)
            for card in result.candidates:
                links = {f.record_key for f in card.facts if f.provenance.hop < 3}
                if len(links) > 1:
                    assert case["id"] == "discoverable-00" and links == {"T00", "Filing-A10"}
                if any(f.provenance.hop == 3 for f in card.facts):
                    assert case["id"] == "discoverable-00" and card.status == "corroborated"
            for seed in (71, 99, 103, 222, None):
                rng = Random(seed)
                shuffled = {**case}
                for key in ("seed", "corroborate", "expand"):
                    shuffled[key] = list(case.get(key, []))
                    if seed is None:
                        shuffled[key].reverse()
                    else:
                        rng.shuffle(shuffled[key])
                repeat = await discovery.run(discovery.prepare(query)["id"], fixture_case=shuffled)
                assert canonical(repeat) == canonical(result), (case["id"], seed)
        assert (positives, negatives, false_merges) == (40, 20, 0)
        assert recalled >= 38
        assert all(hits >= 9 for hits in cohort_hits)
        print(f"V7-G6 frozen replay top-five recall {recalled}/40, four 10-case partitions {cohort_hits}, "
              f"abstention {negatives}/20, {false_merges} false merges across four seeds and reversal; SHA-256 {digest}")

    asyncio.run(run())


def test_alias_collisions_exclusions_and_locality_roles(tmp_path):
    assert SparseSearch(first_name=" Ａｌｅｘ  ", city="Orlando").variants() == ("Alex", "Alexander", "Alexandra")
    assert SparseSearch(first_name="Alex", city="Orlando", excluded_aliases=["Alexander"]).variants() == ("Alex", "Alexandra")
    assert locality(SparseSearch(first_name="Ana", city="Ft. Lauderdale")).fips == "12011"
    assert len(DATA["counties"]) == 67 and len(DATA["places"]) == 956
    discovery = engine(tmp_path)
    # Find a real spanning ZIP and a constituent place without baking a deliverability claim into the fixture.
    choices = [(name, z) for _, name, counties, zips in DATA["places"] for z in zips
               if len(DATA["postal_counties"].get(z, ())) > 1 and counties]
    plan = discovery.prepare(SparseSearch(first_name="Alex", city=choices[0][0], zip_code=choices[0][1]))
    assert not plan["county_fips"] and len(plan["county_options"]) > 1
    with pytest.raises(LocalityError, match="Florida"):
        discovery.prepare(SparseSearch(first_name="Alex", city="Miami", state="OH"))
    row = discovery.replay.observation(discovery.replay.cases[0]["seed"][1], 1).record
    wrong_county = row.model_copy(update={"county": "Broward"})
    assert locality(BOCA).match(wrong_county, role="owner mailing")
    assert not locality(BOCA).match(wrong_county, role="parcel situs")
    assert not locality(BOCA).match(row.model_copy(update={"zip_code": "33431"}), role="practice")


def test_pair_vetoes_and_no_transitive_identity(tmp_path):
    discovery = engine(tmp_path)
    template = discovery.replay.cases[0]["seed"][0]
    def row(key, name="Robert J. Valefinch", **changes):
        return discovery.replay.observation({**template, "id": key, "name": name, **changes}, 1)
    a = row("a", "Robert James Valefinch", authority=None)
    b = row("b", "Robert James Valefinch", authority=None, references=["a"])
    c = row("c", "Robert James Valefinch", authority=None, references=["b"])
    assert identity_pair(a, b) and identity_pair(b, c) and not identity_pair(a, c)
    assert max(map(len, paired_components([c, a, b]))) == 1
    assert identity_pair(row("initial", authority=["dbpr", "1"]),
                         row("full", "Robert James Valefinch", authority=["dbpr", "1"]))
    for conflict in ("Robert K. Valefinch", "Robert John Valefinch"):
        assert not identity_pair(b, row("m", conflict, references=["b"]))
    assert not identity_pair(row("s1", "Robert James Valefinch Jr"), row("s2", "Robert James Valefinch Sr"))
    assert not identity_pair(row("b1", birth_year=1960), row("b2", birth_year=1970))
    assert not identity_pair(row("d1", authority=["A", "1"]), row("d2", authority=["A", "2"], references=["d1"]))
    assert not identity_pair(row("d1", authority=["A", "1"]), row("d2", authority=["B", "1"]))
    assert not identity_pair(row("p1", lineage="copy"), row("p2", lineage="copy", references=["p1"]))


def test_h3_does_not_open_when_a_direct_observation_bridges_two_distinct_seeds(tmp_path):
    discovery = engine(tmp_path)
    replay = discovery.replay
    base = {"publisher": "dbpr", "name": "Robert Miles Valefinch", "city": "Boca Raton", "county": "Palm Beach"}
    left = replay.observation({**base, "id": "left"}, 1)
    right = replay.observation({**base, "id": "right"}, 1)
    bridge = replay.observation({**base, "id": "bridge", "publisher": "sec", "trigger": "left",
                                 "references": ["left", "right"], "handle_link": ["github", "actor"]}, 2)
    assert discovery._h3_frontier({r.record.key: r for r in [left, right, bridge]}, {"left": 0, "right": 1}) == []


def test_prepared_queries_do_not_overwrite_one_another(tmp_path):
    discovery = engine(tmp_path)

    async def exercise():
        a = discovery.prepare(BOCA)
        b = discovery.prepare(SparseSearch(first_name="Alex", city="Tampa"))
        assert a["id"] != b["id"]
        assert (await discovery.run(a["id"])).status == "corroborated"
        assert (await discovery.run(b["id"])).candidates

    asyncio.run(exercise())


@pytest.mark.parametrize("phase,reason", [(2, "cancelled"), (3, "cancelled"), (2, "deadline")])
def test_cancellation_and_deadline_commit_only_admitted_data(tmp_path, monkeypatch, phase, reason):
    discovery = engine(tmp_path)
    original = discovery.replay.jobs
    reached = asyncio.Event()

    def jobs(run, case, hop, parents):
        if hop != phase:
            return original(run, case, hop, parents)
        async def stalled():
            reached.set()
            await asyncio.Event().wait()
        return [Job("github", stalled)]

    monkeypatch.setattr(discovery.replay, "jobs", jobs)

    async def run():
        lease = discovery.prepare(BOCA)
        task = asyncio.create_task(discovery.run(lease["id"], seconds=.2 if reason == "deadline" else 30))
        await asyncio.wait_for(reached.wait(), 2)
        with pytest.raises(RunBusy):
            discovery.prepare(BOCA)
        if reason == "cancelled":
            assert discovery.stop(lease["id"])
        result = await asyncio.wait_for(task, 2)
        assert result.partial == reason and result.candidates
        assert max(f.provenance.hop for card in result.candidates for f in card.facts) < phase
        assert result.model_dump() == discovery.store.read_discovery(result.id).model_dump()
        assert any(item.status == "skipped" and reason in item.detail for item in result.coverage)
        assert not discovery.stop(lease["id"])

    asyncio.run(run())


def test_dispatch_limits_and_provider_concurrency(tmp_path):
    discovery = engine(tmp_path)

    async def inspect():
        run = Run(BOCA, locality(BOCA), time.monotonic(), datetime.now(timezone.utc), deadline=time.monotonic() + 10)
        for hop, cap in CAPS.items():
            for i in range(cap):
                run.charge(hop, "github", f"https://api.github.com/robots.txt?test={hop}-{i}", True)
            with pytest.raises(UpstreamCapped):
                run.charge(hop, "github", f"https://api.github.com/users/overflow-{hop}", False)
        assert sum(run.calls.values()) == 24
        active = set()
        max_active = 0
        async def provider(name):
            nonlocal max_active
            assert name not in active
            active.add(name)
            max_active = max(max_active, len(active))
            await asyncio.sleep(.001)
            active.remove(name)
            return DiscoveryBatch()
        await discovery._phase(run, 2, [Job(name, lambda name=name: provider(name))
                                       for name in ("github", "github", "orcid", "court", "orcid")])
        assert max_active == 2 and not active

    asyncio.run(inspect())


def test_export_source_parity_policy_expiry_and_purge(tmp_path):
    discovery = engine(tmp_path)
    output = asyncio.run(discovery.run(discovery.prepare(BOCA)["id"]))
    card = next(card for card in output.candidates if card.status == "corroborated")
    json_name, contents = discovery.store.export(card.id, "json")
    markdown_name, markdown = discovery.store.export(card.id, "md")
    assert json.loads(contents)["candidate"] == card.model_dump(mode="json")
    for fact in card.facts:
        assert fact.source.url in markdown and fact.source.retrieved_at.isoformat() in markdown
        assert fact.source.response_sha256 and fact.provenance.locator and fact.provenance.policy
    assert {f.provenance.hop for f in card.facts} == {1, 2, 3}
    assert any(edge.label == "Co-reporting owner on filing" for edge in card.graph)
    with discovery.store.connect() as db:
        assert db.execute("SELECT count(*) FROM raw_records WHERE query_id=?", (output.id,)).fetchone()[0] >= 5
        db.execute("UPDATE entity_attributes SET payload=json_set(payload,'$.provenance.expires_at','2020-01-01T00:00:00Z') "
                   "WHERE entity_id=? AND json_extract(payload,'$.provenance.hop')=3", (card.id,))
    refreshed = discovery.store.read_discovery(output.id)
    pruned = next(item for item in refreshed.candidates if item.id == card.id)
    assert all(f.provenance.hop < 3 for f in pruned.facts)
    assert not any(edge.label == "Co-reporting owner on filing" for edge in pruned.graph)
    assert pruned.status == "provisional" and pruned.confidence == 0
    assert "withheld" in discovery.store.export(card.id, "json")[1]
    discovery.store.purge()
    assert discovery.store.read_discovery(output.id) is None
    assert not (tmp_path / "dossiers" / json_name).exists()
    assert not (tmp_path / "dossiers" / markdown_name).exists()
    with discovery.store.connect() as db:
        assert db.execute("SELECT count(*) FROM raw_records").fetchone() == (0,)


def test_worker_consent_origin_and_invalid_city_dispatch_zero(tmp_path, monkeypatch):
    monkeypatch.delenv("PUBLICSCOPE_SPARSE_LIVE", raising=False)
    token = "f" * 64
    headers = {"Host": "127.0.0.1:4320", "X-PublicScope-Internal": token}
    with TestClient(create_app(tmp_path, token)) as client:
        plan = "/discovery-plan"
        assert client.post(plan, json=BOCA.model_dump()).status_code == 403
        assert client.post(plan, json=BOCA.model_dump(), headers={**headers, "Origin": "http://127.0.0.1:4319"}).status_code == 403
        assert client.post(plan, json={**BOCA.model_dump(), "first_name": "Alex site:x.com"}, headers=headers).status_code == 422
        invalid = {**BOCA.model_dump(), "city": "Invalid"}
        assert client.post(plan, json={**invalid, "zip_code": ""}, headers=headers).status_code == 422
        fallback = client.post(plan, json=invalid, headers=headers)
        assert fallback.status_code == 200 and fallback.json()["postal_status"] == "fallback"
        assert client.post("/active-discovery", json={}, headers=headers).json() == {"run_id": None}
        assert client.post(plan, json={**BOCA.model_dump(), "mode": "live", "confirm_public_research": True},
                           headers=headers).status_code == 403
        assert client.post("/discovery-run", json={"run_id": "a" * 32}, headers=headers).status_code == 403
        response = client.post(plan, json=BOCA.model_dump(), headers=headers)
        assert response.status_code == 200
        request = {"run_id": response.json()["id"], "owner_token": response.json()["owner_token"]}
        assert client.post("/discovery-stop", json=request, headers=headers).json() == {"stopped": True, "terminal": False}
        assert client.post("/discovery-run", json=request, headers=headers).json()["partial"] == "cancelled"


def test_transport_refuses_private_routes_cookies_and_persists_retry_after(tmp_path):
    assert all(not public_address(ip) for ip in ("127.0.0.1", "10.0.0.1", "::1", "224.0.0.1", "::ffff:192.168.1.1"))
    assert public_address("8.8.8.8")
    events = []
    def upstream(request):
        events.append(str(request.url))
        assert "cookie" not in request.headers
        if request.url.path == "/robots.txt":
            return httpx.Response(200, headers={"Set-Cookie": "irrelevant=1"}, text="User-agent: *\nAllow: /")
        return httpx.Response(429, headers={"Retry-After": "90"})

    async def exercise():
        url = "https://api.github.com/users/example"
        client = RegistryClient(transport=httpx.MockTransport(upstream), quota=Storage(tmp_path))
        for address in ("https://www.instagram.com/example", "https://duckduckgo.com/?q=x", "https://api.github.com/unlisted"):
            with pytest.raises(UpstreamError, match="allowlist"):
                await client.get(address)
        with pytest.raises(UpstreamRateLimited):
            await client.get(url)
        await client.close()
        restarted = RegistryClient(transport=httpx.MockTransport(upstream), quota=Storage(tmp_path))
        with pytest.raises(UpstreamRateLimited, match="persisted"):
            await restarted.get(url)
        await restarted.close()

    asyncio.run(exercise())
    assert len(events) == 2


@pytest.mark.parametrize("status", [200, 403, 503])
def test_inaccessible_robots_never_dispatches_registry_query(status):
    paths = []
    def upstream(request):
        paths.append(request.url.path)
        return httpx.Response(status, headers={"Content-Type": "text/html"}, text="<html>Unavailable policy</html>")

    async def exercise():
        client = RegistryClient(transport=httpx.MockTransport(upstream))
        try:
            with pytest.raises(UpstreamError) as error:
                await client.get("https://www.courtlistener.com/api/rest/v4/search/")
            assert "policy" in str(error.value) or "503" in str(error.value)
        finally:
            await client.close()

    asyncio.run(exercise())
    assert paths == ["/robots.txt"]


def test_bounded_parcel_slice_index_uses_source_timestamp(tmp_path):
    paths = []
    def upstream(request):
        paths.append(request.url.path)
        if request.url.path == "/robots.txt":
            return httpx.Response(404)
        assert request.url.params["where"] == "CO_NO=60 AND PHY_CITY='BOCA RATON' AND PHY_ZIPCD='33432'"
        return httpx.Response(200, json={"features": [{"attributes": {"CO_NO": 60, "OBJECTID": 4,
            "PARCEL_ID": "FIX-P1", "OWN_NAME": "VALEFINCH ROBERT", "PHY_CITY": "BOCA RATON", "PHY_ZIPCD": "33432"}}]})

    async def exercise():
        store = Storage(tmp_path)
        client = RegistryClient(transport=httpx.MockTransport(upstream))
        place, now = locality(BOCA), datetime.now(timezone.utc)
        a = await sparse_parcels(client, store, place, BOCA.variants(), now)
        b = await sparse_parcels(client, store, place, BOCA.variants(), now)
        assert a.status == "ok" and b.status == "cached"
        assert a.observations[0].record.source == b.observations[0].record.source
        assert b.observations[0].record.reported_name == "VALEFINCH ROBERT"
        await client.close()

    asyncio.run(exercise())
    assert len(paths) == 2


def test_fec_street_absent_and_derived_egress_off(tmp_path, monkeypatch):
    monkeypatch.setenv("PUBLICSCOPE_FEC_EVALUATION", "1")
    def upstream(request):
        if request.url.path == "/robots.txt":
            return httpx.Response(404)
        assert request.headers["X-Api-Key"] == "DEMO_KEY" and "DEMO_KEY" not in str(request.url)
        assert request.url.params["contributor_zip"] == "33432"
        return httpx.Response(200, json={"results": [{"sub_id": 1, "file_number": 2, "is_individual": True,
            "contributor_name": "VALEFINCH, ROBERT", "contributor_city": "BOCA RATON", "contributor_state": "FL",
            "contributor_zip": "33432"}]})

    async def exercise():
        client = RegistryClient(transport=httpx.MockTransport(upstream))
        result = await sparse_fec(client, locality(BOCA), ("Robert",))
        row, = result.observations
        assert not row.record.address and not row.egress and not row.export
        await client.close()

    asyncio.run(exercise())


def test_one_run_evaluates_17_groups_and_preserves_distinct_outcomes(tmp_path, monkeypatch):
    discovery = engine(tmp_path)

    def jobs(_):
        async def ok():
            return DiscoveryBatch()
        async def blocked():
            return DiscoveryBatch(status="blocked", detail="Publisher robots denial.")
        return [Job("npi", ok), Job("fec", blocked)]

    monkeypatch.setattr(discovery, "_smart_jobs", jobs)

    async def exercise():
        plan = discovery.prepare(SmartSearch(first_name="Bob", city="Boca Raton", mode="live",
                                             confirm_public_research=True, fec_evaluation=True))
        result = await discovery.run(plan["id"])
        receipts = {row.provider: row for row in result.source_evaluations}
        assert len(receipts) == len(SEARCH_LANES) == 17
        assert receipts["CMS NPI / NPPES"].status == "empty"
        assert receipts["OpenFEC"].status == "blocked"
        assert receipts["The Florida Bar"].status == "manual" and receipts["The Florida Bar"].lookup_url
        assert receipts["FAA Aircraft"].status == "manual" and receipts["FAA Aircraft"].lookup_url
        assert discovery.store.read_discovery(result.id).source_evaluations == result.source_evaluations

    asyncio.run(exercise())


def test_fec_confirmation_and_gdelt_retry_keep_policy_and_spacing(monkeypatch):
    monkeypatch.delenv("PUBLICSCOPE_FEC_EVALUATION", raising=False)
    query = SmartSearch(full_name="Ariadne Syncsample", city="Boca Raton", state="FL", mode="live")
    paths = []
    delays = []
    clock = [time.time()]

    async def sleep(seconds):
        delays.append(seconds)
        clock[0] += seconds

    def upstream(request):
        paths.append(request.url.path)
        if request.url.path == "/robots.txt":
            return httpx.Response(200, text="User-agent: *\nAllow: /api/")
        return httpx.Response(503) if paths.count(request.url.path) == 1 else httpx.Response(200, json={"articles": []})

    async def exercise():
        assert (await smart_fec(None, query, locality(query))).status == "policy disabled"
        client = RegistryClient(transport=httpx.MockTransport(upstream), steady=lambda: clock[0],
                                wall=lambda: clock[0], sleep=sleep)
        try:
            receipt = await live_news(client, query.full_name, query.city)
            assert receipt.status == "empty"
        finally:
            await client.close()

    asyncio.run(exercise())
    assert paths == ["/robots.txt", "/api/v2/doc/doc", "/api/v2/doc/doc"]
    assert any(delay >= 5 for delay in delays)


def test_brave_opt_in_has_transient_attributed_leads_only(monkeypatch):
    monkeypatch.setenv("BRAVE_SEARCH_API_KEY", "mock-index-key")
    monkeypatch.delenv("PUBLICSCOPE_BRAVE_AUTHORIZATION", raising=False)
    assert asyncio.run(sparse_brave(None, "Fictional Person", "Boca Raton", datetime.now(timezone.utc))).status == "terms unreviewed"
    monkeypatch.setenv("PUBLICSCOPE_BRAVE_AUTHORIZATION", json.dumps({"expires_at": "2099-01-01T00:00:00Z",
        "approval_url": "https://example.invalid/approval", "agreement_id": "fictional", "purpose": "identifiable-person-discovery",
        "plan_usd": 0, "retention": "transient-display"}))
    def upstream(request):
        if request.url.path == "/robots.txt":
            assert "x-subscription-token" not in request.headers
            return httpx.Response(404)
        assert request.headers["x-subscription-token"] == "mock-index-key"
        return httpx.Response(200, json={"web": {"results": [{"url": "https://github.com/fictional", "description": "Unverified"},
                                                                {"url": "javascript:blocked"}]}})

    async def exercise():
        client = RegistryClient(transport=httpx.MockTransport(upstream))
        token = DISPATCH.set(lambda url, robots: None)
        try:
            response = await sparse_brave(client, "Fictional Person", "Boca Raton", datetime.now(timezone.utc))
            lead, = response.leads
            assert lead.source.retrieval_url and lead.source.response_sha256 and not lead.provenance.export
            assert lead.url == "https://github.com/fictional" and "Unverified" not in lead.model_dump_json()
        finally:
            DISPATCH.reset(token)
            await client.close()

    asyncio.run(exercise())
