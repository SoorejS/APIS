from backend.providers.execution import complete


class GeminiProvider:
    @staticmethod
    async def generate(prompt: str) -> str:
        return (
            await complete(
                "gemini", "Follow the supplied task and return only the requested result.", prompt
            )
        ).response_text
