"""YouTube Data API v3 publisher (Shorts + Long 16:9 + Thumbnail)."""

from __future__ import annotations

import time
from pathlib import Path
from typing import Any

from ..config import Config
from . import get_platform_meta


def publish_youtube(
    video_path: Path, metadata: dict[str, Any], config: Config
) -> str:
    """Upload video (and optional custom thumbnail) to YouTube via OAuth2."""
    from google.auth.transport.requests import Request
    from google.oauth2.credentials import Credentials
    from googleapiclient.discovery import build
    from googleapiclient.http import MediaFileUpload

    if not (
        config.youtube_client_id
        and config.youtube_client_secret
        and config.youtube_refresh_token
    ):
        raise RuntimeError(
            "Faltan credenciales YOUTUBE_CLIENT_ID / YOUTUBE_CLIENT_SECRET / YOUTUBE_REFRESH_TOKEN."
        )

    creds = Credentials(
        token=None,
        refresh_token=config.youtube_refresh_token,
        token_uri="https://oauth2.googleapis.com/token",
        client_id=config.youtube_client_id,
        client_secret=config.youtube_client_secret,
        scopes=["https://www.googleapis.com/auth/youtube.upload"],
    )
    creds.refresh(Request())
    youtube = build("youtube", "v3", credentials=creds)

    is_long = metadata.get("video_format") == "long" or float(metadata.get("duration_seconds", 0)) > 180
    title, desc, tags_list = get_platform_meta(metadata, "youtube")
    if not is_long and "#shorts" not in title.lower():
        title = f"{title[:88]} #Shorts"

    hashtags_str = " ".join(tags_list)
    description = f"{desc}\n\n{hashtags_str}".strip()
    tags = [t.lstrip("#") for t in tags_list][:15]

    body = {
        "snippet": {
            "title": title[:100],
            "description": description[:5000],
            "tags": tags,
            "categoryId": "27" if is_long else "24",
            "defaultLanguage": "es",
        },
        "status": {
            "privacyStatus": config.youtube_privacy,
            "selfDeclaredMadeForKids": False,
        },
    }

    media = MediaFileUpload(
        str(video_path), chunksize=4 * 1024 * 1024, resumable=True, mimetype="video/mp4"
    )
    request = youtube.videos().insert(part="snippet,status", body=body, media_body=media)

    response = None
    while response is None:
        _, response = request.next_chunk()

    video_id = response["id"]
    video_url = (
        f"https://www.youtube.com/watch?v={video_id}"
        if is_long
        else f"https://youtube.com/shorts/{video_id}"
    )

    # Attempt custom thumbnail upload (requires phone-verified YouTube channel at youtube.com/verify)
    thumb_path = video_path.with_name("thumbnail.jpg")
    thumb_note = ""
    if thumb_path.exists():
        time.sleep(2)
        try:
            youtube.thumbnails().set(
                videoId=video_id,
                media_body=MediaFileUpload(str(thumb_path), mimetype="image/jpeg"),
            ).execute()
            thumb_note = " (miniatura aplicada)"
        except Exception as exc:
            print(f"⚠️ No se pudo subir miniatura a YouTube: {exc}")
            thumb_note = f" (⚠️ miniatura no aplicada: {str(exc)[:140]})"

    return f"{video_url}{thumb_note}"
