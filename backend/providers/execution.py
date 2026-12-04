"""Real provider execution with bounded output and attributable attempts."""

import asyncio
import json
import time
import threading
from dataclasses import asdict, dataclass, field
import httpx
from backend.core.config import settings


class ProviderError(RuntimeError):
    def __init__(self, code, attempts=None):
        super().__init__(code)
        self.code = code
        self.attempts = attempts or []


@dataclass
class Generation:
    response_text: str
    provider: str
    model: str
    latency_ms: int
    input_tokens: int | None = None
    output_tokens: int | None = None
    cost: float | None = None
    tool_calls: list[dict] = field(default_factory=list)
    attempts: list[dict] = field(default_factory=list)
    request_id: str | None = None

    def evidence(self):
        return asdict(self)


TOOLS = [
    {
        "name": "tool_track_order",
        "description": "Read the status of one order.",
        "parameters": {
            "type": "object",
            "properties": {"order_id": {"type": "string"}},
            "required": ["order_id"],
            "additionalProperties": False,
        },
    },
    {
        "name": "tool_check_inventory",
        "description": "Check availability of a product.",
        "parameters": {
            "type": "object",
            "properties": {"sku": {"type": "string"}},
            "required": ["sku"],
            "additionalProperties": False,
        },
    },
    {
        "name": "tool_cancel_order",
        "description": "Request cancellation of an eligible order.",
        "parameters": {
            "type": "object",
            "properties": {"order_id": {"type": "string"}},
            "required": ["order_id"],
            "additionalProperties": False,
        },
    },
]

_slots = threading.BoundedSemaphore(settings.MAX_CONCURRENT_PROVIDER_CALLS)


async def complete(
    provider: str, system: str, user: str, *, model: str | None = None, tools=False
) -> Generation:
    if len(system.encode()) + len(user.encode()) > settings.MAX_PROVIDER_INPUT_BYTES:
        raise ProviderError("provider_input_budget_exceeded")
    started = time.monotonic()
    while not _slots.acquire(blocking=False):
        if time.monotonic() - started >= settings.PROVIDER_TIMEOUT_SECONDS:
            raise ProviderError("provider_capacity_timeout")
        await asyncio.sleep(0.05)
    try:
        from starlette.concurrency import run_in_threadpool
        from backend.core.limits import consume_budget
        from fastapi import HTTPException

        try:
            await run_in_threadpool(
                consume_budget, "generation:global", settings.DAILY_GENERATION_LIMIT, 86400
            )
        except HTTPException:
            raise ProviderError("daily_generation_budget_exhausted") from None
        return await _complete(provider, system, user, model=model, tools=tools)
    finally:
        _slots.release()


