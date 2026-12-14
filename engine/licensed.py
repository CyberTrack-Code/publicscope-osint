"""Review, authorize and dispatch one licensed query. No lead enters discovery or storage."""

import asyncio
import ctypes as c
import hashlib
import hmac
import json
import re
import sys
import time
from ctypes import wintypes as w
from datetime import datetime, timedelta, timezone
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, SecretStr, StrictBool, model_validator

from .models import public_url
from .record_policy import allowed_value
from .registries import index_batch, tavily_terms
from .snapshots import format_phone, phone_digits
from .transport import UpstreamBlocked, UpstreamError, UpstreamRateLimited

Provider = Literal["brave", "tavily", "serper"]
LABELS = {"brave": "Brave Search", "tavily": "Tavily", "serper": "Serper"}
CONTROL = "Florida Department of Business and Professional Regulation"
PUBLIC_TOPIC = re.compile(r"\b(?:department|agency|university|municipal|public records|commission|library|corporation|organization|county|city council|board|llc|inc)\b", re.I)


class Credential(c.Structure):
    _fields_ = [("flags", w.DWORD), ("type", w.DWORD), ("target", w.LPWSTR), ("comment", w.LPWSTR),
                ("last_written", w.FILETIME), ("size", w.DWORD), ("blob", c.POINTER(c.c_ubyte)),
                ("persist", w.DWORD), ("attribute_count", w.DWORD), ("attributes", c.c_void_p),
                ("alias", w.LPWSTR), ("username", w.LPWSTR)]


class WindowsCredentials:
    def __init__(self, namespace):
        self.prefix = "PublicScope-OSINT/licensed/" + hashlib.sha256(namespace.encode()).hexdigest()[:16] + "/"

    @staticmethod
    def api():
        if sys.platform != "win32":
            raise OSError("Windows Credential Manager is unavailable.")
        api = c.WinDLL("Advapi32", use_last_error=True)
        api.CredReadW.argtypes = [w.LPCWSTR, w.DWORD, w.DWORD, c.POINTER(c.POINTER(Credential))]
        api.CredWriteW.argtypes = [c.POINTER(Credential), w.DWORD]
        api.CredDeleteW.argtypes = [w.LPCWSTR, w.DWORD, w.DWORD]
        api.CredFree.argtypes = [c.c_void_p]
        api.CredFree.restype = None
        return api

    def read(self, provider):
        api = self.api()
        result = c.POINTER(Credential)()
        if not api.CredReadW(self.prefix + provider, 1, 0, c.byref(result)):
            if c.get_last_error() == 1168:
                return None
            raise OSError("Windows Credential Manager could not read the provider.")
        try:
            return json.loads(c.string_at(result.contents.blob, result.contents.size))
        finally:
            api.CredFree(result)

    def write(self, provider, value):
        api = self.api()
        raw = json.dumps(value, ensure_ascii=False, separators=(",", ":")).encode()
        if len(raw) > 2560:
            raise ValueError("The credential and approval exceed the local credential capacity.")
        buffer = (c.c_ubyte * len(raw)).from_buffer_copy(raw)
        record = Credential(type=1, target=self.prefix + provider, size=len(raw), blob=buffer,
                            persist=2, username="PublicScope-OSINT")
        try:
            if not api.CredWriteW(c.byref(record), 0):
                raise OSError("Windows Credential Manager rejected the credential.")
        finally:
            c.memset(buffer, 0, len(raw))

    def delete(self, provider):
        if not self.api().CredDeleteW(self.prefix + provider, 1, 0) and c.get_last_error() != 1168:
            raise OSError("Windows Credential Manager could not remove the provider.")


