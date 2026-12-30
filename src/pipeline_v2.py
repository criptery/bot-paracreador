"""Main CLI for bot-paranormalV2: plan (Flow/Colab pack), build (hybrid assembly), budget."""

from __future__ import annotations

import argparse
import asyncio
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace as dc_replace
import json
import shutil
import time
from pathlib import Path
from typing import Any

from .atlas_gfx import (
    _norm_ascii,
    build_atlas_map_background,
    build_country_context_map,
    compose_atlas_comparison_card,
    compose_atlas_scene_frame,
    detect_scene_location_for_map,
)
from .schemas import validate_script_data
from .branding import (
    generate_cover_flash_clip,
    generate_feed_post_card,
    generate_outro_clip,
    generate_story_card,
    generate_thumbnail,
)
from .budget_guard import format_budget_report, record_video_usage
from .config import Config, load_config
from .vertex_ai import is_vertex_active
from .daily_ideas import record_topics_in_history
from .video_catalog import record_generated_video
from .editor_ffmpeg import (
    assemble_final_video,
    extract_frame_for_thumbnail,
    render_scene_clip,
)
from .remotion_bridge import render_with_remotion, should_use_remotion
from .script_gen import create_script_v2
from .studio_pack import export_studio_pack
from .telegram_client import send_approval_video, send_message
from .tts_engine import (
    WordTiming,
    build_ass_subtitles,
    group_words_progressive,
    synthesize_all_scenes_consistent,
)
from .visuals_v2 import (
    VisualRunState,
    _fetch_gemini_image,
    detect_biome,
    discover_google_genmedia_models,
    find_local_scene_media,
    resolve_scene_visuals,
)


def _reset_dir(path: Path) -> None:
    if path.exists():
        shutil.rmtree(path, ignore_errors=True)
        if path.exists():
            time.sleep(0.4)
            shutil.rmtree(path, ignore_errors=True)
    path.mkdir(parents=True, exist_ok=True)


def run_plan(topic: str, config: Config, dossier_path: Path | None = None) -> tuple[Path, Path, Path]:
    """Phase A: Generate verified script + export Google Flow / Veo 3.1 prompt pack (0 media credits spent)."""
    print(format_budget_report(config))
    print(f"\n🧠 Planificando documental V2 sobre: {topic}")
    script_data = create_script_v2(topic, config, dossier_path=dossier_path)
    biome = detect_biome(topic, script_data.get("entorno_visual", ""), script_data.get("tipo_bioma", ""))
    project_dir, storyboard_path, prompts_path = export_studio_pack(script_data, config)
    print(f"\n✅ Paquete V2 listo en: {project_dir}")
    print(f"   • Bioma bloqueado: {biome} ({script_data.get('entorno_visual', '')[:70]})")
    print(f"   • Prompts Veo 3.1 / Nano Banana: {prompts_path}")
    print(f"   • Storyboard JSON (Colab/Build): {storyboard_path}")
    print(f"   • Suelta tus clips de Google Flow / Colab en: {project_dir / 'media'}")
    return project_dir, storyboard_path, prompts_path


