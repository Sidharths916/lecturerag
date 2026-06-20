from pathlib import Path
from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse
from backend.config import get_settings

router = APIRouter()


@router.get("/keyframe/{job_id}/{ts}")
async def get_keyframe(job_id: str, ts: str):
    settings = get_settings()
    frames_dir = Path(settings.tmp_dir) / job_id / "frames"
    if not frames_dir.exists():
        raise HTTPException(status_code=404, detail="Keyframes not found.")
    try:
        target_ts = float(ts)
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid timestamp.")
    frames = list(frames_dir.glob("frame_*.jpg"))
    if not frames:
        raise HTTPException(status_code=404, detail="No keyframes available.")

    def frame_ts(path: Path) -> float:
        stem = path.stem.replace("frame_", "")
        parts = stem.rsplit("_", 1)
        try:
            return float(f"{parts[0]}.{parts[1]}")
        except Exception:
            return 0.0

    nearest = min(frames, key=lambda f: abs(frame_ts(f) - target_ts))
    return FileResponse(str(nearest), media_type="image/jpeg")
