from fastapi import APIRouter, HTTPException
from backend.services.job_store import get_job_store
from backend.models import AskRequest, AskResponse, StructuredSummary, JobStatus
from backend.pipeline.indexer import query_chunks
from backend.services.llm_client import ask_question

router = APIRouter()


@router.get("/status/{job_id}", response_model=JobStatus)
async def get_status(job_id: str):
    state = await get_job_store().get(job_id)
    if state is None:
        raise HTTPException(status_code=404, detail="Job not found.")
    return state.to_status()


@router.get("/job/{job_id}/meta")
async def get_job_meta(job_id: str):
    state = await get_job_store().get(job_id)
    if state is None:
        raise HTTPException(status_code=404, detail="Job not found.")
    return {"title": state.video_title, "duration_sec": state.duration_sec, "youtube_url": state.youtube_url}


@router.get("/summary/{job_id}", response_model=StructuredSummary)
async def get_summary(job_id: str):
    state = await get_job_store().get(job_id)
    if state is None:
        raise HTTPException(status_code=404, detail="Job not found.")
    if state.stage != "ready":
        raise HTTPException(status_code=202, detail=f"Not ready. Stage: {state.stage}")
    if state.summary is None:
        raise HTTPException(status_code=500, detail="Summary not available.")
    return state.summary


@router.post("/ask/{job_id}", response_model=AskResponse)
async def ask(job_id: str, request: AskRequest):
    state = await get_job_store().get(job_id)
    if state is None:
        raise HTTPException(status_code=404, detail="Job not found.")
    if state.stage != "ready":
        raise HTTPException(status_code=400, detail="Not ready yet.")
    context_chunks = query_chunks(job_id, request.question, n_results=5)
    if not context_chunks:
        raise HTTPException(status_code=500, detail="No indexed content found.")
    return await ask_question(request.question, context_chunks)
