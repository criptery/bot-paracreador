"""Voice synthesis via edge-tts and word-synced ASS subtitle generation."""

from __future__ import annotations

import re
import subprocess
from dataclasses import dataclass
from pathlib import Path

import edge_tts

from .config import Config

SUB_STOPWORDS = {
    "EL", "LA", "LOS", "LAS", "UN", "UNA", "UNOS", "UNAS", "DE", "DEL", "AL",
    "Y", "O", "EN", "CON", "SIN", "POR", "PARA", "QUE", "SE", "SU", "SUS",
    "ES", "FUE", "SON", "ERA", "COMO", "MAS", "MÁS", "PERO", "ESTE", "ESTA",
    "ESE", "ESA", "ESTOS", "ESTAS", "TODO", "TODA", "MUY", "YA", "NO", "SI",
}
ASS_YELLOW = "{\\c&H0047D4FF&}"
ASS_WHITE = "{\\c&H00FFFFFF&}"
ASS_MUTED = "{\\c&H00C8C8C8&}"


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


def highlight_ass_cue(text: str) -> str:
    """Escape braces and highlight 1-2 key content words/numbers in warm yellow."""
    safe = text.replace("{", "(").replace("}", ")").replace("\n", "\\N")
    lines = safe.split("\\N")
    all_tokens: list[tuple[int, int, str, int]] = []
    for li, line in enumerate(lines):
        for wi, word in enumerate(line.split()):
            clean = re.sub(r"[^A-ZÁÉÍÓÚÑÜ0-9]", "", word.upper())
            if not clean:
                continue
            has_digit = any(ch.isdigit() for ch in clean)
            if not has_digit and (len(clean) < 4 or clean in SUB_STOPWORDS):
                continue
            score = (100 if has_digit else 0) + len(clean)
            all_tokens.append((score, li, word, wi))

    if not all_tokens:
        return safe

    all_tokens.sort(key=lambda item: (-item[0], item[1], item[3]))
    max_hl = 2 if sum(len(l.split()) for l in lines) >= 4 else 1
    chosen = {(li, wi) for _, li, _, wi in all_tokens[:max_hl]}

    styled_lines: list[str] = []
    for li, line in enumerate(lines):
        words = line.split()
        out_words = [
            f"{ASS_YELLOW}{w}{ASS_WHITE}" if (li, wi) in chosen else w
            for wi, w in enumerate(words)
        ]
        styled_lines.append(" ".join(out_words))
    return "\\N".join(styled_lines)


def group_words_progressive(
    timings: list[WordTiming],
    words_per_cue: int = 3,
    max_chars_per_line: int = 18,
) -> list[tuple[float, float, str]]:
    """Build word-by-word progressive ASS cues (active word pops in yellow, rest crisp white/muted)."""
    cues: list[tuple[float, float, str]] = []
    for i in range(0, len(timings), words_per_cue):
        chunk = timings[i : i + words_per_cue]
        raw_words = [
            w.text.upper().replace("{", "(").replace("}", ")")
            for w in chunk
        ]
        # Compute balanced 1-2 line layout once for the whole chunk
        line_indices: list[list[int]] = []
        cur_idx: list[int] = []
        cur_len = 0
        for wi, word in enumerate(raw_words):
            add = len(word) + (1 if cur_idx else 0)
            if cur_idx and cur_len + add > max_chars_per_line:
                line_indices.append(cur_idx)
                cur_idx = [wi]
                cur_len = len(word)
            else:
                cur_idx.append(wi)
                cur_len += add
        if cur_idx:
            line_indices.append(cur_idx)
        if len(line_indices) > 2:
            mid = max(1, len(raw_words) // 2)
            line_indices = [list(range(0, mid)), list(range(mid, len(raw_words)))]

        for active_wi, wt in enumerate(chunk):
            start = wt.start
            if active_wi + 1 < len(chunk):
                end = max(start + 0.08, chunk[active_wi + 1].start)
            else:
                end = max(start + 0.25, wt.end)
            rendered_lines: list[str] = []
            for line_group in line_indices:
                parts: list[str] = []
                for wi in line_group:
                    w_txt = raw_words[wi]
                    if wi == active_wi:
                        parts.append(f"{ASS_YELLOW}{w_txt}{ASS_WHITE}")
                    elif wi < active_wi:
                        parts.append(f"{ASS_WHITE}{w_txt}")
                    else:
                        parts.append(f"{ASS_MUTED}{w_txt}{ASS_WHITE}")
                rendered_lines.append(" ".join(parts))
            cues.append((start, end, "\\N".join(rendered_lines)))
    return cues


def build_ass_subtitles(
    cues: list[tuple[float, float, str]],
    ass_path: Path,
    width: int = 1080,
    height: int = 1920,
    visual_style: str = "retro16",
    already_styled: bool = False,
) -> Path:
    """Write crisp ASS subtitles: upper-third in 9:16 full-frame (retro16), safe lane in atlas/16:9."""
    is_landscape = width > height
    if is_landscape:
        fontsize, margin_lr, margin_v, alignment = 50, 140, 85, 2
    elif visual_style == "atlas":
        fontsize, margin_lr, margin_v, alignment = 48, 95, 415, 2
    else:
        # Upper-third vertical placement (like @emptymind63 & @ungirocurioso): 100% clear of TikTok UI
        fontsize, margin_lr, margin_v, alignment = 56, 85, 235, 8

    header = f"""[Script Info]
ScriptType: v4.00+
PlayResX: {width}
PlayResY: {height}
WrapStyle: 0
ScaledBorderAndShadow: yes

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: ModernDoc,DejaVu Sans,{fontsize},&H00FFFFFF,&H0047D4FF,&H00000000,&H96000000,-1,0,0,0,100,100,0,0,1,5,2,{alignment},{margin_lr},{margin_lr},{margin_v},1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
    lines = [header]
    for start, end, text in cues:
        styled = text if already_styled else highlight_ass_cue(text)
        lines.append(
            f"Dialogue: 0,{format_ass_time(start)},{format_ass_time(end)},ModernDoc,,0,0,0,,{styled}"
        )

    ass_path.parent.mkdir(parents=True, exist_ok=True)
    ass_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return ass_path
