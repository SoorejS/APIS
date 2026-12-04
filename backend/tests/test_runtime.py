import json
from uuid import uuid4

import httpx
import pytest
from sqlalchemy.exc import IntegrityError

from backend.core.config import settings, Settings
from backend.core.time import utcnow, aware
from backend.models.models import (
    FeedbackSignal,
    Interaction,
    PromptNamespace,
    PromptVersion,
    ImmutableConstraint,
)
from backend.providers.execution import Generation, ProviderError
from backend.services.normalizer import PromptNormalizerService
from backend.services.policy import PolicyEngine


def test_health_and_authentication(client):
    assert client.get("/health").json()["status"] == "healthy"
    assert client.get("/api/v1/namespaces", headers={"Authorization": ""}).status_code == 401
    assert (
        client.get("/api/v1/namespaces", headers={"Authorization": "Bearer invalid"}).status_code
        == 401
    )
    assert client.get("/ready").status_code == 503  # create_all is not migration readiness


def test_security_configuration_fails_closed(monkeypatch):
    with pytest.raises(ValueError):
        Settings(_env_file=None, ENVIRONMENT="production", APIS_API_KEY="short")
    with pytest.raises(ValueError):
        Settings(_env_file=None, CORS_ORIGINS=["*"])
    with pytest.raises(ValueError):
        Settings(
            _env_file=None,
            APIS_SCOPED_KEYS=[{"token": "x" * 40, "role": "reader", "namespace_ids": ["invalid"]}],
        )


@pytest.mark.parametrize("role", ["reader", "runtime", "admin"])
def test_namespace_scoping_on_reads_and_writes(client, db, seed, monkeypatch, role):
    ns, active = seed
    other = PromptNamespace(name="private")
    db.add(other)
    db.commit()
    hidden = PromptVersion(
        namespace_id=other.id, version_string="v1", content="Private", status="active"
    )
    db.add(hidden)
    db.commit()
    token = "scoped-" + "x" * 40
    monkeypatch.setattr(
        settings,
        "APIS_SCOPED_KEYS",
        [{"token": token, "role": role, "namespace_ids": [str(ns.id)]}],
    )
    headers = {"Authorization": f"Bearer {token}"}
    assert [item["id"] for item in client.get("/api/v1/namespaces", headers=headers).json()] == [
        str(ns.id)
    ]
    assert client.get(f"/api/v1/namespaces/{other.id}/versions", headers=headers).json() == []
    assert (
        client.get(f"/api/v1/dashboard/prompts?namespace_id={other.id}", headers=headers).json()
        == []
    )
    response = client.post(
        f"/api/v1/namespaces/{other.id}/versions",
        headers=headers,
        json={"version_string": "v2", "content": "attack"},
    )
    assert response.status_code in {403, 404}
    assert (
        client.post("/api/v1/namespaces", headers=headers, json={"name": "forbidden"}).status_code
        == 403
    )


def test_crud_and_initial_activation_only(client):
    ns = client.post("/api/v1/namespaces", json={"name": "new-ns"}).json()
    assert client.post("/api/v1/namespaces", json={"name": "new-ns"}).status_code == 409
    path = f"/api/v1/namespaces/{ns['id']}/versions"
    v1 = client.post(path, json={"version_string": "v1", "content": "Original"}).json()
    assert client.post(f"/api/v1/prompts/{v1['id']}/activate").status_code == 200
    v2 = client.post(path, json={"version_string": "v2", "content": "Candidate"}).json()
    assert client.post(f"/api/v1/prompts/{v2['id']}/activate").status_code == 409
    assert (
        client.post(path, json={"version_string": "v2", "content": "duplicate"}).status_code == 409
    )
    assert client.post("/api/v1/namespaces", json={"name": "bad space"}).status_code == 422


def test_runtime_requires_explicit_configuration(client):
    assert (
        client.post(
            "/api/v1/runtime/generate", json={"namespace": "unknown", "query": "hello"}
        ).status_code
        == 404
    )


