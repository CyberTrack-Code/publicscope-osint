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
USER_AGENT = AGENT + "/13.7 (+https://github.com/CyberTrack-Code/publicscope-osint)"
SEC_USER_AGENT = AGENT + "/13.7"
SEC_CONTACT = "publicscope-osint@users.noreply.github.com"
SEC_HOSTS = frozenset({"www.sec.gov", "data.sec.gov"})
HOSTS = frozenset({
    *SEC_HOSTS, "services9.arcgis.com",
    "npiregistry.cms.hhs.gov", "www2.myfloridalicense.com", "api.open.fec.gov",
    "api.github.com", "pub.orcid.org", "www.courtlistener.com", "api.gravatar.com", "dev.to",
    "en.wikipedia.org", "www.wikidata.org", "avatars.githubusercontent.com",
    "gravatar.com", "secure.gravatar.com", "www.gravatar.com",
    "api.search.brave.com", "vgispublic.ocpafl.org", "gisweb.miamidade.gov", "gis.polkfl.gov", "maps.pinellas.gov",
    "gis.pbcgov.org", "api.gdeltproject.org", "gisdextweb1.hillsboroughcounty.org", "maps5.vcgov.org",
    "gismapserver.leegov.com", "api.tavily.com", "google.serper.dev", "projects.propublica.org", "apps.irs.gov",
    "registry.faa.gov", "data.fcc.gov",
})
ROUTES = {
    "www.sec.gov": r"/(?:files/company_tickers\.json|Archives/edgar/cik-lookup-data\.txt|Archives/edgar/data/[0-9]+/[0-9]{18}/[A-Za-z0-9_.-]+\.xml)",
    "data.sec.gov": r"/submissions/CIK[0-9]{10}\.json",
    "services9.arcgis.com": r"/Gh9awoU677aKree0/ArcGIS/rest/services/Florida_Statewide_Cadastral/FeatureServer/0/query",
    "vgispublic.ocpafl.org": r"/server/rest/services/Nearby_Amenities_MIL1/MapServer/14/query",
    "gisweb.miamidade.gov": r"/arcgis/rest/services/MD_LandInformation/MapServer/24/query",
    "gis.polkfl.gov": r"/hosting/rest/services/Accela/APO_Layer_Map/MapServer/7/query",
    "maps.pinellas.gov": r"/gis/rest/services/PublicWebGIS/Parcels/MapServer/1/query",
    "gis.pbcgov.org": r"/hosting/rest/services/Parcels/(?:PARCELS_DETAILS/MapServer/14|PARCEL_Data/MapServer/7)/query",
    "gisdextweb1.hillsboroughcounty.org": r"/arcgis/rest/services/Accela_GIS/MapServer/1/query",
    "maps5.vcgov.org": r"/arcgis/rest/services/MarketAreaMap/MapServer/6/query",
    "gismapserver.leegov.com": r"/gisserver910/rest/services/Layers/ParcelAddress/MapServer/0/query",
    "npiregistry.cms.hhs.gov": r"/api/?",
    "api.gdeltproject.org": r"/api/v2/doc/doc",
    "www2.myfloridalicense.com": r"/sto/file_download/extracts/[A-Za-z0-9_]{1,80}\.csv",
    "projects.propublica.org": r"/nonprofits/api/v2/(?:search\.json|organizations/[0-9]{9}\.json)",
    "apps.irs.gov": r"/pub/epostcard/990/xml/[0-9]{4}/[0-9]{18}_public\.xml",
    "registry.faa.gov": r"/database/(?:ReleasableAircraft|CS(?:0[1-9]|1[0-2])20[0-9]{2})\.zip",
    "data.fcc.gov": r"/download/pub/uls/complete/l_amat\.zip",
    "api.open.fec.gov": r"/v1/schedules/schedule_a/",
    "api.github.com": r"/(?:search/users|users/[A-Za-z0-9][A-Za-z0-9-]{0,38})",
    "pub.orcid.org": r"/v3\.0/(?:expanded-search|[0-9]{4}(?:-[0-9]{4}){2}-[0-9]{3}[0-9X]/person)",
    "www.courtlistener.com": r"/api/rest/v4/search/",
    "api.gravatar.com": r"/v3/profiles/[A-Za-z0-9][A-Za-z0-9_.-]{0,38}",
    "dev.to": r"/api/users/by_username", "en.wikipedia.org": r"/w/api\.php", "www.wikidata.org": r"/w/api\.php",
    "avatars.githubusercontent.com": r"/u/[0-9]+", "api.search.brave.com": r"/res/v1/web/search",
    "api.tavily.com": r"/search", "google.serper.dev": r"/search",
    **{host: r"/avatar/(?:[a-fA-F0-9]{32}|[a-fA-F0-9]{64})" for host in
       ("gravatar.com", "www.gravatar.com", "secure.gravatar.com")},
}
GIS_PARAMETERS = frozenset({"where", "outFields", "orderByFields", "resultRecordCount", "resultOffset",
                            "returnGeometry", "returnCountOnly", "returnCentroid", "outSR", "geometryPrecision",
                            "maxAllowableOffset", "f"})
