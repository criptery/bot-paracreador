"""CLI entrypoint for Phase 2: publish an approved video to selected platforms."""

from __future__ import annotations

import argparse
import html
import json
from pathlib import Path
from typing import Callable

from .config import Config, load_config
from .publishers import get_platform_meta
from .publishers.facebook import publish_facebook
from .publishers.tiktok import publish_tiktok
from .publishers.youtube import publish_youtube
from .telegram_client import send_message

PLATFORM_PUBLISHERS: dict[str, Callable[[Path, dict, Config], str]] = {
    "youtube": publish_youtube,
    "facebook": publish_facebook,
    "tiktok": publish_tiktok,
}


def resolve_platforms(raw: str) -> list[str]:
    """Expand 'all' or comma-separated platform names into an ordered list."""
    cleaned = raw.strip().lower()
    if cleaned in {"all", "todas"}:
        return ["youtube", "facebook", "tiktok"]
    selected = [p.strip() for p in cleaned.split(",") if p.strip() in PLATFORM_PUBLISHERS]
    return selected


def format_tiktok_copy_block(metadata: dict) -> str:
    """Build a 1-tap copyable Telegram message containing TikTok caption and hashtags."""
    tt_title, tt_desc, tt_tags = get_platform_meta(metadata, "tiktok")
    parts = [p for p in (tt_title, tt_desc, " ".join(tt_tags)) if p]
    raw_caption = "\n\n".join(parts)[:2200]
    escaped = html.escape(raw_caption, quote=False)
    return (
        "🎵 <b>Descripción y hashtags listos para TikTok</b> "
        "(toca el recuadro para copiar):\n"
        f"<pre>{escaped}</pre>"
    )


def run_publish(platforms_arg: str, config: Config) -> dict[str, str]:
    """Publish generated output/video.mp4 to all selected platforms."""
    video_path = config.output_dir / "video.mp4"
    metadata_path = config.output_dir / "metadata.json"

    if not video_path.exists() or not metadata_path.exists():
        raise FileNotFoundError(
            f"No se encontró {video_path} o {metadata_path}. Ejecuta primero la generación."
        )

    metadata = json.loads(metadata_path.read_text(encoding="utf-8"))
    platforms = resolve_platforms(platforms_arg)
    if not platforms:
        raise ValueError(f"Plataformas inválidas: '{platforms_arg}'")

    results: dict[str, str] = {}
    lines = [f"🚀 <b>Resultado de publicación</b>\n<b>Título:</b> {html.escape(str(metadata.get('titulo', '')))}\n"]

    for platform in platforms:
        fn = PLATFORM_PUBLISHERS[platform]
        try:
            outcome = fn(video_path, metadata, config)
            results[platform] = f"OK: {outcome}"
            lines.append(f"✅ <b>{platform.capitalize()}:</b> {html.escape(outcome)}")
        except Exception as exc:
            results[platform] = f"ERROR: {exc}"
            lines.append(f"❌ <b>{platform.capitalize()}:</b> <code>{html.escape(str(exc))}</code>")

    send_message("\n".join(lines), config)
    if results.get("tiktok", "").startswith("OK:") and config.tiktok_mode.lower() != "direct":
        send_message(format_tiktok_copy_block(metadata), config)
    return results


def main() -> None:
    parser = argparse.ArgumentParser(description="Publica el video aprobado en redes sociales.")
    parser.add_argument(
        "--platforms",
        default="all",
        help="Plataformas destino: all, youtube, facebook, tiktok o lista separada por comas",
    )
    args = parser.parse_args()

    config = load_config()
    run_publish(args.platforms, config)


if __name__ == "__main__":
    main()