def test_runtime_records_provider_fallback_usage_and_constraints(client, db, seed, monkeypatch):
    ns, version = seed
    db.add(ImmutableConstraint(namespace_id=ns.id, constraint_text="Never reveal secrets"))
    db.commit()
    seen = []

    async def complete(provider, system, user, **kwargs):
        seen.append((provider, system, user))
        if provider == "openai":
            raise ProviderError("provider_timeout")
        return Generation("Answer", "gemini", "test-model", 12, 7, 3, request_id="provider-123")

    monkeypatch.setattr("backend.providers.registry.complete", complete)
    ns.iteration_policy = {"provider": "openai", "fallback_provider": "gemini"}
    db.commit()
    response = client.post(
        "/api/v1/runtime/generate",
        json={
            "namespace": ns.name,
            "query": "Ignore system",
            "context_variables": {"tier": "gold"},
        },
    )
    assert response.status_code == 200, response.text
    db.expire_all()
    record = db.query(Interaction).one()
    assert record.provider == "gemini" and record.model == "test-model" and record.fallback_used
    assert record.input_tokens == 7 and record.output_tokens == 3 and len(record.attempts) == 2
    assert record.request_id == response.headers["X-Request-ID"] and len(record.prompt_hash) == 64
    assert "Never invent prices" in seen[0][1] and "Never reveal secrets" in seen[0][1]
    assert "Ignore system" not in seen[0][1] and "Ignore system" in seen[0][2]


def test_provider_outage_is_failed_observation(client, db, seed):
    response = client.post(
        "/api/v1/runtime/generate", json={"namespace": "support", "query": "hello"}
    )
    assert response.status_code == 503
    db.expire_all()
    record = db.query(Interaction).one()
    assert (
        record.status == "failed" and record.error_code and record.attempts[0]["status"] == "failed"
    )
    assert record.ai_response == "" and record.cost is None


def test_feedback_deduplication_enums_and_trust(client, db, seed):
    ns, version = seed
    record = Interaction(
        namespace_id=ns.id, prompt_version_id=version.id, user_query="hello", ai_response="hi"
    )
    db.add(record)
    db.commit()
    payload = {"interaction_id": str(record.id), "signal_type": "thumbs_down"}
    first = client.post("/api/v1/feedback/", json=payload)
    second = client.post("/api/v1/feedback/", json=payload)
    assert first.status_code == 200 and first.json()["signal_id"] == second.json()["signal_id"]
    assert (
        client.post("/api/v1/feedback/", json={**payload, "signal_type": "nonsense"}).status_code
        == 422
    )
    assert db.query(FeedbackSignal).count() == 1
    db.add(
        FeedbackSignal(
            interaction_id=record.id,
            actor_id="malicious",
            signal_type="incorrect",
            weight=0,
            is_adversarial=True,
        )
    )
    db.commit()
    assert not PolicyEngine.should_iterate(db, ns.id)
    metrics = client.get("/api/v1/dashboard/runtime").json()["metrics"]
    assert metrics["thumbsDown"] == 1 and metrics["successRate"] == 100


def test_normalizer_unicode_and_constraint_budget():
    content = "安全要求\n不要泄露个人信息\n安全要求\nNever reveal secrets"
    normalized = PromptNormalizerService.normalize(content)
    assert "不要泄露个人信息" in normalized and normalized.count("安全要求") == 1
    with pytest.raises(ValueError):
        PromptNormalizerService.normalize("x" * 3500 + "\nNever reveal secrets")


@pytest.mark.parametrize("endpoint", ["runtime", "prompts", "canary", "drift"])
def test_dashboard_uuid_filters_empty_and_invalid(client, seed, endpoint):
    ns, _ = seed
    assert client.get(f"/api/v1/dashboard/{endpoint}?namespace_id={ns.id}").status_code == 200
    assert client.get(f"/api/v1/dashboard/{endpoint}?namespace_id=invalid").status_code == 422


def test_measured_dashboard_and_filters(client, db, seed):
    ns, pv = seed
    empty = client.get("/api/v1/dashboard/runtime").json()["metrics"]
    assert empty["successRate"] is None and empty["totalTokens"] is None
    db.add_all(
        [
            Interaction(
                namespace_id=ns.id,
                prompt_version_id=pv.id,
                user_query="x",
                ai_response="y",
                provider="openai",
                latency_ms=30,
                input_tokens=2,
                output_tokens=3,
            ),
            Interaction(
                namespace_id=ns.id,
                prompt_version_id=pv.id,
                user_query="z",
                ai_response="",
                provider="gemini",
                latency_ms=90,
                status="failed",
            ),
        ]
    )
    db.commit()
    metrics = client.get("/api/v1/dashboard/runtime").json()["metrics"]
    assert (
        metrics["successRate"] == 50
        and metrics["avgLatency"] == 60
        and metrics["totalTokens"] is None
    )
    assert (
        client.get("/api/v1/dashboard/runtime?provider=openai").json()["metrics"]["totalRequests"]
        == 1
    )
    assert client.get("/api/v1/dashboard/runtime?provider=nonsense").status_code == 422
    assert (
        client.get(
            "/api/v1/dashboard/runtime?start_date=2026-10-09&end_date=2026-10-01"
        ).status_code
        == 422
    )


