"""Server-side credentials and namespace-scoped database access."""

from dataclasses import dataclass
from contextvars import ContextVar
from hashlib import sha256
from secrets import compare_digest
from uuid import UUID
import re
from fastapi import Depends, HTTPException, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from backend.core.config import settings


@dataclass(frozen=True)
class Principal:
    subject: str
    role: str
    namespace_ids: tuple[UUID, ...] | None = None


current_principal: ContextVar[Principal | None] = ContextVar("principal", default=None)
bearer = HTTPBearer(auto_error=False)


def authenticate(
    request: Request, credentials: HTTPAuthorizationCredentials | None = Depends(bearer)
):
    if not settings.APIS_API_KEY and not settings.APIS_SCOPED_KEYS:
        raise HTTPException(503, "API authentication is not configured")
    if not credentials or credentials.scheme.lower() != "bearer":
        raise HTTPException(
            401, "Bearer authentication required", headers={"WWW-Authenticate": "Bearer"}
        )
    token = credentials.credentials
    principal = None
    if settings.APIS_API_KEY and compare_digest(token, settings.APIS_API_KEY):
        actor = request.headers.get("X-Actor-ID", "")
        if actor and not re.fullmatch(r"[a-zA-Z0-9_.@-]{1,100}", actor):
            raise HTTPException(400, "Invalid actor identity")
        principal = Principal(sha256((token + ":" + actor).encode()).hexdigest()[:24], "admin")
    for item in settings.APIS_SCOPED_KEYS:
        if compare_digest(token, item["token"]):
            principal = Principal(
                sha256(token.encode()).hexdigest()[:24],
                item["role"],
                tuple(UUID(value) for value in item["namespace_ids"]),
            )
    if principal is None:
        raise HTTPException(401, "Invalid API credential", headers={"WWW-Authenticate": "Bearer"})
    mutating = request.method not in {"GET", "HEAD", "OPTIONS"}
    runtime_path = request.url.path.startswith(("/api/v1/runtime/", "/api/v1/feedback/"))
    if mutating and (
        principal.role == "reader" or (principal.role == "runtime" and not runtime_path)
    ):
        raise HTTPException(403, "Administrative permission required")
    request.state.principal = principal
    return principal


async def require_access(request: Request, principal: Principal = Depends(authenticate)):
    from starlette.concurrency import run_in_threadpool
    from backend.core.limits import consume_budget

    await run_in_threadpool(
        consume_budget, f"request:{principal.subject}", settings.REQUESTS_PER_MINUTE, 60
    )
    marker = current_principal.set(principal)
    try:
        yield principal
    finally:
        current_principal.reset(marker)
