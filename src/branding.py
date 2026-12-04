"""Branding assets: watermark badge, animated CTA outro, and custom thumbnails."""

from __future__ import annotations

import math
import subprocess
import textwrap
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont, ImageOps

from .config import Config


def _load_font(size: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    candidates = [
        "DejaVuSans-Bold.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
        "arialbd.ttf",
        "consolab.ttf",
    ]
    for path in candidates:
        try:
            return ImageFont.truetype(path, size)
        except OSError:
            continue
    return ImageFont.load_default()


def generate_watermark_png(text: str, out_path: Path) -> Path:
    """Create a subtle semi-transparent badge PNG for video corner overlay."""
    out_path.parent.mkdir(parents=True, exist_ok=True)
    font = _load_font(28)
    dummy = Image.new("RGBA", (10, 10))
    draw_d = ImageDraw.Draw(dummy)
    bbox = draw_d.textbbox((0, 0), text, font=font)
    tw, th = bbox[2] - bbox[0], bbox[3] - bbox[1]

    pad_x, pad_y = 18, 10
    img = Image.new("RGBA", (tw + pad_x * 2, th + pad_y * 2), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    draw.rounded_rectangle(
        [0, 0, img.width - 1, img.height - 1],
        radius=10,
        fill=(12, 14, 24, 155),
        outline=(110, 225, 255, 190),
        width=2,
    )
    draw.text((pad_x, pad_y - 2), text, font=font, fill=(255, 230, 90, 230))
    img.save(out_path, format="PNG")
    return out_path


def overlay_impact_badge(
    image_path: Path, badge_text: str, out_path: Path, config: Config
) -> Path:
    """Stamp a punchy @emptymind63-style red/amber data callout badge in the safe middle-lower area."""
    clean = " ".join(str(badge_text).upper().split()).strip()[:30]
    if not clean:
        return image_path
    with Image.open(image_path) as src:
        base = src.convert("RGBA")
    w, h = base.size
    layer = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    draw = ImageDraw.Draw(layer)

    font = _load_font(40 if not config.is_long else 38)
    bbox = draw.textbbox((0, 0), clean, font=font)
    tw, th = bbox[2] - bbox[0], bbox[3] - bbox[1]
    pad_x, pad_y = 28, 16
    box_w, box_h = tw + pad_x * 2, th + pad_y * 2
    bx = (w - box_w) // 2
    by = int(h * (0.64 if not config.is_long else 0.78))

    # Drop shadow + dark crimson callout pill with bold red/amber border
    draw.rounded_rectangle(
        [bx + 5, by + 6, bx + box_w + 5, by + box_h + 6],
        radius=14,
        fill=(0, 0, 0, 165),
    )
    draw.rounded_rectangle(
        [bx, by, bx + box_w, by + box_h],
        radius=14,
        fill=(150, 22, 32, 232),
        outline=(255, 212, 71, 240),
        width=3,
    )
    draw.text(
        (bx + pad_x, by + pad_y - bbox[1]),
        clean,
        font=font,
        fill=(255, 255, 255, 255),
        stroke_width=2,
        stroke_fill=(0, 0, 0, 200),
    )
    final = Image.alpha_composite(base, layer).convert("RGB")
    out_path.parent.mkdir(parents=True, exist_ok=True)
    final.save(out_path, quality=95)
    return out_path


def generate_cover_flash_clip(
    thumb_path: Path, out_clip: Path, config: Config, duration: float = 0.25
) -> tuple[Path, float]:
    """Render a snappy 0.25s viral cover clip at Frame 0 so TikTok grid shows the bold headline."""
    w, h, fps = config.width, config.height, config.fps
    exact_frames = max(4, int(round(duration * fps)))
    exact_dur = exact_frames / fps
    cmd = [
        "ffmpeg", "-y",
        "-loop", "1", "-framerate", str(fps), "-t", f"{exact_dur:.6f}", "-i", str(thumb_path),
        "-f", "lavfi", "-t", f"{exact_dur:.6f}", "-i", "anullsrc=r=44100:cl=stereo",
        "-vf", f"scale={w}:{h}:force_original_aspect_ratio=increase:flags=lanczos,crop={w}:{h},setsar=1,format=yuv420p",
        "-c:v", "libx264", "-preset", "ultrafast", "-crf", "17",
        "-c:a", "pcm_s16le", "-ar", "44100", "-ac", "2",
        "-t", f"{exact_dur:.6f}",
        str(out_clip),
    ]
    res = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    if res.returncode != 0:
        raise RuntimeError(f"FFmpeg falló generando portada Frame 0: {res.stderr[-400:]}")
    return out_clip, exact_dur


def generate_thumbnail(
    bg_image_path: Path, title: str, out_path: Path, config: Config
) -> Path:
    """Create a viral high-contrast cover (bold 2-tone top headline on 9:16, classic bold on 16:9)."""
    tw, th = (1280, 720) if config.is_long else (1080, 1920)
    with Image.open(bg_image_path) as src:
        base = ImageOps.fit(src.convert("RGB"), (tw, th), method=Image.Resampling.LANCZOS)

    overlay = Image.new("RGBA", (tw, th), (0, 0, 0, 0))
    draw_ov = ImageDraw.Draw(overlay)
    if config.is_long:
        band_top = int(th * 0.50)
        for y in range(band_top, th):
            alpha = int(220 * ((y - band_top) / max(1, th - band_top)))
            draw_ov.line([(0, y), (tw, y)], fill=(8, 10, 20, alpha))
    else:
        # Dark top vignette so the giant viral cover headline pops like @ungirocurioso
        band_h = int(th * 0.44)
        for y in range(band_h):
            alpha = int(220 * (1.0 - y / max(1, band_h)))
            draw_ov.line([(0, y), (tw, y)], fill=(6, 10, 18, alpha))

    img = Image.alpha_composite(base.convert("RGBA"), overlay)
    draw = ImageDraw.Draw(img)

    # Viral 2-tone giant headline (line 1 crisp white, lines 2-3 bright golden yellow)
    title_font = _load_font(68 if config.is_long else 86)
    wrap_width = 22 if config.is_long else 14
    wrapped_lines = textwrap.wrap(title.upper(), width=wrap_width)[:3]
    line_step = int((68 if config.is_long else 86) * 1.18)

    if config.is_long:
        total_h = len(wrapped_lines) * line_step
        start_y = th - total_h - 75
    else:
        start_y = 210

    for idx, line in enumerate(wrapped_lines):
        bbox = draw.textbbox((0, 0), line, font=title_font, stroke_width=8)
        lw = bbox[2] - bbox[0]
        tx = (tw - lw) // 2
        ty = start_y + idx * line_step
        fill_col = (255, 255, 255, 255) if (idx == 0 and len(wrapped_lines) >= 2) else (255, 218, 60, 255)
        draw.text(
            (tx, ty),
            line,
            font=title_font,
            fill=fill_col,
            stroke_width=8,
            stroke_fill=(0, 0, 0, 255),
        )

    out_path.parent.mkdir(parents=True, exist_ok=True)
    img.convert("RGB").save(out_path, quality=94)
    return out_path


def generate_outro_clip(out_clip: Path, config: Config, duration: float = 5.0) -> tuple[Path, float]:
    """Generate a 5-second animated retro outro asking viewers to subscribe, like, comment, share."""
    w, h = config.width, config.height
    fps = config.fps
    total_frames = int(round(duration * fps))
    frames_dir = config.temp_dir / "outro_frames"
    frames_dir.mkdir(parents=True, exist_ok=True)

    brand_font = _load_font(74 if config.is_long else 68)
    cta_font = _load_font(42 if config.is_long else 40)
    sub_font = _load_font(30 if config.is_long else 30)

    # Render looping 1.5s pulse cycle (36 frames) and loop via FFmpeg for speed
    cycle_frames = min(total_frames, max(24, int(fps * 1.5)))
    for i in range(cycle_frames):
        phase = (i / cycle_frames) * 2 * math.pi
        pulse = 0.5 + 0.5 * math.sin(phase)

        frame = Image.new("RGB", (w, h), (12, 14, 30))
        draw = ImageDraw.Draw(frame)

        # Retro grid background
        step = 64
        grid_col = (24, 32, 62)
        for gx in range(0, w, step):
            draw.line([(gx, 0), (gx, h)], fill=grid_col, width=2)
        for gy in range(0, h, step):
            draw.line([(0, gy), (w, gy)], fill=grid_col, width=2)

        # Center card
        card_w = int(w * 0.78)
        card_h = int(h * 0.44) if config.is_long else int(h * 0.34)
        cx1, cy1 = (w - card_w) // 2, (h - card_h) // 2
        border_col = (
            int(80 + 135 * pulse),
            int(210 + 40 * pulse),
            255,
        )
        draw.rounded_rectangle(
            [cx1, cy1, cx1 + card_w, cy1 + card_h],
            radius=22,
            fill=(18, 22, 46),
            outline=border_col,
            width=6,
        )

        # Brand title
        b_box = draw.textbbox((0, 0), config.watermark_text, font=brand_font)
        bw = b_box[2] - b_box[0]
        draw.text(
            ((w - bw) // 2, cy1 + int(card_h * 0.16)),
            config.watermark_text,
            font=brand_font,
            fill=(255, 225, 65),
        )

        # Thanks line & platform-safe CTA pill (no "Suscríbete" on TikTok/Shorts)
        thanks = "¡GRACIAS POR VER!" if not config.is_long else "¡GRACIAS POR VER ESTA INVESTIGACIÓN!"
        t_box = draw.textbbox((0, 0), thanks, font=sub_font)
        draw.text(
            ((w - (t_box[2] - t_box[0])) // 2, cy1 + int(card_h * 0.43)),
            thanks,
            font=sub_font,
            fill=(210, 235, 255),
        )

        # Pulsing CTA pill
        cta = "👍 LIKE   💬 COMENTA   🔁 COMPARTE   🔔 SUSCRÍBETE"
        if not config.is_long:
            cta = "💬 COMENTA  •  🔖 GUARDA\n🔁 COMPARTE  •  ➕ SÍGUEME"
        c_box = draw.multiline_textbbox((0, 0), cta, font=cta_font, align="center", spacing=12)
        cw = c_box[2] - c_box[0]
        btn_col = (225, int(60 + 60 * pulse), 70)
        pill_pad = 24
        py = cy1 + int(card_h * 0.62)
        draw.rounded_rectangle(
            [(w - cw) // 2 - pill_pad, py - 14, (w + cw) // 2 + pill_pad, py + (c_box[3] - c_box[1]) + 16],
            radius=14,
            fill=btn_col,
        )
        draw.multiline_text(
            ((w - cw) // 2, py),
            cta,
            font=cta_font,
            fill=(255, 255, 255),
            align="center",
            spacing=12,
        )

        frame.save(frames_dir / f"frame_{i:03d}.png")

    cmd = [
        "ffmpeg",
        "-y",
        "-stream_loop",
        "-1",
        "-framerate",
        str(fps),
        "-i",
        str(frames_dir / "frame_%03d.png"),
        "-f",
        "lavfi",
        "-i",
        f"aevalsrc='0.03*sin(2*PI*220*t)*exp(-0.5*t)+0.02*sin(2*PI*330*t)':d={duration}",
        "-c:v",
        "libx264",
        "-preset",
        "ultrafast",
        "-crf",
        "18",
        "-pix_fmt",
        "yuv420p",
        "-c:a",
        "pcm_s16le",
        "-ar",
        "44100",
        "-ac",
        "2",
        "-t",
        f"{duration:.6f}",
        str(out_clip),
    ]
    res = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    if res.returncode != 0:
        raise RuntimeError(f"FFmpeg falló generando outro: {res.stderr[-400:]}")
    return out_clip, duration
