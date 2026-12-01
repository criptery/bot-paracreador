"""Programmatic 2D/2.5D animations: particle loops, dossier highlights, RPG frames."""

from __future__ import annotations

import math
import random
import subprocess
import textwrap
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

from .config import Config


def _load_font(size: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    for path in (
        "DejaVuSansMono-Bold.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSansMono-Bold.ttf",
        "DejaVuSans-Bold.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
        "consolab.ttf",
        "arialbd.ttf",
    ):
        try:
            return ImageFont.truetype(path, size)
        except OSError:
            continue
    return ImageFont.load_default()


def generate_atmosphere_loop(out_video: Path, config: Config, loop_sec: float = 2.5) -> Path:
    """Render a seamless looping particle/light overlay MP4 on black background."""
    w, h, fps = config.width, config.height, config.fps
    # Render overlay at 1/2 resolution for fast CPU encoding; FFmpeg scales cleanly
    ow, oh = (w // 2 // 2) * 2, (h // 2 // 2) * 2
    total_frames = max(24, int(round(loop_sec * fps)))
    frames_dir = config.temp_dir / "atmo_frames"
    frames_dir.mkdir(parents=True, exist_ok=True)

    rng = random.Random(42 if config.narrative_tone == "tecnico" else 99)
    num_particles = 28 if config.narrative_tone == "mistico" else 20
    particles = [
        {
            "x": rng.uniform(0, ow),
            "y": rng.uniform(0, oh),
            "r": rng.randint(2, 6 if config.narrative_tone == "mistico" else 3),
            "speed_y": rng.choice([1, 2]) * (1 if config.narrative_tone == "tecnico" else -1),
            "phase": rng.uniform(0, 2 * math.pi),
            "color": (
                rng.choice([(255, 220, 120), (140, 225, 255), (210, 160, 255)])
                if config.narrative_tone == "mistico"
                else rng.choice([(130, 195, 235), (180, 210, 230), (100, 170, 220)])
            ),
        }
        for _ in range(num_particles)
    ]

    for i in range(total_frames):
        t_norm = i / total_frames
        frame = Image.new("RGB", (ow, oh), (0, 0, 0))
        draw = ImageDraw.Draw(frame)

        for p in particles:
            # Periodic positions so start and end frames loop seamlessly
            py = (p["y"] + p["speed_y"] * oh * t_norm) % oh
            px = (p["x"] + math.sin(2 * math.pi * t_norm + p["phase"]) * 14) % ow
            glow = 0.45 + 0.55 * math.sin(2 * math.pi * t_norm + p["phase"])
            col = tuple(int(c * glow) for c in p["color"])
            r = p["r"]
            if config.visual_style in {"pokemon", "retro16"}:
                draw.rectangle([int(px - r), int(py - r), int(px + r), int(py + r)], fill=col)
            else:
                draw.ellipse([px - r, py - r, px + r, py + r], fill=col)

        # Subtle scanner line for technical documentary tone
        if config.narrative_tone == "tecnico":
            scan_y = int((t_norm * oh) % oh)
            draw.line([(0, scan_y), (ow, scan_y)], fill=(18, 42, 62), width=2)

        frame.save(frames_dir / f"atmo_{i:03d}.png")

    out_video.parent.mkdir(parents=True, exist_ok=True)
    cmd = [
        "ffmpeg",
        "-y",
        "-framerate",
        str(fps),
        "-i",
        str(frames_dir / "atmo_%03d.png"),
        "-c:v",
        "libx264",
        "-preset",
        "ultrafast",
        "-crf",
        "20",
        "-pix_fmt",
        "yuv420p",
        str(out_video),
    ]
    res = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    if res.returncode != 0:
        raise RuntimeError(f"FFmpeg falló generando atmósfera: {res.stderr[-300:]}")
    return out_video


def generate_dossier_badge_clip(
    title_text: str, out_video: Path, config: Config, duration: float = 4.5
) -> Path:
    """Create an animated archival dossier/RPG header card with sweeping highlight."""
    fps = config.fps
    total_frames = max(24, int(round(duration * fps)))
    frames_dir = config.temp_dir / "dossier_frames"
    frames_dir.mkdir(parents=True, exist_ok=True)

    card_w = 560 if config.is_long else 680
    card_h = 110
    font_label = _load_font(20)
    font_main = _load_font(26)

    short_title = textwrap.shorten(title_text.upper(), width=42, placeholder="...")
    header = (
        "▶ CASE LOG // GBA"
        if config.visual_style == "pokemon"
        else ("✦ CRÓNICA MÍSTICA" if config.narrative_tone == "mistico" else "📁 EXPEDIENTE DOCUMENTADO")
    )

    for i in range(total_frames):
        progress = min(1.0, i / max(1, int(fps * 1.4)))
        blink = (i // max(1, fps // 3)) % 2 == 0
        img = Image.new("RGB", (card_w, card_h), (0, 0, 0))
        draw = ImageDraw.Draw(img)

        border_col = (
            (110, 230, 255)
            if config.narrative_tone == "tecnico"
            else (255, 205, 85)
        )
        fill_col = (14, 18, 34)
        draw.rounded_rectangle(
            [2, 2, card_w - 3, card_h - 3],
            radius=10,
            fill=fill_col,
            outline=border_col,
            width=3,
        )

        # Animated highlight sweep behind main line
        hl_width = int((card_w - 36) * progress)
        if hl_width > 8:
            hl_col = (40, 75, 110) if config.narrative_tone == "tecnico" else (95, 65, 25)
            draw.rectangle([18, 48, 18 + hl_width, 88], fill=hl_col)

        cursor = " █" if blink else ""
        draw.text((20, 14), f"{header}{cursor}", font=font_label, fill=border_col)
        draw.text((22, 54), short_title, font=font_main, fill=(255, 255, 255))
        img.save(frames_dir / f"card_{i:03d}.png")

    out_video.parent.mkdir(parents=True, exist_ok=True)
    cmd = [
        "ffmpeg",
        "-y",
        "-framerate",
        str(fps),
        "-i",
        str(frames_dir / "card_%03d.png"),
        "-c:v",
        "libx264",
        "-preset",
        "ultrafast",
        "-crf",
        "20",
        "-pix_fmt",
        "yuv420p",
        str(out_video),
    ]
    res = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    if res.returncode != 0:
        raise RuntimeError(f"FFmpeg falló generando tarjeta animada: {res.stderr[-300:]}")
    return out_video