QUERY_PARAMETERS = {
    **{host: GIS_PARAMETERS for host in (
        "services9.arcgis.com", "vgispublic.ocpafl.org", "gisweb.miamidade.gov", "gis.polkfl.gov",
        "maps.pinellas.gov", "gis.pbcgov.org", "gisdextweb1.hillsboroughcounty.org", "maps5.vcgov.org",
        "gismapserver.leegov.com",
    )},
    "npiregistry.cms.hhs.gov": frozenset({"version", "number", "enumeration_type", "first_name", "last_name",
                                        "use_first_name_alias", "state", "city", "postal_code", "limit",
                                        "address_purpose"}),
    "api.gdeltproject.org": frozenset({"query", "mode", "format", "maxrecords", "timespan"}),
    "api.open.fec.gov": frozenset({"contributor_name", "contributor_state", "contributor_city", "contributor_zip",
                                  "per_page", "is_individual"}),
    "api.github.com": frozenset({"q", "per_page"}),
    "pub.orcid.org": frozenset({"q", "rows"}),
    "www.courtlistener.com": frozenset({"type", "q", "page_size"}),
    "dev.to": frozenset({"url"}),
    **{host: frozenset({"action", "list", "ususers", "usprop", "titles", "prop", "inprop", "format",
                        "formatversion", "search", "language", "limit", "utf8"})
       for host in ("en.wikipedia.org", "www.wikidata.org")},
    "avatars.githubusercontent.com": frozenset({"s"}),
    **{host: frozenset({"s", "d"}) for host in ("gravatar.com", "www.gravatar.com", "secure.gravatar.com")},
    "api.search.brave.com": frozenset({"q", "count", "result_filter"}),
    "projects.propublica.org": frozenset({"q", "state[id]"}),
}
DISPATCH = ContextVar("publicscope_dispatch", default=None)
DISPATCH_RETRY = ContextVar("publicscope_dispatch_retry", default=False)
QUEUE = ContextVar("publicscope_queue", default=None)
ROBOTS_TTL = 1800
RESPONSE_LIMIT = 2_000_000
# The packaged allowlist must be reviewed again before this release policy expires.
ROUTE_POLICY_EXPIRES = datetime(2027, 12, 1, tzinfo=timezone.utc).timestamp()
# These are declared public API/registry origins. The Brave permit is additionally
# checked by its adapter before each request. A missing robots resource is not a
# substitute for source admission.
ABSENT_ROBOTS = frozenset(ROUTES) - {"projects.propublica.org", "apps.irs.gov"}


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


class TransientFailure(UpstreamError):
    def __init__(self, message, status=None):
        super().__init__(message)
        self.status = status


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


