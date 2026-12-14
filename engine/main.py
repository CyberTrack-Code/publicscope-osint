import asyncio
import base64
import csv
import hashlib
import hmac
import logging
import re
import os
import sqlite3
import tempfile
import time
import zipfile
from datetime import datetime, timedelta, timezone
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Literal

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse, Response, StreamingResponse
from pydantic import BaseModel, ConfigDict, Field, StrictBool, ValidationError

from .ai_ranker import analyze
from .ai_strategist import plan_research
from .chrome_copilot import ChromeSession
from .capture import CaptureRequest, approve, preview_token
from .discovery import Discovery, PlanMissing, RunBusy
from .geography import LocalityError
from .bootstrap import Bootstrap
from .licensed import LicensedRequest, LicensedSearch, WindowsCredentials
from .browser_portals import batch_urls, open_official_portals
from .model_provider import TerraConnection, TerraRequest, TERRA_CONNECTION, TERRA_RESERVATION, openai_configured, openai_model
from .models import ALIASES, ResearchRequest, Search, SearchResult, SmartSearch, SparseSearch
from .photos import FORMATS, PHOTO_LIMIT, avatar_endpoint, clean_image
from .registries import Registries, florida_county_directory, nonprofit_organizations
from .resolve import resolve
from .record_policy import allowed_value
from .run_stream import RunStream, event_frame, owns_run
from .social import SocialRequest, public_profile
from .snapshots import Manifest, SnapshotQuery, SourceApproval, read_artifact
from .storage import ROOT, Storage
from .transport import RegistryClient, UpstreamBlocked, UpstreamError

FIXTURE = ROOT / "tests" / "fixtures" / "records.json"
DISCOVERY_FIXTURE = FIXTURE.with_name("discovery.json")
BODY_LIMIT = 4096
LOGGER = logging.getLogger(__name__)


def require_public_research(query):
    if query.mode == "live" and (
        not query.confirm_public_research or any(
            age is not None and age < 18 for age in (getattr(query, "age_min", None), getattr(query, "age_max", None))
        )
    ):
        raise HTTPException(422, "Confirm a lawful public-records purpose and an adult subject before live discovery.")
    if query.mode == "live" and not all(allowed_value(getattr(query, field, "")) for field in (
        "query", "keyword", "first_name", "last_name", "full_name", "locality", "city", "county", "handle"
    )):
        raise HTTPException(422, "Use a name, coarse locality, or approved public identifier.")


class EntityRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    entity_id: str = Field(pattern=r"^[a-f0-9]{32}$")


class ExportRequest(EntityRequest):
    format: Literal["md", "json"]


class AvatarRequest(EntityRequest):
    provider: Literal["GitHub public profiles", "Gravatar"]


class DiscoveryRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    run_id: str = Field(pattern=r"^[a-f0-9]{32}$")


class OwnerRequest(DiscoveryRequest):
    owner_token: str | None = None
    owner_epoch: int | None = Field(default=None, strict=True, ge=0, le=10_000)


class StreamRequest(OwnerRequest):
    cursor: int = Field(default=0, ge=0, le=10_000, strict=True)
    chrome_copilot: StrictBool = False


class TavilyRunRequest(OwnerRequest):
    topic: Literal["general", "news"] = "general"


class ChromeRequest(OwnerRequest):
    receipt_id: str | None = Field(default=None, pattern=r"^[a-f0-9]{32}$")


class TransferRequest(OwnerRequest):
    code: str | None = Field(default=None, pattern=r"^[a-f0-9]{32}$")
    phase: Literal["prepare", "commit"] | None = None


class ResetRequest(OwnerRequest):
    owner_epoch: int = Field(strict=True, ge=0, le=10_000)
    nonce: str | None = Field(default=None, pattern=r"^[a-f0-9]{32}$")


class LocalIndexRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    text: str = Field(max_length=280)


class SnapshotRolesRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    parcel_id: str = Field(min_length=1, max_length=65, pattern=r"^[A-Za-z0-9][A-Za-z0-9 ./_-]*$")
    county: str = Field(min_length=1, max_length=40)
    unit: str = Field(pattern=r"^dor:12\d{3}:nal$")


class PurgeRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    confirm: Literal[True]


class EmptyRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")


