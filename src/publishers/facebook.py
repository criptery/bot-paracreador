"""Facebook Page Graph API resumable video publisher."""

from __future__ import annotations

import time
from pathlib import Path
from typing import Any

import requests

from ..config import Config
from . import get_platform_meta, get_social_post_caption

GRAPH_VIDEO_BASE = "https://graph-video.facebook.com/v21.0"
GRAPH_API_BASE = "https://graph.facebook.com/v21.0"


def _resolve_page_access_token(config: Config) -> str:
    """Ensure we always hold a real Page Access Token (auto-exchanges a User Token via /{page_id}?fields=access_token)."""
    raw_token = (config.fb_page_access_token or config.ig_access_token or "").strip()
    if not (config.fb_page_id and raw_token):
        raise RuntimeError("Faltan credenciales FB_PAGE_ID o FB_PAGE_ACCESS_TOKEN.")
    try:
        resp = requests.get(
            f"{GRAPH_API_BASE}/{config.fb_page_id}",
            params={"fields": "access_token", "access_token": raw_token},
            timeout=20,
        )
        if resp.ok:
            page_tok = str(resp.json().get("access_token") or "").strip()
            if page_tok:
                return page_tok
    except Exception:
        pass
    return raw_token


def _fb_post_retry(
    url: str,
    data: dict[str, str],
    *,
    files_bytes: tuple[str, str, bytes, str] | None = None,
    timeout: int = 90,
    attempts: int = 3,
) -> requests.Response:
    """POST to Facebook Graph API with automatic retry on transient HTTP 5xx / Meta code 1-2 blips."""
    last_resp: requests.Response | None = None
    for i in range(attempts):
        kwargs: dict[str, Any] = {"data": data, "timeout": timeout}
        if files_bytes is not None:
            field_name, filename, raw_bytes, mime = files_bytes
            kwargs["files"] = {field_name: (filename, raw_bytes, mime)}
        resp = requests.post(url, **kwargs)
        last_resp = resp
        if resp.ok:
            return resp
        retryable = resp.status_code in {500, 502, 503, 504} or '"code":1' in resp.text or '"code":2' in resp.text
        if not retryable or i == attempts - 1:
            return resp
        wait_s = 5 * (i + 1)
        print(f"   ⚠️ Meta FB error temporal ({resp.status_code}); reintentando en {wait_s}s ({i + 1}/{attempts})...")
        time.sleep(wait_s)
    assert last_resp is not None
    return last_resp


