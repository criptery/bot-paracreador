"""Facebook Page Graph API video publisher."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import requests

from ..config import Config
from . import get_platform_meta


def publish_facebook(
    video_path: Path, metadata: dict[str, Any], config: Config
) -> str:
    """Upload a video (and thumbnail if available) to a Facebook Page."""
    if not (config.fb_page_id and config.fb_page_access_token):
        raise RuntimeError("Faltan credenciales FB_PAGE_ID o FB_PAGE_ACCESS_TOKEN.")

    url = f"https://graph-video.facebook.com/v21.0/{config.fb_page_id}/videos"
    title, desc, tags_list = get_platform_meta(metadata, "facebook")
    description = f"{desc}\n\n{' '.join(tags_list)}".strip()
    thumb_path = video_path.with_name("thumbnail.jpg")

    with open(video_path, "rb") as video_file:
        files: dict[str, Any] = {
            "source": (video_path.name, video_file, "video/mp4")
        }
        thumb_file = open(thumb_path, "rb") if thumb_path.exists() else None
        if thumb_file is not None:
            files["thumb"] = (thumb_path.name, thumb_file, "image/jpeg")
        try:
            resp = requests.post(
                url,
                data={
                    "access_token": config.fb_page_access_token,
                    "title": title[:255],
                    "description": description[:5000],
                },
                files=files,
                timeout=300,
            )
        finally:
            if thumb_file is not None:
                thumb_file.close()

    resp.raise_for_status()
    video_id = resp.json().get("id")
    if not video_id:
        raise RuntimeError(f"Respuesta inesperada de Facebook Graph API: {resp.text}")
    return f"https://www.facebook.com/{config.fb_page_id}/videos/{video_id}"
