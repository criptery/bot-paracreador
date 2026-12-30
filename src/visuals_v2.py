"""V2 Layered Visual Engine: Local Flow/Veo/Colab assets -> Biome-locked AI & verified stock -> Biome procedural."""

from __future__ import annotations

import base64
import hashlib
import io
import math
import random
import re
import threading
import time
import unicodedata
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import quote

import requests
from PIL import Image, ImageDraw, ImageEnhance, ImageFilter, ImageOps

from .config import Config
from .vertex_ai import (
    is_vertex_active,
    vertex_generate_image,
    vertex_generate_video,
    vertex_inspect_image,
)

USER_AGENT = "DocumentAIBotV2/2.1 (hybrid Google AI Pro documentary pipeline)"
VIDEO_EXTS = (".mp4", ".mov", ".webm")
IMAGE_EXTS = (".png", ".jpg", ".jpeg", ".webp")

UNSAFE_REPLACEMENTS = {
    "blood": "crimson mist",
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
    "torture": "tension",
    "demon": "folklore entity",
}

# Strict biome definitions: prevents flowers/green forests on desert topics (e.g., Zona del Silencio)
BIOME_CONFIGS: dict[str, dict[str, object]] = {
    "desert": {
        "keywords": (
            "desert", "desierto", "durango", "mapimi", "silencio", "chihuahua",
            "sonora", "coahuila", "atacama", "sahara", "arizona", "nevada",
            "mojave", "new mexico", "cactus", "arid", "dunes", "mesa", "canyon", "roswell",
        ),
        "queries": [
            "arid desert", "desert landscape", "desert night", "rocky desert",
            "desert stars", "dry canyon", "desert twilight", "desert scrub",
        ],
        "forbidden_tags": {
            "flower", "flowers", "blossom", "floral", "meadow", "garden", "rose",
            "forest", "jungle", "rainforest", "pine", "woods", "tree", "trees",
            "waterfall", "snow", "glacier", "tropical", "lush", "grass", "grassland",
            "lake", "river", "ocean", "beach", "fisherman", "boat", "green",
        },
        "ai_negative": (
            "flowers, flower field, blossom, meadow, green grass, green forest, "
            "pine trees, dense woods, jungle, snow, waterfall, tropical, garden"
        ),
    },
    "ocean": {
        "keywords": ("ocean", "sea", "maritime", "ship", "island", "lighthouse", "bermuda", "coast", "caleuche"),
        "queries": ["stormy ocean", "dark sea", "foggy coast", "lighthouse fog", "ocean night"],
        "forbidden_tags": {"flower", "flowers", "desert", "cactus", "meadow", "city", "traffic"},
        "ai_negative": "flowers, desert, cactus, skyscrapers, sunny beach party",
    },
    "arctic": {
        "keywords": ("antarctica", "antartida", "arctic", "glacier", "ice", "highjump", "dyatlov", "snow", "siberia"),
        "queries": ["snowy mountains", "arctic ice", "frozen landscape", "winter night", "glacier"],
        "forbidden_tags": {"flower", "flowers", "desert", "cactus", "tropical", "palm", "jungle", "beach"},
        "ai_negative": "flowers, tropical, palm trees, desert, cactus, summer meadow",
    },
    "medieval": {
        "keywords": ("medieval", "abbey", "castle", "suffolk", "england", "woolpit", "century", "cathedral", "knight"),
        "queries": ["old castle", "stone ruins", "foggy countryside", "medieval stone", "ancient village"],
        "forbidden_tags": {"flower", "flowers", "skyscraper", "car", "traffic", "neon", "modern", "beach"},
        "ai_negative": "modern cars, skyscrapers, neon signs, smartphones, flower garden",
    },
    "ruins": {
        "keywords": ("mayan", "aztec", "pyramid", "temple", "nazca", "inca", "ruins", "archaeology", "ancient"),
        "queries": ["ancient ruins", "stone temple", "ancient stones", "historic ruins", "desert ruins"],
        "forbidden_tags": {"flower", "flowers", "skyscraper", "modern", "car", "office"},
        "ai_negative": "modern buildings, cars, skyscrapers, flower garden, tourist selfie",
    },
    "mountain": {
        "keywords": ("hessdalen", "mountain", "uritorco", "cordoba", "sierras", "alps", "krampus", "valley", "andes"),
        "queries": ["misty mountains", "mountain night", "dark valley", "starry mountains", "foggy hills"],
        "forbidden_tags": {"flower", "flowers", "beach", "tropical", "palm", "office"},
        "ai_negative": "flower field, tropical beach, palm trees, sunny garden",
    },
    "urban": {
        "keywords": ("city", "street", "building", "subway", "hospital", "mansion", "winchester", "house", "hotel", "corridor"),
        "queries": ["old mansion", "dark corridor", "abandoned house", "night street fog", "vintage library"],
        "forbidden_tags": {"flower", "flowers", "beach", "jungle", "meadow", "wedding"},
        "ai_negative": "flower field, sunny park, beach, bright cartoon",
    },
    "forest": {
        "keywords": ("forest", "woods", "bosque", "wendigo", "chupacabras", "cadejo", "charro", "night"),
        "queries": ["dark forest", "foggy woods", "misty forest night", "moonlight trees", "dark clouds"],
        "forbidden_tags": {"flower", "flowers", "blossom", "beach", "office", "wedding"},
        "ai_negative": "bright flower garden, sunny picnic, skyscrapers, cartoon",
    },
}

WIKI_BAD_FILE_TOKENS = {
    "logo", "icon", "flag", "bandera", "escudo", "coat", "arms", "seal", "sello",
    "collage", "montage", "montaje", "mosaic", "mosaico", "grid", "panel", "panels",
    "composite", "skyline", "downtown", "cityscape",
    "map", "mapa", "carte", "karte", "locator", "location", "diagram", "chart", "graph", "svg",
    "territory", "territories", "tribes", "tribal", "counties", "county", "atlas", "survey",
    "census", "borders", "boundaries", "political", "divisions", "reservation", "confederacy",
    "geological", "topographic", "administrative", "distritos", "departamentos", "provincias",
    "estados", "municipios", "ubicacion", "localizacion", "historicmap", "oldmap",
    "sketch", "engraving", "woodcut", "lithograph", "grabado", "croquis", "plano", "plan",
    "settlement", "scheme", "esquema", "ilustracion", "illustration", "manuscript", "facsimile",
    "signature", "firma", "commons", "wikipedia", "wikinews", "stub", "ambox",
    "padlock", "question", "disambig", "folder", "nuvola", "crystal", "emblem",
    "portrait", "mugshot", "headshot", "selfie", "cartoon", "drawing", "poster",
    "utc", "timezone", "timezones", "time", "zone", "zones", "world", "billboard",
    "beach", "swimsuit", "bikini", "jaws", "amity", "mi6", "sis", "thames",
    "london", "actor", "actress", "premiere", "festival", "award", "carpet",
    "smiling", "celebrity", "singer", "politician", "closeup",
    "rapper", "rapero", "podcast", "headphones", "concert",
}

# Tokens that are allowed ONLY when searching Wikipedia/Wikimedia for an explicit public-figure primary subject
WIKI_PERSON_ALLOWED_TOKENS = {
    "portrait", "headshot", "actor", "actress", "celebrity", "singer",
    "politician", "award", "festival", "premiere", "smiling", "closeup",
}

WIKI_BANNED_ARTICLE_DESCRIPTIONS = (
    "actor", "actress", "singer", "musician", "politician", "film", "movie",
    "television", "tv series", "episode", "novel", "album", "football", "soccer",
    "basketball", "athlete", "intelligence service", "secret intelligence", "mi6",
    "time zone", "coordinated universal time", "video game", "comic", "actriz",
    "cantante", "pelicula", "serie de television", "huso horario", "novela",
    "cabinet of the united states", "executive branch", "president of the united states",
    "white house", "oval office", "senate", "congress", "parliament", "government ministry",
    "rapper", "rapero", "hip hop", "hip-hop", "songwriter", "cantautor", "record producer",
    "disc jockey", "musical group", "banda de", "youtuber", "influencer", "streamer",
    "podcaster", "comedian", "comediante", "wrestler", "boxer", "fashion model",
    "reality television", "discography", "single by", "song by", "cancion de", "album de",
)

SHOT_VARIETY_CUES: tuple[str, ...] = (
    "dramatic low-angle wide establishing shot focusing on the central mystery phenomenon, twilight sky",
    "tight macro close-up of a period investigative artifact or physical clue, shallow depth of field, moody rim lighting",
    "atmospheric dimly lit archival interior or vintage monitoring station, warm tungsten desk lamp light, shadows",
    "nocturnal medium shot along a remote road or field with dramatic beam of headlights or flashlight cutting through dusk",
    "striking wide climax visual reconstruction of the central phenomenon in the sky or horizon, dramatic contrast",
    "high-altitude angled aerial documentary perspective showing distinct terrain geometry at golden hour",
    "over-the-shoulder silhouetted investigator examining mysterious evidence, cinematic 35mm film grain",
    "moody atmospheric dawn shot with strong foreground framing object and distant horizon",
)

PIXEL_SHOT_VARIETY_CUES: tuple[str, ...] = (
    "dramatic wide pixel-art establishing scene showcasing the central mystery entity or glowing phenomenon in the twilight sky",
    "close-up pixel-art cut-in of an eerie clue, vintage radio, relic, or glowing tracks in crisp pixel sprites",
    "moody interior pixel-art room with flickering desk lamp, maps on the wall, and deep shadows",
    "nocturnal pixel-art side-view road or trail with dramatic headlight beams or lantern glow cutting through mist",
    "epic climax wide pixel-art confrontation or sighting scene with vivid contrast and glowing highlights",
    "angled top-down RPG exploration perspective of the mysterious location and terrain landmarks",
    "silhouetted pixel-art explorer facing the unknown horizon at night under starry pixel skies",
    "atmospheric dawn pixel-art vista with foreground tree/rock framing and eerie distant silhouette",
)
SKIP_WORDS = {
    "portrait", "selfie", "person", "people", "woman", "women", "man", "men",
    "girl", "boy", "face", "smile", "youtuber", "celebrity", "logo", "icon",
    "flag", "map", "diagram", "svg", "cartoon", "vector", "wedding", "fashion",
    "flower", "flowers", "blossom", "floral", "bouquet", "garden", "meadow",
    "poster", "advertisement", "circus", "playbill", "flyer", "model", "beauty",
}


def _norm_ascii(text: str) -> str:
    decomposed = unicodedata.normalize("NFKD", text or "")
    return "".join(ch for ch in decomposed if not unicodedata.combining(ch)).lower()


def _has_forbidden_word(text: str, extra_forbidden: set[str] | None = None) -> bool:
    tokens = set(re.findall(r"[a-z]+", _norm_ascii(text)))
    banned = SKIP_WORDS | (extra_forbidden or set())
    return bool(tokens & banned)


AMERICAS_DESERT_HINTS = (
    "mexico", "mexicano", "chihuahua", "coyame", "durango", "mapimi", "silencio",
    "sonora", "coahuila", "baja", "atacama", "chile", "peru", "nazca",
    "arizona", "nevada", "mojave", "utah", "roswell", "new mexico", "nuevo mexico", "texas",
)
OLD_WORLD_DESERT_BANNED_TAGS = {
    "camel", "camels", "dromedary", "pyramid", "pyramids", "sphinx", "egypt",
    "egyptian", "dubai", "sahara", "arab", "arabia", "bedouin", "caravan",
    "mosque", "palace", "safari", "giraffe", "elephant", "lion", "kangaroo",
}