class DeskAction(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    operation: Literal["list", "recent", "bookmark", "remove", "purge", "social-open"]
    query: str = Field(default="", max_length=280)
    tab: str = Field(default="", pattern=r"^(?:[a-f0-9]{32})?$")


async def bounded_body(request: Request, limit: int) -> bytes:
    body = bytearray()
    async for chunk in request.stream():
        if len(body) + len(chunk) > limit:
            raise HTTPException(413, "Request is too large.")
        body.extend(chunk)
    return bytes(body)


async def parse_request(request: Request, model: type[BaseModel]):
    if request.headers.get("content-type", "").split(";")[0].lower().strip() != "application/json":
        raise HTTPException(415, "Submit JSON.")
    body = await bounded_body(request, BODY_LIMIT)
    try:
        result = model.model_validate_json(body)
        if isinstance(result, OwnerRequest):
            if isinstance(result, (TransferRequest, ResetRequest)) and result.owner_token is not None:
                raise HTTPException(403, "Use the run capability header for ownership changes.")
            values = request.headers.getlist("x-publicscope-run-capability")
            if values:
                if len(values) != 1 or result.owner_token is not None:
                    raise HTTPException(422, "Supply the run capability once.")
                result.owner_token = values[0]
        return result
    except ValidationError as error:
        errors = error.errors(include_input=False, include_context=False, include_url=False)
        raise HTTPException(422, "; ".join(dict.fromkeys(value["msg"] for value in errors))) from None


def create_app(directory: Path | None = None, token: str | None = None, worker_host: str = "127.0.0.1:4320",
               *, chrome_factory=ChromeSession, bootstrap_enabled=None) -> FastAPI:
    @asynccontextmanager
    async def lifespan(app: FastAPI):
        key = token if token is not None else os.environ.get("PUBLICSCOPE_WORKER_TOKEN", "")
        if len(key) < 32 or not key.isascii():
            raise RuntimeError("Start PublicScope with launch-publicscope.ps1 to provision the worker secret.")
        runtime = directory or Path(os.environ.get("PUBLICSCOPE_RUNTIME", ROOT / ".runtime"))
        store = Storage(runtime)
        store.expire_run_owners()
        client = RegistryClient(quota=store)
        automatic = directory is None if bootstrap_enabled is None else bootstrap_enabled
        bootstrap_client = RegistryClient(quota=store) if automatic else client
        snapshot_import = asyncio.Lock()
        bootstrap = Bootstrap(store, bootstrap_client, snapshot_import, enabled=automatic)
        try:
            app.state.token_digest = hashlib.sha256(key.encode("ascii")).digest()
            app.state.store = store
            app.state.client = client
            app.state.credentials = WindowsCredentials(str(runtime.resolve()))
            app.state.licensed = LicensedSearch(store, client, app.state.token_digest, app.state.credentials)
            app.state.terra = TerraConnection(app.state.credentials)
            app.state.snapshot_import = snapshot_import
            app.state.bootstrap = bootstrap
            app.state.registries = Registries(client, app.state.store, FIXTURE)
            app.state.discovery = Discovery(client, store, DISCOVERY_FIXTURE,
                                            live=os.getenv("PUBLICSCOPE_SPARSE_LIVE") == "1",
                                            classic=app.state.registries.fixture, chrome_factory=chrome_factory)
            app.state.live = asyncio.Lock()
            app.state.run_reset = asyncio.Lock()
            app.state.streams = {}
            bootstrap.schedule()
            yield
        finally:
            tasks = [stream.task for stream in getattr(app.state, "streams", {}).values()
                     if stream.task is not None and not stream.task.done()]
            for task in tasks:
                task.cancel()
            if tasks:
                await asyncio.gather(*tasks, return_exceptions=True)
            if hasattr(app.state, "discovery"):
                await app.state.discovery.close_chrome()
            await bootstrap.close()
            if bootstrap_client is not client:
                await bootstrap_client.close()
            await client.close()

    app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)

    @app.middleware("http")
    async def local_only(request: Request, next_handler):
        if request.headers.getlist("host") != [worker_host]:
            return JSONResponse({"detail": "Invalid loopback host."}, status_code=403)
        supplied = request.headers.getlist("x-publicscope-internal")
        if (request.method == "OPTIONS" or request.url.query or request.headers.get("origin") is not None or any(
                name in request.headers for name in ("authorization", "x-publicscope-owner", "x-publicscope-owner-token"))
                or any(
                name == "forwarded" or name.startswith("x-forwarded-") for name in request.headers)
                or len(supplied) != 1 or not supplied[0].isascii() or not 32 <= len(supplied[0]) <= 128
                or not hmac.compare_digest(hashlib.sha256(supplied[0].encode("ascii")).digest(),
                                           request.app.state.token_digest)):
            return JSONResponse({"detail": "Worker access denied."}, status_code=403)
        connection = TERRA_CONNECTION.set(app.state.terra)
        reservation = TERRA_RESERVATION.set([False])
        try:
            try:
                response = await next_handler(request)
            except sqlite3.OperationalError as error:
                if getattr(error, "sqlite_errorcode", 0) & 255 not in (sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED):
                    raise
                response = JSONResponse({"detail": "Local storage is busy. Try again shortly."},
                                        status_code=503, headers={"Retry-After": "2"})
        finally:
            TERRA_RESERVATION.reset(reservation)
            TERRA_CONNECTION.reset(connection)
        response.headers["Cache-Control"] = "no-store"
        response.headers["X-Content-Type-Options"] = "nosniff"
        return response

    @app.get("/health")
    async def health():
        return {"service": "PublicScope-OSINT", "version": "13.7.0", "ready": True,
                "instance": os.getenv("PUBLICSCOPE_INSTANCE", ""), "build": os.getenv("PUBLICSCOPE_BUILD", "")}

    @app.post("/terra-provider")
    async def terra_provider(request: Request):
        return await app.state.terra.operate(await parse_request(request, TerraRequest))

    @app.post("/workstation-state")
    async def workstation_state(request: Request):
        spec = await parse_request(request, DeskAction)
        if spec.operation == "social-open":
            if not spec.tab or spec.query:
                raise HTTPException(422, "Provide a tab identifier for the navigation budget.")
            if not await asyncio.to_thread(app.state.store.reserve_social_open, spec.tab):
                raise HTTPException(429, "The local social navigation budget is exhausted for today.")
            return {"allowed": True}
        if spec.tab or bool(spec.query) != (spec.operation in {"recent", "bookmark", "remove"}):
            raise HTTPException(422, "Provide only the fields required by this action.")
        if spec.query and (not spec.query.isprintable() or not allowed_value(spec.query) or "://" in spec.query):
            raise HTTPException(422, "Sensitive or URL-bearing input is excluded from case history.")
        return await asyncio.to_thread(app.state.store.desk_searches, spec.operation, spec.query)

    @app.post("/local-index")
    async def local_index(request: Request):
        spec = await parse_request(request, LocalIndexRequest)
        return await asyncio.to_thread(app.state.store.full_text, spec.text)

    @app.post("/snapshot-search")
    async def snapshot_search(request: Request):
        spec = await parse_request(request, SnapshotQuery)
        if spec.phone:
            return await asyncio.to_thread(app.state.store.search_registry_phone, spec.text)
        if not all(allowed_value(value) for value in (spec.text, spec.city, spec.county)):
            raise HTTPException(422, "Use names, public identifiers or coarse locality.")
        return await asyncio.to_thread(app.state.store.search_snapshots, spec)

    @app.post("/snapshot-roles")
    async def snapshot_roles(request: Request):
        spec = await parse_request(request, SnapshotRolesRequest)
        return await asyncio.to_thread(app.state.store.snapshot_roles, spec.parcel_id, spec.county, spec.unit)

    @app.post("/nonprofit-lookup")
    async def nonprofit_lookup(request: Request):
        spec = await parse_request(request, LocalIndexRequest)
        try:
            with (app.state.store.directory / "nonprofit-approval.json").open("rb") as receipt:
                data = receipt.read(4097)
            if len(data) > 4096:
                raise ValueError("Oversized approval")
            approval = SourceApproval.model_validate_json(data)
            valid = lambda: (datetime.now(timezone.utc).date() <= approval.reviewed_on + timedelta(days=90)
                             and {"id", "name", "locality"} <= set(approval.fields)
                             and approval.evidence_url.startswith("https://projects.propublica.org/nonprofits/"))
        except (OSError, ValueError):
            return {"status": "policy disabled", "organizations": []}
        if not valid():
            return {"status": "policy disabled", "organizations": []}
        try:
            organizations = await nonprofit_organizations(app.state.client, spec.text, valid)
        except ValueError:
            raise HTTPException(422, "Use a published organization name or nine-digit EIN.") from None
        except UpstreamBlocked:
            return {"status": "blocked", "organizations": []}
        except UpstreamError:
            return {"status": "unavailable", "organizations": []}
        for organization in organizations:
            organization["roles"] = await asyncio.to_thread(app.state.store.nonprofit_roles, organization["ein"])
        return {"status": "ok" if organizations else "empty", "organizations": organizations}

    @app.post("/snapshot-inventory")
    async def snapshot_inventory(request: Request):
        await parse_request(request, EmptyRequest)
        return await asyncio.to_thread(app.state.store.snapshot_inventory)

    @app.post("/bootstrap-status")
    async def bootstrap_status(request: Request):
        await parse_request(request, EmptyRequest)
        return await app.state.bootstrap.status()

    @app.post("/bootstrap-now", status_code=202)
    async def bootstrap_now(request: Request):
        await parse_request(request, EmptyRequest)
        if app.state.live.locked():
            raise HTTPException(409, "Wait for the current operation before restarting snapshot sync.")
        return {"started": app.state.bootstrap.start()}

    @app.post("/snapshot-import")
    async def snapshot_import(request: Request):
        if request.headers.get("content-type") != "application/octet-stream":
            raise HTTPException(415, "Upload an official local snapshot artifact.")
        encoded = request.headers.get("x-publicscope-manifest", "")
        if not encoded or len(encoded) > 4096:
            raise HTTPException(422, "Provide a bounded public artifact manifest.")
        lock = app.state.snapshot_import
        if lock.locked():
            raise HTTPException(409, "Another snapshot import is active.")
        try:
            manifest = Manifest.model_validate_json(base64.b64decode(encoded, validate=True))
            if manifest.bytes > 128 * 1024 * 1024:
                raise HTTPException(413, "Use the local snapshot importer for artifacts larger than 128 MiB.")
            async with lock:
                with tempfile.TemporaryFile(dir=app.state.store.directory) as spool:
                    size = 0
                    try:
                        stream = request.stream()
                        while (chunk := await asyncio.wait_for(anext(stream, None), timeout=30)) is not None:
                            size += len(chunk)
                            if size > manifest.bytes:
                                raise HTTPException(413, "Artifact exceeds the manifest byte count.")
                            spool.write(chunk)
                        spool.seek(0)
                        work = asyncio.create_task(asyncio.to_thread(app.state.store.import_snapshot, manifest,
                                                                      read_artifact(spool, manifest)))
                        try:
                            return await asyncio.shield(work)
                        except asyncio.CancelledError:
                            await work
                            raise
                    finally:
                        spool.close()
        except TimeoutError:
            raise HTTPException(408, "Snapshot upload stalled. The previous data remains active.") from None
        except (ValueError, OSError, csv.Error, zipfile.BadZipFile) as error:
            raise HTTPException(422, f"Snapshot refused ({type(error).__name__}). Check the layout, rights and manifest.") from None

    @app.post("/licensed-provider")
    async def licensed_provider(request: Request):
        spec = await parse_request(request, LicensedRequest)
        try:
            return await app.state.licensed.operate(spec)
        except (ValueError, OSError, KeyError, TypeError):
            raise HTTPException(422, "The provider action was refused. Verify the credential, authorization or preview.") from None

    @app.post("/capture-record")
    async def capture_record(request: Request):
        spec = await parse_request(request, CaptureRequest)
        try:
            approved = approve(spec.draft) if spec.draft else None
            secret = app.state.token_digest
            if spec.operation == "pin":
                expiry = int(spec.preview_token.split(".")[0])
                if not time.time() < expiry <= time.time() + 300 or not hmac.compare_digest(
                    spec.preview_token, preview_token(secret, spec, approved, expiry),
                ):
                    raise ValueError("Review this exact capture again before pinning.")
            pins = await asyncio.to_thread(app.state.store.capture_records, spec, approved)
            if pins is None:
                raise HTTPException(404, "This Evidence Board is unavailable.")
            if spec.operation == "preview":
                return {"capture": approved, "preview_token": preview_token(secret, spec, approved, int(time.time()) + 300)}
            return pins
        except PermissionError as error:
            raise HTTPException(403, str(error)) from None
        except ValueError as error:
            raise HTTPException(422, str(error)) from None

    @app.post("/pin-social")
    async def pin_social(request: Request):
        spec = await parse_request(request, SocialRequest)
        try:
            profile = public_profile(spec.url) if spec.url else None
            if spec.operation == "preview":
                url, platform, _ = profile
                return {"url": url, "platform": platform}
            pins = await asyncio.to_thread(app.state.store.social_observations, spec.entity_id,
                                           spec.operation, profile, spec.observation_id)
        except ValueError as error:
            raise HTTPException(422, str(error)) from None
        if pins is None:
            raise HTTPException(404, "This candidate is unavailable under current policy.")
        return pins

    @app.post("/search", response_model=SearchResult)
    async def search(request: Request):
        query = await parse_request(request, Search)
        require_public_research(query)
        if query.mode == "live":
            if app.state.live.locked():
                raise HTTPException(429, "A live search is already in progress.")
            async with app.state.live:
                records, coverage = await app.state.registries.lookup(query)
        else:
            records, coverage = await app.state.registries.lookup(query)
        candidates = await asyncio.to_thread(resolve, query, records, year=2026) if query.mode == "offline" else (
            await asyncio.to_thread(resolve, query, records)
        )
        return await asyncio.to_thread(app.state.store.save_search, query, records, candidates, coverage)

    @app.post("/discovery-options")
    async def discovery_options(request: Request):
        await parse_request(request, EmptyRequest)
        return {"aliases": ALIASES, "live": app.state.discovery.live, "openai_configured": openai_configured(),
                "terra_status": app.state.terra.status()["status"],
                "counties": florida_county_directory(),
                "openai_model": openai_model()}

    @app.post("/discovery-plan")
    @app.post("/smart-plan")
    @app.post("/research-plan")
    async def discovery_plan(request: Request):
        model = {"/smart-plan": SmartSearch, "/research-plan": ResearchRequest}.get(request.url.path, SparseSearch)
        query = await parse_request(request, model)
        if isinstance(query, SmartSearch) and query.analyst_mode in {"auto", "openai"}:
            query = query.model_copy(update={"analyst_mode": "openai" if query.allow_remote_analyst else "offline"})
        require_public_research(query)
        try:
            if isinstance(query, ResearchRequest):
                if app.state.live.locked():
                    raise RunBusy()
                async with app.state.live:
                    paid = query.analyst_mode == "openai"
                    parsed, place, plan = await plan_research(
                        query.model_copy(update={"analyst_mode": "offline"}) if paid else query
                    )
                    if paid:
                        parsed = parsed.model_copy(update={"analyst_mode": "openai"})
                    return issue_plan(app.state.discovery.prepare(parsed, place=place, research=plan))
            return issue_plan(app.state.discovery.prepare(query))
        except LocalityError as error:
            return JSONResponse({"detail": str(error), "localities": error.options}, status_code=422)
        except ValidationError:
            raise HTTPException(422, "Review conflicting or invalid structured filters.") from None
        except PermissionError as error:
            raise HTTPException(403, str(error)) from None
        except RunBusy:
            raise HTTPException(409, "Stop or wait for the active discovery run.") from None

    def issue_plan(plan):
        run_id = plan["id"]
        channel, secret = RunStream.issue(run_id, lambda: app.state.discovery.stop(run_id))
        streams = app.state.streams
        streams[run_id] = channel
        known = app.state.discovery.plans
        for key, other in tuple(streams.items()):
            reset_pending = other.resetting or other.reset_nonce and other.reset_nonce[1] > time.monotonic()
            if key not in known and not reset_pending and (not other.task or other.task.done()):
                del streams[key]
        return {**plan, "owner_token": secret, "owner_epoch": channel.owner_epoch}

    def check_owner(spec):
        channel = app.state.streams.get(spec.run_id)
        if not channel or not channel.owns(spec.owner_token, spec.owner_epoch):
            raise HTTPException(403, "Only the run owner can perform this action.")
        return channel

    @app.post("/tavily-run")
    async def tavily_run(request: Request):
        spec = await parse_request(request, TavilyRunRequest)
        channel = check_owner(spec)
        if not channel.task or not channel.tavily_preview or spec.topic in channel.tavily_topics:
            return {"status": "skipped", "detail": "No additional Tavily dispatch is available for this run."}
        if spec.topic == "news":
            news_rows = [row.status for row in channel.coverage if row.provider == "GDELT Project news index"]
            if (not channel.terminal or channel.terminal[0] != "result" or channel.tavily_status not in {"ok", "empty"}
                    or not news_rows or any(status in {"ok", "cached", "empty"} for status in news_rows)
                    or not any(status in {"blocked", "unavailable", "rate-limited", "capped"} for status in news_rows)):
                return {"status": "skipped", "detail": "This run has no eligible news fallback."}
        terms, deadline = channel.tavily_preview
        channel.tavily_topics.add(spec.topic)

        def permit():
            return time.monotonic() < deadline and channel.owns(spec.owner_token, spec.owner_epoch)

        try:
            result = await app.state.licensed.automatic_subject(terms, permit, topic=spec.topic)
            if spec.topic == "general":
                channel.tavily_status = result["status"]
            return result
        except (ValueError, OSError, KeyError, TypeError):
            return {"status": "policy disabled", "detail": "Review the saved Tavily authorization."}

    @app.post("/official-portals")
    async def official_portals(request: Request):
        spec = await parse_request(request, DiscoveryRequest)
        store = app.state.store
        result = await asyncio.to_thread(store.read_discovery, spec.run_id)
        urls = batch_urls(result.source_evaluations) if result and result.mode == "live" else ()
        if not urls:
            return {"opened": 0, "detail": "Run live discovery to prepare the official portal links."}
        return await asyncio.to_thread(open_official_portals, store.directory, urls)

    @app.post("/discovery-run", response_model=SearchResult)
    async def discovery_run(request: Request):
        spec = await parse_request(request, OwnerRequest)
        channel = check_owner(spec)
        if app.state.live.locked():
            raise HTTPException(409, "A registry operation is already active.")
        try:
            async with app.state.live:
                result = await app.state.discovery.run(
                    spec.run_id, terminal=lambda epoch: (1, channel.digest, epoch, channel.owner_epoch))
                channel.publish("result", None)
                return result
        except RunBusy:
            raise HTTPException(409, "A discovery run is already active.") from None
        except PlanMissing:
            raise HTTPException(404, "Prepare the search again to refresh its preview.") from None

    @app.post("/search-stream")
    async def search_stream(request: Request):
        spec = await parse_request(request, StreamRequest)
        channel = app.state.streams.get(spec.run_id)
        async def read():
            return await asyncio.to_thread(app.state.store.read_discovery, spec.run_id)
        if channel is None:
            row = await asyncio.to_thread(app.state.store.terminal_owner, spec.run_id)
            if row is None:
                raise HTTPException(404, "Prepare the search again to refresh its preview.")
            if spec.owner_token is not None and (
                    not owns_run(spec.run_id, row[1], spec.owner_token)
                    or spec.owner_epoch is not None and spec.owner_epoch != row[2]):
                raise HTTPException(403, "The run owner token is invalid.")
            if spec.cursor >= row[0]:
                return Response(status_code=204)
            result = await read()
            if result is None:
                raise HTTPException(404, "This snapshot is unavailable under current policy.")
            return Response(event_frame(row[0], "result", result), media_type="text/event-stream")
        if channel.resetting:
            raise HTTPException(404, "This run is being reset.")
        if spec.owner_token is not None and not channel.owns(spec.owner_token, spec.owner_epoch):
            raise HTTPException(403, "The run owner token is invalid.")
        owner = channel.owns(spec.owner_token)
        if spec.cursor > channel.sequence:
            raise HTTPException(409, "The event cursor is ahead of this run.")
        plan = app.state.discovery.plans.get(spec.run_id)
        async def execute():
            try:
                await app.state.discovery.run(spec.run_id, emit=channel.publish, analyze=analyze, chrome_copilot=spec.chrome_copilot,
                    terminal=lambda epoch: (channel.sequence + 1, channel.digest, epoch, channel.owner_epoch))
                channel.publish("result", None)
            except PlanMissing:
                channel.publish("error", {"detail": "Prepare the search again to refresh its preview."})
            except (RunBusy, sqlite3.Error):
                channel.publish("error", {"detail": "The local workspace could not complete the search."})
            except Exception as error:
                LOGGER.error("Search stream failed (%s).", type(error).__name__)
                channel.publish("error", {"detail": "The engine could not complete the search."})
            finally:
                app.state.live.release()
        if not channel.task and channel.terminal is None:
            if not owner:
                raise HTTPException(403, "Only the run owner can start discovery.")
            if not plan or not isinstance(plan.query, SmartSearch):
                raise HTTPException(404, "Prepare the search again to refresh its preview.")
            if plan.query.mode == "live" and plan.research and plan.research.live_blocked:
                raise HTTPException(422, "Choose or clarify the locality before live discovery.")
            if app.state.live.locked():
                raise HTTPException(409, "A registry operation is already active.")
            await app.state.live.acquire()
            if plan.query.mode == "live" and (terms := app.state.discovery._tavily_query(plan.query, plan.place)):
                channel.tavily_preview = (terms, plan.created + 120)
            channel.task = asyncio.create_task(execute())
        if channel.terminal is not None and spec.cursor >= channel.sequence:
            return Response(status_code=204)
        generation = channel.connect(owner)
        if generation is None:
            raise HTTPException(429, "This run already has eight stream subscribers.")
        return StreamingResponse(channel.frames(spec.cursor, generation, read), media_type="text/event-stream",
                                 headers={"X-Accel-Buffering": "no"})

    @app.post("/active-discovery")
    async def active_discovery(request: Request):
        await parse_request(request, EmptyRequest)
        run = app.state.discovery.active
        return {"run_id": run.id if run and run.id in app.state.streams else None}

    @app.post("/chrome-copilot/{action}")
    async def chrome_copilot(request: Request, action: Literal["status", "resume", "pin"]):
        spec = await parse_request(request, ChromeRequest)
        check_owner(spec)
        session = app.state.discovery.chrome
        if not session or session.run_id != spec.run_id:
            raise HTTPException(404, "This browser session is unavailable.")
        if action == "resume" and not session.request_resume():
            raise HTTPException(409, "Chrome has no pending review to resume.")
        if action == "pin":
            if not spec.receipt_id or not await session.pin(spec.receipt_id):
                raise HTTPException(409, "Review the current public page in Chrome before pinning.")
            await asyncio.to_thread(app.state.store.save_chrome_pins, spec.run_id, list(session.pins))
        return {"state": session.state, "pins": session.pins}

    @app.post("/discovery-transfer")
    async def transfer_discovery(request: Request):
        spec = await parse_request(request, TransferRequest)
        channel = app.state.streams.get(spec.run_id)
        proof = spec.owner_token
        if not channel:
            raise HTTPException(409, "There is no transferable active search.")
        if (spec.phase == "commit" and spec.code and proof and spec.owner_epoch is not None
                and channel.recovered_transfer(spec.code, proof, spec.owner_epoch)):
            return {"owner_epoch": channel.owner_epoch}
        run = app.state.discovery.active
        if not run or run.id != spec.run_id or run.sealed or run.stop.is_set() or channel.resetting:
            raise HTTPException(409, "There is no transferable active search.")
        if spec.code is None:
            if spec.phase is not None:
                raise HTTPException(422, "Supply the transfer code.")
            check_owner(spec)
            return {"code": channel.offer_transfer(), "expires_in_seconds": 60}
        if not proof or not re.fullmatch(r"[a-f0-9]{64}", proof):
            raise HTTPException(403, "Supply the destination capability.")
        if spec.phase == "prepare" and spec.owner_epoch is None:
            if (epoch := channel.prepare_transfer(spec.code, proof)) is not None:
                return {"owner_epoch": epoch}
        if spec.phase == "commit" and spec.owner_epoch is not None:
            if channel.commit_transfer(spec.code, proof, spec.owner_epoch):
                return {"owner_epoch": channel.owner_epoch}
        raise HTTPException(403, "The transfer proof or epoch is invalid, expired or already used.")

    @app.post("/discovery-reset")
    async def discovery_reset(request: Request):
        spec = await parse_request(request, ResetRequest)
        async with app.state.run_reset:
            streams = app.state.streams
            if spec.run_id not in streams:
                row = await asyncio.to_thread(app.state.store.terminal_owner, spec.run_id)
                if not row or not owns_run(spec.run_id, row[1], spec.owner_token) or spec.owner_epoch != row[2]:
                    raise HTTPException(403, "Only the run owner can perform this action.")
                streams[spec.run_id] = RunStream.completed(spec.run_id, row[1], row[2], row[0])
            channel = check_owner(spec)
            if spec.nonce is None:
                return {"nonce": channel.offer_reset(), "expires_in_seconds": 60}
            if not channel.begin_reset(spec.nonce):
                raise HTTPException(403, "The reset confirmation is invalid, expired or already used.")
            app.state.discovery.stop(spec.run_id)
            await app.state.discovery.close_chrome(spec.run_id)
            app.state.discovery.plans.pop(spec.run_id, None)
            try:
                async with app.state.live:
                    retired = await asyncio.to_thread(app.state.store.delete_run, spec.run_id)
                    if not retired:
                        raise HTTPException(503, "The run data was removed. Local artifacts are queued for retirement.")
                    streams.pop(spec.run_id, None)
            except BaseException:
                channel.resetting = False
                raise
        return {"reset": True}

    @app.post("/discovery-status")
    async def discovery_status(request: Request):
        spec = await parse_request(request, DiscoveryRequest)
        return app.state.discovery.progress(spec.run_id) or {"stage": "Idle", "outgoing": [], "leads": []}

    @app.post("/discovery-stop")
    async def discovery_stop(request: Request):
        spec = await parse_request(request, OwnerRequest)
        channel = app.state.streams.get(spec.run_id)
        if channel is None:
            row = await asyncio.to_thread(app.state.store.terminal_owner, spec.run_id)
            if (not row or not owns_run(spec.run_id, row[1], spec.owner_token)
                    or spec.owner_epoch is not None and spec.owner_epoch != row[2]):
                raise HTTPException(403, "Only the run owner can perform this action.")
            return {"stopped": True, "terminal": True}
        check_owner(spec)
        terminal = channel.terminal is not None
        stopped = terminal or app.state.discovery.stop(spec.run_id)
        await app.state.discovery.close_chrome(spec.run_id)
        return {"stopped": stopped, "terminal": terminal}

    @app.post("/discovery-read", response_model=SearchResult)
    async def discovery_read(request: Request):
        spec = await parse_request(request, DiscoveryRequest)
        if (channel := app.state.streams.get(spec.run_id)) and channel.resetting:
            raise HTTPException(404, "This run is being reset.")
        await asyncio.to_thread(app.state.store.purge, expired_only=True)
        result = await asyncio.to_thread(app.state.store.read_discovery, spec.run_id)
        if result is None:
            raise HTTPException(404, "The local snapshot is unavailable under current policy.")
        return result

    @app.post("/purge")
    async def purge(request: Request):
        await parse_request(request, PurgeRequest)
        if app.state.live.locked() or app.state.discovery.active:
            raise HTTPException(409, "Stop the active operation before purging local evidence.")
        async with app.state.live:
            await app.state.bootstrap.pause()
            app.state.discovery.plans.clear()
            app.state.streams.clear()
            await asyncio.to_thread(app.state.store.purge)
        return {"purged": True}

    @app.post("/dossier")
    async def dossier(request: Request):
        spec = await parse_request(request, ExportRequest)
        saved = await asyncio.to_thread(app.state.store.export, spec.entity_id, spec.format)
        if saved is None:
            raise HTTPException(404, "This candidate could not be found.")
        filename, contents = saved
        return Response(contents, media_type="application/json" if spec.format == "json" else "text/markdown",
                        headers={"Content-Disposition": f'attachment; filename="{filename}"'})

    @app.post("/photo")
    async def photo(request: Request):
        try:
            spec = EntityRequest(entity_id=request.headers.get("x-publicscope-entity", ""))
        except ValidationError:
            raise HTTPException(422, "Supply a valid candidate ID.") from None
        kind = request.headers.get("content-type", "").split(";")[0].lower().strip()
        if kind not in FORMATS.values():
            raise HTTPException(415, "Choose a JPEG, PNG or WebP file.")
        body = await bounded_body(request, PHOTO_LIMIT)
        try:
            image, metadata = await asyncio.to_thread(clean_image, body, kind)
            attached = await asyncio.to_thread(app.state.store.attach_photo, spec.entity_id, image, metadata)
        except ValueError as error:
            raise HTTPException(422, str(error)) from None
        if not attached:
            raise HTTPException(404, "This candidate could not be found.")
        return attached

    @app.post("/photo-draft")
    async def photo_draft(request: Request):
        kind = request.headers.get("content-type", "").split(";")[0].lower().strip()
        if kind not in FORMATS.values():
            raise HTTPException(415, "Choose a JPEG, PNG or WebP file.")
        body = await bounded_body(request, PHOTO_LIMIT)
        try:
            contents, _ = await asyncio.to_thread(clean_image, body, kind)
        except ValueError as error:
            raise HTTPException(422, str(error)) from None
        return Response(contents, media_type="image/png")

    @app.post("/photo-preview")
    async def photo_preview(request: Request):
        spec = await parse_request(request, EntityRequest)
        image = await asyncio.to_thread(app.state.store.read_photo, spec.entity_id)
        if not image:
            return Response(status_code=204)
        contents, metadata = image
        return Response(contents, media_type="image/png", headers={
            "X-PublicScope-Photo-EXIF": "removed" if metadata["input_had_exif"] else "absent",
        })

    @app.post("/photo-evidence")
    async def photo_evidence(request: Request):
        spec = await parse_request(request, EntityRequest)
        reference = await asyncio.to_thread(app.state.store.photo_evidence, spec.entity_id)
        if reference is None:
            return Response(status_code=204)
        return reference

    @app.post("/avatar")
    async def avatar(request: Request):
        spec = await parse_request(request, AvatarRequest)
        facts = await asyncio.to_thread(app.state.store.avatar_facts, spec.entity_id)
        endpoint = next((url for fact in facts if fact.source.provider == spec.provider
                         and (url := avatar_endpoint(spec.provider, str(fact.value)))), None)
        if not endpoint:
            raise HTTPException(404, "No eligible public avatar was published for this candidate.")
        try:
            if app.state.live.locked():
                raise HTTPException(409, "A registry operation is already active.")
            async with app.state.live:
                page = await app.state.client.get(endpoint)
            image, _ = await asyncio.to_thread(clean_image, page.body)
        except (UpstreamError, ValueError):
            raise HTTPException(503, "The public avatar could not be loaded from its publisher.") from None
        return Response(image, media_type="image/png")

    return app


app = create_app()
