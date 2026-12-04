import logging
import time
from contextlib import asynccontextmanager
from pathlib import Path
from uuid import uuid4
from fastapi import Depends, FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy import text
from backend.api.v1 import runtime, feedback, prompts, iterations, evaluations, dashboard, failures
from backend.api.v2 import optimize
from backend.core.config import settings
from backend.core.security import authenticate, require_access
from backend.db.database import engine
from backend.core.logging import configure_logging

configure_logging()

logger = logging.getLogger("apis")


@asynccontextmanager
async def lifespan(app: FastAPI):
    # Apply reviewed Alembic migrations before startup, never create_all here.
    yield


app = FastAPI(title="APIS Engine", version="0.3.0", lifespan=lifespan)
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.CORS_ORIGINS,
    allow_credentials=False,
    allow_methods=["GET", "POST", "PATCH", "DELETE"],
    allow_headers=["Authorization", "Content-Type", "Idempotency-Key"],
)
for router, prefix in [
    (runtime.router, "/api/v1/runtime"),
    (feedback.router, "/api/v1/feedback"),
    (prompts.router, "/api/v1"),
    (iterations.router, "/api/v1"),
    (evaluations.router, "/api/v1"),
    (dashboard.router, "/api/v1/dashboard"),
    (failures.router, "/api/v1/failures"),
    (optimize.router, "/api/v2/optimize"),
]:
    app.include_router(router, prefix=prefix, dependencies=[Depends(require_access)])


@app.get("/health")
def health_check():
    return {"status": "healthy", "version": app.version}


@app.get("/ready", dependencies=[Depends(authenticate)])
def readiness():
    from alembic.config import Config
    from alembic.script import ScriptDirectory

    root = Path(__file__).resolve().parents[1]
    config = Config(str(root / "alembic.ini"))
    config.set_main_option("script_location", str(root / "alembic"))
    try:
        with engine.connect() as connection:
            revision = connection.execute(text("SELECT version_num FROM alembic_version")).scalar()
        ready = revision == ScriptDirectory.from_config(config).get_current_head()
        return JSONResponse(
            status_code=200 if ready else 503,
            content={"status": "ready" if ready else "schema_outdated", "version": app.version},
        )
    except Exception:
        return JSONResponse(
            status_code=503, content={"status": "database_unavailable", "version": app.version}
        )


@app.middleware("http")
async def request_observation(request: Request, call_next):
    request.state.request_id = uuid4().hex
    started = time.perf_counter()
    response = await call_next(request)
    response.headers["X-Request-ID"] = request.state.request_id
    logger.info(
        "request_completed",
        extra={
            "request_id": request.state.request_id,
            "method": request.method,
            "path": request.url.path,
            "status_code": response.status_code,
            "duration_ms": round((time.perf_counter() - started) * 1000, 2),
        },
    )
    return response


@app.exception_handler(Exception)
async def global_exception_handler(request: Request, exc: Exception):
    request_id = getattr(request.state, "request_id", uuid4().hex)
    logger.error(
        "request_failed", extra={"request_id": request_id, "error_type": type(exc).__name__}
    )
    return JSONResponse(
        status_code=500,
        content={"detail": "Internal server error", "request_id": request_id},
        headers={"X-Request-ID": request_id},
    )
