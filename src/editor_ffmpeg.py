"""FFmpeg video assembly: fast Ken Burns crop, ASS subs, watermark, outro, preview."""

from __future__ import annotations

import math
import random
import shutil
import subprocess
from pathlib import Path

from .branding import generate_watermark_png
from .config import Config
from .tts_subs import get_audio_duration


def _run_ffmpeg(cmd: list[str], label: str) -> None:
    res = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    if res.returncode != 0:
        raise RuntimeError(f"FFmpeg falló en {label}: {res.stderr[-600:]}")


def escape_ffmpeg_path(path: Path) -> str:
    """Escape a path for FFmpeg filter arguments (safe across Windows and Linux)."""
    raw = str(path.resolve()).replace("\\", "/")
    if len(raw) >= 2 and raw[1] == ":":
        raw = raw[0] + "\\:" + raw[2:]
    return raw.replace("'", "\\'")


def render_scene_clip(
    image_path: Path,
    audio_path: Path,
    duration: float,
    out_clip: Path,
    scene_index: int,
    config: Config,
) -> tuple[Path, float]:
    """Render one scene clip with fast smooth pan and frame-exact PCM audio."""
    exact_frames = max(24, math.ceil(duration * config.fps))
    exact_dur = exact_frames / config.fps

    # Scale slightly oversize (even dimensions) and pan with crop for fast CPU rendering
    overscan_w = (int(config.width * 1.08) // 2) * 2
    overscan_h = (int(config.height * 1.08) // 2) * 2
    scale_flag = "lanczos" if config.visual_style == "real" else "neighbor"

    if scene_index % 2 == 0:
        x_expr = f"(iw-{config.width})*t/{exact_dur:.4f}"
        y_expr = f"(ih-{config.height})*0.5"
    else:
        x_expr = f"(iw-{config.width})*(1-t/{exact_dur:.4f})"
        y_expr = f"(ih-{config.height})*0.5*(1+sin(t*0.5))"

    vf = (
        f"scale={overscan_w}:{overscan_h}:flags={scale_flag},"
        f"crop={config.width}:{config.height}:x='{x_expr}':y='{y_expr}',"
        "format=yuv420p"
    )
    af = f"aresample=44100,apad,atrim=0:{exact_dur:.6f}"

    cmd = [
        "ffmpeg",
        "-y",
        "-loop",
        "1",
        "-framerate",
        str(config.fps),
        "-t",
        f"{exact_dur:.6f}",
        "-i",
        str(image_path),
        "-i",
        str(audio_path),
        "-vf",
        vf,
        "-af",
        af,
        "-c:v",
        "libx264",
        "-preset",
        "ultrafast",
        "-crf",
        "17",
        "-c:a",
        "pcm_s16le",
        "-ar",
        "44100",
        "-ac",
        "2",
        "-t",
        f"{exact_dur:.6f}",
        str(out_clip),
    ]
    _run_ffmpeg(cmd, f"escena {scene_index + 1}")
    return out_clip, exact_dur


def pick_background_music(config: Config) -> Path | None:
    if not config.assets_music_dir.exists():
        return None
    tracks = [
        p
        for p in config.assets_music_dir.iterdir()
        if p.is_file() and p.suffix.lower() in {".mp3", ".wav", ".ogg", ".m4a"}
    ]
    return random.choice(tracks) if tracks else None


def assemble_final_video(
    scene_clips: list[Path],
    ass_path: Path,
    out_video: Path,
    config: Config,
    total_duration: float | None = None,
) -> tuple[Path, Path, float]:
    """Concatenate scenes, burn ASS subs, overlay watermark, mix music, build Telegram preview."""
    if shutil.which("ffmpeg") is None:
        raise RuntimeError("FFmpeg no está instalado o no está en el PATH.")
    if not scene_clips:
        raise ValueError("No hay clips de escena para ensamblar.")

    if total_duration is None:
        total_duration = sum(get_audio_duration(c) for c in scene_clips)

    concat_file = config.temp_dir / "concat_scenes.txt"
    concat_lines = [f"file '{clip.resolve().as_posix()}'" for clip in scene_clips]
    concat_file.write_text("\n".join(concat_lines) + "\n", encoding="utf-8")

    raw_concat = config.temp_dir / "raw_concat.mkv"
    print("🎞️ Uniendo escenas y outro...")
    _run_ffmpeg(
        [
            "ffmpeg",
            "-y",
            "-f",
            "concat",
            "-safe",
            "0",
            "-i",
            str(concat_file),
            "-c",
            "copy",
            str(raw_concat),
        ],
        "concatenación",
    )

    speed_factor = 1.0
    if not config.is_long and total_duration > config.max_seconds:
        speed_factor = min(1.35, total_duration / config.max_seconds)
        print(
            f"⏱️ Duración {total_duration:.1f}s > {config.max_seconds}s; "
            f"ajustando ritmo x{speed_factor:.2f} para YouTube Shorts."
        )

    effective_dur = total_duration / speed_factor
    music_track = pick_background_music(config)

    watermark_path = generate_watermark_png(
        config.watermark_text, config.temp_dir / "watermark.png"
    )

    # Inputs: [0]=raw_concat, [1]=watermark.png, [2]=music or drone
    cmd: list[str] = ["ffmpeg", "-y", "-i", str(raw_concat), "-i", str(watermark_path)]
    if music_track is not None:
        cmd.extend(["-stream_loop", "-1", "-i", str(music_track)])
        music_filter = "[2:a]aresample=44100,volume=0.18[bg];"
    else:
        drone_expr = (
            "0.04*sin(2*PI*55*t)+0.025*sin(2*PI*110*t)+"
            "0.02*sin(2*PI*82.4*t)+0.012*sin(2*PI*164.8*t)"
        )
        cmd.extend(["-f", "lavfi", "-i", f"aevalsrc='{drone_expr}':d={effective_dur + 1:.2f}"])
        music_filter = "[2:a]aresample=44100,volume=0.45[bg];"

    ass_escaped = escape_ffmpeg_path(ass_path)
    video_chain = [f"[0:v]ass='{ass_escaped}'"]
    if speed_factor > 1.0:
        video_chain.append(f"setpts=PTS/{speed_factor:.4f}")
        video_chain.append(f"fps={config.fps}")
        voice_filter = f"[0:a]atempo={speed_factor:.4f}[voice];"
    else:
        voice_filter = "[0:a]anull[voice];"

    margin_wm = 36
    filter_complex = (
        f"{','.join(video_chain)}[vsub];"
        f"[vsub][1:v]overlay=W-w-{margin_wm}:{margin_wm}[vout];"
        f"{voice_filter}"
        f"{music_filter}"
        f"[voice][bg]amix=inputs=2:duration=first:normalize=0[aout]"
    )

    out_video.parent.mkdir(parents=True, exist_ok=True)
    cmd.extend([
        "-filter_complex",
        filter_complex,
        "-map",
        "[vout]",
        "-map",
        "[aout]",
        "-c:v",
        "libx264",
        "-preset",
        "veryfast",
        "-crf",
        "21",
        "-c:a",
        "aac",
        "-b:a",
        "128k",
        "-shortest",
        str(out_video),
    ])

    print("🔥 Renderizando video final con subtítulos, marca de agua y música...")
    _run_ffmpeg(cmd, "edición final")
    final_duration = get_audio_duration(out_video)

    preview_video = out_video.with_name("preview.mp4")
    size_mb = out_video.stat().st_size / (1024 * 1024)
    if size_mb > config.telegram_max_video_mb:
        print("📦 Comprimiendo vista previa (<47 MB) para Telegram...")
        scale_expr = "scale=854:-2" if config.is_long else "scale=720:-2"
        _run_ffmpeg(
            [
                "ffmpeg",
                "-y",
                "-i",
                str(out_video),
                "-vf",
                scale_expr,
                "-c:v",
                "libx264",
                "-preset",
                "veryfast",
                "-crf",
                "29",
                "-c:a",
                "aac",
                "-b:a",
                "96k",
                str(preview_video),
            ],
            "compresión preview Telegram",
        )
        # If long video compressed is still > 47 MB, trim preview excerpt to 75s
        if preview_video.stat().st_size / (1024 * 1024) > config.telegram_max_video_mb:
            excerpt = out_video.with_name("preview_excerpt.mp4")
            _run_ffmpeg(
                [
                    "ffmpeg", "-y", "-i", str(preview_video),
                    "-t", "75", "-c", "copy", str(excerpt),
                ],
                "recorte preview Telegram",
            )
            shutil.move(str(excerpt), str(preview_video))
    else:
        shutil.copy2(out_video, preview_video)

    return out_video, preview_video, final_duration
