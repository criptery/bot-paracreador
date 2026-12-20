"""Centralized configuration for bot-paranormalV2 (Google AI Pro Hybrid Studio)."""

from __future__ import annotations

import os
import random
from dataclasses import dataclass
from pathlib import Path


def _env(key: str, default: str = "") -> str:
    return os.getenv(key, default).strip()


# Energetic, varied Spanish neural voice profiles for edge-tts fallback (ported from V1)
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
    "tecnico": ("mx_clasico",),
    "mistico": ("mx_clasico",),
}

GEMINI_TTS_POOLS: dict[str, tuple[str, ...]] = {
    "tecnico": ("Alnilam",),
    "mistico": ("Alnilam",),
}


def resolve_voice_profile(
    voice_style: str, narrative_tone: str
) -> tuple[str, dict[str, str]]:
    key = (voice_style or "auto").strip().lower()
    if key in VOICE_PROFILES:
        return key, VOICE_PROFILES[key]
    pool = TONE_VOICE_POOLS.get(narrative_tone, TONE_VOICE_POOLS["tecnico"])
    chosen = random.choice(pool)
    return chosen, VOICE_PROFILES[chosen]


@dataclass(frozen=True)
class Config:
    """Runtime settings for V2 documentary generation (Flow/Veo + Colab GPU + Cloud)."""

    # Paths
    base_dir: Path = Path(__file__).resolve().parent.parent
    temp_dir: Path = Path(_env("TEMP_DIR", "temp"))
    output_dir: Path = Path(_env("OUTPUT_DIR", "output"))
    projects_dir: Path = Path(_env("PROJECTS_DIR", "projects"))
    state_dir: Path = Path(_env("STATE_DIR", "state"))
    assets_music_dir: Path = Path(_env("ASSETS_MUSIC_DIR", "assets/music"))

    # Production Profile
    production_mode: str = _env("PRODUCTION_MODE", "studio_hybrid").lower()
    render_engine: str = _env("RENDER_ENGINE", "auto").lower()  # 'auto', 'remotion', 'ffmpeg'
    video_format: str = _env("VIDEO_FORMAT", "short").lower()  # 'short' (9:16) or 'long' (16:9)
    visual_style: str = _env("VISUAL_STYLE", "auto").lower()  # 'auto', 'cinematic', 'atlas', 'retro16'
    narrative_tone: str = _env("NARRATIVE_TONE", "auto").lower()  # 'auto', 'tecnico', 'mistico', or one of the 6 script styles
    voice_style: str = _env("VOICE_STYLE", "auto").lower()
    watermark_text: str = _env("WATERMARK_TEXT", "document_ai")
    keep_veo_ambient_audio: bool = _env("KEEP_VEO_AMBIENT_AUDIO", "true").lower() == "true"

    # Video dimensions & pacing
    width: int = int(_env("VIDEO_WIDTH", "0"))
    height: int = int(_env("VIDEO_HEIGHT", "0"))
    fps: int = int(_env("VIDEO_FPS", "24"))
    max_seconds: int = int(_env("MAX_SHORTS_SECONDS", "0"))
    num_scenes: int = int(_env("NUM_SCENES", "0"))
    hero_clips_budget: int = int(_env("HERO_CLIPS_BUDGET", "0"))
    words_per_scene_min: int = int(_env("WORDS_MIN", "28"))
    words_per_scene_max: int = int(_env("WORDS_MAX", "36"))

    # TTS Engine ('gemini' or 'edge')
    tts_provider: str = _env("TTS_PROVIDER", "gemini").lower()
    tts_voice: str = _env("TTS_VOICE")
    tts_rate: str = _env("TTS_RATE")
    tts_pitch: str = _env("TTS_PITCH")
    voice_profile_label: str = ""
    gemini_tts_model: str = _env("GEMINI_TTS_MODEL", "gemini-3.8-flash-tts")
    gemini_tts_voice: str = _env("GEMINI_TTS_VOICE", "Alnilam")
    gemini_tts_speed: float = float(_env("GEMINI_TTS_SPEED", "1.05"))

    # LLM & Google AI Backend ('aistudio' = $10/mo dev credit, 'vertex' = GCP Free Credit via Service Account)
    google_ai_backend: str = _env("GOOGLE_AI_BACKEND", "aistudio").lower()
    gcp_sa_json: str = _env("GCP_SA_JSON")
    gcp_project_id: str = _env("GCP_PROJECT_ID")
    gcp_location: str = _env("GCP_LOCATION", "us-central1")
    groq_api_key: str = _env("GROQ_API_KEY")
    gemini_api_key: str = _env("GEMINI_API_KEY")
    gemini_model: str = _env("GEMINI_MODEL", "gemini-3.5-flash-lite")
    enable_google_search_research: bool = _env("ENABLE_GOOGLE_SEARCH_RESEARCH", "true").lower() == "true"
    enable_deep_research: bool = _env("ENABLE_DEEP_RESEARCH", "true").lower() == "true"
    enable_deep_research_agent: bool = _env("ENABLE_DEEP_RESEARCH_AGENT", "false").lower() == "true"

    # Google AI Pro Automated GenMedia API (uses your $10/mo Gemini API developer credits)
    # Modes: 'off', 'nano_banana' (images only, ~$0.25/video), 'veo_hybrid' (1 clip + Nano Banana, ~$0.60/video)
    google_genmedia_mode: str = _env("GOOGLE_GENMEDIA_MODE", "nano_banana").lower()
    gemini_image_model: str = _env("GEMINI_IMAGE_MODEL", "auto")
    veo_api_model: str = _env("VEO_API_MODEL", "auto")
    veo_api_max_clips: int = int(_env("VEO_API_MAX_CLIPS", "0"))
    veo_api_duration_sec: int = int(_env("VEO_API_DURATION_SEC", "4"))
    google_api_max_usd_per_video: float = float(_env("GOOGLE_API_MAX_USD_PER_VIDEO", "4.50"))
    enable_image_search_grounding: bool = _env("ENABLE_IMAGE_SEARCH_GROUNDING", "true").lower() == "true"
    enable_vision_qa: bool = _env("ENABLE_VISION_QA", "true").lower() == "true"

    # Cloud visual fallbacks (used when a scene has no local Flow/Veo/Colab asset)
    visual_mode: str = _env("VISUAL_MODE", "hybrid").lower()
    cf_account_id: str = _env("CF_ACCOUNT_ID")
    cf_api_token: str = _env("CF_API_TOKEN")
    hf_token: str = _env("HF_TOKEN")
    ai_horde_api_key: str = _env("AI_HORDE_API_KEY", "0000000000")
    pexels_api_key: str = _env("PEXELS_API_KEY")
    pixabay_api_key: str = _env("PIXABAY_API_KEY")

    # Google AI Pro Weekly Safety Caps
    weekly_flow_credits_cap: int = int(_env("WEEKLY_FLOW_CREDITS_CAP", "250"))
    weekly_colab_cu_cap: float = float(_env("WEEKLY_COLAB_CU_CAP", "45.0"))
    weekly_pro_sessions_cap: int = int(_env("WEEKLY_PRO_SESSIONS_CAP", "20"))

    # Telegram
    telegram_bot_token: str = _env("TELEGRAM_BOT_TOKEN")
    telegram_chat_id: str = _env("TELEGRAM_CHAT_ID")

    # GitHub Actions runtime info (also used for temporary public media staging for Instagram Graph API)
    github_run_id: str = _env("GITHUB_RUN_ID", "local")
    github_repository: str = _env("GITHUB_REPOSITORY")
    github_token: str = _env("GITHUB_TOKEN")

    # Publishers
    post_text_mode: str = _env("POST_TEXT_MODE", "completo").lower()  # 'completo' (full story) or 'extracto' (cliffhanger)
    declare_ai_content: bool = _env("DECLARE_AI_CONTENT", "true").lower() == "true"
    pause_facebook_queue: bool = _env("PAUSE_FACEBOOK_QUEUE", "false").lower() == "true"
    youtube_client_id: str = _env("YOUTUBE_CLIENT_ID")
    youtube_client_secret: str = _env("YOUTUBE_CLIENT_SECRET")
    youtube_refresh_token: str = _env("YOUTUBE_REFRESH_TOKEN")
    youtube_privacy: str = _env("YOUTUBE_PRIVACY", "private")

    fb_page_id: str = _env("FB_PAGE_ID")
    fb_page_access_token: str = _env("FB_PAGE_ACCESS_TOKEN")

    ig_user_id: str = _env("IG_USER_ID")
    ig_access_token: str = _env("IG_ACCESS_TOKEN")

    tiktok_access_token: str = _env("TIKTOK_ACCESS_TOKEN")
    tiktok_client_key: str = _env("TIKTOK_CLIENT_KEY")
    tiktok_client_secret: str = _env("TIKTOK_CLIENT_SECRET")
    tiktok_refresh_token: str = _env("TIKTOK_REFRESH_TOKEN")
    tiktok_mode: str = _env("TIKTOK_MODE", "inbox")
    tiktok_media_proxy_url: str = _env("TIKTOK_MEDIA_PROXY_URL", "")

    def __post_init__(self) -> None:
        # Retire 'real' (-> 'cinematic' with real archival photos) and 'pokemon' (-> 'retro16')
        vs = (self.visual_style or "auto").strip().lower()
        if vs == "real":
            object.__setattr__(self, "visual_style", "cinematic")
        elif vs == "pokemon":
            object.__setattr__(self, "visual_style", "retro16")
        elif vs not in {"auto", "cinematic", "atlas", "retro16"}:
            object.__setattr__(self, "visual_style", "cinematic")

        is_long = self.video_format == "long"
        is_micro = self.video_format == "micro"
        if self.width <= 0:
            object.__setattr__(self, "width", 1920 if is_long else 1080)
        if self.height <= 0:
            object.__setattr__(self, "height", 1080 if is_long else 1920)
        if self.max_seconds <= 0:
            object.__setattr__(self, "max_seconds", 900 if is_long else (52 if is_micro else 172))
        if self.num_scenes <= 0:
            object.__setattr__(self, "num_scenes", 16 if is_long else (4 if is_micro else 10))
        if self.hero_clips_budget <= 0:
            object.__setattr__(self, "hero_clips_budget", 3 if is_long else 2)
        if self.veo_api_max_clips <= 0:
            object.__setattr__(self, "veo_api_max_clips", 3 if is_long else 2)
        if is_long and self.words_per_scene_max <= 36:
            object.__setattr__(self, "words_per_scene_min", 48)
            object.__setattr__(self, "words_per_scene_max", 65)
        elif is_micro:
            object.__setattr__(self, "words_per_scene_min", 18)
            object.__setattr__(self, "words_per_scene_max", 26)

        chosen_key, profile = resolve_voice_profile(self.voice_style, self.narrative_tone)
        if self.voice_style == "auto" or self.voice_style not in VOICE_PROFILES:
            object.__setattr__(self, "voice_style", chosen_key)
        if not self.tts_voice:
            object.__setattr__(self, "tts_voice", profile["voice"])
        if not self.tts_rate:
            default_rate = "+4%" if self.narrative_tone == "mistico" else profile["rate"]
            object.__setattr__(self, "tts_rate", default_rate)
        if not self.tts_pitch:
            default_pitch = "-2Hz" if self.narrative_tone == "mistico" else profile["pitch"]
            object.__setattr__(self, "tts_pitch", default_pitch)
        if not self.gemini_tts_voice:
            g_pool = GEMINI_TTS_POOLS.get(self.narrative_tone, GEMINI_TTS_POOLS["tecnico"])
            object.__setattr__(self, "gemini_tts_voice", random.choice(g_pool))
        if not self.voice_profile_label:
            use_vtx = self.google_ai_backend in {"vertex", "auto"} and bool(self.gcp_sa_json)
            if self.tts_provider == "gemini" and (self.gemini_api_key or use_vtx):
                tag = "Vertex TTS" if use_vtx and self.google_ai_backend == "vertex" else "Gemini TTS"
                object.__setattr__(
                    self,
                    "voice_profile_label",
                    f"{tag} ({self.gemini_tts_voice} · x{self.gemini_tts_speed:.2f})",
                )
            else:
                object.__setattr__(self, "voice_profile_label", profile["label"])
        if not self.ai_horde_api_key:
            object.__setattr__(self, "ai_horde_api_key", "0000000000")

    @property
    def is_long(self) -> bool:
        return self.video_format == "long"

    @property
    def is_micro(self) -> bool:
        return self.video_format == "micro"


def load_config() -> Config:
    return Config()