def publish_facebook(video_path: Path, metadata: dict[str, Any], config: Config) -> str:
    page_token = _resolve_page_access_token(config)

    endpoint = f"{GRAPH_VIDEO_BASE}/{config.fb_page_id}/videos"
    title, desc, tags_list = get_platform_meta(metadata, "facebook")
    description = f"{desc}\n\n{' '.join(tags_list)}".strip()
    file_size = video_path.stat().st_size

    start_resp = _fb_post_retry(
        endpoint,
        data={"access_token": page_token, "upload_phase": "start", "file_size": str(file_size)},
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
            tr = _fb_post_retry(
                endpoint,
                data={
                    "access_token": page_token,
                    "upload_phase": "transfer",
                    "upload_session_id": session_id,
                    "start_offset": str(start_offset),
                },
                files_bytes=("video_file_chunk", "chunk.mp4", chunk, "application/octet-stream"),
                timeout=180,
            )
            if not tr.ok:
                raise RuntimeError(f"Facebook transfer error ({tr.status_code}): {tr.text}")
            td = tr.json()
            start_offset, end_offset = int(td["start_offset"]), int(td["end_offset"])

    fin_data: dict[str, str] = {
        "access_token": page_token,
        "upload_phase": "finish",
        "upload_session_id": session_id,
        "title": title[:255],
        "description": description[:5000],
    }
    if config.declare_ai_content:
        fin_data["is_ai_generated"] = "true"
    fin = _fb_post_retry(endpoint, data=fin_data, timeout=90)
    if not fin.ok and config.declare_ai_content and fin.status_code == 400 and "is_ai_generated" in (fin.text or ""):
        fin_data.pop("is_ai_generated", None)
        fin = _fb_post_retry(endpoint, data=fin_data, timeout=90)
    if not fin.ok:
        raise RuntimeError(f"Facebook finish error ({fin.status_code}): {fin.text}")

    thumb_path = video_path.with_name("thumbnail.jpg")
    if thumb_path.exists():
        try:
            with open(thumb_path, "rb") as tf:
                requests.post(
                    f"{GRAPH_API_BASE}/{video_id}/thumbnails",
                    data={"access_token": page_token, "is_preferred": "true"},
                    files={"source": (thumb_path.name, tf, "image/jpeg")},
                    timeout=60,
                )
        except Exception:
            pass
    return f"https://www.facebook.com/{config.fb_page_id}/videos/{video_id}"


def publish_facebook_post(video_path: Path, metadata: dict[str, Any], config: Config) -> str:
    """Publish a 4:5 editorial cover card + rich Story-Excerpt caption to the Facebook Page feed."""
    page_token = _resolve_page_access_token(config)

    post_img = video_path.with_name("post_card.jpg")
    if not post_img.exists():
        post_img = video_path.with_name("thumbnail.jpg")
    if not post_img.exists():
        raise FileNotFoundError("No se encontró post_card.jpg ni thumbnail.jpg para el Post de Facebook.")

    caption = get_social_post_caption(metadata, mode=config.post_text_mode, platform="facebook")
    post_bytes = post_img.read_bytes()
    photo_data: dict[str, str] = {"access_token": page_token, "message": caption[:8000]}
    if config.declare_ai_content:
        photo_data["is_ai_generated"] = "true"
    resp = _fb_post_retry(
        f"{GRAPH_API_BASE}/{config.fb_page_id}/photos",
        data=photo_data,
        files_bytes=("source", post_img.name, post_bytes, "image/jpeg"),
        timeout=60,
    )
    if not resp.ok and config.declare_ai_content and resp.status_code == 400 and "is_ai_generated" in (resp.text or ""):
        photo_data.pop("is_ai_generated", None)
        resp = _fb_post_retry(
            f"{GRAPH_API_BASE}/{config.fb_page_id}/photos",
            data=photo_data,
            files_bytes=("source", post_img.name, post_bytes, "image/jpeg"),
            timeout=60,
        )
    if not resp.ok:
        raise RuntimeError(f"Facebook photo post error ({resp.status_code}): {resp.text[:260]}")
    post_id = str(resp.json().get("post_id") or resp.json().get("id") or "")
    return f"https://www.facebook.com/{post_id}" if post_id else "Facebook Post OK"


def publish_facebook_story(video_path: Path, metadata: dict[str, Any], config: Config) -> str:
    """Publish a 9:16 24h teaser Story card to Facebook Page Stories (2-step unpublished photo -> photo_stories)."""
    page_token = _resolve_page_access_token(config)

    story_img = video_path.with_name("story.jpg")
    if not story_img.exists():
        story_img = video_path.with_name("thumbnail.jpg")
    if not story_img.exists():
        raise FileNotFoundError("No se encontró story.jpg ni thumbnail.jpg para la Historia de Facebook.")

    with open(story_img, "rb") as sf:
        up = requests.post(
            f"{GRAPH_API_BASE}/{config.fb_page_id}/photos",
            data={"access_token": page_token, "published": "false"},
            files={"source": (story_img.name, sf, "image/jpeg")},
            timeout=60,
        )
    if not up.ok:
        raise RuntimeError(f"Facebook story upload error ({up.status_code}): {up.text[:250]}")
    photo_id = str(up.json().get("id") or "").strip()
    if not photo_id:
        raise RuntimeError("Facebook no devolvió photo_id para la historia.")

    st_resp = requests.post(
        f"{GRAPH_API_BASE}/{config.fb_page_id}/photo_stories",
        data={"access_token": page_token, "photo_id": photo_id},
        timeout=60,
    )
    if not st_resp.ok:
        raise RuntimeError(f"Facebook photo_stories error ({st_resp.status_code}): {st_resp.text[:250]}")
    post_id = str(st_resp.json().get("post_id") or photo_id)
    return f"Facebook Story OK (post_id={post_id})"
