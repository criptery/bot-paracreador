"""FFmpeg video assembly: dual-visual xfade pacing, video clips, overlays, safe audio."""

from __future__ import annotations

import math
import random
import shutil
import subprocess
from pathlib import Path

from .animations import generate_atmosphere_loop, generate_dossier_badge_clip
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


def extract_frame_for_thumbnail(video_path: Path, out_image: Path) -> Path:
    """Extract a clean still frame from an MP4 clip for thumbnail generation."""
    _run_ffmpeg(
        [
            "ffmpeg", "-y", "-ss", "0.5", "-i", str(video_path),
            "-vframes", "1", "-q:v", "2", str(out_image),
        ],
        "extracción de frame para miniatura",
    )
    return out_image


def _input_and_filter_for_visual(
    visual_path: Path,
    dur: float,
    input_idx: int,
    pan_dir: int,
    config: Config,
) -> tuple[list[str], str]:
    """Return FFmpeg input flags and normalized video filter chain for image or MP4."""
    w, h, fps = config.width, config.height, config.fps
    is_video = visual_path.suffix.lower() in {".mp4", ".mov", ".webm"}
    overscan_w = (int(w * 1.08) // 2) * 2
    overscan_h = (int(h * 1.08) // 2) * 2

    if is_video:
        in_args = ["-stream_loop", "-1", "-t", f"{dur:.6f}", "-i", str(visual_path)]
        chain = (
            f"[{input_idx}:v]"
            f"scale={w}:{h}:force_original_aspect_ratio=increase:flags=lanczos,"
            f"crop={w}:{h},fps={fps},setsar=1,format=yuv420p"
        )
        return in_args, chain

    scale_flag = "lanczos" if config.visual_style == "real" else "neighbor"
    if pan_dir % 2 == 0:
        x_expr = f"(iw-{w})*t/{max(0.5, dur):.4f}"
        y_expr = f"(ih-{h})*0.5"
    else:
        x_expr = f"(iw-{w})*(1-t/{max(0.5, dur):.4f})"
        y_expr = f"(ih-{h})*0.5*(1+sin(t*0.5))"

    in_args = ["-loop", "1", "-framerate", str(fps), "-t", f"{dur:.6f}", "-i", str(visual_path)]
    chain = (
        f"[{input_idx}:v]"
        f"scale={overscan_w}:{overscan_h}:flags={scale_flag},"
        f"crop={w}:{h}:x='{x_expr}':y='{y_expr}',setsar=1,format=yuv420p"
    )
    return in_args, chain


def render_scene_clip(
    visual_paths: Path | list[Path],
    audio_path: Path,
    duration: float,
    out_clip: Path,
    scene_index: int,
    config: Config,
) -> tuple[Path, float]:
    """Render one scene clip (1 or 2 visuals with xfade) synced to PCM audio."""
    paths = [visual_paths] if isinstance(visual_paths, Path) else list(visual_paths)
    exact_frames = max(24, math.ceil(duration * config.fps))
    exact_dur = exact_frames / config.fps

    cmd: list[str] = ["ffmpeg", "-y"]
    if len(paths) >= 2 and exact_dur >= 2.0:
        xfade_dur = 0.4
        dur1 = round((exact_dur + xfade_dur) / 2.0, 4)
        dur2 = round(exact_dur + xfade_dur - dur1, 4)
        in1, f1 = _input_and_filter_for_visual(paths[0], dur1, 0, scene_index, config)
        in2, f2 = _input_and_filter_for_visual(paths[1], dur2, 1, scene_index + 1, config)
        cmd.extend(in1)
        cmd.extend(in2)
        audio_idx = 2
        offset = max(0.2, dur1 - xfade_dur)
        video_graph = (
            f"{f1}[v0];{f2}[v1];"
            f"[v0][v1]xfade=transition=fade:duration={xfade_dur}:offset={offset:.4f},format=yuv420p[vout];"
        )
    else:
        in1, f1 = _input_and_filter_for_visual(paths[0], exact_dur, 0, scene_index, config)
        cmd.extend(in1)
        audio_idx = 1
        video_graph = f"{f1}[vout];"

    cmd.extend(["-i", str(audio_path)])
    af = f"[{audio_idx}:a]aresample=44100,apad,atrim=0:{exact_dur:.6f}[aout]"
    cmd.extend([
        "-filter_complex",
        f"{video_graph}{af}",
        "-map",
        "[vout]",
        "-map",
        "[aout]",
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
    ])
    _run_ffmpeg(cmd, f"escena {scene_index + 1}")
    return out_clip, exact_dur


def pick_background_music(config: Config) -> Path | None:
    """Pick custom CC0 music from assets/music/{tone}/ or fallback assets/music/."""
    candidates: list[Path] = []
    tone_dir = config.assets_music_dir / config.narrative_tone
    for folder in (tone_dir, config.assets_music_dir):
        if folder.exists():
            candidates.extend(
                p for p in folder.iterdir()
                if p.is_file() and p.suffix.lower() in {".mp3", ".wav", ".ogg", ".m4a"}
            )
        if candidates:
            break
    return random.choice(candidates) if candidates else None


def _procedural_soundscape_expr(narrative_tone: str) -> str:
    """Generate unique evolving anti-Content-ID ambient soundscape per tone."""
    jitter = random.uniform(0.6, 1.4)
    if narrative_tone == "mistico":
        # Warm evolving fifth-interval shimmer that shifts slowly over time
        return (
            f"0.030*sin(2*PI*(108+{jitter:.2f}*sin(0.17*t))*t)+"
            "0.022*sin(2*PI*(162+0.5*cos(0.11*t))*t)+"
            "0.015*sin(2*PI*(216+0.4*sin(0.23*t))*t)*(0.6+0.4*sin(0.31*t))"
        )
    # Technical investigative soft pulse + subtle low drift
    return (
        f"0.028*sin(2*PI*(62+{jitter:.2f}*sin(0.13*t))*t)+"
        "0.018*sin(2*PI*(93+0.3*cos(0.19*t))*t)*(0.55+0.45*sin(1.4*t))+"
        "0.010*sin(2*PI*124*t)*sin(0.27*t)"
    )


def assemble_final_video(
    scene_clips: list[Path],
    ass_path: Path,
    out_video: Path,
    config: Config,
    total_duration: float | None = None,
    dossier_title: str = "",
) -> tuple[Path, Path, float]:
    """Concatenate scenes, composite 2D animations/overlays, burn ASS subs, watermark, audio."""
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
            "ffmpeg", "-y", "-f", "concat", "-safe", "0",
            "-i", str(concat_file), "-c", "copy", str(raw_concat),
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
    print("✨ Generando capa animada de atmósfera...")
    atmo_path = generate_atmosphere_loop(config.temp_dir / "atmosphere.mp4", config)

    cmd: list[str] = ["ffmpeg", "-y", "-i", str(raw_concat), "-i", str(watermark_path)]
    if music_track is not None:
        cmd.extend(["-stream_loop", "-1", "-i", str(music_track)])
        music_filter = "[2:a]aresample=44100,volume=0.16[bg];"
    else:
        expr = _procedural_soundscape_expr(config.narrative_tone)
        cmd.extend(["-f", "lavfi", "-i", f"aevalsrc='{expr}':d={effective_dur + 1:.2f}"])
        music_filter = "[2:a]aresample=44100,volume=0.38[bg];"

    cmd.extend(["-stream_loop", "-1", "-i", str(atmo_path)])
    has_dossier = bool(dossier_title.strip())
    if has_dossier:
        dossier_path = generate_dossier_badge_clip(
            dossier_title, config.temp_dir / "dossier.mp4", config, duration=4.5
        )
        cmd.extend(["-i", str(dossier_path)])

    ass_escaped = escape_ffmpeg_path(ass_path)
    grade = (
        "eq=saturation=1.10:gamma=1.03,vignette=PI/4"
        if config.narrative_tone == "mistico"
        else "vignette=PI/5"
    )

    atmo_filter = (
        f"[3:v]scale={config.width}:{config.height},"
        "colorkey=0x000000:0.10:0.18,format=yuva420p,colorchannelmixer=aa=0.55[atmo];"
    )
    video_filters = [
        f"[0:v]{grade}[vbase];",
        atmo_filter,
        "[vbase][atmo]overlay=0:0:shortest=1[vatmo];",
    ]
    last_pad = "[vatmo]"
    if has_dossier:
        video_filters.extend([
            "[4:v]colorkey=0x000000:0.05:0.10,format=yuva420p,colorchannelmixer=aa=0.92[card];",
            f"{last_pad}[card]overlay=36:36:enable='between(t,0.3,4.8)':eof_action=pass[vcard];",
        ])
        last_pad = "[vcard]"

    sub_chain = [f"{last_pad}ass='{ass_escaped}'"]
    if speed_factor > 1.0:
        sub_chain.append(f"setpts=PTS/{speed_factor:.4f}")
        sub_chain.append(f"fps={config.fps}")
        voice_filter = f"[0:a]atempo={speed_factor:.4f}[voice];"
    else:
        voice_filter = "[0:a]anull[voice];"

    margin_wm = 36
    filter_complex = (
        "".join(video_filters)
        + f"{','.join(sub_chain)}[vsub];"
        + f"[vsub][1:v]overlay=W-w-{margin_wm}:{margin_wm}[vout];"
        + f"{voice_filter}"
        + f"{music_filter}"
        + "[voice][bg]amix=inputs=2:duration=first:normalize=0[aout]"
    )

    out_video.parent.mkdir(parents=True, exist_ok=True)
    cmd.extend([
        "-filter_complex", filter_complex,
        "-map", "[vout]", "-map", "[aout]",
        "-c:v", "libx264", "-preset", "veryfast", "-crf", "21",
        "-c:a", "aac", "-b:a", "128k", "-shortest", str(out_video),
    ])

    print("🔥 Renderizando video final con atmósfera, subtítulos y marca de agua...")
    _run_ffmpeg(cmd, "edición final")
    final_duration = get_audio_duration(out_video)

    preview_video = out_video.with_name("preview.mp4")
    size_mb = out_video.stat().st_size / (1024 * 1024)
    if config.is_long or size_mb > 25.0:
        print("📦 Generando vista previa ligera para Telegram...")
        scale_expr = "scale=640:-2" if config.is_long else "scale=720:-2"
        preview_cmd = ["ffmpeg", "-y", "-i", str(out_video)]
        if config.is_long:
            preview_cmd.extend(["-t", "60"])
        preview_cmd.extend([
            "-vf", scale_expr, "-c:v", "libx264", "-preset", "veryfast",
            "-crf", "28", "-c:a", "aac", "-b:a", "96k", str(preview_video),
        ])
        _run_ffmpeg(preview_cmd, "compresión preview Telegram")
    else:
        shutil.copy2(out_video, preview_video)

    return out_video, preview_video, final_duration
