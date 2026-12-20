"""TikTok Content Posting API v2 publisher (chunk-safe + status polling)."""

from __future__ import annotations

import subprocess
import tempfile
import time
from pathlib import Path
from typing import Any

import requests

from ..config import Config
from . import get_platform_meta, get_social_post_caption
from .instagram import stage_public_github_assets

TIKTOK_CHUNK_SIZE = 10 * 1024 * 1024
TIKTOK_SINGLE_CHUNK_MAX = 64 * 1024 * 1024


def compute_tiktok_chunks(file_size: int) -> tuple[int, int]:
    if file_size <= TIKTOK_SINGLE_CHUNK_MAX:
        return file_size, 1
    return TIKTOK_CHUNK_SIZE, max(1, file_size // TIKTOK_CHUNK_SIZE)


def _refresh_tiktok_token(config: Config) -> str:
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
            raise RuntimeError(f"TikTok refresh error ({resp.status_code}): {resp.text}")
        tok = resp.json().get("access_token")
        if tok:
            return tok
    if config.tiktok_access_token:
        return config.tiktok_access_token
    raise RuntimeError("Faltan credenciales de TikTok.")


def _poll_status(publish_id: str, access_token: str) -> str:
    headers = {"Authorization": f"Bearer {access_token}", "Content-Type": "application/json; charset=UTF-8"}
    last = "PROCESSING_UPLOAD"
    for _ in range(15):
        time.sleep(4)
        resp = requests.post(
            "https://open.tiktokapis.com/v2/post/publish/status/fetch/",
            headers=headers,
            json={"publish_id": publish_id},
            timeout=20,
        )
        if not resp.ok:
            break
        data = resp.json().get("data", {})
        last = str(data.get("status", last))
        if last in {"SEND_TO_USER_INBOX", "PUBLISH_COMPLETE"}:
            return last
        if last == "FAILED":
            raise RuntimeError(f"TikTok rechazó el video (fail_reason={data.get('fail_reason', 'unknown')}).")
    return last


def publish_tiktok(video_path: Path, metadata: dict[str, Any], config: Config) -> str:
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
            "title": f"{title} {desc} {' '.join(tags_list)}".strip()[:2200],
            "privacy_level": "SELF_ONLY",
            "is_aigc": bool(config.declare_ai_content),
        }

    init_resp = requests.post(
        endpoint,
        headers={"Authorization": f"Bearer {access_token}", "Content-Type": "application/json; charset=UTF-8"},
        json=payload,
        timeout=30,
    )
    if not init_resp.ok:
        raise RuntimeError(f"TikTok init error ({init_resp.status_code}): {init_resp.text[:300]}")
    data = init_resp.json().get("data", {})
    upload_url, publish_id = data.get("upload_url"), data.get("publish_id", "unknown")

    with open(video_path, "rb") as vf:
        for idx in range(total_chunks):
            start = idx * chunk_size
            end_excl = file_size if idx == total_chunks - 1 else min(file_size, start + chunk_size)
            vf.seek(start)
            put = requests.put(
                upload_url,
                headers={"Content-Range": f"bytes {start}-{end_excl - 1}/{file_size}", "Content-Type": "video/mp4"},
                data=vf.read(end_excl - start),
                timeout=240,
            )
            if not put.ok:
                raise RuntimeError(f"TikTok chunk {idx + 1} error ({put.status_code}): {put.text[:250]}")

    status = _poll_status(publish_id, access_token)
    return f"TikTok OK ({status}, publish_id={publish_id})"


