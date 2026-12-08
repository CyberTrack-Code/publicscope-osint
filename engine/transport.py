"""Bounded client for the registry hosts named in the source inventory."""

from __future__ import annotations

import asyncio
import hashlib
import json
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from functools import cached_property
from urllib.parse import urlsplit

import httpx
from protego import Protego

AGENT = "PublicScope-OSINT"
USER_AGENT = AGENT + "/1.3 (+https://github.com/CyberTrack-Code/publicscope-osint)"
SEC_USER_AGENT = "PublicScope-OSINT/1.3 (local-research@localhost)"
SEC_HOSTS = frozenset({"www.sec.gov", "data.sec.gov"})
HOSTS = frozenset({
    *SEC_HOSTS, "services9.arcgis.com",
    "npiregistry.cms.hhs.gov", "www2.myfloridalicense.com", "api.open.fec.gov",
    "api.github.com", "pub.orcid.org", "www.courtlistener.com", "api.gravatar.com", "dev.to",
    "en.wikipedia.org", "www.wikidata.org", "avatars.githubusercontent.com",
    "gravatar.com", "secure.gravatar.com", "www.gravatar.com",
})
ROBOTS_TTL = 1800
RESPONSE_LIMIT = 2_000_000


class UpstreamError(Exception):
    """Message is safe to show without upstream response text or request secrets."""


class UpstreamBlocked(UpstreamError):
    """The provider declined automated access, authentication, or request rate."""


class UpstreamNotFound(UpstreamError):
    """An exact public identifier did not resolve."""


def retry_delay(value: str, minimum: int) -> float:
    if value.isascii() and value.isdecimal() and len(value) < 8:
        return max(minimum, int(value))
    try:
        resume = parsedate_to_datetime(value)
        if resume.tzinfo is not None:
            return max(minimum, (resume - datetime.now(timezone.utc)).total_seconds())
    except (ValueError, TypeError, OverflowError):
        pass
    return minimum


@dataclass(frozen=True)
class Page:
    url: str
    retrieved_at: datetime
    body: bytes
    status: int
    content_type: str

    @cached_property
    def sha256(self) -> str:
        return hashlib.sha256(self.body).hexdigest()

    def json(self) -> dict:
        try:
            value = json.loads(self.body)
            if isinstance(value, dict):
                return value
        except (ValueError, UnicodeError, RecursionError):
            pass
        raise UpstreamError("The provider returned an unrecognized JSON response.")


