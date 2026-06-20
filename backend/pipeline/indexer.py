from pathlib import Path
from typing import Optional
import chromadb
from chromadb.config import Settings as ChromaSettings
from sentence_transformers import SentenceTransformer
from backend.models import TranscriptChunk
from backend.config import get_settings

_embedder: Optional[SentenceTransformer] = None
_chroma_client = None


def get_embedder() -> SentenceTransformer:
    global _embedder
    if _embedder is None:
        _embedder = SentenceTransformer("all-MiniLM-L6-v2")
    return _embedder


def get_chroma_client():
    global _chroma_client
    if _chroma_client is None:
        settings = get_settings()
        Path(settings.chroma_db_path).mkdir(parents=True, exist_ok=True)
        _chroma_client = chromadb.PersistentClient(
            path=settings.chroma_db_path,
            settings=ChromaSettings(anonymized_telemetry=False),
        )
    return _chroma_client


def index_chunks(job_id: str, chunks: list[TranscriptChunk]) -> None:
    embedder, client = get_embedder(), get_chroma_client()
    try:
        client.delete_collection(job_id)
    except Exception:
        pass
    collection = client.create_collection(name=job_id, metadata={"hnsw:space": "cosine"})
    texts = [c.text for c in chunks]
    embeddings = embedder.encode(texts, show_progress_bar=False).tolist()
    collection.add(
        ids=[c.chunk_id for c in chunks], documents=texts, embeddings=embeddings,
        metadatas=[{"start_ts": c.start_ts, "end_ts": c.end_ts,
                    "keyframe_path": c.keyframe_path or "", "chunk_index": i}
                   for i, c in enumerate(chunks)],
    )


def query_chunks(job_id: str, question: str, n_results: int = 5) -> list[TranscriptChunk]:
    embedder, client = get_embedder(), get_chroma_client()
    try:
        collection = client.get_collection(job_id)
    except Exception:
        return []
    query_embedding = embedder.encode([question], show_progress_bar=False).tolist()
    results = collection.query(
        query_embeddings=query_embedding,
        n_results=min(n_results, collection.count()),
        include=["documents", "metadatas", "distances"],
    )
    chunks = []
    for i, (doc, meta, dist) in enumerate(zip(
        results["documents"][0], results["metadatas"][0], results["distances"][0]
    )):
        chunk = TranscriptChunk(
            chunk_id=results["ids"][0][i], text=doc,
            start_ts=meta["start_ts"], end_ts=meta["end_ts"],
            keyframe_path=meta.get("keyframe_path") or None,
        )
        chunk._score = max(0.0, 1.0 - dist)
        chunks.append(chunk)
    return chunks


def delete_collection(job_id: str) -> None:
    try:
        get_chroma_client().delete_collection(job_id)
    except Exception:
        pass
