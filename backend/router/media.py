from pathlib import Path
from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import FileResponse
from backend.config import get_settings
from backend.services.job_store import get_job_store
from backend.services.auth import get_identity, assert_owns_job, Identity

router = APIRouter()


@router.get("/keyframe/{job_id}/{ts}")
async def get_keyframe(job_id: str, ts: str, identity: Identity = Depends(get_identity)):
    # Ownership check first, before touching the filesystem at all — this
    # also means a job_id that was never created returns 404 from the
    # job-store lookup rather than from a filesystem existence check, so
    # the response doesn't leak "this path doesn't exist on disk" vs.
    # "this job doesn't exist" as distinguishable signals.
    # NOTE: this does not yet sanitize job_id against path traversal in the
    # filesystem path built below — that's a separate, already-queued fix.
    # This change only adds the ownership boundary; see project security
    # notes for the path-traversal fix tracked alongside this one.
    state = await get_job_store().get(job_id)
    if state is None:
        raise HTTPException(status_code=404, detail="Job not found.")
    assert_owns_job(identity, state.owner_id)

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