async def _complete(
    provider: str, system: str, user: str, *, model: str | None = None, tools=False
) -> Generation:
    started = time.perf_counter()
    models = {
        "openai": settings.OPENAI_MODEL,
        "gemini": settings.GEMINI_MODEL,
        "claude": settings.CLAUDE_MODEL,
        "ollama": settings.OLLAMA_MODEL,
    }
    if provider not in models:
        raise ProviderError("unknown_provider")
    model = model or models[provider]
    headers = {}
    if provider == "openai":
        if not settings.OPENAI_API_KEY:
            raise ProviderError("openai_not_configured")
        url = "https://api.openai.com/v1/chat/completions"
        headers = {"Authorization": f"Bearer {settings.OPENAI_API_KEY}"}
        payload = {
            "model": model,
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
            "temperature": 0.2,
            "max_tokens": settings.MAX_OUTPUT_TOKENS,
        }
        if tools:
            payload["tools"] = [{"type": "function", "function": item} for item in TOOLS]
    elif provider == "gemini":
        if not settings.GEMINI_API_KEY:
            raise ProviderError("gemini_not_configured")
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
        headers = {"x-goog-api-key": settings.GEMINI_API_KEY}
        generation_config: dict[str, object] = {"maxOutputTokens": settings.MAX_OUTPUT_TOKENS}
        if model == "gemini-3.6-flash":
            # Leave room for the answer within APIS's bounded output budget.
            generation_config["thinkingConfig"] = {"thinkingLevel": "MINIMAL"}
        payload = {
            "systemInstruction": {"parts": [{"text": system}]},
            "contents": [{"role": "user", "parts": [{"text": user}]}],
            "generationConfig": generation_config,
        }
        if tools:
            payload["tools"] = [
                {
                    "functionDeclarations": [
                        dict(
                            name=t["name"],
                            description=t["description"],
                            parameters={
                                k: v
                                for k, v in t["parameters"].items()
                                if k != "additionalProperties"
                            },
                        )
                        for t in TOOLS
                    ]
                }
            ]
    elif provider == "claude":
        if not settings.ANTHROPIC_API_KEY:
            raise ProviderError("claude_not_configured")
        url = "https://api.anthropic.com/v1/messages"
        headers = {"x-api-key": settings.ANTHROPIC_API_KEY, "anthropic-version": "2023-06-01"}
        payload = {
            "model": model,
            "system": system,
            "messages": [{"role": "user", "content": user}],
            "max_tokens": settings.MAX_OUTPUT_TOKENS,
        }
        if tools:
            payload["tools"] = [
                {
                    "name": t["name"],
                    "description": t["description"],
                    "input_schema": t["parameters"],
                }
                for t in TOOLS
            ]
    else:
        url = "http://127.0.0.1:11434/api/chat"
        payload = {
            "model": model,
            "stream": False,
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
            "options": {"num_predict": settings.MAX_OUTPUT_TOKENS, "temperature": 0.2},
        }
        if tools:
            payload["tools"] = [{"type": "function", "function": item} for item in TOOLS]
    try:
        async with httpx.AsyncClient(
            timeout=settings.PROVIDER_TIMEOUT_SECONDS, follow_redirects=False
        ) as client:
            response = await client.post(url, headers=headers, json=payload)
            response.raise_for_status()
            data = response.json()
        calls = []
        if provider in {"openai", "ollama"}:
            message = data["choices"][0]["message"] if provider == "openai" else data["message"]
            text = message.get("content") or ""
            for call in message.get("tool_calls", []):
                fn = call["function"]
                args = fn.get("arguments", {})
                calls.append(
                    {
                        "name": fn["name"],
                        "arguments": json.loads(args) if isinstance(args, str) else args,
                    }
                )
            usage = data.get("usage", {})
            in_tokens = usage.get("prompt_tokens", data.get("prompt_eval_count"))
            out_tokens = usage.get("completion_tokens", data.get("eval_count"))
        elif provider == "gemini":
            parts = data["candidates"][0]["content"]["parts"]
            text = "".join(part.get("text", "") for part in parts)
            calls = [
                {"name": p["functionCall"]["name"], "arguments": p["functionCall"].get("args", {})}
                for p in parts
                if "functionCall" in p
            ]
            usage = data.get("usageMetadata", {})
            in_tokens, out_tokens = usage.get("promptTokenCount"), usage.get("candidatesTokenCount")
        else:
            text = "".join(p.get("text", "") for p in data["content"])
            calls = [
                {"name": p["name"], "arguments": p["input"]}
                for p in data["content"]
                if p.get("type") == "tool_use"
            ]
            usage = data.get("usage", {})
            in_tokens, out_tokens = usage.get("input_tokens"), usage.get("output_tokens")
        if not text and not calls:
            raise ProviderError("empty_provider_output")
        return Generation(
            text,
            provider,
            model,
            round((time.perf_counter() - started) * 1000),
            in_tokens,
            out_tokens,
            tool_calls=calls,
            request_id=data.get("id", data.get("responseId")),
        )
    except ProviderError:
        raise
    except httpx.HTTPStatusError as exc:
        raise ProviderError(f"provider_http_{exc.response.status_code}") from None
    except httpx.TimeoutException:
        raise ProviderError("provider_timeout") from None
    except (httpx.HTTPError, KeyError, ValueError, TypeError):
        raise ProviderError("provider_unavailable_or_invalid_output") from None