def _render_card_to_tiktok_mp4(img_path: Path, out_mp4: Path, duration_sec: float = 6.0) -> Path:
    """Convert a 4:5 or 9:16 social card JPG into a crisp 1080x1920 MP4 for TikTok FILE_UPLOAD (zero domain verification)."""
    fps = 30
    frames = max(60, int(round(duration_sec * fps)))
    vf = (
        "split[bg][fg];"
        "[bg]scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920,boxblur=24:4[bgb];"
        "[fg]scale=1080:1920:force_original_aspect_ratio=decrease[fgf];"
        "[bgb][fgf]overlay=(W-w)/2:(H-h)/2,"
        f"zoompan=z='min(zoom+0.0005,1.06)':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':d={frames}:s=1080x1920:fps={fps},"
        "format=yuv420p"
    )
    res = subprocess.run(
        [
            "ffmpeg", "-y",
            "-loop", "1", "-i", str(img_path),
            "-f", "lavfi", "-t", f"{duration_sec:.2f}", "-i", "anullsrc=r=44100:cl=stereo",
            "-vf", vf,
            "-c:v", "libx264", "-preset", "veryfast", "-crf", "21",
            "-c:a", "aac", "-b:a", "128k",
            "-shortest", "-movflags", "+faststart",
            str(out_mp4),
        ],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    if res.returncode != 0 or not out_mp4.exists():
        raise RuntimeError(f"FFmpeg no pudo preparar la tarjeta para TikTok: {res.stderr[-300:]}")
    return out_mp4


def _upload_tiktok_mp4_file(
    mp4_path: Path,
    access_token: str,
    *,
    is_direct: bool = False,
    caption_text: str = "",
) -> tuple[str, str]:
    """Upload a local MP4 via TikTok FILE_UPLOAD (works without PULL_FROM_URL domain verification)."""
    file_size = mp4_path.stat().st_size
    chunk_size, total_chunks = compute_tiktok_chunks(file_size)
    endpoint = (
        "https://open.tiktokapis.com/v2/post/publish/video/init/"
        if is_direct
        else "https://open.tiktokapis.com/v2/post/publish/inbox/video/init/"
    )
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
            "title": (caption_text or "document_ai").strip()[:2200],
            "privacy_level": "SELF_ONLY",
        }
    init_resp = requests.post(
        endpoint,
        headers={"Authorization": f"Bearer {access_token}", "Content-Type": "application/json; charset=UTF-8"},
        json=payload,
        timeout=30,
    )
    if not init_resp.ok:
        raise RuntimeError(f"TikTok FILE_UPLOAD init error ({init_resp.status_code}): {init_resp.text[:300]}")
    data = init_resp.json().get("data", {})
    upload_url, publish_id = data.get("upload_url"), str(data.get("publish_id") or "unknown")
    with open(mp4_path, "rb") as vf:
        for idx in range(total_chunks):
            start = idx * chunk_size
            end_excl = file_size if idx == total_chunks - 1 else min(file_size, start + chunk_size)
            vf.seek(start)
            put = requests.put(
                upload_url,
                headers={"Content-Range": f"bytes {start}-{end_excl - 1}/{file_size}", "Content-Type": "video/mp4"},
                data=vf.read(end_excl - start),
                timeout=180,
            )
            if not put.ok:
                raise RuntimeError(f"TikTok upload chunk {idx + 1} error ({put.status_code}): {put.text[:250]}")
    status = _poll_status(publish_id, access_token)
    return status, publish_id


