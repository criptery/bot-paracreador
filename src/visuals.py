"""16-bit atmospheric pixel art visuals: AI generation + royalty-free real photos."""

from __future__ import annotations

import base64
import hashlib
import io
import math
import random
import re
import time
from pathlib import Path
from urllib.parse import quote

import requests
from PIL import Image, ImageDraw, ImageEnhance, ImageOps

from .config import Config

USER_AGENT = "RetroShortsBot/1.0 (royalty-free pixel art pipeline)"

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
    "demon": "shadowy spirit",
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
        "sky_top": (14, 10, 32),
        "sky_bot": (48, 18, 48),
        "tile_main": (64, 44, 68),
        "tile_hi": (110, 76, 102),
        "tile_dark": (30, 20, 38),
        "accent": (235, 95, 45),
        "sprite": (220, 210, 235),
        "moon": (245, 225, 175),
    },
    "metroid": {
        "sky_top": (6, 20, 30),
        "sky_bot": (14, 58, 68),
        "tile_main": (28, 72, 82),
        "tile_hi": (65, 145, 140),
        "tile_dark": (12, 32, 42),
        "accent": (115, 245, 140),
        "sprite": (240, 140, 45),
        "moon": (150, 240, 210),
    },
    "megaman": {
        "sky_top": (10, 22, 65),
        "sky_bot": (24, 72, 145),
        "tile_main": (48, 76, 120),
        "tile_hi": (95, 165, 230),
        "tile_dark": (20, 34, 62),
        "accent": (60, 235, 255),
        "sprite": (245, 220, 80),
        "moon": (210, 240, 255),
    },
}

THEME_KEYWORDS = {
    "metroid": ("lab", "science", "device", "meter", "camera", "tunnel", "cave", "fog", "mist", "signal"),
    "megaman": ("city", "street", "police", "reporter", "car", "neon", "building", "machine", "light"),
    "castlevania": ("house", "mansion", "castle", "room", "bed", "hall", "corridor", "ghost", "shadow", "candle", "night", "attic"),
}


def pick_platformer_theme(prompt_en: str) -> str:
    """Select atmospheric retro color theme from scene keywords."""
    lower = prompt_en.lower()
    scores = {
        name: sum(1 for kw in kws if kw in lower)
        for name, kws in THEME_KEYWORDS.items()
    }
    best = max(scores, key=scores.get)
    return best if scores[best] > 0 else "castlevania"


def prompt_seed(prompt: str) -> int:
    """Deterministic integer seed derived from prompt text."""
    return int(hashlib.md5(prompt.encode("utf-8")).hexdigest()[:8], 16)


def apply_retro_pixel_art_filter(
    img: Image.Image, prompt_en: str = "", width: int = 1080, height: int = 1920
) -> Image.Image:
    """Convert any photo or AI image to crisp 16-bit retro pixel art (270x480 -> 4x nearest)."""
    fitted = ImageOps.fit(img.convert("RGB"), (width, height), method=Image.Resampling.LANCZOS)
    fitted = ImageEnhance.Color(fitted).enhance(1.22)
    fitted = ImageEnhance.Contrast(fitted).enhance(1.16)
    fitted = ImageEnhance.Brightness(fitted).enhance(1.04)

    small = fitted.resize((270, 480), Image.Resampling.BILINEAR)
    quantized = small.quantize(colors=48, method=Image.Quantize.MEDIANCUT).convert("RGB")
    return quantized.resize((width, height), Image.Resampling.NEAREST)


