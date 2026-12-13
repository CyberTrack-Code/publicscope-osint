"""One bounded JSON request to the selected model provider."""

import asyncio
import json
import os
import re
from contextvars import ContextVar
from hashlib import sha256

import httpx

from .models import AnalystMode, ModelProvider
from .transport import PublicNetwork

OPENAI_MODEL = "gpt-6.1-terra"
MODEL_FAILURES = (httpx.HTTPError, TimeoutError, ValueError, KeyError, IndexError, TypeError, AttributeError, RecursionError)
ORDINAL_ARRAY = {"type": "array", "items": {"type": "integer"}}
VERIFIED_MODEL = ContextVar("verified_model", default="")
VERIFIED_SCHEMA = ContextVar("verified_model_schema", default="")


def openai_configured() -> bool:
    return bool(os.getenv("OPENAI_API_KEY", "").strip())


def selected_provider(requested: AnalystMode) -> ModelProvider | None:
    if requested in {"auto", "openai"}:
        return "openai" if openai_configured() else None
    return requested if requested in {"ollama", "openrouter"} else None


async def model_json(provider: ModelProvider, name, instructions, signals, properties):
    VERIFIED_MODEL.set("")
    VERIFIED_SCHEMA.set("")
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
            model = os.getenv("PUBLICSCOPE_OPENAI_MODEL", "").strip() or OPENAI_MODEL
            endpoint = "https://api.openai.com/v1/chat/completions"
            schema = {"type": "object", "properties": properties, "required": list(properties),
                      "additionalProperties": False}
            settings = {"store": False, "max_completion_tokens": 1024, "response_format": {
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
        VERIFIED_MODEL.set(actual)
        VERIFIED_SCHEMA.set(sha256(json.dumps(schema, sort_keys=True, separators=(",", ":")).encode()).hexdigest())
    if provider == "ollama":
        reply = payload["message"]
    else:
        choice = payload["choices"][0]
        if choice.get("finish_reason", "stop") != "stop":
            raise ValueError("Model response is incomplete")
        reply = choice["message"]
    if reply.get("refusal"):
        raise ValueError("Model declined the request")
    return json.loads(reply["content"])
