"""TikTok Content Posting API v2 publisher (chunk-safe + status polling)."""

from __future__ import annotations

import time
from pathlib import Path
from typing import Any

import requests

from ..config import Config
from . import get_platform_meta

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
