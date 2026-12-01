"""TikTok Content Posting API v2 publisher (inbox draft or direct post)."""

from __future__ import annotations

import time
from pathlib import Path
from typing import Any

import requests

from ..config import Config
from . import get_platform_meta

TIKTOK_CHUNK_SIZE = 10 * 1024 * 1024  # 10 MB (within TikTok's 5 MB - 64 MB range)
TIKTOK_SINGLE_CHUNK_MAX = 64 * 1024 * 1024


def compute_tiktok_chunks(file_size: int) -> tuple[int, int]:
    """Compute (chunk_size, total_chunk_count) per TikTok Content Posting API spec."""
    if file_size <= TIKTOK_SINGLE_CHUNK_MAX:
        return file_size, 1
    total_chunks = max(1, file_size // TIKTOK_CHUNK_SIZE)
    return TIKTOK_CHUNK_SIZE, total_chunks


def _refresh_tiktok_token(config: Config) -> str:
    """Refresh TikTok OAuth access token when refresh credentials are configured."""
    if config.tiktok_refresh_token and config.tiktok_client_key and config.tiktok_client_secret:
        resp = requests.post(
            "https://open.tiktokapis.com/v2/oauth/token/",
            headers={"Content-Type": "application/x-www-form-urlencoded"},
            data={
                "client_key": config.tiktok_client_key,
                "client_secret": config.tiktok_client_secret,
                "grant_type": "refresh_token",
                "refresh_token": config.tiktok_refresh_token,
            },
            timeout=30,
        )
        if not resp.ok:
            raise RuntimeError(f"TikTok refresh token error ({resp.status_code}): {resp.text}")
        token = resp.json().get("access_token")
        if token:
            return token
    if config.tiktok_access_token:
        return config.tiktok_access_token
    raise RuntimeError(
        "Faltan credenciales de TikTok (TIKTOK_ACCESS_TOKEN o TIKTOK_REFRESH_TOKEN)."
    )


def _format_tiktok_error(resp: requests.Response) -> str:
    try:
        err = resp.json().get("error", {})
        code = str(err.get("code", ""))
        msg = str(err.get("message", ""))
        if code == "spam_risk_too_many_pending_share":
            return (
                "Límite de borradores pendientes en TikTok (máximo 5 en 24h). "
                "Abre la app de TikTok → Bandeja de entrada y publica o elimina los borradores pendientes."
            )
        if code or msg:
            return f"TikTok error {resp.status_code} ({code}): {msg}"
    except Exception:
        pass
    return f"TikTok error {resp.status_code}: {resp.text[:300]}"


def _poll_tiktok_publish_status(publish_id: str, access_token: str) -> str:
    """Poll TikTok publish status API to verify delivery or capture async fail_reason."""
    status_url = "https://open.tiktokapis.com/v2/post/publish/status/fetch/"
    headers = {
        "Authorization": f"Bearer {access_token}",
        "Content-Type": "application/json; charset=UTF-8",
    }
    last_status = "PROCESSING_UPLOAD"
    for _ in range(15):
        time.sleep(4)
        resp = requests.post(
            status_url, headers=headers, json={"publish_id": publish_id}, timeout=20
        )
        if not resp.ok:
            break
        data = resp.json().get("data", {})
        last_status = str(data.get("status", last_status))
        if last_status in {"SEND_TO_USER_INBOX", "PUBLISH_COMPLETE"}:
            return last_status
        if last_status == "FAILED":
            reason = str(data.get("fail_reason", "unknown"))
            raise RuntimeError(
                f"TikTok rechazó el video tras subirlo (fail_reason={reason})."
            )
    return last_status


def publish_tiktok(
    video_path: Path, metadata: dict[str, Any], config: Config
) -> str:
    """Upload an MP4 video to TikTok via Content Posting API v2 (chunk-safe)."""
    access_token = _refresh_tiktok_token(config)
    file_size = video_path.stat().st_size
    chunk_size, total_chunks = compute_tiktok_chunks(file_size)

    is_direct = config.tiktok_mode.lower() == "direct"
    endpoint = (
        "https://open.tiktokapis.com/v2/post/publish/video/init/"
        if is_direct
        else "https://open.tiktokapis.com/v2/post/publish/inbox/video/init/"
    )

    title, desc, tags_list = get_platform_meta(metadata, "tiktok")
    hashtags = " ".join(tags_list)
    caption = f"{title} {desc} {hashtags}".strip()[:2200]

    payload: dict[str, Any] = {
        "source_info": {
            "source": "FILE_UPLOAD",
            "video_size": file_size,
            "chunk_size": chunk_size,
            "total_chunk_count": total_chunks,
        }
    }
    if is_direct:
        payload["post_info"] = {
            "title": caption,
            "privacy_level": "SELF_ONLY",
            "disable_duet": False,
            "disable_comment": False,
            "disable_stitch": False,
        }

    init_resp = requests.post(
        endpoint,
        headers={
            "Authorization": f"Bearer {access_token}",
            "Content-Type": "application/json; charset=UTF-8",
        },
        json=payload,
        timeout=30,
    )
    if not init_resp.ok:
        raise RuntimeError(_format_tiktok_error(init_resp))

    data = init_resp.json().get("data", {})
    upload_url = data.get("upload_url")
    publish_id = data.get("publish_id", "unknown")
    if not upload_url:
        raise RuntimeError(f"TikTok no devolvió upload_url: {init_resp.text}")

    with open(video_path, "rb") as video_file:
        for idx in range(total_chunks):
            start = idx * chunk_size
            is_last = idx == total_chunks - 1
            end_exclusive = file_size if is_last else min(file_size, start + chunk_size)
            video_file.seek(start)
            chunk_bytes = video_file.read(end_exclusive - start)

            put_resp = requests.put(
                upload_url,
                headers={
                    "Content-Range": f"bytes {start}-{end_exclusive - 1}/{file_size}",
                    "Content-Type": "video/mp4",
                },
                data=chunk_bytes,
                timeout=240,
            )
            if not put_resp.ok:
                raise RuntimeError(
                    f"TikTok upload chunk {idx + 1}/{total_chunks} error ({put_resp.status_code}): {put_resp.text[:250]}"
                )

    final_status = _poll_tiktok_publish_status(publish_id, access_token)
    mode_label = "publicación directa" if is_direct else "borrador en bandeja TikTok"
    if final_status in {"SEND_TO_USER_INBOX", "PUBLISH_COMPLETE"}:
        return f"TikTok OK ({mode_label} entregado, publish_id={publish_id})"
    return f"TikTok en procesamiento ({final_status}, publish_id={publish_id})"
