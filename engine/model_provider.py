"""One bounded JSON request to the selected model provider."""

import asyncio
import json
import os
import re
from contextvars import ContextVar
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from hashlib import sha256
from pathlib import Path
from typing import Literal

import httpx
from pydantic import BaseModel, ConfigDict, Field, SecretStr, StrictBool, model_validator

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
# Dated rate profile for Terra's documented Standard tier.
TERRA_RATE_REVIEW = "2026-12-14"
MAX_TOKENIZER_BYTES = 8 * 1024 * 1024
TERRA_CONNECTION = ContextVar("terra_connection", default=None)
TERRA_RESERVATION = ContextVar("terra_reservation", default=None)


class TerraRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    operation: Literal["status", "connect", "test", "legacy", "disconnect", "synthesize"]
    key: SecretStr | None = Field(default=None, min_length=8, max_length=240)
    consent: StrictBool = False
    options: list[Literal["public index lead", "official record", "dated observation"]] | None = Field(
        default=None, min_length=1, max_length=3)

    @model_validator(mode="after")
    def operation_fields(self):
        if (self.key is not None) != (self.operation == "connect") or self.consent != (
                self.operation in {"connect", "test", "legacy", "synthesize"}):
            raise ValueError("Complete the fields and cost consent for this action.")
        if self.key and not re.fullmatch(r"[A-Za-z0-9_-]+", self.key.get_secret_value()):
            raise ValueError("Enter a project API key without spaces.")
        if ((self.options is not None) != (self.operation == "synthesize")
                or self.options and len(set(self.options)) != len(self.options)):
            raise ValueError("Choose distinct anonymous synthesis options.")
        return self


def terra_pins():
    input_rate = os.getenv("PUBLICSCOPE_OPENAI_INPUT_USD_MTOK", "").strip()
    output_rate = os.getenv("PUBLICSCOPE_OPENAI_OUTPUT_USD_MTOK", "").strip()
    try:
        rates = (Decimal(input_rate), Decimal(output_rate)) if input_rate or output_rate else TERRA_STANDARD_RATES
    except InvalidOperation:
        return None
    review_tokenizer = input_rate or output_rate or os.getenv("PUBLICSCOPE_OPENAI_TOKENIZER_SHA256")
    if (not all(rate.is_finite() for rate in rates)
            or any(rate < minimum for rate, minimum in zip(rates, TERRA_STANDARD_RATES))
            or openai_cost_usd(OPENAI_TOKEN_LIMIT, OPENAI_TOKEN_LIMIT, rates) > OPENAI_COST_LIMIT_USD
            or review_tokenizer and not tokenizer_pin_matches()):
        return None
    return rates


