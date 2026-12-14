import asyncio
import json
from datetime import datetime, timedelta, timezone

import httpx

from engine.ai_strategist import deterministic_plan
from engine.licensed import CONTROL, LicensedRequest, LicensedSearch
from engine.model_provider import OPENAI_MODEL, TerraConnection, TerraRequest, VERIFIED_USAGE
from engine.models import ResearchRequest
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
