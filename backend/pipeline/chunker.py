import uuid
from backend.models import TranscriptChunk
from backend.pipeline.extractor import Keyframe, find_nearest_keyframe


def chunk_transcript(segments: list[dict], keyframes: list[Keyframe],
                     window_sec: int = 30, overlap_sec: int = 5) -> list[TranscriptChunk]:
    if not segments:
        return []
    chunks, current_texts = [], []
    current_start = segments[0]["start"]
    window_end = current_start + window_sec

    for seg in segments:
        seg_start, seg_end, seg_text = seg["start"], seg["end"], seg["text"].strip()
        if not seg_text:
            continue
        if seg_start >= window_end and current_texts:
            chunk_text = " ".join(current_texts).strip()
            kf_path = find_nearest_keyframe((current_start + seg_start) / 2, keyframes)
            chunks.append(TranscriptChunk(
                chunk_id=str(uuid.uuid4()), text=chunk_text,
                start_ts=current_start, end_ts=seg_start,
                keyframe_path=str(kf_path) if kf_path else None,
            ))
            overlap_start = max(current_start, seg_start - overlap_sec)
            current_texts, current_start = [], overlap_start
            window_end = overlap_start + window_sec
            if seg_start >= overlap_start:
                current_texts.append(seg_text)
        else:
            current_texts.append(seg_text)

    if current_texts:
        last_end = segments[-1]["end"]
        kf_path = find_nearest_keyframe((current_start + last_end) / 2, keyframes)
        chunks.append(TranscriptChunk(
            chunk_id=str(uuid.uuid4()), text=" ".join(current_texts).strip(),
            start_ts=current_start, end_ts=last_end,
            keyframe_path=str(kf_path) if kf_path else None,
        ))
    return chunks
