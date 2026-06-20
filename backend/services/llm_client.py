"""
LLM client — provider-agnostic interface for summarization and grounded Q&A.

Why this exists as an abstraction, not a single hardcoded client:
the original implementation called the Anthropic SDK directly, which meant
the entire project was unusable without an ANTHROPIC_API_KEY. Anthropic
doesn't offer a no-cost tier, so that's a real barrier for anyone (including
the project's own author) wanting to run this without paying for API access
first. This module defines a small provider interface so either backend
can be swapped via a single environment variable, with no other file in
the codebase needing to change.

Provider selection: LLM_PROVIDER env var, default "gemini" (free tier available).
Set LLM_PROVIDER=anthropic to use Claude instead, if you have a key.

Both providers are held to the same contract:
  - summarize_chunks() must produce the same `## Heading [MM:SS]` format
  - ask_question() must obey the same grounding system prompt
  - both must return the same Pydantic response models, regardless of provider

This means swapping providers changes which model answers questions — it does
not change the grounding constraints, citation format, or API surface.
"""

import re
from abc import ABC, abstractmethod
from typing import Optional

from backend.models import AskResponse, Citation, SummarySection, StructuredSummary, TranscriptChunk
from backend.config import get_settings


# ── Shared prompts (provider-independent) ───────────────────────────────────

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


# ── Shared parsing helpers (provider-independent) ────────────────────────────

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


def _build_citations(context_chunks: list[TranscriptChunk]) -> list[Citation]:
    return [Citation(
        chunk_id=c.chunk_id, start_ts=c.start_ts, end_ts=c.end_ts,
        text=c.text[:300], retrieval_score=getattr(c, "_score", 0.5),
        keyframe_path=c.keyframe_path,
    ) for c in context_chunks]


def _confidence_from_scores(context_chunks: list[TranscriptChunk]) -> str:
    scores = [getattr(c, "_score", 0.5) for c in context_chunks]
    mean_score = sum(scores) / len(scores) if scores else 0.0
    return "high" if mean_score > 0.75 else "medium" if mean_score > 0.55 else "low"


# ── Provider interface ────────────────────────────────────────────────────────

class LLMProvider(ABC):
    """
    Every provider implements raw text generation for two call shapes:
    one-shot summarization batches, and grounded Q&A. The shared helpers
    above (_parse_summary, _format_chunks_for_qa, etc.) handle everything
    that should NOT vary between providers — prompt construction, response
    parsing, and citation/confidence assembly all live outside this class.
    """

    @abstractmethod
    def generate(self, system: str, user_message: str, max_tokens: int, temperature: float) -> str:
        """Send a single system+user prompt, return the raw text response."""
        raise NotImplementedError

    @property
    @abstractmethod
    def name(self) -> str:
        """Short identifier for logging/health checks, e.g. 'gemini', 'anthropic'."""
        raise NotImplementedError


class GeminiProvider(LLMProvider):
    """
    Google Gemini — the default provider. Gemini's free tier (as opposed to a
    trial credit that expires) is why this is the default rather than Claude:
    it means a clone of this repo is runnable by anyone without a paid key.
    """

    def __init__(self, api_key: str, model: str = "gemini-2.0-flash"):
        import google.generativeai as genai
        genai.configure(api_key=api_key)
        self._genai = genai
        self._model_name = model

    @property
    def name(self) -> str:
        return "gemini"

    def generate(self, system: str, user_message: str, max_tokens: int, temperature: float) -> str:
        model = self._genai.GenerativeModel(model_name=self._model_name, system_instruction=system)
        resp = model.generate_content(
            user_message,
            generation_config=self._genai.types.GenerationConfig(
                max_output_tokens=max_tokens,
                temperature=temperature,
            ),
        )
        return resp.text


class AnthropicProvider(LLMProvider):
    """
    Anthropic Claude — optional, used when LLM_PROVIDER=anthropic and a real
    ANTHROPIC_API_KEY is set. This is a direct port of the original
    implementation; behavior is unchanged from before this refactor.
    """

    def __init__(self, api_key: str, model: str = "claude-sonnet-4-20250514"):
        import anthropic
        self._client = anthropic.Anthropic(api_key=api_key)
        self._model_name = model

    @property
    def name(self) -> str:
        return "anthropic"

    def generate(self, system: str, user_message: str, max_tokens: int, temperature: float) -> str:
        resp = self._client.messages.create(
            model=self._model_name,
            max_tokens=max_tokens,
            temperature=temperature,
            system=system,
            messages=[{"role": "user", "content": user_message}],
        )
        return resp.content[0].text


# ── Provider factory (singleton) ──────────────────────────────────────────────

_provider: Optional[LLMProvider] = None


def get_provider() -> LLMProvider:
    """
    Selects and caches the active LLM provider based on the LLM_PROVIDER
    env var. Defaults to "gemini" — see module docstring for why.
    """
    global _provider
    if _provider is not None:
        return _provider

    settings = get_settings()
    choice = settings.llm_provider.strip().lower()

    if choice == "anthropic":
        if not settings.anthropic_api_key:
            raise RuntimeError(
                "LLM_PROVIDER=anthropic but ANTHROPIC_API_KEY is not set. "
                "Either set the key, or remove LLM_PROVIDER to fall back to Gemini."
            )
        _provider = AnthropicProvider(settings.anthropic_api_key)
    elif choice == "gemini":
        if not settings.gemini_api_key:
            raise RuntimeError(
                "LLM_PROVIDER=gemini (the default) but GEMINI_API_KEY is not set. "
                "Get a free key at https://aistudio.google.com/apikey, or set "
                "LLM_PROVIDER=anthropic and ANTHROPIC_API_KEY if you have a Claude key instead."
            )
        _provider = GeminiProvider(settings.gemini_api_key)
    else:
        raise RuntimeError(f"Unknown LLM_PROVIDER: '{choice}'. Expected 'gemini' or 'anthropic'.")

    return _provider


# ── Public API (unchanged signatures — callers don't need to change) ─────────

async def summarize_chunks(chunks: list[str], title: str, duration_sec: float, batch_size: int = 12) -> StructuredSummary:
    provider = get_provider()
    if len(chunks) > batch_size:
        batches = [chunks[i:i + batch_size] for i in range(0, len(chunks), batch_size)]
        accumulated = []
        for i, batch in enumerate(batches):
            user_msg = f"Transcript segment {i+1}/{len(batches)}:\n\n" + "\n\n".join(batch)
            if accumulated:
                user_msg = f"Previous summary so far:\n{chr(10).join(accumulated)}\n\nContinue summarizing:\n\n" + "\n\n".join(batch)
            text = provider.generate(SUMMARIZE_SYSTEM, user_msg, max_tokens=1500, temperature=0.4)
            accumulated.append(text)
        raw = "\n\n".join(accumulated)
    else:
        raw = provider.generate(
            SUMMARIZE_SYSTEM,
            "Transcript:\n\n" + "\n\n".join(chunks),
            max_tokens=1500, temperature=0.4,
        )
    return _parse_summary(raw, title, duration_sec)


async def ask_question(question: str, context_chunks: list[TranscriptChunk]) -> AskResponse:
    provider = get_provider()
    context_text = _format_chunks_for_qa(context_chunks)
    confidence = _confidence_from_scores(context_chunks)

    answer = provider.generate(
        QA_SYSTEM,
        f"Question: {question}\n\nContext:\n{context_text}",
        max_tokens=800, temperature=0.2,
    )
    citations = _build_citations(context_chunks)
    return AskResponse(answer=answer, citations=citations, confidence=confidence)
