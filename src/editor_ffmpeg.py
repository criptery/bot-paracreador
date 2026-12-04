"""V2 FFmpeg editor with Veo native ambient audio mixing, cinematic Ken Burns, and xfade."""

from __future__ import annotations

import math
import random
import shutil
import subprocess
from pathlib import Path

from .branding import generate_watermark_png
from .config import Config
from .tts_engine import get_audio_duration


def _run_ffmpeg(cmd: list[str], label: str) -> None:
    res = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    if res.returncode != 0:
        raise RuntimeError(f"FFmpeg falló en {label}: {res.stderr[-600:]}")


def escape_ffmpeg_path(path: Path) -> str:
    raw = str(path.resolve()).replace("\\", "/")
    if len(raw) >= 2 and raw[1] == ":":
        raw = raw[0] + "\\:" + raw[2:]
    return raw.replace("'", "\\'")


def has_audio_stream(media_path: Path) -> bool:
    """Detect whether an MP4/MOV clip (e.g. from Veo 3.1) includes an audio track."""
    res = subprocess.run(
        [
            "ffprobe", "-v", "error", "-select_streams", "a",
            "-show_entries", "stream=index", "-of", "csv=p=0",
            str(media_path),
        ],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    return res.returncode == 0 and bool(res.stdout.strip())


def extract_frame_for_thumbnail(video_path: Path, out_image: Path) -> Path:
    _run_ffmpeg(
        [
            "ffmpeg", "-y", "-ss", "0.5", "-i", str(video_path),
            "-vframes", "1", "-q:v", "2", str(out_image),
        ],
        "extracción de frame para miniatura",
    )
    return out_image


def _input_and_filter(
    visual_path: Path,
    dur: float,
    input_idx: int,
    pan_dir: int,
    config: Config,
) -> tuple[list[str], str, bool]:
    w, h, fps = config.width, config.height, config.fps
    is_video = visual_path.suffix.lower() in {".mp4", ".mov", ".webm"}
    overscan_w = (int(w * 1.10) // 2) * 2
    overscan_h = (int(h * 1.10) // 2) * 2

    if is_video:
        in_args = ["-stream_loop", "-1", "-t", f"{dur:.6f}", "-i", str(visual_path)]
        if config.visual_style in {"retro16", "pokemon"}:
            # Match animated Veo hook clip seamlessly to the crisp pixel-art grid of retro16/pokemon scenes
            px_w, px_h = (
                ((270, 152) if w > h else (180, 320))
                if config.visual_style == "pokemon"
                else ((480, 270) if w > h else (270, 480))
            )
            chain = (
                f"[{input_idx}:v]"
                f"scale={w}:{h}:force_original_aspect_ratio=increase:flags=lanczos,"
                f"crop={w}:{h},"
                f"scale={px_w}:{px_h}:flags=bilinear,"
                f"scale={w}:{h}:flags=neighbor,"
                f"fps={fps},setsar=1,format=yuv420p"
            )
        else:
            chain = (
                f"[{input_idx}:v]"
                f"scale={w}:{h}:force_original_aspect_ratio=increase:flags=lanczos,"
                f"crop={w}:{h},fps={fps},setsar=1,format=yuv420p"
            )
        return in_args, chain, True

    if config.visual_style == "atlas" or visual_path.name.startswith("map_ctx_"):
        in_args = ["-loop", "1", "-framerate", str(fps), "-t", f"{dur:.6f}", "-i", str(visual_path)]
        chain = f"[{input_idx}:v]scale={w}:{h}:flags=lanczos,setsar=1,format=yuv420p"
        return in_args, chain, False

    scale_flag = (
        "lanczos"
        if (config.visual_style in {"cinematic", "real", "atlas"} or visual_path.name.startswith("map_ctx_"))
        else "neighbor"
    )
    if pan_dir % 2 == 0:
        x_expr = f"(iw-{w})*t/{max(0.5, dur):.4f}"
        y_expr = f"(ih-{h})*0.5*(1-0.4*sin(t*0.4))"
    else:
        x_expr = f"(iw-{w})*(1-t/{max(0.5, dur):.4f})"
        y_expr = f"(ih-{h})*0.5*(1+0.4*sin(t*0.4))"

    in_args = ["-loop", "1", "-framerate", str(fps), "-t", f"{dur:.6f}", "-i", str(visual_path)]
    chain = (
        f"[{input_idx}:v]"
        f"scale={overscan_w}:{overscan_h}:flags={scale_flag},"
        f"crop={w}:{h}:x='{x_expr}':y='{y_expr}',setsar=1,format=yuv420p"
    )
    return in_args, chain, False


def render_scene_clip(
    visual_paths: Path | list[Path],
    audio_path: Path,
    duration: float,
    out_clip: Path,
    scene_index: int,
    config: Config,
) -> tuple[Path, float]:
    """Render one frame-exact scene clip, optionally preserving low Veo native ambient sound."""
    paths = [visual_paths] if isinstance(visual_paths, Path) else list(visual_paths)
    exact_frames = max(24, math.ceil(duration * config.fps))
    exact_dur = exact_frames / config.fps

    cmd: list[str] = ["ffmpeg", "-y"]
    veo_audio_idx: int | None = None

    if len(paths) >= 2 and exact_dur >= 2.0:
        xfade_dur = 0.45
        dur1 = round((exact_dur + xfade_dur) / 2.0, 4)
        dur2 = round(exact_dur + xfade_dur - dur1, 4)
        in1, f1, _ = _input_and_filter(paths[0], dur1, 0, scene_index, config)
        in2, f2, _ = _input_and_filter(paths[1], dur2, 1, scene_index + 1, config)
        cmd.extend(in1)
        cmd.extend(in2)
        audio_idx = 2
        offset = max(0.2, dur1 - xfade_dur)
        video_graph = (
            f"{f1}[v0];{f2}[v1];"
            f"[v0][v1]xfade=transition=fade:duration={xfade_dur}:offset={offset:.4f},format=yuv420p[vout];"
        )
    else:
        in1, f1, is_vid = _input_and_filter(paths[0], exact_dur, 0, scene_index, config)
        cmd.extend(in1)
        audio_idx = 1
        video_graph = f"{f1}[vout];"
        if is_vid and config.keep_veo_ambient_audio and has_audio_stream(paths[0]):
            veo_audio_idx = 0

    cmd.extend(["-i", str(audio_path)])
    fade_d = min(0.015, exact_dur * 0.15)
    fade_out_st = max(0.0, exact_dur - fade_d)
    voice_fade = f"afade=t=in:st=0:d={fade_d:.4f},afade=t=out:st={fade_out_st:.4f}:d={fade_d:.4f}"
    if veo_audio_idx is not None:
        audio_graph = (
            f"[{audio_idx}:a]aresample=44100,apad,atrim=0:{exact_dur:.6f},{voice_fade}[voice];"
            f"[{veo_audio_idx}:a]aresample=44100,apad,atrim=0:{exact_dur:.6f},volume=0.16,{voice_fade}[amb];"
            "[voice][amb]amix=inputs=2:duration=first:normalize=0[aout]"
        )
    else:
        audio_graph = f"[{audio_idx}:a]aresample=44100,apad,atrim=0:{exact_dur:.6f},{voice_fade}[aout]"

    cmd.extend(
        [
            "-filter_complex",
            f"{video_graph}{audio_graph}",
            "-map", "[vout]",
            "-map", "[aout]",
            "-c:v", "libx264", "-preset", "ultrafast", "-crf", "17",
            "-c:a", "pcm_s16le", "-ar", "44100", "-ac", "2",
            "-t", f"{exact_dur:.6f}",
            str(out_clip),
        ]
    )
    _run_ffmpeg(cmd, f"escena {scene_index + 1}")
    return out_clip, exact_dur


def pick_background_music(config: Config) -> Path | None:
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
    jitter = random.uniform(0.6, 1.4)
    if narrative_tone == "mistico":
        return (
            f"0.028*sin(2*PI*(108+{jitter:.2f}*sin(0.17*t))*t)+"
            "0.020*sin(2*PI*(162+0.5*cos(0.11*t))*t)+"
            "0.014*sin(2*PI*(216+0.4*sin(0.23*t))*t)*(0.6+0.4*sin(0.31*t))"
        )
    return (
        f"0.026*sin(2*PI*(62+{jitter:.2f}*sin(0.13*t))*t)+"
        "0.016*sin(2*PI*(93+0.3*cos(0.19*t))*t)*(0.55+0.45*sin(1.4*t))+"
        "0.010*sin(2*PI*124*t)*sin(0.27*t)"
    )


def assemble_final_video(
    scene_clips: list[Path],
    ass_path: Path,
    out_video: Path,
    config: Config,
    total_duration: float | None = None,
) -> tuple[Path, Path, float]:
    if shutil.which("ffmpeg") is None:
        raise RuntimeError("FFmpeg no está instalado o no está en el PATH.")
    if not scene_clips:
        raise ValueError("No hay clips de escena para ensamblar.")

    if total_duration is None:
        total_duration = sum(get_audio_duration(c) for c in scene_clips)

    concat_file = config.temp_dir / "concat_scenes.txt"
    concat_file.write_text(
        "\n".join(f"file '{clip.resolve().as_posix()}'" for clip in scene_clips) + "\n",
        encoding="utf-8",
    )
    raw_concat = config.temp_dir / "raw_concat.mkv"
    _run_ffmpeg(
        ["ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", str(concat_file), "-c", "copy", str(raw_concat)],
        "concatenación",
    )

    speed_factor = 1.0
    if not config.is_long and total_duration > config.max_seconds:
        speed_factor = min(1.35, total_duration / config.max_seconds)

    effective_dur = total_duration / speed_factor
    music_track = pick_background_music(config)
    watermark_path = generate_watermark_png(config.watermark_text, config.temp_dir / "watermark.png")

    cmd: list[str] = ["ffmpeg", "-y", "-i", str(raw_concat), "-i", str(watermark_path)]
    if music_track is not None:
        cmd.extend(["-stream_loop", "-1", "-i", str(music_track)])
        music_filter = "[2:a]aresample=44100,volume=0.15[bg];"
    else:
        expr = _procedural_soundscape_expr(config.narrative_tone)
        cmd.extend(["-f", "lavfi", "-i", f"aevalsrc='{expr}':d={effective_dur + 1:.2f}"])
        music_filter = "[2:a]aresample=44100,volume=0.35[bg];"

    ass_escaped = escape_ffmpeg_path(ass_path)
    grade = (
        "eq=contrast=1.04:saturation=1.08,vignette=PI/4"
        if config.narrative_tone == "mistico"
        else "eq=contrast=1.04,vignette=PI/5"
    )
    vchain = [f"[0:v]{grade}", f"ass='{ass_escaped}'"]
    if speed_factor > 1.0:
        vchain.extend([f"setpts=PTS/{speed_factor:.4f}", f"fps={config.fps}"])
        voice_filter = f"[0:a]atempo={speed_factor:.4f}[voice];"
    else:
        voice_filter = "[0:a]anull[voice];"

    filter_complex = (
        f"{','.join(vchain)}[vsub];"
        "[vsub][1:v]overlay=W-w-36:36[vout];"
        f"{voice_filter}{music_filter}"
        "[voice][bg]amix=inputs=2:duration=first:normalize=0[aout]"
    )
    out_video.parent.mkdir(parents=True, exist_ok=True)
    cmd.extend(
        [
            "-filter_complex", filter_complex,
            "-map", "[vout]", "-map", "[aout]",
            "-c:v", "libx264", "-preset", "veryfast", "-crf", "20",
            "-c:a", "aac", "-b:a", "128k", "-shortest",
            str(out_video),
        ]
    )
    _run_ffmpeg(cmd, "edición final V2")
    final_dur = get_audio_duration(out_video)

    preview_video = out_video.with_name("preview.mp4")
    size_mb = out_video.stat().st_size / (1024 * 1024)
    if config.is_long or size_mb > 25.0:
        scale_expr = "scale=640:-2" if config.is_long else "scale=720:-2"
        pcmd = ["ffmpeg", "-y", "-i", str(out_video)]
        if config.is_long:
            pcmd.extend(["-t", "60"])
        pcmd.extend(
            ["-vf", scale_expr, "-c:v", "libx264", "-preset", "veryfast", "-crf", "28", "-c:a", "aac", "-b:a", "96k", str(preview_video)]
        )
        _run_ffmpeg(pcmd, "preview Telegram V2")
    else:
        shutil.copy2(out_video, preview_video)
    return out_video, preview_video, final_dur
