from backend.providers.execution import complete


class ClaudeProvider:
    @staticmethod
    async def generate(prompt: str) -> str:
        return (await complete("claude", "Follow the supplied task.", prompt)).response_text
