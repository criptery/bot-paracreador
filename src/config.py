"""Centralized configuration loaded from environment variables."""

from __future__ import annotations

import os
import random
from dataclasses import dataclass
from pathlib import Path


def _env(key: str, default: str = "") -> str:
    return os.getenv(key, default).strip()


# Energetic, varied Spanish neural voice profiles (no sluggish negative rates)
VOICE_PROFILES: dict[str, dict[str, str]] = {
    "dinamico": {
        "voice": "es-US-AlonsoNeural",
        "rate": "+8%",
        "pitch": "+0Hz",
        "label": "Alonso (Dinámico / Explainer)",
    },
    "cronista": {
        "voice": "es-CO-GonzaloNeural",
        "rate": "+6%",
        "pitch": "+0Hz",
        "label": "Gonzalo (Cronista Documental)",
    },
    "femenina_agil": {
        "voice": "es-US-PalomaNeural",
        "rate": "+7%",
        "pitch": "+1Hz",
        "label": "Paloma (Femenina Ágil)",
    },
    "misterio": {
        "voice": "es-ES-AlvaroNeural",
        "rate": "+5%",
        "pitch": "-2Hz",
        "label": "Álvaro (Suspenso Firme)",
    },
    "mistica": {
        "voice": "es-CO-SalomeNeural",
        "rate": "+4%",
        "pitch": "-1Hz",
        "label": "Salomé (Mística Fluida)",
    },
    "mx_clasico": {
        "voice": "es-MX-JorgeNeural",
        "rate": "+6%",
        "pitch": "-1Hz",
        "label": "Jorge MX (Ágil)",
    },
    "mx_femenina": {
        "voice": "es-MX-DaliaNeural",
        "rate": "+5%",
        "pitch": "+0Hz",
        "label": "Dalia MX (Expresiva)",
    },
    "rioplatense": {
        "voice": "es-AR-TomasNeural",
        "rate": "+6%",
        "pitch": "-1Hz",
        "label": "Tomás (Relato Nocturno)",
    },
}

TONE_VOICE_POOLS: dict[str, tuple[str, ...]] = {
    "tecnico": ("dinamico", "cronista", "femenina_agil", "mx_clasico", "misterio"),
    "mistico": ("mistica", "misterio", "mx_femenina", "rioplatense", "femenina_agil"),
}


def resolve_voice_profile(
    voice_style: str, narrative_tone: str
) -> tuple[str, dict[str, str]]:
    """Resolve a named voice profile or rotate dynamically when voice_style == 'auto'."""
    key = (voice_style or "auto").strip().lower()
    if key in VOICE_PROFILES:
        return key, VOICE_PROFILES[key]
    pool = TONE_VOICE_POOLS.get(narrative_tone, TONE_VOICE_POOLS["tecnico"])
    chosen = random.choice(pool)
    return chosen, VOICE_PROFILES[chosen]


