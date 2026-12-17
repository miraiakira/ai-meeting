from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from starlette.middleware.trustedhost import TrustedHostMiddleware

from app.api.local import router
from app.core.config import Settings
from app.repositories.jobs import Conflict, Missing, Repository
from app.services.video import VideoPlayback


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or Settings()
    repository = Repository(settings)
    video = VideoPlayback(repository)
    allowed = {
        f"http://{host}:{port}"
        for host in ("127.0.0.1", "localhost")
        for port in (settings.web_port, settings.api_port)
    }

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        repository.initialize()
        try:
            yield
        finally:
            video.close()
            repository.engine.dispose()

    app = FastAPI(
        title="Kotoba Local", lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None,
    )
    app.state.repo = repository
    app.add_middleware(
        CORSMiddleware, allow_origins=sorted(allowed),
        allow_methods=["GET", "HEAD", "POST", "PATCH", "DELETE"], allow_headers=["Content-Type", "Range"],
    )
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=["127.0.0.1", "localhost"])

    @app.middleware("http")
    async def local_only(request: Request, call_next):
        origin = request.headers.get("origin")
        if origin and origin not in allowed:
            return JSONResponse({"detail": "只允许本机应用访问。"}, 403)
        if request.method == "POST" and request.url.path == "/api/transcriptions":
            try:
                length = int(request.headers.get("content-length", "0"))
            except ValueError:
                length = 0
            if length <= 0:
                return JSONResponse({"detail": "上传需要有效的 Content-Length。"}, 411)
            if length > settings.max_upload_bytes + 256 * 1024:
                return JSONResponse({"detail": "文件超过上传大小上限。"}, 413)
        response = await call_next(request)
        response.headers["Cache-Control"] = "no-store"
        response.headers["X-Content-Type-Options"] = "nosniff"
        return response

    @app.exception_handler(Missing)
    async def missing(_: Request, exc: Missing) -> JSONResponse:
        return JSONResponse({"detail": "找不到这条记录。"}, 404)

    @app.exception_handler(Conflict)
    async def conflict(_: Request, exc: Conflict) -> JSONResponse:
        return JSONResponse({"detail": str(exc)}, 409)

    app.include_router(router(repository, video))
    return app


app = create_app()
