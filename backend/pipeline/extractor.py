import asyncio
from dataclasses import dataclass
from pathlib import Path
import cv2


@dataclass
class Keyframe:
    timestamp_sec: float
    file_path: Path


async def extract_keyframes(video_path: Path, frames_dir: Path, threshold: float = 0.3) -> list[Keyframe]:
    frames_dir.mkdir(parents=True, exist_ok=True)
    loop = asyncio.get_event_loop()
    return await loop.run_in_executor(None, _do_extract, video_path, frames_dir, threshold)


def _do_extract(video_path: Path, frames_dir: Path, threshold: float) -> list[Keyframe]:
    cap = cv2.VideoCapture(str(video_path))
    if not cap.isOpened():
        raise RuntimeError(f"Cannot open video: {video_path}")
    fps = cap.get(cv2.CAP_PROP_FPS) or 25.0
    total_frames = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
    keyframes, prev_hist, frame_idx, saved_count = [], None, 0, 0
    sample_every = max(1, int(fps * 0.5))

    while True:
        ret, frame = cap.read()
        if not ret:
            break
        if frame_idx % sample_every != 0 and frame_idx != 0 and frame_idx != total_frames - 1:
            frame_idx += 1
            continue
        timestamp_sec = frame_idx / fps
        hsv = cv2.cvtColor(frame, cv2.COLOR_BGR2HSV)
        hist = cv2.calcHist([hsv], [0, 1], None, [50, 60], [0, 180, 0, 256])
        cv2.normalize(hist, hist)
        is_kf = prev_hist is None or cv2.compareHist(prev_hist, hist, cv2.HISTCMP_BHATTACHARYYA) > threshold
        if is_kf or (frame_idx == total_frames - 1 and saved_count == 0):
            resized = cv2.resize(frame, (640, 360), interpolation=cv2.INTER_AREA)
            ts_str = f"{timestamp_sec:.2f}".replace(".", "_")
            out_path = frames_dir / f"frame_{ts_str}.jpg"
            cv2.imwrite(str(out_path), resized, [cv2.IMWRITE_JPEG_QUALITY, 80])
            keyframes.append(Keyframe(timestamp_sec=timestamp_sec, file_path=out_path))
            prev_hist = hist
            saved_count += 1
        frame_idx += 1

    cap.release()
    return keyframes


def find_nearest_keyframe(timestamp_sec: float, keyframes: list[Keyframe]):
    if not keyframes:
        return None
    return min(keyframes, key=lambda kf: abs(kf.timestamp_sec - timestamp_sec)).file_path
