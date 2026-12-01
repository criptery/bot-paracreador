"""CLI entrypoint for Phase 1: generate video, thumbnail, outro, and Telegram approval."""

from __future__ import annotations

import argparse
import asyncio
import json
import shutil
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from .branding import generate_outro_clip, generate_thumbnail
from .config import Config, load_config
from .editor_ffmpeg import (
    assemble_final_video,
    extract_frame_for_thumbnail,
    render_scene_clip,
)
from .script_gen import create_script
from .telegram_client import send_approval_video, send_message
from .tts_subs import (
    WordTiming,
    build_ass_subtitles,
    group_words_into_cues,
    synthesize_scene_audio,
)
from .visuals import generate_scene_visual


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

    fmt_label = "Largo 16:9" if config.is_long else "Corto 9:16"
    tone_label = "🔮 Místico" if config.narrative_tone == "mistico" else "🔬 Técnico"
    send_message(
        f"⏳ Generando video ({fmt_label} · {tone_label} · estilo <b>{config.visual_style}</b>) sobre:\n<b>{topic}</b>",
        config,
    )

    script_data = create_script(topic, config)
    metadata_path = config.output_dir / "metadata.json"
    metadata_path.write_text(
        json.dumps(script_data, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(f"✅ Guion listo: {script_data['titulo']} ({len(script_data['escenas'])} escenas)")

    scene_clips: list[Path] = []
    all_word_timings: list[WordTiming] = []
    used_photo_urls: set[str] = set()
    url_lock = threading.Lock()
    attributions: list[str] = []
    thumb_source_image: Path | None = None
    cumulative_offset = 0.0

    # Pre-generate visuals in parallel (4 workers) so long videos don't stall on API latency
    visual_tasks: list[tuple[int, int, str, str, Path]] = []
    for idx, scene in enumerate(script_data["escenas"]):
        visual_tasks.append(
            (idx, 0, scene["prompt_imagen"], scene.get("search_query", ""), config.temp_dir / f"vis_{idx:02d}_a.jpg")
        )
        # Use 2 visuals per scene on Shorts; 1 visual per scene on Long (18 scenes) to stay fast & within free quotas
        if not config.is_long and scene.get("prompt_imagen_2"):
            visual_tasks.append(
                (
                    idx,
                    1,
                    scene["prompt_imagen_2"],
                    scene.get("search_query_2", scene.get("search_query", "")),
                    config.temp_dir / f"vis_{idx:02d}_b.jpg",
                )
            )

    print(f"\n🎨 Generando {len(visual_tasks)} visuales en paralelo (máx 4 hilos)...")
    scene_visual_map: dict[tuple[int, int], Path] = {}

    def _build_visual(item: tuple[int, int, str, str, Path]) -> tuple[tuple[int, int], Path]:
        s_idx, sub_idx, p_img, s_query, out_p = item
        local_attrs: list[str] = []
        # Snapshot seen URLs safely; register chosen URL under lock
        with url_lock:
            seen_snapshot = set(used_photo_urls)
        res_path = generate_scene_visual(
            p_img,
            out_p,
            config,
            search_query=s_query,
            topic=topic,
            scene_index=s_idx * 2 + sub_idx,
            used_urls=seen_snapshot,
            attributions=local_attrs,
        )
        with url_lock:
            used_photo_urls.update(seen_snapshot)
            attributions.extend(local_attrs)
        return (s_idx, sub_idx), res_path

    with ThreadPoolExecutor(max_workers=4) as pool:
        for key, res_path in pool.map(_build_visual, visual_tasks):
            scene_visual_map[key] = res_path

    for idx, scene in enumerate(script_data["escenas"]):
        print(f"\n🎬 Procesando audio y video escena {idx + 1}/{len(script_data['escenas'])}...")
        audio_path = config.temp_dir / f"audio_{idx:02d}.mp3"
        clip_path = config.temp_dir / f"scene_{idx:02d}.mkv"

        audio_dur, word_timings = await synthesize_scene_audio(
            scene["narracion"], audio_path, config
        )

        visual_1 = scene_visual_map[(idx, 0)]
        scene_visuals = [visual_1]
        if (idx, 1) in scene_visual_map:
            scene_visuals.append(scene_visual_map[(idx, 1)])

        if thumb_source_image is None:
            if visual_1.suffix.lower() in {".mp4", ".mov", ".webm"}:
                thumb_source_image = extract_frame_for_thumbnail(
                    visual_1, config.temp_dir / "thumb_frame.jpg"
                )
            else:
                thumb_source_image = visual_1

        print(f"   🎥 Renderizando escena {idx + 1}/{len(script_data['escenas'])} ({len(scene_visuals)} visuales)...")
        _, clip_dur = render_scene_clip(
            scene_visuals, audio_path, audio_dur, clip_path, idx, config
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

    print("\n✨ Generando animación final (Outro + CTA)...")
    outro_clip, outro_dur = generate_outro_clip(config.temp_dir / "outro.mkv", config, duration=5.0)
    scene_clips.append(outro_clip)
    cumulative_offset += outro_dur

    if thumb_source_image is not None:
        print("🖼️ Generando miniatura de portada...")
        generate_thumbnail(
            thumb_source_image,
            script_data["titulo"],
            config.output_dir / "thumbnail.jpg",
            config,
        )

    max_chars = 36 if config.is_long else 18
    cues = group_words_into_cues(
        all_word_timings, words_per_cue=4, max_chars_per_line=max_chars
    )
    ass_path = build_ass_subtitles(
        cues, config.temp_dir / "subtitles.ass", config.width, config.height
    )

    out_video = config.output_dir / "video.mp4"
    final_video, preview_video, final_dur = assemble_final_video(
        scene_clips,
        ass_path,
        out_video,
        config,
        total_duration=cumulative_offset,
        dossier_title=script_data["titulo"],
    )

    script_data["duration_seconds"] = round(final_dur, 2)
    if attributions:
        script_data["attributions"] = attributions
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
    parser = argparse.ArgumentParser(description="Genera documental (Shorts/Largo 16:9) técnico o místico.")
    parser.add_argument("topic", nargs="*", help="Tema del video")
    parser.add_argument("--skip-approval", action="store_true")
    parser.add_argument("--send-approval-only", action="store_true")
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
