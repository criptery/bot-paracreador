"""Python -> Remotion bridge for bot-paranormalV2 (Atlas animated motion-graphics pilot with FFmpeg fallback)."""

from __future__ import annotations

import json
import math
import os
import shutil
import subprocess
from pathlib import Path
from typing import Any

from .atlas_gfx import build_atlas_dual_plates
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
    return bool(shutil.which("npx") or shutil.which("npx.cmd"))


REMOTION_STYLES = {"atlas", "cinematic", "real", "retro16", "pokemon"}


def should_use_remotion(config: Config) -> bool:
    """Return True when Remotion should render the active V2 visual style."""
    if config.visual_style not in REMOTION_STYLES:
        return False
    engine = (config.render_engine or "auto").strip().lower()
    if engine == "ffmpeg":
        return False
    if engine in {"remotion", "auto"}:
        return is_remotion_available(config)
    return False


def should_use_remotion_for_atlas(config: Config) -> bool:
    if config.visual_style != "atlas":
        return False
    return should_use_remotion(config)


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


def prepare_remotion_bundle(
    script_data: dict[str, Any],
    scene_assets: list[dict[str, Any]],
    thumb_path: Path | None,
    config: Config,
    allow_network: bool = True,
) -> tuple[Path, dict[str, Any], float]:
    """Copy run assets into studio_remotion/public/run/ and write render_props.json for any V2 style."""
    studio = remotion_studio_dir(config)
    run_public = studio / "public" / "run"
    if run_public.exists():
        shutil.rmtree(run_public, ignore_errors=True)
    run_public.mkdir(parents=True, exist_ok=True)

    loc_q = str(script_data.get("ubicacion_lugar") or script_data.get("topic") or "")
    loc_lbl = str(script_data.get("ubicacion_etiqueta") or loc_q).upper()[:30]
    epoca_txt = str(script_data.get("epoca_o_dato") or "").strip()[:36]

    macro_rel = ""
    detail_rel = ""
    coords: tuple[float, float] | None = None
    pin_x_pct = 0.24 if config.is_long else 0.50
    pin_y_pct = 0.55 if config.is_long else 0.24
    macro_z, detail_z = 4, 10

    if config.visual_style == "atlas":
        macro_file, detail_file, coords, pin_x_pct, pin_y_pct, macro_z, detail_z = build_atlas_dual_plates(
            loc_q,
            run_public / "atlas_map_macro.jpg",
            run_public / "atlas_map_detail.jpg",
            config,
            allow_network=allow_network,
        )
        macro_rel = f"run/{macro_file.name}"
        detail_rel = f"run/{detail_file.name}"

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
    total_scenes_cnt = len(scene_assets)
    act_sfx_indices = (
        {1, 5, 9, 13}
        if config.is_long
        else {1, max(2, (total_scenes_cnt // 2) + 1)}
    )
    for item in scene_assets:
        idx = int(item["index"])
        dur_sec = float(item["duration"])
        dur_frames = max(config.fps, math.ceil(dur_sec * config.fps))

        audio_src_path: Path = item["audio_path"]
        dst_audio = run_public / f"audio_{idx:02d}{audio_src_path.suffix.lower() or '.mp3'}"
        shutil.copy2(audio_src_path, dst_audio)
        # Inject crisp 0.70s sub-bass whoosh at t=0s (Scene 1) and subtle act-transition boom on act boundaries
        if idx in act_sfx_indices:
            try:
                is_hook_sfx = idx == 1
                noise_amp = "0.35" if is_hook_sfx else "0.20"
                boom_vol = "0.28" if is_hook_sfx else "0.18"
                boom_freq = "58" if is_hook_sfx else "50"
                sfx_out = run_public / f"audio_{idx:02d}_sfx{dst_audio.suffix}"
                sfx_cmd = [
                    "ffmpeg", "-y",
                    "-i", str(dst_audio),
                    "-f", "lavfi", "-t", "0.75",
                    "-i", f"anoisesrc=color=pink:r=44100:a={noise_amp},bandpass=f=480:w=2.0,afade=t=in:st=0:d=0.18,afade=t=out:st=0.22:d=0.50",
                    "-f", "lavfi", "-t", "0.55",
                    "-i", f"sine=frequency={boom_freq}:sample_rate=44100,afade=t=in:st=0:d=0.04,afade=t=out:st=0.10:d=0.45,volume={boom_vol}",
                    "-filter_complex", "[1:a][2:a]amix=inputs=2:duration=longest:normalize=0[sfx];[0:a][sfx]amix=inputs=2:duration=first:normalize=0[out]",
                    "-map", "[out]",
                    "-c:a", "libmp3lame" if dst_audio.suffix.lower() == ".mp3" else "aac",
                    "-b:a", "192k",
                    str(sfx_out),
                ]
                res_sfx = subprocess.run(sfx_cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, timeout=30)
                if res_sfx.returncode == 0 and sfx_out.exists() and sfx_out.stat().st_size > 2000:
                    sfx_out.replace(dst_audio)
            except Exception:
                pass

        media_rel = ""
        is_video = False
        keep_video_audio = False
        is_landscape_photo = False
        is_context_map = False
        media_path: Path | None = item.get("media_path")
        if media_path is not None and media_path.exists():
            ext = media_path.suffix.lower()
            is_video = ext in {".mp4", ".mov", ".webm"}
            is_context_map = media_path.name.startswith("map_ctx_")
            chosen_src = media_path
            if (
                not is_video
                and not is_context_map
                and not bool(item.get("is_full_bleed_hook"))
                and config.visual_style in {"atlas", "cinematic", "real"}
            ):
                orig_cand = media_path.with_suffix(".orig.jpg")
                if orig_cand.is_file():
                    chosen_src = orig_cand
                    is_landscape_photo = True
            dst_media = run_public / f"media_{idx:02d}{chosen_src.suffix.lower()}"
            shutil.copy2(chosen_src, dst_media)
            media_rel = f"run/{dst_media.name}"
            if is_video and config.keep_veo_ambient_audio:
                try:
                    keep_video_audio = has_audio_stream(media_path)
                except Exception:
                    keep_video_audio = False

        secondary_rel = ""
        sec_path: Path | None = item.get("secondary_media_path")
        if sec_path is not None and sec_path.exists() and not is_video:
            dst_sec = run_public / f"media_{idx:02d}_b{sec_path.suffix.lower() or '.jpg'}"
            shutil.copy2(sec_path, dst_sec)
            secondary_rel = f"run/{dst_sec.name}"

        scene_payload: dict[str, Any] = {
                "index": idx,
                "startFrame": cursor_frame,
                "durationInFrames": dur_frames,
                "headline": str(item.get("headline") or ""),
                "subtitle": str(item.get("subtitle") or ""),
                "audioSrc": f"run/{dst_audio.name}",
                "mediaSrc": media_rel,
                "secondaryMediaSrc": secondary_rel,
                "isVideo": is_video,
                "keepVideoAudio": keep_video_audio,
                "isFullBleedHook": bool(item.get("is_full_bleed_hook")),
                "isComparisonCard": bool(item.get("is_comparison")),
                "isLandscapePhoto": is_landscape_photo,
                "isContextMap": is_context_map,
                "captions": _build_remotion_caption_chunks(item.get("timings") or [], config.is_long),
        }
        if isinstance(item.get("country_map"), dict) and item["country_map"].get("borderSvgPaths"):
            scene_payload["countryMap"] = item["country_map"]
        remotion_scenes.append(scene_payload)
        cursor_frame += dur_frames

    outro_sec = 5.0 if config.is_long else (0.0 if config.is_micro else 0.8)
    outro_frames = 0 if outro_sec <= 0 else max(config.fps // 2, round(outro_sec * config.fps))
    total_frames = cursor_frame + outro_frames
    total_sec = total_frames / float(config.fps)

    comp_raw = script_data.get("comparativa") or {}
    style_safe = config.visual_style if config.visual_style in REMOTION_STYLES else "cinematic"
    props: dict[str, Any] = {
        "width": config.width,
        "height": config.height,
        "fps": config.fps,
        "totalDurationInFrames": total_frames,
        "videoFormat": "long" if config.is_long else "short",
        "visualStyle": style_safe,
        "narrativeTone": "mistico" if config.narrative_tone == "mistico" else "tecnico",
        "watermarkText": config.watermark_text,
        "title": str(script_data.get("titulo") or ""),
        "locationLabel": loc_lbl,
        "epocaText": epoca_txt,
        "coordText": _format_coords_text(coords),
        "macroMapPlateSrc": macro_rel,
        "mapPlateSrc": detail_rel,
        "macroZoom": macro_z,
        "detailZoom": detail_z,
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


def prepare_remotion_atlas_bundle(
    script_data: dict[str, Any],
    scene_assets: list[dict[str, Any]],
    thumb_path: Path | None,
    config: Config,
    allow_network: bool = True,
) -> tuple[Path, dict[str, Any], float]:
    return prepare_remotion_bundle(script_data, scene_assets, thumb_path, config, allow_network=allow_network)


def render_with_remotion(
    script_data: dict[str, Any],
    scene_assets: list[dict[str, Any]],
    thumb_path: Path | None,
    out_video: Path,
    config: Config,
) -> tuple[Path, Path, float]:
    """Render V2 documentary (any of the 5 visual styles + tone transitions) via Remotion CLI."""
    studio = remotion_studio_dir(config)
    props_path, _, expected_dur = prepare_remotion_bundle(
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

    print(
        f"⚛️ Renderizando documental '{config.visual_style}' (tono '{config.narrative_tone}') "
        "con Remotion (transiciones dinámicas + subtítulos cinéticos)..."
    )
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


def render_atlas_with_remotion(
    script_data: dict[str, Any],
    scene_assets: list[dict[str, Any]],
    thumb_path: Path | None,
    out_video: Path,
    config: Config,
) -> tuple[Path, Path, float]:
    return render_with_remotion(script_data, scene_assets, thumb_path, out_video, config)
