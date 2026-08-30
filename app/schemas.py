from pydantic import BaseModel, Field
from typing import List, Optional
from datetime import datetime


class PredictRequest(BaseModel):
    text: str = Field(..., min_length=1, max_length=4000,
                      description="Text prompt to send to the LLM")
    max_tokens: Optional[int] = Field(default=256, ge=1, le=2048,
                                      description="Max tokens in the response")


class PredictResponse(BaseModel):
    prediction: str
    latency_ms: float
    model: str


class IncidentContext(BaseModel):
    metrics: dict
    logs: List[str]
    deployment_info: dict
    service_status: dict


class IncidentAnalysis(BaseModel):
    id: str
    timestamp: str
    severity: str           # low | medium | high | critical
    summary: str
    probable_cause: str
    evidence: List[str]
    recommendations: List[str]
