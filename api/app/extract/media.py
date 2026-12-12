"""Video/audio -> timed passages: ffmpeg extracts small mono audio pieces, Whisper transcribes.

Each passage is 1-3 Whisper segments (about 15-30 s) and keeps its start and end in
seconds, so a result can start the player at the exact moment.
"""

import json
import subprocess
from collections.abc import Callable
from pathlib import Path

from app.extract import MAX_WORDS, Chunk, ExtractResult, PermanentError

PIECE_SECONDS = 600  # ~2.4 MB per piece at 32 kbit/s, far below the API's upload limit
TARGET_SECONDS = 20
MAX_SEGMENTS = 3
FFMPEG_TIMEOUT_S = 300

# A transcriber takes an audio file and returns [{"start", "end", "text", ...}] in seconds.
Transcriber = Callable[[Path], list[dict]]


def _run(cmd: list[str]) -> subprocess.CompletedProcess:
    try:
        return subprocess.run(cmd, capture_output=True, timeout=FFMPEG_TIMEOUT_S, check=False)  # noqa: S603
    except subprocess.TimeoutExpired as exc:
        raise PermanentError("This recording took too long to prepare.") from exc


def probe_duration(path: Path) -> float | None:
    proc = _run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "json", str(path)]
    )
    try:
        return float(json.loads(proc.stdout)["format"]["duration"])
    except (ValueError, KeyError, TypeError):
        return None


def extract_audio_pieces(src: Path, out_dir: Path) -> list[tuple[float, Path]]:
    """Mono 16 kHz 32 kbit/s MP3 pieces of PIECE_SECONDS, with each piece's start offset."""
    pattern = out_dir / "audio_%03d.mp3"
    proc = _run(
        [
            "ffmpeg",
            "-nostdin",
            "-hide_banner",
            "-loglevel",
            "error",
            "-y",
            "-i",
            str(src),
            "-vn",
            "-ac",
            "1",
            "-ar",
            "16000",
            "-c:a",
            "libmp3lame",
            "-b:a",
            "32k",
            "-f",
            "segment",
            "-segment_time",
            str(PIECE_SECONDS),
            "-reset_timestamps",
            "1",
            str(pattern),
        ]
    )
    pieces = sorted(out_dir.glob("audio_*.mp3"))
    if proc.returncode != 0 or not pieces:
        err = proc.stderr.decode(errors="replace").lower()
        if "does not contain any stream" in err or "matches no streams" in err:
            raise PermanentError("This recording has no audio to transcribe.")
        raise PermanentError("Could not read this recording.")

    result, offset = [], 0.0
    for piece in pieces:
        result.append((offset, piece))
        offset += probe_duration(piece) or PIECE_SECONDS
    return result


def _is_speech(seg: dict) -> bool:
    # Whisper invents text over silence; drop segments it is itself unsure contain speech.
    return bool(seg.get("text", "").strip()) and not (
        seg.get("no_speech_prob", 0) > 0.8 and seg.get("avg_logprob", 0) < -1.0
    )


def group_timed(segments: list[dict]) -> list[Chunk]:
    """Merge consecutive segments into passages of ~15-30 s (1-3 segments, <= MAX_WORDS)."""
    chunks: list[Chunk] = []
    current: list[dict] = []

    def flush() -> None:
        if current:
            chunks.append(
                Chunk(
                    seq=len(chunks),
                    text=" ".join(s["text"].strip() for s in current),
                    t_start=round(float(current[0]["start"]), 2),
                    t_end=round(float(current[-1]["end"]), 2),
                )
            )
            current.clear()

    for seg in segments:
        if not _is_speech(seg):
            continue
        words = sum(len(s["text"].split()) for s in current) + len(seg["text"].split())
        if current and (
            len(current) >= MAX_SEGMENTS
            or float(seg["end"]) - float(current[0]["start"]) > TARGET_SECONDS + 10
            or words > MAX_WORDS
        ):
            flush()
        current.append(seg)
        if float(current[-1]["end"]) - float(current[0]["start"]) >= TARGET_SECONDS:
            flush()
    flush()
    return chunks


def transcribe_media(src: Path, work_dir: Path, transcribe: Transcriber) -> ExtractResult:
    duration = probe_duration(src)
    segments: list[dict] = []
    for offset, piece in extract_audio_pieces(src, work_dir):
        for seg in transcribe(piece):
            segments.append(
                {**seg, "start": float(seg["start"]) + offset, "end": float(seg["end"]) + offset}
            )
    return ExtractResult(chunks=group_timed(segments), duration_s=duration)
