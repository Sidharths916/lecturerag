# Transcription Pipeline

Implementation: [`backend/pipeline/transcriber.py`](../backend/pipeline/transcriber.py), [`backend/pipeline/downloader.py`](../backend/pipeline/downloader.py)

## Why `faster-whisper`, not `openai-whisper`

The original implementation used OpenAI's reference `openai-whisper` package. It was replaced for a concrete compatibility reason, not a vague performance claim:

`openai-whisper` depends on `pkg_resources`, which is part of `setuptools` and was removed from default Python 3.14 installs. Builds failed outright on a current Python toolchain. `faster-whisper` (a CTranslate2 re-implementation of the same Whisper architecture) has no such dependency, runs on Python 3.11–3.14, and — as a secondary benefit — is roughly 4x faster on CPU due to int8 quantization.

```python
# backend/pipeline/transcriber.py
_whisper_model = WhisperModel(model_name, device="cpu", compute_type="int8")
```

This is the kind of dependency decision that's easy to get wrong silently (pin a version and move on); documenting *why* makes it a deliberate architectural choice rather than an unexplained library swap.

## Pipeline steps

### 1. Audio extraction

Before transcription, the source video's audio track is isolated and normalized:

```python
# backend/pipeline/downloader.py
cmd = ["ffmpeg", "-y", "-i", str(video_path), "-vn",
       "-acodec", "pcm_s16le", "-ar", "16000", "-ac", "1", str(audio_path)]
```

16kHz mono PCM — the sample rate Whisper's encoder was trained on. Resampling here (rather than letting Whisper handle arbitrary input) keeps the transcription step deterministic and avoids silent quality loss from format mismatches.

### 2. Transcription with word-level timestamps

```python
segments, _info = model.transcribe(
    str(audio_path),
    word_timestamps=True,
    vad_filter=True,
    vad_parameters=dict(min_silence_duration_ms=500),
)
```

Two choices worth calling out:

- **`word_timestamps=True`** — needed because the chunker downstream groups segments into 30-second windows; without segment-level timing, none of the citation/timestamp functionality in the rest of the app would work.
- **`vad_filter=True`** — voice-activity detection skips silent stretches (intros, pauses, dead air) before they reach the decoder. This reduces hallucinated transcript text in silence — a known Whisper failure mode — and cuts processing time on lectures with significant silent gaps.

### 3. Model size tradeoff

Three Whisper model sizes are exposed end-to-end (frontend dropdown → API parameter → `WhisperModel(model_name, ...)`):

| Model | Relative speed | Use case |
|---|---|---|
| `tiny` | fastest | quick iteration, draft transcripts |
| `base` | balanced (default) | general use |
| `small` | slowest of the three | higher-accuracy transcription, technical vocabulary |

This is a real tradeoff exposed to the user rather than hidden behind a single hardcoded choice — appropriate here because lecture content varies enormously in audio quality and vocabulary density (a clean studio recording of a humanities lecture vs. a noisy classroom recording of dense technical material need different settings).

## Output contract

`transcribe()` returns a flat list of segment dicts, not a Whisper-native object — this is a deliberate boundary so the rest of the pipeline (`chunker.py`) doesn't depend on `faster-whisper`'s internal types:

```python
[{"start": 12.4, "end": 18.9, "text": "Today we'll cover gradient descent."}, ...]
```

## Known limitations

- **CPU-only by design** (`device="cpu"`) — no GPU acceleration path is implemented. For long lectures (>1hr) on `small`, this is the dominant cost in the pipeline's total runtime.
- **No language detection override** — Whisper auto-detects language; there's no API parameter to force a specific language for non-English or code-switched lectures.
- **No retry-with-larger-model fallback** — if `tiny`/`base` produces a low-confidence transcript, there's no automatic escalation to `small`.
