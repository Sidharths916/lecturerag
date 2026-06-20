import asyncio
import shutil
from pathlib import Path
from backend.config import get_settings
from backend.services.job_store import JobStore
from backend.pipeline.downloader import download_video, extract_audio, get_video_metadata, get_video_duration
from backend.pipeline.transcriber import transcribe
from backend.pipeline.extractor import extract_keyframes
from backend.pipeline.chunker import chunk_transcript
from backend.pipeline.indexer import index_chunks
from backend.services.llm_client import summarize_chunks


async def run_pipeline(job_id: str, store: JobStore, url=None, file_path=None, whisper_model="base"):
    settings = get_settings()
    job_dir = Path(settings.tmp_dir) / job_id
    job_dir.mkdir(parents=True, exist_ok=True)
    frames_dir = job_dir / "frames"

    async def update(stage, progress, message):
        await store.update(job_id, stage=stage, progress=progress, message=message)

    try:
        await update("downloading", 0.05, "Fetching video...")
        if url:
            try:
                meta = await get_video_metadata(url)
                await store.update(job_id, video_title=meta["title"], duration_sec=meta["duration"])
            except Exception:
                pass
            video_path = await download_video(url, job_dir, settings.max_video_duration_sec)
        else:
            video_path = file_path

        await update("downloading", 0.15, "Extracting audio...")
        audio_path = await extract_audio(video_path, job_dir)
        duration_sec = await get_video_duration(video_path)
        if duration_sec:
            await store.update(job_id, duration_sec=duration_sec)

        await update("transcribing", 0.20, f"Transcribing with Whisper ({whisper_model})...")
        segments = await transcribe(audio_path, whisper_model)
        if not segments:
            raise ValueError("Transcription returned no segments.")

        await update("extracting", 0.50, "Extracting keyframes...")
        keyframes = await extract_keyframes(video_path, frames_dir, threshold=settings.keyframe_threshold)

        await update("indexing", 0.62, "Building vector index...")
        chunks = chunk_transcript(segments, keyframes, settings.chunk_window_sec, settings.chunk_overlap_sec)
        if not chunks:
            raise ValueError("No transcript chunks produced.")
        loop = asyncio.get_event_loop()
        await loop.run_in_executor(None, index_chunks, job_id, chunks)

        await update("summarizing", 0.80, "Generating structured summary...")
        job_state = await store.get(job_id)
        summary = await summarize_chunks(
            [c.text for c in chunks],
            job_state.video_title if job_state else "Untitled Lecture",
            job_state.duration_sec if job_state else duration_sec,
        )
        await store.update(job_id, summary=summary)
        await update("ready", 1.0, "Processing complete.")

    except Exception as e:
        await store.update(job_id, stage="error", message=str(e), progress=0.0)
        shutil.rmtree(job_dir, ignore_errors=True)
        raise
