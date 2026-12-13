"""Mock fallback receipts and an explicitly launched synthetic Terra probe."""

import asyncio
import json
from datetime import datetime, timezone
from hashlib import sha256
from time import monotonic

import httpx
import pytest

from engine.ai_strategist import order_options
from engine.model_provider import (MODEL_FAILURES, OPENAI_COST_LIMIT_USD, OPENAI_MODEL, OPENAI_TOKEN_LIMIT,
                                   VERIFIED_MODEL, VERIFIED_SCHEMA, VERIFIED_USAGE, model_json, openai_configured,
                                   openai_cost_usd, openai_model)


@pytest.mark.parametrize("failure", ["timeout", "transport timeout", "refusal", "missing key", "invalid ordinal", "wrong tokenizer",
                                      "cost ceiling", "undervalued Terra", "input ceiling", "usage ceiling"])
def test_preflight_fallback_matches_keyless(failure, monkeypatch, tmp_path):
    monkeypatch.delenv("PUBLICSCOPE_OPENAI_MODEL", raising=False)
    monkeypatch.setenv("OPENAI_API_KEY", "mock-" + failure if failure != "missing key" else "")
    monkeypatch.setenv("PUBLICSCOPE_OPENAI_INPUT_USD_MTOK", "1")
    monkeypatch.setenv("PUBLICSCOPE_OPENAI_OUTPUT_USD_MTOK", "5")
    monkeypatch.setenv("PUBLICSCOPE_OPENAI_TOKENIZER_SHA256", sha256(b"synthetic test pin").hexdigest())
    monkeypatch.setenv("PUBLICSCOPE_RUNTIME", str(tmp_path))
    (tmp_path / "openai-tokenizer.tiktoken").write_bytes(
        b"different test pin" if failure == "wrong tokenizer" else b"synthetic test pin")
    if failure == "cost ceiling":
        monkeypatch.setenv("PUBLICSCOPE_OPENAI_OUTPUT_USD_MTOK", "60")
    if failure == "undervalued Terra":
        monkeypatch.setenv("PUBLICSCOPE_OPENAI_INPUT_USD_MTOK", "0.01")
    requests = []
    client = httpx.AsyncClient

    async def respond(request):
        assert str(request.url) == "https://api.openai.com/v1/chat/completions"
        payload = json.loads(request.content)
        assert payload["response_format"]["json_schema"]["strict"] is True
        assert payload["max_completion_tokens"] == OPENAI_TOKEN_LIMIT
        if not requests and failure == "refusal":
            print(f"V12-G6 observed outbound mock request: max_completion_tokens={payload['max_completion_tokens']}; "
                  f"local cost ceiling USD {OPENAI_COST_LIMIT_USD}.")
        requests.append(request.method)
        if failure == "timeout":
            await asyncio.sleep(60)
        if failure == "transport timeout":
            raise httpx.ReadTimeout("Synthetic transport timeout", request=request)
        message = ({"refusal": "Synthetic refusal"} if failure == "refusal"
                   else {"content": '{"order":[99,0]}'})
        if failure == "usage ceiling":
            message = {"content": '{"order":[1,0]}'}
        return httpx.Response(200, json={"model": OPENAI_MODEL, "choices": [
            {"finish_reason": "stop", "message": message}],
            "usage": {"prompt_tokens": 64, "completion_tokens": OPENAI_TOKEN_LIMIT + 1 if failure == "usage ceiling" else 24}})

    monkeypatch.setattr(httpx, "AsyncClient",
                        lambda **opts: client(**{**opts, "transport": httpx.MockTransport(respond)}))

    async def rank(mode):
        instruction = "A" * 1024 if failure == "input ceiling" else "Order these anonymous options."
        return await order_options(mode, "publicscope_briefing", instruction,
                                   [{"type": "dated observation"}, {"type": "reported candidate"}])

    async def compare():
        baseline = await rank("offline")
        repetitions = 1 if failure == "timeout" else 10
        start = monotonic()
        for _ in range(repetitions):
            assert await rank("openai") == baseline
        elapsed = monotonic() - start
        local_denial = {"missing key", "wrong tokenizer", "cost ceiling", "undervalued Terra", "input ceiling"}
        assert len(requests) == (0 if failure in local_denial else repetitions)
        assert openai_cost_usd(OPENAI_TOKEN_LIMIT, OPENAI_TOKEN_LIMIT) < OPENAI_COST_LIMIT_USD
        if failure == "timeout":
            assert 5.9 <= elapsed < 10
        digest = sha256(json.dumps(baseline, separators=(",", ":")).encode()).hexdigest()
        print(f"Gate 3 / V12-G6 mock {failure}: {repetitions} keyless-equivalent replays; "
              f"{len(requests)} mock sends; {elapsed:.3f}s; SHA-256 {digest}")

    asyncio.run(compare())


async def live_probe():
    utc = datetime.now(timezone.utc).isoformat()
    if not openai_configured() or openai_model() != OPENAI_MODEL:
        print(f"Gate 3 / V12-G6 live preflight {utc}: Terra alias or runtime credential unavailable.")
        return 2
    try:
        actual = await model_json("openai", "publicscope_connectivity", "Return an object with ok equal to 1.",
                                  [1], {"ok": {"type": "integer"}})
    except MODEL_FAILURES as error:
        status = error.response.status_code if isinstance(error, httpx.HTTPStatusError) else "unavailable"
        print(f"Gate 3 / V12-G6 live preflight {utc}: {type(error).__name__}; HTTP {status}.")
        return 1
    usage = VERIFIED_USAGE.get()
    if actual != {"ok": 1} or VERIFIED_MODEL.get() != OPENAI_MODEL or usage is None:
        print(f"Gate 3 / V12-G6 live preflight {utc}: model or structured value mismatch.")
        return 1
    prompt, completion, finish = usage
    print(f"V12-G6 live synthetic Terra {utc}: HTTP 200, model={VERIFIED_MODEL.get()}, prompt_tokens={prompt}, "
          f"completion_tokens={completion}, finish_reason={finish}, "
          f"standard_cost_usd={openai_cost_usd(prompt, completion):.6f}, schema_sha256={VERIFIED_SCHEMA.get()}")
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(live_probe()))
