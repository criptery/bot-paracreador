"""Visual pipeline supporting Retro 16-bit, Pokemon GBA RPG, and Verified Real Photos."""

from __future__ import annotations

import base64
import hashlib
import io
import math
import random
import re
import time
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import quote

import requests
from PIL import Image, ImageDraw, ImageEnhance, ImageFilter, ImageOps

from .config import Config


@dataclass
class VisualRunState:
    """Shared per-run state for deduplication, circuit-breaking, and source telemetry."""

    used_urls: set[str] = field(default_factory=set)
    attributions: list[str] = field(default_factory=list)
    disabled_providers: set[str] = field(default_factory=set)
    provider_failures: dict[str, int] = field(default_factory=dict)
    source_counts: dict[str, int] = field(default_factory=dict)
    successful_images: list[Path] = field(default_factory=list)

    def record_source(self, source_label: str) -> None:
        self.source_counts[source_label] = self.source_counts.get(source_label, 0) + 1

USER_AGENT = "DocumentAIBot/2.0 (royalty-free documentary pipeline)"

STOPWORDS = {
    "the", "and", "for", "with", "from", "into", "over", "near", "that", "this",
    "una", "uno", "unos", "para", "con", "del", "las", "los", "sobre", "caso",
    "historia", "leyenda", "misterio", "archivo", "video", "foto", "image",
}

GENERIC_VISUAL_WORDS = {
    "ancient", "old", "dark", "night", "mystery", "mystical", "sacred",
    "spiritual", "traditional", "historical", "ruins", "temple", "pyramid",
    "forest", "nature", "light", "glowing", "shadow", "shadows", "stone",
}

UNSAFE_WORD_REPLACEMENTS = {
    "blood": "red mist",
    "bloody": "crimson",
    "gore": "dramatic shadow",
    "corpse": "silhouette",
    "dead body": "resting figure",
    "murder": "mystery",
    "kill": "confront",
    "suicide": "disappearance",
    "naked": "cloaked",
    "nude": "cloaked",
    "nudity": "shadows",
    "wound": "mark",
    "torture": "tension",
    "demon": "folklore creature",
    "demonic": "mysterious",
    "screaming": "startled",
}


def sanitize_visual_prompt(prompt_en: str) -> str:
    """Replace words that trigger NSFW/censorship filters on image APIs or social platforms."""
    cleaned = prompt_en
    for bad, safe in UNSAFE_WORD_REPLACEMENTS.items():
        cleaned = re.sub(rf"\b{re.escape(bad)}\b", safe, cleaned, flags=re.IGNORECASE)
    return cleaned


PLATFORMER_THEMES = {
    "castlevania": {
        "sky_top": (14, 10, 32), "sky_bot": (48, 18, 48),
        "tile_main": (64, 44, 68), "tile_hi": (110, 76, 102),
        "tile_dark": (30, 20, 38), "accent": (235, 95, 45),
        "sprite": (220, 210, 235), "moon": (245, 225, 175),
    },
    "metroid": {
        "sky_top": (6, 20, 30), "sky_bot": (14, 58, 68),
        "tile_main": (28, 72, 82), "tile_hi": (65, 145, 140),
        "tile_dark": (12, 32, 42), "accent": (115, 245, 140),
        "sprite": (240, 140, 45), "moon": (150, 240, 210),
    },
    "megaman": {
        "sky_top": (10, 22, 65), "sky_bot": (24, 72, 145),
        "tile_main": (48, 76, 120), "tile_hi": (95, 165, 230),
        "tile_dark": (20, 34, 62), "accent": (60, 235, 255),
        "sprite": (245, 220, 80), "moon": (210, 240, 255),
    },
}

THEME_KEYWORDS = {
    "metroid": ("lab", "science", "device", "meter", "camera", "tunnel", "cave", "fog", "mist", "signal", "ufo", "alien"),
    "megaman": ("city", "street", "police", "reporter", "car", "neon", "building", "machine", "light"),
    "castlevania": ("house", "mansion", "castle", "room", "bed", "hall", "corridor", "ghost", "shadow", "candle", "night", "attic"),
}


def pick_platformer_theme(prompt_en: str) -> str:
    lower = prompt_en.lower()
    scores = {name: sum(1 for kw in kws if kw in lower) for name, kws in THEME_KEYWORDS.items()}
    best = max(scores, key=scores.get)
    return best if scores[best] > 0 else "castlevania"


def prompt_seed(prompt: str) -> int:
    return int(hashlib.md5(prompt.encode("utf-8")).hexdigest()[:8], 16)


def _extract_keywords(text: str) -> set[str]:
    tokens = re.findall(r"[a-zA-Z0-9áéíóúñü]{3,}", text.lower())
    return {t for t in tokens if t not in STOPWORDS}


def is_candidate_relevant(title: str, query: str, topic: str = "") -> bool:
    """Verify candidate metadata shares specific (non-generic) or multiple keywords."""
    title_low = title.lower()
    skip_phrases = (
        "icon", "logo", "flag of", "map of", "diagram", "svg",
        "poster", "advertisement", "circus", "curiosities", "playbill",
        "broadside", "flyer", "book cover", "sheet music", "postage stamp",
        "comic strip", "trading card", "postcard back",
    )
    if any(skip in title_low for skip in skip_phrases):
        return False
    target_tokens = _extract_keywords(query) | _extract_keywords(topic)
    if not target_tokens:
        return True
    candidate_tokens = _extract_keywords(title)
    overlap = target_tokens & candidate_tokens
    specific_overlap = overlap - GENERIC_VISUAL_WORDS
    if specific_overlap:
        return True
    if len(overlap) >= 2:
        return True
    # Substring match only for specific non-generic nouns >= 5 chars
    specific_targets = target_tokens - GENERIC_VISUAL_WORDS
    return any(tok in title_low for tok in specific_targets if len(tok) >= 5)


