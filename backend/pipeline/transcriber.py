"""
Transcriber — uses faster-whisper (CTranslate2 backend).
Works on Python 3.11–3.14. No pkg_resources dependency.

Model sizes: tiny, base, small, medium, large-v2
"""
import asyncio
from pathlib import Path
from typing import Optional

_whisper_model = None
_model_name: Optional[str] = None


def load_whisper(model_name: str = "base"):
    global _whisper_model, _model_name
    if _whisper_model is None or _model_name != model_name:
        from faster_whisper import WhisperModel
        # device="cpu", compute_type="int8" works on any machine without GPU
        _whisper_model = WhisperModel(model_name, device="cpu", compute_type="int8")
        _model_name = model_name
    return _whisper_model


async def transcribe(audio_path: Path, model_name: str = "base") -> list[dict]:
    loop = asyncio.get_event_loop()
    return await loop.run_in_executor(None, _do_transcribe, audio_path, model_name)


def _do_transcribe(audio_path: Path, model_name: str) -> list[dict]:
    model = load_whisper(model_name)
    segments, _info = model.transcribe(
        str(audio_path),
        word_timestamps=True,
        vad_filter=True,        # skip silent regions
        vad_parameters=dict(min_silence_duration_ms=500),
    )
    result = []
    for seg in segments:
        result.append({
            "start": seg.start,
            "end":   seg.end,
            "text":  seg.text.strip(),
        })
    return result
