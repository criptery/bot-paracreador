"""Lightweight persistent JSON catalog (state/video_catalog.json) tracking generated & published V2 videos."""

from __future__ import annotations

import argparse
import datetime
import io
import json
import os
import zipfile
from pathlib import Path
from typing import Any

import requests

CATALOG_FILENAME = "video_catalog.json"
ALL_PLATFORMS = ("youtube", "facebook", "tiktok")
TRACKED_PLATFORMS = (
    "youtube", "facebook", "tiktok", "instagram",
    "post_instagram", "post_facebook", "post_tiktok",
    "story_instagram", "story_facebook", "story_tiktok",
)


def catalog_file_path(state_dir: Path) -> Path:
    return state_dir / CATALOG_FILENAME


def load_video_catalog(state_dir: Path) -> list[dict[str, Any]]:
    path = catalog_file_path(state_dir)
    if not path.exists():
        return []
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(raw, dict) and isinstance(raw.get("videos"), list):
            return [v for v in raw["videos"] if isinstance(v, dict)]
        if isinstance(raw, list):
            return [v for v in raw if isinstance(v, dict)]
    except Exception:
        pass
    return []


def _save_video_catalog(state_dir: Path, videos: list[dict[str, Any]], max_items: int = 300) -> Path:
    path = catalog_file_path(state_dir)
    path.parent.mkdir(parents=True, exist_ok=True)
    trimmed = videos[-max_items:]
    payload = {
        "updated_at": datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds"),
        "total": len(trimmed),
        "videos": trimmed,
    }
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    return path


def _compute_status(published: dict[str, str]) -> str:
    done = sum(1 for p in ALL_PLATFORMS if str(published.get(p) or "").strip())
    if done >= len(ALL_PLATFORMS):
        return "published"
    if done > 0:
        return "partial"
    return "pending"


def record_generated_video(
    state_dir: Path,
    metadata: dict[str, Any],
    run_id: str,
    retention_days: int = 90,
) -> Path:
    """Register a newly generated video in state/video_catalog.json."""
    rid = str(run_id or "").strip() or "local"
    now = datetime.datetime.now(datetime.timezone.utc)
    expires = now + datetime.timedelta(days=max(1, int(retention_days)))

    videos = load_video_catalog(state_dir)
    existing_idx = next((i for i, v in enumerate(videos) if str(v.get("run_id")) == rid), None)
    prev_pub = (
        dict(videos[existing_idx].get("published") or {})
        if existing_idx is not None and isinstance(videos[existing_idx].get("published"), dict)
        else {}
    )
    published = {p: str(prev_pub.get(p) or "") for p in ALL_PLATFORMS}

    entry: dict[str, Any] = {
        "run_id": rid,
        "titulo": str(metadata.get("titulo") or metadata.get("topic") or "Sin título").strip()[:110],
        "topic": str(metadata.get("topic") or "").strip()[:140],
        "video_format": str(metadata.get("video_format") or "short"),
        "visual_style": str(metadata.get("visual_style") or "cinematic"),
        "narrative_tone": str(metadata.get("narrative_tone") or "tecnico"),
        "archetype_label": str(metadata.get("archetype_label") or ""),
        "duration_seconds": float(metadata.get("duration_seconds") or 0.0),
        "google_ai_backend": str(metadata.get("google_ai_backend") or "aistudio"),
        "created_at": now.isoformat(timespec="seconds"),
        "expires_at": expires.isoformat(timespec="seconds"),
        "published": published,
        "status": _compute_status(published),
    }

    if existing_idx is not None:
        videos[existing_idx] = entry
    else:
        videos.append(entry)
    return _save_video_catalog(state_dir, videos)


def record_published_video(
    state_dir: Path,
    run_id: str,
    results: dict[str, str],
    metadata: dict[str, Any] | None = None,
) -> Path:
    """Update publish status per platform for a given run_id in state/video_catalog.json."""
    rid = str(run_id or "").strip()
    if not rid:
        return catalog_file_path(state_dir)

    videos = load_video_catalog(state_dir)
    idx = next((i for i, v in enumerate(videos) if str(v.get("run_id")) == rid), None)
    if idx is None:
        # Backfill entry if it was generated before the catalog existed
        record_generated_video(state_dir, metadata or {}, rid)
        videos = load_video_catalog(state_dir)
        idx = next((i for i, v in enumerate(videos) if str(v.get("run_id")) == rid), None)
        if idx is None:
            return catalog_file_path(state_dir)

    pub = dict(videos[idx].get("published") or {})
    for plat in TRACKED_PLATFORMS:
        pub.setdefault(plat, "")
    for plat, outcome in (results or {}).items():
        if plat in TRACKED_PLATFORMS and str(outcome).startswith("OK:"):
            pub[plat] = str(outcome)[3:].strip()

    videos[idx]["published"] = pub
    videos[idx]["status"] = _compute_status(pub)
    videos[idx]["last_published_at"] = datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds")
    return _save_video_catalog(state_dir, videos)