def _extra_regional_exclusions(topic: str, biome: str) -> tuple[set[str], str]:
    """Block out-of-region cliches (e.g., camels/Egyptian pyramids on Mexican/American deserts)."""
    if biome != "desert":
        return set(), ""
    t_norm = _norm_ascii(topic)
    if any(h in t_norm for h in ("egypt", "egipto", "sahara", "arabia", "dubai", "marruecos", "morocco")):
        return set(), ""
    if any(h in t_norm for h in AMERICAS_DESERT_HINTS) or not t_norm:
        return (
            OLD_WORLD_DESERT_BANNED_TAGS,
            "camels, dromedary, Egyptian pyramids, sphinx, Sahara caravan, Bedouin, palm oasis",
        )
    return set(), ""


def detect_biome(topic: str, prompt_en: str = "", explicit_biome: str = "") -> str:
    """Resolve the exact geographic biome of the documentary so visuals stay 100% in-context."""
    clean_exp = (explicit_biome or "").strip().lower()
    if clean_exp in BIOME_CONFIGS:
        return clean_exp
    # Prioritize topic geography first so a scene mentioning "sky" does not override "desert"
    topic_norm = _norm_ascii(topic)
    combined_norm = _norm_ascii(f"{topic} {prompt_en}")
    priority_order = ("desert", "arctic", "ocean", "ruins", "medieval", "mountain", "urban", "forest")
    for biome in priority_order:
        kws = BIOME_CONFIGS[biome]["keywords"]
        if any(kw in topic_norm for kw in kws):  # type: ignore[operator]
            return biome
    for biome in priority_order:
        kws = BIOME_CONFIGS[biome]["keywords"]
        if any(kw in combined_norm for kw in kws):  # type: ignore[operator]
            return biome
    return "mountain"


@dataclass
class VisualRunState:
    used_urls: set[str] = field(default_factory=set)
    used_archive_entities: set[str] = field(default_factory=set)
    archive_entity_hits: int = 0
    primary_subject_shown: bool = False
    last_copyright_reference: str = ""
    attributions: list[str] = field(default_factory=list)
    disabled_providers: set[str] = field(default_factory=set)
    provider_failures: dict[str, int] = field(default_factory=dict)
    source_counts: dict[str, int] = field(default_factory=dict)
    successful_images: list[Path] = field(default_factory=list)
    local_veo_clips: int = 0
    local_pro_images: int = 0
    google_image_calls: int = 0
    veo_api_clips: int = 0
    estimated_google_usd: float = 0.0
    google_models_cache: dict[str, list[str]] | None = None
    reference_image_bytes: bytes | None = None
    lock: threading.Lock = field(default_factory=threading.Lock, repr=False, compare=False)

    def record(self, label: str) -> None:
        with self.lock:
            self.source_counts[label] = self.source_counts.get(label, 0) + 1

    def reserve_google_budget(self, est_cost: float, max_usd: float, provider_key: str) -> bool:
        """Atomically check budget cap for concurrent workers."""
        with self.lock:
            if provider_key in self.disabled_providers:
                return False
            if self.estimated_google_usd + est_cost > max_usd + 1e-6:
                self.disabled_providers.add(provider_key)
                return False
            return True

    def add_google_usage(self, *, image_call: bool = False, veo_clip: bool = False, usd: float = 0.0) -> None:
        with self.lock:
            if image_call:
                self.google_image_calls += 1
            if veo_clip:
                self.veo_api_clips += 1
            self.estimated_google_usd += usd

    def append_image(self, img_path: Path) -> None:
        with self.lock:
            self.successful_images.append(img_path)


def sanitize_prompt(prompt_en: str) -> str:
    cleaned = prompt_en
    for bad, safe in UNSAFE_REPLACEMENTS.items():
        cleaned = re.sub(rf"\b{re.escape(bad)}\b", safe, cleaned, flags=re.IGNORECASE)
    return cleaned


def prompt_seed(prompt: str) -> int:
    return int(hashlib.md5(prompt.encode("utf-8")).hexdigest()[:8], 16)


def find_local_scene_media(media_dir: Path | None, scene_number: int) -> list[Path]:
    """Discover local Veo clips (.mp4) or Nano Banana / Colab images (.png/.jpg) for scene N."""
    if media_dir is None or not media_dir.exists():
        return []
    prefix = f"scene_{scene_number:02d}"
    found: list[Path] = []

    for ext in VIDEO_EXTS:
        candidate = media_dir / f"{prefix}{ext}"
        if candidate.is_file():
            return [candidate]

    for suffix in ("_a", "_b"):
        for ext in VIDEO_EXTS + IMAGE_EXTS:
            candidate = media_dir / f"{prefix}{suffix}{ext}"
            if candidate.is_file():
                found.append(candidate)
                break
    if found:
        return found

    for ext in IMAGE_EXTS:
        candidate = media_dir / f"{prefix}{ext}"
        if candidate.is_file():
            return [candidate]
    return []


def apply_visual_style(img: Image.Image, config: Config) -> Image.Image:
    w, h = config.width, config.height
    fitted = ImageOps.fit(img.convert("RGB"), (w, h), method=Image.Resampling.LANCZOS)

    if config.visual_style in {"cinematic", "real", "atlas"}:
        styled = ImageEnhance.Contrast(fitted).enhance(1.10 if config.visual_style == "cinematic" else 1.06)
        return ImageEnhance.Color(styled).enhance(1.06)

    if config.visual_style == "pokemon":
        grid = (270, 152) if w > h else (180, 320)
        styled = ImageEnhance.Color(fitted).enhance(1.30)
        styled = ImageEnhance.Contrast(styled).enhance(1.15)
        small = styled.resize(grid, Image.Resampling.BILINEAR)
        quant = small.quantize(colors=32, method=Image.Quantize.MEDIANCUT).convert("RGB")
        return quant.resize((w, h), Image.Resampling.NEAREST)

    grid = (480, 270) if w > h else (270, 480)
    styled = ImageEnhance.Color(fitted).enhance(1.22)
    styled = ImageEnhance.Contrast(styled).enhance(1.15)
    small = styled.resize(grid, Image.Resampling.BILINEAR)
    quant = small.quantize(colors=48, method=Image.Quantize.MEDIANCUT).convert("RGB")
    return quant.resize((w, h), Image.Resampling.NEAREST)


