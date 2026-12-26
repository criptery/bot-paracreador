"""Dual TTS engine (normal-brisk Gemini Flash TTS + agile edge-tts) and V1-grade progressive ASS subtitles."""

from __future__ import annotations

import asyncio
import base64
import math
import os
import re
import struct
import subprocess
import time
import unicodedata
import wave
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import edge_tts
import requests

from .config import VOICE_PROFILES, Config
from .vertex_ai import is_vertex_active, vertex_synthesize_tts

SUB_STOPWORDS = {
    "EL", "LA", "LOS", "LAS", "UN", "UNA", "UNOS", "UNAS", "DE", "DEL", "AL",
    "Y", "O", "EN", "CON", "SIN", "POR", "PARA", "QUE", "SE", "SU", "SUS",
    "ES", "FUE", "SON", "ERA", "COMO", "MAS", "MÁS", "PERO", "ESTE", "ESTA",
    "ESE", "ESA", "ESTOS", "ESTAS", "TODO", "TODA", "MUY", "YA", "NO", "SI",
}
TRAILING_CONNECTORS = {
    "DE", "DEL", "LA", "EL", "LOS", "LAS", "UN", "UNA", "UNOS", "UNAS",
    "EN", "CON", "POR", "PARA", "QUE", "Y", "E", "O", "U", "A", "AL",
    "SU", "SUS", "SE", "NO", "SIN", "MI", "TU", "ESTE", "ESTA", "ESE", "ESA",
}
ASS_YELLOW = "{\\c&H0047D4FF&}"
ASS_WHITE = "{\\c&H00FFFFFF&}"
ASS_UPCOMING = "{\\c&H00E4E4E4&}"


@dataclass
class WordTiming:
    text: str
    start: float
    end: float


def get_audio_duration(audio_path: Path) -> float:
    cmd = [
        "ffprobe", "-v", "error",
        "-show_entries", "format=duration",
        "-of", "default=noprint_wrappers=1:nokey=1",
        str(audio_path),
    ]
    res = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, check=True)
    return float(res.stdout.strip())


def _word_weight(word: str) -> float:
    clean = re.sub(r"[^A-Za-zÁÉÍÓÚáéíóúÑñÜü0-9]", "", word)
    weight = float(max(2, len(clean)))
    if word.endswith((".", "?", "!", "…")):
        weight += 5.5
    elif word.endswith((",", ";", ":")):
        weight += 2.8
    return weight


def _text_speech_weight(text: str) -> float:
    words = [w for w in text.split() if w.strip()]
    return sum(_word_weight(w) for w in words) + 6.0 if words else 4.0


def fallback_word_timings(text: str, total_duration: float) -> list[WordTiming]:
    words = [w for w in text.split() if w.strip()]
    if not words:
        return []
    weights = [_word_weight(w) for w in words]
    total_w = sum(weights)
    cursor = 0.0
    timings: list[WordTiming] = []
    for word, weight in zip(words, weights):
        dur = (weight / total_w) * total_duration
        timings.append(WordTiming(text=word, start=cursor, end=cursor + dur))
        cursor += dur
    return timings


def _norm_word_token(w: str) -> str:
    decomposed = unicodedata.normalize("NFKD", w or "")
    ascii_only = "".join(ch for ch in decomposed if not unicodedata.combining(ch)).lower()
    return re.sub(r"[^a-z0-9]", "", ascii_only)


def align_words_by_waveform(
    text: str,
    audio_path: Path,
    total_duration: float,
) -> list[WordTiming]:
    """Align script words to the actual acoustic speech energy envelope & micro-pauses of the MP3 (100% offline).

    Fixes drift where proportional character math raced ahead during expressive pauses or lagged on fast bursts.
    """
    words = [w for w in text.split() if w.strip()]
    if not words:
        return []
    if total_duration <= 0.25 or not audio_path.exists():
        return fallback_word_timings(text, max(0.25, total_duration))

    try:
        cmd = [
            "ffmpeg", "-v", "error", "-i", str(audio_path),
            "-ac", "1", "-ar", "16000", "-f", "s16le", "-",
        ]
        res = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=15)
        pcm = res.stdout
        if res.returncode != 0 or len(pcm) < 1600:
            return fallback_word_timings(text, total_duration)

        frame_bytes = 640  # 20ms @ 16kHz s16le mono
        n_frames = len(pcm) // frame_bytes
        if n_frames < 8:
            return fallback_word_timings(text, total_duration)

        frame_dt = total_duration / float(n_frames)
        rms_vals: list[float] = []
        for fi in range(n_frames):
            chunk = pcm[fi * frame_bytes : (fi + 1) * frame_bytes]
            samples = struct.unpack("<320h", chunk)
            sq = sum(s * s for s in samples) / 320.0
            rms_vals.append(math.sqrt(sq))

        peak_rms = max(rms_vals) if rms_vals else 0.0
        if peak_rms < 40.0:
            return fallback_word_timings(text, total_duration)

        sorted_rms = sorted(rms_vals)
        noise_floor = sorted_rms[max(0, int(n_frames * 0.12))]
        speech_thresh = max(noise_floor * 2.2, peak_rms * 0.065, 55.0)

        first_speech = next((i for i, v in enumerate(rms_vals) if v >= speech_thresh), 0)
        last_speech = next((i for i in range(n_frames - 1, -1, -1) if rms_vals[i] >= speech_thresh), n_frames - 1)
        if last_speech <= first_speech + 3:
            first_speech, last_speech = 0, n_frames - 1

        voiced_weights: list[float] = []
        for fi in range(n_frames):
            if fi < first_speech or fi > last_speech:
                voiced_weights.append(0.0)
            else:
                v = rms_vals[fi]
                if v < speech_thresh:
                    voiced_weights.append(0.02 * (speech_thresh ** 0.65))
                else:
                    voiced_weights.append(v ** 0.65)

        total_energy = sum(voiced_weights)
        if total_energy <= 1e-6:
            return fallback_word_timings(text, total_duration)

        cum_energy = [0.0]
        acc = 0.0
        for vw in voiced_weights:
            acc += vw
            cum_energy.append(acc / total_energy)

        def _energy_fraction_to_time(frac: float) -> float:
            target = max(0.0, min(1.0, frac))
            lo, hi = 0, n_frames
            while lo < hi:
                mid = (lo + hi) // 2
                if cum_energy[mid + 1] < target:
                    lo = mid + 1
                else:
                    hi = mid
            idx = min(n_frames - 1, lo)
            c0 = cum_energy[idx]
            c1 = cum_energy[idx + 1]
            sub = (target - c0) / max(1e-9, c1 - c0) if c1 > c0 else 0.0
            return round(min(total_duration, max(0.0, (idx + max(0.0, min(1.0, sub))) * frame_dt)), 4)

        word_weights = [_word_weight(w) for w in words]
        w_sum = sum(word_weights) or 1.0
        timings: list[WordTiming] = []
        w_acc = 0.0
        prev_end = round(first_speech * frame_dt, 4)
        for wi, (word, ww) in enumerate(zip(words, word_weights)):
            start_t = prev_end
            w_acc += ww
            raw_end = _energy_fraction_to_time(w_acc / w_sum)
            end_t = max(start_t + 0.04, raw_end)
            if wi == len(words) - 1:
                end_t = max(start_t + 0.06, min(total_duration, max(raw_end, (last_speech + 1) * frame_dt)))
            timings.append(WordTiming(text=word, start=start_t, end=min(total_duration, end_t)))
            prev_end = timings[-1].end
        return timings
    except Exception:
        return fallback_word_timings(text, total_duration)


