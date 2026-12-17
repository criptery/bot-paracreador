"""Instagram Graph API publisher: Reels, Written Story-Excerpt Feed Posts, and 24h Stories.

Uses temporary public GitHub Release asset staging so Instagram's crawler can fetch MP4/JPG via HTTPS
at $0 cost on public repos, automatically deleting the staged asset right after publishing!
"""

from __future__ import annotations

import contextlib
import time
import uuid
from pathlib import Path
from typing import Any, Iterator

import requests

from ..config import Config
from . import get_platform_meta, get_social_post_caption

IG_GRAPH_BASE = "https://graph.facebook.com/v21.0"
STAGING_TAG = "v2-ig-media-staging"


def _resolve_ig_credentials(config: Config) -> tuple[str, str]:
    ig_id = (config.ig_user_id or "").strip()
    token = (config.ig_access_token or config.fb_page_access_token or "").strip()
    if not (ig_id and token):
        raise RuntimeError(
            "Faltan IG_USER_ID o IG_ACCESS_TOKEN (o FB_PAGE_ACCESS_TOKEN con permisos instagram_content_publish)."
        )
    return ig_id, token


@contextlib.contextmanager
def stage_public_github_assets(
    file_paths: list[Path],
    config: Config,
    proxy_base_url: str = "",
) -> Iterator[list[str]]:
    """Upload 1..N files as temporary GitHub Release assets, yielding public URLs (or verified proxy URLs), then delete them."""
    repo = (config.github_repository or "").strip()
    gh_token = (config.github_token or "").strip()
    if not (repo and gh_token):
        raise RuntimeError(
            "Se requiere una URL pública HTTPS: ejecuta desde GitHub Actions "
            "(donde GITHUB_REPOSITORY y GITHUB_TOKEN se inyectan automáticamente en tu repo público)."
        )

    gh_headers = {
        "Authorization": f"Bearer {gh_token}",
        "Accept": "application/vnd.github+json",
        "User-Agent": "bot-paranormalV2-ig-staging",
    }
    rel_url = f"https://api.github.com/repos/{repo}/releases/tags/{STAGING_TAG}"
    rel_resp = requests.get(rel_url, headers=gh_headers, timeout=30)
    if rel_resp.status_code == 404:
        create_resp = requests.post(
            f"https://api.github.com/repos/{repo}/releases",
            headers=gh_headers,
            json={
                "tag_name": STAGING_TAG,
                "name": "Temporary Social Media Staging (Auto-cleaned)",
                "body": "Temporary asset bucket for Meta/TikTok Graph API crawlers.",
                "draft": False,
                "prerelease": True,
            },
            timeout=30,
        )
        if not create_resp.ok:
            raise RuntimeError(f"No se pudo crear release temporal en GitHub ({create_resp.status_code}): {create_resp.text[:200]}")
        release_data = create_resp.json()
    else:
        rel_resp.raise_for_status()
        release_data = rel_resp.json()

    upload_tmpl = str(release_data.get("upload_url") or "").split("{", 1)[0]
    if not upload_tmpl:
        raise RuntimeError("GitHub Release no devolvió upload_url.")

    proxy_clean = (proxy_base_url or "").strip().rstrip("/")
    uploaded_ids: list[str] = []
    public_urls: list[str] = []
    try:
        for file_path in file_paths:
            ext = file_path.suffix.lower() or ".mp4"
            mime = "video/mp4" if ext == ".mp4" else ("image/png" if ext == ".png" else "image/jpeg")
            unique_name = f"media_{uuid.uuid4().hex[:10]}{ext}"
            with open(file_path, "rb") as fp:
                up_resp = requests.post(
                    f"{upload_tmpl}?name={unique_name}",
                    headers={
                        "Authorization": f"Bearer {gh_token}",
                        "Content-Type": mime,
                        "Accept": "application/vnd.github+json",
                    },
                    data=fp.read(),
                    timeout=180,
                )
            if not up_resp.ok:
                raise RuntimeError(f"Error subiendo asset temporal ({up_resp.status_code}): {up_resp.text[:200]}")
            asset_json = up_resp.json()
            aid = str(asset_json.get("id") or "")
            if aid:
                uploaded_ids.append(aid)
            if proxy_clean:
                public_urls.append(f"{proxy_clean}/asset/{STAGING_TAG}/{unique_name}")
            else:
                direct_url = str(asset_json.get("browser_download_url") or "")
                if not direct_url:
                    raise RuntimeError("Asset temporal sin browser_download_url público.")
                public_urls.append(direct_url)
        if uploaded_ids:
            time.sleep(2)
        yield public_urls
    finally:
        for aid in uploaded_ids:
            try:
                requests.delete(
                    f"https://api.github.com/repos/{repo}/releases/assets/{aid}",
                    headers=gh_headers,
                    timeout=20,
                )
            except Exception:
                pass


@contextlib.contextmanager
def stage_public_github_asset(file_path: Path, config: Config) -> Iterator[str]:
    """Upload a single file as a temporary GitHub Release asset to obtain a public HTTPS URL, then delete it."""
    with stage_public_github_assets([file_path], config) as urls:
        yield urls[0]


