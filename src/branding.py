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


def _prepare_cover_headline(raw_title: str) -> str:
    """Normalize cover title without ever chopping a question or sentence mid-phrase."""
    clean = " ".join((raw_title or "").strip().split())
    if not clean:
        return "EXPEDIENTE ABIERTO"
    # If very long (>74 chars) and contains a colon/dash subtitle, keep the stronger half intact
    if len(clean) > 74:
        for sep in (" — ", " - ", ": "):
            if sep in clean:
                left, right = [p.strip() for p in clean.split(sep, 1)]
                chosen = right if ("?" in right or len(left) < 12) else left
                if 10 <= len(chosen) <= 74:
                    clean = chosen
                    break
    # Ensure opening '¿' always keeps its closing '?'
    if "Statement" not in clean and "¿" in clean and "?" not in clean:
        clean = f"{clean.rstrip('.,;:') }?"
    return clean.upper()


def _wrap_headline_balanced_px(
    draw: ImageDraw.ImageDraw,
    text: str,
    font: ImageFont.FreeTypeFont | ImageFont.ImageFont,
    max_width_px: int,
    stroke_w: int,
    max_lines: int,
) -> list[str] | None:
    """Wrap words into <= max_lines balanced lines where every line fits strictly within max_width_px."""
    words = text.split()
    if not words:
        return ["EXPEDIENTE"]

    def _measure(s: str) -> int:
        bb = draw.textbbox((0, 0), s, font=font, stroke_width=stroke_w)
        return bb[2] - bb[0]

    if any(_measure(w) > max_width_px for w in words):
        return None

    # Greedy check for minimum line count needed at this font size
    greedy: list[str] = []
    cur = ""
    for w in words:
        cand = f"{cur} {w}".strip()
        if cur and _measure(cand) > max_width_px:
            greedy.append(cur)
            cur = w
        else:
            cur = cand
    if cur:
        greedy.append(cur)
    if len(greedy) > max_lines:
        return None
    if len(greedy) == 1:
        return greedy

    # Re-balance into K = len(greedy) visually even lines via dynamic programming
    target_lines = len(greedy)
    n = len(words)
    memo: dict[tuple[int, int], tuple[float, list[str]] | None] = {}

    def _solve(start: int, lines_left: int) -> tuple[float, list[str]] | None:
        state = (start, lines_left)
        if state in memo:
            return memo[state]
        if lines_left == 1:
            rem = " ".join(words[start:])
            w_px = _measure(rem)
            if w_px > max_width_px:
                memo[state] = None
                return None
            memo[state] = (float(w_px * w_px), [rem])
            return memo[state]

        best: tuple[float, list[str]] | None = None
        for end in range(start + 1, n - lines_left + 2):
            line_str = " ".join(words[start:end])
            w_px = _measure(line_str)
            if w_px > max_width_px:
                break
            sub = _solve(end, lines_left - 1)
            if sub is None:
                continue
            # Minimize variance of line widths + slight penalty for orphan 1-char/2-char line
            short_pen = 90_000.0 if len(line_str) <= 3 else 0.0
            score = float(w_px * w_px) + sub[0] + short_pen
            if best is None or score < best[0]:
                best = (score, [line_str] + sub[1])
        memo[state] = best
        return best

    balanced = _solve(0, target_lines)
    return balanced[1] if balanced is not None else greedy