def publish_tiktok_photo_post(video_path: Path, metadata: dict[str, Any], config: Config) -> str:
    """Publish a native TikTok Photo Carousel (swipeable images + preloaded title & story excerpt) when TIKTOK_MEDIA_PROXY_URL is set, else FILE_UPLOAD clip."""
    access_token = _refresh_tiktok_token(config)
    post_img = video_path.with_name("post_card.jpg")
    if not post_img.exists():
        post_img = video_path.with_name("thumbnail.jpg")
    if not post_img.exists():
        raise FileNotFoundError("No se encontró post_card.jpg ni thumbnail.jpg para TikTok Post.")

    title, _, _ = get_platform_meta(metadata, "tiktok")
    caption = get_social_post_caption(metadata, mode=config.post_text_mode, platform="tiktok")
    is_direct = config.tiktok_mode.lower() == "direct"
    proxy_url = (config.tiktok_media_proxy_url or "").strip()

    if proxy_url:
        slides = [post_img]
        for idx in range(1, 6):
            cand = video_path.with_name(f"carousel_{idx:02d}.jpg")
            if cand.exists():
                slides.append(cand)
        with stage_public_github_assets(slides, config, proxy_base_url=proxy_url) as photo_urls:
            payload: dict[str, Any] = {
                "post_info": {
                    "title": title[:90],
                    "description": caption[:4000],
                    "is_aigc": bool(config.declare_ai_content),
                },
                "source_info": {
                    "source": "PULL_FROM_URL",
                    "photo_cover_index": 0,
                    "photo_images": photo_urls,
                },
                "post_mode": "DIRECT_POST" if is_direct else "MEDIA_UPLOAD",
                "media_type": "PHOTO",
            }
            if is_direct:
                payload["post_info"]["privacy_level"] = "SELF_ONLY"
            resp = requests.post(
                "https://open.tiktokapis.com/v2/post/publish/content/init/",
                headers={"Authorization": f"Bearer {access_token}", "Content-Type": "application/json; charset=UTF-8"},
                json=payload,
                timeout=45,
            )
            if not resp.ok:
                raise RuntimeError(f"TikTok Photo Carousel error ({resp.status_code}): {resp.text[:280]}")
            publish_id = str((resp.json().get("data") or {}).get("publish_id") or "unknown")
            status = _poll_status(publish_id, access_token)
        return f"TikTok Carrusel ({len(slides)} fotos + texto precargado · {status}, id={publish_id})"

    with tempfile.TemporaryDirectory(prefix="tt_post_") as td:
        card_mp4 = _render_card_to_tiktok_mp4(post_img, Path(td) / "tiktok_post_card.mp4", duration_sec=6.0)
        status, publish_id = _upload_tiktok_mp4_file(
            card_mp4, access_token, is_direct=is_direct, caption_text=caption
        )
    return f"TikTok Post enviado ({status}, publish_id={publish_id})"


def publish_tiktok_story(video_path: Path, metadata: dict[str, Any], config: Config) -> str:
    """Send 9:16 story.jpg to TikTok Inbox (native Photo Mode via verified proxy URL when configured, else 5s HD clip via FILE_UPLOAD)."""
    access_token = _refresh_tiktok_token(config)
    story_img = video_path.with_name("story.jpg")
    if not story_img.exists():
        story_img = video_path.with_name("thumbnail.jpg")
    if not story_img.exists():
        raise FileNotFoundError("No se encontró story.jpg ni thumbnail.jpg para TikTok Story.")

    title, _, tags_list = get_platform_meta(metadata, "tiktok")
    social = metadata.get("social_posts") if isinstance(metadata.get("social_posts"), dict) else {}
    hook = str(social.get("story_hook") or title).strip()
    story_caption = f"{hook} {' '.join(tags_list[:4])}".strip()[:300]
    proxy_url = (config.tiktok_media_proxy_url or "").strip()

    if proxy_url:
        with stage_public_github_assets([story_img], config, proxy_base_url=proxy_url) as photo_urls:
            payload: dict[str, Any] = {
                "post_info": {
                    "title": hook[:90],
                    "description": story_caption,
                    "is_aigc": bool(config.declare_ai_content),
                },
                "source_info": {
                    "source": "PULL_FROM_URL",
                    "photo_cover_index": 0,
                    "photo_images": photo_urls,
                },
                "post_mode": "MEDIA_UPLOAD",
                "media_type": "PHOTO",
            }
            resp = requests.post(
                "https://open.tiktokapis.com/v2/post/publish/content/init/",
                headers={"Authorization": f"Bearer {access_token}", "Content-Type": "application/json; charset=UTF-8"},
                json=payload,
                timeout=45,
            )
            if not resp.ok:
                raise RuntimeError(f"TikTok Story Photo error ({resp.status_code}): {resp.text[:280]}")
            publish_id = str((resp.json().get("data") or {}).get("publish_id") or "unknown")
            status = _poll_status(publish_id, access_token)
        return f"TikTok Story (foto + texto) en Bandeja ({status}, toca 'Tu Historia' · id={publish_id})"

    with tempfile.TemporaryDirectory(prefix="tt_story_") as td:
        story_mp4 = _render_card_to_tiktok_mp4(story_img, Path(td) / "tiktok_story_card.mp4", duration_sec=5.0)
        status, publish_id = _upload_tiktok_mp4_file(
            story_mp4, access_token, is_direct=False, caption_text=story_caption
        )
    return f"TikTok Story enviada a Bandeja ({status}, toca 'Tu Historia' en la app · id={publish_id})"