def _ig_post_retry(url: str, data: dict[str, str], timeout: int = 60, attempts: int = 3) -> requests.Response:
    """POST to Meta Graph API with automatic retry on transient HTTP 5xx / Meta code 1-2 blips."""
    last_resp: requests.Response | None = None
    for i in range(attempts):
        resp = requests.post(url, data=data, timeout=timeout)
        last_resp = resp
        if resp.ok:
            return resp
        retryable = resp.status_code in {500, 502, 503, 504} or '"code":1' in resp.text or '"code":2' in resp.text
        if not retryable or i == attempts - 1:
            return resp
        wait_s = 5 * (i + 1)
        print(f"   ⚠️ Meta IG error temporal ({resp.status_code}); reintentando en {wait_s}s ({i + 1}/{attempts})...")
        time.sleep(wait_s)
    assert last_resp is not None
    return last_resp


def _create_and_publish_ig_container(
    ig_id: str,
    access_token: str,
    params: dict[str, str],
    max_polls: int = 24,
    declare_ai: bool = True,
) -> str:
    """Execute the 3-step Meta Instagram Graph API container lifecycle: create -> poll FINISHED -> media_publish."""
    create_data = dict(params)
    create_data["access_token"] = access_token
    if declare_ai:
        create_data["is_ai_generated"] = "true"
    c_resp = _ig_post_retry(f"{IG_GRAPH_BASE}/{ig_id}/media", data=create_data, timeout=60)
    if not c_resp.ok and declare_ai and c_resp.status_code == 400 and "is_ai_generated" in (c_resp.text or ""):
        create_data.pop("is_ai_generated", None)
        c_resp = _ig_post_retry(f"{IG_GRAPH_BASE}/{ig_id}/media", data=create_data, timeout=60)
    if not c_resp.ok:
        raise RuntimeError(f"Instagram container error ({c_resp.status_code}): {c_resp.text[:280]}")
    container_id = str(c_resp.json().get("id") or "").strip()
    if not container_id:
        raise RuntimeError(f"Instagram no devolvió container id: {c_resp.text[:200]}")

    status_code = "IN_PROGRESS"
    for _ in range(max_polls):
        time.sleep(5)
        st_resp = requests.get(
            f"{IG_GRAPH_BASE}/{container_id}",
            params={"fields": "status_code,status", "access_token": access_token},
            timeout=30,
        )
        if not st_resp.ok:
            continue
        st_json = st_resp.json()
        status_code = str(st_json.get("status_code") or "FINISHED").upper()
        if status_code == "FINISHED":
            break
        if status_code in {"ERROR", "EXPIRED"}:
            raise RuntimeError(f"Instagram rechazó el medio ({status_code}): {st_json.get('status', '')}")

    pub_resp = _ig_post_retry(
        f"{IG_GRAPH_BASE}/{ig_id}/media_publish",
        data={"creation_id": container_id, "access_token": access_token},
        timeout=60,
    )
    if not pub_resp.ok:
        raise RuntimeError(f"Instagram publish error ({pub_resp.status_code}): {pub_resp.text[:280]}")
    media_id = str(pub_resp.json().get("id") or container_id)

    # Fetch permalink if available
    try:
        pm = requests.get(
            f"{IG_GRAPH_BASE}/{media_id}",
            params={"fields": "permalink", "access_token": access_token},
            timeout=20,
        )
        if pm.ok and pm.json().get("permalink"):
            return str(pm.json()["permalink"])
    except Exception:
        pass
    return f"Instagram OK (media_id={media_id})"


def publish_instagram_reel(video_path: Path, metadata: dict[str, Any], config: Config) -> str:
    """Publish 9:16 documentary video as an Instagram Reel."""
    ig_id, token = _resolve_ig_credentials(config)
    title, desc, tags = get_platform_meta(metadata, "instagram")
    caption = f"{title}\n\n{desc}\n\n{' '.join(tags)}".strip()[:2150]

    with stage_public_github_asset(video_path, config) as public_video_url:
        return _create_and_publish_ig_container(
            ig_id,
            token,
            {
                "media_type": "REELS",
                "video_url": public_video_url,
                "caption": caption,
                "share_to_feed": "true",
            },
            max_polls=30,
            declare_ai=bool(config.declare_ai_content),
        )


def publish_instagram_post(video_path: Path, metadata: dict[str, Any], config: Config) -> str:
    """Publish a 4:5 editorial cover card + rich Story-Excerpt caption to the Instagram Feed."""
    ig_id, token = _resolve_ig_credentials(config)
    post_img = video_path.with_name("post_card.jpg")
    if not post_img.exists():
        post_img = video_path.with_name("thumbnail.jpg")
    if not post_img.exists():
        raise FileNotFoundError("No se encontró post_card.jpg ni thumbnail.jpg para el Post de Instagram.")

    caption = get_social_post_caption(metadata, mode=config.post_text_mode, platform="instagram")
    with stage_public_github_asset(post_img, config) as public_img_url:
        return _create_and_publish_ig_container(
            ig_id,
            token,
            {
                "image_url": public_img_url,
                "caption": caption,
            },
            max_polls=12,
            declare_ai=bool(config.declare_ai_content),
        )


def publish_instagram_story(video_path: Path, metadata: dict[str, Any], config: Config) -> str:
    """Publish a 9:16 24h teaser Story card to Instagram Stories."""
    ig_id, token = _resolve_ig_credentials(config)
    story_img = video_path.with_name("story.jpg")
    if not story_img.exists():
        story_img = video_path.with_name("thumbnail.jpg")
    if not story_img.exists():
        raise FileNotFoundError("No se encontró story.jpg ni thumbnail.jpg para la Historia de Instagram.")

    with stage_public_github_asset(story_img, config) as public_img_url:
        return _create_and_publish_ig_container(
            ig_id,
            token,
            {
                "media_type": "STORIES",
                "image_url": public_img_url,
            },
            max_polls=12,
            declare_ai=bool(config.declare_ai_content),
        )
