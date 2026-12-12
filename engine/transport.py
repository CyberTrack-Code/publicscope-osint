"""Bounded client for the registry hosts named in the source inventory."""

from __future__ import annotations

import asyncio
import hashlib
import ipaddress
import json
import os
import re
import socket
import time
from contextvars import ContextVar
from dataclasses import dataclass
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from functools import cached_property
from http.cookiejar import CookieJar, DefaultCookiePolicy
from urllib.parse import urlsplit

import httpcore
import httpx
from httpcore._backends.auto import AutoBackend
from protego import Protego

AGENT = "PublicScope-OSINT"
USER_AGENT = AGENT + "/5.0 (+https://github.com/CyberTrack-Code/publicscope-osint)"
SEC_USER_AGENT = AGENT + "/5.0"
SEC_HOSTS = frozenset({"www.sec.gov", "data.sec.gov"})
HOSTS = frozenset({
    *SEC_HOSTS, "services9.arcgis.com",
    "npiregistry.cms.hhs.gov", "www2.myfloridalicense.com", "api.open.fec.gov",
    "api.github.com", "pub.orcid.org", "www.courtlistener.com", "api.gravatar.com", "dev.to",
    "en.wikipedia.org", "www.wikidata.org", "avatars.githubusercontent.com",
    "gravatar.com", "secure.gravatar.com", "www.gravatar.com",
    "api.search.brave.com", "vgispublic.ocpafl.org", "gisweb.miamidade.gov", "gis.polkfl.gov", "egisportal.pinellas.gov",
    "gis.pbcgov.org",
})
ROUTES = {
    "www.sec.gov": r"/(?:files/company_tickers\.json|Archives/edgar/cik-lookup-data\.txt|Archives/edgar/data/[0-9]+/[0-9]{18}/[A-Za-z0-9_.-]+\.xml)",
    "data.sec.gov": r"/submissions/CIK[0-9]{10}\.json",
    "services9.arcgis.com": r"/Gh9awoU677aKree0/ArcGIS/rest/services/Florida_Statewide_Cadastral/FeatureServer/0/query",
    "vgispublic.ocpafl.org": r"/server/rest/services/Nearby_Amenities_MIL1/MapServer/14/query",
    "gisweb.miamidade.gov": r"/arcgis/rest/services/MD_LandInformation/MapServer/24/query",
    "gis.polkfl.gov": r"/hosting/rest/services/Accela/APO_Layer_Map/MapServer/7/query",
    "egisportal.pinellas.gov": r"/portalagsfed/rest/services/Accela/AccelaMobile/MapServer/2/query",
    "gis.pbcgov.org": r"/hosting/rest/services/Parcels/(?:PARCELS_DETAILS/MapServer/14|PARCEL_Data/MapServer/7)/query",
    "npiregistry.cms.hhs.gov": r"/api/?",
    "www2.myfloridalicense.com": r"/sto/file_download/extracts/(?:lic08el|lic48auc|RE_rgn(?:[1-9]|10|12|13)|RealEstateCorpLicense)\.csv",
    "api.open.fec.gov": r"/v1/schedules/schedule_a/",
    "api.github.com": r"/(?:search/users|users/[A-Za-z0-9][A-Za-z0-9-]{0,38})",
    "pub.orcid.org": r"/v3\.0/(?:expanded-search|[0-9]{4}(?:-[0-9]{4}){2}-[0-9]{3}[0-9X]/person)",
    "www.courtlistener.com": r"/api/rest/v4/search/",
    "api.gravatar.com": r"/v3/profiles/[A-Za-z0-9][A-Za-z0-9_.-]{0,38}",
    "dev.to": r"/api/users/by_username", "en.wikipedia.org": r"/w/api\.php", "www.wikidata.org": r"/w/api\.php",
    "avatars.githubusercontent.com": r"/u/[0-9]+", "api.search.brave.com": r"/res/v1/web/search",
    **{host: r"/avatar/(?:[a-fA-F0-9]{32}|[a-fA-F0-9]{64})" for host in
       ("gravatar.com", "www.gravatar.com", "secure.gravatar.com")},
}
DISPATCH = ContextVar("publicscope_dispatch", default=None)
QUEUE = ContextVar("publicscope_queue", default=None)
ROBOTS_TTL = 1800
RESPONSE_LIMIT = 2_000_000


class UpstreamError(Exception):
    """Message is safe to show without upstream response text or request secrets."""


class UpstreamBlocked(UpstreamError):
    """The provider declined automated access, authentication, or request rate."""


class UpstreamNotFound(UpstreamError):
    """An exact public identifier did not resolve."""


