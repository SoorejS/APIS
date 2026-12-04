"""Actual model inference. Simulation lives in simulation_engine.py only."""

import asyncio
from backend.core.config import settings
from backend.providers.registry import registry


class RealLLMExecutionEngine:
    def __init__(self, model_name=None, provider="openai"):
        if provider not in registry.names:
            raise ValueError("Unknown provider")
        self.model_name = (
            model_name
            or {
                "openai": settings.OPENAI_MODEL,
                "gemini": settings.GEMINI_MODEL,
                "claude": settings.CLAUDE_MODEL,
                "ollama": settings.OLLAMA_MODEL,
            }[provider]
        )
        self.provider = provider
        configured = {
            "openai": settings.OPENAI_MODEL,
            "gemini": settings.GEMINI_MODEL,
            "claude": settings.CLAUDE_MODEL,
            "ollama": settings.OLLAMA_MODEL,
        }[provider]
        if model_name is not None and model_name != configured:
            raise ValueError("Use the model configured by the service operator")

    def execute_chat_completion(self, system_prompt, user_query, tools=None):
        result = asyncio.run(
            registry.generate_result(
                self.provider, system_prompt, user_query, model=self.model_name, tools=True
            )
        )
        return {
            **result.evidence(),
            "simulation": False,
            "tokens_in": result.input_tokens,
            "tokens_out": result.output_tokens,
        }
