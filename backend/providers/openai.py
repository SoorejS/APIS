from backend.providers.execution import complete


class OpenAIProvider:
    @staticmethod
    async def generate(prompt: str) -> str:
        return (await complete("openai", "Follow the supplied task.", prompt)).response_text