def retry_delay(value: str, minimum: int, now: float | None = None) -> float:
    if value.isascii() and value.isdecimal() and len(value) < 8:
        return max(minimum, int(value))
    try:
        resume = parsedate_to_datetime(value)
        if resume.tzinfo is not None:
            return max(minimum, resume.timestamp() - (time.time() if now is None else now))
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
    last_modified: str = ""
    artifact_size: int = 0
    artifact_sha256: str = ""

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
    def __init__(self, *, transport: httpx.AsyncBaseTransport | None = None, quota=None,
                 wall=time.time, steady=time.monotonic, sleep=asyncio.sleep):
        if transport is None:
            transport = httpx.AsyncHTTPTransport(trust_env=False, retries=0, limits=httpx.Limits(max_connections=6))
            # httpx 0.28 delegates TCP connections to the pinned httpcore pool.
            transport._pool._network_backend = PublicNetwork()
        self.http = httpx.AsyncClient(
            timeout=httpx.Timeout(6, connect=5), follow_redirects=False, trust_env=False,
            headers={"User-Agent": USER_AGENT, "Accept-Encoding": "identity"},
            limits=httpx.Limits(max_connections=6), transport=transport, cookies=CookieJar(policy=RejectCookies()),
        )
        self.quota = quota
        self.wall, self.steady, self.sleep = wall, steady, sleep
        self._slots = asyncio.Semaphore(6)
        self._locks: dict[str, asyncio.Lock] = {}
        self._next: dict[str, float] = {}
        self._cooldowns: dict[str, tuple[float, type[UpstreamError]]] = {}
        self._rules: dict[tuple[str, str], tuple[float, Protego]] = {}
        self._blocked = set()
        self._failures = {}
        self._breaker_until = {}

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
        if not re.fullmatch(r"[A-Za-z0-9._+%-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}", contact):
            contact = SEC_CONTACT
        return f"{SEC_USER_AGENT} (contact: {contact})"

    def _cooldown(self, host, seconds, reason):
        group = self.group(host)
        self._cooldowns[group] = (self.steady() + seconds, reason)
        if self.quota:
            self.quota.defer(group, self.wall() + seconds, reason is UpstreamRateLimited)

    async def _blocked_route(self, route, *, mark=False):
        if mark:
            self._blocked.add(route)
        return route in self._blocked and not mark or bool(
            self.quota and await asyncio.to_thread(self.quota.route_blocked, route, self.wall() if mark else None))

    async def _outcome(self, group, transient, probe=0):
        if self.quota:
            return await asyncio.to_thread(self.quota.breaker_outcome, group, self.wall(), transient, probe)
        now = self.steady()
        if not transient:
            if group in self._breaker_until:
                self._failures.pop(group, None)
                self._breaker_until.pop(group, None)
            return False
        failures = [at for at in self._failures.get(group, ()) if now - at < 30]
        failures.append(now)
        self._failures[group] = failures
        if len(failures) >= 3 or group in self._breaker_until:
            self._breaker_until[group] = now + 60
            return True
        return False

    async def _request(self, host: str, url: httpx.URL, *, headers=None, delay=1.0, permit=None, jitter=0,
                       body=None, reserve=None, artifact=None) -> Page:
        group = self.group(host)
        if queued := QUEUE.get():
            queued(str(url))
        gap = self._next.get(group, 0) - self.steady()
        if gap > 0:
            await self.sleep(gap + .02)
        request_headers = httpx.Headers(headers)
        request_headers["User-Agent"] = self.agent(host)
        dispatch = DISPATCH.get()
        if jitter:
            await self.sleep(jitter)
        if self.quota:
            demo = request_headers.get("X-Api-Key") == "DEMO_KEY"
            allowed = False
            for _ in range(2):
                cooldown, limited, available = await asyncio.to_thread(self.quota.next_dispatch, group, self.wall(), delay)
                if cooldown:
                    break
                wait = available - self.wall()
                if wait > 0:
                    # Windows timers can wake early. Keep the publisher gap before reserving a token.
                    await self.sleep(wait + .02)
                allowed, limited = await asyncio.to_thread(self.quota.take, group, self.wall(), delay, demo)
                if allowed:
                    break
            if not allowed:
                error = UpstreamRateLimited if limited else UpstreamError
                raise error("The provider is in a persisted quota or cooldown period.")
        try:
            seconds = 180 if artifact else 3 if host == "api.gdeltproject.org" else 6
            async with self._slots, asyncio.timeout(seconds):
                if self.wall() >= ROUTE_POLICY_EXPIRES or (permit and not permit()):
                    raise UpstreamBlocked("The robots or authorization permit expired before dispatch.")
                if reserve and not await reserve():
                    raise UpstreamRateLimited("The licensed search allowance is exhausted.")
                if reserve and not permit():
                    raise UpstreamBlocked("The authorization expired before dispatch.")
                if dispatch:
                    dispatch(str(url), url.path == "/robots.txt")
                return await self._receive(host, url, request_headers, body, artifact)
        except (httpx.HTTPError, TimeoutError, ValueError, OSError):
            raise TransientFailure("The provider connection failed or timed out.") from None
        finally:
            self._next[group] = max(self._next.get(group, 0), self.steady() + delay)

    async def _receive(self, host, url, request_headers, body=None, artifact=None):
        async with self.http.stream("POST" if body is not None else "GET", url, headers=request_headers, json=body) as response:
            if response.headers.get("cf-mitigated", "").casefold() == "challenge":
                await self._blocked_route(host + url.path, mark=True)
                raise UpstreamBlocked("The provider requires an interactive browser challenge.")
            if response.status_code in {401, 403}:
                if url.path == "/search" and host in {"api.tavily.com", "google.serper.dev"}:
                    raise UpstreamBlocked("The search provider rejected this credential or its scope. Check provider setup.")
                await self._blocked_route(host + url.path, mark=True)
                target = "the robots.txt policy request" if url.path == "/robots.txt" else "the API request"
                raise UpstreamBlocked(f"The provider denied {target} (HTTP {response.status_code}).")
            if response.status_code == 429:
                delay = retry_delay(response.headers.get("Retry-After", ""), 60, self.wall())
                self._cooldown(host, delay, UpstreamRateLimited)
                raise UpstreamRateLimited("The provider rate-limited this workstation. Try again later.")
            if response.status_code in {500, 502, 503, 504}:
                if seconds := response.headers.get("Retry-After"):
                    self._cooldown(host, retry_delay(seconds, 1, self.wall()), UpstreamError)
                raise TransientFailure(f"The provider returned HTTP {response.status_code}.", response.status_code)
            if response.headers.get("x-ratelimit-remaining") == "0" or response.headers.get("ratelimit-remaining") == "0":
                reset = response.headers.get("x-ratelimit-reset", "")
                seconds = max(60, float(reset) - self.wall()) if reset.isdecimal() and len(reset) < 12 else 60
                delay = retry_delay(response.headers.get("Retry-After", ""), 60, self.wall())
                self._cooldown(host, max(seconds, delay), UpstreamRateLimited)
            if response.headers.get("Content-Encoding", "identity").lower() not in {"identity", "gzip", "deflate", "br", "zstd"}:
                raise UpstreamError("The provider used an unsupported response encoding.")
            if artifact and response.status_code == 200:
                stream, expected, limit = artifact
                if ("html" in response.headers.get("content-type", "").lower() or
                        response.headers.get("content-encoding", "identity").lower() != "identity"):
                    raise UpstreamError("The response was not an unencoded publisher artifact.")
                advertised = response.headers.get("Content-Length", "")
                if advertised and (not advertised.isascii() or not advertised.isdecimal() or len(advertised) > 12
                                   or not 0 < int(advertised) <= limit):
                    raise UpstreamError("The publisher file exceeds the download allowance.")
                size = 0
                digest = hashlib.sha256()
                async for chunk in response.aiter_bytes(65_536):
                    size += len(chunk)
                    if size > limit:
                        raise UpstreamError("The publisher file exceeds the download allowance.")
                    digest.update(chunk)
                    stream.write(chunk)
                if not size or expected is not None and size != expected or advertised and size != int(advertised):
                    raise UpstreamError("The publisher file ended before the approved byte count.")
                stream.seek(0)
                return Page(str(response.url), datetime.now(timezone.utc), b"", 200, response.headers.get("content-type", ""),
                            response.headers.get("last-modified", ""), size, digest.hexdigest())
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

    async def _robots(self, host: str) -> tuple[float, Protego]:
        key = (host, self.agent(host))
        cached = self._rules.get(key)
        if cached and cached[0] > self.steady():
            return cached
        if await self._blocked_route(host + "/robots.txt"):
            raise UpstreamBlocked("The provider's robots.txt route is closed pending review.")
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
        elif page.status in {404, 410} and page.url == f"https://{host}/robots.txt" and host in ABSENT_ROBOTS:
            rules = Protego.parse("")
        else:
            if page.status == 200:
                raise UpstreamBlocked("The provider returned non-text content for the robots.txt policy (HTTP 200).")
            raise UpstreamBlocked(f"The provider's robots policy could not be checked (HTTP {page.status}).")
        self._rules[key] = (self.steady() + ROBOTS_TTL, rules)
        return self._rules[key]

    async def cached_allowed(self, url):
        parsed = urlsplit(url)
        host = parsed.hostname
        if (self.wall() >= ROUTE_POLICY_EXPIRES or host not in ROUTES or parsed.scheme != "https"
                or parsed.netloc != host or not re.fullmatch(ROUTES[host], parsed.path)):
            return False
        agent = self.agent(host)
        permit = self._rules.get((host, agent))
        return bool(permit and permit[0] > self.steady() and permit[1].can_fetch(url, agent)
                    and not await self._blocked_route(host + parsed.path)
                    and not await self._blocked_route(host + "/robots.txt"))

    async def permit_chrome(self, url):
        parsed = urlsplit(url)
        if parsed.scheme != "https" or parsed.netloc != "www.wusf.org" or self.wall() >= ROUTE_POLICY_EXPIRES:
            raise UpstreamBlocked("This browser publisher is operator-opened.")
        expiry, rules = await self._robots("www.wusf.org")
        if self.steady() >= expiry or not rules.can_fetch(url, self.agent("www.wusf.org")):
            raise UpstreamBlocked("The publisher excludes this browser route.")

    async def get(self, url: str, *, params=None, headers=None, permit=None) -> Page:
        return await self._fetch(url, params=params, headers=headers, permit=permit)

    async def download_dbpr(self, manifest, stream) -> Page:
        if manifest.family != "dbpr" or not manifest.approval:
            raise UpstreamBlocked("A dated DBPR artifact approval is required.")
        return await self._fetch(manifest.artifact_url, artifact=(stream, manifest.bytes, manifest.bytes),
                                 permit=lambda: datetime.now(timezone.utc) < manifest.expires_at)

    async def download_bootstrap(self, url, stream):
        from .snapshots import bootstrap_artifact

        spec = bootstrap_artifact(url)
        if not spec:
            raise UpstreamBlocked("This artifact has no packaged automatic download review.")
        return await self._fetch(url, artifact=(stream, None, spec.max_bytes))

    async def licensed_search(self, provider, terms, key, permit, reserve, *, include_domains=None, topic="general"):
        if provider == "brave":
            return await self._fetch("https://api.search.brave.com/res/v1/web/search", permit=permit, reserve=reserve,
                                     params={"q": terms, "count": 5, "result_filter": "web"},
                                     headers={"X-Subscription-Token": key})
        if provider == "tavily":
            return await self._fetch("https://api.tavily.com/search", permit=permit, reserve=reserve,
                                     headers={"Authorization": f"Bearer {key}"}, body={
                                         "query": terms, "search_depth": "basic", "auto_parameters": False, "max_results": 5,
                                         "include_answer": False, "include_images": False, "include_raw_content": False,
                                         **({"include_domains": include_domains} if include_domains else {}),
                                         **({"topic": "news", "max_age_hours": -1} if topic == "news" else {}),
                                     })
        if provider == "serper":
            return await self._fetch("https://google.serper.dev/search", permit=permit, reserve=reserve,
                                     headers={"X-Api-Key": key}, body={"q": terms, "num": 5})
        raise UpstreamError("Unknown licensed provider.")

    async def _fetch(self, url: str, *, params=None, headers=None, permit=None, body=None, reserve=None, artifact=None) -> Page:
        if self.wall() >= ROUTE_POLICY_EXPIRES:
            raise UpstreamBlocked("The packaged public route review has expired.")
        parsed = urlsplit(url)
        host = parsed.hostname
        if (parsed.scheme != "https" or host not in HOSTS or parsed.netloc != host or parsed.fragment
                or not re.fullmatch(ROUTES[host], parsed.path)):
            raise UpstreamError("Provider URL is outside the registry allowlist.")
        if host == "www2.myfloridalicense.com" and not artifact and not re.fullmatch(
                r"/sto/file_download/extracts/(?:lic08el|lic48auc|RE_rgn(?:[1-9]|1[0-4])|RealEstateCorpLicense)\.csv", parsed.path):
            raise UpstreamBlocked("Use the reviewed snapshot downloader for this extract.")
        if host in {"projects.propublica.org", "apps.irs.gov"} and permit is None:
            raise UpstreamBlocked("This publication route requires a dated authorization permit.")
        if host in {"registry.faa.gov", "data.fcc.gov"} and not artifact:
            raise UpstreamBlocked("Use the reviewed snapshot downloader for this artifact.")
        supplied = httpx.Headers(headers)
        allowed_headers = {"accept"}
        if host == "api.open.fec.gov":
            allowed_headers.add("x-api-key")
        if host == "api.search.brave.com" and (reserve or DISPATCH.get()):
            allowed_headers.add("x-subscription-token")
        if reserve and host in {"api.tavily.com", "google.serper.dev"}:
            allowed_headers.add("authorization" if host == "api.tavily.com" else "x-api-key")
        if (host in {"api.tavily.com", "google.serper.dev"} and not reserve) or (reserve and not permit):
            raise UpstreamBlocked("Licensed dispatch requires reviewed authorization and a quota reservation.")
        if set(supplied.keys()) - allowed_headers:
            raise UpstreamError("Provider headers are outside the registry allowlist.")
        target = httpx.URL(url) if params is None else httpx.URL(url, params=params)
        if len(str(target)) > 4500 or not set(target.params).issubset(QUERY_PARAMETERS.get(host, ())):
            raise UpstreamError("Provider parameters are outside the request manifest.")
        group = self.group(host)
        lock = self._locks.setdefault(group, asyncio.Lock())
        async with lock:
            cooldown = self._cooldowns.get(group)
            if cooldown and cooldown[0] > self.steady():
                raise cooldown[1]("The provider is in its cooldown period.")
            route = host + parsed.path
            if await self._blocked_route(route):
                raise UpstreamBlocked("This provider route is closed pending review.")
            probe = await asyncio.to_thread(self.quota.breaker_permit, group, self.wall()) if self.quota else 0
            if probe is None or self._breaker_until.get(group, 0) > self.steady():
                raise UpstreamError("The provider circuit breaker is open.")
            try:
                try:
                    expiry, rules = await self._robots(host)
                except TransientFailure:
                    await self._outcome(group, True, probe)
                    raise
                agent = self.agent(host)
                if not rules.can_fetch(str(target), agent):
                    raise UpstreamBlocked("The provider disallows automated access to this path in robots.txt.")
                delay = max(5.0 if host in {"api.gdeltproject.org", "projects.propublica.org", "apps.irs.gov"} else 1.0,
                            rules.crawl_delay(agent) or 0)
                rate = rules.request_rate(agent)
                if rate and rate.requests:
                    delay = max(delay, rate.seconds / rate.requests)
                allowed = lambda: (self.steady() < expiry and self.wall() < ROUTE_POLICY_EXPIRES
                                   and self.agent(host) == agent and (permit is None or permit()))
                try:
                    page = await self._request(host, target, headers=headers, delay=delay, permit=allowed,
                                               body=body, reserve=reserve, artifact=artifact)
                except TransientFailure as error:
                    opened = await self._outcome(group, True, probe)
                    retryable = (error.status == 503 and delay <= 2
                                 or host == "api.gdeltproject.org" and delay <= 5)
                    if (reserve or artifact or body is not None or opened or not retryable
                            or group in self._cooldowns and self._cooldowns[group][0] > self.steady()):
                        raise
                    retry = DISPATCH_RETRY.set(True)
                    try:
                        page = await self._request(host, target, headers=headers, delay=delay, permit=allowed, jitter=.25)
                    except TransientFailure:
                        await self._outcome(group, True)
                        raise
                    finally:
                        DISPATCH_RETRY.reset(retry)
                await self._outcome(group, False, probe)
                if page.status == 404:
                    raise UpstreamNotFound("The public identifier was not found.")
                if not 200 <= page.status < 300:
                    raise UpstreamError(f"The provider returned HTTP {page.status}.")
                return page
            finally:
                if probe:
                    await asyncio.to_thread(self.quota.breaker_release, group, probe)
