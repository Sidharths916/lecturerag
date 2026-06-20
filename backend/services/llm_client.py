import re
from typing import Optional
import anthropic

from backend.models import AskResponse, Citation, SummarySection, StructuredSummary, TranscriptChunk
from backend.config import get_settings

_client: Optional[anthropic.Anthropic] = None


def get_client() -> anthropic.Anthropic:
    global _client
    if _client is None:
        settings = get_settings()
        _client = anthropic.Anthropic(api_key=settings.anthropic_api_key)
    return _client


SUMMARIZE_SYSTEM = """You are a precise lecture summarizer. Given transcript segments, produce a structured summary.

Format your response as a series of sections, each starting with:
## [Section Title] [MM:SS]

Where [MM:SS] is the timestamp where that topic begins. Follow each heading with 2-4 sentences of clear, concise prose.

Rules:
- Only use content present in the transcript. Do not fabricate.
- Use ## headings for major topics only (3-6 sections total per batch).
- Every heading must include a [MM:SS] timestamp.
- Write in third person ("The lecturer explains..." not "I will explain...")
"""

QA_SYSTEM = """You are a precise question-answering assistant for lecture content.

Rules:
- Answer ONLY using the provided context chunks.
- Every factual claim must cite a timestamp in [MM:SS] format.
- Be concise. 2-5 sentences is usually enough.
- If the context does not contain enough information, respond with exactly:
  "The lecture does not appear to cover this topic in the retrieved segments."
- Do not speculate, invent, or reason beyond the provided context.
"""


def _ts_to_seconds(ts: str) -> float:
    parts = ts.strip().split(":")
    try:
        if len(parts) == 2:
            return int(parts[0]) * 60 + float(parts[1])
        elif len(parts) == 3:
            return int(parts[0]) * 3600 + int(parts[1]) * 60 + float(parts[2])
    except Exception:
        pass
    return 0.0


def _parse_summary(raw: str, title: str, duration_sec: float) -> StructuredSummary:
    sections = []
    parts = re.split(r'\n(?=## )', raw.strip())
    for part in parts:
        part = part.strip()
        if not part.startswith("##"):
            continue
        first_line, _, rest = part.partition("\n")
        heading_match = re.match(r'##\s+(.+?)\s+\[(\d+:\d+(?::\d+)?)\]', first_line)
        if heading_match:
            heading = heading_match.group(1).strip()
            ts_sec = _ts_to_seconds(heading_match.group(2))
        else:
            heading = first_line.lstrip("# ").strip()
            ts_sec = 0.0
        sections.append(SummarySection(heading=heading, content=rest.strip(), timestamp_sec=ts_sec))
    return StructuredSummary(title=title, duration_sec=duration_sec, sections=sections, raw=raw)


def _format_chunks_for_qa(chunks: list[TranscriptChunk]) -> str:
    lines = []
    for c in chunks:
        mm = int(c.start_ts // 60)
        ss = int(c.start_ts % 60)
        lines.append(f"[{mm:02d}:{ss:02d}] {c.text}")
    return "\n\n".join(lines)


async def summarize_chunks(chunks: list[str], title: str, duration_sec: float, batch_size: int = 12) -> StructuredSummary:
    client = get_client()
    if len(chunks) > batch_size:
        batches = [chunks[i:i+batch_size] for i in range(0, len(chunks), batch_size)]
        accumulated = []
        for i, batch in enumerate(batches):
            user_msg = f"Transcript segment {i+1}/{len(batches)}:\n\n" + "\n\n".join(batch)
            if accumulated:
                user_msg = f"Previous summary so far:\n{chr(10).join(accumulated)}\n\nContinue summarizing:\n\n" + "\n\n".join(batch)
            resp = client.messages.create(
                model="claude-sonnet-4-20250514", max_tokens=1500, temperature=0.4,
                system=SUMMARIZE_SYSTEM, messages=[{"role": "user", "content": user_msg}]
            )
            accumulated.append(resp.content[0].text)
        raw = "\n\n".join(accumulated)
    else:
        resp = client.messages.create(
            model="claude-sonnet-4-20250514", max_tokens=1500, temperature=0.4,
            system=SUMMARIZE_SYSTEM,
            messages=[{"role": "user", "content": "Transcript:\n\n" + "\n\n".join(chunks)}]
        )
        raw = resp.content[0].text
    return _parse_summary(raw, title, duration_sec)


async def ask_question(question: str, context_chunks: list[TranscriptChunk]) -> AskResponse:
    client = get_client()
    context_text = _format_chunks_for_qa(context_chunks)
    scores = [getattr(c, "_score", 0.5) for c in context_chunks]
    mean_score = sum(scores) / len(scores) if scores else 0.0
    confidence = "high" if mean_score > 0.75 else "medium" if mean_score > 0.55 else "low"

    resp = client.messages.create(
        model="claude-sonnet-4-20250514", max_tokens=800, temperature=0.2,
        system=QA_SYSTEM,
        messages=[{"role": "user", "content": f"Question: {question}\n\nContext:\n{context_text}"}]
    )
    answer = resp.content[0].text
    citations = [Citation(
        chunk_id=c.chunk_id, start_ts=c.start_ts, end_ts=c.end_ts,
        text=c.text[:300], retrieval_score=getattr(c, "_score", 0.5),
        keyframe_path=c.keyframe_path,
    ) for c in context_chunks]
    return AskResponse(answer=answer, citations=citations, confidence=confidence)
