from pydantic import BaseModel
from typing import Literal, Optional
from datetime import datetime


class ProcessRequest(BaseModel):
    url: Optional[str] = None
    whisper_model: Literal["tiny", "base", "small"] = "base"


class JobStatus(BaseModel):
    job_id: str
    stage: Literal[
        "queued", "downloading", "transcribing",
        "extracting", "indexing", "summarizing", "ready", "error"
    ]
    progress: float = 0.0
    message: str = ""
    created_at: datetime


class Citation(BaseModel):
    chunk_id: str
    start_ts: float
    end_ts: float
    text: str
    retrieval_score: float
    keyframe_path: Optional[str] = None


class AskResponse(BaseModel):
    answer: str
    citations: list[Citation]
    confidence: Literal["high", "medium", "low"]


class AskRequest(BaseModel):
    question: str


class TranscriptChunk(BaseModel):
    chunk_id: str
    text: str
    start_ts: float
    end_ts: float
    keyframe_path: Optional[str] = None


class SummarySection(BaseModel):
    heading: str
    content: str
    timestamp_sec: float


class StructuredSummary(BaseModel):
    title: str
    duration_sec: float
    sections: list[SummarySection]
    raw: str
