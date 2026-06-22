import asyncio
from datetime import datetime, timedelta
from typing import Optional
from dataclasses import dataclass, field

from backend.models import JobStatus, StructuredSummary


@dataclass
class JobState:
    job_id: str
    owner_id: str  # Identity.id of the caller who created this job — see auth.py
    stage: str = "queued"
    progress: float = 0.0
    message: str = "Waiting in queue"
    created_at: datetime = field(default_factory=datetime.utcnow)
    summary: Optional[StructuredSummary] = None
    youtube_url: Optional[str] = None
    video_title: str = "Untitled Lecture"
    duration_sec: float = 0.0
    error: Optional[str] = None

    def to_status(self) -> JobStatus:
        return JobStatus(
            job_id=self.job_id,
            stage=self.stage,
            progress=self.progress,
            message=self.message,
            created_at=self.created_at,
        )


class JobStore:
    def __init__(self, ttl_hours: int = 2):
        self._store: dict[str, JobState] = {}
        self._lock = asyncio.Lock()
        self._ttl = timedelta(hours=ttl_hours)

    async def create(self, job_id: str, owner_id: str, youtube_url: Optional[str] = None) -> JobState:
        async with self._lock:
            self._purge_expired()
            state = JobState(job_id=job_id, owner_id=owner_id, youtube_url=youtube_url)
            self._store[job_id] = state
            return state

    async def get(self, job_id: str) -> Optional[JobState]:
        async with self._lock:
            return self._store.get(job_id)

    async def update(self, job_id: str, **kwargs) -> Optional[JobState]:
        async with self._lock:
            state = self._store.get(job_id)
            if state is None:
                return None
            for k, v in kwargs.items():
                setattr(state, k, v)
            return state

    def _purge_expired(self):
        cutoff = datetime.utcnow() - self._ttl
        expired = [jid for jid, s in self._store.items() if s.created_at < cutoff]
        for jid in expired:
            del self._store[jid]


_store: Optional[JobStore] = None


def get_job_store() -> JobStore:
    global _store
    if _store is None:
        _store = JobStore()
    return _store
