"""TikTok Content Posting API v2 publisher (inbox draft or direct post)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import requests

from ..config import Config
from . import get_platform_meta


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
        resp.raise_for_status()
        token = resp.json().get("access_token")
        if token:
            return token
    if config.tiktok_access_token:
        return config.tiktok_access_token
    raise RuntimeError(
        "Faltan credenciales de TikTok (TIKTOK_ACCESS_TOKEN o TIKTOK_REFRESH_TOKEN)."
    )


def publish_tiktok(
    video_path: Path, metadata: dict[str, Any], config: Config
) -> str:
    """Upload a vertical MP4 video to TikTok via Content Posting API v2."""
    access_token = _refresh_tiktok_token(config)
    file_size = video_path.stat().st_size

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
            "chunk_size": file_size,
            "total_chunk_count": 1,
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
    init_resp.raise_for_status()
    data = init_resp.json().get("data", {})
    upload_url = data.get("upload_url")
    publish_id = data.get("publish_id", "unknown")
    if not upload_url:
        raise RuntimeError(f"TikTok no devolvió upload_url: {init_resp.text}")

    with open(video_path, "rb") as video_file:
        put_resp = requests.put(
            upload_url,
            headers={
                "Content-Range": f"bytes 0-{file_size - 1}/{file_size}",
                "Content-Type": "video/mp4",
            },
            data=video_file,
            timeout=240,
        )
    put_resp.raise_for_status()
    mode_label = "publicación directa" if is_direct else "borrador en bandeja TikTok"
    return f"TikTok OK ({mode_label}, publish_id={publish_id})"
