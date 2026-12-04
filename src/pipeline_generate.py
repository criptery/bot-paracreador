"""CLI entrypoint for Phase 1: generate video, thumbnail, outro, and Telegram approval."""

from __future__ import annotations

import argparse
import asyncio
import json
import shutil
import time
from pathlib import Path

from .atlas_gfx import (
    _norm_ascii,
    build_atlas_map_background,
    build_location_context_map,
    compose_atlas_comparison_card,
    compose_atlas_scene_frame,
    detect_scene_location_for_map,
)
from .branding import (
    generate_cover_flash_clip,
    generate_outro_clip,
    generate_thumbnail,
)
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
    group_words_progressive,
    synthesize_scene_audio,
)
from .visuals import VisualRunState, generate_scene_visual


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
    voice_info = f"{config.voice_profile_label or config.tts_voice} ({config.tts_rate})"
    print(f"🎙️ Voz seleccionada: {voice_info} [{config.tts_voice}]")
    send_message(
        f"⏳ Generando video ({fmt_label} · {tone_label} · estilo <b>{config.visual_style}</b>)\n"
        f"🎙️ Voz: <i>{voice_info}</i>\n"
        f"<b>Tema:</b> {topic}",
        config,
    )

    script_data = create_script(topic, config)
    metadata_path = config.output_dir / "metadata.json"
    metadata_path.write_text(
        json.dumps(script_data, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(f"✅ Guion listo: {script_data['titulo']} ({len(script_data['escenas'])} escenas)")

    atlas_map_bg: Path | None = None
    if config.visual_style == "atlas":
        loc_query = str(script_data.get("ubicacion_lugar") or topic)
        loc_label = str(script_data.get("ubicacion_etiqueta") or loc_query)
        print(f"🗺️ Construyendo mapa cartográfico Atlas para: {loc_query}...")
        atlas_map_bg = build_atlas_map_background(
            loc_query, loc_label, config.temp_dir / "atlas_map_bg.jpg", config
        )

    scene_clips: list[Path] = []
    all_word_timings: list[WordTiming] = []
    visual_state = VisualRunState()
    thumb_source_image: Path | None = None
    cumulative_offset = 0.0
    total_scenes = len(script_data["escenas"])
    used_map_locations: set[str] = set()
    last_map_scene_idx = -99

    for idx, scene in enumerate(script_data["escenas"]):
        print(f"\n🎬 Procesando escena {idx + 1}/{total_scenes}...")
        audio_path = config.temp_dir / f"audio_{idx:02d}.mp3"
        clip_path = config.temp_dir / f"scene_{idx:02d}.mkv"

        audio_dur, word_timings = await synthesize_scene_audio(
            scene["narracion"], audio_path, config
        )

        is_atlas_summary = (
            config.visual_style == "atlas"
            and atlas_map_bg is not None
            and idx == max(1, total_scenes - 2)
            and isinstance(script_data.get("comparativa"), dict)
        )

        if is_atlas_summary:
            comp_frame = compose_atlas_comparison_card(
                atlas_map_bg,
                str(script_data.get("ubicacion_etiqueta") or "BALANCE DEL CASO"),
                script_data["comparativa"],
                config.temp_dir / f"atlas_{idx:02d}_summary.jpg",
                config,
            )
            visual_state.record_source("Atlas Comparativa")
            scene_visuals = [comp_frame]
            visual_1 = comp_frame
        else:
            # In non-atlas styles (retro16/real/pokemon), insert an Atlas context map when a location is mentioned
            ctx_map_path: Path | None = None
            if config.visual_style != "atlas" and (idx - last_map_scene_idx) >= 2:
                loc_hit = detect_scene_location_for_map(
                    scene,
                    idx,
                    script_data,
                    used_map_locations,
                    max_maps=3 if config.is_long else 2,
                )
                if loc_hit is not None:
                    place_q, place_lbl = loc_hit
                    print(f"   🗺️ Insertando mapa contextual Atlas para: {place_q}")
                    ctx_map_path = build_location_context_map(
                        place_q,
                        place_lbl,
                        config.temp_dir / f"map_ctx_{idx:02d}.jpg",
                        config,
                        epoca_o_dato=str(script_data.get("epoca_o_dato") or ""),
                    )
                    used_map_locations.add(_norm_ascii(place_q))
                    last_map_scene_idx = idx
                    visual_state.record_source("Mapa Atlas")

            if ctx_map_path is not None and idx > 0:
                visual_1 = ctx_map_path
            else:
                raw_v1 = generate_scene_visual(
                    scene["prompt_imagen"],
                    config.temp_dir / f"vis_{idx:02d}_a.jpg",
                    config,
                    search_query=scene.get("search_query", ""),
                    topic=topic,
                    scene_index=idx * 2,
                    allow_video=(config.visual_style != "atlas"),
                    run_state=visual_state,
                )
                if config.visual_style == "atlas" and atlas_map_bg is not None:
                    headline = (
                        str(script_data.get("ubicacion_etiqueta") or "")
                        if idx == 0
                        else str(scene.get("capitulo") or script_data.get("ubicacion_etiqueta") or "")
                    )
                    subtitle = (
                        str(script_data.get("pregunta_gancho") or script_data.get("titulo") or "")
                        if idx == 0
                        else str(script_data.get("epoca_o_dato") or script_data.get("ubicacion_etiqueta") or "")
                    )
                    caption_1 = str(scene.get("pie_foto") or script_data.get("ubicacion_lugar") or "")
                    visual_1 = compose_atlas_scene_frame(
                        atlas_map_bg,
                        raw_v1,
                        headline,
                        subtitle,
                        caption_1,
                        config.temp_dir / f"atlas_{idx:02d}_a.jpg",
                        config,
                    )
                else:
                    visual_1 = raw_v1
            scene_visuals = [visual_1]

            if not config.is_long and (scene.get("prompt_imagen_2") or (ctx_map_path is not None and idx == 0)):
                if ctx_map_path is not None and idx == 0:
                    visual_2 = ctx_map_path
                else:
                    raw_v2 = generate_scene_visual(
                        scene["prompt_imagen_2"],
                        config.temp_dir / f"vis_{idx:02d}_b.jpg",
                        config,
                        search_query=scene.get("search_query_2", scene.get("search_query", "")),
                        topic=topic,
                        scene_index=idx * 2 + 1,
                        allow_video=(config.visual_style != "atlas"),
                        run_state=visual_state,
                    )
                    if config.visual_style == "atlas" and atlas_map_bg is not None:
                        headline = str(scene.get("capitulo") or script_data.get("ubicacion_etiqueta") or "")
                        subtitle = str(script_data.get("epoca_o_dato") or script_data.get("pregunta_gancho") or "")
                        caption_2 = str(scene.get("pie_foto") or script_data.get("ubicacion_lugar") or "")
                        visual_2 = compose_atlas_scene_frame(
                            atlas_map_bg,
                            raw_v2,
                            headline,
                            subtitle,
                            caption_2,
                            config.temp_dir / f"atlas_{idx:02d}_b.jpg",
                            config,
                        )
                    else:
                        visual_2 = raw_v2
                scene_visuals.append(visual_2)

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

    outro_target_dur = 2.0 if not config.is_long else 5.0
    print(f"\n✨ Generando animación final ({outro_target_dur:.0f}s)...")
    outro_clip, outro_dur = generate_outro_clip(
        config.temp_dir / "outro.mkv", config, duration=outro_target_dur
    )
    scene_clips.append(outro_clip)
    cumulative_offset += outro_dur

    thumb_path = config.output_dir / "thumbnail.jpg"
    if thumb_source_image is not None:
        print("🖼️ Generando portada viral de alto impacto...")
        cover_title = str(script_data.get("pregunta_gancho") or script_data["titulo"])
        generate_thumbnail(thumb_source_image, cover_title, thumb_path, config)
        if not config.is_long and thumb_path.exists():
            cover_clip, cover_dur = generate_cover_flash_clip(
                thumb_path, config.temp_dir / "cover_00.mkv", config, duration=0.25
            )
            scene_clips.insert(0, cover_clip)
            all_word_timings = [
                WordTiming(wt.text, wt.start + cover_dur, wt.end + cover_dur)
                for wt in all_word_timings
            ]
            cumulative_offset += cover_dur

    max_chars = 34 if config.is_long else 16
    cues = group_words_progressive(
        all_word_timings,
        words_per_cue=4 if config.is_long else 3,
        max_chars_per_line=max_chars,
    )
    ass_path = build_ass_subtitles(
        cues,
        config.temp_dir / "subtitles.ass",
        config.width,
        config.height,
        visual_style=config.visual_style,
        already_styled=True,
    )

    out_video = config.output_dir / "video.mp4"
    final_video, preview_video, final_dur = assemble_final_video(
        scene_clips, ass_path, out_video, config, total_duration=cumulative_offset
    )

    script_data["duration_seconds"] = round(final_dur, 2)
    if visual_state.attributions:
        script_data["attributions"] = visual_state.attributions
    if visual_state.source_counts:
        script_data["visual_sources"] = visual_state.source_counts
    if visual_state.disabled_providers:
        script_data["disabled_providers"] = sorted(visual_state.disabled_providers)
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
