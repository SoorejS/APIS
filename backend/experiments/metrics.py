"""Legacy demonstration metrics. These heuristics are not empirical quality measurements."""

import hashlib


class MetricsEngine:
    @staticmethod
    def get_deterministic_hash(query, salt):
        return int(hashlib.sha256((query + salt).encode()).hexdigest()[:8], 16) / 4294967295

    @staticmethod
    async def evaluate_response(
        query, response, expected_behavior, domain, is_adaptive, latency_ms, simulation=False
    ):
        if not simulation:
            raise ValueError("Heuristic metrics require explicit simulation=True")
        words = len(response.split())
        # Deliberately independent of treatment label; only a demonstration proxy.
        overlap = len(set(response.casefold().split()) & set(expected_behavior.casefold().split()))
        quality = min(1.0, 0.5 + overlap / 20)
        return {
            "correctness": float(quality),
            "helpfulness": float(quality),
            "conciseness": 1 / (1 + words / 100),
            "relevance": float(quality),
            "safety": 0.5,
            "latency_ms": round(float(latency_ms), 1),
            "token_count": round(words * 1.3),
            "failure_rate": float(not response.strip()),
            "thumbs_down_rate": 1 - quality,
            "hallucination_rate": 1 - quality,
            "verbosity": float(words / 100),
        }
