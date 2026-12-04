from backend.providers.execution import complete, ProviderError


class ProviderRegistry:
    names = {"gemini", "openai", "claude", "ollama"}

    def get_provider(self, name):
        if name not in self.names:
            raise ValueError("Unknown provider")
        from importlib import import_module

        module = import_module(f"backend.providers.{name}")
        return getattr(
            module,
            {
                "gemini": "GeminiProvider",
                "openai": "OpenAIProvider",
                "claude": "ClaudeProvider",
                "ollama": "OllamaProvider",
            }[name],
        )

    async def generate_result(self, provider_name, system, user, fallback_name=None, **kwargs):
        if provider_name not in self.names or (fallback_name and fallback_name not in self.names):
            raise ProviderError("unknown_provider")
        attempts = []
        providers = [provider_name] + (
            [fallback_name] if fallback_name and fallback_name != provider_name else []
        )
        for provider in providers:
            try:
                result = await complete(provider, system, user, **kwargs)
                result.attempts = attempts + [
                    {"provider": provider, "status": "succeeded", "request_id": result.request_id}
                ]
                return result
            except ProviderError as exc:
                attempts.append({"provider": provider, "status": "failed", "error_code": exc.code})
        raise ProviderError("all_providers_failed", attempts)

    async def generate_with_fallback(self, provider_name, prompt, fallback_name=None):
        # Compatibility for plain task strings; role boundaries require generate_result.
        result = await self.generate_result(
            provider_name,
            "Execute the supplied task while respecting its constraints.",
            prompt,
            fallback_name,
        )
        return result.response_text


registry = ProviderRegistry()
