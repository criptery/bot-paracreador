"""Telegram Bot API helper for progress notifications and approval workflows."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import requests

from .config import Config


def _bot_url(token: str, method: str) -> str:
    return f"https://api.telegram.org/bot{token}/{method}"


def build_approval_keyboard(run_id: str) -> dict[str, Any]:
    """Build inline approval buttons respecting Telegram's 64-byte callback_data cap."""
    return {
        "inline_keyboard": [
            [{"text": "✅ Publicar en todas", "callback_data": f"pub:{run_id}:all"}],
            [
                {"text": "📺 YouTube", "callback_data": f"pub:{run_id}:youtube"},
                {"text": "📘 Facebook", "callback_data": f"pub:{run_id}:facebook"},
                {"text": "🎵 TikTok", "callback_data": f"pub:{run_id}:tiktok"},
            ],
            [{"text": "❌ Descartar", "callback_data": f"pub:{run_id}:cancel"}],
        ]
    }


def send_message(
    text: str, config: Config, reply_markup: dict[str, Any] | None = None
) -> dict[str, Any] | None:
    """Send a text notification to the configured Telegram chat."""
    if not (config.telegram_bot_token and config.telegram_chat_id):
        print(f"ℹ️ [Telegram omitido] {text}")
        return None

    payload: dict[str, Any] = {
        "chat_id": config.telegram_chat_id,
        "text": text[:4000],
        "parse_mode": "HTML",
        "disable_web_page_preview": True,
    }
    if reply_markup:
        payload["reply_markup"] = reply_markup

    resp = requests.post(
        _bot_url(config.telegram_bot_token, "sendMessage"), json=payload, timeout=20
    )
    resp.raise_for_status()
    return resp.json()


def send_approval_video(
    video_path: Path,
    metadata: dict[str, Any],
    duration_sec: float,
    config: Config,
) -> dict[str, Any] | None:
    """Send generated video preview with inline approval buttons to Telegram."""
    if not (config.telegram_bot_token and config.telegram_chat_id):
        print("ℹ️ [Telegram omitido] Video listo para aprobación local.")
        return None

    mins = int(duration_sec // 60)
    secs = int(duration_sec % 60)
    shorts_tag = "✅ Apto YouTube Shorts" if duration_sec <= 180 else "⚠️ Video estándar (>3m)"
    tags = " ".join(metadata.get("hashtags", []))
    caption = (
        f"🎬 <b>Video listo para revisión</b>\n"
        f"<b>Título:</b> {metadata.get('titulo', 'Sin título')}\n"
        f"<b>Duración:</b> {mins}m {secs:02d}s ({shorts_tag})\n"
        f"<b>Run ID:</b> <code>{config.github_run_id}</code>\n\n"
        f"{metadata.get('descripcion', '')}\n{tags}"
    )[:1020]

    keyboard = json.dumps(build_approval_keyboard(config.github_run_id))
    with open(video_path, "rb") as video_file:
        resp = requests.post(
            _bot_url(config.telegram_bot_token, "sendVideo"),
            data={
                "chat_id": config.telegram_chat_id,
                "caption": caption,
                "parse_mode": "HTML",
                "supports_streaming": "true",
                "reply_markup": keyboard,
            },
            files={"video": (video_path.name, video_file, "video/mp4")},
            timeout=120,
        )
    resp.raise_for_status()
    return resp.json()
