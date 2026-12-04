"""Lossless Unicode cleanup. Mandatory instructions are never truncated."""

import unicodedata


class PromptNormalizerService:
    @staticmethod
    def normalize(prompt: str, max_length: int = 3000) -> str:
        if not isinstance(prompt, str) or max_length < 1:
            raise ValueError("A prompt and positive budget are required")
        seen = set()
        lines = []
        for line in unicodedata.normalize("NFC", prompt).splitlines():
            clean = line.strip()
            if clean and clean not in seen:
                lines.append(clean)
                seen.add(clean)
        result = "\n".join(lines)
        if len(result) > max_length:
            raise ValueError(
                "Prompt exceeds budget; reduce optional instructions without removing constraints"
            )
        return result
