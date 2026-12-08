import asyncio
import hashlib
import hmac
import os
import sqlite3
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Literal

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse, Response
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from .models import Search, SearchResult
from .registries import Registries
from .resolve import resolve
from .storage import ROOT, Storage
from .transport import RegistryClient

FIXTURE = ROOT / "tests" / "fixtures" / "records.json"
BODY_LIMIT = 4096


class ExportRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    entity_id: str = Field(pattern=r"^[a-f0-9]{32}$")
    format: Literal["md", "json"]


async def parse_request(request: Request, model: type[BaseModel]):
    if request.headers.get("content-type", "").split(";")[0].lower().strip() != "application/json":
        raise HTTPException(415, "Submit JSON.")
    body = bytearray()
    async for chunk in request.stream():
        if len(body) + len(chunk) > BODY_LIMIT:
            raise HTTPException(413, "Request is too large.")
        body.extend(chunk)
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
        client = RegistryClient()
        try:
            app.state.token_digest = hashlib.sha256(key.encode("ascii")).digest()
            app.state.store = Storage(runtime)
            app.state.registries = Registries(client, app.state.store, FIXTURE)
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
        return {"service": "PublicScope-OSINT", "version": "1.1.0", "ready": True}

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

    @app.post("/dossier")
    async def dossier(request: Request):
        spec = await parse_request(request, ExportRequest)
        saved = await asyncio.to_thread(app.state.store.export, spec.entity_id, spec.format)
        if saved is None:
            raise HTTPException(404, "This candidate could not be found.")
        filename, contents = saved
        return Response(contents, media_type="application/json" if spec.format == "json" else "text/markdown",
                        headers={"Content-Disposition": f'attachment; filename="{filename}"'})

    return app


app = create_app()
