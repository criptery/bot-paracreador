"""Facebook Page Graph API video publisher (resumable chunked upload + thumbnail)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import requests

from ..config import Config
from . import get_platform_meta

GRAPH_VIDEO_BASE = "https://graph-video.facebook.com/v21.0"
GRAPH_API_BASE = "https://graph.facebook.com/v21.0"


def _upload_facebook_thumbnail(
    video_id: str, thumb_path: Path, access_token: str
) -> None:
    """Attach a custom thumbnail to an uploaded Facebook video (non-fatal if rejected)."""
    if not thumb_path.exists():
        return
    try:
        with open(thumb_path, "rb") as thumb_file:
            resp = requests.post(
                f"{GRAPH_API_BASE}/{video_id}/thumbnails",
                data={"access_token": access_token, "is_preferred": "true"},
                files={"source": (thumb_path.name, thumb_file, "image/jpeg")},
                timeout=60,
            )
        if not resp.ok:
            print(f"⚠️ Facebook miniatura no aplicada ({resp.status_code}): {resp.text}")
    except Exception as exc:
        print(f"⚠️ No se pudo subir miniatura a Facebook: {exc}")


def publish_facebook(
    video_path: Path, metadata: dict[str, Any], config: Config
) -> str:
    """Upload a video to a Facebook Page using Meta's resumable upload protocol."""
    if not (config.fb_page_id and config.fb_page_access_token):
        raise RuntimeError("Faltan credenciales FB_PAGE_ID o FB_PAGE_ACCESS_TOKEN.")

    endpoint = f"{GRAPH_VIDEO_BASE}/{config.fb_page_id}/videos"
    title, desc, tags_list = get_platform_meta(metadata, "facebook")
    description = f"{desc}\n\n{' '.join(tags_list)}".strip()
    file_size = video_path.stat().st_size

    # 1. Start upload session
    start_resp = requests.post(
        endpoint,
        data={
            "access_token": config.fb_page_access_token,
            "upload_phase": "start",
            "file_size": str(file_size),
        },
        timeout=60,
    )
    if not start_resp.ok:
        raise RuntimeError(f"Facebook start error ({start_resp.status_code}): {start_resp.text}")

    start_data = start_resp.json()
    session_id = start_data["upload_session_id"]
    video_id = str(start_data["video_id"])
    start_offset = int(start_data["start_offset"])
    end_offset = int(start_data["end_offset"])

    # 2. Transfer chunks as directed by Meta offsets
    with open(video_path, "rb") as video_file:
        while start_offset < end_offset:
            video_file.seek(start_offset)
            chunk = video_file.read(end_offset - start_offset)
            transfer_resp = requests.post(
                endpoint,
                data={
                    "access_token": config.fb_page_access_token,
                    "upload_phase": "transfer",
                    "upload_session_id": session_id,
                    "start_offset": str(start_offset),
                },
                files={"video_file_chunk": ("chunk.mp4", chunk, "application/octet-stream")},
                timeout=180,
            )
            if not transfer_resp.ok:
                raise RuntimeError(
                    f"Facebook transfer error ({transfer_resp.status_code}): {transfer_resp.text}"
                )
            tdata = transfer_resp.json()
            start_offset = int(tdata["start_offset"])
            end_offset = int(tdata["end_offset"])

    # 3. Finish upload with title and description
    finish_resp = requests.post(
        endpoint,
        data={
            "access_token": config.fb_page_access_token,
            "upload_phase": "finish",
            "upload_session_id": session_id,
            "title": title[:255],
            "description": description[:5000],
        },
        timeout=90,
    )
    if not finish_resp.ok:
        raise RuntimeError(f"Facebook finish error ({finish_resp.status_code}): {finish_resp.text}")

    _upload_facebook_thumbnail(
        video_id, video_path.with_name("thumbnail.jpg"), config.fb_page_access_token
    )
    return f"https://www.facebook.com/{config.fb_page_id}/videos/{video_id}"
