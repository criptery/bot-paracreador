"""Phase 2 publisher entrypoint for bot-paranormalV2."""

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
from .video_catalog import record_published_video

PUBLISHERS: dict[str, Callable[[Path, dict, Config], str]] = {
    "youtube": publish_youtube,
    "facebook": publish_facebook,
    "tiktok": publish_tiktok,
}


def resolve_platforms(raw: str) -> list[str]:
    cleaned = raw.strip().lower()
    if cleaned in {"all", "todas"}:
        return ["youtube", "facebook", "tiktok"]
    return [p.strip() for p in cleaned.split(",") if p.strip() in PUBLISHERS]


def run_publish(
    platforms_arg: str,
    config: Config,
    output_dir: Path | None = None,
    run_id: str = "",
) -> dict[str, str]:
    out = output_dir or config.output_dir
    video_path = out / "video.mp4"
    meta_path = out / "metadata.json"
    if not video_path.exists() or not meta_path.exists():
        raise FileNotFoundError(f"No se encontró {video_path} o {meta_path}.")

    metadata = json.loads(meta_path.read_text(encoding="utf-8"))
    platforms = resolve_platforms(platforms_arg)
    results: dict[str, str] = {}
    lines = [f"🚀 <b>Publicación V2</b>\n<b>Título:</b> {html.escape(str(metadata.get('titulo', '')))}\n"]

    for plat in platforms:
        try:
            outcome = PUBLISHERS[plat](video_path, metadata, config)
            results[plat] = f"OK: {outcome}"
            lines.append(f"✅ <b>{plat.capitalize()}:</b> {html.escape(outcome)}")
        except Exception as exc:
            results[plat] = f"ERROR: {exc}"
            lines.append(f"❌ <b>{plat.capitalize()}:</b> <code>{html.escape(str(exc))}</code>")

    eff_run_id = (run_id or config.github_run_id or "").strip()
    if eff_run_id and eff_run_id != "local":
        try:
            record_published_video(config.state_dir, eff_run_id, results, metadata=metadata)
        except Exception:
            pass

    send_message("\n".join(lines), config)
    if results.get("tiktok", "").startswith("OK:") and config.tiktok_mode.lower() != "direct":
        tt_t, tt_d, tt_tags = get_platform_meta(metadata, "tiktok")
        caption = html.escape("\n\n".join(p for p in (tt_t, tt_d, " ".join(tt_tags)) if p)[:2200], quote=False)
        send_message(f"🎵 <b>Copy para TikTok:</b>\n<pre>{caption}</pre>", config)
    return results


def main() -> None:
    parser = argparse.ArgumentParser(description="Publica un video V2 aprobado.")
    parser.add_argument("--platforms", default="all")
    parser.add_argument("--output-dir", default="")
    parser.add_argument("--run-id", default="")
    args = parser.parse_args()
    cfg = load_config()
    out = Path(args.output_dir) if args.output_dir else None
    run_publish(args.platforms, cfg, output_dir=out, run_id=args.run_id)


if __name__ == "__main__":
    main()