class Approval(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    account: str = Field(min_length=1, max_length=80)
    plan: str = Field(min_length=1, max_length=60)
    agreement: str = Field(min_length=1, max_length=80)
    terms_version: str = Field(min_length=1, max_length=80)
    approval_url: str = Field(max_length=300)
    jurisdiction: str = Field(min_length=1, max_length=80)
    fields: Literal["url", "title-url", "title-url-snippet"]
    expires_at: datetime
    balance_verified_at: datetime
    free_remaining: int = Field(ge=1, le=100_000, strict=True)
    trial_ceiling: int = Field(default=0, ge=0, le=100_000, strict=True)
    written_organization_scope: Literal[True]
    written_subject_scope: StrictBool = False
    written_business_phone_scope: StrictBool = False
    downstream_and_retention_reviewed: Literal[True]
    zero_charge_no_topup: Literal[True]
    upstream_rights: Literal[True]

    @model_validator(mode="after")
    def dates(self):
        public_url(self.approval_url)
        if self.expires_at.utcoffset() is None or self.balance_verified_at.utcoffset() is None:
            raise ValueError("Provider review and expiry times need a UTC offset.")
        return self

    def valid_until(self):
        return min(self.expires_at, self.balance_verified_at + timedelta(days=1))


class LicensedRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    operation: Literal["status", "connect", "disconnect", "preview", "search"]
    provider: Provider
    purpose: Literal["organization", "subject", "phone"] = "organization"
    owner_token: str | None = Field(default=None, pattern=r"^[a-f0-9]{64}$")
    key: SecretStr | None = Field(default=None, min_length=8, max_length=240)
    approval: Approval | None = None
    query: str | None = Field(default=None, max_length=180)
    queries: list[str] | None = Field(default=None, min_length=2, max_length=3)
    preview_token: str | None = Field(default=None, pattern=r"^\d{10}\.[a-f0-9]{64}$")
    consent: StrictBool = False

    @model_validator(mode="after")
    def action(self):
        connect, preview, send = self.operation == "connect", self.operation in {"preview", "search"}, self.operation == "search"
        if ((self.approval is not None) != connect or (self.key is not None) != connect
                or (self.owner_token is not None) != preview or self.consent != send
                or (self.preview_token is not None) != send or (not preview and self.query is not None)
                or (self.queries is not None and (self.query is not None or not preview or self.purpose != "subject"))
                or (self.purpose != "organization" and (self.provider != "tavily" or not preview))):
            raise ValueError("Complete the fields for this provider action.")
        if self.key and not re.fullmatch(r"[A-Za-z0-9._~-]+", self.key.get_secret_value()):
            raise ValueError("Enter the provider API key without whitespace or prefixes.")
        return self


def organization_terms(value):
    terms = " ".join((value or "").split())
    if not re.fullmatch(r"[A-Za-z ., &'()-]{3,150}", terms) or not PUBLIC_TOPIC.search(terms) or not allowed_value(terms):
        return ""
    return terms


PHONE_PUBLISHERS = frozenset({"www.myfloridalicense.com", "www2.myfloridalicense.com",
                              "mqa-internet.doh.state.fl.us", "www.floridabar.org", "npiregistry.cms.hhs.gov",
                              "search.sunbiz.org", "dos.fl.gov"})
BROKERS = {"truepeoplesearch.com", "whitepages.com", "spokeo.com", "beenverified.com", "fastpeoplesearch.com",
           "intelius.com", "peoplefinders.com", "radaris.com", "usphonebook.com"}
CONTACT = re.compile(r"(?i)\b(?:business|practice|office|work|registry)\s+(?:telephone|phone|tel)[\s:#-]*"
                     r"((?:\+?1[ .-]?)?(?:\([2-9][0-9]{2}\)|[2-9][0-9]{2})[ .-]?[2-9][0-9]{2}[ .-]?[0-9]{4})(?!\d)")


def licensed_tavily_rows(rows, approval, *, phone=""):
    from urllib.parse import urlsplit

    if not isinstance(rows, list):
        return rows, {}
    filtered, phones = [], {}
    for row in rows[:20]:
        if not isinstance(row, dict) or not isinstance(row.get("url"), str):
            continue
        try:
            host = urlsplit(row["url"]).hostname or ""
        except ValueError:
            continue
        if any(host == broker or host.endswith("." + broker) for broker in BROKERS) or phone and host not in PHONE_PUBLISHERS:
            continue
        if approval.written_business_phone_scope and approval.fields == "title-url-snippet" and host in PHONE_PUBLISHERS:
            snippet = row.get("content")
            if isinstance(snippet, str):
                business = {digits for match in CONTACT.finditer(snippet[:2000])
                            if (digits := phone_digits(match.group(1))) and (not phone or digits == phone)}
                if business:
                    phones[row["url"]] = [format_phone(digits) for digits in sorted(business)[:3]]
        filtered.append(row)
    return filtered, phones


class LicensedSearch:
    def __init__(self, store, client, seal, credentials):
        self.store, self.client, self.seal, self.credentials = store, client, seal, credentials
        self.lock = asyncio.Lock()
        self.consumed = {}

    def ticket(self, spec, config, terms, expiry):
        data = json.dumps([spec.provider, spec.purpose, spec.owner_token, config, terms, expiry], sort_keys=True).encode()
        return f"{expiry}.{hmac.new(self.seal, data, hashlib.sha256).hexdigest()}"

    async def operate(self, spec):
        async with self.lock:
            return await self._operate(spec)

    async def _operate(self, spec):
        provider, now = spec.provider, datetime.now(timezone.utc)
        if spec.operation == "connect":
            if not spec.approval.balance_verified_at <= now < spec.approval.valid_until() or (
                provider == "serper" and not spec.approval.trial_ceiling
            ):
                raise ValueError("Verify current free credits, expiry and the Serper lifetime allowance.")
            self.credentials.write(provider, {"key": spec.key.get_secret_value(), "approval": spec.approval.model_dump(mode="json"),
                                              "tested": False})
            return {"status": "needs test"}
        if spec.operation == "disconnect":
            self.credentials.delete(provider)
            return {"status": "disconnected"}
        config = self.credentials.read(provider)
        if not config:
            return {"status": "policy disabled", "detail": "Connect a provider with reviewed written rights first."}
        approval = Approval.model_validate(config["approval"])
        if not approval.balance_verified_at <= now < approval.valid_until():
            return {"status": "policy disabled", "detail": "The rights or verified free balance have expired."}
        if spec.operation == "status":
            return {"status": "ready" if config["tested"] else "needs test", "expires_at": approval.valid_until().isoformat(),
                    "subject_search": provider == "tavily" and approval.written_subject_scope,
                    "business_phone_search": provider == "tavily" and approval.written_business_phone_scope}
        if spec.operation == "search" and spec.preview_token in self.consumed:
            raise ValueError("Preview the provider and exact terms again before sending.")
        control = not config["tested"]
        phone = ""
        if spec.purpose == "subject":
            if control or not approval.written_subject_scope:
                return {"status": "policy disabled", "detail": "Tavily requires reviewed written name or handle search rights and a completed setup test."}
            requested = spec.queries or [spec.query]
            angles = [tavily_terms(query) for query in requested]
            if not all(angles) or len(set(angles)) != len(angles):
                return {"status": "skipped", "detail": "Enter a name or handle and locality using ordinary search terms."}
            terms = angles if spec.queries else angles[0]
        elif spec.purpose == "phone":
            phone = phone_digits(spec.query or "")
            if (control or not approval.written_business_phone_scope or not phone
                    or not await asyncio.to_thread(self.store.search_registry_phone, phone)):
                return {"status": "policy disabled", "detail": "Tavily needs written business-phone rights and an active cited registry match."}
            terms = f'"{phone[:3]}-{phone[3:6]}-{phone[6:]}" OR "{format_phone(phone)}"'
        else:
            terms = CONTROL if control else organization_terms(spec.query)
        if not terms:
            return {"status": "skipped", "detail": "Use an approved public organization or public records topic."}
        if spec.operation == "preview":
            preview_terms = {"queries": terms} if isinstance(terms, list) else {"query": terms}
            return {"status": "preview", **preview_terms, "provider": LABELS[provider], "control": control,
                    "preview_token": self.ticket(spec, config, terms, int(time.time()) + 120)}
        expiry = int(spec.preview_token.partition(".")[0])
        self.consumed = {ticket: until for ticket, until in self.consumed.items() if until > time.time()}
        if (not time.time() < expiry <= time.time() + 120 or spec.preview_token in self.consumed
                or not hmac.compare_digest(spec.preview_token, self.ticket(spec, config, terms, expiry))):
            raise ValueError("Preview the provider and exact terms again before sending.")
        if len(self.consumed) >= 256:
            return {"status": "rate-limited", "detail": "The local preview queue is full."}
        self.consumed[spec.preview_token] = expiry

        def permit():
            return time.time() < expiry and datetime.now(timezone.utc) < approval.valid_until()

        queries = terms if isinstance(terms, list) else [terms]
        reserved = False

        async def reserve():
            nonlocal reserved
            if not reserved:
                reserved = await asyncio.to_thread(self.store.reserve_licensed, provider, bool(approval.trial_ceiling),
                                                   datetime.now(timezone.utc), approval.balance_verified_at,
                                                   approval.free_remaining, approval.trial_ceiling, len(queries))
            return reserved

        try:
            if len(queries) > 1:
                leads = {}
                for query in queries:
                    page = await self.client.licensed_search(provider, query, config["key"], permit, reserve)
                    rows, phones = licensed_tavily_rows(page.json().get("results"), approval)
                    batch = index_batch(page, rows, LABELS[provider], "results", hop=1, limit=5,
                                        show_title=approval.fields != "url")
                    for lead in batch.leads:
                        lead.published_phones = phones.get(lead.url, [])
                        leads.setdefault(lead.url, lead)
                until = min(approval.valid_until(), datetime.now(timezone.utc) + timedelta(minutes=15))
                return {"status": "ok" if leads else "empty", "leads": list(leads.values()), "expires_at": until.isoformat()}
            scope = {"include_domains": sorted(PHONE_PUBLISHERS)} if phone else {}
            page = await self.client.licensed_search(provider, terms, config["key"], permit, reserve, **scope)
            data = page.json()
            phones = {}
            if provider == "brave":
                web = data.get("web")
                rows = web.get("results") if isinstance(web, dict) else [] if "web" not in data and data.get("type") == "search" else None
                locator, snippet = "web.results", "description"
            elif provider == "tavily":
                rows, phones = licensed_tavily_rows(data.get("results"), approval, phone=phone)
                locator, snippet = "results", ""
            else:
                organic = data.get("organic")
                rows = [{**row, "url": row.get("link")} if isinstance(row, dict) else row for row in organic] if isinstance(organic, list) else None
                locator, snippet = "organic", "snippet"
            batch = index_batch(page, rows, LABELS[provider], locator, hop=1, limit=5,
                                snippet_field=snippet if approval.fields == "title-url-snippet" else "",
                                show_title=approval.fields != "url")
            for lead in batch.leads:
                lead.published_phones = phones.get(lead.url, [])
            if control and batch.leads:
                self.credentials.write(provider, {**config, "tested": True})
            until = min(approval.valid_until(), datetime.now(timezone.utc) + timedelta(minutes=15))
            return {"status": batch.status, "detail": "Setup control completed." if control and batch.leads else batch.detail,
                    "expires_at": until.isoformat(), "leads": batch.leads}
        except UpstreamRateLimited as error:
            return {"status": "rate-limited", "detail": str(error)}
        except UpstreamBlocked as error:
            return {"status": "blocked", "detail": str(error)}
        except UpstreamError as error:
            return {"status": "unavailable", "detail": str(error)}
