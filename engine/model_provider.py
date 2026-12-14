"""One bounded JSON request to the selected model provider."""

import asyncio
import json
import os
import re
from contextvars import ContextVar
from decimal import Decimal, InvalidOperation
from hashlib import sha256
from pathlib import Path

import httpx

from .models import AnalystMode, ModelProvider
from .transport import PublicNetwork

OPENAI_MODEL = "gpt-6.1-terra"
MODEL_FAILURES = (httpx.HTTPError, TimeoutError, ValueError, KeyError, IndexError, TypeError, AttributeError, RecursionError)
ORDINAL_ARRAY = {"type": "array", "items": {"type": "integer"}}
VERIFIED_MODEL = ContextVar("verified_model", default="")
VERIFIED_SCHEMA = ContextVar("verified_model_schema", default="")
VERIFIED_USAGE = ContextVar("verified_usage", default=None)
OPENAI_TOKEN_LIMIT = 1024
OPENAI_COST_LIMIT_USD = Decimal("0.02")
TERRA_STANDARD_RATES = (Decimal("1"), Decimal("5"))
MAX_TOKENIZER_BYTES = 8 * 1024 * 1024


def openai_configured() -> bool:
    return bool(os.getenv("OPENAI_API_KEY", "").strip())


def openai_model() -> str:
    name = os.getenv("PUBLICSCOPE_OPENAI_MODEL", "").strip()
    if name == os.getenv("OPENAI_API_KEY", "").strip():
        return OPENAI_MODEL
    return name if re.fullmatch(r"(?:gpt-[-a-z0-9.]{1,76}|o[1-9](?:-[-a-z0-9.]{1,75})?)", name, re.ASCII) else OPENAI_MODEL


def selected_provider(requested: AnalystMode) -> ModelProvider | None:
    if requested in {"auto", "openai"}:
        return "openai" if openai_configured() else None
    return requested if requested in {"ollama", "openrouter"} else None


def tokenizer_pin_matches() -> bool:
    expected = os.getenv("PUBLICSCOPE_OPENAI_TOKENIZER_SHA256", "")
    if not re.fullmatch(r"[0-9a-f]{64}", expected):
        return False
    directory = Path(os.getenv("PUBLICSCOPE_RUNTIME") or Path(__file__).resolve().parents[1] / ".runtime")
    if directory.drive.startswith(("\\\\", "//")):
        return False
    path = directory / "openai-tokenizer.tiktoken"
    try:
        if path.is_symlink() or not path.is_file():
            return False
        with path.open("rb") as handle:
            data = handle.read(MAX_TOKENIZER_BYTES + 1)
    except OSError:
        return False
    return bool(data) and len(data) <= MAX_TOKENIZER_BYTES and sha256(data).hexdigest() == expected


def openai_cost_usd(prompt_tokens, completion_tokens, rates=TERRA_STANDARD_RATES):
    return (prompt_tokens * rates[0] + completion_tokens * rates[1]) / 1_000_000