def generate_thumbnail(source_image: Path, title: str, out_path: Path, config: Config) -> Path:
    """Create a feed-ready editorial documentary cover with auto-fitted complete text (zero truncation)."""
    tw, th = (1280, 720) if config.is_long else (1080, 1920)
    resample_mode = (
        Image.Resampling.NEAREST
        if config.visual_style == "retro16"
        else Image.Resampling.LANCZOS
    )
    with Image.open(source_image) as base:
        fitted = ImageOps.fit(base.convert("RGB"), (tw, th), method=resample_mode)
        if config.is_long:
            from PIL import ImageEnhance as _ImgEnh
            fitted = _ImgEnh.Contrast(fitted).enhance(1.14)
            fitted = _ImgEnh.Color(fitted).enhance(1.10)
        canvas = fitted.convert("RGBA")

    overlay = Image.new("RGBA", (tw, th), (0, 0, 0, 0))
    od = ImageDraw.Draw(overlay)
    if config.is_long:
        # High-CTR YouTube 16:9: keep upper 52% crisp & bright, rich cinematic scrim at bottom for giant text
        band_top = int(th * 0.46)
        for y in range(band_top, th):
            t = (y - band_top) / max(1, th - band_top)
            alpha = int(242 * (t ** 1.18))
            od.line([(0, y), (tw, y)], fill=(4, 8, 16, alpha))
    else:
        # Smooth upper editorial gradient safe for TikTok 3:4 profile grid (y=240..1680) and Reels
        band_h = int(th * 0.48)
        for y in range(band_h):
            t = 1.0 - (y / max(1, band_h))
            alpha = int(228 * (t ** 1.12))
            od.line([(0, y), (tw, y)], fill=(5, 10, 20, alpha))
        # Subtle bottom vignette to frame the composition
        bot_h = int(th * 0.14)
        for y in range(th - bot_h, th):
            t = (y - (th - bot_h)) / max(1, bot_h)
            od.line([(0, y), (tw, y)], fill=(5, 10, 20, int(130 * t)))

    # Subtle inner editorial border on vertical 9:16 only (keep 16:9 YouTube thumbnails borderless & high-CTR)
    is_mistico = config.narrative_tone == "mistico"
    if not config.is_long:
        border_col = (255, 212, 71, 68) if is_mistico else (103, 232, 249, 64)
        od.rounded_rectangle([26, 26, tw - 26, th - 26], radius=18, outline=border_col, width=2)
    canvas = Image.alpha_composite(canvas, overlay)

    draw = ImageDraw.Draw(canvas)
    headline = _prepare_cover_headline(title)
    max_text_w = int(tw * (0.90 if config.is_long else 0.85))
    max_lines = 2 if config.is_long else 4
    size_candidates = (
        (96, 86, 78, 70, 62, 54, 46)
        if config.is_long
        else (78, 72, 66, 60, 54, 48, 42)
    )

    chosen_size = size_candidates[-1]
    chosen_font = _load_font(chosen_size)
    chosen_stroke = max(5, chosen_size // 10)
    wrapped: list[str] = []

    for sz in size_candidates:
        fnt = _load_font(sz)
        st_w = max(5, sz // 10)
        fit = _wrap_headline_balanced_px(draw, headline, fnt, max_text_w, st_w, max_lines)
        if fit is not None:
            chosen_size = sz
            chosen_font = fnt
            chosen_stroke = st_w
            wrapped = fit
            break

    if not wrapped:
        wrapped = textwrap.wrap(headline, width=24 if config.is_long else 18)[:max_lines]

    line_step = int(chosen_size * 1.17)
    block_h = len(wrapped) * line_step

    # Kicker badge above headline inside TikTok 3:4 safe grid window (y >= 248 on 9:16)
    kicker_map = {
        "atlas": "ATLAS · EXPEDIENTE GEOGRÁFICO",
        "retro16": "ARCHIVO 16-BIT · DOCUMENT_AI",
    }
    kicker_txt = kicker_map.get(
        config.visual_style,
        "RELATO OCULTO · DOCUMENT_AI" if is_mistico else "INVESTIGACIÓN · DOCUMENT_AI",
    )
    k_font = _load_font(22 if config.is_long else 24)
    kb = draw.textbbox((0, 0), kicker_txt, font=k_font)
    kw_px = (kb[2] - kb[0]) + 32
    kh_px = (kb[3] - kb[1]) + 16

    if config.is_long:
        # High-CTR YouTube 16:9: skip brand pill completely so giant headline & subject dominate
        start_y = th - block_h - 46
    else:
        # Keep kicker + full 2-4 line headline inside y=252..620 (100% inside TikTok 3:4 profile crop!)
        ky = 252
        start_y = ky + kh_px + 22
        kx = (tw - kw_px) // 2
        pill_accent = (255, 212, 71, 230) if is_mistico else (103, 232, 249, 230)
        pill_text_col = (255, 236, 170, 255) if is_mistico else (224, 248, 255, 255)
        draw.rounded_rectangle(
            [kx, ky, kx + kw_px, ky + kh_px],
            radius=9,
            fill=(8, 16, 28, 215),
            outline=pill_accent,
            width=2,
        )
        draw.text((kx + 16, ky + 7 - kb[1]), kicker_txt, font=k_font, fill=pill_text_col)

    # Color split: white setup line(s) + high-contrast gold punchline on final half
    gold_start_idx = max(1, len(wrapped) // 2) if len(wrapped) >= 2 else 0
    for idx, line in enumerate(wrapped):
        bbox = draw.textbbox((0, 0), line, font=chosen_font, stroke_width=chosen_stroke)
        x = (tw - (bbox[2] - bbox[0])) // 2
        y = start_y + idx * line_step
        fill_col = (255, 255, 255, 255) if idx < gold_start_idx else (255, 216, 58, 255)
        # Subtle drop shadow offset before crisp black outline stroke
        draw.text(
            (x, y + 5),
            line,
            font=chosen_font,
            fill=(0, 0, 0, 175),
            stroke_width=chosen_stroke,
            stroke_fill=(0, 0, 0, 175),
        )
        draw.text(
            (x, y),
            line,
            font=chosen_font,
            fill=fill_col,
            stroke_width=chosen_stroke,
            stroke_fill=(4, 8, 16, 255),
        )

    out_path.parent.mkdir(parents=True, exist_ok=True)
    canvas.convert("RGB").save(out_path, quality=95)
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


def generate_feed_post_card(source_image: Path, title: str, out_path: Path, config: Config) -> Path:
    """Create a 4:5 (1080x1350) editorial feed post card for Instagram/Facebook/TikTok Photo Posts."""
    tw, th = 1080, 1350
    resample_mode = Image.Resampling.NEAREST if config.visual_style == "retro16" else Image.Resampling.LANCZOS
    with Image.open(source_image) as base:
        canvas = ImageOps.fit(base.convert("RGBA"), (tw, th), method=resample_mode)

    overlay = Image.new("RGBA", (tw, th), (0, 0, 0, 0))
    od = ImageDraw.Draw(overlay)
    band_top = int(th * 0.44)
    for y in range(band_top, th):
        t = (y - band_top) / max(1, th - band_top)
        od.line([(0, y), (tw, y)], fill=(5, 10, 20, int(238 * (t ** 1.1))))
    is_mistico = config.narrative_tone == "mistico"
    border_col = (255, 212, 71, 88) if is_mistico else (103, 232, 249, 82)
    od.rounded_rectangle([24, 24, tw - 24, th - 24], radius=16, outline=border_col, width=2)
    canvas = Image.alpha_composite(canvas, overlay)

    draw = ImageDraw.Draw(canvas)
    headline = _prepare_cover_headline(title)
    max_text_w = int(tw * 0.84)
    chosen_size = 54
    chosen_font = _load_font(chosen_size)
    chosen_stroke = 5
    wrapped: list[str] = []
    for sz in (68, 62, 56, 50, 44):
        fnt = _load_font(sz)
        st_w = max(4, sz // 10)
        fit = _wrap_headline_balanced_px(draw, headline, fnt, max_text_w, st_w, 4)
        if fit is not None:
            chosen_size, chosen_font, chosen_stroke, wrapped = sz, fnt, st_w, fit
            break
    if not wrapped:
        wrapped = textwrap.wrap(headline, width=20)[:4]

    line_step = int(chosen_size * 1.18)
    block_h = len(wrapped) * line_step
    start_y = th - block_h - 115
    for li, line in enumerate(wrapped):
        lb = draw.textbbox((0, 0), line, font=chosen_font, stroke_width=chosen_stroke)
        lx = (tw - (lb[2] - lb[0])) // 2
        ly = start_y + li * line_step
        fill_col = (255, 212, 71, 255) if li == len(wrapped) - 1 else (255, 255, 255, 255)
        draw.text((lx, ly), line, font=chosen_font, fill=fill_col, stroke_width=chosen_stroke, stroke_fill=(4, 8, 16, 255))

    cta_font = _load_font(23)
    cta = f"LEE LA HISTORIA ABAJO · @{config.watermark_text.upper()}"
    cb = draw.textbbox((0, 0), cta, font=cta_font)
    cx = (tw - (cb[2] - cb[0])) // 2
    draw.text((cx, th - 66), cta, font=cta_font, fill=(103, 232, 249, 245))

    out_path.parent.mkdir(parents=True, exist_ok=True)
    canvas.convert("RGB").save(out_path, quality=94)
    return out_path


def generate_story_card(
    source_image: Path,
    story_hook: str,
    title: str,
    out_path: Path,
    config: Config,
) -> Path:
    """Create a 9:16 (1080x1920) 24h Story teaser card safe inside IG/FB/TikTok Story UI margins."""
    tw, th = 1080, 1920
    resample_mode = Image.Resampling.NEAREST if config.visual_style == "retro16" else Image.Resampling.LANCZOS
    with Image.open(source_image) as base:
        canvas = ImageOps.fit(base.convert("RGBA"), (tw, th), method=resample_mode)

    overlay = Image.new("RGBA", (tw, th), (0, 0, 0, 0))
    od = ImageDraw.Draw(overlay)
    for y in range(th):
        dist_mid = abs(y - th * 0.62) / (th * 0.62)
        alpha = int(185 * min(1.0, max(0.25, 1.0 - dist_mid * 0.55))) if y > th * 0.42 else int(95 * (1.0 - y / max(1, th * 0.42)))
        od.line([(0, y), (tw, y)], fill=(5, 10, 20, alpha))
    canvas = Image.alpha_composite(canvas, overlay)

    draw = ImageDraw.Draw(canvas)
    hook = _prepare_cover_headline(story_hook or title)
    max_text_w = int(tw * 0.82)
    chosen_size = 58
    chosen_font = _load_font(chosen_size)
    chosen_stroke = 6
    wrapped: list[str] = []
    for sz in (74, 68, 62, 56, 50):
        fnt = _load_font(sz)
        st_w = max(5, sz // 10)
        fit = _wrap_headline_balanced_px(draw, hook, fnt, max_text_w, st_w, 4)
        if fit is not None:
            chosen_size, chosen_font, chosen_stroke, wrapped = sz, fnt, st_w, fit
            break
    if not wrapped:
        wrapped = textwrap.wrap(hook, width=18)[:4]

    # Top pill inside Story safe zone (y = 260px, below IG/FB profile bar)
    pill_font = _load_font(26)
    pill_txt = "NUEVO VIDEO DISPONIBLE"
    pb = draw.textbbox((0, 0), pill_txt, font=pill_font)
    pw, ph = (pb[2] - pb[0]) + 44, (pb[3] - pb[1]) + 22
    px, py = (tw - pw) // 2, 255
    draw.rounded_rectangle([px, py, px + pw, py + ph], radius=12, fill=(10, 20, 34, 230), outline=(255, 212, 71, 230), width=3)
    draw.text((px + 22, py + 9), pill_txt, font=pill_font, fill=(255, 212, 71, 255))

    # Centered hook in safe band (y = 1040..1360)
    line_step = int(chosen_size * 1.18)
    start_y = 1060
    for li, line in enumerate(wrapped):
        lb = draw.textbbox((0, 0), line, font=chosen_font, stroke_width=chosen_stroke)
        lx = (tw - (lb[2] - lb[0])) // 2
        ly = start_y + li * line_step
        fill_col = (103, 232, 249, 255) if li == 0 else (255, 255, 255, 255)
        draw.text((lx, ly), line, font=chosen_font, fill=fill_col, stroke_width=chosen_stroke, stroke_fill=(4, 8, 16, 255))

    # Bottom CTA above IG/FB reply box (y = 1560px)
    cta_font = _load_font(30)
    cta_txt = f"MIRA EL EPISODIO EN @{config.watermark_text.upper()}"
    cb = draw.textbbox((0, 0), cta_txt, font=cta_font)
    cw, ch = (cb[2] - cb[0]) + 52, (cb[3] - cb[1]) + 26
    cx, cy = (tw - cw) // 2, 1550
    draw.rounded_rectangle([cx, cy, cx + cw, cy + ch], radius=14, fill=(255, 212, 71, 245))
    draw.text((cx + 26, cy + 11), cta_txt, font=cta_font, fill=(8, 14, 24, 255))

    out_path.parent.mkdir(parents=True, exist_ok=True)
    canvas.convert("RGB").save(out_path, quality=94)
    return out_path