@dataclass(frozen=True)
class Config:
    """Runtime settings for short (9:16) and long (16:9) video pipelines."""

    # Paths
    base_dir: Path = Path(__file__).resolve().parent.parent
    temp_dir: Path = Path(_env("TEMP_DIR", "temp"))
    output_dir: Path = Path(_env("OUTPUT_DIR", "output"))
    assets_music_dir: Path = Path(_env("ASSETS_MUSIC_DIR", "assets/music"))

    # Format, Tone & Style
    video_format: str = _env("VIDEO_FORMAT", "short").lower()  # 'short' (9:16) or 'long' (16:9)
    visual_style: str = _env("VISUAL_STYLE", "retro16").lower()  # 'retro16', 'real', 'pokemon', 'atlas'
    narrative_tone: str = _env("NARRATIVE_TONE", "tecnico").lower()  # 'tecnico' or 'mistico'
    voice_style: str = _env("VOICE_STYLE", "auto").lower()  # 'auto' or key in VOICE_PROFILES
    watermark_text: str = _env("WATERMARK_TEXT", "document_ai")

    # Video / Shorts limits (overridden automatically when video_format == 'long')
    width: int = int(_env("VIDEO_WIDTH", "0"))
    height: int = int(_env("VIDEO_HEIGHT", "0"))
    fps: int = int(_env("VIDEO_FPS", "24"))
    max_seconds: int = int(_env("MAX_SHORTS_SECONDS", "0"))
    num_scenes: int = int(_env("NUM_SCENES", "0"))
    words_per_scene_min: int = int(_env("WORDS_MIN", "28"))
    words_per_scene_max: int = int(_env("WORDS_MAX", "36"))

    # TTS
    tts_voice: str = _env("TTS_VOICE")
    tts_rate: str = _env("TTS_RATE")
    tts_pitch: str = _env("TTS_PITCH")
    voice_profile_label: str = ""

    # LLM Providers (Free tiers)
    groq_api_key: str = _env("GROQ_API_KEY")
    gemini_api_key: str = _env("GEMINI_API_KEY")
    gemini_model: str = _env("GEMINI_MODEL", "gemini-3.5-flash-lite")

    # Visual Providers (Free tiers)
    visual_mode: str = _env("VISUAL_MODE", "hybrid").lower()
    cf_account_id: str = _env("CF_ACCOUNT_ID")
    cf_api_token: str = _env("CF_API_TOKEN")
    hf_token: str = _env("HF_TOKEN")
    ai_horde_api_key: str = _env("AI_HORDE_API_KEY", "0000000000")
    pexels_api_key: str = _env("PEXELS_API_KEY")
    pixabay_api_key: str = _env("PIXABAY_API_KEY")

    # Telegram
    telegram_bot_token: str = _env("TELEGRAM_BOT_TOKEN")
    telegram_chat_id: str = _env("TELEGRAM_CHAT_ID")
    telegram_max_video_mb: float = 47.0

    # GitHub Actions runtime info
    github_run_id: str = _env("GITHUB_RUN_ID", "local")

    # Publishers
    youtube_client_id: str = _env("YOUTUBE_CLIENT_ID")
    youtube_client_secret: str = _env("YOUTUBE_CLIENT_SECRET")
    youtube_refresh_token: str = _env("YOUTUBE_REFRESH_TOKEN")
    youtube_privacy: str = _env("YOUTUBE_PRIVACY", "private")

    fb_page_id: str = _env("FB_PAGE_ID")
    fb_page_access_token: str = _env("FB_PAGE_ACCESS_TOKEN")

    tiktok_access_token: str = _env("TIKTOK_ACCESS_TOKEN")
    tiktok_client_key: str = _env("TIKTOK_CLIENT_KEY")
    tiktok_client_secret: str = _env("TIKTOK_CLIENT_SECRET")
    tiktok_refresh_token: str = _env("TIKTOK_REFRESH_TOKEN")
    tiktok_mode: str = _env("TIKTOK_MODE", "inbox")

    def __post_init__(self) -> None:
        is_long = self.video_format == "long"
        if self.width <= 0:
            object.__setattr__(self, "width", 1920 if is_long else 1080)
        if self.height <= 0:
            object.__setattr__(self, "height", 1080 if is_long else 1920)
        if self.max_seconds <= 0:
            object.__setattr__(self, "max_seconds", 900 if is_long else 172)
        if self.num_scenes <= 0:
            object.__setattr__(self, "num_scenes", 18 if is_long else 10)
        if is_long and self.words_per_scene_max <= 36:
            object.__setattr__(self, "words_per_scene_min", 45)
            object.__setattr__(self, "words_per_scene_max", 62)

        chosen_key, profile = resolve_voice_profile(self.voice_style, self.narrative_tone)
        if self.voice_style == "auto" or self.voice_style not in VOICE_PROFILES:
            object.__setattr__(self, "voice_style", chosen_key)
        if not self.tts_voice:
            object.__setattr__(self, "tts_voice", profile["voice"])
        if not self.tts_rate:
            object.__setattr__(self, "tts_rate", profile["rate"])
        if not self.tts_pitch:
            object.__setattr__(self, "tts_pitch", profile["pitch"])
        if not self.voice_profile_label:
            object.__setattr__(self, "voice_profile_label", profile["label"])
        if not self.ai_horde_api_key:
            object.__setattr__(self, "ai_horde_api_key", "0000000000")

    @property
    def is_long(self) -> bool:
        return self.video_format == "long"

    @property
    def max_shorts_seconds(self) -> int:
        """Backward-compatible alias for max_seconds."""
        return self.max_seconds


def load_config() -> Config:
    """Return a Config instance reflecting current environment variables."""
    return Config()