def _rank_candidates_with_llm(
    candidates: list[str],
    topic: str,
    prompt_en: str,
    config: Config,
) -> list[int]:
    """Use Groq/Gemini to pick stock results matching culture, era, and subject strictly."""
    if not candidates or not (config.groq_api_key or config.gemini_api_key):
        return list(range(len(candidates)))
    listed = "\n".join(f"{i}: {desc[:140]}" for i, desc in enumerate(candidates))
    prompt = (
        f'Tema del documental: "{topic}". Escena visual requerida: "{prompt_en}".\n'
        f"Candidatos de archivo/stock:\n{listed}\n\n"
        "Reglas ESTRICTAS:\n"
        "- Elige el índice (0..N-1) SOLO si ilustra exactamente esa escena, lugar, cultura y época.\n"
        "- RECHAZA (-1) si es una celebridad moderna, YouTuber (ej. MrBeast), selfie, retrato moderno sin relación, "
        "un cartel/póster comercial con texto en inglés (ej. circo o museo extranjero), "
        "o un lugar/cultura distinta (ej. Egipto o Perú para temas Mayas/México).\n"
        "- Si tienes la menor duda de relevancia, devuelve -1.\n"
        'Devuelve ÚNICAMENTE JSON válido: {"best_index": <numero o -1>}'
    )
    try:
        from .script_gen import call_llm_json

        data = call_llm_json(prompt, config)
        idx = int(data.get("best_index", -1))
        if idx == -1:
            return []
        if 0 <= idx < len(candidates):
            return [idx] + [i for i in range(len(candidates)) if i != idx]
    except Exception:
        pass
    return list(range(len(candidates)))


def apply_visual_style(
    img: Image.Image, prompt_en: str, config: Config
) -> Image.Image:
    """Apply selected visual style ('real', 'pokemon', or 'retro16') at target resolution."""
    w, h = config.width, config.height
    fitted = ImageOps.fit(img.convert("RGB"), (w, h), method=Image.Resampling.LANCZOS)

    if config.visual_style in {"real", "atlas"}:
        # Clean documentary look: gentle contrast/clarity, NO pixelation
        styled = ImageEnhance.Contrast(fitted).enhance(1.08)
        return ImageEnhance.Color(styled).enhance(1.05)

    if config.visual_style == "pokemon":
        # Crisp GBA Pokemon RPG grid & vibrant 32-color palette
        grid = (270, 152) if w > h else (180, 320)
        styled = ImageEnhance.Color(fitted).enhance(1.30)
        styled = ImageEnhance.Contrast(styled).enhance(1.15)
        small = styled.resize(grid, Image.Resampling.BILINEAR)
        quantized = small.quantize(colors=32, method=Image.Quantize.MEDIANCUT).convert("RGB")
        return quantized.resize((w, h), Image.Resampling.NEAREST)

    # Default 'retro16': crisp 4x nearest-neighbor 16-bit SNES aesthetic
    grid = (480, 270) if w > h else (270, 480)
    styled = ImageEnhance.Color(fitted).enhance(1.22)
    styled = ImageEnhance.Contrast(styled).enhance(1.16)
    styled = ImageEnhance.Brightness(styled).enhance(1.04)
    small = styled.resize(grid, Image.Resampling.BILINEAR)
    quantized = small.quantize(colors=48, method=Image.Quantize.MEDIANCUT).convert("RGB")
    return quantized.resize((w, h), Image.Resampling.NEAREST)


def apply_retro_pixel_art_filter(
    img: Image.Image, prompt_en: str = "", width: int = 1080, height: int = 1920
) -> Image.Image:
    """Backward-compatible wrapper for 16-bit pixel art filter."""
    cfg = Config(width=width, height=height, visual_style="retro16")
    return apply_visual_style(img, prompt_en, cfg)


