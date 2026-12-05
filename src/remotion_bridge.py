"""Python -> Remotion bridge for bot-paranormalV2 (Atlas animated motion-graphics pilot with FFmpeg fallback)."""

from __future__ import annotations

import json
import math
import os
import shutil
import subprocess
from pathlib import Path
from typing import Any

from .atlas_gfx import build_atlas_map_plate
from .config import Config
from .editor_ffmpeg import has_audio_stream, pick_background_music
from .tts_engine import WordTiming, _balance_two_lines, _chunk_words_for_readability, get_audio_duration


def remotion_studio_dir(config: Config) -> Path:
    return config.base_dir / "studio_remotion"


def is_remotion_available(config: Config) -> bool:
    """Return True when Node.js/npx and studio_remotion dependencies are installed and ready."""
    studio = remotion_studio_dir(config)
    if not (studio / "package.json").is_file():
        return False
    if not (studio / "node_modules" / "remotion").exists():
        return False
    if not (studio / "node_modules" / "@remotion" / "media").exists():
        return False
    return bool(shutil.which("npx") or shutil.which("npx.cmd"))


def should_use_remotion_for_atlas(config: Config) -> bool:
    if config.visual_style != "atlas":
        return False
    engine = (config.render_engine or "auto").strip().lower()
    if engine == "ffmpeg":
        return False
    if engine in {"remotion", "auto"}:
        return is_remotion_available(config)
    return False


def _format_coords_text(coords: tuple[float, float] | None) -> str:
    if coords is None:
        return "ARCHIVO GEOGRÁFICO"
    lat, lon = coords
    return f"{abs(lat):.1f}°{'N' if lat >= 0 else 'S'} · {abs(lon):.1f}°{'E' if lon >= 0 else 'W'}"


def _build_remotion_caption_chunks(
    timings: list[WordTiming],
    is_long: bool,
) -> list[dict[str, Any]]:
    max_chars = 32 if is_long else 22
    words_per_cue = 7 if is_long else 6
    min_sec = 1.8 if is_long else 1.65
    chunks = _chunk_words_for_readability(
        timings,
        words_per_cue=words_per_cue,
        max_chars_per_line=max_chars,
        min_cue_seconds=min_sec,
    )
    out: list[dict[str, Any]] = []
    for chunk in chunks:
        raw_words = [w.text.upper() for w in chunk]
        lines = _balance_two_lines(raw_words, max_chars)
        out.append(
            {
                "startSec": round(chunk[0].start, 3),
                "endSec": round(chunk[-1].end, 3),
                "words": [
                    {
                        "text": w.text,
                        "startSec": round(w.start, 3),
                        "endSec": round(w.end, 3),
                    }
                    for w in chunk
                ],
                "lines": lines,
            }
        )
    return out


