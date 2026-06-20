import asyncio
from pathlib import Path
from typing import Optional

_whisper_model = None
_model_name: Optional[str] = None


def load_whisper(model_name: str = "base"):
    global _whisper_model, _model_name
    if _whisper_model is None or _model_name != model_name:
        import whisper
        _whisper_model = whisper.load_model(model_name)
        _model_name = model_name
    return _whisper_model


async def transcribe(audio_path: Path, model_name: str = "base") -> list[dict]:
    loop = asyncio.get_event_loop()
    return await loop.run_in_executor(None, _do_transcribe, audio_path, model_name)


def _do_transcribe(audio_path: Path, model_name: str) -> list[dict]:
    model = load_whisper(model_name)
    result = model.transcribe(str(audio_path), word_timestamps=True, verbose=False, fp16=False)
    return [{"start": s["start"], "end": s["end"], "text": s["text"].strip()}
            for s in result["segments"]]