def _align_words_via_groq_whisper(
    text: str,
    audio_path: Path,
    total_duration: float,
    groq_api_key: str,
) -> list[WordTiming] | None:
    """Use Groq whisper-large-v3-turbo word timestamps to lock exact script words to spoken milliseconds."""
    words = [w for w in text.split() if w.strip()]
    if not words or not groq_api_key or not audio_path.exists() or audio_path.stat().st_size < 800:
        return None
    if os.getenv("ENABLE_WHISPER_SYNC", "true").strip().lower() == "false":
        return None

    try:
        with open(audio_path, "rb") as af:
            resp = requests.post(
                "https://api.groq.com/openai/v1/audio/transcriptions",
                headers={"Authorization": f"Bearer {groq_api_key}"},
                files={"file": (audio_path.name, af, "audio/mpeg")},
                data=[
                    ("model", "whisper-large-v3-turbo"),
                    ("language", "es"),
                    ("response_format", "verbose_json"),
                    ("timestamp_granularities[]", "word"),
                ],
                timeout=18,
            )
        if not resp.ok:
            return None
        w_items = resp.json().get("words") or []
        if len(w_items) < max(2, int(len(words) * 0.45)):
            return None

        spoken: list[tuple[str, float, float]] = []
        for item in w_items:
            w_raw = str(item.get("word") or "").strip()
            st = float(item.get("start") or 0.0)
            en = max(st + 0.04, float(item.get("end") or st + 0.08))
            if w_raw:
                spoken.append((_norm_word_token(w_raw), st, min(total_duration, en)))
        if not spoken:
            return None

        anchors: list[tuple[float, float] | None] = [None] * len(words)
        sp_cursor = 0
        for idx, sw in enumerate(words):
            sn = _norm_word_token(sw)
            if not sn:
                continue
            hi = min(len(spoken), sp_cursor + 5)
            best_j = -1
            for j in range(sp_cursor, hi):
                cand = spoken[j][0]
                if not cand:
                    continue
                if sn == cand or (len(sn) >= 4 and (sn[:4] == cand[:4] or sn in cand or cand in sn)):
                    best_j = j
                    break
            if best_j >= 0:
                anchors[idx] = (spoken[best_j][1], spoken[best_j][2])
                sp_cursor = best_j + 1

        if sum(1 for a in anchors if a is not None) < max(2, int(len(words) * 0.4)):
            return None

        out: list[WordTiming] = []
        i = 0
        while i < len(words):
            if anchors[i] is not None:
                st, en = anchors[i]  # type: ignore[misc]
                if out and st < out[-1].end:
                    st = out[-1].end
                en = max(st + 0.04, en)
                out.append(WordTiming(text=words[i], start=round(st, 4), end=round(min(total_duration, en), 4)))
                i += 1
            else:
                j = i
                while j < len(words) and anchors[j] is None:
                    j += 1
                left_t = out[-1].end if out else spoken[0][1]
                right_t = anchors[j][0] if j < len(words) and anchors[j] is not None else spoken[-1][2]
                span = max(0.05 * (j - i), right_t - left_t)
                seg_weights = [_word_weight(w) for w in words[i:j]]
                sw_sum = sum(seg_weights) or 1.0
                cur = left_t
                for k_off, ww in enumerate(seg_weights):
                    d = (ww / sw_sum) * span
                    out.append(
                        WordTiming(
                            text=words[i + k_off],
                            start=round(cur, 4),
                            end=round(min(total_duration, cur + max(0.04, d)), 4),
                        )
                    )
                    cur = out[-1].end
                i = j
        return out
    except Exception:
        return None


def align_words_to_audio(
    text: str,
    audio_path: Path,
    total_duration: float,
    config: Config | None = None,
) -> list[WordTiming]:
    """Synchronize script words to real audio: Groq Whisper word-level timestamps -> Waveform energy alignment."""
    if config is not None and config.groq_api_key:
        whisper_aligned = _align_words_via_groq_whisper(text, audio_path, total_duration, config.groq_api_key)
        if whisper_aligned:
            return whisper_aligned
    return align_words_by_waveform(text, audio_path, total_duration)


def detect_silence_intervals(
    audio_path: Path,
    noise_db: float = -32.0,
    min_dur: float = 0.14,
) -> list[tuple[float, float]]:
    """Use FFmpeg silencedetect to locate natural narrator pause intervals."""
    cmd = [
        "ffmpeg", "-hide_banner", "-i", str(audio_path),
        "-af", f"silencedetect=noise={noise_db:.1f}dB:d={min_dur:.2f}",
        "-f", "null", "-",
    ]
    res = subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True)
    intervals: list[tuple[float, float]] = []
    cur_start: float | None = None
    for line in (res.stderr or "").splitlines():
        m_start = re.search(r"silence_start:\s*([0-9.]+)", line)
        if m_start:
            cur_start = float(m_start.group(1))
            continue
        m_end = re.search(r"silence_end:\s*([0-9.]+)", line)
        if m_end and cur_start is not None:
            end_val = float(m_end.group(1))
            if end_val > cur_start:
                intervals.append((cur_start, end_val))
            cur_start = None
    return intervals