def prepare_remotion_atlas_bundle(
    script_data: dict[str, Any],
    scene_assets: list[dict[str, Any]],
    thumb_path: Path | None,
    config: Config,
    allow_network: bool = True,
) -> tuple[Path, dict[str, Any], float]:
    """Copy run assets into studio_remotion/public/run/ and write render_props.json."""
    studio = remotion_studio_dir(config)
    run_public = studio / "public" / "run"
    if run_public.exists():
        shutil.rmtree(run_public, ignore_errors=True)
    run_public.mkdir(parents=True, exist_ok=True)

    loc_q = str(script_data.get("ubicacion_lugar") or script_data.get("topic") or "")
    loc_lbl = str(script_data.get("ubicacion_etiqueta") or loc_q).upper()[:24]
    plate_file, coords, pin_x_pct, pin_y_pct = build_atlas_map_plate(
        loc_q, run_public / "atlas_map_plate.jpg", config, allow_network=allow_network
    )

    cover_rel = ""
    cover_frames = 0
    if not config.is_long and thumb_path is not None and thumb_path.exists():
        dst_cover = run_public / "cover.jpg"
        shutil.copy2(thumb_path, dst_cover)
        cover_rel = "run/cover.jpg"
        cover_frames = max(1, round(0.25 * config.fps))

    music_path = pick_background_music(config)
    music_rel = ""
    if music_path is not None and music_path.exists():
        dst_music = run_public / f"bgm{music_path.suffix.lower()}"
        shutil.copy2(music_path, dst_music)
        music_rel = f"run/{dst_music.name}"

    cursor_frame = cover_frames
    remotion_scenes: list[dict[str, Any]] = []
    for item in scene_assets:
        idx = int(item["index"])
        dur_sec = float(item["duration"])
        dur_frames = max(config.fps, math.ceil(dur_sec * config.fps))

        audio_src_path: Path = item["audio_path"]
        dst_audio = run_public / f"audio_{idx:02d}{audio_src_path.suffix.lower() or '.mp3'}"
        shutil.copy2(audio_src_path, dst_audio)

        media_rel = ""
        is_video = False
        keep_video_audio = False
        media_path: Path | None = item.get("media_path")
        if media_path is not None and media_path.exists():
            ext = media_path.suffix.lower()
            is_video = ext in {".mp4", ".mov", ".webm"}
            dst_media = run_public / f"media_{idx:02d}{ext}"
            shutil.copy2(media_path, dst_media)
            media_rel = f"run/{dst_media.name}"
            if is_video and config.keep_veo_ambient_audio:
                try:
                    keep_video_audio = has_audio_stream(media_path)
                except Exception:
                    keep_video_audio = False

        remotion_scenes.append(
            {
                "index": idx,
                "startFrame": cursor_frame,
                "durationInFrames": dur_frames,
                "headline": str(item.get("headline") or ""),
                "subtitle": str(item.get("subtitle") or ""),
                "audioSrc": f"run/{dst_audio.name}",
                "mediaSrc": media_rel,
                "isVideo": is_video,
                "keepVideoAudio": keep_video_audio,
                "isFullBleedHook": bool(item.get("is_full_bleed_hook")),
                "isComparisonCard": bool(item.get("is_comparison")),
                "captions": _build_remotion_caption_chunks(item.get("timings") or [], config.is_long),
            }
        )
        cursor_frame += dur_frames

    outro_sec = 5.0 if config.is_long else 2.0
    outro_frames = max(config.fps, round(outro_sec * config.fps))
    total_frames = cursor_frame + outro_frames
    total_sec = total_frames / float(config.fps)

    comp_raw = script_data.get("comparativa") or {}
    props: dict[str, Any] = {
        "width": config.width,
        "height": config.height,
        "fps": config.fps,
        "totalDurationInFrames": total_frames,
        "videoFormat": "long" if config.is_long else "short",
        "narrativeTone": "mistico" if config.narrative_tone == "mistico" else "tecnico",
        "watermarkText": config.watermark_text,
        "title": str(script_data.get("titulo") or ""),
        "locationLabel": loc_lbl,
        "coordText": _format_coords_text(coords),
        "mapPlateSrc": f"run/{plate_file.name}",
        "pinXPct": pin_x_pct,
        "pinYPct": pin_y_pct,
        "coverImageSrc": cover_rel,
        "coverDurationInFrames": cover_frames,
        "outroDurationInFrames": outro_frames,
        "bgMusicSrc": music_rel,
        "comparativa": {
            "tituloIzq": str(comp_raw.get("titulo_izq") or "EVIDENCIA DOCUMENTADA"),
            "textoIzq": str(comp_raw.get("texto_izq") or "Registros históricos y hechos verificables del caso."),
            "tituloDer": str(comp_raw.get("titulo_der") or "INCÓGNITA ABIERTA"),
            "textoDer": str(comp_raw.get("texto_der") or "Elementos clave que mantienen vivo el misterio."),
        },
        "scenes": remotion_scenes,
    }

    props_path = studio / "render_props.json"
    props_path.write_text(json.dumps(props, ensure_ascii=False, indent=2), encoding="utf-8")
    return props_path, props, total_sec


def render_atlas_with_remotion(
    script_data: dict[str, Any],
    scene_assets: list[dict[str, Any]],
    thumb_path: Path | None,
    out_video: Path,
    config: Config,
) -> tuple[Path, Path, float]:
    """Render animated Atlas documentary via Remotion CLI and produce Telegram-ready preview."""
    studio = remotion_studio_dir(config)
    props_path, _, expected_dur = prepare_remotion_atlas_bundle(
        script_data, scene_assets, thumb_path, config, allow_network=True
    )

    out_video.parent.mkdir(parents=True, exist_ok=True)
    npx_bin = shutil.which("npx") or shutil.which("npx.cmd") or "npx"
    cmd = [
        npx_bin,
        "remotion",
        "render",
        "src/index.ts",
        "AtlasDocumentary",
        str(out_video.resolve()),
        f"--props=./{props_path.name}",
        "--codec=h264",
        "--crf=20",
        "--pixel-format=yuv420p",
        "--concurrency=50%",
    ]
    lic_key = os.getenv("REMOTION_LICENSE_KEY", "").strip()
    if lic_key:
        cmd.append(f"--license-key={lic_key}")

    print("⚛️ Renderizando Atlas animado con Remotion (mapa animado + tarjetas spring + subtítulos cinéticos)...")
    res = subprocess.run(cmd, cwd=str(studio), stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    if res.returncode != 0 or not out_video.exists() or out_video.stat().st_size < 50_000:
        full_log = (res.stdout or "").strip()
        if full_log:
            print("📋 Diagnóstico completo de Remotion:")
            print(full_log[-3500:])
        err_lines = [
            ln.strip()
            for ln in full_log.splitlines()
            if any(tok in ln for tok in ("Error", "TypeError", "RangeError", "An error occurred", "failed"))
        ]
        summary = " | ".join(err_lines[:4]) if err_lines else full_log[-600:]
        raise RuntimeError(f"Remotion render falló (exit {res.returncode}): {summary[:600]}")

    final_dur = expected_dur
    try:
        final_dur = get_audio_duration(out_video)
    except Exception:
        pass

    preview_path = out_video.with_name("preview.mp4")
    if out_video.stat().st_size <= 45 * 1024 * 1024:
        shutil.copy2(out_video, preview_path)
    else:
        scale_h = 720 if config.is_long else 1280
        subprocess.run(
            [
                "ffmpeg", "-y", "-i", str(out_video),
                "-vf", f"scale=-2:{scale_h}",
                "-c:v", "libx264", "-preset", "veryfast", "-crf", "26",
                "-c:a", "aac", "-b:a", "96k", "-movflags", "+faststart",
                str(preview_path),
            ],
            check=True,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
    return out_video, preview_path, final_dur
