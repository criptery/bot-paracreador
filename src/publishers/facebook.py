"""Facebook Page Graph API video publisher."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import requests

from ..config import Config


def publish_facebook(
    video_path: Path, metadata: dict[str, Any], config: Config
) -> str:
    """Upload a video to a Facebook Page via Meta Graph API."""
    if not (config.fb_page_id and config.fb_page_access_token):
        raise RuntimeError("Faltan credenciales FB_PAGE_ID o FB_PAGE_ACCESS_TOKEN.")

    url = f"https://graph-video.facebook.com/v21.0/{config.fb_page_id}/videos"
    hashtags = " ".join(metadata.get("hashtags", []))
    description = f"{metadata.get('descripcion', '')}\n\n{hashtags}".strip()

    with open(video_path, "rb") as video_file:
        resp = requests.post(
            url,
            data={
                "access_token": config.fb_page_access_token,
                "title": str(metadata.get("titulo", ""))[:255],
                "description": description[:5000],
            },
            files={"source": (video_path.name, video_file, "video/mp4")},
            timeout=180,
        )
    resp.raise_for_status()
    video_id = resp.json().get("id")
    if not video_id:
        raise RuntimeError(f"Respuesta inesperada de Facebook Graph API: {resp.text}")
    return f"https://www.facebook.com/{config.fb_page_id}/videos/{video_id}"
