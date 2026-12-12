import asyncio
import hashlib
import hmac
import json
import logging
import os
import sqlite3
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Literal

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse, Response, StreamingResponse
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from .ai_ranker import analyze
from .ai_strategist import plan_research
from .discovery import Discovery, PlanMissing, RunBusy
from .geography import LocalityError
from .model_provider import OPENAI_MODEL, openai_configured
from .models import ALIASES, ResearchRequest, Search, SearchResult, SmartSearch, SparseSearch
from .photos import FORMATS, PHOTO_LIMIT, avatar_endpoint, clean_image
from .registries import Registries
from .resolve import resolve
from .storage import ROOT, Storage
from .transport import RegistryClient, UpstreamError

FIXTURE = ROOT / "tests" / "fixtures" / "records.json"
DISCOVERY_FIXTURE = FIXTURE.with_name("discovery.json")
BODY_LIMIT = 4096
LOGGER = logging.getLogger(__name__)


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


class PurgeRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    confirm: Literal[True]


class EmptyRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")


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
        return model.model_validate_json(body)
    except ValidationError as error:
        errors = error.errors(include_input=False, include_context=False, include_url=False)
        raise HTTPException(422, "; ".join(dict.fromkeys(value["msg"] for value in errors))) from None


def create_app(directory: Path | None = None, token: str | None = None, worker_host: str = "127.0.0.1:4320") -> FastAPI:
    @asynccontextmanager
    async def lifespan(app: FastAPI):
        key = token if token is not None else os.environ.get("PUBLICSCOPE_WORKER_TOKEN", "")
        if len(key) < 32 or not key.isascii():
            raise RuntimeError("Start PublicScope with launch-publicscope.ps1 to provision the worker secret.")
        runtime = directory or Path(os.environ.get("PUBLICSCOPE_RUNTIME", ROOT / ".runtime"))
        store = Storage(runtime)
        client = RegistryClient(quota=store)
        try:
            app.state.token_digest = hashlib.sha256(key.encode("ascii")).digest()
            app.state.store = store
            app.state.client = client
            app.state.registries = Registries(client, app.state.store, FIXTURE)
            app.state.discovery = Discovery(client, store, DISCOVERY_FIXTURE,
                                            live=os.getenv("PUBLICSCOPE_SPARSE_LIVE") == "1",
                                            classic=app.state.registries.fixture)
            app.state.live = asyncio.Lock()
            yield
        finally:
            await client.close()

    app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)

    @app.middleware("http")
    async def local_only(request: Request, next_handler):
        if request.headers.getlist("host") != [worker_host]:
            return JSONResponse({"detail": "Invalid loopback host."}, status_code=403)
        supplied = request.headers.getlist("x-publicscope-internal")
        if (request.headers.get("origin") is not None or request.headers.get("x-forwarded-host") is not None
                or len(supplied) != 1 or not supplied[0].isascii() or not 32 <= len(supplied[0]) <= 128
                or not hmac.compare_digest(hashlib.sha256(supplied[0].encode("ascii")).digest(),
                                           request.app.state.token_digest)):
            return JSONResponse({"detail": "Worker access denied."}, status_code=403)
        try:
            response = await next_handler(request)
        except sqlite3.OperationalError as error:
            if getattr(error, "sqlite_errorcode", 0) & 255 not in (sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED):
                raise
            response = JSONResponse({"detail": "Local storage is busy. Try again shortly."},
                                    status_code=503, headers={"Retry-After": "2"})
        response.headers["Cache-Control"] = "no-store"
        response.headers["X-Content-Type-Options"] = "nosniff"
        return response

    @app.get("/health")
    async def health():
        return {"service": "PublicScope-OSINT", "version": "4.0.0", "ready": True}

    @app.post("/search", response_model=SearchResult)
    async def search(request: Request):
        query = await parse_request(request, Search)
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
                "openai_model": os.getenv("PUBLICSCOPE_OPENAI_MODEL", "").strip() or OPENAI_MODEL}

    @app.post("/discovery-plan")
    @app.post("/smart-plan")
    @app.post("/research-plan")
    async def discovery_plan(request: Request):
        model = {"/smart-plan": SmartSearch, "/research-plan": ResearchRequest}.get(request.url.path, SparseSearch)
        query = await parse_request(request, model)
        try:
            if isinstance(query, ResearchRequest):
                if app.state.live.locked():
                    raise RunBusy()
                async with app.state.live:
                    parsed, place, plan = await plan_research(query)
                    return app.state.discovery.prepare(parsed, place=place, research=plan)
            return app.state.discovery.prepare(query)
        except LocalityError as error:
            return JSONResponse({"detail": str(error), "localities": error.options}, status_code=422)
        except ValidationError:
            raise HTTPException(422, "Review conflicting or invalid structured filters.") from None
        except PermissionError as error:
            raise HTTPException(403, str(error)) from None
        except RunBusy:
            raise HTTPException(409, "Stop or wait for the active discovery run.") from None

    @app.post("/discovery-run", response_model=SearchResult)
    async def discovery_run(request: Request):
        spec = await parse_request(request, DiscoveryRequest)
        if app.state.live.locked():
            raise HTTPException(409, "A registry operation is already active.")
        try:
            async with app.state.live:
                return await app.state.discovery.run(spec.run_id)
        except RunBusy:
            raise HTTPException(409, "A discovery run is already active.") from None
        except PlanMissing:
            raise HTTPException(404, "Prepare the search again to refresh its preview.") from None

    @app.post("/search-stream")
    async def search_stream(request: Request):
        spec = await parse_request(request, DiscoveryRequest)
        plan = app.state.discovery.plans.get(spec.run_id)
        if not plan or not isinstance(plan.query, SmartSearch):
            raise HTTPException(404, "Prepare the search again to refresh its preview.")
        if app.state.live.locked():
            raise HTTPException(409, "A registry operation is already active.")
        await app.state.live.acquire()

        def frame(event, data):
            if hasattr(data, "model_dump_json"):
                payload = data.model_dump_json()
            else:
                payload = json.dumps(data, separators=(",", ":"), default=lambda value: value.model_dump(mode="json"))
            return f"event: {event}\ndata: {payload}\n\n"

        pending = asyncio.Queue()
        def emit(event, data):
            pending.put_nowait(frame(event, data))

        async def execute():
            try:
                result = await app.state.discovery.run(spec.run_id, emit=emit, analyze=analyze)
                emit("result", result)
            except PlanMissing:
                emit("error", {"detail": "Prepare the search again to refresh its preview."})
            except (RunBusy, sqlite3.Error):
                emit("error", {"detail": "The local workspace could not complete the search."})
            except Exception as error:
                LOGGER.error("Search stream failed (%s).", type(error).__name__)
                emit("error", {"detail": "The engine could not complete the search."})
            finally:
                app.state.live.release()
                pending.put_nowait(None)

        task = asyncio.create_task(execute())
        async def events():
            try:
                while (message := await pending.get()) is not None:
                    yield message
                await task
            finally:
                app.state.discovery.stop(spec.run_id)

        return StreamingResponse(events(), media_type="text/event-stream", headers={"X-Accel-Buffering": "no"})

    @app.post("/discovery-status")
    async def discovery_status(request: Request):
        spec = await parse_request(request, DiscoveryRequest)
        return app.state.discovery.progress(spec.run_id) or {"stage": "Idle", "outgoing": [], "leads": []}

    @app.post("/discovery-stop")
    async def discovery_stop(request: Request):
        spec = await parse_request(request, DiscoveryRequest)
        return {"stopped": app.state.discovery.stop(spec.run_id)}

    @app.post("/discovery-read", response_model=SearchResult)
    async def discovery_read(request: Request):
        spec = await parse_request(request, DiscoveryRequest)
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
            app.state.discovery.plans.clear()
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

    @app.post("/photo-preview")
    async def photo_preview(request: Request):
        spec = await parse_request(request, EntityRequest)
        image = await asyncio.to_thread(app.state.store.read_photo, spec.entity_id)
        if not image:
            raise HTTPException(404, "No local reference photo is attached.")
        contents, metadata = image
        return Response(contents, media_type="image/png", headers={
            "X-PublicScope-Photo-EXIF": "removed" if metadata["input_had_exif"] else "absent",
        })

    @app.post("/photo-evidence")
    async def photo_evidence(request: Request):
        spec = await parse_request(request, EntityRequest)
        reference = await asyncio.to_thread(app.state.store.photo_evidence, spec.entity_id)
        if reference is None:
            raise HTTPException(404, "No local reference photo is attached.")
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