def mark_video_discarded(state_dir: Path, run_id: str) -> Path:
    """Permanently mark a video as discarded so it never appears in /pendientes or /social."""
    rid = str(run_id or "").strip()
    videos = load_video_catalog(state_dir)
    idx = next((i for i, v in enumerate(videos) if str(v.get("run_id") or "") == rid), None)
    if idx is not None:
        videos[idx]["discarded"] = True
        videos[idx]["status"] = "discarded"
    else:
        videos.append(
            {
                "run_id": rid,
                "titulo": f"Video {rid}",
                "status": "discarded",
                "discarded": True,
                "published": {},
            }
        )
    return _save_video_catalog(state_dir, videos)


def list_pending_videos(state_dir: Path, now_utc: datetime.datetime | None = None) -> list[dict[str, Any]]:
    """Return non-expired, non-discarded videos still missing at least one platform, newest first."""
    now = now_utc or datetime.datetime.now(datetime.timezone.utc)
    out: list[dict[str, Any]] = []
    for item in reversed(load_video_catalog(state_dir)):
        if item.get("discarded") or item.get("status") in {"published", "discarded"}:
            continue
        exp_raw = str(item.get("expires_at") or "").strip()
        if exp_raw:
            try:
                exp_dt = datetime.datetime.fromisoformat(exp_raw.replace("Z", "+00:00"))
                if exp_dt < now:
                    continue
            except Exception:
                pass
        out.append(item)
    return out


def sync_existing_github_artifacts(
    state_dir: Path,
    repo: str,
    github_token: str,
) -> tuple[int, int]:
    """Import active (non-expired) video-bundle-* GitHub Actions artifacts into state/video_catalog.json.

    Idempotent: existing run_ids keep their publish status untouched. Returns (imported_count, skipped_count).
    """
    if not (repo and github_token):
        raise RuntimeError("Faltan GITHUB_REPOSITORY o GITHUB_TOKEN para importar artifacts.")

    headers = {
        "Authorization": f"Bearer {github_token}",
        "Accept": "application/vnd.github+json",
        "User-Agent": "bot-paranormalV2-catalog-sync",
    }
    url = f"https://api.github.com/repos/{repo}/actions/artifacts?per_page=100"
    resp = requests.get(url, headers=headers, timeout=45)
    resp.raise_for_status()
    artifacts = resp.json().get("artifacts") or []

    videos = load_video_catalog(state_dir)
    existing_ids = {str(v.get("run_id") or "").strip() for v in videos}
    imported = 0
    skipped = 0

    # Process oldest -> newest so chronological order in catalog stays clean
    for art in reversed(artifacts):
        name = str(art.get("name") or "")
        if not name.startswith("video-bundle-") or art.get("expired"):
            continue
        run_id = name.removeprefix("video-bundle-").strip()
        if not run_id or run_id in existing_ids:
            skipped += 1
            continue

        meta: dict[str, Any] = {}
        dl_url = str(art.get("archive_download_url") or "")
        if dl_url:
            try:
                z_resp = requests.get(dl_url, headers=headers, timeout=120)
                if z_resp.ok:
                    with zipfile.ZipFile(io.BytesIO(z_resp.content)) as zf:
                        meta_name = next((n for n in zf.namelist() if n.endswith("metadata.json")), None)
                        if meta_name:
                            meta = json.loads(zf.read(meta_name).decode("utf-8", errors="ignore"))
            except Exception as exc:
                print(f"   ⚠️ No se pudo leer metadata.json de {name}: {exc}")

        created_at = str(art.get("created_at") or datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds"))
        expires_at = str(art.get("expires_at") or "")
        published = {p: "" for p in ALL_PLATFORMS}
        videos.append(
            {
                "run_id": run_id,
                "titulo": str(meta.get("titulo") or meta.get("topic") or f"Video V2 #{run_id}").strip()[:110],
                "topic": str(meta.get("topic") or "").strip()[:140],
                "video_format": str(meta.get("video_format") or "short"),
                "visual_style": str(meta.get("visual_style") or "cinematic"),
                "narrative_tone": str(meta.get("narrative_tone") or "tecnico"),
                "archetype_label": str(meta.get("archetype_label") or ""),
                "duration_seconds": float(meta.get("duration_seconds") or 0.0),
                "google_ai_backend": str(meta.get("google_ai_backend") or "aistudio"),
                "created_at": created_at,
                "expires_at": expires_at,
                "published": published,
                "status": "pending",
            }
        )
        existing_ids.add(run_id)
        imported += 1

    if imported > 0 or not catalog_file_path(state_dir).exists():
        _save_video_catalog(state_dir, videos)
    print(f"📚 Catálogo sincronizado: {imported} video(s) importado(s), {skipped} ya registrados.")
    return imported, skipped


def main() -> None:
    parser = argparse.ArgumentParser(description="Gestiona el catálogo de videos V2 (state/video_catalog.json).")
    sub = parser.add_subparsers(dest="cmd", required=True)
    sub.add_parser("sync", help="Importa artifacts video-bundle-* activos desde GitHub Actions.")
    args = parser.parse_args()

    state_dir = Path(os.getenv("STATE_DIR", "state"))
    if args.cmd == "sync":
        repo = os.getenv("GITHUB_REPOSITORY", "").strip()
        token = os.getenv("GITHUB_TOKEN", "").strip()
        sync_existing_github_artifacts(state_dir, repo, token)


if __name__ == "__main__":
    main()
