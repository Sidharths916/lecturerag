from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles
from fastapi.responses import FileResponse
from fastapi.middleware.cors import CORSMiddleware

from backend.config import get_settings
from backend.router.process import router as process_router
from backend.router.query   import router as query_router
from backend.router.media   import router as media_router
from backend.services.health import router as health_router
from backend.middleware.rate_limit  import RateLimitMiddleware
from backend.middleware.request_id  import RequestIDMiddleware
from backend.middleware.security    import SecurityMiddleware, CORS_KWARGS
from backend.services.observability import logger


@asynccontextmanager
async def lifespan(app: FastAPI):
    settings = get_settings()
    Path(settings.tmp_dir).mkdir(parents=True, exist_ok=True)
    Path(settings.chroma_db_path).mkdir(parents=True, exist_ok=True)

    logger.info("startup.begin", whisper_model=settings.whisper_model)

    from backend.pipeline.indexer import get_embedder
    get_embedder()
    logger.info("startup.embedder_ready")

    from backend.pipeline.transcriber import load_whisper
    load_whisper(settings.whisper_model)
    logger.info("startup.whisper_ready", model=settings.whisper_model)

    logger.info("startup.complete")
    yield
    logger.info("shutdown")


app = FastAPI(
    title="LectureRAG API",
    version="1.0.0",
    lifespan=lifespan,
    docs_url="/api/docs",
    redoc_url="/api/redoc",
    openapi_url="/api/openapi.json",
)

# ── Middleware stack (order matters — outermost = first to run) ───────────────
app.add_middleware(SecurityMiddleware)          # Layer 8:  WAF + body size
app.add_middleware(RateLimitMiddleware)         # Layer 10: rate limiting
app.add_middleware(RequestIDMiddleware)         # Layer 12: correlation IDs
app.add_middleware(CORSMiddleware, **CORS_KWARGS)  # Layer 8: CORS

# ── Routers ───────────────────────────────────────────────────────────────────
app.include_router(process_router, prefix="/api")
app.include_router(query_router,   prefix="/api")
app.include_router(media_router,   prefix="/api")
app.include_router(health_router,  prefix="/api")

# ── Static frontend ───────────────────────────────────────────────────────────
frontend_dist = Path(__file__).parent.parent / "dist" / "static"
frontend_dev  = Path(__file__).parent.parent / "frontend"
frontend_dir  = frontend_dist if frontend_dist.exists() else frontend_dev

if frontend_dir.exists():
    app.mount("/static", StaticFiles(directory=str(frontend_dir)), name="static")

    @app.get("/")
    async def serve_index():
        return FileResponse(str(frontend_dir / "index.html"))

    @app.get("/{path:path}")
    async def serve_spa(path: str):
        file_path = frontend_dir / path
        if file_path.exists() and file_path.is_file():
            return FileResponse(str(file_path))
        return FileResponse(str(frontend_dir / "index.html"))
