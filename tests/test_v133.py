import asyncio
import json
import time
from datetime import datetime, timedelta, timezone

import httpx

from engine.ai_strategist import deterministic_plan
from engine.discovery import Discovery
from engine.licensed import CONTROL, LicensedRequest, LicensedSearch
from engine.model_provider import OPENAI_MODEL, TerraConnection, TerraRequest, VERIFIED_USAGE
from engine.main import DISCOVERY_FIXTURE
from engine.models import ResearchRequest, SmartSearch
from engine.storage import Storage
from engine.transport import RegistryClient
from tests.test_v10_access import MemoryCredentials


def test_runtime_tavily_requires_scope_and_survives_authorization_refresh(tmp_path, monkeypatch):
    monkeypatch.setenv("TAVILY_API_KEY", "fixture-tavily-runtime")
    store, vault = Storage(tmp_path), MemoryCredentials()
    sent = []

    def provider(request):
        if request.url.path == "/robots.txt":
            return httpx.Response(200, text="User-agent: *\nAllow: /search")
        sent.append(json.loads(request.content)["query"])
        return httpx.Response(200, json={"results": []})

    async def exercise():
        async def no_delay(_delay):
            pass

        client = RegistryClient(transport=httpx.MockTransport(provider), sleep=no_delay)
        broker = LicensedSearch(store, client, b"w" * 32, vault)
        now = datetime.now(timezone.utc)
        approval = {"account": "Test", "plan": "Free", "agreement": "Written scope", "terms_version": "2026",
                    "approval_url": "https://example.org/authorization", "jurisdiction": "Florida", "fields": "title-url",
                    "expires_at": now + timedelta(hours=2), "balance_verified_at": now, "free_remaining": 20,
                    "written_organization_scope": True, "downstream_and_retention_reviewed": True,
                    "zero_charge_no_topup": True, "upstream_rights": True}
        owner = {"owner_token": "3" * 64, "provider": "tavily"}
        async def go(operation, **values):
            return await broker.operate(LicensedRequest(operation=operation, provider="tavily", **values))
        try:
            assert (await go("status"))["credential_source"] == "environment"
            assert (await go("preview", owner_token=owner["owner_token"], purpose="subject",
                             query="Avery Example Miami FL"))["status"] == "policy disabled"
            await go("connect", approval=approval)
            preview = await go("preview", owner_token=owner["owner_token"])
            assert preview["query"] == CONTROL and not sent
            await go("search", owner_token=owner["owner_token"], consent=True, preview_token=preview["preview_token"])
            assert sent == [CONTROL] and "key" not in vault.read("tavily")
            assert not (await go("status"))["subject_search"]
            assert (await go("connect", approval={**approval, "written_subject_scope": True}))["status"] == "ready"
            broker = LicensedSearch(store, client, b"y" * 32, vault)
            assert (await go("status"))["subject_search"]
            subject = {"owner_token": owner["owner_token"], "purpose": "subject", "query": "Avery Example Miami FL 33101"}
            preview = await go("preview", **subject)
            await go("search", **subject, consent=True, preview_token=preview["preview_token"])
            assert sent[-1] == "Avery Example Miami FL 33101"
            monkeypatch.setenv("TAVILY_API_KEY", "fixture-tavily-rotated")
            assert (await go("status"))["status"] == "needs test"
            await go("disconnect")
            assert (await go("status"))["credential_source"] is None
        finally:
            await client.close()
    asyncio.run(exercise())


def test_saved_researcher_rights_dispatch_the_unquoted_query_after_restart(tmp_path, monkeypatch):
    monkeypatch.setenv("TAVILY_API_KEY", "fixture-tavily-runtime")
    store, vault = Storage(tmp_path), MemoryCredentials()
    sent = []

    def provider(request):
        if request.url.path == "/robots.txt":
            return httpx.Response(200, text="User-agent: *\nAllow: /search")
        sent.append(json.loads(request.content)["query"])
        return httpx.Response(200, json={"results": []})

    async def exercise():
        async with httpx.AsyncClient():
            client = RegistryClient(transport=httpx.MockTransport(provider))
            try:
                broker = LicensedSearch(store, client, b"a" * 32, vault)
                now = datetime.now(timezone.utc)
                approval = {"account": "Test", "plan": "$0 Researcher", "agreement": "Written scope",
                            "terms_version": "2026", "approval_url": "https://example.org/authorization",
                            "jurisdiction": "Florida", "fields": "title-url", "expires_at": now + timedelta(days=2),
                            "balance_verified_at": now - timedelta(days=2), "free_remaining": 20,
                            "written_organization_scope": True, "written_subject_scope": True,
                            "downstream_and_retention_reviewed": True, "zero_charge_no_topup": True, "upstream_rights": True}
                assert (await broker.operate(LicensedRequest(provider="tavily", operation="connect", approval=approval)))
                broker = LicensedSearch(Storage(tmp_path), client, b"b" * 32, vault)
                assert (await broker.operate(LicensedRequest(provider="tavily", operation="status")))["status"] == "ready"
                assert (await broker.automatic_subject("Avery Example Boca Raton", lambda: False))["status"] == "policy disabled"
                assert (await broker.automatic_subject("Avery Example Boca Raton", lambda: True))["status"] == "empty"
                assert sent == ["Avery Example Boca Raton"] and "key" not in vault.read("tavily")
            finally:
                await client.close()

    asyncio.run(exercise())


