"""FastAPI application factory. Run with uvicorn drive.main:create_app --factory."""

import hashlib
import logging
import secrets
import sqlite3
from pathlib import Path
from tempfile import SpooledTemporaryFile
from urllib.parse import quote
from uuid import uuid4

import anyio
from fastapi import APIRouter, Depends, FastAPI, HTTPException, Request, Response
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from minio.error import MinioException
from pydantic import BaseModel, ConfigDict, SecretStr, StrictBool
from redis.exceptions import RedisError
from starlette.concurrency import run_in_threadpool
from urllib3.exceptions import HTTPError

from .backend import Settings, connect
from .catalog import Catalog, clean_name

STATIC = Path(__file__).parent / "static"
COOKIE = "vay_session"
TTL = 12 * 3600
log = logging.getLogger("uvicorn.error")


class SignIn(BaseModel):
    password: SecretStr


class Folder(BaseModel):
    name: str


class Changes(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str | None = None
    folder: str | None = None
    starred: StrictBool | None = None
    trashed: StrictBool | None = None


def session_key(token):
    return "drive:session:" + hashlib.sha256(token.encode()).hexdigest()


def create_app(settings=None, services=None):
    config = settings or Settings.load()
    cache, store, bucket = services or connect()
    catalog = Catalog(config.db_path, config.capacity)
    app = FastAPI(title="VAY Drive", version="0.1.0", docs_url=None, redoc_url=None)
    app.mount("/static", StaticFiles(directory=STATIC), name="static")

    @app.middleware("http")
    async def guard(request: Request, call_next):
        # No CORS. Cross-origin forms cannot set the custom request header.
        if request.method not in {"GET", "HEAD"}:
            if request.headers.get("x-vay-drive") != "1":
                return JSONResponse({"detail": "Missing X-VAY-Drive header."}, 403)
            if (
                request.method in {"POST", "PATCH"}
                and request.url.path != "/api/logout"
            ):
                length = request.headers.get("content-length", "")
                if not length.isdecimal() or len(length) > 6 or int(length) > 8192:
                    return JSONResponse(
                        {"detail": "Expected a small request body."}, 413
                    )
        response = await call_next(request)
        response.headers.update(
            {
                "Cache-Control": "no-store",
                "X-Content-Type-Options": "nosniff",
                "Referrer-Policy": "no-referrer",
                "Content-Security-Policy": "default-src 'self'; object-src 'none'; "
                "frame-ancestors 'none'; base-uri 'none'; form-action 'self'",
            }
        )
        return response

    async def unavailable(request, exc):
        log.error("Dependency unavailable: %s", type(exc).__name__)
        return JSONResponse({"detail": "Storage service unavailable. Try again."}, 503)

    for error in (RedisError, MinioException, HTTPError, sqlite3.Error, OSError):
        app.add_exception_handler(error, unavailable)

    def require_owner(request: Request):
        token = request.cookies.get(COOKIE, "")
        if not token or not cache.exists(session_key(token)):
            raise HTTPException(401, "Sign in to continue.")

    api = APIRouter(prefix="/api", dependencies=[Depends(require_owner)])

    @app.get("/")
    def index():
        return FileResponse(STATIC / "index.html")

    @app.get("/health")
    def health():
        cache.ping()
        if not store.bucket_exists(bucket):
            raise HTTPException(503, "Bucket unavailable.")
        with catalog.connection() as db:
            db.execute("SELECT 1 FROM files LIMIT 1")
        return {"status": "ok"}

    @app.post("/api/login", status_code=204)
    def login(data: SignIn, request: Request, response: Response):
        attempts = "drive:login:" + (request.client.host if request.client else "local")
        with cache.pipeline() as pipe:
            count, _ = pipe.incr(attempts).expire(attempts, 60).execute()
        if count > 8:
            raise HTTPException(429, "Too many attempts. Try again in a minute.")
        if not secrets.compare_digest(
            data.password.get_secret_value().encode(), config.password.encode()
        ):
            raise HTTPException(401, "Incorrect drive password.")
        cache.delete(attempts)
        token = secrets.token_urlsafe(32)
        cache.set(session_key(token), "owner", ex=TTL)
        response.set_cookie(
            COOKIE,
            token,
            max_age=TTL,
            httponly=True,
            secure=config.secure_cookie,
            samesite="strict",
        )

    @api.post("/logout", status_code=204)
    def logout(request: Request, response: Response):
        cache.delete(session_key(request.cookies[COOKIE]))
        response.delete_cookie(
            COOKIE, secure=config.secure_cookie, httponly=True, samesite="strict"
        )

    @api.get("/drive")
    def drive():
        return {**catalog.snapshot(), "max_file": config.max_file}

    @api.post("/folders", status_code=201)
    def new_folder(data: Folder):
        return catalog.new_folder(data.name)

    @api.delete("/folders/{key}", status_code=204)
    def remove_folder(key: str):
        catalog.remove_folder(key)

    def preflight(size, folder):
        with catalog.connection() as db:
            catalog.check_space(db, size, folder)

    def save(source, name, size, folder):
        key = uuid4().hex
        source.seek(0)
        store.put_object(bucket, key, source, size, num_parallel_uploads=1)
        try:
            return catalog.add(key, name, size, folder)
        except Exception:
            try:
                store.remove_object(bucket, key)
            except Exception:
                log.exception("Could not clean up unindexed object %s", key)
            raise

    @api.put("/files", status_code=201)
    async def upload(request: Request, name: str, folder: str | None = None):
        name = clean_name(name)
        length = request.headers.get("content-length", "")
        if not length.isdecimal() or len(length) > 18:
            raise HTTPException(411, "Provide Content-Length.")
        size = int(length)
        if size > config.max_file:
            raise HTTPException(413, "File exceeds the upload limit.")
        await run_in_threadpool(preflight, size, folder)
        received = 0
        with SpooledTemporaryFile(max_size=1024**2) as source:
            async for chunk in request.stream():
                received += len(chunk)
                if received > size:
                    raise HTTPException(413, "Upload exceeds declared length.")
                if chunk:
                    await run_in_threadpool(source.write, chunk)
            if received != size:
                raise HTTPException(400, "Incomplete upload.")
            return await run_in_threadpool(save, source, name, size, folder)

    @api.patch("/files/{key}")
    def change(key: str, data: Changes):
        changes = data.model_dump(exclude_unset=True)
        if not changes or any(v is None and k != "folder" for k, v in changes.items()):
            raise HTTPException(422, "Provide a valid change.")
        return catalog.update(key, changes)

    @api.get("/files/{key}")
    def download(key: str):
        with catalog.connection() as db:
            item = catalog.get(db, key)
        if item["trashed"]:
            raise HTTPException(404, "Restore this file before downloading.")
        obj = store.get_object(bucket, key)

        async def stream():
            try:
                while chunk := await run_in_threadpool(obj.read, 128 * 1024):
                    yield chunk
            finally:
                with anyio.CancelScope(shield=True):
                    await run_in_threadpool(obj.close)
                    obj.release_conn()

        return StreamingResponse(
            stream(),
            media_type="application/octet-stream",
            headers={
                "Content-Disposition": "attachment; filename*=UTF-8''"
                + quote(item["name"], safe=""),
                "Content-Length": str(item["size"]),
            },
        )

    @api.delete("/files/{key}", status_code=204)
    def purge(key: str):
        # Serialize with restore. If removal fails, the row remains available for retry.
        with catalog.connection(True) as db:
            if not catalog.get(db, key)["trashed"]:
                raise HTTPException(409, "Move the file to Trash first.")
            store.remove_object(bucket, key)
            db.execute("DELETE FROM files WHERE id=?", (key,))

    app.include_router(api)
    return app
