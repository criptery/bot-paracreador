"""CLI entrypoint for Phase 1: generate retro pixel-art Short and request Telegram approval."""

from __future__ import annotations

import argparse
import asyncio
import json
import shutil
import time
from pathlib import Path

from .config import Config, load_config
from .editor_ffmpeg import assemble_final_video, render_scene_clip
from .script_gen import create_script
from .telegram_client import send_approval_video, send_message
from .tts_subs import (
    WordTiming,
    build_ass_subtitles,
    get_audio_duration,
    group_words_into_cues,
    synthesize_scene_audio,
)
from .visuals import generate_scene_image


def _reset_dir(path: Path) -> None:
    if path.exists():
        shutil.rmtree(path, ignore_errors=True)
        if path.exists():
            time.sleep(0.5)
            shutil.rmtree(path, ignore_errors=True)
    path.mkdir(parents=True, exist_ok=True)


async def run_generation(
    topic: str, config: Config, send_approval: bool = True
) -> tuple[Path, Path, dict]:
    """Run full generation pipeline and optionally send preview to Telegram."""
    _reset_dir(config.temp_dir)
    config.output_dir.mkdir(parents=True, exist_ok=True)

    send_message(f"⏳ Generando video pixel art sobre:\n<b>{topic}</b>", config)

    script_data = create_script(topic, config)
    metadata_path = config.output_dir / "metadata.json"
    metadata_path.write_text(
        json.dumps(script_data, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(f"✅ Guion listo: {script_data['titulo']} ({len(script_data['escenas'])} escenas)")

    scene_clips: list[Path] = []
    all_word_timings: list[WordTiming] = []
    used_photo_urls: set[str] = set()
    cumulative_offset = 0.0

    for idx, scene in enumerate(script_data["escenas"]):
        print(f"\n🎬 Procesando escena {idx + 1}/{len(script_data['escenas'])}...")
        audio_path = config.temp_dir / f"audio_{idx:02d}.mp3"
        image_path = config.temp_dir / f"img_{idx:02d}.jpg"
        clip_path = config.temp_dir / f"scene_{idx:02d}.mkv"

        audio_dur, word_timings = await synthesize_scene_audio(
            scene["narracion"], audio_path, config
        )
        generate_scene_image(
            scene["prompt_imagen"],
            image_path,
            config,
            search_query=scene.get("search_query", ""),
            scene_index=idx,
            used_urls=used_photo_urls,
        )
        print(f"   🎥 Animando clip de escena {idx + 1}/{len(script_data['escenas'])}...")
        _, clip_dur = render_scene_clip(
            image_path, audio_path, audio_dur, clip_path, idx, config
        )
        print(f"   ✅ Escena {idx + 1} lista ({clip_dur:.1f}s)")

        for wt in word_timings:
            all_word_timings.append(
                WordTiming(
                    text=wt.text,
                    start=wt.start + cumulative_offset,
                    end=wt.end + cumulative_offset,
                )
            )
        cumulative_offset += clip_dur
        scene_clips.append(clip_path)

    cues = group_words_into_cues(all_word_timings, words_per_cue=4)
    ass_path = build_ass_subtitles(
        cues, config.temp_dir / "subtitles.ass", config.width, config.height
    )

    out_video = config.output_dir / "video.mp4"
    final_video, preview_video, final_dur = assemble_final_video(
        scene_clips, ass_path, out_video, config, total_duration=cumulative_offset
    )

    script_data["duration_seconds"] = round(final_dur, 2)
    metadata_path.write_text(
        json.dumps(script_data, ensure_ascii=False, indent=2), encoding="utf-8"
    )

    if send_approval:
        send_approval_video(preview_video, script_data, final_dur, config)
    print(f"\n✅ Video generado: {final_video} ({final_dur:.1f}s)")
    return final_video, metadata_path, script_data


def send_existing_approval(config: Config) -> None:
    """Send Telegram approval message for already-generated files in output/."""
    metadata_path = config.output_dir / "metadata.json"
    preview_path = config.output_dir / "preview.mp4"
    if not preview_path.exists():
        preview_path = config.output_dir / "video.mp4"
    metadata = json.loads(metadata_path.read_text(encoding="utf-8"))
    duration = float(metadata.get("duration_seconds", 0.0))
    send_approval_video(preview_path, metadata, duration, config)


def main() -> None:
    parser = argparse.ArgumentParser(description="Genera video retro pixel art para Shorts/Reels/TikTok.")
    parser.add_argument("topic", nargs="*", help="Tema del video")
    parser.add_argument(
        "--skip-approval",
        action="store_true",
        help="Genera el video sin enviar aún los botones de aprobación (útil antes de subir artifact).",
    )
    parser.add_argument(
        "--send-approval-only",
        action="store_true",
        help="Envía a Telegram la vista previa y botones de un output/ ya generado.",
    )
    args = parser.parse_args()

    config = load_config()
    if args.send_approval_only:
        send_existing_approval(config)
        return

    topic = " ".join(args.topic).strip() or "El caso poltergeist de Enfield en Londres"
    try:
        asyncio.run(run_generation(topic, config, send_approval=not args.skip_approval))
    except Exception as exc:
        try:
            send_message(f"❌ Error generando video sobre <b>{topic}</b>:\n<code>{exc}</code>", config)
        except Exception:
            pass
        raise


if __name__ == "__main__":
    main()
