from pydantic_settings import BaseSettings, SettingsConfigDict
from functools import lru_cache


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    # LLM provider — see backend/services/llm_client.py for selection logic.
    # Default is "gemini" because Google offers a genuine free tier; Anthropic
    # does not, so requiring ANTHROPIC_API_KEY would make this project
    # unusable without a paid key. Set LLM_PROVIDER=anthropic to use Claude.
    llm_provider: str = "gemini"
    gemini_api_key: str = ""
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