def create_procedural_pixel_art(
    prompt_en: str,
    out_path: Path,
    width: int = 1080,
    height: int = 1920,
    visual_style: str = "retro16",
) -> Path:
    """Render an offline procedural fallback adapted to retro16, pokemon, or real."""
    is_landscape = width > height
    pw, ph = (320, 180) if is_landscape else (180, 320)
    rng = random.Random(prompt_seed(prompt_en))
    lower = prompt_en.lower()

    if visual_style in {"real", "atlas"}:
        # Clean cinematic dark archival matte backdrop (NO pixel triangles, NO blocks)
        img = Image.new("RGB", (width, height), (10, 14, 22))
        draw = ImageDraw.Draw(img)
        top_c = (10, 16, 26)
        mid_c = (22, 34, 48)
        bot_c = (8, 11, 18)
        split = int(height * 0.58)
        for y in range(height):
            if y < split:
                f = y / max(1, split)
                col = tuple(int(top_c[i] * (1 - f) + mid_c[i] * f) for i in range(3))
            else:
                f = (y - split) / max(1, height - split)
                col = tuple(int(mid_c[i] * (1 - f) + bot_c[i] * f) for i in range(3))
            draw.line([(0, y), (width, y)], fill=col)
        # Soft mist / ambient light cloud
        cx = int(width * rng.uniform(0.3, 0.7))
        cy = int(height * rng.uniform(0.35, 0.55))
        rad = min(width, height) // 3
        draw.ellipse([cx - rad, cy - rad // 2, cx + rad, cy + rad // 2], fill=(38, 56, 74))
        img = img.filter(ImageFilter.GaussianBlur(radius=max(12, min(width, height) // 24)))
        out_path.parent.mkdir(parents=True, exist_ok=True)
        img.save(out_path, quality=95)
        return out_path

    if visual_style == "pokemon":
        # Top-down GBA Pokemon RPG map fallback (grass/path/trees/mysterious light)
        img = Image.new("RGB", (pw, ph), (40, 112, 64))
        draw = ImageDraw.Draw(img)
        # Nighttime / dusk tint for paranormal stories
        for y in range(ph):
            tint = int(18 + 18 * (y / ph))
            draw.line([(0, y), (pw, y)], fill=(24, 68 + tint // 2, 52 + tint))
        # Dirt path
        path_x = pw // 2 - 22
        draw.rectangle([path_x, 0, path_x + 44, ph], fill=(168, 138, 92))
        draw.rectangle([path_x + 4, 0, path_x + 40, ph], fill=(192, 162, 112))
        # RPG bushes / trees along borders
        for ty in range(8, ph - 16, 24):
            for tx in (12, pw - 36):
                draw.ellipse([tx, ty, tx + 22, ty + 20], fill=(20, 74, 38))
                draw.ellipse([tx + 3, ty + 2, tx + 19, ty + 14], fill=(48, 136, 72))
        # Glowing UFO / apparition beam in center
        cx, cy = pw // 2, ph // 3
        draw.ellipse([cx - 24, cy - 10, cx + 24, cy + 10], fill=(120, 235, 255))
        draw.ellipse([cx - 12, cy - 6, cx + 12, cy + 4], fill=(240, 255, 190))
        upscaled = img.resize((width, height), Image.Resampling.NEAREST)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        upscaled.save(out_path, quality=95)
        return out_path

    theme = PLATFORMER_THEMES[pick_platformer_theme(prompt_en)]
    img = Image.new("RGB", (pw, ph), theme["sky_top"])
    draw = ImageDraw.Draw(img)

    horizon = int(ph * 0.54)
    for y in range(horizon):
        f = y / max(1, horizon)
        color = tuple(int(theme["sky_top"][c] * (1 - f) + theme["sky_bot"][c] * f) for c in range(3))
        draw.line([(0, y), (pw, y)], fill=color)

    for _ in range(30):
        sx, sy = rng.randint(2, pw - 3), rng.randint(4, horizon - 14)
        draw.point((sx, sy), fill=theme["moon"])
    mx, my, mr = rng.randint(35, pw - 35), rng.randint(22, max(28, horizon - 20)), 14
    draw.ellipse([mx - mr, my - mr, mx + mr, my + mr], fill=theme["moon"])

    is_modern_urban = any(
        w in lower
        for w in (
            "city", "skyscraper", "street", "neon", "police",
            "downtown", "highway", "subway", "laboratory", "hospital",
        )
    )
    is_historical_ruins = any(
        w in lower
        for w in (
            "medieval", "village", "castle", "abbey", "chapel", "ruins",
            "temple", "pyramid", "stone", "cottage", "ancient", "manor",
            "mansion", "house", "church", "cathedral", "century", "suffolk",
        )
    )

    if is_modern_urban and not is_historical_ruins:
        # Subtle foggy skyline (low-contrast atmospheric silhouettes, no harsh grids)
        x = 0
        while x < pw:
            bw = rng.randint(18, 34)
            bh = rng.randint(24, max(32, horizon - 18))
            by = horizon - bh
            draw.rectangle([x, by, x + bw, horizon], fill=theme["tile_dark"])
            for wy in range(by + 10, horizon - 10, 14):
                for wx in range(x + 6, x + bw - 6, 10):
                    if rng.random() < 0.22:
                        draw.rectangle([wx, wy, wx + 2, wy + 3], fill=theme["tile_hi"])
            x += bw + rng.randint(4, 10)
        for y in range(horizon, ph):
            depth = (y - horizon) / max(1, ph - horizon)
            c = tuple(int(theme["tile_dark"][i] * (1 - depth * 0.35)) for i in range(3))
            draw.line([(0, y), (pw, y)], fill=c)
    elif is_historical_ruins:
        # Rolling misty hills + stone abbey/arch silhouettes + torch glow
        for hx in range(0, pw, 2):
            hill_h = int(16 + 10 * math.sin(hx * 0.04) + 6 * math.cos(hx * 0.09))
            draw.line([(hx, horizon), (hx, horizon - hill_h)], fill=theme["tile_dark"])
            draw.line([(hx + 1, horizon), (hx + 1, horizon - hill_h)], fill=theme["tile_dark"])
        # Stone ruin archway silhouette in middle ground
        ax = pw // 2 - 26
        draw.rectangle([ax, horizon - 46, ax + 10, horizon], fill=theme["tile_main"])
        draw.rectangle([ax + 42, horizon - 42, ax + 52, horizon], fill=theme["tile_main"])
        draw.arc([ax, horizon - 58, ax + 52, horizon - 26], 180, 360, fill=theme["tile_hi"], width=5)
        # Warm lantern/mist glow inside arch
        draw.ellipse([ax + 20, horizon - 20, ax + 32, horizon - 8], fill=theme["accent"])
        # Cobblestone / misty meadow ground
        for y in range(horizon, ph):
            depth = (y - horizon) / max(1, ph - horizon)
            c = tuple(
                int(theme["tile_dark"][i] * (1 - depth * 0.3) + theme["sky_bot"][i] * 0.15)
                for i in range(3)
            )
            draw.line([(0, y), (pw, y)], fill=c)
        # Subtle mist ribbons
        for band in range(3):
            by = horizon + 6 + band * 14
            if by < ph - 4:
                draw.line([(0, by), (pw, by)], fill=theme["tile_hi"])
    else:
        # Atmospheric wilderness: distant ridge, silhouette pines, misty river/trail
        for mx_i in range(0, pw, 2):
            ridge = int(18 + 12 * math.sin(mx_i * 0.03 + 1.2) + 7 * math.sin(mx_i * 0.07))
            draw.line([(mx_i, horizon), (mx_i, horizon - ridge)], fill=theme["tile_main"])
            draw.line([(mx_i + 1, horizon), (mx_i + 1, horizon - ridge)], fill=theme["tile_main"])
        for tx in range(0, pw, 11):
            th = rng.randint(14, 34)
            draw.polygon([(tx - 6, horizon), (tx, horizon - th), (tx + 6, horizon)], fill=theme["tile_dark"])
        for y in range(horizon, ph):
            depth = (y - horizon) / max(1, ph - horizon)
            c = tuple(int(theme["tile_dark"][i] * (1 - depth * 0.4)) for i in range(3))
            draw.line([(0, y), (pw, y)], fill=c)
        for y in range(horizon, ph):
            progress = (y - horizon) / max(1, ph - horizon)
            center_x = int(pw * 0.5 + math.sin(progress * 4.5) * (14 * progress))
            half_w = int(4 + progress * 34)
            draw.line([(center_x - half_w, y), (center_x + half_w, y)], fill=theme["tile_main"])
            glow_w = max(1, half_w // 3)
            draw.line([(center_x - glow_w, y), (center_x + glow_w, y)], fill=theme["tile_hi"])

    resample = Image.Resampling.LANCZOS if visual_style == "real" else Image.Resampling.NEAREST
    upscaled = img.resize((width, height), resample)
    if visual_style == "real":
        upscaled = upscaled.filter(ImageFilter.GaussianBlur(radius=2.2))
    out_path.parent.mkdir(parents=True, exist_ok=True)
    upscaled.save(out_path, quality=95)
    return out_path


def _styled_ai_prompt(prompt_en: str, visual_style: str, narrative_tone: str = "tecnico") -> str:
    safe_prompt = sanitize_visual_prompt(prompt_en)
    tone_mood = (
        "ethereal golden and indigo spiritual atmosphere, sacred light, mystical aura"
        if narrative_tone == "mistico"
        else "cool archival documentary lighting, investigative realism, high clarity"
    )
    if visual_style == "pokemon":
        return (
            f"{safe_prompt}, Game Boy Advance Pokemon FireRed Emerald pixel art style, "
            f"retro top-down RPG environment and crisp GBA sprite aesthetic, {tone_mood}, "
            "no HUD, no dialog box, no text"
        )
    if visual_style in {"real", "atlas"}:
        return (
            f"{safe_prompt}, authentic historical documentary photograph, {tone_mood}, "
            "high detail, no text, no watermark"
        )
    return (
        f"{safe_prompt}, 16-bit SNES atmospheric pixel art background illustration, "
        f"{tone_mood}, crisp retro pixel art, full-bleed artwork, family friendly"
    )


def _download_image_from_url(url: str) -> Image.Image | None:
    resp = requests.get(url, headers={"User-Agent": USER_AGENT}, timeout=25)
    resp.raise_for_status()
    if len(resp.content) < 5000 or "image/" not in resp.headers.get("Content-Type", ""):
        return None
    return Image.open(io.BytesIO(resp.content))


def _broaden_query(query: str) -> list[str]:
    words = [w for w in query.split() if len(w) > 2]
    queries = [query]
    skip = {"glowing", "spectral", "ancient", "mysterious", "eerie", "haunted", "ethereal", "vintage"}
    core = [w for w in words if w.lower() not in skip]
    if len(core) >= 2:
        simpler = " ".join(core[-2:])
        if simpler.lower() != query.lower():
            queries.append(simpler)
    elif core and core[0].lower() != query.lower():
        queries.append(core[0])
    return queries


# ==========================================
# VERIFIED REAL PHOTOS (Wikipedia / Wikimedia / Pexels / Pixabay / Openverse)
# ==========================================
def _fetch_wikipedia_topic_image(
    topic: str,
    query: str,
    prompt_en: str,
    config: Config,
    used_urls: set[str],
    attributions: list[str],
) -> Image.Image | None:
    """Fetch verified encyclopedic images strictly matching the topic article and scene."""
    if not topic:
        return None
    candidates: list[tuple[str, str, str]] = []
    for lang in ("en", "es"):
        search_resp = requests.get(
            f"https://{lang}.wikipedia.org/w/api.php",
            headers={"User-Agent": USER_AGENT},
            params={"action": "query", "list": "search", "srsearch": topic, "srlimit": 2, "format": "json"},
            timeout=12,
        )
        if not search_resp.ok:
            continue
        hits = search_resp.json().get("query", {}).get("search", [])
        for hit in hits:
            title = hit.get("title", "")
            if not title or not is_candidate_relevant(title, topic, topic):
                continue
            media_resp = requests.get(
                f"https://{lang}.wikipedia.org/api/rest_v1/page/media-list/{quote(title)}",
                headers={"User-Agent": USER_AGENT},
                timeout=12,
            )
            if not media_resp.ok:
                continue
            for item in media_resp.json().get("items", []):
                if item.get("type") != "image":
                    continue
                srcset = item.get("srcset") or []
                src = srcset[-1].get("src") if srcset else (item.get("original") or {}).get("source")
                if not src:
                    continue
                if src.startswith("//"):
                    src = "https:" + src
                if src in used_urls or src.lower().endswith(".svg"):
                    continue
                caption = (item.get("caption") or {}).get("text", "") or item.get("title", "")
                desc = f"{title} - {caption}".strip()
                if is_candidate_relevant(desc, query, topic):
                    candidates.append((desc, src, title))
                if len(candidates) >= 8:
                    break
        if candidates:
            break

    if not candidates:
        return None
    order = _rank_candidates_with_llm(
        [c[0] for c in candidates], topic, prompt_en, config
    )
    for idx in order:
        _, src, title = candidates[idx]
        try:
            img = _download_image_from_url(src)
            if img is not None and img.width >= 350 and img.height >= 260:
                used_urls.add(src)
                attributions.append(f"Wikipedia/Wikimedia: {title}")
                return img
        except Exception:
            continue
    return None


def _fetch_pexels(
    query: str, topic: str, config: Config, used_urls: set[str]
) -> Image.Image | None:
    if not (config.pexels_api_key and query):
        return None
    orientation = "landscape" if config.is_long else "portrait"
    resp = requests.get(
        "https://api.pexels.com/v1/search",
        headers={"Authorization": config.pexels_api_key, "User-Agent": USER_AGENT},
        params={"query": query, "orientation": orientation, "per_page": 8},
        timeout=15,
    )
    resp.raise_for_status()
    for photo in resp.json().get("photos", []):
        alt = str(photo.get("alt", ""))
        if alt and not is_candidate_relevant(alt, query, topic):
            continue
        url = photo.get("src", {}).get("large2x") or photo.get("src", {}).get("large")
        if url and url not in used_urls:
            img = _download_image_from_url(url)
            if img is not None:
                used_urls.add(url)
                return img
    return None


def _fetch_pixabay_video(
    query: str,
    topic: str,
    prompt_en: str,
    config: Config,
    out_video_path: Path,
    used_urls: set[str],
) -> Path | None:
    """Download a royalty-free HD stock MP4 clip verified against topic/culture."""
    if not (config.pixabay_api_key and query):
        return None
    resp = requests.get(
        "https://pixabay.com/api/videos/",
        params={
            "key": config.pixabay_api_key,
            "q": query,
            "video_type": "film",
            "safesearch": "true",
            "per_page": 8,
        },
        timeout=15,
    )
    resp.raise_for_status()
    hits = [
        h for h in resp.json().get("hits", [])
        if is_candidate_relevant(str(h.get("tags", "")), query, topic)
    ]
    if not hits:
        return None
    order = _rank_candidates_with_llm(
        [str(h.get("tags", "")) for h in hits], topic, prompt_en, config
    )
    for idx in order:
        hit = hits[idx]
        videos = hit.get("videos") or {}
        vid_info = videos.get("medium") or videos.get("small") or {}
        url = vid_info.get("url")
        if url and url not in used_urls:
            dl = requests.get(url, headers={"User-Agent": USER_AGENT}, timeout=45)
            dl.raise_for_status()
            if len(dl.content) > 50_000:
                out_video_path.parent.mkdir(parents=True, exist_ok=True)
                out_video_path.write_bytes(dl.content)
                used_urls.add(url)
                return out_video_path
    return None


def _fetch_pixabay(
    query: str, topic: str, prompt_en: str, config: Config, used_urls: set[str]
) -> Image.Image | None:
    if not (config.pixabay_api_key and query):
        return None
    orientation = "horizontal" if config.is_long else "vertical"
    resp = requests.get(
        "https://pixabay.com/api/",
        params={
            "key": config.pixabay_api_key,
            "q": query,
            "image_type": "photo",
            "orientation": orientation,
            "safesearch": "true",
            "per_page": 8,
        },
        timeout=15,
    )
    resp.raise_for_status()
    hits = [
        h for h in resp.json().get("hits", [])
        if is_candidate_relevant(str(h.get("tags", "")), query, topic)
    ]
    if not hits:
        return None
    order = _rank_candidates_with_llm(
        [str(h.get("tags", "")) for h in hits], topic, prompt_en, config
    )
    for idx in order:
        hit = hits[idx]
        url = hit.get("largeImageURL") or hit.get("webformatURL")
        if url and url not in used_urls:
            img = _download_image_from_url(url)
            if img is not None:
                used_urls.add(url)
                return img
    return None


def _fetch_openverse(
    query: str, topic: str, used_urls: set[str], attributions: list[str]
) -> Image.Image | None:
    if not query:
        return None
    for q in _broaden_query(query):
        resp = requests.get(
            "https://api.openverse.org/v1/images/",
            headers={"User-Agent": USER_AGENT},
            params={"q": q, "license": "cc0,pdm,by,by-sa", "page_size": 10},
            timeout=15,
        )
        resp.raise_for_status()
        for item in resp.json().get("results", []):
            title = str(item.get("title", ""))
            if not is_candidate_relevant(title, q, topic):
                continue
            url = item.get("url")
            if url and url not in used_urls:
                try:
                    img = _download_image_from_url(url)
                    if img is not None and img.width >= 350 and img.height >= 250:
                        used_urls.add(url)
                        creator = item.get("creator") or "Openverse"
                        lic = item.get("license", "").upper()
                        if "BY" in lic:
                            attributions.append(f"{title[:40]} ({creator}, CC {lic})")
                        return img
                except Exception:
                    continue
    return None


def _fetch_wikimedia_commons(
    query: str,
    topic: str,
    prompt_en: str,
    config: Config,
    used_urls: set[str],
    attributions: list[str],
) -> Image.Image | None:
    if not query:
        return None
    for q in _broaden_query(query):
        resp = requests.get(
            "https://commons.wikimedia.org/w/api.php",
            headers={"User-Agent": USER_AGENT},
            params={
                "action": "query",
                "generator": "search",
                "gsrsearch": f"filetype:bitmap {q}",
                "gsrnamespace": 6,
                "gsrlimit": 10,
                "prop": "imageinfo",
                "iiprop": "url|mime|extmetadata",
                "iiurlwidth": 1080,
                "format": "json",
            },
            timeout=15,
        )
        resp.raise_for_status()
        pages = resp.json().get("query", {}).get("pages", {})
        candidates: list[tuple[str, str, str]] = []
        for page in pages.values():
            title = str(page.get("title", ""))
            if not is_candidate_relevant(title, q, topic):
                continue
            info = (page.get("imageinfo") or [{}])[0]
            lic = str(info.get("extmetadata", {}).get("LicenseShortName", {}).get("value", ""))
            lic_low = lic.lower()
            if not any(ok in lic_low for ok in ("public domain", "cc0", "cc by")):
                continue
            url = info.get("thumburl") or info.get("url")
            if url and url not in used_urls and info.get("mime", "").startswith("image/"):
                candidates.append((title, url, lic))
        if not candidates:
            continue
        order = _rank_candidates_with_llm(
            [c[0] for c in candidates], topic, prompt_en, config
        )
        for idx in order:
            title, url, lic = candidates[idx]
            try:
                img = _download_image_from_url(url)
                if img is not None:
                    used_urls.add(url)
                    if "cc by" in lic.lower():
                        attributions.append(f"Wikimedia: {title.replace('File:', '')[:45]} ({lic})")
                    return img
            except Exception:
                continue
    return None


# ==========================================
# AI IMAGE GENERATORS
# ==========================================
def _fetch_huggingface_flux(prompt_en: str, config: Config) -> Image.Image | None:
    """Generate FLUX.1-schnell image via Hugging Face InferenceClient (auto provider)."""
    if not config.hf_token:
        return None
    from huggingface_hub import InferenceClient

    styled = _styled_ai_prompt(prompt_en, config.visual_style, config.narrative_tone)
    client = InferenceClient(api_key=config.hf_token)
    img = client.text_to_image(
        prompt=styled,
        model="black-forest-labs/FLUX.1-schnell",
    )
    return img.convert("RGB") if img is not None else None


def _fetch_cloudflare_ai(prompt_en: str, config: Config) -> Image.Image | None:
    if not (config.cf_account_id and config.cf_api_token):
        return None
    headers = {"Authorization": f"Bearer {config.cf_api_token}"}
    styled = _styled_ai_prompt(prompt_en, config.visual_style, config.narrative_tone)
    w_cf, h_cf = (768, 512) if config.is_long else (512, 768)

    # flux-1-schnell & sdxl use JSON; flux-2-klein-9b mandates multipart/form-data
    models = [
        ("@cf/black-forest-labs/flux-1-schnell", "json"),
        ("@cf/stabilityai/stable-diffusion-xl-base-1.0", "json"),
        ("@cf/black-forest-labs/flux-2-klein-9b", "multipart"),
    ]
    for model_id, mode in models:
        url = (
            f"https://api.cloudflare.com/client/v4/accounts/{config.cf_account_id}"
            f"/ai/run/{model_id}"
        )
        for attempt in range(2):
            time.sleep(2.0 if attempt == 0 else 8.0)
            if mode == "multipart":
                files = {
                    "prompt": (None, styled),
                    "width": (None, str(w_cf)),
                    "height": (None, str(h_cf)),
                }
                resp = requests.post(url, headers=headers, files=files, timeout=45)
            else:
                payload = {"prompt": styled, "num_steps": 4 if "schnell" in model_id else 16}
                resp = requests.post(url, headers=headers, json=payload, timeout=45)

            if resp.status_code == 429:
                continue
            if resp.status_code in {400, 404, 410}:
                print(f"   ⚠️ Cloudflare {model_id} ({resp.status_code}): {resp.text[:160]}")
                break
            resp.raise_for_status()
            ctype = resp.headers.get("Content-Type", "")
            if "application/json" in ctype:
                b64 = resp.json()["result"]["image"]
                return Image.open(io.BytesIO(base64.b64decode(b64)))
            return Image.open(io.BytesIO(resp.content))
    raise RuntimeError("Cloudflare Workers AI cuota diaria o límite 429 alcanzado")


def _fetch_ai_horde(prompt_en: str, config: Config) -> Image.Image | None:
    api_key = (config.ai_horde_api_key or "0000000000").strip() or "0000000000"
    headers = {"apikey": api_key, "Client-Agent": "document-ai-bot:2.1"}
    negative = (
        "nsfw, nude, gore, blood, violence, censored, warning sign, banner, "
        "HUD, health bar, UI, menu, border, frame, letterboxing, blurry, watermark, text, signature"
    )
    if config.visual_style not in {"real", "atlas"}:
        negative += ", 3d render, photograph"
    w_ai, h_ai = (640, 384) if config.is_long else (384, 640)
    models = (
        ["ICBINP - I Can't Believe It's Not Photography", "AbsoluteReality", "Deliberate"]
        if config.visual_style in {"real", "atlas"}
        else ["Dreamshaper", "Deliberate", "Anything v5", "AlbedoBase XL 3.1"]
    )
    payload = {
        "prompt": f"{_styled_ai_prompt(prompt_en, config.visual_style, config.narrative_tone)} ### {negative}",
        "models": models,
        "params": {
            "width": w_ai,
            "height": h_ai,
            "steps": 20,
            "n": 1,
            "cfg_scale": 7.5,
            "seed": str(prompt_seed(prompt_en)),
        },
        "r2": True,
        "nsfw": False,
        "censor_nsfw": True,
    }
    init_resp = requests.post(
        "https://aihorde.net/api/v2/generate/async",
        headers=headers,
        json=payload,
        timeout=20,
    )
    init_resp.raise_for_status()
    job_id = init_resp.json()["id"]

    wait_sec = 75 if api_key != "0000000000" else 60
    deadline = time.monotonic() + wait_sec
    while time.monotonic() < deadline:
        time.sleep(4)
        chk = requests.get(
            f"https://aihorde.net/api/v2/generate/check/{job_id}",
            headers=headers,
            timeout=15,
        )
        chk.raise_for_status()
        status = chk.json()
        if status.get("faulted"):
            return None
        if status.get("done"):
            res = requests.get(
                f"https://aihorde.net/api/v2/generate/status/{job_id}",
                headers=headers,
                timeout=20,
            )
            res.raise_for_status()
            gens = res.json().get("generations", [])
            if not gens:
                return None
            gen = gens[0]
            if gen.get("censored"):
                raise ValueError("AI Horde marcó la imagen como censurada")
            img_ref = str(gen["img"])
            img_bytes = (
                requests.get(img_ref, timeout=25).content
                if img_ref.startswith("http")
                else base64.b64decode(img_ref)
            )
            return Image.open(io.BytesIO(img_bytes))
    raise TimeoutError(f"AI Horde excedió {wait_sec}s de espera")


def _fetch_pollinations(prompt_en: str, config: Config) -> Image.Image | None:
    raw_styled = _styled_ai_prompt(prompt_en, config.visual_style, config.narrative_tone)
    # Strip punctuation that causes 400 on image.pollinations.ai and keep compact
    clean_words = re.sub(r"[^a-zA-Z0-9\s-]", " ", raw_styled)
    clean_words = re.sub(r"\s+", " ", clean_words).strip()[:160]
    styled = quote(clean_words)
    seed = prompt_seed(prompt_en) % 1_000_000
    w_p, h_p = (640, 360) if config.is_long else (360, 640)
    url = f"https://image.pollinations.ai/prompt/{styled}?width={w_p}&height={h_p}&seed={seed}&nologo=true"
    attempts = 1 if config.is_long else 2
    for i in range(attempts):
        resp = requests.get(url, headers={"User-Agent": "Mozilla/5.0"}, timeout=30)
        if resp.status_code == 402:
            if i + 1 < attempts:
                time.sleep(46)
                continue
            raise RuntimeError("Pollinations límite 402 alcanzado")
        resp.raise_for_status()
        if len(resp.content) >= 4000 and "image/" in resp.headers.get("Content-Type", ""):
            return Image.open(io.BytesIO(resp.content))
    return None


ATMOSPHERIC_BUCKETS: list[tuple[tuple[str, ...], list[str]]] = [
    (
        ("medieval", "village", "abbey", "castle", "chapel", "england", "suffolk", "europe", "century"),
        ["old castle", "stone ruins", "foggy countryside", "medieval stone"],
    ),
    (
        ("ufo", "lights", "sky", "stars", "space", "signal", "alien", "hessdalen", "orb", "magnetic", "meteor"),
        ["night sky", "aurora sky", "starry mountains", "dark valley"],
    ),
    (
        ("ocean", "sea", "ship", "island", "lighthouse", "coast", "maritime", "bermuda"),
        ["stormy ocean", "foggy coast", "lighthouse fog", "dark sea"],
    ),
    (
        ("mayan", "aztec", "pyramid", "temple", "jungle", "ruins", "desert", "ancient"),
        ["ancient ruins", "stone temple", "misty jungle", "desert night"],
    ),
    (
        ("house", "mansion", "manor", "room", "library", "book", "archive", "corridor", "church"),
        ["old library", "abandoned house", "dark corridor", "candlelight"],
    ),
    (
        ("forest", "woods", "tree", "river", "lake", "snow", "mountain", "valley", "cabin", "farm", "fire", "burn"),
        ["foggy forest", "misty mountains", "dark woods", "night forest"],
    ),
]

UNIVERSAL_ATMOSPHERIC_QUERIES = [
    "dark forest",
    "night sky",
    "fog",
    "misty landscape",
    "dark clouds",
    "ancient ruins",
    "moonlight",
]

ATMOSPHERIC_SKIP_WORDS = {
    "portrait", "selfie", "person", "people", "woman", "women", "man", "men",
    "girl", "boy", "face", "smile", "youtuber", "celebrity", "logo", "icon",
    "flag", "map", "diagram", "chart", "text", "cartoon", "vector", "wedding",
    "fashion", "model", "beauty", "business", "office",
}


def _has_skip_term(text: str) -> bool:
    """Whole-word check so 'germany' or 'manor' is not falsely rejected by 'man'."""
    tokens = set(re.findall(r"[a-zA-Z]+", text.lower()))
    return bool(tokens & ATMOSPHERIC_SKIP_WORDS)


def _pick_atmospheric_queries(prompt_en: str, topic: str) -> list[str]:
    """Select short, high-hit-rate atmospheric queries matching scene/topic setting."""
    combined = f"{prompt_en} {topic}".lower()
    matched: list[str] = []
    for keywords, queries in ATMOSPHERIC_BUCKETS:
        if any(kw in combined for kw in keywords):
            matched.extend(queries)
            break
    for q in UNIVERSAL_ATMOSPHERIC_QUERIES:
        if q not in matched:
            matched.append(q)
    return matched


def _fetch_atmospheric_fallback(
    prompt_en: str,
    topic: str,
    config: Config,
    used_urls: set[str],
    attributions: list[str],
    disabled_providers: set[str] | None = None,
) -> tuple[Image.Image | None, str]:
    """Fetch a clean atmospheric landscape photo (no portraits/logos) before procedural fallback."""
    queries = _pick_atmospheric_queries(prompt_en, topic)
    disabled = disabled_providers or set()

    if config.pixabay_api_key and "pixabay" not in disabled:
        preferred_orient = "horizontal" if config.is_long else "vertical"
        # Pass 1: preferred orientation; Pass 2: any orientation (apply_visual_style fits cleanly)
        for orientation in (preferred_orient, "all"):
            for q in queries:
                try:
                    params = {
                        "key": config.pixabay_api_key,
                        "q": q,
                        "image_type": "photo",
                        "safesearch": "true",
                        "per_page": 20,
                    }
                    if orientation != "all":
                        params["orientation"] = orientation
                    resp = requests.get("https://pixabay.com/api/", params=params, timeout=15)
                    if not resp.ok:
                        continue
                    for hit in resp.json().get("hits", []):
                        tags = str(hit.get("tags", ""))
                        if _has_skip_term(tags):
                            continue
                        url = hit.get("largeImageURL") or hit.get("webformatURL")
                        if url and url not in used_urls:
                            img = _download_image_from_url(url)
                            if img is not None:
                                used_urls.add(url)
                                return img, "Pixabay (atmósfera)"
                except Exception:
                    continue

    if "wikimedia" not in disabled:
        for q in queries[:4]:
            try:
                resp = requests.get(
                    "https://commons.wikimedia.org/w/api.php",
                    headers={"User-Agent": USER_AGENT},
                    params={
                        "action": "query",
                        "generator": "search",
                        "gsrsearch": f"filetype:bitmap {q}",
                        "gsrnamespace": 6,
                        "gsrlimit": 10,
                        "prop": "imageinfo",
                        "iiprop": "url|mime|extmetadata",
                        "iiurlwidth": 1080,
                        "format": "json",
                    },
                    timeout=15,
                )
                if not resp.ok:
                    continue
                pages = resp.json().get("query", {}).get("pages", {})
                for page in pages.values():
                    title = str(page.get("title", ""))
                    if _has_skip_term(title):
                        continue
                    info = (page.get("imageinfo") or [{}])[0]
                    lic = str(info.get("extmetadata", {}).get("LicenseShortName", {}).get("value", ""))
                    if not any(ok in lic.lower() for ok in ("public domain", "cc0", "cc by")):
                        continue
                    url = info.get("thumburl") or info.get("url")
                    if url and url not in used_urls and info.get("mime", "").startswith("image/"):
                        img = _download_image_from_url(url)
                        if img is not None and img.width >= 400 and img.height >= 300:
                            used_urls.add(url)
                            if "cc by" in lic.lower():
                                attributions.append(f"Wikimedia: {title.replace('File:', '')[:45]} ({lic})")
                            return img, "Wikimedia (atmósfera)"
            except Exception:
                continue

    return None, ""


def _should_trip_circuit(provider_key: str, exc: Exception, failures: dict[str, int]) -> bool:
    """Return True if a visual provider should be skipped for the rest of this run."""
    msg = str(exc).lower()
    if provider_key == "huggingface":
        return any(tok in msg for tok in ("402", "401", "403", "410", "payment required", "pre-paid credits", "subscribe to pro"))
    if provider_key == "cloudflare":
        return any(tok in msg for tok in ("429", "cuota diaria", "401", "403", "quota"))
    if provider_key == "pollinations":
        return any(tok in msg for tok in ("402", "límite 402", "429"))
    if provider_key == "ai_horde":
        if any(tok in msg for tok in ("401", "403", "invalid api key")):
            return True
        if isinstance(exc, TimeoutError) or "excedió" in msg or "429" in msg:
            failures[provider_key] = failures.get(provider_key, 0) + 1
            return failures[provider_key] >= 2
    if provider_key in {"wikimedia", "wikipedia"} and "429" in msg:
        failures[provider_key] = failures.get(provider_key, 0) + 1
        return failures[provider_key] >= 2
    return False


def generate_scene_visual(
    prompt_en: str,
    out_path: Path,
    config: Config,
    search_query: str = "",
    topic: str = "",
    scene_index: int = 0,
    used_urls: set[str] | None = None,
    attributions: list[str] | None = None,
    allow_video: bool = True,
    run_state: VisualRunState | None = None,
) -> Path:
    """Generate a scene visual (image or real stock MP4 video) matching visual_style."""
    out_path.parent.mkdir(parents=True, exist_ok=True)
    state = run_state if run_state is not None else VisualRunState()
    seen_urls = used_urls if used_urls is not None else state.used_urls
    attr_list = attributions if attributions is not None else state.attributions
    query = sanitize_visual_prompt(search_query or " ".join(prompt_en.split()[:5]))

    # Prefer real HD stock video clips on alternating real-style segments when available
    if (
        allow_video
        and config.visual_style == "real"
        and config.pixabay_api_key
        and query
        and "pixabay_video" not in state.disabled_providers
    ):
        try:
            mp4_out = out_path.with_suffix(".mp4")
            vid = _fetch_pixabay_video(query, topic, prompt_en, config, mp4_out, seen_urls)
            if vid is not None:
                state.record_source("Pixabay Videos")
                print("   🎬 Clip de video real HD vía Pixabay Videos")
                return vid
        except Exception as exc:
            print(f"   ⚠️ Pixabay Videos no disponible ({exc})")

    real_fetchers = [
        ("wikipedia", "Wikipedia", lambda: _fetch_wikipedia_topic_image(topic, query, prompt_en, config, seen_urls, attr_list)),
        ("wikimedia", "Wikimedia Commons", lambda: _fetch_wikimedia_commons(query, topic, prompt_en, config, seen_urls, attr_list)),
        ("pexels", "Pexels", lambda: _fetch_pexels(query, topic, config, seen_urls)),
        ("pixabay", "Pixabay", lambda: _fetch_pixabay(query, topic, prompt_en, config, seen_urls)),
    ]
    ai_fetchers = [
        ("cloudflare", "Cloudflare FLUX", lambda: _fetch_cloudflare_ai(prompt_en, config)),
        ("huggingface", "Hugging Face", lambda: _fetch_huggingface_flux(prompt_en, config)),
        ("ai_horde", "AI Horde", lambda: _fetch_ai_horde(prompt_en, config)),
    ]

    if config.visual_style in {"real", "atlas"} or config.visual_mode == "real":
        ordered = real_fetchers + ai_fetchers
    elif config.visual_style == "pokemon" or config.visual_mode == "ai":
        ordered = ai_fetchers + real_fetchers
    else:
        ordered = (
            real_fetchers + ai_fetchers
            if (scene_index % 2 == 1 and query)
            else ai_fetchers + real_fetchers
        )

    for provider_key, label, fn in ordered:
        if provider_key in state.disabled_providers:
            continue
        try:
            img = fn()
            if img is not None:
                state.provider_failures[provider_key] = 0
                final_img = apply_visual_style(img, prompt_en, config)
                final_img.save(out_path, quality=95)
                state.successful_images.append(out_path)
                state.record_source(label)
                print(f"   🎨 Visual ({config.visual_style}/{config.narrative_tone}) vía {label}")
                return out_path
        except Exception as exc:
            print(f"   ⚠️ {label} no disponible ({exc})")
            if _should_trip_circuit(provider_key, exc, state.provider_failures):
                state.disabled_providers.add(provider_key)
                print(f"   🛑 {label} desactivado por el resto de esta ejecución (cuota/límite).")

    # Atmospheric real-landscape fallback styled into retro16/pokemon/real before procedural art
    try:
        atmo_img, atmo_label = _fetch_atmospheric_fallback(
            prompt_en, topic, config, seen_urls, attr_list, state.disabled_providers
        )
        if atmo_img is not None:
            final_img = apply_visual_style(atmo_img, prompt_en, config)
            final_img.save(out_path, quality=95)
            state.successful_images.append(out_path)
            state.record_source(atmo_label)
            print(f"   🌫️ Visual atmosférico ({config.visual_style}/{config.narrative_tone}) vía {atmo_label}")
            return out_path
    except Exception as exc:
        print(f"   ⚠️ Respaldo atmosférico no disponible ({exc})")

    # Never inject crude procedural drawings if real/AI visuals already succeeded earlier in this video
    if state.successful_images:
        donor = state.successful_images[scene_index % len(state.successful_images)]
        if donor.exists():
            try:
                with Image.open(donor) as prev_img:
                    reframed = ImageOps.mirror(prev_img.convert("RGB"))
                    reframed = ImageEnhance.Brightness(reframed).enhance(0.92)
                    reframed.save(out_path, quality=95)
                state.record_source("Reencuadre escena previa")
                print("   🔁 Reencuadrando visual real/IA previo para evitar dibujo procedural")
                return out_path
            except Exception:
                pass

    state.record_source("Respaldo procedural")
    print(f"   🕹️ Usando respaldo procedural ({config.visual_style})")
    return create_procedural_pixel_art(
        prompt_en, out_path, config.width, config.height, config.visual_style
    )


def generate_scene_image(
    prompt_en: str,
    out_path: Path,
    config: Config,
    search_query: str = "",
    topic: str = "",
    scene_index: int = 0,
    used_urls: set[str] | None = None,
    attributions: list[str] | None = None,
    run_state: VisualRunState | None = None,
) -> Path:
    """Backward-compatible wrapper returning a still JPG image."""
    return generate_scene_visual(
        prompt_en,
        out_path,
        config,
        search_query=search_query,
        topic=topic,
        scene_index=scene_index,
        used_urls=used_urls,
        attributions=attributions,
        allow_video=False,
        run_state=run_state,
    )