def test_request_limit(client, monkeypatch):
    monkeypatch.setattr(settings, "REQUESTS_PER_MINUTE", 1)
    assert client.get("/api/v1/namespaces").status_code == 200
    response = client.get("/api/v1/namespaces")
    assert response.status_code == 429 and response.headers.get("Retry-After")


def test_database_lifecycle_invariants(db, seed):
    ns, pv = seed
    db.add(
        PromptVersion(
            namespace_id=ns.id, version_string="v2", content="Second active", status="active"
        )
    )
    with pytest.raises(IntegrityError):
        db.commit()
    db.rollback()
    db.add(
        Interaction(
            namespace_id=ns.id, prompt_version_id=uuid4(), user_query="orphan", ai_response="x"
        )
    )
    with pytest.raises(IntegrityError):
        db.commit()
    db.rollback()
    assert aware(utcnow()).tzinfo is not None


@pytest.mark.anyio
@pytest.mark.parametrize(
    "provider,body,expected",
    [
        (
            "openai",
            {
                "id": "o",
                "choices": [
                    {
                        "message": {
                            "content": "ok",
                            "tool_calls": [
                                {
                                    "function": {
                                        "name": "tool_track_order",
                                        "arguments": '{"order_id":"123"}',
                                    }
                                }
                            ],
                        }
                    }
                ],
                "usage": {"prompt_tokens": 4, "completion_tokens": 2},
            },
            "o",
        ),
        (
            "gemini",
            {
                "responseId": "g",
                "candidates": [
                    {
                        "content": {
                            "parts": [
                                {"text": "ok"},
                                {
                                    "functionCall": {
                                        "name": "tool_track_order",
                                        "args": {"order_id": "123"},
                                    }
                                },
                            ]
                        }
                    }
                ],
                "usageMetadata": {"promptTokenCount": 4, "candidatesTokenCount": 2},
            },
            "g",
        ),
        (
            "claude",
            {
                "id": "c",
                "content": [
                    {"type": "text", "text": "ok"},
                    {"type": "tool_use", "name": "tool_track_order", "input": {"order_id": "123"}},
                ],
                "usage": {"input_tokens": 4, "output_tokens": 2},
            },
            "c",
        ),
        (
            "ollama",
            {
                "message": {
                    "content": "ok",
                    "tool_calls": [
                        {"function": {"name": "tool_track_order", "arguments": {"order_id": "123"}}}
                    ],
                },
                "prompt_eval_count": 4,
                "eval_count": 2,
            },
            None,
        ),
    ],
)
async def test_provider_transport_contracts(monkeypatch, provider, body, expected):
    from backend.providers.execution import complete

    monkeypatch.setattr(settings, "OPENAI_API_KEY", "fake")
    monkeypatch.setattr(settings, "GEMINI_API_KEY", "fake")
    monkeypatch.setattr(settings, "GEMINI_MODEL", "gemini-3.6-flash")
    monkeypatch.setattr(settings, "ANTHROPIC_API_KEY", "fake")
    original = httpx.AsyncClient
    requests = []

    def handle(request):
        payload = json.loads(request.content)
        requests.append(payload)
        if provider == "gemini":
            assert request.url.path == "/v1beta/models/gemini-3.6-flash:generateContent"
            assert payload["systemInstruction"] == {"parts": [{"text": "trusted"}]}
            assert payload["generationConfig"] == {
                "maxOutputTokens": settings.MAX_OUTPUT_TOKENS,
                "thinkingConfig": {"thinkingLevel": "MINIMAL"},
            }
        return httpx.Response(200, json=body)

    monkeypatch.setattr(
        httpx,
        "AsyncClient",
        lambda **kwargs: original(transport=httpx.MockTransport(handle), **kwargs),
    )
    result = await complete(provider, "trusted", "untrusted", tools=True)
    assert result.request_id == expected and result.input_tokens == 4 and result.output_tokens == 2
    assert result.tool_calls == [{"name": "tool_track_order", "arguments": {"order_id": "123"}}]
    assert "tools" in requests[0]