def create_procedural_pixel_art(
    prompt_en: str, out_path: Path, width: int = 1080, height: int = 1920
) -> Path:
    """Render an offline 16-bit atmospheric pixel-art fallback matching scene context."""
    pw, ph = 180, 320
    rng = random.Random(prompt_seed(prompt_en))
    lower = prompt_en.lower()
    theme = PLATFORMER_THEMES[pick_platformer_theme(prompt_en)]

    img = Image.new("RGB", (pw, ph), theme["sky_top"])
    draw = ImageDraw.Draw(img)

    horizon = int(ph * 0.54)
    for y in range(horizon):
        f = y / max(1, horizon)
        color = tuple(
            int(theme["sky_top"][c] * (1 - f) + theme["sky_bot"][c] * f) for c in range(3)
        )
        draw.line([(0, y), (pw, y)], fill=color)

    for _ in range(30):
        sx, sy = rng.randint(2, pw - 3), rng.randint(4, horizon - 20)
        draw.point((sx, sy), fill=theme["moon"])
    mx, my, mr = rng.randint(35, pw - 35), rng.randint(28, 72), rng.randint(12, 18)
    draw.ellipse([mx - mr, my - mr, mx + mr, my + mr], fill=theme["moon"])

    is_nature_water = any(
        w in lower for w in ("river", "water", "lake", "bridge", "forest", "tree", "mist", "fog", "path", "pathway")
    )
    is_urban = any(
        w in lower for w in ("city", "street", "building", "house", "mansion", "chapel", "village", "room", "hall")
    )

    if is_nature_water and not is_urban:
        # Distant rolling hills / tree silhouettes
        for tx in range(0, pw, 10):
            th = rng.randint(16, 42)
            draw.polygon([(tx - 7, horizon), (tx, horizon - th), (tx + 7, horizon)], fill=theme["tile_dark"])
        # Dark earth / bank gradient
        for y in range(horizon, ph):
            depth = (y - horizon) / max(1, ph - horizon)
            c = tuple(int(theme["tile_dark"][i] * (1 - depth * 0.4)) for i in range(3))
            draw.line([(0, y), (pw, y)], fill=c)
        # Winding glowing river / pathway toward the horizon
        for y in range(horizon, ph):
            progress = (y - horizon) / max(1, ph - horizon)
            center_x = int(pw * 0.5 + math.sin(progress * 4.5) * (14 * progress))
            half_w = int(4 + progress * 38)
            draw.line([(center_x - half_w, y), (center_x + half_w, y)], fill=theme["tile_main"])
            glow_w = max(1, half_w // 3)
            draw.line([(center_x - glow_w, y), (center_x + glow_w, y)], fill=theme["tile_hi"])
            if y % 5 == 0:
                rx = center_x + rng.randint(-half_w + 2, max(-half_w + 3, half_w - 2))
                draw.line([(rx, y), (rx + rng.randint(3, 8), y)], fill=theme["moon"])
    else:
        # Architectural / village silhouettes + tiled ground
        x = 0
        while x < pw:
            bw = rng.randint(20, 36)
            bh = rng.randint(36, 92)
            by = horizon - bh
            draw.rectangle([x, by, x + bw, horizon], fill=theme["tile_dark"])
            for wy in range(by + 8, horizon - 10, 12):
                for wx in range(x + 5, x + bw - 5, 9):
                    if rng.random() < 0.45:
                        draw.rectangle([wx, wy, wx + 3, wy + 5], fill=theme["accent"])
            x += bw + rng.randint(3, 8)

        tile = 12
        for row_y in range(horizon, ph, tile):
            for col_x in range(0, pw, tile):
                draw.rectangle([col_x, row_y, col_x + tile - 1, row_y + tile - 1], fill=theme["tile_main"])
                draw.line([(col_x, row_y), (col_x + tile - 1, row_y)], fill=theme["tile_hi"])
                draw.line([(col_x, row_y + tile - 1), (col_x + tile - 1, row_y + tile - 1)], fill=theme["tile_dark"])

    upscaled = img.resize((width, height), Image.Resampling.NEAREST)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    upscaled.save(out_path, quality=95)
    return out_path


def _styled_platformer_prompt(prompt_en: str) -> str:
    """Style prompt matching the clean 16-bit atmospheric illustration look of scenes 8-10."""
    safe_prompt = sanitize_visual_prompt(prompt_en)
    return (
        f"{safe_prompt}, 16-bit SNES atmospheric pixel art background illustration, "
        "detailed architectural lighting, dramatic shadows and warm highlights, "
        "crisp retro pixel art, full-bleed artwork, family friendly"
    )


def _download_image_from_url(url: str) -> Image.Image | None:
    resp = requests.get(url, headers={"User-Agent": USER_AGENT}, timeout=25)
    resp.raise_for_status()
    if len(resp.content) < 5000 or "image/" not in resp.headers.get("Content-Type", ""):
        return None
    return Image.open(io.BytesIO(resp.content))


# ==========================================
# REAL ROYALTY-FREE / PUBLIC DOMAIN PHOTOS
# ==========================================
def _fetch_pexels(query: str, config: Config, used_urls: set[str]) -> Image.Image | None:
    if not (config.pexels_api_key and query):
        return None
    resp = requests.get(
        "https://api.pexels.com/v1/search",
        headers={"Authorization": config.pexels_api_key, "User-Agent": USER_AGENT},
        params={"query": query, "orientation": "portrait", "per_page": 6},
        timeout=15,
    )
    resp.raise_for_status()
    for photo in resp.json().get("photos", []):
        url = photo.get("src", {}).get("large") or photo.get("src", {}).get("medium")
        if url and url not in used_urls:
            img = _download_image_from_url(url)
            if img is not None:
                used_urls.add(url)
                return img
    return None


def _fetch_pixabay(query: str, config: Config, used_urls: set[str]) -> Image.Image | None:
    if not (config.pixabay_api_key and query):
        return None
    resp = requests.get(
        "https://pixabay.com/api/",
        params={
            "key": config.pixabay_api_key,
            "q": query,
            "image_type": "photo",
            "orientation": "vertical",
            "safesearch": "true",
            "per_page": 6,
        },
        timeout=15,
    )
    resp.raise_for_status()
    for hit in resp.json().get("hits", []):
        url = hit.get("largeImageURL") or hit.get("webformatURL")
        if url and url not in used_urls:
            img = _download_image_from_url(url)
            if img is not None:
                used_urls.add(url)
                return img
    return None


def _broaden_query(query: str) -> list[str]:
    """Return original query plus a simpler 2-word fallback for stock searches."""
    words = [w for w in query.split() if len(w) > 2]
    queries = [query]
    skip = {"glowing", "spectral", "ancient", "mysterious", "eerie", "haunted", "ethereal"}
    core = [w for w in words if w.lower() not in skip]
    if len(core) >= 2:
        simpler = " ".join(core[-2:])
        if simpler.lower() != query.lower():
            queries.append(simpler)
    elif core and core[0].lower() != query.lower():
        queries.append(core[0])
    return queries


def _fetch_openverse_cc0(query: str, used_urls: set[str]) -> Image.Image | None:
    """Search CC0 / Public Domain Mark real photos via Openverse (free, no key)."""
    if not query:
        return None
    for q in _broaden_query(query):
        resp = requests.get(
            "https://api.openverse.org/v1/images/",
            headers={"User-Agent": USER_AGENT},
            params={"q": q, "license": "cc0,pdm", "page_size": 8},
            timeout=15,
        )
        resp.raise_for_status()
        for item in resp.json().get("results", []):
            url = item.get("url")
            if url and url not in used_urls:
                try:
                    img = _download_image_from_url(url)
                    if img is not None and img.width >= 300 and img.height >= 300:
                        used_urls.add(url)
                        return img
                except Exception:
                    continue
    return None


def _fetch_wikimedia_pd(query: str, used_urls: set[str]) -> Image.Image | None:
    """Search strictly Public Domain / CC0 photos on Wikimedia Commons (free, no key)."""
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
                "gsrlimit": 8,
                "prop": "imageinfo",
                "iiprop": "url|mime|extmetadata",
                "iiurlwidth": 720,
                "format": "json",
            },
            timeout=15,
        )
        resp.raise_for_status()
        pages = resp.json().get("query", {}).get("pages", {})
        for page in pages.values():
            info = (page.get("imageinfo") or [{}])[0]
            lic = str(info.get("extmetadata", {}).get("LicenseShortName", {}).get("value", "")).lower()
            if "public domain" not in lic and "cc0" not in lic:
                continue
            url = info.get("thumburl") or info.get("url")
            if url and url not in used_urls and info.get("mime", "").startswith("image/"):
                try:
                    img = _download_image_from_url(url)
                    if img is not None:
                        used_urls.add(url)
                        return img
                except Exception:
                    continue
    return None


