from pydantic_settings import BaseSettings, SettingsConfigDict
from functools import lru_cache


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    anthropic_api_key: str = ""
    whisper_model: str = "base"
    max_video_duration_sec: int = 7200
    keyframe_threshold: float = 0.3
    chunk_window_sec: int = 30
    chunk_overlap_sec: int = 5
    job_ttl_hours: int = 2
    port: int = 8000
    chroma_db_path: str = "/tmp/lecturerag_chroma"
    tmp_dir: str = "/tmp/lecturerag_jobs"


@lru_cache
def get_settings() -> Settings:
    return Settings()
