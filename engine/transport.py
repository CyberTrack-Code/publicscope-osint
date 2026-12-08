"""Bounded client for the registry hosts named in the source inventory."""

from __future__ import annotations

import asyncio
import hashlib
import json
import time
from dataclasses import dataclass
from functools import cached_property
from datetime import datetime, timezone
from urllib.parse import urlsplit

import httpx
from protego import Protego

AGENT = "PublicScope-OSINT"
USER_AGENT = AGENT + "/1.0 (+https://github.com/CyberTrack-Code/publicscope-osint)"
HOSTS = frozenset({
    "search.sunbiz.org", "www.sec.gov", "data.sec.gov", "services9.arcgis.com",
    "npiregistry.cms.hhs.gov", "www2.myfloridalicense.com", "api.open.fec.gov",
    "dos.elections.myflorida.com", "api.github.com", "pub.orcid.org", "www.courtlistener.com",
})
ROBOTS_TTL = 1800
RESPONSE_LIMIT = 2_000_000


class UpstreamError(Exception):
    """Message is safe to show without upstream response text or request secrets."""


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
        self._rules: dict[str, tuple[float, Protego]] = {}

    async def close(self):
        await self.http.aclose()

    async def _request(self, host: str, method: str, url: httpx.URL, *, data=None, headers=None, delay=1.0) -> Page:
        await asyncio.sleep(max(0, self._next.get(host, 0) - time.monotonic()))
        try:
            async with asyncio.timeout(18), self.http.stream(method, url, data=data, headers=headers) as response:
                if response.status_code == 429:
                    retry = response.headers.get("Retry-After", "")
                    self._next[host] = time.monotonic() + max(60, min(3600, int(retry) if retry.isascii() and retry.isdigit() and len(retry) < 8 else 60))
                    raise UpstreamError("The provider rate-limited this workstation. Try again later.")
                if response.headers.get("cf-mitigated", "").casefold() == "challenge":
                    raise UpstreamError("The provider requires an interactive browser challenge.")
                if response.status_code >= 500:
                    self._next[host] = time.monotonic() + 15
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
        except (httpx.HTTPError, TimeoutError):
            raise UpstreamError("The provider connection failed or timed out.") from None
        finally:
            self._next[host] = max(self._next.get(host, 0), time.monotonic() + delay)

    async def _robots(self, host: str) -> Protego:
        cached = self._rules.get(host)
        if cached and cached[0] > time.monotonic():
            return cached[1]
        page = await self._request(host, "GET", httpx.URL(f"https://{host}/robots.txt"))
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
        elif page.status in {401, 403} and host in {"www.sec.gov", "data.sec.gov"}:
            # RFC 9309 allows a fetch when robots is unavailable with 4xx.
            # Published EDGAR fair-access limits apply. The actual endpoint must still authorize access.
            rules = Protego.parse("")
        else:
            raise UpstreamError(f"The provider's robots policy was unavailable (HTTP {page.status}).")
        self._rules[host] = (time.monotonic() + ROBOTS_TTL, rules)
        return rules

    async def get(self, url: str, *, params=None, headers=None) -> Page:
        return await self._fetch("GET", url, params=params, headers=headers)

    async def post_form(self, url: str, *, data: dict[str, str]) -> Page:
        return await self._fetch("POST", url, data=data)

    async def _fetch(self, method: str, url: str, *, params=None, data=None, headers=None) -> Page:
        parsed = urlsplit(url)
        host = parsed.hostname
        if parsed.scheme != "https" or host not in HOSTS or parsed.netloc != host or parsed.fragment:
            raise UpstreamError("Provider URL is outside the registry allowlist.")
        target = httpx.URL(url) if params is None else httpx.URL(url, params=params)
        lock = self._locks.setdefault(host, asyncio.Lock())
        async with lock:
            if self._next.get(host, 0) - time.monotonic() > 8:
                raise UpstreamError("The provider is in its cooldown period.")
            rules = await self._robots(host)
            if not rules.can_fetch(str(target), AGENT):
                raise UpstreamError("The provider disallows automated access to this path in robots.txt.")
            delay = max(1.0, rules.crawl_delay(AGENT) or 0)
            rate = rules.request_rate(AGENT)
            if rate and rate.requests:
                delay = max(delay, rate.seconds / rate.requests)
            page = await self._request(host, method, target, data=data, headers=headers, delay=delay)
            if not 200 <= page.status < 300:
                raise UpstreamError(f"The provider returned HTTP {page.status}.")
            return page