def compute_scene_split_points(
    texts: list[str],
    total_dur: float,
    silences: list[tuple[float, float]],
) -> list[float]:
    """Snap proportional scene boundaries to the nearest natural narrator pauses."""
    n = len(texts)
    if n <= 1:
        return [0.0, total_dur]

    weights = [_text_speech_weight(t) for t in texts]
    total_w = sum(weights) or 1.0
    min_scene = min(1.8, max(0.35, total_dur / (n * 1.7)))

    splits = [0.0]
    cum_w = 0.0
    for k in range(1, n):
        cum_w += weights[k - 1]
        exp_t = (cum_w / total_w) * total_dur
        lo = max(splits[-1] + min_scene, exp_t - 1.9)
        hi = min(total_dur - (n - k) * min_scene, exp_t + 1.9)
        if hi < lo:
            mid_fallback = min(max(exp_t, splits[-1] + 0.25), total_dur - 0.25 * (n - k))
            splits.append(round(mid_fallback, 4))
            continue

        best_t: float | None = None
        best_score = 1e9
        for s_start, s_end in silences:
            mid = (s_start + s_end) * 0.5
            if lo <= mid <= hi:
                pause_len = s_end - s_start
                score = abs(mid - exp_t) - min(0.55, pause_len * 0.7)
                if score < best_score:
                    best_score = score
                    best_t = mid
        chosen = best_t if best_t is not None else min(max(exp_t, lo), hi)
        splits.append(round(chosen, 4))

    splits.append(round(total_dur, 4))
    return splits