class TerraConnection:
    def __init__(self, vault):
        self.vault = vault
        self.lock = asyncio.Lock()

    def state(self):
        value = self.vault.read("openai") or {}
        if not isinstance(value, dict):
            raise ValueError("Invalid vault record.")
        return value

    def key(self, state):
        if state.get("disabled"):
            return ""
        return state.get("key") or os.getenv("OPENAI_API_KEY", "").strip()

    def verified(self, state):
        return bool(self.key(state) and terra_pins() and state.get("verified") == self.fingerprint(state))

    def fingerprint(self, state):
        value = [OPENAI_MODEL, TERRA_RATE_REVIEW, self.key(state), os.getenv("PUBLICSCOPE_OPENAI_TOKENIZER_SHA256"),
                 str(terra_pins())]
        return sha256(json.dumps(value).encode()).hexdigest()

    def ready_key(self):
        try:
            state = self.state()
            return self.key(state) if self.verified(state) else ""
        except (OSError, ValueError, TypeError):
            return ""

    def status(self):
        try:
            state = self.state()
            if not self.key(state):
                return self.receipt("disconnected" if state.get("disabled") else "missing-key")
            if not terra_pins():
                return self.receipt("missing-pins")
            if self.verified(state):
                return self.receipt("ready")
            return self.receipt(state.get("status") if state.get("status") not in {None, "ready"} else "untested")
        except (OSError, ValueError, TypeError):
            return self.receipt("vault-error")

    @staticmethod
    def receipt(status):
        return {"status": status, "model": OPENAI_MODEL, "checked_at": datetime.now(timezone.utc).isoformat()}

    async def operate(self, request):
        async with self.lock:
            return await self._operate(request)

    async def _operate(self, request):
        action = request.operation
        if action == "status":
            return self.status()
        try:
            if action == "disconnect":
                # Atomically overwrite the credential blob so no legacy key can revive it after a restart.
                self.vault.write("openai", {"disabled": True})
                return self.receipt("disconnected")
            if action == "connect":
                state = {"key": request.key.get_secret_value()}
                self.vault.write("openai", state)
            elif action == "legacy":
                state = self.state()
                if not state.get("key"):
                    state = {"legacy": True}
                    self.vault.write("openai", state)
            else:
                state = self.state()
                if action == "test" and state.get("disabled") and os.getenv("OPENAI_API_KEY", "").strip():
                    state = {}
            if not self.key(state):
                return self.receipt("missing-key")
            if not terra_pins():
                return self.receipt("missing-pins")
            if action == "synthesize" and not self.verified(state):
                return self.receipt("untested")
            fingerprint = self.fingerprint(state)
            if action != "synthesize":
                state.pop("verified", None)
                self.vault.write("openai", state)
        except (OSError, ValueError, TypeError):
            return self.receipt("vault-error")
        try:
            options = request.options or ["public index lead", 0]
            synthesis = action == "synthesize"
            instruction = ("Order the zero-based options for reviewing a pinned lead against the current local evidence. "
                           "Return every option number exactly once." if synthesis else
                           "Return the single permitted option number in the order array.")
            result = await model_json("openai", "publicscope_lead_order" if synthesis else "publicscope_probe",
                instruction, options,
                {"order": ORDINAL_ARRAY}, probe_key=self.key(state))
            required_order = list(range(len(options))) if synthesis else [0]
            if (type(result) is not dict or set(result) != {"order"} or type(result["order"]) is not list
                    or any(type(option) is not int for option in result["order"]) or sorted(result["order"]) != required_order
                    or VERIFIED_USAGE.get() is None):
                raise ValueError("Invalid verification result.")
            status = "ready"
        except httpx.HTTPStatusError as error:
            status = {401: "rejected-key", 403: "rejected-key", 404: "model-unavailable", 429: "quota"}.get(
                error.response.status_code, "unavailable")
        except (TimeoutError, httpx.TimeoutException):
            status = "deadline"
        except httpx.HTTPError:
            status = "unavailable"
        except MODEL_FAILURES as error:
            status = "refused" if str(error) == "Model declined the request" else "schema-error"
        if action != "synthesize":
            if status == "ready" and fingerprint == self.fingerprint(state):
                state["verified"] = fingerprint
            try:
                self.vault.write("openai", {**state, "status": status})
            except (OSError, ValueError):
                return self.receipt("vault-error")
        receipt = self.receipt(status)
        if status == "ready" and (used := VERIFIED_USAGE.get()) and (rates := terra_pins()):
            receipt["usage"] = {"input_tokens": used[0], "completion_tokens": used[1],
                                "estimated_usd": str(openai_cost_usd(*used[:2], rates))}
            if action == "synthesize":
                receipt["order"] = result["order"]
        return receipt


def openai_configured() -> bool:
    if connection := TERRA_CONNECTION.get():
        return bool(connection.ready_key())
    return bool(os.getenv("OPENAI_API_KEY", "").strip())


def openai_model() -> str:
    if TERRA_CONNECTION.get():
        return OPENAI_MODEL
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


async def model_json(provider: ModelProvider, name, instructions, signals, properties, *, probe_key=None):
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
            connection = TERRA_CONNECTION.get()
            key = probe_key or (connection.ready_key() if connection else os.getenv("OPENAI_API_KEY", "").strip())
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
                settings["reasoning_effort"] = "none" if connection or probe_key else "low"
            if connection or probe_key:
                settings["service_tier"] = "default"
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
    if provider == "openai" and (TERRA_CONNECTION.get() or probe_key):
        rates = terra_pins()
        reservation = TERRA_RESERVATION.get()
        # Account for the serialized anonymous input, schema and message framing overhead.
        bound = len(json.dumps({"messages": messages, "response_format": settings["response_format"]},
                               ensure_ascii=True, separators=(",", ":")).encode()) + 128
        if (not rates or bound > OPENAI_TOKEN_LIMIT
                or (not probe_key and (reservation is None or reservation[0]))):
            raise ValueError("The local Terra pin or run allowance is unavailable.")
        if not probe_key:
            reservation[0] = True
    elif provider == "openai" and name in {"publicscope_briefing", "publicscope_steering"}:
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
    deadline = 12 if probe_key else 6
    async with asyncio.timeout(deadline), httpx.AsyncClient(
        transport=transport, follow_redirects=False, trust_env=False, timeout=httpx.Timeout(deadline - 1), headers=headers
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
        if actual != model and not (model == OPENAI_MODEL and isinstance(actual, str)
                                    and re.fullmatch(r"gpt-6\.1-terra-\d{4}-\d{2}-\d{2}", actual)):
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
        elif TERRA_CONNECTION.get() or probe_key:
            raise ValueError("Model usage receipt absent")
        VERIFIED_MODEL.set(actual)
        VERIFIED_SCHEMA.set(sha256(json.dumps(schema, sort_keys=True, separators=(",", ":")).encode()).hexdigest())
    return result
