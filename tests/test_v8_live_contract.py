"""Deterministic transport and stream regression tests. Live receipts use v8_live_check."""

import asyncio
import json
from datetime import timezone

import httpx

from engine.models import SearchResult
from engine.registries import live_news
from engine.run_stream import RunStream
from engine.transport import RegistryClient, SEC_USER_AGENT


def test_news_adapter_cites_bounded_live_index_rows_and_owner_delivery():
    calls = []

    def upstream(request):
        calls.append(request.url.path)
        assert request.url.host == "api.gdeltproject.org"
        assert "authorization" not in request.headers and "cookie" not in request.headers
        if request.url.path == "/robots.txt":
            return httpx.Response(200, text="User-agent: *\nAllow: /\n")
        assert dict(request.url.params) == {"query": '"Example Person" "Example City"', "mode": "artlist",
                                            "maxrecords": "5", "format": "json", "timespan": "3months"}
        return httpx.Response(200, json={"articles": [
            None, {"url": "https://example.invalid/article", "title": "Title &amp; <b>context</b>"},
            {"url": "https://example.invalid/article", "title": "Duplicate"},
            {"url": "javascript:alert(1)", "title": "Invalid"},
        ]})

    async def exercise():
        client = RegistryClient(transport=httpx.MockTransport(upstream))
        try:
            result = await live_news(client, "Example Person", "Example City")
        finally:
            await client.close()
        lead, = result.leads
        assert result.status == "ok" and not result.observations
        assert lead.title == "Title & context" and not lead.snippet and not lead.provenance.export
        assert lead.provenance.locator == "articles[1]"
        assert lead.source.retrieved_at.tzinfo == timezone.utc and lead.source.response_sha256

        channel, _ = RunStream.issue("sample", lambda: None)
        channel.publish("progress", {"stage": "Seed", "outgoing": [], "leads": [lead], "pivots": []})
        channel.publish("result", None)
        stored = SearchResult(id="sample", mode="live", candidates=[], coverage=[])

        async def read():
            return stored

        owner = channel.connect(True)
        observer = channel.connect(False)
        frames = [frame async for frame in channel.frames(0, owner, read)]
        assert json.loads(frames[-1].split("data: ", 1)[1])["leads"][0]["url"] == lead.url
        passive = [frame async for frame in channel.frames(0, observer, read)]
        assert all(lead.url not in frame for frame in passive)
        assert not stored.leads and calls == ["/robots.txt", "/api/v2/doc/doc"]

    asyncio.run(exercise())


def test_edgar_default_agent_requires_no_environment(monkeypatch):
    monkeypatch.delenv("PUBLICSCOPE_SEC_CONTACT", raising=False)
    assert RegistryClient.agent("www.sec.gov") == (
        f"{SEC_USER_AGENT} (contact: publicscope-osint@users.noreply.github.com)"
    )
