"""Centralized configuration loaded from environment variables."""

import os
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class Config:
    """Runtime settings for video generation and publishing."""

    # Paths
    base_dir: Path = Path(__file__).resolve().parent.parent
    temp_dir: Path = Path(os.getenv("TEMP_DIR", "temp"))
    output_dir: Path = Path(os.getenv("OUTPUT_DIR", "output"))
    assets_music_dir: Path = Path(os.getenv("ASSETS_MUSIC_DIR", "assets/music"))

    # Video / Shorts limits (YouTube Shorts allows up to 180s)
    width: int = 1080
    height: int = 1920
    fps: int = int(os.getenv("VIDEO_FPS", "24"))
    max_shorts_seconds: int = int(os.getenv("MAX_SHORTS_SECONDS", "172"))
    num_scenes: int = int(os.getenv("NUM_SCENES", "10"))
    words_per_scene_min: int = int(os.getenv("WORDS_MIN", "28"))
    words_per_scene_max: int = int(os.getenv("WORDS_MAX", "36"))

    # TTS
    tts_voice: str = os.getenv("TTS_VOICE", "es-MX-JorgeNeural")
    tts_rate: str = os.getenv("TTS_RATE", "-8%")
    tts_pitch: str = os.getenv("TTS_PITCH", "-8Hz")

    # LLM Providers (Free tiers)
    groq_api_key: str = os.getenv("GROQ_API_KEY", "")
    gemini_api_key: str = os.getenv("GEMINI_API_KEY", "")

    # Visual Providers (Free tiers)
    visual_mode: str = os.getenv("VISUAL_MODE", "hybrid")  # 'hybrid', 'ai', or 'real'
    cf_account_id: str = os.getenv("CF_ACCOUNT_ID", "")
    cf_api_token: str = os.getenv("CF_API_TOKEN", "")
    pexels_api_key: str = os.getenv("PEXELS_API_KEY", "")
    pixabay_api_key: str = os.getenv("PIXABAY_API_KEY", "")

    # Telegram
    telegram_bot_token: str = os.getenv("TELEGRAM_BOT_TOKEN", "")
    telegram_chat_id: str = os.getenv("TELEGRAM_CHAT_ID", "")
    telegram_max_video_mb: float = 48.0

    # GitHub Actions runtime info
    github_run_id: str = os.getenv("GITHUB_RUN_ID", "local")

    # Publishers
    youtube_client_id: str = os.getenv("YOUTUBE_CLIENT_ID", "")
    youtube_client_secret: str = os.getenv("YOUTUBE_CLIENT_SECRET", "")
    youtube_refresh_token: str = os.getenv("YOUTUBE_REFRESH_TOKEN", "")
    youtube_privacy: str = os.getenv("YOUTUBE_PRIVACY", "private")

    fb_page_id: str = os.getenv("FB_PAGE_ID", "")
    fb_page_access_token: str = os.getenv("FB_PAGE_ACCESS_TOKEN", "")

    tiktok_access_token: str = os.getenv("TIKTOK_ACCESS_TOKEN", "")
    tiktok_client_key: str = os.getenv("TIKTOK_CLIENT_KEY", "")
    tiktok_client_secret: str = os.getenv("TIKTOK_CLIENT_SECRET", "")
    tiktok_refresh_token: str = os.getenv("TIKTOK_REFRESH_TOKEN", "")
    tiktok_mode: str = os.getenv("TIKTOK_MODE", "inbox")  # 'inbox' (draft) or 'direct'


def load_config() -> Config:
    """Return a Config instance reflecting current environment variables."""
    return Config()