async def model_json(provider: ModelProvider, name, instructions, signals, properties):
    VERIFIED_MODEL.set("")
    VERIFIED_SCHEMA.set("")
    VERIFIED_USAGE.set(None)
    headers = {}
    transport = httpx.AsyncHTTPTransport(trust_env=False, retries=0)
    if provider == "ollama":
        model = os.getenv("PUBLICSCOPE_OLLAMA_MODEL", "gemma4")
        if not re.fullmatch(r"[A-Za-z0-9_.-]+(?::[A-Za-z0-9_.-]+)?", model) or "cloud" in model.casefold():
            raise ValueError("A locally installed Ollama model is required")
        endpoint = "http://127.0.0.1:11434/api/chat"
        settings = {"format": "json", "stream": False, "options": {"num_predict": 400, "temperature": 0}}
    else:
        transport._pool._network_backend = PublicNetwork()
        if provider == "openai":
            key = os.getenv("OPENAI_API_KEY", "").strip()
            if not key:
                raise ValueError("OpenAI is not configured")
            model = openai_model()
            endpoint = "https://api.openai.com/v1/chat/completions"
            schema = {"type": "object", "properties": properties, "required": list(properties),
                      "additionalProperties": False}
            settings = {"store": False, "max_completion_tokens": OPENAI_TOKEN_LIMIT, "response_format": {
                "type": "json_schema", "json_schema": {"name": name, "strict": True, "schema": schema},
            }}
            if model == OPENAI_MODEL or model.startswith(OPENAI_MODEL + "-"):
                settings["reasoning_effort"] = "low"
        else:
            key = os.getenv("OPENROUTER_API_KEY", "").strip()
            model = os.getenv("PUBLICSCOPE_OPENROUTER_MODEL", "").strip()
            if not key or not model.endswith(":free"):
                raise ValueError("An OpenRouter key and explicit free model are required")
            endpoint = "https://openrouter.ai/api/v1/chat/completions"
            settings = {"max_tokens": 400, "temperature": 0, "response_format": {"type": "json_object"},
                        "provider": {"data_collection": "deny", "allow_fallbacks": False,
                                     "max_price": {"prompt": 0, "completion": 0}}}
        headers = {"Authorization": f"Bearer {key}"}
    messages = [{"role": "system", "content": instructions},
                {"role": "user", "content": json.dumps(signals, separators=(",", ":"))}]
    rates = TERRA_STANDARD_RATES
    if provider == "openai" and name in {"publicscope_briefing", "publicscope_steering"}:
        try:
            rates = (Decimal(os.getenv("PUBLICSCOPE_OPENAI_INPUT_USD_MTOK", "")),
                     Decimal(os.getenv("PUBLICSCOPE_OPENAI_OUTPUT_USD_MTOK", "")))
        except InvalidOperation:
            raise ValueError("Pin verified OpenAI input and output rates before use.") from None
        bound = len(json.dumps({"messages": messages, "response_format": settings["response_format"]},
                               ensure_ascii=False).encode()) + 64
        if (not all(rate.is_finite() and 0 < rate <= 20_000 for rate in rates)
                or (model == OPENAI_MODEL and any(rate < standard for rate, standard in zip(rates, TERRA_STANDARD_RATES)))
                or bound > OPENAI_TOKEN_LIMIT
                or openai_cost_usd(bound, OPENAI_TOKEN_LIMIT, rates) > OPENAI_COST_LIMIT_USD
                or not tokenizer_pin_matches()):
            raise ValueError("The OpenAI pin or the bounded token and cost preflight is unavailable.")
    async with asyncio.timeout(6), httpx.AsyncClient(
        transport=transport, follow_redirects=False, trust_env=False, timeout=httpx.Timeout(5), headers=headers
    ) as client:
        async with client.stream("POST", endpoint, json={"model": model, "messages": messages, **settings}) as response:
            response.raise_for_status()
            body = bytearray()
            async for chunk in response.aiter_bytes(4096):
                body.extend(chunk)
                if len(body) > 65_536:
                    raise ValueError("Model response exceeds limit")
    payload = json.loads(body)
    if provider == "openai":
        actual = payload.get("model", "")
        if actual != model:
            raise ValueError("OpenAI returned an unexpected model identifier")
    if provider == "ollama":
        reply = payload["message"]
    else:
        choice = payload["choices"][0]
        if choice.get("finish_reason", "stop") != "stop":
            raise ValueError("Model response is incomplete")
        reply = choice["message"]
    if reply.get("refusal"):
        raise ValueError("Model declined the request")
    result = json.loads(reply["content"])
    if provider == "openai":
        if usage := payload.get("usage"):
            counts = (usage.get("prompt_tokens"), usage.get("completion_tokens"))
            if (any(type(count) is not int or not 0 <= count <= OPENAI_TOKEN_LIMIT for count in counts)
                    or openai_cost_usd(*counts, rates) > OPENAI_COST_LIMIT_USD):
                raise ValueError("OpenAI exceeded the verified token or cost envelope")
            VERIFIED_USAGE.set((*counts, "stop"))
        VERIFIED_MODEL.set(actual)
        VERIFIED_SCHEMA.set(sha256(json.dumps(schema, sort_keys=True, separators=(",", ":")).encode()).hexdigest())
    return result
