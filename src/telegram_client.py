"""Telegram Bot API helper for progress notifications, thumbnails, and approval."""

from __future__ import annotations

import html
import json
from pathlib import Path
from typing import Any

import requests

from .config import Config
from .publishers import get_platform_meta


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
        _bot_url(config.telegram_bot_token, "sendMessage"), json=payload, timeout=30
    )
    if not resp.ok:
        print(f"⚠️ Telegram sendMessage error ({resp.status_code}): {resp.text}")
    resp.raise_for_status()
    return resp.json()


def _send_thumbnail_if_present(thumb_path: Path, title: str, config: Config) -> None:
    if not thumb_path.exists():
        return
    try:
        with open(thumb_path, "rb") as img_file:
            resp = requests.post(
                _bot_url(config.telegram_bot_token, "sendPhoto"),
                data={
                    "chat_id": config.telegram_chat_id,
                    "caption": f"🖼️ <b>Miniatura generada:</b> {html.escape(title[:200])}",
                    "parse_mode": "HTML",
                },
                files={"photo": (thumb_path.name, img_file, "image/jpeg")},
                timeout=60,
            )
        if not resp.ok:
            print(f"⚠️ No se pudo enviar miniatura a Telegram: {resp.text}")
    except Exception as exc:
        print(f"⚠️ Error enviando miniatura a Telegram: {exc}")


def format_tiktok_copy_block(metadata: dict[str, Any]) -> str:
    """Build a complete, untruncated 1-tap copyable Telegram message for TikTok."""
    tt_title, tt_desc, tt_tags = get_platform_meta(metadata, "tiktok")
    debate_q = str(metadata.get("pregunta_debate") or "").strip()

    parts: list[str] = []
    if tt_title:
        parts.append(tt_title.strip())
    if tt_desc and tt_desc.strip().lower() != tt_title.strip().lower():
        parts.append(tt_desc.strip())
    joined_so_far = "\n".join(parts)
    if debate_q and "?" not in joined_so_far and "¿" not in joined_so_far:
        parts.append(debate_q)
    if tt_tags:
        parts.append(" ".join(tt_tags))

    raw_caption = "\n\n".join(p for p in parts if p)[:2200]
    escaped = html.escape(raw_caption, quote=False)
    return (
        "🎵 <b>Copy completo para TikTok</b> (toca el recuadro para copiar todo):\n"
        f"<pre>{escaped}</pre>"
    )


def format_visual_sources_summary(metadata: dict[str, Any]) -> str:
    """Format a compact Telegram HTML summary of visual providers and quota alerts."""
    sources = metadata.get("visual_sources") or {}
    disabled = metadata.get("disabled_providers") or []
    lines: list[str] = []
    if isinstance(sources, dict) and sources:
        ordered = sorted(sources.items(), key=lambda kv: (-int(kv[1]), kv[0]))
        parts = [f"{html.escape(str(k))} x{int(v)}" for k, v in ordered]
        lines.append(f"<b>Visuales:</b> {' · '.join(parts)}")
    if isinstance(disabled, list) and disabled:
        dis_txt = ", ".join(html.escape(str(p)) for p in disabled)
        lines.append(f"⚠️ <b>Cuota/límite alcanzado:</b> {dis_txt}")
    return "\n".join(lines)


def send_approval_video(
    video_path: Path,
    metadata: dict[str, Any],
    duration_sec: float,
    config: Config,
) -> dict[str, Any] | None:
    """Send generated thumbnail + video preview with inline approval buttons to Telegram."""
    if not (config.telegram_bot_token and config.telegram_chat_id):
        print("ℹ️ [Telegram omitido] Video listo para aprobación local.")
        return None

    thumb_path = video_path.with_name("thumbnail.jpg")
    _send_thumbnail_if_present(thumb_path, str(metadata.get("titulo", "")), config)

    mins = int(duration_sec // 60)
    secs = int(duration_sec % 60)
    fmt = metadata.get("video_format", config.video_format)
    style = html.escape(str(metadata.get("visual_style", config.visual_style)))
    tone = metadata.get("narrative_tone", config.narrative_tone)
    tone_tag = "🔮 Místico" if tone == "mistico" else "🔬 Técnico"
    if fmt == "long":
        fmt_tag = "📽️ Largo 16:9 (YouTube/FB · preview 60s)"
    elif duration_sec <= 180:
        fmt_tag = "✅ Corto 9:16 (Apto YouTube Shorts)"
    else:
        fmt_tag = "⚠️ Vertical >3m"

    plats = metadata.get("plataformas") or {}
    yt_raw = str((plats.get("youtube") or {}).get("titulo", metadata.get("titulo", "")))[:120]
    tt_raw = str((plats.get("tiktok") or {}).get("titulo", ""))[:135]
    yt_title = html.escape(yt_raw)
    tt_title = html.escape(tt_raw)
    voice_label = html.escape(
        str(metadata.get("voice_profile_label") or config.voice_profile_label or config.tts_voice)[:60]
    )
    sources_block = format_visual_sources_summary(metadata)
    lines = [
        "🎬 <b>Video listo para revisión</b>",
        f"<b>Formato:</b> {fmt_tag}",
        f"<b>Tono:</b> {tone_tag} · <b>Estilo:</b> {style}",
        f"<b>Voz:</b> 🎙️ {voice_label}",
        f"<b>Duración total:</b> {mins}m {secs:02d}s",
        f"<b>Run ID:</b> <code>{html.escape(config.github_run_id)}</code>",
    ]
    if sources_block:
        lines.append(sources_block)
    lines.append("")
    lines.append(f"<b>YT:</b> {yt_title}")
    if tt_title:
        lines.append(f"<b>TT:</b> {tt_title}")

    # Guarantee Telegram's 1024-char video caption limit without slicing mid-HTML tag
    caption = "\n".join(lines)
    while len(caption) > 1000 and len(lines) > 6:
        lines.pop()
        caption = "\n".join(lines)

    keyboard = build_approval_keyboard(config.github_run_id)
    result: dict[str, Any] | None = None
    try:
        with open(video_path, "rb") as video_file:
            resp = requests.post(
                _bot_url(config.telegram_bot_token, "sendVideo"),
                data={
                    "chat_id": config.telegram_chat_id,
                    "caption": caption,
                    "parse_mode": "HTML",
                    "supports_streaming": "true",
                    "reply_markup": json.dumps(keyboard),
                },
                files={"video": (video_path.name, video_file, "video/mp4")},
                timeout=300,
            )
        if not resp.ok:
            print(f"⚠️ Telegram sendVideo error ({resp.status_code}): {resp.text}")
        resp.raise_for_status()
        result = resp.json()
    except Exception as exc:
        print(f"⚠️ Falló sendVideo ({exc}); enviando botones de aprobación por mensaje de texto.")
        fallback_text = (
            f"{caption}\n\n"
            "⚠️ <i>No se pudo adjuntar el video preview por tamaño/tiempo de red, "
            "pero el video completo está guardado en GitHub listo para publicar:</i>"
        )
        result = send_message(fallback_text, config, reply_markup=keyboard)

    # Always send full untruncated TikTok copy in a dedicated message (4096-char limit, never cut off)
    try:
        send_message(format_tiktok_copy_block(metadata), config)
    except Exception as exc:
        print(f"⚠️ No se pudo enviar copy completo de TikTok: {exc}")
    return result
