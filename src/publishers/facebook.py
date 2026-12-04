"""Facebook Page Graph API resumable video publisher."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import requests

from ..config import Config
from . import get_platform_meta

GRAPH_VIDEO_BASE = "https://graph-video.facebook.com/v21.0"
GRAPH_API_BASE = "https://graph.facebook.com/v21.0"


def publish_facebook(video_path: Path, metadata: dict[str, Any], config: Config) -> str:
    if not (config.fb_page_id and config.fb_page_access_token):
        raise RuntimeError("Faltan credenciales FB_PAGE_ID o FB_PAGE_ACCESS_TOKEN.")

    endpoint = f"{GRAPH_VIDEO_BASE}/{config.fb_page_id}/videos"
    title, desc, tags_list = get_platform_meta(metadata, "facebook")
    description = f"{desc}\n\n{' '.join(tags_list)}".strip()
    file_size = video_path.stat().st_size

    start_resp = requests.post(
        endpoint,
        data={"access_token": config.fb_page_access_token, "upload_phase": "start", "file_size": str(file_size)},
        timeout=60,
    )
    if not start_resp.ok:
        raise RuntimeError(f"Facebook start error ({start_resp.status_code}): {start_resp.text}")
    sd = start_resp.json()
    session_id, video_id = sd["upload_session_id"], str(sd["video_id"])
    start_offset, end_offset = int(sd["start_offset"]), int(sd["end_offset"])

    with open(video_path, "rb") as vf:
        while start_offset < end_offset:
            vf.seek(start_offset)
            chunk = vf.read(end_offset - start_offset)
            tr = requests.post(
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
            if not tr.ok:
                raise RuntimeError(f"Facebook transfer error ({tr.status_code}): {tr.text}")
            td = tr.json()
            start_offset, end_offset = int(td["start_offset"]), int(td["end_offset"])

    fin = requests.post(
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
    if not fin.ok:
        raise RuntimeError(f"Facebook finish error ({fin.status_code}): {fin.text}")

    thumb_path = video_path.with_name("thumbnail.jpg")
    if thumb_path.exists():
        try:
            with open(thumb_path, "rb") as tf:
                requests.post(
                    f"{GRAPH_API_BASE}/{video_id}/thumbnails",
                    data={"access_token": config.fb_page_access_token, "is_preferred": "true"},
                    files={"source": (thumb_path.name, tf, "image/jpeg")},
                    timeout=60,
                )
        except Exception:
            pass
    return f"https://www.facebook.com/{config.fb_page_id}/videos/{video_id}"
