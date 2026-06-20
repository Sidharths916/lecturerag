import asyncio
import json
from pathlib import Path
import yt_dlp


async def download_video(url: str, job_dir: Path, max_duration_sec: int = 7200) -> Path:
    video_path = job_dir / "video.mp4"
    ydl_opts = {
        "format": "bestvideo[ext=mp4]+bestaudio[ext=m4a]/best[ext=mp4]/best",
        "outtmpl": str(video_path),
        "quiet": True, "no_warnings": True,
        "match_filter": yt_dlp.utils.match_filter_func(f"duration <= {max_duration_sec}"),
    }
    loop = asyncio.get_event_loop()
    await loop.run_in_executor(None, _do_download, url, ydl_opts)
    if not video_path.exists():
        candidates = list(job_dir.glob("video.*"))
        if candidates:
            return candidates[0]
        raise FileNotFoundError(f"Download failed — no video file found in {job_dir}")
    return video_path


def _do_download(url: str, opts: dict):
    with yt_dlp.YoutubeDL(opts) as ydl:
        ydl.download([url])


async def get_video_metadata(url: str) -> dict:
    ydl_opts = {"quiet": True, "no_warnings": True, "skip_download": True}
    loop = asyncio.get_event_loop()
    return await loop.run_in_executor(None, _do_extract_info, url, ydl_opts)


def _do_extract_info(url: str, opts: dict) -> dict:
    with yt_dlp.YoutubeDL(opts) as ydl:
        info = ydl.extract_info(url, download=False)
        return {
            "title": info.get("title", "Untitled Lecture"),
            "duration": info.get("duration", 0),
            "uploader": info.get("uploader", ""),
        }


async def extract_audio(video_path: Path, job_dir: Path) -> Path:
    audio_path = job_dir / "audio.wav"
    cmd = ["ffmpeg", "-y", "-i", str(video_path), "-vn",
           "-acodec", "pcm_s16le", "-ar", "16000", "-ac", "1", str(audio_path)]
    proc = await asyncio.create_subprocess_exec(
        *cmd, stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.PIPE)
    _, stderr = await proc.communicate()
    if proc.returncode != 0:
        raise RuntimeError(f"FFmpeg failed: {stderr.decode()}")
    return audio_path


async def get_video_duration(video_path: Path) -> float:
    cmd = ["ffprobe", "-v", "quiet", "-print_format", "json", "-show_format", str(video_path)]
    proc = await asyncio.create_subprocess_exec(
        *cmd, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL)
    stdout, _ = await proc.communicate()
    try:
        return float(json.loads(stdout)["format"]["duration"])
    except Exception:
        return 0.0