class UpstreamRateLimited(UpstreamBlocked):
    """The provider or local quota prevents dispatch."""


class UpstreamCapped(UpstreamError):
    """The run's dispatch budget prevented dispatch."""


class RejectCookies(DefaultCookiePolicy):
    def set_ok(self, cookie, request):
        return False


class PublicNetwork(AutoBackend):
    async def connect_tcp(self, host, port, timeout=None, local_address=None, socket_options=None):
        loop = asyncio.get_running_loop()
        async with asyncio.timeout(timeout):
            entries = await loop.getaddrinfo(host, port, type=socket.SOCK_STREAM)
            addresses = list(dict.fromkeys(entry[4][0] for entry in entries))
            if not addresses or any(not public_address(address) for address in addresses):
                raise httpcore.ConnectError("Provider DNS did not resolve to public addresses.")
            # Pass a numeric address to the socket. TLS still uses the original HTTP origin hostname.
            for address in addresses:
                try:
                    return await super().connect_tcp(address, port, timeout, local_address, socket_options)
                except httpcore.ConnectError:
                    continue
            raise httpcore.ConnectError("No provider address accepted the connection.")


def public_address(address: str) -> bool:
    ip = ipaddress.ip_address(address)
    return ip.is_global and not (ip.is_multicast or ip.is_reserved or ip.is_unspecified)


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
    def __init__(self, *, transport: httpx.AsyncBaseTransport | None = None, quota=None):
        if transport is None:
            transport = httpx.AsyncHTTPTransport(trust_env=False, retries=0, limits=httpx.Limits(max_connections=10))
            # httpx 0.28 delegates TCP connections to the pinned httpcore pool.
            transport._pool._network_backend = PublicNetwork()
        self.http = httpx.AsyncClient(
            timeout=httpx.Timeout(15, connect=5), follow_redirects=False, trust_env=False,
            headers={"User-Agent": USER_AGENT, "Accept-Encoding": "identity"},
            limits=httpx.Limits(max_connections=10), transport=transport, cookies=CookieJar(policy=RejectCookies()),
        )
        self.quota = quota
        self._locks: dict[str, asyncio.Lock] = {}
        self._next: dict[str, float] = {}
        self._cooldowns: dict[str, tuple[float, type[UpstreamError]]] = {}
        self._rules: dict[tuple[str, str], tuple[float, Protego]] = {}

    async def close(self):
        await self.http.aclose()

    @staticmethod
    def group(host):
        return "SEC" if host in SEC_HOSTS else host

    @staticmethod
    def agent(host):
        if host not in SEC_HOSTS:
            return USER_AGENT
        contact = os.environ.get("PUBLICSCOPE_SEC_CONTACT", "").strip()
        if re.fullmatch(r"[A-Za-z0-9._+%-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}", contact):
            return f"{SEC_USER_AGENT} ({contact})"
        return SEC_USER_AGENT

    def _cooldown(self, host, seconds, reason):
        group = self.group(host)
        self._cooldowns[group] = (time.monotonic() + seconds, reason)
        if self.quota:
            self.quota.defer(group, time.time() + seconds, reason is UpstreamRateLimited)

    async def _request(self, host: str, url: httpx.URL, *, headers=None, delay=1.0) -> Page:
        group = self.group(host)
        if queued := QUEUE.get():
            queued(str(url))
        await asyncio.sleep(max(0, self._next.get(group, 0) - time.monotonic()))
        request_headers = httpx.Headers(headers)
        request_headers["User-Agent"] = self.agent(host)
        dispatch = DISPATCH.get()
        if self.quota:
            cooldown, limited, available = await asyncio.to_thread(self.quota.next_dispatch, group, time.time(), delay)
            if cooldown:
                error = UpstreamRateLimited if limited else UpstreamError
                raise error("The provider is in a persisted quota or cooldown period.")
            if available > time.time():
                await asyncio.sleep(available - time.time())
            allowed, limited = await asyncio.to_thread(self.quota.take, group, time.time(), delay,
                                                       request_headers.get("X-Api-Key") == "DEMO_KEY")
            if not allowed:
                error = UpstreamRateLimited if limited else UpstreamError
                raise error("The provider is in a persisted quota or cooldown period.")
        if dispatch:
            dispatch(str(url), url.path == "/robots.txt")
        try:
            async with asyncio.timeout(18), self.http.stream("GET", url, headers=request_headers) as response:
                if response.status_code == 429:
                    self._cooldown(host, retry_delay(response.headers.get("Retry-After", ""), 60), UpstreamRateLimited)
                    raise UpstreamRateLimited("The provider rate-limited this workstation. Try again later.")
                if response.headers.get("cf-mitigated", "").casefold() == "challenge":
                    raise UpstreamBlocked("The provider requires an interactive browser challenge.")
                if response.status_code >= 500:
                    self._cooldown(host, retry_delay(response.headers.get("Retry-After", ""), 15), UpstreamError)
                    raise UpstreamError(f"The provider returned HTTP {response.status_code}.")
                if response.headers.get("x-ratelimit-remaining") == "0" or response.headers.get("ratelimit-remaining") == "0":
                    reset = response.headers.get("x-ratelimit-reset", "")
                    seconds = max(60, float(reset) - time.time()) if reset.isdecimal() and len(reset) < 12 else 60
                    self._cooldown(host, max(seconds, retry_delay(response.headers.get("Retry-After", ""), 60)), UpstreamRateLimited)
                if response.headers.get("Content-Encoding", "identity").lower() not in {"identity", "gzip", "deflate", "br", "zstd"}:
                    raise UpstreamError("The provider used an unsupported response encoding.")
                body = bytearray()
                limit = 512_000 if url.path == "/robots.txt" else RESPONSE_LIMIT
                if host == "www2.myfloridalicense.com" and url.path.endswith(".csv"):
                    limit = 30_000_000 if "/RE_rgn" in url.path else 6_000_000
                if url.path == "/Archives/edgar/cik-lookup-data.txt":
                    limit = 20_000_000
                async for chunk in response.aiter_bytes(16_384):
                    body.extend(chunk)
                    if len(body) > limit:
                        raise UpstreamError("The provider response exceeded the size limit.")
                return Page(str(response.url), datetime.now(timezone.utc), bytes(body), response.status_code,
                            response.headers.get("content-type", ""))
        except (httpx.HTTPError, TimeoutError, ValueError, OSError):
            raise UpstreamError("The provider connection failed or timed out.") from None
        finally:
            self._next[group] = max(self._next.get(group, 0), time.monotonic() + delay)

    async def _robots(self, host: str) -> Protego:
        key = (host, self.agent(host))
        cached = self._rules.get(key)
        if cached and cached[0] > time.monotonic():
            return cached[1]
        page = await self._request(host, httpx.URL(f"https://{host}/robots.txt"))
        if page.status == 200 and page.content_type.casefold().startswith("text/plain"):
            try:
                text = page.body.decode("utf-8-sig", errors="strict")
            except UnicodeError:
                raise UpstreamBlocked("The provider's robots policy uses an unreadable encoding.") from None
            if any(line.strip() and not line.lstrip().startswith("#") for line in text.splitlines()) and not re.search(
                    r"^\s*(?:user-agent|sitemap)\s*:", text, re.I | re.M):
                raise UpstreamBlocked("The provider's robots policy does not have a recognized layout.")
            rules = Protego.parse(text)
        elif page.status in {404, 410}:
            rules = Protego.parse("")
        else:
            raise UpstreamBlocked(f"The provider's robots policy could not be checked (HTTP {page.status}).")
        self._rules[key] = (time.monotonic() + ROBOTS_TTL, rules)
        return rules

    async def get(self, url: str, *, params=None, headers=None) -> Page:
        parsed = urlsplit(url)
        host = parsed.hostname
        if (parsed.scheme != "https" or host not in HOSTS or parsed.netloc != host or parsed.fragment
                or not re.fullmatch(ROUTES[host], parsed.path)):
            raise UpstreamError("Provider URL is outside the registry allowlist.")
        supplied = httpx.Headers(headers)
        allowed_headers = {"accept"}
        if host == "api.open.fec.gov":
            allowed_headers.add("x-api-key")
        if host == "api.search.brave.com" and DISPATCH.get():
            allowed_headers.add("x-subscription-token")
        if set(supplied.keys()) - allowed_headers:
            raise UpstreamError("Provider headers are outside the registry allowlist.")
        if host in SEC_HOSTS and self.agent(host) == SEC_USER_AGENT:
            raise UpstreamBlocked("Set a monitored SEC contact address to enable EDGAR automation.")
        target = httpx.URL(url) if params is None else httpx.URL(url, params=params)
        group = self.group(host)
        lock = self._locks.setdefault(group, asyncio.Lock())
        async with lock:
            cooldown = self._cooldowns.get(group)
            if cooldown and cooldown[0] > time.monotonic():
                raise cooldown[1]("The provider is in its cooldown period.")
            rules = await self._robots(host)
            agent = self.agent(host)
            if not rules.can_fetch(str(target), agent):
                raise UpstreamBlocked("The provider disallows automated access to this path in robots.txt.")
            delay = max(1.0, rules.crawl_delay(agent) or 0)
            rate = rules.request_rate(agent)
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
