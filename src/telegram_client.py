"""Telegram helper for V2 (notifications, visual/budget telemetry, and approval)."""

from __future__ import annotations

import html
import json
from pathlib import Path
from typing import Any

import requests

from .config import Config


def _bot_url(token: str, method: str) -> str:
    return f"https://api.telegram.org/bot{token}/{method}"


def build_approval_keyboard(run_id: str) -> dict[str, Any]:
    return {
        "inline_keyboard": [
            [{"text": "📅 Programar (1/día · Lun-Dom)", "callback_data": f"sched:{run_id}"}],
            [{"text": "✅ Publicar Video ahora en todas", "callback_data": f"pub:{run_id}:all"}],
            [
                {"text": "📺 YT", "callback_data": f"pub:{run_id}:youtube"},
                {"text": "📘 FB", "callback_data": f"pub:{run_id}:facebook"},
                {"text": "🎵 TT", "callback_data": f"pub:{run_id}:tiktok"},
                {"text": "📸 IG Reel", "callback_data": f"pub:{run_id}:instagram"},
            ],
            [
                {"text": "📰 Post Completo", "callback_data": f"pub:{run_id}:posts"},
                {"text": "📲 Historias 24h", "callback_data": f"pub:{run_id}:stories"},
            ],
            [{"text": "❌ Descartar", "callback_data": f"pub:{run_id}:cancel"}],
        ]
    }


def send_message(text: str, config: Config, reply_markup: dict[str, Any] | None = None) -> dict[str, Any] | None:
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
    resp = requests.post(_bot_url(config.telegram_bot_token, "sendMessage"), json=payload, timeout=30)
    resp.raise_for_status()
    return resp.json()


def send_approval_video(
    video_path: Path,
    metadata: dict[str, Any],
    duration_sec: float,
    config: Config,
) -> dict[str, Any] | None:
    if not (config.telegram_bot_token and config.telegram_chat_id):
        print("ℹ️ [Telegram omitido] Video V2 listo para revisión local.")
        return None

    thumb = video_path.with_name("thumbnail.jpg")
    if thumb.exists():
        try:
            with open(thumb, "rb") as tf:
                requests.post(
                    _bot_url(config.telegram_bot_token, "sendPhoto"),
                    data={
                        "chat_id": config.telegram_chat_id,
                        "caption": f"🖼️ <b>Miniatura V2:</b> {html.escape(str(metadata.get('titulo', ''))[:180])}",
                        "parse_mode": "HTML",
                    },
                    files={"photo": (thumb.name, tf, "image/jpeg")},
                    timeout=60,
                )
        except Exception:
            pass

    mins, secs = int(duration_sec // 60), int(duration_sec % 60)
    sources = metadata.get("visual_sources") or {}
    src_line = " · ".join(f"{html.escape(str(k))} x{int(v)}" for k, v in sources.items()) if sources else ""
    voice_lbl = html.escape(str(metadata.get("voice_profile_label") or config.voice_profile_label))
    est_usd = float(metadata.get("estimated_google_usd") or 0.0)
    backend_tag = (
        "GCP Free Credit · Vertex AI"
        if str(metadata.get("google_ai_backend") or config.google_ai_backend).lower() == "vertex"
        else "AI Studio $10/mes"
    )
    usd_line = f"<b>Crédito ({backend_tag}) est.:</b> ~${est_usd:.2f} USD\n" if est_usd > 0 else f"<b>Backend IA:</b> {backend_tag}\n"
    research_line = "<b>Investigación:</b> 🔎 Google Search en vivo\n" if metadata.get("grounded_with_search") else ""
    style_lbl = html.escape(str(metadata.get("visual_style", config.visual_style)))
    tone_lbl = html.escape(str(metadata.get("narrative_tone", config.narrative_tone)))
    arch_lbl = html.escape(str(metadata.get("archetype_label") or "").strip())
    arch_line = f"<b>Enfoque:</b> {arch_lbl}\n" if arch_lbl else ""
    engine_line = (
        f"<b>Motor:</b> ⚛️ Remotion ({style_lbl} · {tone_lbl})\n"
        if str(metadata.get("render_engine") or "").lower() == "remotion"
        else ""
    )
    caption = (
        f"🎬 <b>document_ai V2 — Video listo</b>\n"
        f"<b>Formato:</b> {html.escape(str(metadata.get('video_format', config.video_format)))} · "
        f"<b>Estilo:</b> {html.escape(str(metadata.get('visual_style', config.visual_style)))}\n"
        + arch_line
        + f"<b>Voz:</b> {voice_lbl}\n"
        f"<b>Duración:</b> {mins}m {secs:02d}s · <b>Run ID:</b> <code>{html.escape(config.github_run_id)}</code>\n"
        + engine_line
        + research_line
        + (f"<b>Fuentes:</b> {src_line}\n" if src_line else "")
        + usd_line
        + f"\n<b>Título:</b> {html.escape(str(metadata.get('titulo', '')))}"
    )[:1020]

    kb = build_approval_keyboard(config.github_run_id)
    sent_resp: dict[str, Any] | None = None
    last_err = ""
    for attempt in range(3):
        try:
            with open(video_path, "rb") as vf:
                resp = requests.post(
                    _bot_url(config.telegram_bot_token, "sendVideo"),
                    data={
                        "chat_id": config.telegram_chat_id,
                        "caption": caption,
                        "parse_mode": "HTML",
                        "supports_streaming": "true",
                        "reply_markup": json.dumps(kb),
                    },
                    files={"video": (video_path.name, vf, "video/mp4")},
                    timeout=300,
                )
            resp.raise_for_status()
            sent_resp = resp.json()
            break
        except Exception as exc:
            last_err = str(exc)[:140]
            if attempt < 2:
                import time as _time
                _time.sleep(3 * (attempt + 1))
    if sent_resp is None:
        print(f"⚠️ Telegram sendVideo falló tras 3 intentos: {last_err}")
        sent_resp = send_message(
            f"{caption}\n\n⚠️ <i>Preview omitido por red; video guardado listo para publicar.</i>",
            config,
            reply_markup=kb,
        )

    # Send complete, untruncated social copy (YouTube, TikTok, Facebook) right after the video
    plataformas = metadata.get("plataformas") or {}
    if isinstance(plataformas, dict) and plataformas:
        copy_blocks: list[str] = ["📋 <b>Copy completo listo para redes (V2)</b>"]
        for key, icon, label in (
            ("tiktok", "🎵", "TikTok"),
            ("youtube", "📺", "YouTube"),
            ("facebook", "📘", "Facebook"),
        ):
            pdata = plataformas.get(key) or {}
            if not isinstance(pdata, dict):
                continue
            p_title = html.escape(str(pdata.get("titulo") or metadata.get("titulo") or ""))
            p_desc = html.escape(str(pdata.get("descripcion") or ""))
            tags = pdata.get("hashtags") or []
            p_tags = html.escape(" ".join(str(t) for t in tags))
            block = f"{icon} <b>{label}</b>\n<b>Título:</b> {p_title}\n{p_desc}"
            if p_tags:
                block += f"\n{p_tags}"
            copy_blocks.append(block)

        full_copy = "\n\n".join(copy_blocks)
        if len(full_copy) <= 3900:
            send_message(full_copy, config)
        else:
            for block in copy_blocks[1:]:
                send_message(f"📋 <b>Copy completo V2</b>\n\n{block}", config)

    return sent_resp
