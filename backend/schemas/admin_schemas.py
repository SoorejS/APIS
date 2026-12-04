from pydantic import BaseModel, ConfigDict, Field, field_validator
from typing import Optional
from uuid import UUID
import math


# ── Namespace ──────────────────────────────────────────────────────────────


class NamespaceCreate(BaseModel):
    name: str = Field(min_length=1, max_length=255, pattern=r"^[a-zA-Z0-9_-]+$")
    description: Optional[str] = Field(default=None, max_length=4000)
    constraints: Optional[dict] = None
    iteration_policy: Optional[dict] = None

    @field_validator("constraints")
    @classmethod
    def bounded_constraints(cls, value):
        if value is not None:
            if set(value) - {"must_preserve", "cannot_modify"}:
                raise ValueError("Unknown constraint groups")
            for group in value.values():
                if (
                    not isinstance(group, list)
                    or len(group) > 100
                    or any(
                        not isinstance(item, str) or not item.strip() or len(item) > 2000
                        for item in group
                    )
                ):
                    raise ValueError("Constraints must be bounded lists of nonempty strings")
            if sum(len(item) for group in value.values() for item in group) > 12000:
                raise ValueError("Constraints exceed the system budget")
        return value

    @field_validator("iteration_policy")
    @classmethod
    def policy_controls(cls, value):
        if value:
            if set(value) - {
                "provider",
                "fallback_provider",
                "min_signals",
                "min_negative_rate",
                "cooldown_hours",
                "autonomous_enabled",
            }:
                raise ValueError("Unsupported policy setting")
            for key in ["min_signals", "min_negative_rate", "cooldown_hours"]:
                if key in value and (
                    isinstance(value[key], bool)
                    or not isinstance(value[key], (int, float))
                    or not math.isfinite(value[key])
                ):
                    raise ValueError("Policy thresholds must be numeric")
            if "autonomous_enabled" in value and not isinstance(value["autonomous_enabled"], bool):
                raise ValueError("Autonomous control must be boolean")
            for key in ("provider", "fallback_provider"):
                if key in value and value[key] not in {"gemini", "openai", "claude", "ollama"}:
                    raise ValueError("Unknown provider")
            if (
                not 0 <= value.get("min_negative_rate", 0.35) <= 1
                or value.get("min_signals", 50) < 1
                or value.get("cooldown_hours", 24) < 0
            ):
                raise ValueError("Invalid iteration policy thresholds")
        return value


class NamespaceOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    name: str
    description: Optional[str]
    constraints: Optional[dict]
    iteration_policy: Optional[dict]


# ── Prompt Versions ────────────────────────────────────────────────────────


class PromptVersionCreate(BaseModel):
    version_string: str = Field(min_length=1, max_length=50)
    content: str = Field(min_length=1, max_length=16000)
    change_rationale: Optional[str] = None


class PromptVersionOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    version_string: str
    content: str
    status: str
    change_rationale: Optional[str]
    diff_summary: Optional[dict]


# ── Quality Pattern ──────────────────────────────────────────────────────────


class QualityPatternOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    namespace_id: UUID
    prompt_version_id: UUID
    pattern_type: str
    query_category: str
    signal_type: Optional[str]
    negative_rate: float
    signal_count: int
    confidence: float
    status: str


# ── Iteration Job ────────────────────────────────────────────────────────────


class IterationJobOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    namespace_id: UUID
    prompt_version_id: UUID
    candidate_version_id: Optional[UUID]
    status: str
    error_message: Optional[str]
