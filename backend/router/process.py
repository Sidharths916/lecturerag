import uuid
from pathlib import Path
from fastapi import APIRouter, BackgroundTasks, Depends, UploadFile, File, Form, HTTPException
from fastapi.responses import JSONResponse
from backend.config import get_settings
from backend.services.job_store import get_job_store
from backend.services.auth import get_identity, Identity
from backend.worker import run_pipeline

router = APIRouter()


@router.post("/process")
async def process_video(
    background_tasks: BackgroundTasks,
    url: str | None = Form(default=None),
    file: UploadFile | None = File(default=None),
    whisper_model: str = Form(default="base"),
    identity: Identity = Depends(get_identity),
):
    if not url and not file:
        raise HTTPException(status_code=422, detail="Provide either a URL or a file.")
    settings = get_settings()
    job_id = str(uuid.uuid4())
    store = get_job_store()
    await store.create(job_id, owner_id=identity.id, youtube_url=url)

    if file:
        job_dir = Path(settings.tmp_dir) / job_id
        job_dir.mkdir(parents=True, exist_ok=True)
        file_path = job_dir / f"upload_{file.filename}"
        file_path.write_bytes(await file.read())
        await store.update(job_id, video_title=Path(file.filename).stem)
        background_tasks.add_task(run_pipeline, job_id=job_id, store=store,
                                   url=None, file_path=file_path, whisper_model=whisper_model)
    else:
        background_tasks.add_task(run_pipeline, job_id=job_id, store=store,
                                   url=url, file_path=None, whisper_model=whisper_model)

    return JSONResponse({"job_id": job_id, "status": "queued"})