def test_name_and_handle_profile_plans_keep_one_coverage_group(tmp_path):
    calls = []

    def publisher(request):
        if request.url.path == "/robots.txt":
            return httpx.Response(200, text="User-agent: *\nAllow: /")
        calls.append(request.url.host)
        payload = {"api.github.com": {"items": []}, "pub.orcid.org": {"num-found": 0},
                   "en.wikipedia.org": {"query": {"pages": []}}, "www.wikidata.org": {"search": []}}
        return httpx.Response(200, json=payload[request.url.host])

    async def no_delay(_):
        pass

    async def exercise():
        client = RegistryClient(transport=httpx.MockTransport(publisher), sleep=no_delay)
        discovery = Discovery(client, Storage(tmp_path), DISCOVERY_FIXTURE)
        try:
            plan = discovery.prepare(SmartSearch(full_name="Avery Example", city="Boca Raton", mode="live"))
            assert plan["tavily_queries"] == ["Avery Example Boca Raton"]
            run = discovery.plans[plan["id"]]
            run.deadline = time.monotonic() + 5
            profiles = discovery._profile_providers(run.query)
            await discovery._phase(run, 1, [job for job in discovery._smart_jobs(run) if job.provider in profiles])
            groups = discovery._source_evaluations(run)
            assert len(groups) == len({group.provider for group in groups}) == 17
            profile, = (group for group in groups if group.provider == "Public Profile APIs")
            assert profile.status == "empty" and len(profile.receipts) == 4
            assert "dev" in discovery._profile_providers(SmartSearch(handle="fixture"))
        finally:
            await client.close()

    asyncio.run(exercise())
    assert set(calls) == {"api.github.com", "pub.orcid.org", "en.wikipedia.org", "www.wikidata.org"}


def test_terra_detects_runtime_key_and_requires_fresh_activation(tmp_path, monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "fixture-terra-runtime")
    for variable in ("PUBLICSCOPE_OPENAI_INPUT_USD_MTOK", "PUBLICSCOPE_OPENAI_OUTPUT_USD_MTOK",
                     "PUBLICSCOPE_OPENAI_TOKENIZER_SHA256"):
        monkeypatch.delenv(variable, raising=False)
    vault = MemoryCredentials()

    async def reply(_provider, _name, _instructions, signals, _schema, *, probe_key):
        assert probe_key == "fixture-terra-runtime" and signals == ["public index lead", 0]
        VERIFIED_USAGE.set((100, 8, "stop"))
        return {"order": [0]}

    monkeypatch.setattr("engine.model_provider.model_json", reply)
    terra = TerraConnection(vault)
    assert terra.status()["status"] == "untested" and terra.ready_key() == ""
    tested = asyncio.run(terra.operate(TerraRequest(operation="test", consent=True)))
    assert tested["status"] == "ready" and tested["model"] == OPENAI_MODEL
    assert tested["usage"]["estimated_usd"] == "0.00014"
    assert "key" not in vault.read("openai")
    assert TerraConnection(vault).status()["status"] == "ready"
    monkeypatch.setenv("OPENAI_API_KEY", "fixture-terra-rotated")
    assert TerraConnection(vault).status()["status"] == "untested"


def test_leading_zip_resolves_west_boca_without_inventing_a_subject():
    for command in ("33498 West Boca", "West Boca 33498"):
        query, place, plan = deterministic_plan(ResearchRequest(query=command))
        assert query.zip_code == place.zip_code == "33498"
        assert (place.fips, place.neighborhood) == ("12099", "West Boca")
        assert plan.intent == "locality" and not plan.subject