def create_atmospheric_procedural(
    prompt_en: str, out_path: Path, config: Config, biome: str = "mountain"
) -> Path:
    """Biome-accurate offline atmospheric fallback (arid mesas for desert, never pines/flowers)."""
    w, h = config.width, config.height
    pw, ph = (320, 180) if w > h else (180, 320)
    rng = random.Random(prompt_seed(prompt_en))

    if biome == "desert":
        sky_top, sky_bot = (18, 16, 36), (88, 46, 38)
        ridge_col, ground_col, haze_col = (54, 30, 24), (38, 22, 18), (118, 72, 52)
    elif config.narrative_tone == "mistico":
        sky_top, sky_bot = (16, 12, 38), (56, 26, 62)
        ridge_col, ground_col, haze_col = (26, 22, 40), (16, 14, 28), (95, 76, 118)
    else:
        sky_top, sky_bot = (10, 20, 32), (24, 52, 68)
        ridge_col, ground_col, haze_col = (18, 36, 46), (12, 22, 30), (64, 108, 122)

    img = Image.new("RGB", (pw, ph), sky_top)
    draw = ImageDraw.Draw(img)
    horizon = int(ph * 0.58)
    for y in range(horizon):
        f = y / max(1, horizon)
        col = tuple(int(sky_top[i] * (1 - f) + sky_bot[i] * f) for i in range(3))
        draw.line([(0, y), (pw, y)], fill=col)

    for _ in range(36):
        draw.point((rng.randint(2, pw - 3), rng.randint(4, horizon - 12)), fill=(235, 232, 220))

    if biome == "desert":
        # Flat-topped arid mesas & rolling sand dunes (zero pine trees)
        draw.polygon(
            [(0, horizon), (pw // 6, horizon - 26), (pw // 2, horizon - 26), (int(pw * 0.62), horizon)],
            fill=ridge_col,
        )
        draw.polygon(
            [(int(pw * 0.55), horizon), (int(pw * 0.72), horizon - 18), (pw, horizon - 18), (pw, horizon)],
            fill=ground_col,
        )
    else:
        for x in range(0, pw, 2):
            rh = int(18 + 10 * math.sin(x * 0.035) + 6 * math.cos(x * 0.08))
            draw.line([(x, horizon), (x, horizon - rh)], fill=ridge_col)
            draw.line([(x + 1, horizon), (x + 1, horizon - rh)], fill=ridge_col)

    for y in range(horizon, ph):
        d = (y - horizon) / max(1, ph - horizon)
        col = tuple(int(ground_col[i] * (1 - d * 0.35)) for i in range(3))
        draw.line([(0, y), (pw, y)], fill=col)
    for b in range(2):
        by = horizon + 10 + b * 16
        if by < ph - 4:
            draw.line([(0, by), (pw, by)], fill=haze_col)

    resample = (
        Image.Resampling.LANCZOS
        if config.visual_style in {"cinematic", "real", "atlas"}
        else Image.Resampling.NEAREST
    )
    out = img.resize((w, h), resample)
    if config.visual_style in {"cinematic", "real", "atlas"}:
        out = out.filter(ImageFilter.GaussianBlur(radius=3.5))
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out.save(out_path, quality=95)
    return out_path


def _styled_prompt(prompt_en: str, config: Config) -> str:
    safe = sanitize_prompt(prompt_en)
    tone = (
        "ethereal golden indigo spiritual aura"
        if config.narrative_tone == "mistico"
        else "moody archival investigative documentary lighting"
    )
    if config.visual_style == "pokemon":
        return f"{safe}, Game Boy Advance Pokemon FireRed/Emerald pixel art RPG scene, crisp 16-bit pixel sprites, {tone}, no HUD, no dialogue box, no text"
    if config.visual_style == "retro16":
        return f"{safe}, 16-bit SNES atmospheric dark pixel art illustration, crisp retro pixel shading, {tone}, no HUD, no text"
    if config.visual_style == "real":
        return f"{safe}, authentic archival historical documentary photograph, natural period film grain, candid realism, {tone}, no text"
    return f"{safe}, 35mm cinematic historical documentary still frame, {tone}, photorealistic, no text"


def _download_img(url: str) -> Image.Image | None:
    resp = requests.get(url, headers={"User-Agent": USER_AGENT}, timeout=25)
    resp.raise_for_status()
    if len(resp.content) < 5000 or "image/" not in resp.headers.get("Content-Type", ""):
        return None
    return Image.open(io.BytesIO(resp.content))


def _fetch_cloudflare(prompt_en: str, config: Config) -> Image.Image | None:
    if not (config.cf_account_id and config.cf_api_token):
        return None
    headers = {"Authorization": f"Bearer {config.cf_api_token}"}
    styled = _styled_prompt(prompt_en, config)
    w_cf, h_cf = (768, 512) if config.is_long else (512, 768)
    models = [
        ("@cf/black-forest-labs/flux-1-schnell", "json"),
        ("@cf/stabilityai/stable-diffusion-xl-base-1.0", "json"),
        ("@cf/black-forest-labs/flux-2-klein-9b", "multipart"),
    ]
    for model_id, mode in models:
        url = f"https://api.cloudflare.com/client/v4/accounts/{config.cf_account_id}/ai/run/{model_id}"
        for attempt in range(2):
            time.sleep(2.0 if attempt == 0 else 8.0)
            if mode == "multipart":
                resp = requests.post(
                    url,
                    headers=headers,
                    files={"prompt": (None, styled), "width": (None, str(w_cf)), "height": (None, str(h_cf))},
                    timeout=45,
                )
            else:
                resp = requests.post(
                    url,
                    headers=headers,
                    json={"prompt": styled, "num_steps": 4 if "schnell" in model_id else 16},
                    timeout=45,
                )
            if resp.status_code == 429:
                continue
            if resp.status_code in {400, 404, 410}:
                break
            resp.raise_for_status()
            if "application/json" in resp.headers.get("Content-Type", ""):
                return Image.open(io.BytesIO(base64.b64decode(resp.json()["result"]["image"])))
            return Image.open(io.BytesIO(resp.content))
    raise RuntimeError("Cloudflare Workers AI cuota diaria 429 alcanzada")


DEFAULT_NANO_BANANA_MODELS = [
    "gemini-3.1-flash-lite-image-preview",
    "gemini-3.1-flash-lite-image",
    "gemini-2.5-flash-image",
    "gemini-3.1-flash-image-preview",
    "gemini-3.1-flash-image",
    "gemini-2.5-flash-image-preview",
]

DEFAULT_VEO_API_MODELS = [
    "gemini-omni-1.2-flash",
    "veo-3.1-fast-generate-001",
    "veo-3.0-fast-generate-001",
    "veo-3.1-generate-001",
    "veo-3.0-generate-001",
]


def discover_google_genmedia_models(api_key: str) -> dict[str, list[str]]:
    """Query /v1beta/models to auto-discover active Nano Banana, Gemini Omni/Veo Video, TTS, and Flash models."""
    catalog: dict[str, list[str]] = {"image": [], "video": [], "tts": [], "text": []}
    if not api_key:
        return catalog
    try:
        resp = requests.get(
            "https://generativelanguage.googleapis.com/v1beta/models",
            headers={"x-goog-api-key": api_key},
            params={"pageSize": 200},
            timeout=20,
        )
        resp.raise_for_status()
        models = resp.json().get("models", [])
    except Exception:
        return catalog

    raw_image: list[str] = []
    raw_video: list[str] = []
    for item in models:
        full_name = str(item.get("name", ""))
        mid = full_name.removeprefix("models/").strip()
        if not mid:
            continue
        low = mid.lower()
        methods = set(item.get("supportedGenerationMethods") or [])
        if "image" in low and ("gemini" in low or "nano" in low) and (not methods or "generateContent" in methods):
            raw_image.append(mid)
        elif "omni" in low and "flash" in low:
            raw_video.append(mid)
        elif low.startswith("veo-") and (not methods or "predictLongRunning" in methods or "generateVideos" in methods):
            raw_video.append(mid)
        elif "tts" in low:
            catalog["tts"].append(mid)
        elif "flash" in low and "embedding" not in low and "image" not in low and "tts" not in low:
            catalog["text"].append(mid)

    def _rank(items: list[str], preferred: list[str], economy_tokens: tuple[str, ...]) -> list[str]:
        ordered: list[str] = []
        for pref in preferred:
            if pref in items and pref not in ordered:
                ordered.append(pref)
        rest = sorted(
            (m for m in items if m not in ordered),
            key=lambda m: (0 if any(tok in m.lower() for tok in economy_tokens) else 1, m),
        )
        return ordered + rest

    catalog["image"] = _rank(raw_image, DEFAULT_NANO_BANANA_MODELS, ("lite", "2.5-flash", "fast"))
    catalog["video"] = _rank(raw_video, DEFAULT_VEO_API_MODELS, ("omni", "lite", "fast"))
    return catalog


def _get_google_models(config: Config, state: VisualRunState) -> dict[str, list[str]]:
    if state.google_models_cache is None:
        state.google_models_cache = discover_google_genmedia_models(config.gemini_api_key)
    return state.google_models_cache


def _is_google_billing_or_quota_block(status_code: int, body_text: str) -> bool:
    low = (body_text or "").lower()
    if status_code in {401, 403}:
        return True
    if status_code == 429 and any(
        tok in low for tok in ("limit: 0", "billing", "perday", "per_day", "daily", "quota", "resource_exhausted")
    ):
        return True
    return False


def _encode_reference_jpeg(img: Image.Image) -> bytes:
    """Compress a visual-bible anchor frame to max 768px JPEG for fast Level-3 multimodal API calls."""
    copy_im = img.convert("RGB").copy()
    copy_im.thumbnail((768, 768), Image.Resampling.LANCZOS)
    buf = io.BytesIO()
    copy_im.save(buf, format="JPEG", quality=82)
    return buf.getvalue()


def _fetch_gemini_image(
    prompt_en: str,
    config: Config,
    state: VisualRunState,
    biome: str = "mountain",
    topic: str = "",
    scene_idx: int = 0,
    reference_image_bytes: bytes | None = None,
) -> tuple[Image.Image | None, str]:
    """Generate a visually distinct, biome-safe image via Vertex AI (Imagen 3) or AI Studio (Nano Banana)."""
    use_vertex = is_vertex_active(config)
    if (
        not (use_vertex or config.gemini_api_key)
        or config.google_genmedia_mode not in {"nano_banana", "veo_hybrid"}
        or "google_image" in state.disabled_providers
    ):
        return None, ""

    if config.gemini_image_model and config.gemini_image_model.lower() != "auto":
        candidates = [config.gemini_image_model.strip()]
    else:
        discovered = _get_google_models(config, state).get("image") or []
        if config.enable_image_search_grounding:
            grounded_first = [m for m in discovered if "3.1" in m or "3-pro" in m]
            rest = [m for m in discovered if m not in grounded_first]
            candidates = (grounded_first + rest)[:3] or [
                "gemini-3.1-flash-image-preview",
                "gemini-2.5-flash-image",
            ]
        else:
            candidates = discovered[:3] if discovered else ["gemini-2.5-flash-image", "gemini-3.1-flash-image-preview"]

    biome_neg = str(BIOME_CONFIGS.get(biome, {}).get("ai_negative", ""))
    _, regional_neg = _extra_regional_exclusions(topic, biome)
    combined_neg = ", ".join(p for p in (biome_neg, regional_neg) if p)
    styled = _styled_prompt(prompt_en, config)
    cue_pool = PIXEL_SHOT_VARIETY_CUES if config.visual_style in {"retro16", "pokemon"} else SHOT_VARIETY_CUES
    shot_cue = cue_pool[scene_idx % len(cue_pool)]
    full_prompt = (
        f"{styled}. Composition & lighting variety: {shot_cue}. "
        "Render ONE single uninterrupted full-bleed photograph filling the entire frame edge-to-edge. "
        + (
            f"Strictly avoid: {combined_neg}, collage, triptych, split-screen, multi-panel grid, "
            "storyboard panels, stacked frames, black horizontal bars, filmstrip borders, text, letters, captions, logos, watermarks."
            if combined_neg
            else "Strictly avoid: collage, triptych, split-screen, multi-panel grid, storyboard panels, "
            "stacked frames, black horizontal bars, filmstrip borders, text, letters, captions, logos, watermarks."
        )
    )
    aspect = "16:9" if config.is_long else "9:16"
    if use_vertex:
        est_cost = 0.040
        if not state.reserve_google_budget(est_cost, config.google_api_max_usd_per_video, "google_image"):
            print(
                f"   💰 Tope por video alcanzado (${state.estimated_google_usd:.2f}/${config.google_api_max_usd_per_video:.2f}); "
                "usando respaldo gratuito."
            )
            return None, ""
        raw_bytes, vtx_label = vertex_generate_image(
            full_prompt, aspect, config, reference_image_bytes=reference_image_bytes
        )
        if raw_bytes:
            img = Image.open(io.BytesIO(raw_bytes))
            img.load()
            state.add_google_usage(image_call=True, usd=est_cost)
            return img, vtx_label
        return None, ""

    headers = {"x-goog-api-key": config.gemini_api_key, "Content-Type": "application/json"}

    for model in candidates:
        supports_img_grounding = (
            config.enable_image_search_grounding
            and ("3.1" in model.lower() or "3-pro" in model.lower())
            and "lite" not in model.lower()
        )
        est_cost = 0.068 if supports_img_grounding else 0.039
        if state.estimated_google_usd + est_cost > config.google_api_max_usd_per_video + 1e-6:
            # If grounded 3.1 exceeds remaining budget, allow cheaper 2.5 model if it still fits
            if supports_img_grounding and state.estimated_google_usd + 0.039 <= config.google_api_max_usd_per_video + 1e-6:
                continue
            print(
                f"   💰 Tope por video alcanzado (${state.estimated_google_usd:.2f}/${config.google_api_max_usd_per_video:.2f}); "
                "usando respaldo gratuito."
            )
            state.disabled_providers.add("google_image")
            return None, ""

        url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
        payload_variants: list[tuple[dict, bool]] = []
        if reference_image_bytes:
            b64_ref = base64.b64encode(reference_image_bytes).decode("ascii")
            ref_parts = [
                {"inlineData": {"mimeType": "image/jpeg", "data": b64_ref}},
                {
                    "text": (
                        "VISUAL BIBLE REFERENCE ANCHOR: Preserve the EXACT same protagonist face, age, hair, "
                        "clothing, era, color palette, and 35mm documentary lighting shown in this reference image, "
                        f"while depicting this new angle/action: {full_prompt}"
                    )
                },
            ]
            payload_variants.append(
                (
                    {
                        "contents": [{"role": "user", "parts": ref_parts}],
                        "generationConfig": {
                            "responseModalities": ["IMAGE"],
                            "imageConfig": {"aspectRatio": aspect},
                        },
                    },
                    False,
                )
            )
        if supports_img_grounding and not reference_image_bytes:
            payload_variants.append(
                (
                    {
                        "contents": [{"role": "user", "parts": [{"text": full_prompt}]}],
                        "tools": [{"google_search": {"searchTypes": {"webSearch": {}, "imageSearch": {}}}}],
                        "generationConfig": {
                            "responseModalities": ["TEXT", "IMAGE"],
                            "imageConfig": {"aspectRatio": aspect, "imageSize": "1K"},
                        },
                    },
                    True,
                )
            )
        payload_variants.extend(
            [
                (
                    {
                        "contents": [{"parts": [{"text": full_prompt}]}],
                        "generationConfig": {
                            "responseModalities": ["IMAGE"],
                            "imageConfig": {"aspectRatio": aspect},
                        },
                    },
                    False,
                ),
                (
                    {
                        "contents": [{"parts": [{"text": f"{full_prompt}. Aspect ratio {aspect}."}]}],
                        "generationConfig": {"responseModalities": ["IMAGE"]},
                    },
                    False,
                ),
            ]
        )

        for p_idx, (payload, is_grounded) in enumerate(payload_variants):
            resp = requests.post(url, headers=headers, json=payload, timeout=90)
            if resp.status_code == 400 and p_idx + 1 < len(payload_variants):
                continue
            if resp.status_code == 404:
                break
            if _is_google_billing_or_quota_block(resp.status_code, resp.text):
                err_snip = (resp.text or "").replace("\n", " ")[:180]
                print(
                    f"   ℹ️ Nano Banana API ({model}) no disponible (HTTP {resp.status_code}: {err_snip}); "
                    "usando respaldo automático."
                )
                state.disabled_providers.add("google_image")
                return None, ""
            if not resp.ok:
                print(f"   ⚠️ Nano Banana ({model}) devolvió HTTP {resp.status_code}; probando siguiente modelo...")
                break

            data = resp.json()
            for cand in data.get("candidates", []):
                for part in cand.get("content", {}).get("parts", []):
                    inline = part.get("inlineData") or part.get("inline_data")
                    if inline and inline.get("data"):
                        raw = base64.b64decode(inline["data"])
                        img = Image.open(io.BytesIO(raw))
                        img.load()
                        used_cost = 0.068 if is_grounded else 0.039
                        state.google_image_calls += 1
                        state.estimated_google_usd += used_cost
                        lbl = f"Nano Banana + Search ({model})" if is_grounded else f"Nano Banana ({model})"
                        return img, lbl
            break
    return None, ""


def _extract_interaction_video_ref(obj: object) -> tuple[str, str]:
    """Recursively locate a video download URI or inline base64 payload in an Interactions API response."""
    if isinstance(obj, dict):
        # Direct video dict
        uri = obj.get("uri")
        mime = str(obj.get("mime_type") or obj.get("mimeType") or "").lower()
        otype = str(obj.get("type") or "").lower()
        if isinstance(uri, str) and uri.strip() and (
            "video" in mime or "video" in otype or "/files/" in uri or uri.endswith(".mp4")
        ):
            return uri.strip(), ""
        data_b64 = obj.get("data") or obj.get("bytesBase64Encoded")
        if isinstance(data_b64, str) and len(data_b64) > 5000 and ("video" in mime or "video" in otype):
            return "", data_b64.strip()
        for val in obj.values():
            u, b = _extract_interaction_video_ref(val)
            if u or b:
                return u, b
    elif isinstance(obj, list):
        for item in obj:
            u, b = _extract_interaction_video_ref(item)
            if u or b:
                return u, b
    return "", ""


def _download_google_video_asset(
    video_uri: str,
    video_b64: str,
    out_mp4: Path,
    api_key: str,
) -> bool:
    out_mp4.parent.mkdir(parents=True, exist_ok=True)
    if video_b64:
        out_mp4.write_bytes(base64.b64decode(video_b64))
        return out_mp4.exists() and out_mp4.stat().st_size > 10_000
    if not video_uri:
        return False

    headers = {"x-goog-api-key": api_key}
    # If Files API URI, briefly wait for file state ACTIVE if needed
    m_file = re.search(r"(files/[A-Za-z0-9_-]+)", video_uri)
    if m_file:
        meta_url = f"https://generativelanguage.googleapis.com/v1beta/{m_file.group(1)}"
        for _ in range(4):
            try:
                f_resp = requests.get(meta_url, headers=headers, timeout=15)
                if f_resp.ok and str(f_resp.json().get("state", "")).upper() in {"ACTIVE", ""}:
                    break
            except Exception:
                break
            time.sleep(3)

    dl = requests.get(video_uri, headers=headers, allow_redirects=True, timeout=120)
    dl.raise_for_status()
    out_mp4.write_bytes(dl.content)
    return out_mp4.exists() and out_mp4.stat().st_size > 10_000


def _fetch_omni_video_clip(
    model: str,
    clean_prompt: str,
    out_mp4: Path,
    aspect: str,
    dur_sec: int,
    config: Config,
    state: VisualRunState,
    est_cost: float,
) -> tuple[Path | None, str]:
    """Generate video clip via Gemini Omni Interactions API (POST /v1beta/interactions)."""
    url = "https://generativelanguage.googleapis.com/v1beta/interactions"
    headers = {"x-goog-api-key": config.gemini_api_key, "Content-Type": "application/json"}
    payload_variants = [
        {
            "model": model,
            "input": clean_prompt,
            "response_format": {
                "type": "video",
                "delivery": "uri",
                "resolution": "720p",
                "duration": f"{dur_sec}s",
                "aspect_ratio": aspect,
            },
            "background": True,
        },
        {
            "model": model,
            "input": clean_prompt,
            "response_format": {
                "type": "video",
                "resolution": "720p",
                "duration": f"{dur_sec}s",
                "aspect_ratio": aspect,
            },
            "background": True,
        },
        {
            "model": model,
            "input": [{"type": "text", "text": clean_prompt}],
            "response_modalities": ["video"],
            "generation_config": {"video_config": {"task": "text_to_video", "aspect_ratio": aspect}},
            "background": True,
            "store": True,
        },
    ]

    init_data: dict = {}
    for p_idx, payload in enumerate(payload_variants):
        resp = requests.post(url, headers=headers, json=payload, timeout=60)
        if resp.status_code == 400 and p_idx + 1 < len(payload_variants):
            continue
        if resp.status_code == 404:
            print(f"   ℹ️ Video API ({model}): HTTP 404 en /v1beta/interactions.")
            return None, ""
        if _is_google_billing_or_quota_block(resp.status_code, resp.text):
            err_snip = (resp.text or "").replace("\n", " ")[:180]
            print(f"   ℹ️ Video API ({model}) no disponible (HTTP {resp.status_code}: {err_snip}).")
            state.disabled_providers.add("google_veo")
            return None, ""
        if not resp.ok:
            err_snip = (resp.text or "").replace("\n", " ")[:180]
            print(f"   ⚠️ Video API ({model}) devolvió HTTP {resp.status_code}: {err_snip}")
            return None, ""
        init_data = resp.json()
        break

    if not init_data:
        return None, ""

    # Check if already completed synchronously
    v_uri, v_b64 = _extract_interaction_video_ref(init_data)
    if v_uri or v_b64:
        if _download_google_video_asset(v_uri, v_b64, out_mp4, config.gemini_api_key):
            state.veo_api_clips += 1
            state.estimated_google_usd += est_cost
            return out_mp4, f"Gemini Video ({model})"

    inter_id = str(init_data.get("id") or init_data.get("name") or "").strip()
    if not inter_id:
        return None, ""

    print(f"   🎬 Gemini Omni Video ({model}) generando clip de {dur_sec}s...")
    poll_url = (
        inter_id
        if inter_id.startswith("http")
        else (
            f"https://generativelanguage.googleapis.com/v1beta/{inter_id.lstrip('/')}"
            if inter_id.startswith("interactions/")
            else f"https://generativelanguage.googleapis.com/v1beta/interactions/{inter_id}"
        )
    )
    deadline = time.monotonic() + 210
    poll_data: dict = {}
    while time.monotonic() < deadline:
        time.sleep(8)
        p_resp = requests.get(poll_url, headers={"x-goog-api-key": config.gemini_api_key}, timeout=30)
        if not p_resp.ok:
            break
        poll_data = p_resp.json()
        st = str(poll_data.get("status") or "").lower()
        if st in {"completed", "succeeded", "done"} or poll_data.get("done"):
            break
        if st in {"failed", "cancelled", "error"} or poll_data.get("error"):
            print(f"   ⚠️ Video API ({model}) terminó con estado: {st or poll_data.get('error')}")
            return None, ""

    v_uri, v_b64 = _extract_interaction_video_ref(poll_data)
    if _download_google_video_asset(v_uri, v_b64, out_mp4, config.gemini_api_key):
        state.veo_api_clips += 1
        state.estimated_google_usd += est_cost
        return out_mp4, f"Gemini Video ({model})"
    return None, ""


def _fetch_veo_api_clip(
    prompt_veo: str,
    out_mp4: Path,
    config: Config,
    state: VisualRunState,
    biome: str = "mountain",
    topic: str = "",
) -> tuple[Path | None, str]:
    """Generate an animated hook clip via Vertex AI Veo (GCP Free Credit) or AI Studio Omni/Veo."""
    use_vertex = is_vertex_active(config)
    if (
        (not use_vertex and not config.gemini_api_key)
        or config.google_genmedia_mode != "veo_hybrid"
        or "google_veo" in state.disabled_providers
        or state.veo_api_clips >= config.veo_api_max_clips
    ):
        return None, ""

    dur_sec = config.veo_api_duration_sec if config.veo_api_duration_sec in {4, 5, 6, 8} else 4
    est_cost = round(0.10 * dur_sec, 3)
    with state.lock:
        if state.veo_api_clips >= config.veo_api_max_clips or "google_veo" in state.disabled_providers:
            return None, ""
        if state.estimated_google_usd + est_cost > config.google_api_max_usd_per_video + 1e-6:
            print(
                f"   💰 Video API omitido por tope de costo (${state.estimated_google_usd:.2f}/${config.google_api_max_usd_per_video:.2f})."
            )
            state.disabled_providers.add("google_veo")
            return None, ""

    aspect = "16:9" if config.is_long else "9:16"
    biome_neg = str(BIOME_CONFIGS.get(biome, {}).get("ai_negative", ""))
    _, regional_neg = _extra_regional_exclusions(topic, biome)
    neg = ", ".join(
        p
        for p in (
            "text, captions, watermark, logo, split screen, film border, Super 8 frame, sprocket holes, timecode numbers, VHS overlay",
            biome_neg,
            regional_neg,
        )
        if p
    )
    clean_prompt = sanitize_prompt(prompt_veo).strip()

    if use_vertex:
        try:
            veo_dur = dur_sec if dur_sec in {4, 6, 8} else 4
            vid_bytes, vtx_lbl = vertex_generate_video(
                clean_prompt,
                config,
                aspect_ratio=aspect,
                duration_seconds=veo_dur,
                negative_prompt=neg,
            )
            if vid_bytes and len(vid_bytes) >= 16_000:
                out_mp4.parent.mkdir(parents=True, exist_ok=True)
                out_mp4.write_bytes(vid_bytes)
                state.add_google_usage(veo_clip=True, usd=est_cost)
                return out_mp4, vtx_lbl
        except Exception as exc:
            print(f"   ℹ️ Vertex Veo no disponible ({exc}); usando imagen IA/respaldo.")
            with state.lock:
                state.disabled_providers.add("google_veo")
        return None, ""

    if config.veo_api_model and config.veo_api_model.lower() != "auto":
        candidates = [config.veo_api_model.strip()]
    else:
        discovered = _get_google_models(config, state).get("video") or []
        candidates = list(discovered[:3])
        if "gemini-omni-1.2-flash" not in candidates:
            candidates.insert(0, "gemini-omni-1.2-flash")
        if not discovered:
            candidates.append("veo-3.1-fast-generate-001")

    headers = {"x-goog-api-key": config.gemini_api_key, "Content-Type": "application/json"}

    for model in candidates:
        if "omni" in model.lower():
            clip, lbl = _fetch_omni_video_clip(
                model, f"{clean_prompt}. Avoid: {neg}.", out_mp4, aspect, dur_sec, config, state, est_cost
            )
            if clip is not None or "google_veo" in state.disabled_providers:
                return clip, lbl
            continue

        init_url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:predictLongRunning"
        veo_dur = dur_sec if dur_sec in {4, 6, 8} else 4
        param_variants = [
            {"aspectRatio": aspect, "resolution": "720p", "durationSeconds": veo_dur, "negativePrompt": neg},
            {"aspectRatio": aspect, "durationSeconds": veo_dur},
        ]
        op_name = ""
        for p_idx, params in enumerate(param_variants):
            resp = requests.post(
                init_url,
                headers=headers,
                json={"instances": [{"prompt": clean_prompt}], "parameters": params},
                timeout=45,
            )
            if resp.status_code == 400 and p_idx == 0:
                continue
            if resp.status_code == 404:
                print(f"   ℹ️ Veo API ({model}): modelo no activo en este endpoint (HTTP 404).")
                break
            if _is_google_billing_or_quota_block(resp.status_code, resp.text):
                err_snip = (resp.text or "").replace("\n", " ")[:180]
                print(
                    f"   ℹ️ Veo API ({model}) no disponible (HTTP {resp.status_code}: {err_snip}); "
                    "continuando con imágenes Nano Banana / respaldo."
                )
                state.disabled_providers.add("google_veo")
                return None, ""
            if not resp.ok:
                print(f"   ⚠️ Veo API ({model}) devolvió HTTP {resp.status_code}; probando siguiente modelo...")
                break
            op_name = str(resp.json().get("name", "")).strip()
            break

        if not op_name:
            continue

        print(f"   🎬 Veo API ({model}) generando clip de {veo_dur}s...")
        poll_url = (
            op_name
            if op_name.startswith("http")
            else f"https://generativelanguage.googleapis.com/v1beta/{op_name.lstrip('/')}"
        )
        deadline = time.monotonic() + 240
        poll_data: dict = {}
        while time.monotonic() < deadline:
            time.sleep(10)
            p_resp = requests.get(poll_url, headers={"x-goog-api-key": config.gemini_api_key}, timeout=30)
            if not p_resp.ok:
                break
            poll_data = p_resp.json()
            if poll_data.get("done"):
                break

        if not poll_data.get("done") or poll_data.get("error"):
            continue

        res_obj = poll_data.get("response") or {}
        samples = (
            (res_obj.get("generateVideoResponse") or {}).get("generatedSamples")
            or res_obj.get("generatedVideos")
            or res_obj.get("videos")
            or []
        )
        if not samples:
            continue

        first_vid = samples[0].get("video") or samples[0]
        video_uri = str(first_vid.get("uri") or "").strip()
        video_b64 = str(first_vid.get("bytesBase64Encoded") or "").strip()

        if _download_google_video_asset(video_uri, video_b64, out_mp4, config.gemini_api_key):
            state.veo_api_clips += 1
            state.estimated_google_usd += est_cost
            return out_mp4, f"Veo API ({model})"

    return None, ""


def _fetch_ai_horde(prompt_en: str, config: Config, biome: str = "mountain") -> Image.Image | None:
    api_key = (config.ai_horde_api_key or "0000000000").strip() or "0000000000"
    headers = {"apikey": api_key, "Client-Agent": "document-ai-v2:2.1"}
    w_ai, h_ai = (640, 384) if config.is_long else (384, 640)
    models = (
        ["ICBINP - I Can't Believe It's Not Photography", "AbsoluteReality", "Deliberate"]
        if config.visual_style in {"cinematic", "real", "atlas"}
        else ["Dreamshaper", "Deliberate", "AlbedoBase XL 3.1"]
    )
    biome_neg = str(BIOME_CONFIGS.get(biome, {}).get("ai_negative", ""))
    neg = f"nsfw, gore, text, watermark, logo, blurry, {biome_neg}".strip(", ")
    payload = {
        "prompt": f"{_styled_prompt(prompt_en, config)} ### {neg}",
        "models": models,
        "params": {"width": w_ai, "height": h_ai, "steps": 20, "n": 1, "cfg_scale": 7.5},
        "r2": True,
        "nsfw": False,
        "censor_nsfw": True,
    }
    init_resp = requests.post("https://aihorde.net/api/v2/generate/async", headers=headers, json=payload, timeout=20)
    init_resp.raise_for_status()
    job_id = init_resp.json()["id"]
    wait_sec = 75 if api_key != "0000000000" else 55
    deadline = time.monotonic() + wait_sec
    while time.monotonic() < deadline:
        time.sleep(4)
        chk = requests.get(f"https://aihorde.net/api/v2/generate/check/{job_id}", headers=headers, timeout=15)
        chk.raise_for_status()
        status = chk.json()
        if status.get("faulted"):
            return None
        if status.get("done"):
            res = requests.get(f"https://aihorde.net/api/v2/generate/status/{job_id}", headers=headers, timeout=20)
            res.raise_for_status()
            gens = res.json().get("generations", [])
            if not gens or gens[0].get("censored"):
                return None
            ref = str(gens[0]["img"])
            raw = requests.get(ref, timeout=25).content if ref.startswith("http") else base64.b64decode(ref)
            return Image.open(io.BytesIO(raw))
    raise TimeoutError(f"AI Horde excedió {wait_sec}s")


def _fetch_biome_locked_stock(
    search_query: str,
    biome: str,
    config: Config,
    state: VisualRunState,
    topic: str = "",
) -> tuple[Image.Image | None, str]:
    """Fetch Pixabay/Wikimedia photos strictly matching the case geography (no flowers or camels in Mexico)."""
    bcfg = BIOME_CONFIGS.get(biome, BIOME_CONFIGS["mountain"])
    regional_banned, _ = _extra_regional_exclusions(topic, biome)
    forbidden: set[str] = set(bcfg.get("forbidden_tags", set())) | regional_banned  # type: ignore[arg-type]
    biome_queries: list[str] = list(bcfg.get("queries", ["night sky", "dark clouds"]))  # type: ignore[arg-type]

    queries: list[str] = []
    if search_query:
        clean_q = sanitize_prompt(search_query).strip()
        # Only prepend scene query if it doesn't contradict the biome
        if clean_q and not _has_forbidden_word(clean_q, forbidden):
            queries.append(clean_q)
    for q in biome_queries:
        if q not in queries:
            queries.append(q)

    if config.pixabay_api_key and "pixabay" not in state.disabled_providers:
        preferred = "horizontal" if config.is_long else "vertical"
        for orientation in (preferred, "all"):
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
                        if _has_forbidden_word(tags, forbidden):
                            continue
                        url = hit.get("largeImageURL") or hit.get("webformatURL")
                        if url and url not in state.used_urls:
                            img = _download_img(url)
                            if img is not None:
                                state.used_urls.add(url)
                                return img, f"Pixabay ({biome})"
                except Exception:
                    continue

    if "wikimedia" not in state.disabled_providers:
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
                for page in resp.json().get("query", {}).get("pages", {}).values():
                    title = str(page.get("title", ""))
                    if _has_forbidden_word(title, forbidden):
                        continue
                    info = (page.get("imageinfo") or [{}])[0]
                    lic = str(info.get("extmetadata", {}).get("LicenseShortName", {}).get("value", ""))
                    if not any(ok in lic.lower() for ok in ("public domain", "cc0", "cc by")):
                        continue
                    url = info.get("thumburl") or info.get("url")
                    if url and url not in state.used_urls and info.get("mime", "").startswith("image/"):
                        img = _download_img(url)
                        if img is not None and img.width >= 400 and img.height >= 300:
                            state.used_urls.add(url)
                            if "cc by" in lic.lower():
                                state.attributions.append(f"Wikimedia: {title.replace('File:', '')[:45]} ({lic})")
                            return img, f"Wikimedia ({biome})"
            except Exception:
                continue
    return None, ""


def _is_valid_wiki_file_title(
    title: str,
    forbidden: set[str],
    allow_person_photos: bool = False,
) -> bool:
    low = title.lower()
    if not any(low.endswith(ext) for ext in (".jpg", ".jpeg", ".png", ".webp")):
        return False
    tokens = set(re.findall(r"[a-z]+", _norm_ascii(title)))
    bad_tokens = (
        (WIKI_BAD_FILE_TOKENS - WIKI_PERSON_ALLOWED_TOKENS)
        if allow_person_photos
        else WIKI_BAD_FILE_TOKENS
    )
    if tokens & (bad_tokens | forbidden):
        return False
    return True


def _is_line_art_or_document_scan(img: Image.Image) -> bool:
    """Reject bimodal black-ink-on-white-paper sketches, antique maps, and scanned book pages."""
    sample = img.convert("RGB").resize((120, 120), Image.Resampling.NEAREST)
    total = float(sample.width * sample.height)
    sat_hist = sample.convert("HSV").split()[1].histogram()
    mean_sat = sum(i * c for i, c in enumerate(sat_hist)) / total
    if mean_sat > 24.0:
        return False
    l_hist = sample.convert("L").histogram()
    near_white = sum(l_hist[222:]) / total
    near_black = sum(l_hist[:48]) / total
    return near_white > 0.35 and (near_white + near_black) > 0.72


def _strip_html(raw: str) -> str:
    text = re.sub(r"<[^>]+>", " ", raw or "")
    return re.sub(r"\s+", " ", text).strip()


def _validate_and_download_wiki_imageinfo(
    pages: dict,
    forbidden: set[str],
    state: VisualRunState,
    source_tag: str,
    relax_biome_for_primary: bool = False,
) -> tuple[Image.Image | None, str]:
    eff_forbidden = set() if relax_biome_for_primary else forbidden
    for page in pages.values():
        title = str(page.get("title", ""))
        if not _is_valid_wiki_file_title(
            title, eff_forbidden, allow_person_photos=relax_biome_for_primary
        ):
            continue
        info = (page.get("imageinfo") or [{}])[0]
        mime = str(info.get("mime", ""))
        if not mime.startswith("image/") or any(b in mime for b in ("svg", "gif", "tiff")):
            continue
        w_px = int(info.get("width") or 0)
        h_px = int(info.get("height") or 0)
        if w_px < 420 or h_px < 320:
            continue
        aspect = max(w_px, h_px) / max(1, min(w_px, h_px))
        if aspect > 3.0:
            continue
        extmeta = info.get("extmetadata") or {}
        cats = _strip_html(str(extmeta.get("Categories", {}).get("value", ""))).lower()
        if any(m in cats for m in ("maps of ", "historical maps", "locator maps", "old maps", "cartography", "political maps", "administrative maps")):
            continue
        lic = _strip_html(str(extmeta.get("LicenseShortName", {}).get("value", "")))
        desc = _strip_html(str(extmeta.get("ImageDescription", {}).get("value", "")))[:220]
        obj_name = _strip_html(str(extmeta.get("ObjectName", {}).get("value", "")))[:100]
        clean_fn = re.sub(r"^(?:File|Archivo):", "", title, flags=re.IGNORECASE).strip()

        # Only reject actual maps/diagrams/flowcharts in description (never reject roses/flowers on an iconic painting!)
        if desc and _has_forbidden_word(desc, {"map", "mapa", "sketch", "diagram", "flowchart"}):
            continue

        lic_low = lic.lower()
        is_free_license = (
            any(ok in lic_low for ok in ("public domain", "pd", "cc0", "cc by", "cc-by"))
            and not any(bad in lic_low for bad in ("non-commercial", "nc", "fair use", "non-free", "copyrighted"))
        )
        if not is_free_license:
            # Copyright-safe AI Reference Capture: never use copyrighted bytes, save visual description for AI recreation!
            ref_parts = [p for p in (obj_name or clean_fn, desc) if p]
            if ref_parts and not state.last_copyright_reference:
                state.last_copyright_reference = " — ".join(ref_parts)[:240]
            continue

        url = info.get("thumburl") or info.get("url")
        if url and url not in state.used_urls:
            img = _download_img(url)
            if (
                img is not None
                and img.width >= 420
                and img.height >= 320
                and not _is_line_art_or_document_scan(img)
            ):
                state.used_urls.add(url)
                state.archive_entity_hits += 1
                if "cc by" in lic_low or "cc-by" in lic_low:
                    state.attributions.append(f"Wikimedia: {clean_fn[:45]} ({lic})")
                return img, source_tag
    return None, ""


def _is_relevant_wiki_article(
    page: dict,
    query: str,
    topic: str,
    is_primary_subject: bool = False,
) -> bool:
    """Reject irrelevant Wikipedia articles (actors, movies, MI6 London, UTC time zones, etc.)."""
    title_norm = _norm_ascii(str(page.get("title") or ""))
    desc_norm = _norm_ascii(str(page.get("description") or ""))
    topic_norm = _norm_ascii(topic)

    title_tokens = set(re.findall(r"[a-z]{4,}", title_norm))
    topic_tokens = set(re.findall(r"[a-z]{4,}", topic_norm))
    title_explicitly_in_topic = bool(
        is_primary_subject
        and title_tokens
        and len(title_tokens & topic_tokens) >= min(2, len(title_tokens))
    )

    # Reject actors/films/TV/MI6/time zones unless explicitly requested by the topic itself
    if not title_explicitly_in_topic:
        for banned in WIKI_BANNED_ARTICLE_DESCRIPTIONS:
            if banned in desc_norm and banned not in topic_norm:
                return False

    q_tokens = [
        t for t in re.findall(r"[a-z]{4,}", _norm_ascii(query))
        if t not in {"sobre", "entre", "desde", "hacia", "para", "como", "zona", "caso", "lake", "lago", "rio", "ciudad", "city", "county", "condado", "state", "estado"}
    ]
    if q_tokens and title_norm:
        matched = [tok for tok in q_tokens if tok in title_norm]
        if not matched:
            return False
        # Multi-word queries (e.g. "Cabinet Peaks Medical Center" or "Bull Lake Montana")
        # MUST match at least 2 distinct words in the Wikipedia article title so a single
        # shared word ("Cabinet" -> "Cabinet of the United States", "Montana" -> "Billings, Montana")
        # can NEVER hijack a scene with an unrelated article!
        if len(q_tokens) >= 2 and len(matched) < 2:
            return False
    return True


def _fetch_wikipedia_real_photo(
    queries: list[str],
    biome: str,
    topic: str,
    state: VisualRunState,
    is_primary_subject: bool = False,
) -> tuple[Image.Image | None, str]:
    """Search Spanish & English Wikipedia + Wikimedia Commons for strictly relevant, free-license real photos."""
    if not queries or "wikimedia" in state.disabled_providers:
        return None, ""

    bcfg = BIOME_CONFIGS.get(biome, BIOME_CONFIGS["mountain"])
    regional_banned, _ = _extra_regional_exclusions(topic, biome)
    forbidden: set[str] = set(bcfg.get("forbidden_tags", set())) | regional_banned  # type: ignore[arg-type]
    eff_forbidden = set() if is_primary_subject else forbidden

    seen_q: set[str] = set()
    clean_queries: list[str] = []
    for raw_q in queries:
        q = str(raw_q or "").strip()
        k = _norm_ascii(q)
        if len(k) >= 4 and k not in seen_q:
            seen_q.add(k)
            clean_queries.append(q)

    # 1) Direct Wikipedia article search (es.wikipedia.org & en.wikipedia.org) prioritizing main lead pageimage
    for q in clean_queries[:3]:
        q_kws = {t for t in re.findall(r"[a-z]{4,}", _norm_ascii(q)) if t not in {"sobre", "entre", "desde", "nuestra", "senora"}}
        for lang in ("es", "en"):
            api_url = f"https://{lang}.wikipedia.org/w/api.php"
            file_prefix = "Archivo:" if lang == "es" else "File:"
            try:
                resp = requests.get(
                    api_url,
                    headers={"User-Agent": USER_AGENT},
                    params={
                        "action": "query",
                        "generator": "search",
                        "gsrsearch": q,
                        "gsrlimit": 3,
                        "prop": "pageimages|images|description",
                        "piprop": "name",
                        "imlimit": 10,
                        "format": "json",
                    },
                    timeout=12,
                )
                if not resp.ok:
                    continue
                pages = resp.json().get("query", {}).get("pages", {})
                file_titles: list[str] = []
                for p in sorted(pages.values(), key=lambda x: int(x.get("index", 99))):
                    if not _is_relevant_wiki_article(p, q, topic, is_primary_subject=is_primary_subject):
                        continue
                    art_kws = q_kws | {t for t in re.findall(r"[a-z]{4,}", _norm_ascii(str(p.get("title") or "")))}
                    pimg = str(p.get("pageimage") or "").strip()
                    if pimg:
                        ft = pimg if ":" in pimg else f"{file_prefix}{pimg}"
                        if _is_valid_wiki_file_title(ft, eff_forbidden, allow_person_photos=is_primary_subject) and ft not in file_titles:
                            file_titles.append(ft)
                    for im in p.get("images") or []:
                        ft = str(im.get("title") or "").strip()
                        if not ft or not _is_valid_wiki_file_title(ft, eff_forbidden, allow_person_photos=is_primary_subject) or ft in file_titles:
                            continue
                        # Context gate on secondary article images: filename MUST share a keyword with the entity/article!
                        ft_tokens = set(re.findall(r"[a-z]{4,}", _norm_ascii(ft)))
                        if not art_kws or (ft_tokens & art_kws):
                            file_titles.append(ft)
                if not file_titles:
                    continue

                info_resp = requests.get(
                    api_url,
                    headers={"User-Agent": USER_AGENT},
                    params={
                        "action": "query",
                        "titles": "|".join(file_titles[:8]),
                        "prop": "imageinfo",
                        "iiprop": "url|mime|extmetadata|size",
                        "iiurlwidth": 1280,
                        "format": "json",
                    },
                    timeout=15,
                )
                if not info_resp.ok:
                    continue
                img, lbl = _validate_and_download_wiki_imageinfo(
                    info_resp.json().get("query", {}).get("pages", {}),
                    forbidden,
                    state,
                    f"Wikipedia {lang.upper()} ({q[:22]})",
                    relax_biome_for_primary=is_primary_subject,
                )
                if img is not None:
                    return img, lbl
            except Exception:
                continue

    # 2) Direct Wikimedia Commons search fallback for iconic primary subjects (e.g. Virgen de Guadalupe tilma)
    if is_primary_subject:
        for q in clean_queries[:2]:
            try:
                c_resp = requests.get(
                    "https://commons.wikimedia.org/w/api.php",
                    headers={"User-Agent": USER_AGENT},
                    params={
                        "action": "query",
                        "generator": "search",
                        "gsrsearch": f"filetype:bitmap {q}",
                        "gsrnamespace": 6,
                        "gsrlimit": 6,
                        "prop": "imageinfo",
                        "iiprop": "url|mime|extmetadata|size",
                        "iiurlwidth": 1280,
                        "format": "json",
                    },
                    timeout=14,
                )
                if c_resp.ok:
                    img, lbl = _validate_and_download_wiki_imageinfo(
                        c_resp.json().get("query", {}).get("pages", {}),
                        forbidden,
                        state,
                        f"Wikimedia ({q[:22]})",
                        relax_biome_for_primary=True,
                    )
                    if img is not None:
                        return img, lbl
            except Exception:
                continue
    return None, ""


def _meaningful_tokens(text: str) -> set[str]:
    stop = {
        "para", "como", "este", "esta", "estos", "estas", "pero", "desde", "hasta",
        "sobre", "entre", "cuando", "donde", "habia", "fueron", "tiene", "toda",
        "todo", "todos", "nuestra", "senora", "historia", "misterio", "caso",
    }
    return {t for t in re.findall(r"[a-z]{4,}", _norm_ascii(text)) if t not in stop}


def _select_contextual_wiki_queries(
    scene: dict,
    scene_idx: int,
    primary_subject: str,
    archive_entities: list[str] | None,
    state: VisualRunState,
) -> tuple[list[str], bool]:
    """Return (contextual_queries, is_primary_subject_lookup) strictly matching what the narrator says in THIS scene."""
    narr = str(scene.get("narracion") or "")
    cap = str(scene.get("capitulo") or "")
    sq = str(scene.get("search_query") or "").strip()
    place = str(scene.get("ubicacion_mapa") or "").strip()
    scene_tokens = _meaningful_tokens(f"{narr} {cap} {sq}")

    prim_clean = (primary_subject or "").strip()
    prim_key = _norm_ascii(prim_clean)
    prim_tokens = _meaningful_tokens(prim_clean)

    # 1) Main Subject Guarantee: on Scene 1 or 2 (or any scene mentioning it) if not yet shown!
    if prim_clean and not state.primary_subject_shown:
        mentions_prim = bool(prim_tokens and (prim_tokens & scene_tokens))
        if scene_idx in {0, 1} or mentions_prim:
            queries = [prim_clean]
            if sq and _norm_ascii(sq) != prim_key:
                queries.append(sq)
            return queries, True

    # 2) Strict Scene-Context Match: NEVER pull an unused entity unless THIS scene actually speaks about it!
    matched: list[str] = []
    if sq and _norm_ascii(sq) not in state.used_archive_entities:
        sq_tokens = _meaningful_tokens(sq)
        if sq_tokens and (sq_tokens & _meaningful_tokens(f"{narr} {cap}") or (prim_tokens and (sq_tokens & prim_tokens))):
            matched.append(sq)

    for ent in archive_entities or []:
        ek = _norm_ascii(ent)
        if not ek or ek in state.used_archive_entities:
            continue
        ent_tokens = _meaningful_tokens(ent)
        if ent_tokens and (ent_tokens & _meaningful_tokens(narr)):
            if ent not in matched:
                matched.append(ent)

    if not matched and place and _norm_ascii(place) not in state.used_archive_entities:
        place_tokens = _meaningful_tokens(place)
        if place_tokens and (place_tokens & _meaningful_tokens(narr)):
            matched.append(place)

    is_prim = bool(matched and prim_tokens and (_meaningful_tokens(matched[0]) & prim_tokens))
    return matched[:2], is_prim


def _fetch_wikimedia_entity_photo(
    archive_entities: list[str],
    biome: str,
    topic: str,
    state: VisualRunState,
) -> tuple[Image.Image | None, str]:
    """Backward-compatible wrapper around _fetch_wikipedia_real_photo."""
    return _fetch_wikipedia_real_photo(archive_entities, biome, topic, state)


def _inspect_visual_with_vision(
    img: Image.Image,
    narration: str,
    prompt_en: str,
    config: Config,
) -> tuple[bool, str]:
    """Run lightweight Gemini Vision QA to reject split-screens, garbled text, or off-topic puns."""
    if not getattr(config, "enable_vision_qa", True):
        return True, ""
    try:
        thumb = img.convert("RGB").copy()
        thumb.thumbnail((512, 512), Image.Resampling.LANCZOS)
        buf = io.BytesIO()
        thumb.save(buf, format="JPEG", quality=78)
        jpg_bytes = buf.getvalue()

        if is_vertex_active(config):
            return vertex_inspect_image(jpg_bytes, narration, prompt_en, config)

        if config.gemini_api_key:
            import json as _json

            b64_img = base64.b64encode(jpg_bytes).decode("ascii")
            qa_prompt = (
                "Inspect this documentary frame against the narration. Mark ok=false ONLY for severe defects: "
                "split-screen/collage, prominent garbled AI text/watermarks, or obvious literal pun / off-topic subject.\n"
                f"NARRATION: {(narration or '')[:240]}\nINTENDED: {(prompt_en or '')[:200]}\n"
                'Return ONLY JSON: {"ok": true, "reason": ""}'
            )
            url = "https://generativelanguage.googleapis.com/v1beta/models/gemini-2.5-flash-lite:generateContent"
            resp = requests.post(
                url,
                headers={"x-goog-api-key": config.gemini_api_key, "Content-Type": "application/json"},
                json={
                    "contents": [
                        {
                            "parts": [
                                {"inlineData": {"mimeType": "image/jpeg", "data": b64_img}},
                                {"text": qa_prompt},
                            ]
                        }
                    ],
                    "generationConfig": {"temperature": 0.0, "responseMimeType": "application/json"},
                },
                timeout=22,
            )
            if resp.ok:
                parts = (((resp.json().get("candidates") or [{}])[0].get("content") or {}).get("parts") or [])
                raw = "".join(str(p.get("text", "")) for p in parts).strip()
                raw = raw.removeprefix("```json").removeprefix("```").removesuffix("```").strip()
                parsed = _json.loads(raw)
                if isinstance(parsed, dict) and "ok" in parsed:
                    return bool(parsed.get("ok")), str(parsed.get("reason") or "").strip()[:140]
    except Exception:
        pass
    return True, ""


def _fetch_verified_ai_image(
    ai_prompt: str,
    narration: str,
    config: Config,
    state: VisualRunState,
    biome: str,
    topic: str,
    scene_idx: int,
    scene_num: int,
    shot_label: str = "A",
    reference_image_bytes: bytes | None = None,
) -> tuple[Image.Image | None, str]:
    """Generate an AI image via Nano Banana/Imagen 3 (with optional Level-3 visual reference) and validate once with Vision QA."""
    img, label = _fetch_gemini_image(
        ai_prompt,
        config,
        state,
        biome=biome,
        topic=topic,
        scene_idx=scene_idx,
        reference_image_bytes=reference_image_bytes,
    )
    if img is None:
        return None, ""
    ok, reason = _inspect_visual_with_vision(img, narration, ai_prompt, config)
    if not ok:
        print(
            f"   🔍 Inspector Visual rechazó Escena {scene_num:02d}-{shot_label} ({reason or 'defecto visual'}) — regenerando..."
        )
        fix_prompt = (
            f"STRICT CORRECTION (avoid: {reason or 'split screen, garbled text, off-topic pun'}). "
            f"Single seamless full-bleed 35mm documentary photograph, absolutely zero letters or text, zero panels: {ai_prompt}"
        )
        retry_img, retry_label = _fetch_gemini_image(
            fix_prompt,
            config,
            state,
            biome=biome,
            topic=topic,
            scene_idx=scene_idx + 17,
            reference_image_bytes=reference_image_bytes,
        )
        if retry_img is not None:
            return retry_img, f"{retry_label} (QA ✓)"
    return img, label


def _maybe_attach_secondary_long_shot(
    primary_paths: list[Path],
    scene: dict,
    scene_idx: int,
    scene_num: int,
    temp_dir: Path,
    config: Config,
    state: VisualRunState,
    biome: str,
    topic: str,
    vb_clean: str,
) -> list[Path]:
    """For Long videos, generate a distinct 2nd visual shot (prompt_imagen_b) so visuals cut every ~8-10s."""
    if not config.is_long or not primary_paths:
        return primary_paths
    if primary_paths[0].suffix.lower() in VIDEO_EXTS:
        return primary_paths
    prompt_b = str(scene.get("prompt_imagen_b") or "").strip()
    if not prompt_b or config.google_genmedia_mode not in {"nano_banana", "veo_hybrid"}:
        return primary_paths
    ai_prompt_b = (
        f"{prompt_b}. Visual Bible: {vb_clean}"
        if vb_clean and vb_clean.lower() not in prompt_b.lower()
        else prompt_b
    )
    ref_bytes = state.reference_image_bytes if bool(scene.get("mismo_protagonista")) else None
    out_b = temp_dir / f"vis_{scene_idx:02d}_1.jpg"
    try:
        img_b, lbl_b = _fetch_verified_ai_image(
            ai_prompt_b,
            str(scene.get("narracion") or ""),
            config,
            state,
            biome=biome,
            topic=topic,
            scene_idx=scene_idx + 100,
            scene_num=scene_num,
            shot_label="B",
            reference_image_bytes=ref_bytes,
        )
        if img_b is not None:
            apply_visual_style(img_b, config).save(out_b, quality=95)
            state.successful_images.append(out_b)
            state.record(lbl_b)
            print(f"   🎞️ Escena {scene_num:02d}-B ({biome}): 2.º plano vía {lbl_b}")
            return [primary_paths[0], out_b]
    except Exception as exc:
        print(f"   ℹ️ Escena {scene_num:02d}-B omitido ({exc}).")
    return primary_paths


_HUMAN_OR_BODY_RE = re.compile(
    r"\b(man|woman|men|women|boy|girl|child|toddler|couple|pair|husband|wife|person|people|human|"
    r"hand|hands|arm|arms|fingers|wrist|face|eyes|portrait|silhouette|survivor|cook|diver|pilot|"
    r"soldier|investigator|investigators|explorer|sailor|captain|priest|witness)\b",
    re.IGNORECASE,
)


def _prompt_mentions_human_or_body(text: str) -> bool:
    """Detect whether an English image/video prompt depicts a human protagonist or body part (e.g. hands/arms)."""
    return bool(_HUMAN_OR_BODY_RE.search(text or ""))


def _extract_video_frame_jpeg(video_path: Path) -> bytes | None:
    """Extract a mid-early frame from a Veo clip as compressed JPEG bytes for Level-3 Visual Bible reference."""
    import subprocess
    import tempfile

    try:
        with tempfile.TemporaryDirectory(prefix="veo_ref_") as td:
            out_jpg = Path(td) / "ref.jpg"
            res = subprocess.run(
                [
                    "ffmpeg", "-y", "-ss", "0.8", "-i", str(video_path),
                    "-frames:v", "1", "-vf", "scale='min(768,iw)':-2", "-q:v", "4",
                    str(out_jpg),
                ],
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                timeout=20,
            )
            if res.returncode == 0 and out_jpg.exists() and out_jpg.stat().st_size > 2000:
                return out_jpg.read_bytes()
    except Exception:
        pass
    return None


def resolve_scene_visuals(
    scene: dict,
    scene_idx: int,
    temp_dir: Path,
    config: Config,
    state: VisualRunState,
    media_dir: Path | None = None,
    topic: str = "",
    explicit_biome: str = "",
    archive_entities: list[str] | None = None,
    visual_bible: str = "",
    protagonist_visual: str = "",
    primary_subject: str = "",
    cover_prompt: str = "",
    prefer_ai_hook: bool = True,
) -> list[Path]:
    """Resolve visuals: Local -> Scene 1 Hook (Veo/Nano Banana) -> Real Wikipedia ES/EN first -> Varied AI/Stock."""
    scene_num = int(scene.get("index", scene_idx + 1))
    local_files = find_local_scene_media(media_dir, scene_num)

    if local_files:
        temp_dir.mkdir(parents=True, exist_ok=True)
        resolved: list[Path] = []
        for sub_i, src_path in enumerate(local_files):
            if src_path.suffix.lower() in VIDEO_EXTS:
                state.local_veo_clips += 1
                state.record("Google Flow / Veo (.mp4)")
                print(f"   🎬 Escena {scene_num:02d}: usando clip animado local {src_path.name}")
                resolved.append(src_path)
            else:
                out_img = temp_dir / f"vis_{scene_idx:02d}_{sub_i}.jpg"
                with Image.open(src_path) as im:
                    styled = apply_visual_style(im, config)
                    styled.save(out_img, quality=95)
                state.local_pro_images += 1
                state.successful_images.append(out_img)
                state.record("Pro Studio / Colab (imagen)")
                print(f"   🖼️ Escena {scene_num:02d}: usando imagen local {src_path.name}")
                resolved.append(out_img)
        return resolved

    prompt_en = str(scene.get("prompt_imagen", "")).strip() or topic
    if scene_idx == 0 and (cover_prompt or "").strip():
        prompt_en = cover_prompt.strip()
    vb_clean = (visual_bible or "").strip()[:300]
    prot_clean = (protagonist_visual or "").strip()[:340]
    has_protagonist_here = bool(scene.get("mismo_protagonista"))
    needs_protagonist_identity = bool(prot_clean) and (
        has_protagonist_here or _prompt_mentions_human_or_body(prompt_en)
    )
    # Global visual bible (palette/era/lens) goes to all scenes; protagonist identity (gender/skin tone/couple)
    # is injected whenever protagonist is marked OR the prompt depicts a human/body part (e.g. hands/arms).
    bible_parts = [vb_clean] if vb_clean else []
    if needs_protagonist_identity:
        bible_parts.append(f"Strict subject identity (exact gender, skin tone & appearance): {prot_clean}")
    combined_bible = ". ".join(bible_parts)
    ai_prompt_en = (
        f"{prompt_en}. Visual style: {combined_bible}"
        if combined_bible and combined_bible.lower() not in prompt_en.lower()
        else prompt_en
    )
    search_query = str(scene.get("search_query", "")).strip()
    scene_place = str(scene.get("ubicacion_mapa", "")).strip()
    biome = detect_biome(topic, prompt_en, explicit_biome=explicit_biome)
    out_path = temp_dir / f"vis_{scene_idx:02d}_0.jpg"
    out_path.parent.mkdir(parents=True, exist_ok=True)

    # Stock-first ONLY when explicitly forced via VISUAL_MODE=stock (or GenMedia disabled in atlas)
    if config.visual_mode == "stock" or (
        config.visual_style == "atlas" and config.google_genmedia_mode == "off"
    ):
        stock_img, stock_label = _fetch_biome_locked_stock(search_query, biome, config, state, topic=topic)
        if stock_img is not None:
            apply_visual_style(stock_img, config).save(out_path, quality=95)
            state.successful_images.append(out_path)
            state.record(stock_label)
            print(f"   🏜️ Escena {scene_num:02d} ({biome}): visual documental vía {stock_label}")
            return [out_path]

    # Scene 1 Hook (scene_idx == 0): ALWAYS try Veo 3.1 -> Nano Banana so the central mystery subject hooks viewers!
    is_hook_scene = scene_idx == 0
    is_hero_scene = bool(scene.get("is_hero")) or is_hook_scene
    if is_hook_scene and config.google_genmedia_mode == "veo_hybrid":
        has_cover_hook = bool((cover_prompt or "").strip())
        raw_veo = (
            f"Slow cinematic camera push-in, {cover_prompt.strip()}, subtle atmospheric motion, ambient environmental sound only, no speech"
            if has_cover_hook
            else (str(scene.get("prompt_veo") or "").strip() or prompt_en)
        )
        if config.visual_style == "retro16":
            veo_prompt = f"16-bit SNES atmospheric pixel art animated cutscene, crisp pixel art motion, {raw_veo}, no HUD, no text, ambient environmental sound"
        else:
            veo_prompt = raw_veo if (has_cover_hook or scene.get("prompt_veo")) else (
                f"Slow cinematic camera motion, {prompt_en}, documentary film style, ambient environmental sound only, no speech"
            )
            if vb_clean and vb_clean.lower() not in veo_prompt.lower():
                veo_prompt = f"{veo_prompt}. Visual Bible: {vb_clean[:240]}"
            if prot_clean and (needs_protagonist_identity or _prompt_mentions_human_or_body(veo_prompt)) and prot_clean.lower() not in veo_prompt.lower():
                veo_prompt = f"{veo_prompt}. Strict subject identity (exact gender, skin tone & appearance): {prot_clean}"
        veo_mp4 = temp_dir / f"veo_api_{scene_idx:02d}.mp4"
        try:
            clip_path, veo_label = _fetch_veo_api_clip(
                veo_prompt, veo_mp4, config, state, biome=biome, topic=topic
            )
            if clip_path is not None:
                if state.reference_image_bytes is None and (has_protagonist_here or scene_idx == 0):
                    ref_b = _extract_video_frame_jpeg(clip_path)
                    if ref_b:
                        state.reference_image_bytes = ref_b
                        print(f"   📖 Biblia Visual: ancla extraída de clip Veo (Escena {scene_num:02d})")
                state.record(veo_label)
                print(f"   🎬 Escena {scene_num:02d} ({biome}): clip animado vía {veo_label}")
                return [clip_path]
        except Exception as exc:
            print(f"   ⚠️ Veo API falló ({exc}); usando imagen IA/respaldo...")

    # Photographic styles ('cinematic', 'atlas'):
    # 1) Guarantee iconic main subject (e.g. Virgen de Guadalupe) on Scene 1/2 if real free-license photo exists!
    # 2) On all scenes, ONLY use a Wikipedia photo if it strictly matches what the narrator says in THIS scene.
    # 3) If Wikipedia has a copyrighted photo of the subject, capture its visual description to recreate it via AI!
    max_wiki_real = 7 if config.is_long else 4
    state.last_copyright_reference = ""
    eff_primary = (primary_subject or (archive_entities[0] if archive_entities else "")).strip()
    if (
        config.visual_style in {"cinematic", "atlas"}
        and state.archive_entity_hits < max_wiki_real
    ):
        wiki_queries, is_prim_lookup = _select_contextual_wiki_queries(
            scene, scene_idx, eff_primary, archive_entities, state
        )
        # On Scene 1 (Hook + Cover Thumbnail/Post/Story), ALWAYS generate the bespoke AI hero hook image
        # synthesizing the central subject of the story (except 'retrato' icons like Virgen de Guadalupe where the real artwork IS the hook).
        if is_hook_scene and (prefer_ai_hook or not is_prim_lookup):
            wiki_queries = []

        if wiki_queries:
            wm_img, wm_label = _fetch_wikipedia_real_photo(
                wiki_queries, biome, topic, state, is_primary_subject=is_prim_lookup
            )
            if wm_img is not None:
                qa_ok, qa_reason = True, ""
                if getattr(config, "enable_vision_qa", True):
                    qa_ok, qa_reason = _inspect_visual_with_vision(
                        wm_img,
                        str(scene.get("narracion") or ""),
                        f"Archival photo for '{wiki_queries[0]}' in documentary about '{topic}'",
                        config,
                    )
                with state.lock:
                    state.used_archive_entities.add(_norm_ascii(wiki_queries[0]))
                if not qa_ok:
                    print(
                        f"   🔍 Inspector Visual rechazó foto Wikipedia de Escena {scene_num:02d} "
                        f"({qa_reason or 'fuera de contexto'}) — usando IA de época..."
                    )
                    wm_img = None
                else:
                    if is_prim_lookup:
                        state.primary_subject_shown = True
                    apply_visual_style(wm_img, config).save(out_path, quality=95)
                    if wm_img.width > wm_img.height * 1.12 and config.visual_style in {"atlas", "cinematic"}:
                        orig_rgb = wm_img.convert("RGB")
                        if orig_rgb.width > 1440:
                            nh = max(1, int(round(orig_rgb.height * (1440.0 / orig_rgb.width))))
                            orig_rgb = orig_rgb.resize((1440, nh), Image.Resampling.LANCZOS)
                        orig_rgb = ImageEnhance.Contrast(orig_rgb).enhance(1.06)
                        orig_rgb.save(out_path.with_suffix(".orig.jpg"), quality=94)
                    state.append_image(out_path)
                    state.record(wm_label)
                    print(f"   🏛️ Escena {scene_num:02d} ({biome}): foto real verificada vía {wm_label}")
                    return _maybe_attach_secondary_long_shot(
                        [out_path], scene, scene_idx, scene_num, temp_dir, config, state, biome, topic, vb_clean
                    )
            state.used_archive_entities.add(_norm_ascii(wiki_queries[0]))
            if state.last_copyright_reference:
                print(
                    f"   🎨 Escena {scene_num:02d}: referencia con copyright detectada ({state.last_copyright_reference[:65]}...); "
                    "recreando con IA..."
                )
                ai_prompt_en = (
                    f"Historically faithful documentary recreation inspired by archival reference "
                    f"({state.last_copyright_reference}): {ai_prompt_en}"
                )
                if is_prim_lookup:
                    state.primary_subject_shown = True
            elif is_prim_lookup and eff_primary.lower() not in ai_prompt_en.lower():
                ai_prompt_en = f"Authentic historical portrayal of {eff_primary}: {ai_prompt_en}"
                state.primary_subject_shown = True

    # Optional Veo clip on later hero scene only if Scene 1 Veo didn't already use the cap
    if is_hero_scene and not is_hook_scene and config.google_genmedia_mode == "veo_hybrid":
        veo_prompt = str(scene.get("prompt_veo") or "").strip() or prompt_en
        if vb_clean and vb_clean.lower() not in veo_prompt.lower():
            veo_prompt = f"{veo_prompt}. Visual Bible: {vb_clean[:240]}"
        if prot_clean and (needs_protagonist_identity or _prompt_mentions_human_or_body(veo_prompt)) and prot_clean.lower() not in veo_prompt.lower():
            veo_prompt = f"{veo_prompt}. Strict subject identity (exact gender, skin tone & appearance): {prot_clean}"
        veo_mp4 = temp_dir / f"veo_api_{scene_idx:02d}.mp4"
        try:
            clip_path, veo_label = _fetch_veo_api_clip(
                veo_prompt, veo_mp4, config, state, biome=biome, topic=topic
            )
            if clip_path is not None:
                if state.reference_image_bytes is None and (has_protagonist_here or scene_idx == 0):
                    ref_b = _extract_video_frame_jpeg(clip_path)
                    if ref_b:
                        state.reference_image_bytes = ref_b
                        print(f"   📖 Biblia Visual: ancla extraída de clip Veo (Escena {scene_num:02d})")
                state.record(veo_label)
                print(f"   🎬 Escena {scene_num:02d} ({biome}): clip animado vía {veo_label}")
                return [clip_path]
        except Exception as exc:
            print(f"   ⚠️ Veo API falló ({exc}); usando imagen IA/respaldo...")

    # Automated Nano Banana / Imagen 3 (with Level-3 Visual Bible reference + Gemini Vision QA + 2nd shot for Long videos)
    if config.google_genmedia_mode in {"nano_banana", "veo_hybrid"}:
        try:
            use_ref = bool(scene.get("mismo_protagonista")) and state.reference_image_bytes is not None
            nb_img, nb_label = _fetch_verified_ai_image(
                ai_prompt_en,
                str(scene.get("narracion") or ""),
                config,
                state,
                biome=biome,
                topic=topic,
                scene_idx=scene_idx,
                scene_num=scene_num,
                shot_label="A",
                reference_image_bytes=state.reference_image_bytes if use_ref else None,
            )
            if nb_img is not None:
                with state.lock:
                    if state.reference_image_bytes is None and (scene_idx == 0 or bool(scene.get("mismo_protagonista"))):
                        state.reference_image_bytes = _encode_reference_jpeg(nb_img)
                        print(f"   📖 Biblia Visual: ancla de referencia capturada (Escena {scene_num:02d})")
                apply_visual_style(nb_img, config).save(out_path, quality=95)
                state.append_image(out_path)
                state.record(nb_label)
                print(f"   🍌 Escena {scene_num:02d} ({biome}): visual vía {nb_label}")
                return _maybe_attach_secondary_long_shot(
                    [out_path], scene, scene_idx, scene_num, temp_dir, config, state, biome, topic, combined_bible
                )
        except Exception as exc:
            print(f"   ⚠️ Nano Banana API no disponible ({exc}); usando respaldo...")

    # If atlas fell through Google GenMedia (e.g., billing not enabled yet), prefer archival stock over slow AI Horde
    if config.visual_style == "atlas":
        stock_img, stock_label = _fetch_biome_locked_stock(search_query, biome, config, state, topic=topic)
        if stock_img is not None:
            apply_visual_style(stock_img, config).save(out_path, quality=95)
            state.successful_images.append(out_path)
            state.record(stock_label)
            print(f"   🏜️ Escena {scene_num:02d} ({biome}): visual documental vía {stock_label}")
            return [out_path]

    fetchers = [
        ("cloudflare", "Cloudflare FLUX", lambda: _fetch_cloudflare(ai_prompt_en, config)),
        ("ai_horde", "AI Horde", lambda: _fetch_ai_horde(ai_prompt_en, config, biome=biome)),
    ]
    for key, label, fn in fetchers:
        if key in state.disabled_providers:
            continue
        try:
            img = fn()
            if img is not None:
                apply_visual_style(img, config).save(out_path, quality=95)
                state.successful_images.append(out_path)
                state.record(label)
                print(f"   🎨 Escena {scene_num:02d} ({biome}): visual vía {label}")
                return [out_path]
        except Exception as exc:
            print(f"   ⚠️ {label} no disponible ({exc})")
            msg = str(exc).lower()
            if key == "cloudflare" and any(t in msg for t in ("429", "cuota", "401", "403")):
                state.disabled_providers.add(key)
            elif key == "ai_horde" and (isinstance(exc, TimeoutError) or "429" in msg):
                state.provider_failures[key] = state.provider_failures.get(key, 0) + 1
                if state.provider_failures[key] >= 2:
                    state.disabled_providers.add(key)

    stock_img, stock_label = _fetch_biome_locked_stock(search_query, biome, config, state, topic=topic)
    if stock_img is not None:
        apply_visual_style(stock_img, config).save(out_path, quality=95)
        state.successful_images.append(out_path)
        state.record(stock_label)
        print(f"   🏜️ Escena {scene_num:02d} ({biome}): visual verificado vía {stock_label}")
        return [out_path]

    if state.successful_images:
        donor = state.successful_images[scene_idx % len(state.successful_images)]
        if donor.exists():
            try:
                with Image.open(donor) as prev_img:
                    reframed = ImageEnhance.Brightness(ImageOps.mirror(prev_img.convert("RGB"))).enhance(0.92)
                    reframed.save(out_path, quality=95)
                state.record("Reencuadre escena previa")
                return [out_path]
            except Exception:
                pass

    state.record("Respaldo procedural")
    print(f"   🕹️ Escena {scene_num:02d} ({biome}): respaldo atmosférico offline")
    return [create_atmospheric_procedural(prompt_en, out_path, config, biome=biome)]
