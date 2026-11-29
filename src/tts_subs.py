"""Voice synthesis via edge-tts and word-synced ASS subtitle generation."""

from __future__ import annotations

import subprocess
from dataclasses import dataclass
from pathlib import Path

import edge_tts

from .config import Config


@dataclass
class WordTiming:
    """Single spoken word timing in seconds."""

    text: str
    start: float
    end: float


def format_ass_time(seconds: float) -> str:
    """Convert seconds to ASS timestamp format H:MM:SS.cs."""
    safe = max(0.0, seconds)
    hours = int(safe // 3600)
    minutes = int((safe % 3600) // 60)
    secs = int(safe % 60)
    centis = int(round((safe - int(safe)) * 100))
    if centis >= 100:
        centis = 99
    return f"{hours}:{minutes:02d}:{secs:02d}.{centis:02d}"


def get_audio_duration(audio_path: Path) -> float:
    """Return audio duration in seconds using ffprobe."""
    cmd = [
        "ffprobe",
        "-v",
        "error",
        "-show_entries",
        "format=duration",
        "-of",
        "default=noprint_wrappers=1:nokey=1",
        str(audio_path),
    ]
    res = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    if res.returncode != 0 or not res.stdout.strip():
        raise RuntimeError(f"ffprobe falló para {audio_path}: {res.stderr.strip()}")
    return float(res.stdout.strip())


def _wrap_subtitle_text(text: str, max_chars_per_line: int = 18) -> str:
    """Wrap subtitle text into at most 2 balanced lines so it never clips on 9:16 edges."""
    words = text.upper().split()
    if not words:
        return ""
    lines: list[str] = []
    current = ""
    for word in words:
        candidate = f"{current} {word}".strip() if current else word
        if len(candidate) <= max_chars_per_line or not current:
            current = candidate
        else:
            lines.append(current)
            current = word
    if current:
        lines.append(current)
    # Keep at most 2 lines by balancing if needed
    if len(lines) > 2:
        mid = len(words) // 2
        lines = [" ".join(words[:mid]), " ".join(words[mid:])]
    return "\\N".join(lines)


def group_words_into_cues(
    timings: list[WordTiming],
    words_per_cue: int = 4,
    max_chars_per_line: int = 18,
) -> list[tuple[float, float, str]]:
    """Group word timings into concise wrapped subtitle lines safe for 9:16 or 16:9."""
    cues: list[tuple[float, float, str]] = []
    for i in range(0, len(timings), words_per_cue):
        chunk = timings[i : i + words_per_cue]
        start = chunk[0].start
        end = max(start + 0.35, chunk[-1].end)
        text = _wrap_subtitle_text(
            " ".join(w.text for w in chunk), max_chars_per_line=max_chars_per_line
        )
        cues.append((start, end, text))
    return cues


def fallback_word_timings(text: str, total_duration: float) -> list[WordTiming]:
    """Generate character-weighted word timings when WordBoundary is unavailable."""
    words = text.split()
    if not words:
        return []
    total_chars = sum(len(w) for w in words) or 1
    cursor = 0.0
    timings: list[WordTiming] = []
    for word in words:
        span = max(0.12, total_duration * (len(word) / total_chars))
        timings.append(WordTiming(text=word, start=cursor, end=cursor + span))
        cursor += span
    if timings:
        scale = total_duration / max(0.01, timings[-1].end)
        timings = [
            WordTiming(text=w.text, start=w.start * scale, end=w.end * scale)
            for w in timings
        ]
    return timings


async def synthesize_scene_audio(
    text: str, audio_path: Path, config: Config
) -> tuple[float, list[WordTiming]]:
    """Synthesize narration MP3 and capture exact WordBoundary timestamps."""
    audio_path.parent.mkdir(parents=True, exist_ok=True)
    communicate = edge_tts.Communicate(
        text=text,
        voice=config.tts_voice,
        rate=config.tts_rate,
        pitch=config.tts_pitch,
    )

    timings: list[WordTiming] = []
    with open(audio_path, "wb") as audio_file:
        async for chunk in communicate.stream():
            chunk_type = chunk.get("type")
            if chunk_type == "audio":
                audio_file.write(chunk["data"])
            elif chunk_type == "WordBoundary":
                # edge-tts returns offset and duration in 100-nanosecond ticks
                start_s = chunk["offset"] / 10_000_000
                dur_s = chunk["duration"] / 10_000_000
                word = str(chunk.get("text", "")).strip()
                if word:
                    timings.append(
                        WordTiming(text=word, start=start_s, end=start_s + dur_s)
                    )

    duration = get_audio_duration(audio_path)
    if not timings:
        timings = fallback_word_timings(text, duration)
    return duration, timings


def build_ass_subtitles(
    cues: list[tuple[float, float, str]],
    ass_path: Path,
    width: int = 1080,
    height: int = 1920,
) -> Path:
    """Write a retro arcade/pixel-style ASS subtitle file adapted to 9:16 or 16:9."""
    is_landscape = width > height
    fontsize = 48 if is_landscape else 44
    margin_lr = 140 if is_landscape else 110
    margin_v = 85 if is_landscape else 420
    header = f"""[Script Info]
ScriptType: v4.00+
PlayResX: {width}
PlayResY: {height}
WrapStyle: 0
ScaledBorderAndShadow: yes

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: RetroPixel,DejaVu Sans Mono,{fontsize},&H0000E6FF,&H00FFFFFF,&H00000000,&HAA000000,-1,0,0,0,100,100,1,0,3,4,0,2,{margin_lr},{margin_lr},{margin_v},1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
    lines = [header]
    for start, end, text in cues:
        escaped = text.replace("{", "(").replace("}", ")").replace("\n", "\\N")
        lines.append(
            f"Dialogue: 0,{format_ass_time(start)},{format_ass_time(end)},RetroPixel,,0,0,0,,{escaped}"
        )

    ass_path.parent.mkdir(parents=True, exist_ok=True)
    ass_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return ass_path
