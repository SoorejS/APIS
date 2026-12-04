from backend.providers.execution import complete


class OllamaProvider:
    @staticmethod
    async def generate(prompt: str) -> str:
        return (await complete("ollama", "Follow the supplied task.", prompt)).response_text