class RegistryClient:
    def __init__(self, *, transport: httpx.AsyncBaseTransport | None = None):
        self.http = httpx.AsyncClient(
            timeout=httpx.Timeout(15, connect=5), follow_redirects=False, trust_env=False,
            headers={"User-Agent": USER_AGENT, "Accept-Encoding": "identity"},
            limits=httpx.Limits(max_connections=10), transport=transport,
        )
        self._locks: dict[str, asyncio.Lock] = {}
        self._next: dict[str, float] = {}
        self._cooldowns: dict[str, tuple[float, type[UpstreamError]]] = {}
        self._rules: dict[str, tuple[float, Protego]] = {}

    async def close(self):
        await self.http.aclose()

    async def _request(self, host: str, url: httpx.URL, *, headers=None, delay=1.0) -> Page:
        await asyncio.sleep(max(0, self._next.get(host, 0) - time.monotonic()))
        request_headers = httpx.Headers(headers)
        if host in SEC_HOSTS:
            request_headers["User-Agent"] = SEC_USER_AGENT
        try:
            async with asyncio.timeout(18), self.http.stream("GET", url, headers=request_headers) as response:
                if response.status_code == 429:
                    until = time.monotonic() + retry_delay(response.headers.get("Retry-After", ""), 60)
                    self._cooldowns[host] = (until, UpstreamBlocked)
                    raise UpstreamBlocked("The provider rate-limited this workstation. Try again later.")
                if response.headers.get("cf-mitigated", "").casefold() == "challenge":
                    raise UpstreamBlocked("The provider requires an interactive browser challenge.")
                if response.status_code >= 500:
                    until = time.monotonic() + retry_delay(response.headers.get("Retry-After", ""), 15)
                    self._cooldowns[host] = (until, UpstreamError)
                    raise UpstreamError(f"The provider returned HTTP {response.status_code}.")
                if response.headers.get("Content-Encoding", "identity").lower() not in {"identity", "gzip", "deflate", "br", "zstd"}:
                    raise UpstreamError("The provider used an unsupported response encoding.")
                body = bytearray()
                limit = 512_000 if url.path == "/robots.txt" else RESPONSE_LIMIT
                if host == "www2.myfloridalicense.com" and url.path.endswith("/lic08el.csv"):
                    limit = 4_500_000
                async for chunk in response.aiter_bytes(16_384):
                    body.extend(chunk)
                    if len(body) > limit:
                        raise UpstreamError("The provider response exceeded the size limit.")
                return Page(str(response.url), datetime.now(timezone.utc), bytes(body), response.status_code,
                            response.headers.get("content-type", ""))
        except (httpx.HTTPError, TimeoutError, ValueError):
            raise UpstreamError("The provider connection failed or timed out.") from None
        finally:
            self._next[host] = max(self._next.get(host, 0), time.monotonic() + delay)

    async def _robots(self, host: str) -> Protego:
        cached = self._rules.get(host)
        if cached and cached[0] > time.monotonic():
            return cached[1]
        page = await self._request(host, httpx.URL(f"https://{host}/robots.txt"))
        if page.status == 200 and "html" not in page.content_type:
            rules = Protego.parse(page.body.decode("utf-8", errors="replace"))
        elif page.status in {404, 410} or (
            # This ArcGIS service returns a fixed application-level invalid-URL response.
            host == "services9.arcgis.com" and page.status == 403 and page.body.strip() == b"Invalid URL"
        ) or (
            # CMS serves its SPA shell for undefined paths, including robots.txt.
            host == "npiregistry.cms.hhs.gov" and page.status == 200
            and b"<app-root></app-root>" in page.body and b"NPPES NPI Registry" in page.body
        ):
            rules = Protego.parse("")
        elif page.status in {401, 403} and host in SEC_HOSTS:
            # RFC 9309 allows a fetch when robots is unavailable with 4xx.
            # Published EDGAR fair-access limits apply. The actual endpoint must still authorize access.
            rules = Protego.parse("")
        else:
            error = UpstreamBlocked if page.status in {401, 403} else UpstreamError
            raise error(f"The provider's robots policy could not be checked (HTTP {page.status}).")
        self._rules[host] = (time.monotonic() + ROBOTS_TTL, rules)
        return rules

    async def get(self, url: str, *, params=None, headers=None) -> Page:
        parsed = urlsplit(url)
        host = parsed.hostname
        if parsed.scheme != "https" or host not in HOSTS or parsed.netloc != host or parsed.fragment:
            raise UpstreamError("Provider URL is outside the registry allowlist.")
        target = httpx.URL(url) if params is None else httpx.URL(url, params=params)
        lock = self._locks.setdefault(host, asyncio.Lock())
        async with lock:
            cooldown = self._cooldowns.get(host)
            if cooldown and cooldown[0] > time.monotonic():
                raise cooldown[1]("The provider is in its cooldown period.")
            rules = await self._robots(host)
            if not rules.can_fetch(str(target), AGENT):
                raise UpstreamBlocked("The provider disallows automated access to this path in robots.txt.")
            delay = max(1.0, rules.crawl_delay(AGENT) or 0)
            rate = rules.request_rate(AGENT)
            if rate and rate.requests:
                delay = max(delay, rate.seconds / rate.requests)
            page = await self._request(host, target, headers=headers, delay=delay)
            if page.status in {401, 403}:
                raise UpstreamBlocked(f"The provider denied the API request (HTTP {page.status}).")
            if page.status == 404:
                raise UpstreamNotFound("The public identifier was not found.")
            if not 200 <= page.status < 300:
                raise UpstreamError(f"The provider returned HTTP {page.status}.")
            return page
