"""YouTube Data API v3 publisher (Shorts-compatible)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from ..config import Config


def publish_youtube(
    video_path: Path, metadata: dict[str, Any], config: Config
) -> str:
    """Upload a vertical video to YouTube using OAuth2 refresh token."""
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

    title = str(metadata.get("titulo", "Historia Paranormal")).strip()
    if "#shorts" not in title.lower():
        title = f"{title[:88]} #Shorts"

    hashtags = " ".join(metadata.get("hashtags", ["#Shorts"]))
    description = f"{metadata.get('descripcion', '')}\n\n{hashtags}".strip()
    tags = [t.lstrip("#") for t in metadata.get("hashtags", ["Shorts"])][:15]

    body = {
        "snippet": {
            "title": title[:100],
            "description": description[:5000],
            "tags": tags,
            "categoryId": "24",  # Entertainment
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
    return f"https://youtube.com/shorts/{video_id}"