# ==========================================
# AI PIXEL ART GENERATORS
# ==========================================
def _fetch_cloudflare_ai(prompt_en: str, config: Config) -> Image.Image | None:
    if not (config.cf_account_id and config.cf_api_token):
        return None
    url = (
        f"https://api.cloudflare.com/client/v4/accounts/{config.cf_account_id}"
        "/ai/run/@cf/black-forest-labs/flux-1-schnell"
    )
    headers = {"Authorization": f"Bearer {config.cf_api_token}"}
    resp = requests.post(
        url, headers=headers, json={"prompt": _styled_platformer_prompt(prompt_en)}, timeout=40
    )
    resp.raise_for_status()
    ctype = resp.headers.get("Content-Type", "")
    if "application/json" in ctype:
        b64 = resp.json()["result"]["image"]
        return Image.open(io.BytesIO(base64.b64decode(b64)))
    return Image.open(io.BytesIO(resp.content))


def _fetch_ai_horde(prompt_en: str, config: Config) -> Image.Image | None:
    """Generate a prompt-faithful PG-13 image via AI Horde (rejects censored images)."""
    api_key = "0000000000"
    headers = {"apikey": api_key, "Client-Agent": "retro-shorts-bot:1.0"}
    negative = (
        "nsfw, nude, gore, blood, violence, censored, warning sign, banner, "
        "HUD, health bar, UI, menu, border, frame, letterboxing, cartoon stick figure, "
        "blurry, watermark, text, signature, 3d render, photograph"
    )
    payload = {
        "prompt": f"{_styled_platformer_prompt(prompt_en)} ### {negative}",
        "models": [
            "Dreamshaper",
            "Deliberate",
            "Anything v5",
            "AlbedoBase XL 3.1",
            "AlbedoBase XL (SDXL)",
        ],
        "params": {
            "width": 384,
            "height": 640,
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

    deadline = time.monotonic() + 90
    while time.monotonic() < deadline:
        time.sleep(3)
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
                raise ValueError("AI Horde marcó la imagen como censurada; cambiando de proveedor")
            img_ref = str(gen["img"])
            if img_ref.startswith("http"):
                img_bytes = requests.get(img_ref, timeout=25).content
            else:
                img_bytes = base64.b64decode(img_ref)
            return Image.open(io.BytesIO(img_bytes))
    raise TimeoutError("AI Horde excedió 75s de espera")


def _fetch_pollinations(prompt_en: str) -> Image.Image | None:
    styled = quote(_styled_platformer_prompt(prompt_en))
    seed = prompt_seed(prompt_en)
    url = (
        f"https://image.pollinations.ai/prompt/{styled}"
        f"?width=360&height=640&seed={seed}&nologo=true"
    )
    for _ in range(2):
        resp = requests.get(url, headers={"User-Agent": "Mozilla/5.0"}, timeout=45)
        if resp.status_code == 402:
            time.sleep(46)
            continue
        resp.raise_for_status()
        if len(resp.content) >= 4000 and "image/" in resp.headers.get("Content-Type", ""):
            return Image.open(io.BytesIO(resp.content))
    return None


def generate_scene_image(
    prompt_en: str,
    out_path: Path,
    config: Config,
    search_query: str = "",
    scene_index: int = 0,
    used_urls: set[str] | None = None,
) -> Path:
    """Generate a 16-bit pixel-art scene combining AI art and royalty-free real photos."""
    out_path.parent.mkdir(parents=True, exist_ok=True)
    seen_urls = used_urls if used_urls is not None else set()
    query = sanitize_visual_prompt(search_query or " ".join(prompt_en.split()[:5]))

    real_fetchers = [
        ("Pexels (foto real sin copyright)", lambda: _fetch_pexels(query, config, seen_urls)),
        ("Pixabay (foto real sin copyright)", lambda: _fetch_pixabay(query, config, seen_urls)),
        ("Openverse CC0 (foto real libre)", lambda: _fetch_openverse_cc0(query, seen_urls)),
        ("Wikimedia Dominio Público", lambda: _fetch_wikimedia_pd(query, seen_urls)),
    ]
    ai_fetchers = [
        ("Cloudflare Workers AI", lambda: _fetch_cloudflare_ai(prompt_en, config)),
        ("AI Horde", lambda: _fetch_ai_horde(prompt_en, config)),
        ("Pollinations.ai", lambda: _fetch_pollinations(prompt_en)),
    ]

    mode = config.visual_mode.lower()
    if mode == "real":
        ordered = real_fetchers + ai_fetchers
    elif mode == "ai":
        ordered = ai_fetchers + real_fetchers
    else:
        # Hybrid: alternate real royalty-free photos (pixelated) and AI 16-bit art
        ordered = (
            real_fetchers + ai_fetchers
            if (scene_index % 2 == 1 and query)
            else ai_fetchers + real_fetchers
        )

    for name, fn in ordered:
        try:
            img = fn()
            if img is not None:
                pixel_art = apply_retro_pixel_art_filter(
                    img, prompt_en, config.width, config.height
                )
                pixel_art.save(out_path, quality=95)
                print(f"   🕹️ Visual 16-bit generado vía {name}")
                return out_path
        except Exception as exc:
            print(f"   ⚠️ {name} no disponible ({exc})")

    print("   🕹️ Usando generador pixel art offline (respaldo)")
    return create_procedural_pixel_art(prompt_en, out_path, config.width, config.height)