def _slice_audio_segment(src_audio: Path, start_s: float, end_s: float, out_mp3: Path) -> float:
    seg_dur = max(0.25, end_s - start_s)
    fade_d = min(0.015, seg_dur * 0.2)
    fade_out_st = max(0.0, seg_dur - fade_d)
    out_mp3.parent.mkdir(parents=True, exist_ok=True)
    cmd = [
        "ffmpeg", "-y",
        "-ss", f"{max(0.0, start_s):.4f}",
        "-t", f"{seg_dur:.4f}",
        "-i", str(src_audio),
        "-af", f"afade=t=in:st=0:d={fade_d:.4f},afade=t=out:st={fade_out_st:.4f}:d={fade_d:.4f}",
        "-c:a", "libmp3lame", "-b:a", "128k",
        str(out_mp3),
    ]
    subprocess.run(cmd, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    return get_audio_duration(out_mp3)


def _parse_retry_delay_seconds(resp: requests.Response) -> float | None:
    """Parse Google's Retry-After header or JSON retryDelay (returns None if daily quota exhausted)."""
    body_low = (resp.text or "").lower()
    if any(tok in body_low for tok in ("perday", "per_day", "daily", "limit: 0", "billing")):
        return None
    ra = resp.headers.get("Retry-After", "").strip()
    if ra.isdigit():
        return max(5.0, min(25.0, float(ra)))
    m = re.search(r'"retryDelay"\s*:\s*"(\d+(?:\.\d+)?)s"', resp.text or "")
    if m:
        return max(5.0, min(25.0, float(m.group(1)) + 1.0))
    return 18.0


def _gemini_tts_persona_prompts(
    narrative_tone: str, block_idx: int = 0, total_blocks: int = 1
) -> tuple[str, str]:
    """Build an immutable vocal persona (systemInstruction + inline cue) so multi-block takes never shift style."""
    cont_note = (
        f" Continuación directa de la misma grabación (parte {block_idx + 1} de {total_blocks}): "
        "entra exactamente con la misma impostación, altura tonal y energía que el párrafo anterior, "
        "sin reiniciar entonación de apertura."
        if total_blocks > 1 and block_idx > 0
        else ""
    )
    delivery_map_es: dict[str, tuple[str, str]] = {
        "epico_inmersivo": (
            "Eres un único narrador de mitología y códices antiguos en español neutro latinoamericano. "
            "REGLA ESTRICTA DE IDENTIDAD VOCAL: conserva de principio a fin un registro grave, envolvente "
            "y enigmático (sin cambiar jamás a tono de noticiero), PERO con RITMO ÁGIL, DINÁMICO Y "
            "CINEMATOGRÁFICO (cero lentitud, cero pausas largas). Avanza cada frase con energía narrativa viva.",
            "Narra en español latinoamericano con voz épica envolvente pero RITMO ÁGIL, VIVO Y DINÁMICO "
            f"(cero lentitud, cero pausas largas).{cont_note} Texto a narrar: ",
        ),
        "intimo_emotivo": (
            "Eres un único cronista humano e íntimo de símbolos históricos en español neutro latinoamericano. "
            "REGLA ESTRICTA DE IDENTIDAD VOCAL: conserva calidez cercana, respeto profundo y emoción contenida "
            "(sin cambiar jamás a tono de noticiero), con ritmo fluido, vivo y sin pausas largas.",
            "Narra en español latinoamericano con voz cercana, humana, respetuosa y ritmo fluido constante "
            f"(sin pausas largas).{cont_note} Texto a narrar: ",
        ),
        "suspenso_tenso": (
            "Eres un único narrador de thriller documental estilo Lemmino en español neutro latinoamericano. "
            "REGLA ESTRICTA DE IDENTIDAD VOCAL: conserva tensión magnética, precisión quirúrgica y ritmo "
            "eléctrico constante de principio a fin, sin teatralidad exagerada ni pausas largas.",
            "Narra en español latinoamericano con tensión de thriller documental sobrio, firme y ágil "
            f"(mismo registro magnético de principio a fin, sin pausas largas).{cont_note} Texto a narrar: ",
        ),
        "cronista_urgente": (
            "Eres un único cronista histórico minuto a minuto en español neutro latinoamericano. "
            "REGLA ESTRICTA DE IDENTIDAD VOCAL: ritmo urgente, vívido y periodístico directo en presente "
            "histórico, manteniendo exactamente la misma energía clara en todos los párrafos.",
            "Narra en español latinoamericano con pulso urgente y ágil de crónica histórica en vivo "
            f"(ritmo dinámico sin pausas largas).{cont_note} Texto a narrar: ",
        ),
        "analitico_curioso": (
            "Eres un único divulgador de ensayos de paradoja estilo Veritasium en español neutro latinoamericano. "
            "REGLA ESTRICTA DE IDENTIDAD VOCAL: curioso, conversacional, lúcido y ágil, resaltando cada "
            "revelación con claridad inteligente sin perder fluidez.",
            "Narra en español latinoamericano con curiosidad inteligente, conversacional y ritmo ágil constante "
            f"(sin pausas largas).{cont_note} Texto a narrar: ",
        ),
        "revelador_agil": (
            "Eres un único narrador de hallazgos arqueológicos y civilizaciones en español neutro latinoamericano. "
            "REGLA ESTRICTA DE IDENTIDAD VOCAL: asombro sobrio, preciso y ritmo creciente, manteniendo la "
            "misma impostación firme de principio a fin.",
            "Narra en español latinoamericano con asombro documental sobrio, firme y ritmo ágil constante "
            f"(sin pausas largas).{cont_note} Texto a narrar: ",
        ),
    }
    key = (narrative_tone or "").strip().lower()
    if key in delivery_map_es:
        return delivery_map_es[key]
    if key == "mistico":
        return delivery_map_es["epico_inmersivo"]
    sys_inst = (
        "Eres un único periodista de investigación documental estilo expediente desclasificado en español "
        "neutro latinoamericano. REGLA ESTRICTA DE IDENTIDAD VOCAL: conserva de principio a fin el mismo "
        "registro sobrio, firme, preciso y analítico, tanto en preguntas iniciales como en testimonios y "
        "datos duros. Jamás cambies a tono teatral de cuento ni alteres la energía entre párrafos. "
        "Ritmo ágil, claro y constante, sin pausas largas."
    )
    inline_dir = (
        "Narra en español latinoamericano con voz constante de documental de investigación técnica, sobria y ágil "
        f"(mismo registro analítico de principio a fin, sin pausas largas).{cont_note} "
        "Texto a narrar: "
    )
    return sys_inst, inline_dir


def _gemini_tts_style_metadata(
    narrative_tone: str, block_idx: int = 0, total_blocks: int = 1
) -> str:
    """Concise turn-level style descriptor for Gemini 3.8 TTS speech_metadata (never spoken aloud)."""
    cont = (
        f" Direct seamless continuation (part {block_idx + 1} of {total_blocks}): keep the exact same vocal pitch, "
        "energy, and cadence as the previous paragraph."
        if total_blocks > 1 and block_idx > 0
        else ""
    )
    delivery_meta_en: dict[str, str] = {
        "epico_inmersivo": "Neutral Latin American Spanish cinematic mythology storyteller, deep enigmatic voice with BRISK, DYNAMIC, ENERGETIC pacing — never slow, zero long pauses.",
        "intimo_emotivo": "Neutral Latin American Spanish warm intimate cultural biographer, respectful resonant tone with fluid brisk momentum and zero long pauses.",
        "suspenso_tenso": "Neutral Latin American Spanish Lemmino-style investigative thriller narrator, taut magnetic suspense, crisp agile cadence.",
        "cronista_urgente": "Neutral Latin American Spanish minute-by-minute historical chronicler, urgent vivid brisk pacing without long pauses.",
        "analitico_curioso": "Neutral Latin American Spanish Veritasium-style curious analytical essayist, conversational smart agile delivery.",
        "revelador_agil": "Neutral Latin American Spanish archaeological discovery narrator, poised wonder with crisp energetic momentum.",
    }
    key = (narrative_tone or "").strip().lower()
    if key in delivery_meta_en:
        return f"{delivery_meta_en[key]}{cont}"
    if key == "mistico":
        return f"{delivery_meta_en['epico_inmersivo']}{cont}"
    return (
        "Neutral Latin American Spanish investigative documentary narrator, sober firm precise analytical voice, "
        "consistent declassified-dossier tone from start to finish, crisp agile cadence without long pauses."
        f"{cont}"
    )


def _extract_interactions_audio_bytes(data: dict[str, Any]) -> bytes:
    """Extract base64 audio bytes from a /v1beta/interactions response."""
    steps = data.get("steps") or []
    for step in reversed(steps):
        if step.get("type") == "model_output":
            for item in reversed(step.get("content") or []):
                if item.get("type") == "audio" and item.get("data"):
                    return base64.b64decode(item["data"])
    for key in ("outputs", "output"):
        items = data.get(key)
        if isinstance(items, list):
            for item in reversed(items):
                if isinstance(item, dict) and item.get("type") == "audio" and item.get("data"):
                    return base64.b64decode(item["data"])
    raise RuntimeError(f"Respuesta sin audio en Interactions API: {str(data)[:200]}")


def _call_gemini_tts_interactions(
    text: str,
    model: str,
    config: Config,
    block_idx: int = 0,
    total_blocks: int = 1,
) -> bytes:
    """Call Gemini 3.8 Flash TTS via /v1beta/interactions with native speech_metadata style."""
    url = "https://generativelanguage.googleapis.com/v1beta/interactions"
    headers = {
        "x-goog-api-key": config.gemini_api_key,
        "Content-Type": "application/json",
    }
    style_meta = _gemini_tts_style_metadata(config.narrative_tone, block_idx, total_blocks)
    payload = {
        "model": model,
        "input": [{
            "type": "user_input",
            "content": [{
                "type": "text",
                "text": text,
                "annotations": [{
                    "type": "speech_metadata",
                    "style": style_meta,
                }],
            }],
        }],
        "response_format": {"type": "audio"},
        "generation_config": {
            "speech_config": [
                {"voice": config.gemini_tts_voice},
            ]
        },
    }
    resp: requests.Response | None = None
    for attempt in range(3):
        resp = requests.post(url, headers=headers, json=payload, timeout=150)
        if resp.status_code in (429, 503) and attempt < 2:
            delay = _parse_retry_delay_seconds(resp)
            if delay is None:
                raise RuntimeError(f"HTTP {resp.status_code} ({model}): {(resp.text or '')[:220]}")
            print(f"   ⏳ Gemini TTS ({model}) límite temporal ({resp.status_code}); esperando {delay:.0f}s...")
            time.sleep(delay)
            continue
        if resp.status_code >= 400:
            raise RuntimeError(f"HTTP {resp.status_code} ({model}): {(resp.text or '')[:220]}")
        break
    assert resp is not None
    return _extract_interactions_audio_bytes(resp.json())


def _call_gemini_tts_classic(
    text: str,
    model: str,
    config: Config,
    block_idx: int = 0,
    total_blocks: int = 1,
) -> bytes:
    """Classic :generateContent TTS fallback (gemini-2.5-flash-preview-tts) without unsupported systemInstruction."""
    _, style_dir = _gemini_tts_persona_prompts(config.narrative_tone, block_idx, total_blocks)
    url = (
        "https://generativelanguage.googleapis.com/v1beta/models/"
        f"{model}:generateContent?key={config.gemini_api_key}"
    )
    payload = {
        "contents": [{"parts": [{"text": f"{style_dir}{text}"}]}],
        "generationConfig": {
            "responseModalities": ["AUDIO"],
            "speechConfig": {
                "voiceConfig": {
                    "prebuiltVoiceConfig": {"voiceName": config.gemini_tts_voice}
                }
            },
        },
    }
    resp: requests.Response | None = None
    for attempt in range(3):
        resp = requests.post(url, json=payload, timeout=150)
        if resp.status_code in (429, 503) and attempt < 2:
            delay = _parse_retry_delay_seconds(resp)
            if delay is None:
                raise RuntimeError(f"HTTP {resp.status_code} ({model}): {(resp.text or '')[:220]}")
            print(f"   ⏳ Gemini TTS ({model}) límite temporal ({resp.status_code}); esperando {delay:.0f}s...")
            time.sleep(delay)
            continue
        if resp.status_code >= 400:
            raise RuntimeError(f"HTTP {resp.status_code} ({model}): {(resp.text or '')[:220]}")
        break
    assert resp is not None
    cands = resp.json().get("candidates") or []
    parts = (cands[0].get("content") or {}).get("parts") or [] if cands else []
    inline = next((p["inlineData"] for p in parts if "inlineData" in p), None)
    if not inline or not inline.get("data"):
        raise RuntimeError(f"Sin audio inlineData ({model}): {str(resp.json())[:220]}")
    return base64.b64decode(inline["data"])


def _synthesize_gemini_tts(
    text: str,
    out_mp3: Path,
    config: Config,
    block_idx: int = 0,
    total_blocks: int = 1,
    skip_align: bool = False,
) -> tuple[float, list[WordTiming]]:
    """Synthesize with Vertex AI / Cloud TTS (when GOOGLE_AI_BACKEND=vertex) or AI Studio Gemini TTS keeping ONE voice."""
    use_vertex = is_vertex_active(config)
    if not (use_vertex or config.gemini_api_key):
        raise RuntimeError("Ni GCP_SA_JSON (Vertex) ni GEMINI_API_KEY están configuradas para TTS")

    audio_bytes: bytes | None = None
    errors: list[str] = []
    if use_vertex:
        _, style_dir = _gemini_tts_persona_prompts(config.narrative_tone, block_idx, total_blocks)
        audio_bytes, _ = vertex_synthesize_tts(text, style_dir, config)
    else:
        # Build ordered cascade: configured model first, then modern 3.8 Flash / Lite, then classic 2.5 preview
        candidates: list[tuple[str, str]] = []
        cfg_model = (config.gemini_tts_model or "").strip()
        if cfg_model:
            api_kind = "classic" if "2.5" in cfg_model else "interactions"
            candidates.append((api_kind, cfg_model))
        for kind, mdl in (
            ("interactions", "gemini-3.8-flash-tts"),
            ("interactions", "gemini-3.8-flash-lite-tts"),
            ("classic", "gemini-2.5-flash-preview-tts"),
        ):
            if (kind, mdl) not in candidates:
                candidates.append((kind, mdl))

        for api_kind, model in candidates:
            try:
                if api_kind == "interactions":
                    audio_bytes = _call_gemini_tts_interactions(text, model, config, block_idx, total_blocks)
                else:
                    audio_bytes = _call_gemini_tts_classic(text, model, config, block_idx, total_blocks)
                break
            except Exception as exc:
                errors.append(str(exc))
                print(f"   ℹ️ Gemini TTS {model} ({api_kind}) no respondió: {exc}")

    if audio_bytes is None:
        raise RuntimeError(" | ".join(errors) or "Todos los modelos Gemini TTS fallaron")

    wav_tmp = out_mp3.with_suffix(".wav")
    out_mp3.parent.mkdir(parents=True, exist_ok=True)
    if audio_bytes[:4] == b"RIFF":
        wav_tmp.write_bytes(audio_bytes)
    else:
        with wave.open(str(wav_tmp), "wb") as wf:
            wf.setnchannels(1)
            wf.setsampwidth(2)
            wf.setframerate(24000)
            wf.writeframes(audio_bytes)

    speed = max(0.85, min(1.35, float(config.gemini_tts_speed)))
    afilters = ["aresample=44100", "highpass=f=75", "dynaudnorm=f=150:g=15:m=6"]
    if abs(speed - 1.0) > 0.01:
        afilters.append(f"atempo={speed:.3f}")
    cmd = [
        "ffmpeg", "-y", "-i", str(wav_tmp),
        "-filter:a", ",".join(afilters),
        "-c:a", "libmp3lame", "-b:a", "128k", str(out_mp3),
    ]
    res = subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    if res.returncode != 0:
        fallback_cmd = ["ffmpeg", "-y", "-i", str(wav_tmp)]
        if abs(speed - 1.0) > 0.01:
            fallback_cmd.extend(["-filter:a", f"atempo={speed:.3f}"])
        fallback_cmd.extend(["-c:a", "libmp3lame", "-b:a", "128k", str(out_mp3)])
        subprocess.run(fallback_cmd, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    wav_tmp.unlink(missing_ok=True)

    duration = get_audio_duration(out_mp3)
    if skip_align:
        return duration, []
    return duration, align_words_to_audio(text, out_mp3, duration, config)


async def _synthesize_edge_tts(
    text: str, out_mp3: Path, config: Config
) -> tuple[float, list[WordTiming]]:
    out_mp3.parent.mkdir(parents=True, exist_ok=True)
    last_exc: Exception | None = None
    for attempt in range(3):
        try:
            communicate = edge_tts.Communicate(
                text=text, voice=config.tts_voice, rate=config.tts_rate, pitch=config.tts_pitch
            )
            timings: list[WordTiming] = []
            with open(out_mp3, "wb") as audio_file:
                async for chunk in communicate.stream():
                    ctype = chunk.get("type")
                    if ctype == "audio":
                        audio_file.write(chunk["data"])
                    elif ctype == "WordBoundary":
                        start_s = chunk["offset"] / 10_000_000.0
                        dur_s = chunk["duration"] / 10_000_000.0
                        word = str(chunk.get("text", "")).strip()
                        if word:
                            timings.append(WordTiming(text=word, start=start_s, end=start_s + dur_s))

            duration = get_audio_duration(out_mp3)
            if not timings:
                timings = fallback_word_timings(text, duration)
            return duration, timings
        except Exception as exc:
            last_exc = exc
            if attempt < 2:
                await asyncio.sleep(1.5 * (attempt + 1))
    assert last_exc is not None
    raise last_exc


async def synthesize_scene_audio(
    text: str, out_mp3: Path, config: Config
) -> tuple[float, list[WordTiming]]:
    """Single-scene helper (kept for compatibility; pipeline uses synthesize_all_scenes_consistent)."""
    if config.tts_provider == "gemini" and (config.gemini_api_key or is_vertex_active(config)):
        try:
            return _synthesize_gemini_tts(text, out_mp3, config)
        except Exception as exc:
            print(f"   ⚠️ Gemini/Vertex TTS no disponible ({exc}); usando edge-tts ({config.tts_voice})...")
    return await _synthesize_edge_tts(text, out_mp3, config)


def _synthesize_gemini_single_take_group(
    texts: list[str],
    audio_paths: list[Path],
    config: Config,
    block_idx: int = 0,
    total_blocks: int = 1,
) -> list[tuple[float, list[WordTiming]]]:
    """Synthesize a group of scenes in ONE continuous Gemini TTS studio take to eliminate inter-scene tone shifts."""
    cleaned_parts: list[str] = []
    for t in texts:
        s = t.strip()
        if s and not s.endswith((".", "?", "!", "…")):
            s += "."
        cleaned_parts.append(s)
    combined_text = "\n\n".join(cleaned_parts)

    master_mp3 = audio_paths[0].parent / f"_master_take_{audio_paths[0].stem}.mp3"
    kw: dict[str, Any] = {"skip_align": True}
    if total_blocks > 1:
        kw["block_idx"] = block_idx
        kw["total_blocks"] = total_blocks
    try:
        master_dur, _ = _synthesize_gemini_tts(combined_text, master_mp3, config, **kw)
    except TypeError:
        master_dur, _ = _synthesize_gemini_tts(combined_text, master_mp3, config)

    total_words = sum(len(t.split()) for t in texts)
    min_expected_dur = max(2.0, (total_words * 0.16) / max(0.85, float(config.gemini_tts_speed)))
    if master_dur < min_expected_dur:
        master_mp3.unlink(missing_ok=True)
        raise RuntimeError(
            f"Toma única demasiado corta ({master_dur:.1f}s para {total_words} palabras); usando respaldo por escena."
        )

    silences = detect_silence_intervals(master_mp3)
    splits = compute_scene_split_points(texts, master_dur, silences)
    results: list[tuple[float, list[WordTiming]]] = []
    for idx, (text, out_mp3) in enumerate(zip(texts, audio_paths)):
        seg_dur = _slice_audio_segment(master_mp3, splits[idx], splits[idx + 1], out_mp3)
        results.append((seg_dur, align_words_to_audio(text, out_mp3, seg_dur, config)))
    master_mp3.unlink(missing_ok=True)
    return results


async def synthesize_all_scenes_consistent(
    texts: list[str],
    audio_paths: list[Path],
    config: Config,
) -> tuple[list[tuple[float, list[WordTiming]]], str, str]:
    """Synthesize ALL scenes guaranteeing 100% ONE single consistent voice across the entire video.

    Uses continuous single-take Gemini TTS (1 studio take for Shorts, eliminating tone shifts between scenes)
    with natural silence-point splitting. If Gemini fails for any reason, falls back cleanly to ONE single
    edge-tts voice for ALL scenes so two voices NEVER alternate.
    """
    edge_label = VOICE_PROFILES.get(config.voice_style, {}).get("label") or config.tts_voice
    pace_sec = float(os.getenv("GEMINI_TTS_PACE_SEC", "2.0"))

    use_vertex = is_vertex_active(config)
    if config.tts_provider == "gemini" and (config.gemini_api_key or use_vertex):
        tag = "Vertex TTS" if use_vertex else "Gemini TTS"
        label = f"{tag} ({config.gemini_tts_voice} · x{config.gemini_tts_speed:.2f})"

        # 1) Preferred path: Short studio takes (3 scenes / <=135 words ~30-40s per take)
        # Prevents Gemini 2.5 preview-tts long-audio hiss buildup while avoiding per-scene tonal jumps.
        if len(texts) >= 2:
            groups: list[tuple[list[str], list[Path]]] = []
            cur_t: list[str] = []
            cur_p: list[Path] = []
            cur_w = 0
            for t, p in zip(texts, audio_paths):
                wc = len(t.split())
                if cur_t and (len(cur_t) >= 3 or cur_w + wc > 135):
                    groups.append((cur_t, cur_p))
                    cur_t, cur_p, cur_w = [], [], 0
                cur_t.append(t)
                cur_p.append(p)
                cur_w += wc
            if cur_t:
                groups.append((cur_t, cur_p))
            # Avoid a lonely 1-scene tail by folding it into the previous take if total stays <=165 words
            if len(groups) >= 2 and len(groups[-1][0]) == 1:
                prev_w = sum(len(x.split()) for x in groups[-2][0])
                tail_w = len(groups[-1][0][0].split())
                if prev_w + tail_w <= 165:
                    groups[-2] = (groups[-2][0] + groups[-1][0], groups[-2][1] + groups[-1][1])
                    groups.pop()

            try:
                total_g = len(groups)

                def _run_tts_group(args: tuple[int, list[str], list[Path]]) -> tuple[int, list[tuple[float, list[WordTiming]]]]:
                    g_idx, g_texts, g_paths = args
                    if len(g_texts) == 1:
                        return g_idx, [
                            _synthesize_gemini_tts(
                                g_texts[0], g_paths[0], config, block_idx=g_idx, total_blocks=total_g
                            )
                        ]
                    return g_idx, _synthesize_gemini_single_take_group(
                        g_texts, g_paths, config, block_idx=g_idx, total_blocks=total_g
                    )

                take_results: list[tuple[float, list[WordTiming]]] = []
                if use_vertex and total_g >= 2:
                    from concurrent.futures import ThreadPoolExecutor

                    ordered: dict[int, list[tuple[float, list[WordTiming]]]] = {}
                    with ThreadPoolExecutor(max_workers=min(3, total_g)) as pool:
                        futs = [pool.submit(_run_tts_group, (gi, gt, gp)) for gi, (gt, gp) in enumerate(groups)]
                        for fut in futs:
                            gi, res_list = fut.result()
                            ordered[gi] = res_list
                    for gi in range(total_g):
                        take_results.extend(ordered[gi])
                    print(
                        f"⚡ Narración paralela en Vertex AI ({total_g} bloques simultáneos) completada "
                        "(sin ruido acumulado y volumen normalizado)."
                    )
                else:
                    for g_idx, (g_texts, g_paths) in enumerate(groups):
                        _, res_list = _run_tts_group((g_idx, g_texts, g_paths))
                        take_results.extend(res_list)
                        if pace_sec > 0 and g_idx + 1 < total_g:
                            await asyncio.sleep(pace_sec)
                    print(
                        f"🎙️ Narración limpia en {total_g} bloque(s) de ~30s completada "
                        "(sin ruido acumulado y volumen normalizado)."
                    )
                return take_results, "gemini", label
            except Exception as exc:
                err_low = str(exc).lower()
                if any(tok in err_low for tok in ("429", "403", "401", "quota", "limit")):
                    print(
                        f"⚠️ Gemini TTS no disponible ({exc}).\n"
                        f"   🔄 Bloqueando UNA SOLA VOZ consistente ({edge_label}) para todas las escenas..."
                    )
                    gemini_ok = False
                else:
                    print(f"   ℹ️ Toma única omitida ({exc}); probando síntesis por escena...")
                    gemini_ok = True
        else:
            gemini_ok = True

        # 2) Per-scene Gemini fallback (if single-take wasn't used or truncated)
        if gemini_ok:
            gemini_results: list[tuple[float, list[WordTiming]]] = []
            for idx, (text, out_mp3) in enumerate(zip(texts, audio_paths)):
                try:
                    kw = {"block_idx": idx, "total_blocks": len(texts)} if len(texts) > 1 else {}
                    # Keep 3-arg compatibility for custom test hooks if TypeError on kwargs
                    try:
                        res = _synthesize_gemini_tts(text, out_mp3, config, **kw)
                    except TypeError:
                        res = _synthesize_gemini_tts(text, out_mp3, config)
                    gemini_results.append(res)
                    if pace_sec > 0 and idx + 1 < len(texts):
                        await asyncio.sleep(pace_sec)
                except Exception as exc:
                    print(
                        f"⚠️ Gemini TTS falló en escena {idx + 1}/{len(texts)} ({exc}).\n"
                        f"   🔄 Bloqueando UNA SOLA VOZ consistente ({edge_label}) para todas las escenas..."
                    )
                    gemini_ok = False
                    break

            if gemini_ok:
                return gemini_results, "gemini", label

    # Single-voice edge-tts pass across ALL scenes (0..N-1)
    edge_results: list[tuple[float, list[WordTiming]]] = []
    for text, out_mp3 in zip(texts, audio_paths):
        edge_results.append(await _synthesize_edge_tts(text, out_mp3, config))
    return edge_results, "edge", edge_label


def format_ass_time(seconds: float) -> str:
    seconds = max(0.0, seconds)
    hours = int(seconds // 3600)
    minutes = int((seconds % 3600) // 60)
    secs = int(seconds % 60)
    centis = int(round((seconds - int(seconds)) * 100))
    if centis >= 100:
        secs += 1
        centis = 0
    return f"{hours}:{minutes:02d}:{secs:02d}.{centis:02d}"


def _wrap_cue_lines(words: list[str], max_chars_per_line: int) -> str:
    lines: list[str] = []
    current = ""
    for w in words:
        candidate = f"{current} {w}".strip()
        if current and len(candidate) > max_chars_per_line:
            lines.append(current)
            current = w
        else:
            current = candidate
    if current:
        lines.append(current)
    if len(lines) > 2:
        lines = [lines[0], " ".join(lines[1:])]
    return "\\N".join(lines)


def group_words_into_cues(
    timings: list[WordTiming],
    words_per_cue: int = 4,
    max_chars_per_line: int = 18,
) -> list[tuple[float, float, str]]:
    cues: list[tuple[float, float, str]] = []
    i = 0
    while i < len(timings):
        chunk = timings[i : i + words_per_cue]
        start = chunk[0].start
        end = max(chunk[-1].end, start + 0.25)
        words = [w.text.upper() for w in chunk]
        cues.append((start, end, _wrap_cue_lines(words, max_chars_per_line)))
        i += words_per_cue
    return cues


def _clean_upper_word(word: str) -> str:
    return re.sub(r"[^A-ZÁÉÍÓÚÑÜ0-9]", "", word.upper())


def _chunk_words_for_readability(
    timings: list[WordTiming],
    words_per_cue: int = 6,
    max_chars_per_line: int = 22,
    min_cue_seconds: float = 1.65,
) -> list[list[WordTiming]]:
    """Group words into natural, comfortable-to-read 2-line phrases (~1.7-2.8s dwell time)."""
    if not timings:
        return []

    max_total_chars = max(24, max_chars_per_line * 2)
    hard_max_words = max(words_per_cue + 1, 7)
    chunks: list[list[WordTiming]] = []
    buf: list[WordTiming] = []

    def _buf_chars(items: list[WordTiming]) -> int:
        return sum(len(w.text) for w in items) + max(0, len(items) - 1)

    i = 0
    while i < len(timings):
        wt = timings[i]
        buf.append(wt)
        i += 1

        dur = buf[-1].end - buf[0].start
        chars = _buf_chars(buf)
        raw_txt = wt.text.strip()
        is_strong_punct = raw_txt.endswith((".", "?", "!", ";", "…"))
        is_comma = raw_txt.endswith((",", ":"))

        next_wt = timings[i] if i < len(timings) else None
        next_would_overflow = (
            next_wt is not None
            and (len(buf) + 1 > hard_max_words or chars + 1 + len(next_wt.text) > max_total_chars)
        )

        should_flush = False
        if next_wt is None:
            should_flush = True
        elif is_strong_punct and len(buf) >= 3 and dur >= 1.10:
            should_flush = True
        elif is_comma and len(buf) >= 4 and dur >= 1.45:
            should_flush = True
        elif next_would_overflow:
            should_flush = True
        elif len(buf) >= words_per_cue and dur >= min_cue_seconds:
            if _clean_upper_word(raw_txt) not in TRAILING_CONNECTORS:
                should_flush = True

        if should_flush:
            # Avoid leaving a dangling connector ('DE', 'EN', 'LA', 'QUE') alone at the end of a cue
            if (
                next_wt is not None
                and len(buf) >= 4
                and not is_strong_punct
                and not is_comma
                and _clean_upper_word(buf[-1].text) in TRAILING_CONNECTORS
            ):
                buf.pop()
                i -= 1
            chunks.append(buf)
            buf = []

    # Merge a tiny 1-2 word tail into the preceding chunk if it fits cleanly
    if len(chunks) >= 2 and len(chunks[-1]) <= 2:
        prev = chunks[-2]
        tail = chunks[-1]
        if (
            not prev[-1].text.strip().endswith((".", "?", "!"))
            and len(prev) + len(tail) <= hard_max_words + 1
            and _buf_chars(prev + tail) <= max_total_chars + 8
        ):
            chunks[-2] = prev + tail
            chunks.pop()

    return chunks


def _balance_two_lines(raw_words: list[str], max_chars_per_line: int) -> list[list[int]]:
    """Split word indices into 1 or 2 visually balanced lines."""
    total_len = sum(len(w) for w in raw_words) + max(0, len(raw_words) - 1)
    if total_len <= max_chars_per_line or len(raw_words) <= 1:
        return [list(range(len(raw_words)))]

    best_split = 1
    best_score = 10**9
    for split in range(1, len(raw_words)):
        l1 = sum(len(w) for w in raw_words[:split]) + (split - 1)
        l2 = sum(len(w) for w in raw_words[split:]) + (len(raw_words) - split - 1)
        overflow = max(0, l1 - max_chars_per_line) + max(0, l2 - max_chars_per_line)
        score = overflow * 20 + abs(l1 - l2)
        if score < best_score:
            best_score = score
            best_split = split
    return [list(range(0, best_split)), list(range(best_split, len(raw_words)))]


def group_words_progressive(
    timings: list[WordTiming],
    words_per_cue: int = 6,
    max_chars_per_line: int = 22,
    min_cue_seconds: float = 1.65,
) -> list[tuple[float, float, str]]:
    """Build comfortable, non-overlapping progressive ASS cues (~1.8-2.8s stable 2-line phrases)."""
    chunks = _chunk_words_for_readability(
        timings,
        words_per_cue=words_per_cue,
        max_chars_per_line=max_chars_per_line,
        min_cue_seconds=min_cue_seconds,
    )
    cues: list[tuple[float, float, str]] = []
    for c_idx, chunk in enumerate(chunks):
        raw_words = [w.text.upper().replace("{", "(").replace("}", ")") for w in chunk]
        line_indices = _balance_two_lines(raw_words, max_chars_per_line)
        next_chunk_start = chunks[c_idx + 1][0].start if c_idx + 1 < len(chunks) else None

        for active_wi, wt in enumerate(chunk):
            start = wt.start
            if active_wi + 1 < len(chunk):
                end = max(start + 0.05, chunk[active_wi + 1].start)
            else:
                desired_end = max(start + 0.22, wt.end + 0.18)
                if next_chunk_start is not None:
                    end = min(desired_end, max(start + 0.05, next_chunk_start - 0.02))
                else:
                    end = desired_end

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
                        parts.append(f"{ASS_UPCOMING}{w_txt}{ASS_WHITE}")
                rendered_lines.append(" ".join(parts))
            cues.append((start, end, "\\N".join(rendered_lines)))
    return cues


def highlight_ass_cue(text: str) -> str:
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
            all_tokens.append(((100 if has_digit else 0) + len(clean), li, word, wi))
    if not all_tokens:
        return safe
    all_tokens.sort(key=lambda item: (-item[0], item[1], item[3]))
    chosen = {(li, wi) for _, li, _, wi in all_tokens[:2]}
    out_lines: list[str] = []
    for li, line in enumerate(lines):
        out_lines.append(
            " ".join(
                f"{ASS_YELLOW}{w}{ASS_WHITE}" if (li, wi) in chosen else w
                for wi, w in enumerate(line.split())
            )
        )
    return "\\N".join(out_lines)


def build_ass_subtitles(
    cues: list[tuple[float, float, str]],
    ass_path: Path,
    width: int = 1080,
    height: int = 1920,
    visual_style: str = "cinematic",
    already_styled: bool = False,
) -> Path:
    """Write crisp ASS subtitles inside the universal vertical UI safe zone (clear of search bar & descriptions)."""
    is_landscape = width > height
    if is_landscape:
        fontsize, margin_l, margin_r, margin_v, alignment = 48, 130, 130, 85, 2
    elif visual_style == "atlas":
        fontsize, margin_l, margin_r, margin_v, alignment = 44, 86, 112, 455, 2
    else:
        fontsize, margin_l, margin_r, margin_v, alignment = 47, 86, 112, 470, 2

    header = (
        "[Script Info]\n"
        "ScriptType: v4.00+\n"
        f"PlayResX: {width}\n"
        f"PlayResY: {height}\n"
        "WrapStyle: 0\n"
        "ScaledBorderAndShadow: yes\n\n"
        "[V4+ Styles]\n"
        "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, "
        "BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, "
        "BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding\n"
        f"Style: ModernDoc,DejaVu Sans,{fontsize},&H00FFFFFF,&H0047D4FF,&H00000000,&H96000000,"
        f"-1,0,0,0,100,100,0,0,1,5,2,{alignment},{margin_l},{margin_r},{margin_v},1\n\n"
        "[Events]\n"
        "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n"
    )
    events = []
    for start, end, text in cues:
        styled = text if already_styled else highlight_ass_cue(text)
        events.append(f"Dialogue: 0,{format_ass_time(start)},{format_ass_time(end)},ModernDoc,,0,0,0,,{styled}")

    out_ass = ass_path
    out_ass.parent.mkdir(parents=True, exist_ok=True)
    out_ass.write_text(header + "\n".join(events) + "\n", encoding="utf-8")
    return out_ass
