from pydantic import BaseModel, ConfigDict, Field, field_validator
import json
from typing import Literal
from typing import Optional, Dict, Any
from uuid import UUID


class RuntimeGenerateRequest(BaseModel):
    namespace: str = Field(min_length=1, max_length=255)
    query: str = Field(min_length=1, max_length=16000)
    session_id: Optional[str] = Field(default=None, max_length=255)
    context_variables: Optional[Dict[str, Any]] = None

    @field_validator("context_variables")
    @classmethod
    def bounded_context(cls, value):
        if len(json.dumps(value, ensure_ascii=False).encode()) > 16000:
            raise ValueError("Runtime context exceeds the 16 KB budget")
        return value


class RuntimeGenerateResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    interaction_id: UUID
    response_text: str
    latency_ms: int


class FeedbackSubmitRequest(BaseModel):
    interaction_id: UUID
    signal_type: Literal[
        "thumbs_up", "thumbs_down", "incorrect", "too_long", "too_short", "hallucination"
    ]


class FeedbackSubmitResponse(BaseModel):
    status: str
    signal_id: UUID
