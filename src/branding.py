"""Branding assets for V2: watermark, viral 2-tone cover, Frame 0 flash clip, and short/long outro."""

from __future__ import annotations

import math
import subprocess
import textwrap
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont, ImageOps

from .config import Config

FONT_CANDIDATES = [
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    "C:/Windows/Fonts/arialbd.ttf",
    "C:/Windows/Fonts/segoeuib.ttf",
]


def _load_font(size: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    for path in FONT_CANDIDATES:
        if Path(path).exists():
            try:
                return ImageFont.truetype(path, size)
            except Exception:
                continue
    return ImageFont.load_default()


def generate_watermark_png(text: str, out_path: Path) -> Path:
    font = _load_font(28)
    pad_x, pad_y = 22, 10
    dummy = Image.new("RGBA", (10, 10))
    bbox = ImageDraw.Draw(dummy).textbbox((0, 0), text, font=font)
    w = (bbox[2] - bbox[0]) + pad_x * 2
    h = (bbox[3] - bbox[1]) + pad_y * 2

    img = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    draw.rounded_rectangle([0, 0, w - 1, h - 1], radius=12, fill=(10, 12, 22, 130), outline=(102, 232, 255, 160), width=2)
    draw.text((pad_x, pad_y - bbox[1]), text, font=font, fill=(240, 248, 255, 220))
    out_path.parent.mkdir(parents=True, exist_ok=True)
    img.save(out_path)
    return out_path


def generate_cover_flash_clip(
    thumb_path: Path, out_clip: Path, config: Config, duration: float = 0.25
) -> tuple[Path, float]:
    """Render a 0.25s viral cover clip at Frame 0 so TikTok grid shows the bold headline."""
    w, h, fps = config.width, config.height, config.fps
    exact_frames = max(4, int(round(duration * fps)))
    exact_dur = exact_frames / fps
    res = subprocess.run(
        [
            "ffmpeg", "-y",
            "-loop", "1", "-framerate", str(fps), "-t", f"{exact_dur:.6f}", "-i", str(thumb_path),
            "-f", "lavfi", "-t", f"{exact_dur:.6f}", "-i", "anullsrc=r=44100:cl=stereo",
            "-vf", f"scale={w}:{h}:force_original_aspect_ratio=increase:flags=lanczos,crop={w}:{h},setsar=1,format=yuv420p",
            "-c:v", "libx264", "-preset", "ultrafast", "-crf", "17",
            "-c:a", "pcm_s16le", "-ar", "44100", "-ac", "2",
            "-t", f"{exact_dur:.6f}",
            str(out_clip),
        ],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    if res.returncode != 0:
        raise RuntimeError(f"FFmpeg falló generando portada Frame 0 V2: {res.stderr[-400:]}")
    return out_clip, exact_dur


def generate_thumbnail(source_image: Path, title: str, out_path: Path, config: Config) -> Path:
    """Create a viral 2-tone cover (huge white + yellow top headline on 9:16, bottom on 16:9)."""
    tw, th = (1280, 720) if config.is_long else (1080, 1920)
    with Image.open(source_image) as base:
        canvas = ImageOps.fit(base.convert("RGBA"), (tw, th), method=Image.Resampling.LANCZOS)

    overlay = Image.new("RGBA", (tw, th), (0, 0, 0, 0))
    od = ImageDraw.Draw(overlay)
    if config.is_long:
        band_top = int(th * 0.50)
        for y in range(band_top, th):
            alpha = int(220 * ((y - band_top) / max(1, th - band_top)))
            od.line([(0, y), (tw, y)], fill=(6, 8, 18, alpha))
    else:
        band_h = int(th * 0.44)
        for y in range(band_h):
            alpha = int(220 * (1.0 - y / max(1, band_h)))
            od.line([(0, y), (tw, y)], fill=(6, 10, 18, alpha))
    canvas = Image.alpha_composite(canvas, overlay)

    draw = ImageDraw.Draw(canvas)
    font_size = 68 if config.is_long else 86
    font = _load_font(font_size)
    wrapped = textwrap.wrap(title.upper(), width=22 if config.is_long else 14)[:3]
    line_step = int(font_size * 1.18)
    start_y = (th - len(wrapped) * line_step - 75) if config.is_long else 210

    for idx, line in enumerate(wrapped):
        bbox = draw.textbbox((0, 0), line, font=font, stroke_width=8)
        x = (tw - (bbox[2] - bbox[0])) // 2
        y = start_y + idx * line_step
        fill_col = (255, 255, 255, 255) if (idx == 0 and len(wrapped) >= 2) else (255, 218, 60, 255)
        draw.text((x, y), line, font=font, fill=fill_col, stroke_width=8, stroke_fill=(0, 0, 0, 255))

    out_path.parent.mkdir(parents=True, exist_ok=True)
    canvas.convert("RGB").save(out_path, quality=94)
    return out_path


def generate_outro_clip(out_clip: Path, config: Config, duration: float = 2.0) -> tuple[Path, float]:
    """Generate a clean short (2s multired) or long (5s YouTube) outro clip."""
    w, h, fps = config.width, config.height, config.fps
    exact_frames = max(24, math.ceil(duration * fps))
    exact_dur = exact_frames / fps

    bg = Image.new("RGB", (w, h), (10, 12, 26))
    draw = ImageDraw.Draw(bg)
    for y in range(h):
        f = y / max(1, h)
        draw.line([(0, y), (w, y)], fill=(int(10 + 18 * f), int(12 + 12 * f), int(26 + 34 * f)))

    title_font = _load_font(68 if config.is_long else 72)
    sub_font = _load_font(40 if config.is_long else 44)
    cta_font = _load_font(34 if config.is_long else 38)

    cta_line = (
        "SUSCRÍBETE · DALE LIKE · COMENTA · COMPARTE"
        if config.is_long
        else "COMENTA · GUARDA · COMPARTE · SÍGUEME"
    )
    items = [
        (config.watermark_text.upper(), title_font, (102, 232, 255), int(h * 0.34)),
        ("¡GRACIAS POR VER!", sub_font, (255, 255, 255), int(h * 0.48)),
        (cta_line, cta_font, (255, 228, 102), int(h * 0.59)),
    ]
    for txt, fnt, col, y in items:
        bbox = draw.textbbox((0, 0), txt, font=fnt)
        x = (w - (bbox[2] - bbox[0])) // 2
        draw.text((x + 3, y + 3), txt, font=fnt, fill=(0, 0, 0))
        draw.text((x, y), txt, font=fnt, fill=col)

    outro_img = out_clip.with_suffix(".png")
    outro_img.parent.mkdir(parents=True, exist_ok=True)
    bg.save(outro_img)

    res = subprocess.run(
        [
            "ffmpeg", "-y",
            "-loop", "1", "-framerate", str(fps), "-t", f"{exact_dur:.6f}", "-i", str(outro_img),
            "-f", "lavfi", "-t", f"{exact_dur:.6f}", "-i", "anullsrc=r=44100:cl=stereo",
            "-vf", f"fade=t=in:st=0:d=0.4,fade=t=out:st={max(0.4, exact_dur - 0.5):.2f}:d=0.5,format=yuv420p",
            "-c:v", "libx264", "-preset", "ultrafast", "-crf", "18",
            "-c:a", "pcm_s16le", "-ar", "44100", "-ac", "2",
            "-t", f"{exact_dur:.6f}",
            str(out_clip),
        ],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    if res.returncode != 0:
        raise RuntimeError(f"FFmpeg falló en outro V2: {res.stderr[-500:]}")
    return out_clip, exact_dur