async def run_build(
    config: Config,
    project_dir: Path | None = None,
    topic: str = "",
    dossier_path: Path | None = None,
    send_approval: bool = True,
    colab_cu_used: float = 0.0,
) -> tuple[Path, Path, dict[str, Any]]:
    """Phase B: Assemble final video combining local Flow/Veo/Colab media + biome-locked fallbacks + Atlas maps."""
    if project_dir is not None and (project_dir / "storyboard.json").exists():
        script_data = json.loads((project_dir / "storyboard.json").read_text(encoding="utf-8"))
        media_dir = project_dir / "media"
        out_dir = project_dir / "output"
        temp_dir = project_dir / "temp"
        topic = str(script_data.get("topic") or topic)
    else:
        if not topic:
            raise ValueError("Debes proporcionar --project <carpeta> o --topic '<tema>'.")
        script_data = create_script_v2(topic, config, dossier_path=dossier_path)
        project_dir, _, _ = export_studio_pack(script_data, config)
        media_dir = project_dir / "media"
        out_dir = config.output_dir
        temp_dir = config.temp_dir

    _reset_dir(temp_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    work_cfg = Config(
        temp_dir=temp_dir,
        output_dir=out_dir,
        projects_dir=config.projects_dir,
        state_dir=config.state_dir,
        assets_music_dir=config.assets_music_dir,
        production_mode=config.production_mode,
        render_engine=config.render_engine,
        video_format=str(script_data.get("video_format") or config.video_format),
        visual_style=str(script_data.get("visual_style") or config.visual_style),
        narrative_tone=str(script_data.get("narrative_tone") or config.narrative_tone),
        voice_style=config.voice_style,
        watermark_text=config.watermark_text,
        keep_veo_ambient_audio=config.keep_veo_ambient_audio,
        width=config.width,
        height=config.height,
        fps=config.fps,
        max_seconds=config.max_seconds,
        num_scenes=len(script_data.get("escenas", [])) or config.num_scenes,
        tts_provider=config.tts_provider,
        tts_voice=config.tts_voice,
        tts_rate=config.tts_rate,
        tts_pitch=config.tts_pitch,
        voice_profile_label=config.voice_profile_label,
        gemini_tts_model=config.gemini_tts_model,
        gemini_tts_voice=config.gemini_tts_voice,
        gemini_tts_speed=config.gemini_tts_speed,
        google_ai_backend=config.google_ai_backend,
        gcp_sa_json=config.gcp_sa_json,
        gcp_project_id=config.gcp_project_id,
        gcp_location=config.gcp_location,
        groq_api_key=config.groq_api_key,
        gemini_api_key=config.gemini_api_key,
        gemini_model=config.gemini_model,
        google_genmedia_mode=config.google_genmedia_mode,
        gemini_image_model=config.gemini_image_model,
        veo_api_model=config.veo_api_model,
        veo_api_max_clips=config.veo_api_max_clips,
        veo_api_duration_sec=config.veo_api_duration_sec,
        google_api_max_usd_per_video=config.google_api_max_usd_per_video,
        enable_image_search_grounding=config.enable_image_search_grounding,
        visual_mode=config.visual_mode,
        cf_account_id=config.cf_account_id,
        cf_api_token=config.cf_api_token,
        hf_token=config.hf_token,
        ai_horde_api_key=config.ai_horde_api_key,
        pexels_api_key=config.pexels_api_key,
        pixabay_api_key=config.pixabay_api_key,
        telegram_bot_token=config.telegram_bot_token,
        telegram_chat_id=config.telegram_chat_id,
        github_run_id=config.github_run_id,
    )

    explicit_biome = str(script_data.get("tipo_bioma") or "").strip()
    active_biome = detect_biome(topic, str(script_data.get("entorno_visual") or ""), explicit_biome)
    use_remotion = should_use_remotion(work_cfg)
    active_backend = "vertex" if is_vertex_active(work_cfg) else "aistudio"
    script_data["google_ai_backend"] = active_backend
    engine_tag = f"⚛️ Remotion ({work_cfg.visual_style} · {work_cfg.narrative_tone})" if use_remotion else "🎞️ FFmpeg"
    arch_lbl = str(script_data.get("archetype_label") or "").strip()
    print(
        f"🎙️ Voz activa: {work_cfg.voice_profile_label} · Backend IA: {active_backend} · Motor: {engine_tag}"
        + (f" · Enfoque: {arch_lbl}" if arch_lbl else "")
    )

    atlas_map_bg: Path | None = None
    if work_cfg.visual_style == "atlas" and not use_remotion:
        loc_q = str(script_data.get("ubicacion_lugar") or topic)
        loc_lbl = str(script_data.get("ubicacion_etiqueta") or loc_q)
        print(f"🗺️ Construyendo mapa Atlas para: {loc_q}...")
        atlas_map_bg = build_atlas_map_background(loc_q, loc_lbl, temp_dir / "atlas_map_bg.jpg", work_cfg)

    state = VisualRunState()
    scene_clips: list[Path] = []
    all_words: list[WordTiming] = []
    remotion_scene_assets: list[dict[str, Any]] = []
    thumb_source: Path | None = None
    offset = 0.0
    used_map_locations: set[str] = set()
    last_map_scene_idx = -99

    scenes = script_data["escenas"]
    total_scenes = len(scenes)
    audio_paths = [temp_dir / f"audio_{idx:02d}.mp3" for idx in range(total_scenes)]
    scene_texts = [str(sc["narracion"]) for sc in scenes]

    print(f"🔊 Sintetizando {total_scenes} escenas con voz única garantizada...")
    delivery_key = str(script_data.get("narration_delivery") or work_cfg.narrative_tone).strip() or work_cfg.narrative_tone
    tts_cfg = dc_replace(work_cfg, narrative_tone=delivery_key)
    audio_results, actual_tts_provider, actual_voice_label = await synthesize_all_scenes_consistent(
        scene_texts, audio_paths, tts_cfg
    )
    script_data["tts_provider"] = actual_tts_provider
    script_data["voice_profile_label"] = actual_voice_label
    print(f"✅ Voz bloqueada para todo el video: {actual_voice_label} ({actual_tts_provider})")

    # Pre-plan contextual country-border maps deterministically (preserves spacing before parallel visual resolution)
    planned_maps: dict[int, tuple[str, str]] = {}
    if work_cfg.visual_style != "atlas":
        max_ctx_maps = 3 if work_cfg.is_long else 2
        for idx, scene in enumerate(scenes):
            scene_num = int(scene.get("index", idx + 1))
            has_local_asset = bool(find_local_scene_media(media_dir, scene_num))
            if not has_local_asset and idx > 0 and (idx - last_map_scene_idx) >= 2:
                loc_hit = detect_scene_location_for_map(
                    scene, idx, script_data, used_map_locations, max_maps=max_ctx_maps
                )
                if loc_hit is not None:
                    place_q, place_lbl = loc_hit
                    planned_maps[idx] = (place_q, place_lbl)
                    used_map_locations.add(_norm_ascii(place_q))
                    last_map_scene_idx = idx

    def _prepare_scene_visual(idx: int) -> dict[str, Any]:
        scene = scenes[idx]
        scene_num = int(scene.get("index", idx + 1))
        is_atlas_summary = (
            work_cfg.visual_style == "atlas"
            and (atlas_map_bg is not None or use_remotion)
            and idx == max(1, total_scenes - 2)
            and isinstance(script_data.get("comparativa"), dict)
            and bool(script_data["comparativa"])
        )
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

        raw_media_first: Path | None = None
        visuals: list[Path] = []
        country_map_meta: dict[str, Any] | None = None

        if is_atlas_summary:
            state.record("Atlas Comparativa")
            if not use_remotion and atlas_map_bg is not None:
                comp_frame = compose_atlas_comparison_card(
                    atlas_map_bg,
                    str(script_data.get("ubicacion_etiqueta") or "BALANCE DEL CASO"),
                    script_data["comparativa"],
                    temp_dir / f"atlas_{idx:02d}_summary.jpg",
                    work_cfg,
                )
                visuals = [comp_frame]
        elif idx in planned_maps:
            place_q, place_lbl = planned_maps[idx]
            print(f"   🗺️ Escena {idx + 1:02d}: mapa animado de país para {place_q}")
            ctx_map_path, country_map_meta = build_country_context_map(
                place_q,
                place_lbl,
                temp_dir / f"map_ctx_{idx:02d}.jpg",
                work_cfg,
                epoca_o_dato=str(script_data.get("epoca_o_dato") or ""),
                draw_static_overlays=not use_remotion,
            )
            if ctx_map_path is not None:
                state.record("Mapa País Atlas")
                visuals = [ctx_map_path]
                raw_media_first = ctx_map_path
            else:
                print(
                    f"   ℹ️ Escena {idx + 1:02d}: no se pudo geolocalizar '{place_q}'; "
                    "usando visual cinematográfico."
                )
                country_map_meta = None
                raw_visuals = resolve_scene_visuals(
                    scene,
                    idx,
                    temp_dir,
                    work_cfg,
                    state,
                    media_dir=media_dir,
                    topic=topic,
                    explicit_biome=active_biome,
                    archive_entities=list(script_data.get("entidades_archivo") or []),
                    visual_bible=str(script_data.get("biblia_visual") or ""),
                    protagonist_visual=str(script_data.get("protagonista_visual") or ""),
                    primary_subject=str(script_data.get("sujeto_visual_principal") or ""),
                    cover_prompt=str(script_data.get("prompt_portada") or ""),
                    prefer_ai_hook=(str(script_data.get("narrative_archetype") or "") != "retrato"),
                )
                raw_media_first = raw_visuals[0] if raw_visuals else None
                visuals = raw_visuals
        else:
            raw_visuals = resolve_scene_visuals(
                scene,
                idx,
                temp_dir,
                work_cfg,
                state,
                media_dir=media_dir,
                topic=topic,
                explicit_biome=active_biome,
                archive_entities=list(script_data.get("entidades_archivo") or []),
                visual_bible=str(script_data.get("biblia_visual") or ""),
                protagonist_visual=str(script_data.get("protagonista_visual") or ""),
                primary_subject=str(script_data.get("sujeto_visual_principal") or ""),
                cover_prompt=str(script_data.get("prompt_portada") or ""),
                prefer_ai_hook=(str(script_data.get("narrative_archetype") or "") != "retrato"),
            )
            raw_media_first = raw_visuals[0] if raw_visuals else None
            if (
                work_cfg.visual_style == "atlas"
                and not use_remotion
                and atlas_map_bg is not None
                and raw_visuals
                and raw_visuals[0].suffix.lower() not in {".mp4", ".mov", ".webm"}
            ):
                visuals = [
                    compose_atlas_scene_frame(
                        atlas_map_bg,
                        raw_visuals[0],
                        headline,
                        subtitle,
                        "",
                        temp_dir / f"atlas_{idx:02d}.jpg",
                        work_cfg,
                    )
                ]
            else:
                visuals = raw_visuals

        return {
            "idx": idx,
            "headline": headline,
            "subtitle": subtitle,
            "is_atlas_summary": is_atlas_summary,
            "raw_media_first": raw_media_first,
            "visuals": visuals,
            "country_map_meta": country_map_meta,
        }

    # Resolve Scene 0 FIRST so Visual Bible reference frame & thumbnail anchor are locked before parallel workers!
    visual_results: dict[int, dict[str, Any]] = {}
    if total_scenes > 0:
        print(f"\n🎬 Escena 1/{total_scenes} (ancla visual y portada)...")
        visual_results[0] = _prepare_scene_visual(0)

    if total_scenes > 1:
        print(f"\n⚡ Generando escenas 2–{total_scenes} en paralelo (3 hilos seguros)...")
        with ThreadPoolExecutor(max_workers=min(3, total_scenes - 1)) as pool:
            futs = [pool.submit(_prepare_scene_visual, i) for i in range(1, total_scenes)]
            for fut in futs:
                res = fut.result()
                visual_results[int(res["idx"])] = res

    first_raw_media: Path | None = None
    for idx in range(total_scenes):
        vr = visual_results[idx]
        audio_path = audio_paths[idx]
        clip_path = temp_dir / f"scene_{idx:02d}.mkv"
        audio_dur, timings = audio_results[idx]
        raw_media_first = vr["raw_media_first"]
        visuals = vr["visuals"]
        if idx == 0:
            first_raw_media = raw_media_first

        if thumb_source is None and raw_media_first is not None:
            thumb_source = (
                extract_frame_for_thumbnail(raw_media_first, temp_dir / "thumb_frame.jpg")
                if raw_media_first.suffix.lower() in {".mp4", ".mov", ".webm"}
                else raw_media_first
            )

        if use_remotion:
            remotion_scene_assets.append(
                {
                    "index": idx + 1,
                    "headline": vr["headline"],
                    "subtitle": vr["subtitle"],
                    "audio_path": audio_path,
                    "duration": audio_dur,
                    "timings": timings,
                    "media_path": raw_media_first,
                    "secondary_media_path": visuals[1] if len(visuals) > 1 else None,
                    "raw_visuals": visuals,
                    "is_full_bleed_hook": idx == 0,
                    "is_comparison": vr["is_atlas_summary"],
                    "country_map": vr["country_map_meta"],
                }
            )
        else:
            _, clip_dur = render_scene_clip(visuals, audio_path, audio_dur, clip_path, idx, work_cfg)
            for wt in timings:
                all_words.append(WordTiming(wt.text, wt.start + offset, wt.end + offset))
            offset += clip_dur
            scene_clips.append(clip_path)

    raw_media_first = first_raw_media

    thumb_path = out_dir / "thumbnail.jpg"
    post_card_path = out_dir / "post_card.jpg"
    story_card_path = out_dir / "story.jpg"
    if thumb_source is not None:
        cover_title = str(script_data.get("pregunta_gancho") or script_data["titulo"])
        generate_thumbnail(thumb_source, cover_title, thumb_path, work_cfg)
        try:
            generate_feed_post_card(thumb_source, cover_title, post_card_path, work_cfg)
            social_meta = script_data.get("social_posts") if isinstance(script_data.get("social_posts"), dict) else {}
            s_hook = str(social_meta.get("story_hook") or cover_title)
            generate_story_card(thumb_source, s_hook, cover_title, story_card_path, work_cfg)
            # Export up to 5 evenly spaced 4:5 carousel slides (+ post_card.jpg = 6 photos total for TikTok Photo Mode)
            extra_imgs = [p for p in state.successful_images if p.exists() and p != thumb_source]
            if len(extra_imgs) > 5 and raw_media_first is not None and extra_imgs[0] == raw_media_first:
                extra_imgs = extra_imgs[1:]
            if extra_imgs:
                from PIL import Image as _PilImg, ImageOps as _PilOps

                num_extra = min(5, len(extra_imgs))
                if num_extra == 1:
                    picked_slides = [extra_imgs[0]]
                else:
                    picked_slides = [
                        extra_imgs[round(i * (len(extra_imgs) - 1) / (num_extra - 1))]
                        for i in range(num_extra)
                    ]
                for s_idx, s_src in enumerate(picked_slides, start=1):
                    with _PilImg.open(s_src) as sim:
                        _PilOps.fit(sim.convert("RGB"), (1080, 1350), method=_PilImg.Resampling.LANCZOS).save(
                            out_dir / f"carousel_{s_idx:02d}.jpg", quality=92
                        )
        except Exception as exc:
            print(f"   ℹ️ Tarjetas extra de Post/Story omitidas ({exc}).")

    actual_render_engine = "ffmpeg"
    final_video: Path | None = None
    preview_video: Path | None = None
    final_dur = 0.0

    if use_remotion:
        try:
            final_video, preview_video, final_dur = render_with_remotion(
                script_data,
                remotion_scene_assets,
                thumb_path if thumb_path.exists() else None,
                out_dir / "video.mp4",
                work_cfg,
            )
            actual_render_engine = "remotion"
        except Exception as exc:
            print(f"⚠️ Remotion no pudo completar el render ({exc}); usando respaldo automático FFmpeg...")
            if work_cfg.visual_style == "atlas" and atlas_map_bg is None:
                loc_q = str(script_data.get("ubicacion_lugar") or topic)
                loc_lbl = str(script_data.get("ubicacion_etiqueta") or loc_q)
                atlas_map_bg = build_atlas_map_background(loc_q, loc_lbl, temp_dir / "atlas_map_bg.jpg", work_cfg)
            for r_idx, item in enumerate(remotion_scene_assets):
                clip_path = temp_dir / f"scene_{r_idx:02d}.mkv"
                if work_cfg.visual_style == "atlas" and atlas_map_bg is not None:
                    if item["is_comparison"]:
                        v_list = [
                            compose_atlas_comparison_card(
                                atlas_map_bg,
                                str(script_data.get("ubicacion_etiqueta") or "BALANCE DEL CASO"),
                                script_data["comparativa"],
                                temp_dir / f"atlas_{r_idx:02d}_summary.jpg",
                                work_cfg,
                            )
                        ]
                    else:
                        mp: Path = item["media_path"]
                        if mp.suffix.lower() not in {".mp4", ".mov", ".webm"}:
                            v_list = [
                                compose_atlas_scene_frame(
                                    atlas_map_bg,
                                    mp,
                                    item["headline"],
                                    item["subtitle"],
                                    "",
                                    temp_dir / f"atlas_{r_idx:02d}.jpg",
                                    work_cfg,
                                )
                            ]
                        else:
                            v_list = [mp]
                else:
                    v_list = list(item.get("raw_visuals") or ([item["media_path"]] if item.get("media_path") else []))
                _, clip_dur = render_scene_clip(
                    v_list, item["audio_path"], item["duration"], clip_path, r_idx, work_cfg
                )
                for wt in item["timings"]:
                    all_words.append(WordTiming(wt.text, wt.start + offset, wt.end + offset))
                offset += clip_dur
                scene_clips.append(clip_path)

    if final_video is None or preview_video is None:
        outro_target = 5.0 if work_cfg.is_long else (0.0 if work_cfg.is_micro else 0.8)
        if outro_target > 0:
            outro_clip, outro_dur = generate_outro_clip(temp_dir / "outro.mkv", work_cfg, duration=outro_target)
            scene_clips.append(outro_clip)
            offset += outro_dur

        if not work_cfg.is_long and thumb_path.exists():
            cover_clip, cover_dur = generate_cover_flash_clip(
                thumb_path, temp_dir / "cover_00.mkv", work_cfg, duration=0.25
            )
            scene_clips.insert(0, cover_clip)
            all_words = [WordTiming(w.text, w.start + cover_dur, w.end + cover_dur) for w in all_words]
            offset += cover_dur

        max_chars = 32 if work_cfg.is_long else 22
        cues = group_words_progressive(
            all_words,
            words_per_cue=7 if work_cfg.is_long else 6,
            max_chars_per_line=max_chars,
            min_cue_seconds=1.8 if work_cfg.is_long else 1.65,
        )
        ass_path = build_ass_subtitles(
            cues,
            temp_dir / "subtitles.ass",
            work_cfg.width,
            work_cfg.height,
            visual_style=work_cfg.visual_style,
            already_styled=True,
        )
        final_video, preview_video, final_dur = assemble_final_video(
            scene_clips, ass_path, out_dir / "video.mp4", work_cfg, total_duration=offset
        )

    script_data["render_engine"] = actual_render_engine
    script_data["duration_seconds"] = round(final_dur, 2)
    script_data["visual_sources"] = state.source_counts
    script_data["active_biome"] = active_biome
    script_data["google_genmedia_mode"] = work_cfg.google_genmedia_mode
    script_data["google_image_calls"] = state.google_image_calls
    script_data["veo_api_clips"] = state.veo_api_clips
    script_data["estimated_google_usd"] = round(state.estimated_google_usd, 3)
    if state.attributions:
        script_data["attributions"] = state.attributions
    script_data = validate_script_data(script_data)
    meta_path = out_dir / "metadata.json"
    meta_path.write_text(json.dumps(script_data, ensure_ascii=False, indent=2), encoding="utf-8")

    if out_dir.resolve() != config.output_dir.resolve():
        config.output_dir.mkdir(parents=True, exist_ok=True)
        for fname in (
            "video.mp4",
            "preview.mp4",
            "thumbnail.jpg",
            "post_card.jpg",
            "story.jpg",
            "carousel_01.jpg",
            "carousel_02.jpg",
            "carousel_03.jpg",
            "carousel_04.jpg",
            "carousel_05.jpg",
            "metadata.json",
        ):
            src_f = out_dir / fname
            if src_f.exists():
                shutil.copy2(src_f, config.output_dir / fname)

    if topic:
        try:
            record_topics_in_history(config.state_dir, [topic])
        except Exception:
            pass
    try:
        record_generated_video(config.state_dir, script_data, work_cfg.github_run_id, retention_days=90)
    except Exception:
        pass

    record_video_usage(
        config,
        veo_clips_used=state.local_veo_clips,
        nano_banana_images=state.local_pro_images if colab_cu_used <= 0 else 0,
        colab_cu_used=colab_cu_used,
        pro_research_sessions=1 if script_data.get("grounded_with_dossier") else 0,
    )
    if state.local_veo_clips == 0 and state.local_pro_images == 0 and work_cfg.production_mode != "auto_cloud":
        print(
            "\nℹ️ Modo 100% automático (sin archivos manuales en 'media/')."
        )
    print("\n" + format_budget_report(config))

    if send_approval:
        send_approval_video(preview_video, script_data, final_dur, work_cfg)
    print(f"\n✅ Video V2 listo: {final_video} ({final_dur:.1f}s)")
    return final_video, meta_path, script_data


def main() -> None:
    parser = argparse.ArgumentParser(description="bot-paranormalV2 — Google AI Pro Hybrid Studio")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_plan = sub.add_parser("plan", help="Genera guion con bloqueo de bioma y FLOW_PROMPTS.md")
    p_plan.add_argument("topic", nargs="+", help="Tema del documental")
    p_plan.add_argument("--dossier", default="", help="Archivo .md/.txt de Gemini Deep Research o NotebookLM")

    p_build = sub.add_parser("build", help="Ensambla el video con clips locales Flow/Colab + respaldo verificado")
    p_build.add_argument("--project", default="", help="Carpeta del proyecto (ej. projects/zona-del-silencio)")
    p_build.add_argument("--topic", default="", help="Tema directo si no ejecutaste 'plan' antes")
    p_build.add_argument("--dossier", default="", help="Archivo .md/.txt opcional de investigación verificada")
    p_build.add_argument("--skip-approval", action="store_true")
    p_build.add_argument("--colab-cu", type=float, default=0.0, help="Unidades de cómputo Colab usadas")

    sub.add_parser("budget", help="Muestra tu consumo semanal de Google AI Pro y modo recomendado")

    p_chk = sub.add_parser("check-google", help="Verifica modelos Nano Banana / Veo / TTS activos en tu GEMINI_API_KEY")
    p_chk.add_argument("--test-image", action="store_true", help="Genera 1 imagen de prueba con Nano Banana (~$0.035 USD)")

    args = parser.parse_args()
    cfg = load_config()

    if args.cmd == "budget":
        print(format_budget_report(cfg))
        return

    if args.cmd == "check-google":
        if not cfg.gemini_api_key:
            print("❌ GEMINI_API_KEY no configurada en tu entorno.")
            return
        cat = discover_google_genmedia_models(cfg.gemini_api_key)
        print("🔎 Modelos disponibles en tu GEMINI_API_KEY:")
        print(f"   • Texto Flash: {', '.join(cat['text'][:5]) or 'ninguno detectado'}")
        print(f"   • Voz TTS:     {', '.join(cat['tts'][:5]) or 'ninguno detectado'}")
        print(f"   • Nano Banana: {', '.join(cat['image'][:5]) or 'ninguno detectado'}")
        print(f"   • Veo Video:   {', '.join(cat['video'][:5]) or 'ninguno detectado'}")
        print(
            f"   • Config activa: GOOGLE_GENMEDIA_MODE={cfg.google_genmedia_mode} · "
            f"VEO_API_MAX_CLIPS={cfg.veo_api_max_clips} · tope=${cfg.google_api_max_usd_per_video:.2f}/video"
        )
        if args.test_image:
            st = VisualRunState(google_models_cache=cat)
            test_cfg = Config(
                gemini_api_key=cfg.gemini_api_key,
                google_genmedia_mode="nano_banana",
                gemini_image_model=cfg.gemini_image_model,
                google_api_max_usd_per_video=1.0,
            )
            img, lbl = _fetch_gemini_image(
                "Arid Mexican Chihuahuan desert mesa at twilight, cinematic 35mm documentary photo, zero text",
                test_cfg,
                st,
                biome="desert",
            )
            if img is not None:
                out_probe = cfg.output_dir / "nano_banana_test.jpg"
                out_probe.parent.mkdir(parents=True, exist_ok=True)
                img.convert("RGB").save(out_probe, quality=92)
                print(f"✅ ¡Créditos/Billing Google AI activos! Imagen generada vía {lbl} -> {out_probe}")
            else:
                print("⚠️ Nano Banana no generó imagen todavía (verifica que reclamaste tus $10/mes en AI Studio Billing).")
        return

    if args.cmd == "plan":
        topic = " ".join(args.topic).strip()
        dossier = Path(args.dossier) if args.dossier else None
        run_plan(topic, cfg, dossier_path=dossier)
        return

    if args.cmd == "build":
        proj = Path(args.project) if args.project else None
        dossier = Path(args.dossier) if args.dossier else None
        try:
            asyncio.run(
                run_build(
                    cfg,
                    project_dir=proj,
                    topic=args.topic.strip(),
                    dossier_path=dossier,
                    send_approval=not args.skip_approval,
                    colab_cu_used=args.colab_cu,
                )
            )
        except Exception as exc:
            send_message(f"❌ Error V2:\n<code>{exc}</code>", cfg)
            raise


if __name__ == "__main__":
    main()
