import hashlib
import time
import asyncio
from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy.orm import Session
from backend.db.database import get_db
from backend.models.models import PromptNamespace, PromptVersion, Interaction
from backend.schemas.schemas import RuntimeGenerateRequest, RuntimeGenerateResponse
from backend.services.compiler import PromptCompilerService
from backend.services.classifier import QueryClassifier
from backend.services.canary import CanaryService
from backend.providers.registry import registry
from backend.providers.execution import ProviderError

router = APIRouter()


@router.post("/generate", response_model=RuntimeGenerateResponse)
def generate_runtime(
    request: RuntimeGenerateRequest, http_request: Request, db: Session = Depends(get_db)
):
    started = time.perf_counter()
    namespace = db.query(PromptNamespace).filter_by(name=request.namespace).first()
    if not namespace:
        raise HTTPException(404, "Namespace not found; create and configure it first")
    active = db.query(PromptVersion).filter_by(namespace_id=namespace.id, status="active").first()
    if not active:
        raise HTTPException(409, "Namespace has no active prompt")
    selected = active
    deployment = CanaryService.get_active_deployment(db, namespace.id)
    if deployment and CanaryService.should_route_to_canary(
        deployment, request.session_id or http_request.state.request_id
    ):
        selected = db.query(PromptVersion).filter_by(id=deployment.prompt_version_id).one()
    try:
        system, user = PromptCompilerService.compile_messages(
            namespace, selected, request.context_variables, request.query, db
        )
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from None
    policy = namespace.iteration_policy or {}
    interaction = Interaction(
        namespace_id=namespace.id,
        prompt_version_id=selected.id,
        session_id=request.session_id,
        user_query=request.query,
        ai_response="",
        status="failed",
        request_id=http_request.state.request_id,
        prompt_hash=hashlib.sha256((system + "\n" + user).encode()).hexdigest(),
        query_category=QueryClassifier.classify(request.query),
    )
    try:
        result = asyncio.run(
            registry.generate_result(
                policy.get("provider", "gemini"),
                system,
                user,
                fallback_name=policy.get("fallback_provider"),
            )
        )
        interaction.ai_response = result.response_text
        interaction.provider, interaction.model = result.provider, result.model
        interaction.input_tokens, interaction.output_tokens = (
            result.input_tokens,
            result.output_tokens,
        )
        interaction.cost, interaction.attempts, interaction.status = (
            result.cost,
            result.attempts,
            "succeeded",
        )
        interaction.fallback_used = len(result.attempts) > 1
    except ProviderError as exc:
        interaction.error_code, interaction.attempts = exc.code, exc.attempts
        interaction.latency_ms = round((time.perf_counter() - started) * 1000)
        db.add(interaction)
        db.commit()
        raise HTTPException(
            503, {"code": exc.code, "request_id": http_request.state.request_id}
        ) from None
    interaction.latency_ms = round((time.perf_counter() - started) * 1000)
    db.add(interaction)
    db.commit()
    db.refresh(interaction)
    return RuntimeGenerateResponse(
        interaction_id=interaction.id,
        response_text=interaction.ai_response,
        latency_ms=interaction.latency_ms,
    )
