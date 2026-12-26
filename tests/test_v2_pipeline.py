"""Unit and FFmpeg smoke tests for bot-paranormalV2 (Google AI Pro Hybrid Studio + V1 upgrades)."""

from __future__ import annotations

import asyncio
import base64
import datetime
import io
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from PIL import Image

from src.atlas_gfx import (
    _select_atlas_zooms,
    build_atlas_dual_plates,
    build_atlas_map_background,
    build_atlas_map_plate,
    build_location_context_map,
    compose_atlas_scene_frame,
    detect_scene_location_for_map,
)
from src.remotion_bridge import (
    prepare_remotion_atlas_bundle,
    prepare_remotion_bundle,
    render_atlas_with_remotion,
    should_use_remotion,
    should_use_remotion_for_atlas,
)
from src.branding import (
    _prepare_cover_headline,
    _wrap_headline_balanced_px,
    generate_cover_flash_clip,
    generate_outro_clip,
    generate_thumbnail,
)
from src.budget_guard import (
    check_budget_health,
    estimate_plan_cost,
    format_budget_report,
    load_weekly_usage,
    record_video_usage,
)
from src.config import GEMINI_TTS_POOLS, VOICE_PROFILES, Config
from src.daily_ideas import (
    VALID_STYLES,
    format_idea_card,
    generate_daily_ideas,
    load_ideas_history,
    record_topics_in_history,
)
from src.editor_ffmpeg import assemble_final_video, has_audio_stream, render_scene_clip
from src.pipeline_publish import resolve_platforms
from src.publishers import get_platform_meta
from src.script_gen import (
    create_script_v2,
    research_topic_with_google_search,
    select_hero_scene_indices,
    slugify_topic,
    strip_narration_artifacts,
)
from src.studio_pack import export_studio_pack
from src.tts_engine import (
    _chunk_words_for_readability,
    _gemini_tts_persona_prompts,
    build_ass_subtitles,
    compute_scene_split_points,
    detect_silence_intervals,
    fallback_word_timings,
    group_words_progressive,
    synthesize_all_scenes_consistent,
)
from src.visuals_v2 import (
    BIOME_CONFIGS,
    VisualRunState,
    _extra_regional_exclusions,
    _fetch_gemini_image,
    _fetch_veo_api_clip,
    _fetch_wikimedia_entity_photo,
    _fetch_wikipedia_real_photo,
    _has_forbidden_word,
    _is_line_art_or_document_scan,
    create_atmospheric_procedural,
    detect_biome,
    discover_google_genmedia_models,
    find_local_scene_media,
    resolve_scene_visuals,
)


class BudgetAndPlanningTests(unittest.TestCase):
    def test_weekly_budget_tracking_and_80_pct_warning(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            cfg = Config(state_dir=Path(tmp) / "state", weekly_flow_credits_cap=100)
            monday = datetime.date(2026, 12, 7)
            next_monday = datetime.date(2026, 12, 14)

            cost = estimate_plan_cost(hero_veo_clips=3, nano_banana_images=4, use_colab_gpu=True)
            self.assertEqual(cost["flow_credits"], 34)
            self.assertEqual(cost["colab_cu"], 1.5)

            record_video_usage(cfg, veo_clips_used=8, colab_cu_used=3.0, today=monday)
            health = check_budget_health(cfg, today=monday)
            self.assertEqual(health["flow_pct"], 80.0)
            self.assertTrue(len(health["warnings"]) >= 1)
            self.assertIn("colab_gpu", str(health["recommended_mode"]))
            self.assertIn("Presupuesto Semanal", format_budget_report(cfg, today=monday))

            fresh = load_weekly_usage(cfg, today=next_monday)
            self.assertEqual(fresh.flow_credits_used, 0)

    def test_agile_voices_and_narration_cleanup(self) -> None:
        self.assertGreaterEqual(len(VOICE_PROFILES), 7)
        for p in VOICE_PROFILES.values():
            self.assertTrue(p["rate"].startswith("+"))
        cfg = Config(video_format="short", tts_provider="gemini", gemini_api_key="AIzaTest", narrative_tone="tecnico")
        cfg_m = Config(video_format="short", tts_provider="gemini", gemini_api_key="AIzaTest", narrative_tone="mistico")
        self.assertAlmostEqual(cfg.gemini_tts_speed, 1.05, places=2)
        self.assertIn("Gemini TTS", cfg.voice_profile_label)
        self.assertEqual(cfg.gemini_tts_voice, "Alnilam")
        self.assertEqual(cfg_m.gemini_tts_voice, "Alnilam")
        self.assertEqual(cfg.gemini_tts_model, "gemini-3.8-flash-tts")
        self.assertEqual(cfg.tts_voice, cfg_m.tts_voice)
        self.assertEqual(GEMINI_TTS_POOLS["tecnico"], ("Alnilam",))
        self.assertEqual(GEMINI_TTS_POOLS["mistico"], ("Alnilam",))

        self.assertEqual(
            strip_narration_artifacts("ESCENA HÉROE: Sobrevuela el desierto de Mapimí."),
            "Sobrevuela el desierto de Mapimí.",
        )
        self.assertEqual(
            strip_narration_artifacts("Hoy en document_ai, en 1970 cayó un cohete."),
            "En 1970 cayó un cohete.",
        )

    def test_single_voice_lock_on_mid_video_gemini_failure(self) -> None:
        """If Gemini TTS fails mid-video (e.g., scene 2 rate limit), ALL scenes fall back to ONE edge voice."""
        with tempfile.TemporaryDirectory() as tmp:
            cfg = Config(tts_provider="gemini", gemini_api_key="AIzaFake", voice_style="dinamico")
            texts = ["Escena uno del desierto.", "Escena dos con cohete.", "Escena tres final."]
            paths = [Path(tmp) / f"a_{i}.mp3" for i in range(3)]
            edge_calls: list[int] = []

            def fake_gemini(text: str, out_mp3: Path, _cfg: Config):
                if "dos" in text:
                    raise RuntimeError("429 Too Many Requests")
                return 3.0, fallback_word_timings(text, 3.0)

            async def fake_edge(text: str, out_mp3: Path, _cfg: Config):
                edge_calls.append(len(edge_calls))
                return 3.2, fallback_word_timings(text, 3.2)

            with (
                mock.patch.dict("os.environ", {"GEMINI_TTS_PACE_SEC": "0"}),
                mock.patch("src.tts_engine._synthesize_gemini_tts", side_effect=fake_gemini),
                mock.patch("src.tts_engine._synthesize_edge_tts", side_effect=fake_edge),
            ):
                results, provider, label = asyncio.run(synthesize_all_scenes_consistent(texts, paths, cfg))

            self.assertEqual(provider, "edge")
            self.assertEqual(len(results), 3)
            self.assertEqual(len(edge_calls), 3)
            self.assertTrue(all(abs(dur - 3.2) < 1e-6 for dur, _ in results))
            self.assertIn("Alonso", label)

    @unittest.skipIf(shutil.which("ffmpeg") is None, "FFmpeg no instalado")
    def test_single_take_continuous_gemini_silence_split(self) -> None:
        """Short script runs in 1 single Gemini TTS take and splits cleanly at real narrator pauses."""
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            # Build synthetic 7.0s master audio: 2.0s tone + 0.5s silence + 2.0s tone + 0.5s silence + 2.0s tone
            master_fixture = tmp_path / "fixture.mp3"
            subprocess.run(
                [
                    "ffmpeg", "-y",
                    "-f", "lavfi", "-i", "sine=frequency=300:duration=2.0",
                    "-f", "lavfi", "-i", "anullsrc=r=24000:cl=mono:d=0.5",
                    "-f", "lavfi", "-i", "sine=frequency=320:duration=2.0",
                    "-f", "lavfi", "-i", "anullsrc=r=24000:cl=mono:d=0.5",
                    "-f", "lavfi", "-i", "sine=frequency=340:duration=2.0",
                    "-filter_complex", "[0:a][1:a][2:a][3:a][4:a]concat=n=5:v=0:a=1[a]",
                    "-map", "[a]", "-c:a", "libmp3lame", "-b:a", "128k",
                    str(master_fixture),
                ],
                check=True,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )

            silences = detect_silence_intervals(master_fixture)
            self.assertGreaterEqual(len(silences), 2)

            texts = [
                "En agosto de mil novecientos setenta y cuatro ocurrió algo extraño.",
                "Un objeto metálico cruzó el desierto de Chihuahua a gran velocidad.",
                "Hasta hoy nadie ha confirmado oficialmente qué sucedió aquella noche.",
            ]
            splits = compute_scene_split_points(texts, 7.0, silences)
            self.assertEqual(len(splits), 4)
            # Natural pause midpoints are around 2.25s and 4.75s
            self.assertAlmostEqual(splits[1], 2.25, delta=0.25)
            self.assertAlmostEqual(splits[2], 4.75, delta=0.25)

            gemini_calls = 0

            def fake_gemini_single(combined: str, out_mp3: Path, _cfg: Config):
                nonlocal gemini_calls
                gemini_calls += 1
                shutil.copy2(master_fixture, out_mp3)
                return 7.0, fallback_word_timings(combined, 7.0)

            cfg = Config(tts_provider="gemini", gemini_api_key="AIzaFake", gemini_tts_voice="Alnilam")
            paths = [tmp_path / f"scene_{i}.mp3" for i in range(3)]
            with mock.patch("src.tts_engine._synthesize_gemini_tts", side_effect=fake_gemini_single):
                results, provider, label = asyncio.run(synthesize_all_scenes_consistent(texts, paths, cfg))

            self.assertEqual(gemini_calls, 1)
            self.assertEqual(provider, "gemini")
            self.assertIn("Alnilam", label)
            self.assertEqual(len(results), 3)
            for p in paths:
                self.assertTrue(p.exists() and p.stat().st_size > 1000)

    def test_readable_subtitles_no_overlap_and_comfortable_dwell(self) -> None:
        narration = (
            "¿Por qué las ondas de radio parecen extinguirse en medio del desierto de Mapimí, "
            "en el estado mexicano de Durango? Un fenómeno geográfico que desafió las comunicaciones "
            "desde la segunda mitad del siglo XX."
        )
        timings = fallback_word_timings(narration, 11.2)
        chunks = _chunk_words_for_readability(timings, words_per_cue=6, max_chars_per_line=22)
        self.assertGreaterEqual(len(chunks), 4)
        self.assertLessEqual(len(chunks), 8)
        avg_dwell = sum(ch[-1].end - ch[0].start for ch in chunks) / len(chunks)
        self.assertGreaterEqual(avg_dwell, 1.4)

        cues = group_words_progressive(timings, words_per_cue=6, max_chars_per_line=22)
        for prev, nxt in zip(cues, cues[1:]):
            self.assertLessEqual(prev[1], nxt[0] + 0.005)

    def test_script_batch_retry_and_google_search_grounding(self) -> None:
        cfg = Config(gemini_api_key="AIzaFake", num_scenes=10, enable_google_search_research=True)

        # 1) Live Google Search Grounding extracts verified brief + web sources
        search_resp = mock.MagicMock(status_code=200, ok=True)
        search_resp.json.return_value = {
            "candidates": [
                {
                    "content": {
                        "parts": [
                            {
                                "text": (
                                    "El incidente de Coyame se sitúa en el desierto de Chihuahua, México, en agosto de 1974. "
                                    "Es un relato del folclore ufológico sin confirmación oficial militar.\n"
                                    "ENTIDADES_ARCHIVO: Coyame del Sotol | Desierto de Chihuahua"
                                )
                            }
                        ]
                    },
                    "groundingMetadata": {
                        "groundingChunks": [
                            {"web": {"title": "Coyame, Chihuahua — Archivo Histórico", "uri": "https://example.org/coyame"}}
                        ]
                    },
                }
            ]
        }
        with mock.patch("src.script_gen.requests.post", return_value=search_resp):
            brief, sources, entities = research_topic_with_google_search("El OVNI de Coyame", cfg)
        self.assertIn("Chihuahua", brief)
        self.assertNotIn("ENTIDADES_ARCHIVO", brief)
        self.assertEqual(sources, ["Coyame, Chihuahua — Archivo Histórico"])
        self.assertEqual(entities, ["Coyame del Sotol", "Desierto de Chihuahua"])

        # 2) Short (10 scenes) uses 1 cohesive call; if short, retries & recovers cleanly without raising ValueError
        def make_scenes(n: int) -> list[dict[str, str]]:
            return [
                {"narracion": f"Escena documentada número {i} en el desierto de Chihuahua.", "prompt_imagen": "arid desert"}
                for i in range(1, n + 1)
            ]

        batch_responses = [
            {"titulo": "El OVNI de Coyame", "tipo_bioma": "desert", "entorno_visual": "arid Chihuahuan desert", "escenas": make_scenes(9)},
            {"titulo": "El OVNI de Coyame", "tipo_bioma": "desert", "entorno_visual": "arid Chihuahuan desert", "escenas": make_scenes(9)},
            {"titulo": "El OVNI de Coyame", "tipo_bioma": "desert", "entorno_visual": "arid Chihuahuan desert", "escenas": make_scenes(9)},
        ]
        with (
            mock.patch("src.script_gen.research_topic_with_google_search", return_value=(brief, sources, entities)),
            mock.patch("src.script_gen.call_llm_json", side_effect=batch_responses),
        ):
            cfg_tec = Config(
                gemini_api_key="AIzaTest",
                video_format="short",
                narrative_tone="tecnico",
                num_scenes=10,
            )
            script = create_script_v2("El OVNI de Coyame", cfg_tec)
        self.assertEqual(len(script["escenas"]), 9)
        self.assertTrue(script["grounded_with_search"])
        self.assertEqual(script["entidades_archivo"], ["Coyame del Sotol", "Desierto de Chihuahua"])
        self.assertEqual(script["tipo_bioma"], "desert")

    def test_biome_lock_prevents_flowers_and_forests_on_desert(self) -> None:
        self.assertNotIn("Orus", GEMINI_TTS_POOLS["tecnico"])
        biome = detect_biome("El OVNI de Coyame (Desierto de Chihuahua, México, 1974)")
        self.assertEqual(biome, "desert")
        desert_forbidden = set(BIOME_CONFIGS["desert"]["forbidden_tags"])  # type: ignore[arg-type]
        reg_tags, reg_neg = _extra_regional_exclusions("El OVNI de Coyame (Desierto de Chihuahua, México, 1974)", "desert")
        self.assertIn("camel", reg_tags)
        self.assertIn("camels", reg_neg)
        self.assertTrue(_has_forbidden_word("camel caravan desert egypt", desert_forbidden | reg_tags))
        self.assertTrue(_has_forbidden_word("colorful flowers meadow green forest", desert_forbidden | reg_tags))
        self.assertFalse(_has_forbidden_word("arid rocky desert night stars canyon", desert_forbidden | reg_tags))

        # Egyptian desert topics should NOT block pyramids/camels
        eg_tags, _ = _extra_regional_exclusions("Las Pirámides de Egipto en el Sahara", "desert")
        self.assertEqual(eg_tags, set())

    def test_hero_scene_selection_and_studio_pack_export(self) -> None:
        heroes_short = select_hero_scene_indices(10, 3)
        self.assertEqual(len(heroes_short), 3)
        self.assertIn(0, heroes_short)
        self.assertIn(8, heroes_short)

        with tempfile.TemporaryDirectory() as tmp:
            cfg = Config(projects_dir=Path(tmp) / "projects", state_dir=Path(tmp) / "state")
            script = {
                "topic": "La Zona del Silencio",
                "slug": slugify_topic("La Zona del Silencio"),
                "titulo": "El Enigma de Mapimí",
                "video_format": "short",
                "visual_style": "cinematic",
                "narrative_tone": "tecnico",
                "escenas": [
                    {"index": 1, "is_hero": True, "narracion": "Gancho inicial", "prompt_imagen": "arid desert dust", "prompt_veo": "Slow drone over arid Mexican desert"},
                    {"index": 2, "is_hero": False, "narracion": "Desarrollo", "prompt_imagen": "desert rocks dusk", "prompt_veo": ""},
                ],
            }
            pdir, sb, prompts = export_studio_pack(script, cfg)
            self.assertTrue(sb.exists())
            self.assertTrue(prompts.exists())
            self.assertTrue((pdir / "media").is_dir())
            self.assertIn("media/scene_01.mp4", prompts.read_text(encoding="utf-8"))


class LocalMediaAtlasAndFFmpegV2Tests(unittest.TestCase):
    def test_local_media_priority_and_contextual_atlas_map(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            media_dir = tmp_path / "media"
            media_dir.mkdir()
            (media_dir / "scene_01.mp4").write_bytes(b"fake-mp4")
            Image.new("RGB", (600, 900), (40, 80, 120)).save(media_dir / "scene_02.png")

            self.assertEqual(find_local_scene_media(media_dir, 1), [media_dir / "scene_01.mp4"])
            self.assertEqual(find_local_scene_media(media_dir, 2), [media_dir / "scene_02.png"])

            cfg = Config(width=360, height=640, visual_style="cinematic")
            state = VisualRunState()
            v1 = resolve_scene_visuals({"index": 1, "prompt_imagen": "x"}, 0, tmp_path / "t", cfg, state, media_dir=media_dir)
            v2 = resolve_scene_visuals({"index": 2, "prompt_imagen": "y"}, 1, tmp_path / "t", cfg, state, media_dir=media_dir)
            self.assertEqual(v1[0].suffix, ".mp4")
            self.assertEqual(v2[0].suffix, ".jpg")
            self.assertEqual(state.local_veo_clips, 1)
            self.assertEqual(state.local_pro_images, 1)

            # Atlas contextual map + full Atlas mode + alias deduplication ('Coyame, Chihuahua' blocks 'Coyame del Sotol')
            hit = detect_scene_location_for_map(
                {"narracion": "En Durango las radios perdieron señal."},
                1,
                {"ubicacion_lugar": "Durango, México", "ubicacion_etiqueta": "DURANGO, MÉXICO"},
                set(),
            )
            self.assertEqual(hit, ("Durango, México", "DURANGO, MÉXICO"))
            dup_hit = detect_scene_location_for_map(
                {"narracion": "En Coyame del Sotol.", "ubicacion_mapa": "Coyame del Sotol"},
                5,
                {"ubicacion_lugar": "Coyame, Chihuahua", "ubicacion_etiqueta": "COYAME, CHIHUAHUA"},
                {"coyame, chihuahua"},
            )
            self.assertIsNone(dup_hit)
            ctx_map = build_location_context_map("Durango, México", "DURANGO, MÉXICO", tmp_path / "ctx.jpg", cfg, allow_network=False)
            atlas_bg = build_atlas_map_background("Durango, México", "DURANGO, MÉXICO", tmp_path / "abg.jpg", cfg, allow_network=False)
            self.assertTrue(ctx_map.exists())
            self.assertTrue(atlas_bg.exists())
            # Verify Atlas PiP frame fills card cleanly edge-to-edge without bottom caption strip
            bright_photo = tmp_path / "bright.jpg"
            Image.new("RGB", (600, 400), (220, 140, 60)).save(bright_photo)
            atlas_frame = compose_atlas_scene_frame(
                atlas_bg, bright_photo, "COYAME", "¿Ovni en 1974?", "Este pie NO debe dibujarse", tmp_path / "af.jpg", cfg
            )
            with Image.open(atlas_frame) as af_im:
                # Near the bottom inside the PiP card (y = card_y + card_h - 10) should show the bright orange photo, not dark caption bar
                sample_y = int(cfg.height * 0.36) + int(cfg.height * 0.34) - 10
                r, g, b = af_im.getpixel((cfg.width // 2, sample_y))
                self.assertGreater(r, 150)

    @unittest.skipIf(shutil.which("ffmpeg") is None, "FFmpeg no instalado")
    def test_veo_clip_cover_flash_progressive_subs_and_assembly(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            cfg = Config(
                temp_dir=tmp_path / "temp",
                output_dir=tmp_path / "output",
                assets_music_dir=tmp_path / "no_music",
                video_format="short",
                visual_style="cinematic",
                width=360,
                height=640,
                fps=12,
                keep_veo_ambient_audio=True,
            )
            cfg.temp_dir.mkdir(parents=True, exist_ok=True)

            veo_clip = cfg.temp_dir / "scene_01.mp4"
            subprocess.run(
                [
                    "ffmpeg", "-y",
                    "-f", "lavfi", "-i", "color=c=#3b2418:s=360x640:r=12:d=2.0",
                    "-f", "lavfi", "-i", "sine=frequency=110:duration=2.0",
                    "-c:v", "libx264", "-preset", "ultrafast", "-c:a", "aac",
                    str(veo_clip),
                ],
                check=True,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            self.assertTrue(has_audio_stream(veo_clip))

            still_img = create_atmospheric_procedural("arid desert mesa", cfg.temp_dir / "s2.jpg", cfg, biome="desert")
            voice_mp3 = cfg.temp_dir / "voice.mp3"
            subprocess.run(
                ["ffmpeg", "-y", "-f", "lavfi", "-i", "sine=frequency=440:duration=2.0", "-c:a", "libmp3lame", str(voice_mp3)],
                check=True,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )

            thumb = generate_thumbnail(still_img, "¿Qué oculta Mapimí?", cfg.output_dir / "thumbnail.jpg", cfg)
            cover_clip, d0 = generate_cover_flash_clip(thumb, cfg.temp_dir / "cover.mkv", cfg, duration=0.25)
            c1, d1 = render_scene_clip([veo_clip], voice_mp3, 2.0, cfg.temp_dir / "c1.mkv", 0, cfg)
            c2, d2 = render_scene_clip([still_img], voice_mp3, 2.0, cfg.temp_dir / "c2.mkv", 1, cfg)
            # Also verify dedicated 'atlas' and 'retro16'/'pokemon' Veo clip render paths
            atlas_cfg = Config(width=360, height=640, fps=12, visual_style="atlas")
            c_atlas, d_atlas = render_scene_clip([still_img], voice_mp3, 1.5, cfg.temp_dir / "c_atlas.mkv", 0, atlas_cfg)
            self.assertTrue(c_atlas.exists())
            self.assertGreater(d_atlas, 1.0)
            retro_cfg = Config(width=360, height=640, fps=12, visual_style="retro16")
            c_retro, d_retro = render_scene_clip([veo_clip], voice_mp3, 1.5, cfg.temp_dir / "c_retro.mkv", 0, retro_cfg)
            self.assertTrue(c_retro.exists())
            self.assertGreater(d_retro, 1.0)
            outro, d3 = generate_outro_clip(cfg.temp_dir / "outro.mkv", cfg, duration=2.0)

            timings = fallback_word_timings("EN EL DESIERTO DE DURANGO", d1 + d2)
            cues = group_words_progressive(timings, words_per_cue=6, max_chars_per_line=22)
            ass = build_ass_subtitles(cues, cfg.temp_dir / "subs.ass", cfg.width, cfg.height, visual_style="cinematic", already_styled=True)
            self.assertIn(",2,86,112,470,1", ass.read_text(encoding="utf-8"))

            final_vid, preview_vid, total_dur = assemble_final_video(
                [cover_clip, c1, c2, outro], ass, cfg.output_dir / "video.mp4", cfg, total_duration=d0 + d1 + d2 + d3
            )
            self.assertTrue(final_vid.exists())
            self.assertTrue(preview_vid.exists())
            self.assertGreater(total_dur, 4.5)

    def test_google_genmedia_discovery_nano_banana_and_usd_cap(self) -> None:
        fake_models_resp = mock.MagicMock(status_code=200, ok=True)
        fake_models_resp.json.return_value = {
            "models": [
                {"name": "models/gemini-3.1-flash-image-preview", "supportedGenerationMethods": ["generateContent"]},
                {"name": "models/gemini-2.5-flash-image", "supportedGenerationMethods": ["generateContent"]},
                {"name": "models/veo-3.1-fast-generate-preview", "supportedGenerationMethods": ["predictLongRunning"]},
                {"name": "models/gemini-2.5-flash-preview-tts", "supportedGenerationMethods": ["generateContent"]},
            ]
        }
        with mock.patch("src.visuals_v2.requests.get", return_value=fake_models_resp):
            cat = discover_google_genmedia_models("AIzaFake")
        self.assertEqual(cat["image"][0], "gemini-2.5-flash-image")
        self.assertEqual(cat["video"][0], "veo-3.1-fast-generate-preview")
        self.assertEqual(cat["tts"], ["gemini-2.5-flash-preview-tts"])

        buf = io.BytesIO()
        Image.new("RGB", (512, 896), (140, 80, 40)).save(buf, format="PNG")
        b64_png = base64.b64encode(buf.getvalue()).decode("ascii")
        img_resp = mock.MagicMock(status_code=200, ok=True, text="")
        img_resp.json.return_value = {
            "candidates": [{"content": {"parts": [{"inlineData": {"mimeType": "image/png", "data": b64_png}}]}}]
        }

        cfg = Config(
            gemini_api_key="AIzaFake",
            google_genmedia_mode="nano_banana",
            google_api_max_usd_per_video=0.05,
        )
        state = VisualRunState(google_models_cache=cat)
        with mock.patch("src.visuals_v2.requests.post", return_value=img_resp):
            img1, lbl1 = _fetch_gemini_image("arid desert mesa", cfg, state, biome="desert")
            # Second call should be stopped cleanly by the $0.05 USD per-video cap
            img2, lbl2 = _fetch_gemini_image("desert canyon dusk", cfg, state, biome="desert")
        self.assertIsNotNone(img1)
        self.assertIn("Nano Banana", lbl1)
        self.assertIsNone(img2)
        self.assertEqual(state.google_image_calls, 1)
        self.assertIn("google_image", state.disabled_providers)

        # Billing/429 limit-0 error disables provider immediately without crashing
        block_resp = mock.MagicMock(status_code=429, ok=False, text='{"error": {"message": "Quota exceeded, limit: 0"}}')
        state2 = VisualRunState(google_models_cache=cat)
        cfg2 = Config(gemini_api_key="AIzaFake", google_genmedia_mode="nano_banana", google_api_max_usd_per_video=1.0)
        with mock.patch("src.visuals_v2.requests.post", return_value=block_resp):
            img_blocked, _ = _fetch_gemini_image("arid desert", cfg2, state2, biome="desert")
        self.assertIsNone(img_blocked)
        self.assertIn("google_image", state2.disabled_providers)

        # Grounded Nano Banana 2 (gemini-3.1-flash-image-preview) sends imageSearch tool payload
        captured_payloads: list[dict] = []

        def fake_post_grounded(url, headers=None, json=None, timeout=None):
            captured_payloads.append(json or {})
            return img_resp

        state3 = VisualRunState(google_models_cache=cat)
        cfg3 = Config(
            gemini_api_key="AIzaFake",
            google_genmedia_mode="nano_banana",
            enable_image_search_grounding=True,
            google_api_max_usd_per_video=1.0,
        )
        with mock.patch("src.visuals_v2.requests.post", side_effect=fake_post_grounded):
            img_g, lbl_g = _fetch_gemini_image("metallic UFO over Chihuahuan desert", cfg3, state3, biome="desert", topic="OVNI de Coyame")
        self.assertIsNotNone(img_g)
        self.assertIn("Nano Banana + Search", lbl_g)
        self.assertIn("tools", captured_payloads[0])
        self.assertIn("imageSearch", captured_payloads[0]["tools"][0]["google_search"]["searchTypes"])

        # Wikipedia ES/EN strict relevance gate rejects actors/MI6/Jaws/UTC maps and keeps real matching articles
        wiki_search_resp = mock.MagicMock(status_code=200, ok=True)
        wiki_search_resp.json.return_value = {
            "query": {
                "pages": {
                    "9": {
                        "index": 1,
                        "title": "Noah Wyle",
                        "description": "American actor",
                        "pageimage": "Noah_Wyle_2025.jpg",
                    },
                    "10": {
                        "index": 2,
                        "title": "Coyame del Sotol",
                        "description": "Municipality in Chihuahua, Mexico",
                        "pageimage": "Coyame_Chihuahua_1974.jpg",
                        "images": [{"title": "File:Camel_in_desert.jpg"}, {"title": "File:Coyame_Chihuahua_1974.jpg"}],
                    },
                }
            }
        }
        wiki_info_resp = mock.MagicMock(status_code=200, ok=True)
        wiki_info_resp.json.return_value = {
            "query": {
                "pages": {
                    "1": {
                        "title": "File:Camel_in_desert.jpg",
                        "imageinfo": [{"url": "https://img/camel.jpg", "mime": "image/jpeg", "width": 1000, "height": 700, "extmetadata": {"LicenseShortName": {"value": "CC BY 4.0"}}}],
                    },
                    "2": {
                        "title": "File:Coyame_Chihuahua_1974.jpg",
                        "imageinfo": [{"url": "https://img/coyame.jpg", "mime": "image/jpeg", "width": 1200, "height": 800, "extmetadata": {"LicenseShortName": {"value": "CC BY-SA 4.0"}}}],
                    },
                }
            }
        }
        state4 = VisualRunState()
        with (
            mock.patch("src.visuals_v2.requests.get", side_effect=[wiki_search_resp, wiki_info_resp]),
            mock.patch("src.visuals_v2._download_img", return_value=Image.new("RGB", (1200, 800), (150, 100, 60))),
        ):
            wm_img, wm_lbl = _fetch_wikipedia_real_photo(["Coyame del Sotol"], "desert", "OVNI de Coyame, Chihuahua", state4)
        self.assertIsNotNone(wm_img)
        self.assertIn("Wikipedia ES", wm_lbl)
        self.assertEqual(state4.archive_entity_hits, 1)

        # In 'cinematic' mode Scene 2, real Wikipedia photo wins BEFORE Nano Banana AI
        with tempfile.TemporaryDirectory() as tmp:
            cfg_cin = Config(width=360, height=640, visual_style="cinematic", gemini_api_key="AIzaFake", google_genmedia_mode="veo_hybrid")
            st_cin = VisualRunState()
            with (
                mock.patch("src.visuals_v2._fetch_wikipedia_real_photo", return_value=(Image.new("RGB", (800, 600), (140, 100, 60)), "Wikipedia ES (Coyame)")),
                mock.patch("src.visuals_v2._fetch_gemini_image") as mock_nb,
            ):
                vis = resolve_scene_visuals(
                    {"index": 2, "narracion": "Coyame en Chihuahua", "prompt_imagen": "desert town", "search_query": "Coyame del Sotol"},
                    1,
                    Path(tmp),
                    cfg_cin,
                    st_cin,
                    topic="El OVNI de Coyame, Chihuahua",
                    archive_entities=["Coyame del Sotol"],
                )
            self.assertEqual(len(vis), 1)
            self.assertEqual(mock_nb.call_count, 0)
            self.assertIn("Wikipedia ES (Coyame)", st_cin.source_counts)

    def test_google_veo_api_hybrid_clip_respects_max_clips(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            cfg = Config(
                gemini_api_key="AIzaFake",
                visual_style="atlas",
                google_genmedia_mode="veo_hybrid",
                veo_api_max_clips=1,
                veo_api_duration_sec=4,
                google_api_max_usd_per_video=1.0,
            )
            state = VisualRunState(google_models_cache={"video": ["gemini-omni-1.2-flash"], "image": []})

            init_resp = mock.MagicMock(status_code=200, ok=True, text="")
            init_resp.json.return_value = {"id": "v1_inter_123", "status": "in_progress"}

            poll_resp = mock.MagicMock(status_code=200, ok=True, text="")
            poll_resp.json.return_value = {
                "id": "v1_inter_123",
                "status": "completed",
                "outputs": [
                    {
                        "type": "video",
                        "mime_type": "video/mp4",
                        "uri": "https://generativelanguage.googleapis.com/v1beta/files/v1:download?alt=media",
                    }
                ],
            }
            file_meta_resp = mock.MagicMock(status_code=200, ok=True)
            file_meta_resp.json.return_value = {"state": "ACTIVE"}
            dl_resp = mock.MagicMock(status_code=200, ok=True, content=b"0" * 20_000)

            sent_video_payloads: list[dict] = []

            def fake_video_post(url, headers=None, json=None, timeout=None):
                sent_video_payloads.append(json or {})
                return init_resp

            with (
                mock.patch("src.visuals_v2.time.sleep", return_value=None),
                mock.patch("src.visuals_v2.requests.post", side_effect=fake_video_post),
                mock.patch("src.visuals_v2.requests.get", side_effect=[poll_resp, file_meta_resp, dl_resp]),
            ):
                p1, lbl1 = _fetch_veo_api_clip("desert aerial shot", Path(tmp) / "v1.mp4", cfg, state, biome="desert")
                # Second call must be skipped because veo_api_max_clips=1
                p2, lbl2 = _fetch_veo_api_clip("second shot", Path(tmp) / "v2.mp4", cfg, state, biome="desert")

            self.assertNotIn("delivery", sent_video_payloads[0])
            self.assertEqual(sent_video_payloads[0]["response_format"]["delivery"], "uri")
            self.assertIsNotNone(p1)
            self.assertTrue(p1.exists())
            self.assertIn("Gemini Video", lbl1)
            self.assertIsNone(p2)
            self.assertEqual(state.veo_api_clips, 1)

    def test_daily_ideas_supports_all_five_v2_styles(self) -> None:
        self.assertEqual(VALID_STYLES, {"atlas", "cinematic", "retro16"})
        # Retired modes normalize cleanly in Config
        self.assertEqual(Config(visual_style="real").visual_style, "cinematic")
        self.assertEqual(Config(visual_style="pokemon").visual_style, "retro16")
        with tempfile.TemporaryDirectory() as tmp:
            state_dir = Path(tmp) / "state"
            record_topics_in_history(state_dir, ["El OVNI de Coyame (Chihuahua, 1974 — Supuesta colisión)"])
            self.assertEqual(len(load_ideas_history(state_dir)), 1)

            mock_resp = {
                "ideas": [
                    {"tema": "El OVNI de Coyame (Desierto de Chihuahua, 1974 — Colisión aérea)", "tono_sugerido": "tecnico", "formato_sugerido": "short", "estilo_sugerido": "cinematic", "gancho": "Repetido, debe filtrarse."},
                    {"tema": "El Charro Negro (México colonial — Jinete espectral)", "tono_sugerido": "mistico", "formato_sugerido": "short", "estilo_sugerido": "retro16", "gancho": "¿Aceptarías su bolsa de oro?"},
                    {"tema": "El Chupacabras (Puerto Rico, 1995 — Avistamientos reportados)", "tono_sugerido": "mistico", "formato_sugerido": "short", "estilo_sugerido": "pokemon", "gancho": "La criatura que paralizó la isla."},
                    {"tema": "La Isla de las Muñecas (Xochimilco, México — Historia de Julián Santana)", "tono_sugerido": "tecnico", "formato_sugerido": "short", "estilo_sugerido": "real", "gancho": "El rincón más inquietante de Xochimilco."},
                ]
            }
            with mock.patch("src.daily_ideas.call_llm_json", return_value=mock_resp):
                ideas = generate_daily_ideas(Config(gemini_api_key="AIzaFake", state_dir=state_dir), count=3)
            # Coyame was filtered out automatically because it is already in state/ideas_history.json!
            self.assertEqual(len(ideas), 3)
            self.assertEqual([i["estilo_sugerido"] for i in ideas], ["retro16", "cinematic", "cinematic"])
            self.assertFalse(any("Coyame" in i["tema"] for i in ideas))
            card = format_idea_card(1, ideas[1])
            self.assertIn("Auto-Director", card)
            self.assertIn("Tema:", card)

    def test_publishers_helpers(self) -> None:
        self.assertEqual(resolve_platforms("all"), ["youtube", "facebook", "tiktok"])
        t, d, tags = get_platform_meta({"titulo": "Caso", "attributions": ["Wikimedia: A.jpg"]}, "youtube")
        self.assertEqual(t, "Caso")
        self.assertIn("Wikimedia: A.jpg", d)
        self.assertEqual(tags, ["#document_ai"])

    def test_remotion_atlas_plate_bundle_and_engine_routing(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            studio = tmp_path / "studio_remotion"
            (studio / "node_modules" / "remotion").mkdir(parents=True)
            (studio / "package.json").write_text('{"name":"test"}', encoding="utf-8")

            cfg_atlas = Config(
                base_dir=tmp_path,
                assets_music_dir=tmp_path / "no_music",
                visual_style="atlas",
                render_engine="auto",
                width=360,
                height=640,
                fps=24,
            )
            cfg_ffmpeg = Config(base_dir=tmp_path, visual_style="atlas", render_engine="ffmpeg")
            cfg_cin = Config(base_dir=tmp_path, visual_style="cinematic", render_engine="auto")

            with mock.patch("src.remotion_bridge.shutil.which", return_value="npx"):
                self.assertTrue(should_use_remotion_for_atlas(cfg_atlas))
                self.assertFalse(should_use_remotion_for_atlas(cfg_ffmpeg))
                self.assertFalse(should_use_remotion_for_atlas(cfg_cin))
                # Full 5-style Remotion Studio routing
                for st in ("atlas", "cinematic", "real", "retro16", "pokemon"):
                    self.assertTrue(should_use_remotion(Config(base_dir=tmp_path, visual_style=st, render_engine="auto")))
                self.assertFalse(should_use_remotion(cfg_ffmpeg))
            with mock.patch("src.remotion_bridge.shutil.which", return_value=None):
                self.assertFalse(should_use_remotion(cfg_atlas))

            # Verify 3-block TTS vocal persona lock & non-truncating thumbnail headline
            sys_m, dir_m = _gemini_tts_persona_prompts("mistico", block_idx=2, total_blocks=3)
            self.assertIn("parte 3 de 3", dir_m)
            self.assertIn("noticiero", sys_m)
            sys_t, dir_t = _gemini_tts_persona_prompts("tecnico", block_idx=1, total_blocks=3)
            self.assertIn("parte 2 de 3", dir_t)
            self.assertIn("analítico", sys_t)

            full_head = _prepare_cover_headline("¿Un OVNI avalado por la Marina brasileña?")
            self.assertIn("BRASILEÑA?", full_head)
            dummy_im = Image.new("RGBA", (1080, 1920))
            from PIL import ImageDraw as _ID
            lines_fit = _wrap_headline_balanced_px(
                _ID.Draw(dummy_im), full_head, Image.new("RGB", (1, 1)) and __import__("src.branding").branding._load_font(66), 918, 6, 4
            )
            self.assertIsNotNone(lines_fit)
            self.assertIn("BRASILEÑA?", " ".join(lines_fit or []))

            # Clean pin-free dual satellite/continental plates + smart island zoom selection
            self.assertEqual(_select_atlas_zooms(0.04, "island", False), (4, 13))
            self.assertEqual(_select_atlas_zooms(0.25, "town", False), (4, 10))
            macro_p, detail_p, coords, px, py, mz, dz = build_atlas_dual_plates(
                "Isla de Trindade, Brasil",
                tmp_path / "macro.jpg",
                tmp_path / "detail.jpg",
                cfg_atlas,
                allow_network=False,
            )
            self.assertTrue(macro_p.exists() and detail_p.exists())
            self.assertIsNone(coords)
            self.assertAlmostEqual(px, 0.5, places=2)
            self.assertAlmostEqual(py, 0.24, places=2)
            self.assertGreaterEqual(dz, mz)
            plate_path, _, _, _ = build_atlas_map_plate(
                "Coyame, Chihuahua", tmp_path / "plate.jpg", cfg_atlas, allow_network=False
            )
            self.assertTrue(plate_path.exists())

            # Bimodal B&W ink sketch/map detector blocks scanned diagrams & keeps real photos
            bw_sketch = Image.new("RGB", (200, 200), (252, 252, 252))
            for k in range(0, 200, 6):
                for y in range(200):
                    bw_sketch.putpixel((k, y), (10, 10, 10))
            self.assertTrue(_is_line_art_or_document_scan(bw_sketch))
            real_photo = Image.new("RGB", (200, 200), (110, 125, 140))
            self.assertFalse(_is_line_art_or_document_scan(real_photo))

            # Prepare Remotion props bundle (full-bleed Scene 1 + PiP Scene 2 + Comparison Scene 3)
            audio1 = tmp_path / "a1.mp3"
            audio1.write_bytes(b"ID3-fake-audio")
            img1 = tmp_path / "s1.jpg"
            Image.new("RGB", (360, 640), (30, 50, 70)).save(img1)
            thumb = tmp_path / "thumb.jpg"
            Image.new("RGB", (360, 640), (90, 40, 20)).save(thumb)

            script_data = {
                "topic": "El OVNI de Coyame",
                "titulo": "El Enigma de Coyame",
                "ubicacion_lugar": "Coyame, Chihuahua",
                "ubicacion_etiqueta": "COYAME, CHIHUAHUA",
                "comparativa": {
                    "titulo_izq": "ARCHIVO OFICIAL",
                    "texto_izq": "Sin reporte aéreo confirmado.",
                    "titulo_der": "RELATO LOCAL",
                    "texto_der": "Testimonios persistentes desde 1974.",
                },
            }
            scene_assets = [
                {
                    "index": 1,
                    "headline": "COYAME",
                    "subtitle": "¿Qué cayó en 1974?",
                    "audio_path": audio1,
                    "duration": 3.0,
                    "timings": fallback_word_timings("Algo cruzó el cielo nocturno de Chihuahua.", 3.0),
                    "media_path": img1,
                    "is_full_bleed_hook": True,
                    "is_comparison": False,
                },
                {
                    "index": 2,
                    "headline": "DESIERTO",
                    "subtitle": "Agosto de 1974",
                    "audio_path": audio1,
                    "duration": 3.0,
                    "timings": fallback_word_timings("En el desierto cerca de Coyame surgieron reportes.", 3.0),
                    "media_path": img1,
                    "is_full_bleed_hook": False,
                    "is_comparison": False,
                },
                {
                    "index": 3,
                    "headline": "BALANCE",
                    "subtitle": "",
                    "audio_path": audio1,
                    "duration": 3.0,
                    "timings": fallback_word_timings("La evidencia oficial y la leyenda siguen chocando.", 3.0),
                    "media_path": None,
                    "is_full_bleed_hook": False,
                    "is_comparison": True,
                },
            ]
            props_path, props, total_sec = prepare_remotion_atlas_bundle(
                script_data, scene_assets, thumb, cfg_atlas, allow_network=False
            )
            self.assertTrue(props_path.exists())
            self.assertEqual(len(props["scenes"]), 3)
            self.assertTrue(props["scenes"][0]["isFullBleedHook"])
            self.assertFalse(props["scenes"][1]["isFullBleedHook"])
            self.assertTrue(props["scenes"][2]["isComparisonCard"])
            self.assertTrue(len(props["scenes"][0]["captions"]) >= 1)
            self.assertEqual(props["coverImageSrc"], "run/cover.jpg")
            self.assertEqual(props["visualStyle"], "atlas")
            self.assertEqual(props["macroMapPlateSrc"], "run/atlas_map_macro.jpg")
            self.assertEqual(props["mapPlateSrc"], "run/atlas_map_detail.jpg")
            self.assertGreater(total_sec, 10.0)

            # Non-atlas ('real' + 'mistico') bundle skips dual map plates & detects landscape .orig.jpg
            img1.with_suffix(".orig.jpg").write_bytes(img1.read_bytes())
            cfg_real = Config(
                base_dir=tmp_path,
                assets_music_dir=tmp_path / "no_music",
                visual_style="real",
                narrative_tone="mistico",
                render_engine="auto",
                width=360,
                height=640,
                fps=24,
            )
            _, props_real, _ = prepare_remotion_bundle(
                script_data, scene_assets, thumb, cfg_real, allow_network=False
            )
            self.assertEqual(props_real["visualStyle"], "cinematic")
            self.assertEqual(props_real["narrativeTone"], "mistico")
            self.assertEqual(props_real["mapPlateSrc"], "")
            self.assertTrue(props_real["scenes"][1]["isLandscapePhoto"])

            # Mocked CLI render produces final video + preview cleanly
            out_mp4 = tmp_path / "output" / "video.mp4"

            def fake_remotion_run(cmd, cwd=None, stdout=None, stderr=None, text=None):
                out_mp4.write_bytes(b"0" * 60_000)
                return mock.MagicMock(returncode=0, stdout="Rendered AtlasDocumentary")

            with (
                mock.patch("src.remotion_bridge.prepare_remotion_atlas_bundle", return_value=(props_path, props, total_sec)),
                mock.patch("src.remotion_bridge.subprocess.run", side_effect=fake_remotion_run),
                mock.patch("src.remotion_bridge.get_audio_duration", return_value=11.25),
            ):
                vid, prev, dur = render_atlas_with_remotion(script_data, scene_assets, thumb, out_mp4, cfg_atlas)
            self.assertTrue(vid.exists())
            self.assertTrue(prev.exists())
            self.assertAlmostEqual(dur, 11.25, places=2)

    def test_gemini_tts_interactions_and_classic_cascade(self) -> None:
        """Gemini 3.8 Interactions TTS uses Alnilam + speech_metadata, and cascades cleanly to 2.5 classic."""
        import wave as _wave
        from src.tts_engine import _synthesize_gemini_tts

        buf = io.BytesIO()
        with _wave.open(buf, "wb") as wf:
            wf.setnchannels(1)
            wf.setsampwidth(2)
            wf.setframerate(24000)
            wf.writeframes(b"\x00\x00" * 24000)
        wav_b64 = base64.b64encode(buf.getvalue()).decode("ascii")
        pcm_b64 = base64.b64encode(b"\x00\x00" * 24000).decode("ascii")

        with tempfile.TemporaryDirectory() as tmp:
            cfg = Config(gemini_api_key="AIzaTest", narrative_tone="mistico")
            seen_urls: list[str] = []
            seen_payloads: list[dict] = []

            def fake_post_interactions(url, headers=None, json=None, timeout=150):
                seen_urls.append(url)
                seen_payloads.append(json or {})
                resp = mock.MagicMock(status_code=200, text="ok")
                resp.json.return_value = {
                    "steps": [
                        {"type": "model_output", "content": [{"type": "audio", "data": wav_b64}]}
                    ]
                }
                return resp

            out1 = Path(tmp) / "t1.mp3"
            with mock.patch("src.tts_engine.requests.post", side_effect=fake_post_interactions):
                dur1, _ = _synthesize_gemini_tts("En el bosque nocturno apareció una luz.", out1, cfg)
            self.assertTrue(out1.exists())
            self.assertGreater(dur1, 0.5)
            self.assertIn("/v1beta/interactions", seen_urls[0])
            self.assertEqual(seen_payloads[0]["model"], "gemini-3.8-flash-tts")
            self.assertEqual(seen_payloads[0]["generation_config"]["speech_config"][0]["voice"], "Alnilam")

            # Cascade test: 3.8 Flash & 3.8 Lite return 404 -> falls back cleanly to 2.5 classic (no systemInstruction)
            classic_payloads: list[dict] = []

            def fake_post_cascade(url, headers=None, json=None, timeout=150):
                if "/interactions" in url:
                    return mock.MagicMock(status_code=404, text="model not found")
                classic_payloads.append(json or {})
                resp = mock.MagicMock(status_code=200, text="ok")
                resp.json.return_value = {
                    "candidates": [{"content": {"parts": [{"inlineData": {"data": pcm_b64}}]}}]
                }
                return resp

            out2 = Path(tmp) / "t2.mp3"
            with mock.patch("src.tts_engine.requests.post", side_effect=fake_post_cascade):
                dur2, _ = _synthesize_gemini_tts("El radar registró el objeto a las tres.", out2, cfg)
            self.assertTrue(out2.exists())
            self.assertGreater(dur2, 0.5)
            self.assertEqual(len(classic_payloads), 1)
            self.assertNotIn("systemInstruction", classic_payloads[0])
            self.assertEqual(
                classic_payloads[0]["generationConfig"]["speechConfig"]["voiceConfig"]["prebuiltVoiceConfig"]["voiceName"],
                "Alnilam",
            )

    def test_mistico_script_focuses_on_myth_and_cultural_functions_without_skepticism(self) -> None:
        """Mistico mode focuses on myth narration, origin, and political/religious/social functions (no debunking)."""
        captured_research: list[str] = []
        captured_script_prompts: list[str] = []

        def fake_post(url, headers=None, json=None, timeout=45):
            captured_research.append(json["contents"][0]["parts"][0]["text"])
            resp = mock.MagicMock(status_code=200)
            resp.json.return_value = {
                "candidates": [{
                    "content": {
                        "parts": [{
                            "text": (
                                "El Popol Vuh de los mayas k'iche' relata el descenso de Hunahpú e Ixbalanqué a Xibalbá. "
                                "El mito legitimaba el poder sagrado de los gobernantes y explicaba el ciclo agrícola y solar.\n"
                                "ENTIDADES_ARCHIVO: Popol Vuh | Q'umarkaj | Chichicastenango"
                            )
                        }]
                    },
                    "groundingMetadata": {"groundingChunks": [{"web": {"title": "Popol Vuh"}}]},
                }]
            }
            return resp

        def fake_llm_json(prompt, config, prefer_gemini=True, temperature=0.35):
            captured_script_prompts.append(prompt)
            return {
                "titulo": "Hunahpú e Ixbalanqué contra Xibalbá",
                "tipo_bioma": "ruins",
                "entorno_visual": "ancient Maya jungle temple in Guatemala",
                "ubicacion_lugar": "Q'umarkaj, Guatemala",
                "ubicacion_etiqueta": "QUICHÉ, GUATEMALA",
                "pregunta_gancho": "¿Por qué desafiaron al inframundo?",
                "epoca_o_dato": "POPOL VUH · MAYA K'ICHE'",
                "pregunta_debate": "¿Qué símbolo del mito te parece más poderoso?",
                "comparativa": {
                    "titulo_izq": "ORIGEN Y RELATO",
                    "texto_izq": "Tradición maya k'iche' del Popol Vuh.",
                    "titulo_der": "FUNCIÓN CULTURAL",
                    "texto_der": "Legitimación política, ritual y ciclo solar.",
                },
                "escenas": [
                    {
                        "narracion": f"Escena mítica {i + 1} sobre los Héroes Gemelos en Xibalbá.",
                        "prompt_imagen": "Ancient Maya hero twins torchlight underworld cavern",
                        "prompt_veo": "",
                        "search_query": "Popol Vuh",
                        "capitulo": "EL DESCENSO",
                        "pie_foto": "",
                        "ubicacion_mapa": "Q'umarkaj, Guatemala" if i == 0 else "",
                    }
                    for i in range(config.num_scenes)
                ],
            }

        # 1) Long format: includes deep political/religious/social functions
        cfg_long = Config(gemini_api_key="AIzaTest", video_format="long", narrative_tone="mistico", num_scenes=4)
        with (
            mock.patch("src.script_gen.requests.post", side_effect=fake_post),
            mock.patch("src.script_gen.call_llm_json", side_effect=fake_llm_json),
        ):
            data = create_script_v2("Hunahpú e Ixbalanqué contra Xibalbá", cfg_long)

        self.assertEqual(data["narrative_tone"], "mistico")
        self.assertEqual(len(captured_research), 1)
        self.assertIn("RELIGIOSAS", captured_research[0])
        self.assertIn("POLÍTICAS", captured_research[0])
        self.assertIn("SOCIALES", captured_research[0])
        self.assertNotIn("Explicación científica/escéptica", captured_research[0])

        self.assertEqual(len(captured_script_prompts), 1)
        sp_long = captured_script_prompts[0]
        self.assertIn("PROHIBICIÓN ABSOLUTA DE ESCEPTICISMO EN MODO MÍSTICO", sp_long)
        self.assertIn("FUNCIONES POLÍTICAS, RELIGIOSAS Y SOCIALES", sp_long)
        self.assertIn("ORIGEN Y RELATO", sp_long)
        self.assertIn("FUNCIÓN CULTURAL", sp_long)
        self.assertNotIn("EVIDENCIA / CIENCIA", sp_long)

        # 2) Short format: focuses cleanly on Gancho -> Relato -> Legado y cierre (no deep cultural analysis)
        captured_research.clear()
        captured_script_prompts.clear()
        cfg_short = Config(gemini_api_key="AIzaTest", video_format="short", narrative_tone="mistico", num_scenes=4)
        with (
            mock.patch("src.script_gen.requests.post", side_effect=fake_post),
            mock.patch("src.script_gen.call_llm_json", side_effect=fake_llm_json),
        ):
            create_script_v2("Hunahpú e Ixbalanqué contra Xibalbá", cfg_short)

        sp_short = captured_script_prompts[0]
        self.assertIn("MODO MÍSTICO CORTO — GANCHO, RELATO Y LEGADO", sp_short)
        self.assertIn("PROHIBICIÓN ABSOLUTA DE ESCEPTICISMO EN MODO MÍSTICO", sp_short)
        self.assertNotIn("FUNCIONES POLÍTICAS, RELIGIOSAS Y SOCIALES", sp_short)

    def test_auto_director_classifies_grounded_archetypes_and_visual_bible(self) -> None:
        """Auto-Director runs neutral research, classifies into 5 closed archetypes (temp 0.1), and sets biblia_visual."""
        from src.script_gen import ARCHETYPE_LABELS

        research_prompts: list[str] = []
        llm_calls: list[tuple[float, str]] = []

        def fake_post(url, headers=None, json=None, timeout=45):
            research_prompts.append(json["contents"][0]["parts"][0]["text"])
            resp = mock.MagicMock(status_code=200)
            resp.json.return_value = {
                "candidates": [{
                    "content": {
                        "parts": [{
                            "text": (
                                "En julio de 1518 en Estrasburgo ocurrió un evento histórico documentado donde decenas "
                                "de personas bailaron sin parar durante días por estrés colectivo y crisis social.\n"
                                "ENTIDADES_ARCHIVO: Estrasburgo | Catedral de Estrasburgo"
                            )
                        }]
                    },
                    "groundingMetadata": {"groundingChunks": [{"web": {"title": "Strasbourg 1518"}}]},
                }]
            }
            return resp

        def fake_llm_json(prompt, config, prefer_gemini=True, temperature=0.35):
            llm_calls.append((temperature, prompt))
            if "ARQUETIPOS PERMITIDOS" in prompt:
                return {"arquetipo": "cronica", "razon": "Suceso histórico real documentado en 1518"}
            return {
                "titulo": "El verano en que Estrasburgo no pudo dejar de bailar",
                "tipo_bioma": "medieval",
                "entorno_visual": "16th century Strasbourg medieval plaza",
                "biblia_visual": "1518 Strasbourg twilight cobblestone, warm torchlight and slate blue shadows, 35mm grain",
                "ubicacion_lugar": "Strasbourg, France",
                "ubicacion_etiqueta": "ESTRASBURGO, FRANCIA",
                "pregunta_gancho": "¿Por qué bailaron sin parar en 1518?",
                "epoca_o_dato": "JULIO DE 1518",
                "pregunta_debate": "¿Crees que el estrés extremo puede quebrar a toda una ciudad?",
                "comparativa": {
                    "titulo_izq": "LO QUE OCURRIÓ",
                    "texto_izq": "Decenas bailaron sin control en 1518.",
                    "titulo_der": "EL GIRO HISTÓRICO",
                    "texto_der": "Crisis extrema y presión social colectiva.",
                },
                "escenas": [
                    {
                        "narracion": f"Escena histórica {i + 1} sobre Estrasburgo en 1518.",
                        "prompt_imagen": "Medieval Strasbourg square at dusk",
                        "prompt_veo": "",
                        "search_query": "Strasbourg",
                        "capitulo": "EL ESTALLIDO",
                        "pie_foto": "",
                        "ubicacion_mapa": "Strasbourg, France" if i == 0 else "",
                    }
                    for i in range(config.num_scenes)
                ],
            }

        cfg_auto = Config(gemini_api_key="AIzaTest", video_format="short", narrative_tone="auto", num_scenes=4)
        with (
            mock.patch("src.script_gen.requests.post", side_effect=fake_post),
            mock.patch("src.script_gen.call_llm_json", side_effect=fake_llm_json),
        ):
            data = create_script_v2("La Plaga del Baile de 1518 en Estrasburgo", cfg_auto)

        self.assertEqual(len(research_prompts), 1)
        self.assertIn("NEUTRAL", research_prompts[0])
        self.assertEqual(data["narrative_archetype"], "cronica")
        self.assertEqual(data["archetype_label"], ARCHETYPE_LABELS["cronica"])
        self.assertEqual(data["narrative_tone"], "tecnico")
        self.assertIn("1518 Strasbourg", data["biblia_visual"])
        # Classifier ran at low temperature 0.1; script prompt contains A+C + Hook 3s + Variable Pacing
        self.assertAlmostEqual(llm_calls[0][0], 0.1, places=2)
        script_prompt = llm_calls[1][1]
        self.assertIn("BITÁCORA MINUTO A MINUTO", script_prompt)
        self.assertIn("REGLA DE LOS PRIMEROS 3–5 SEGUNDOS", script_prompt)
        self.assertIn("RITMO VARIABLE DE ESCENAS", script_prompt)
        self.assertIn("biblia_visual", script_prompt)

    def test_dual_backend_switch_routes_vertex_and_reverts_to_aistudio(self) -> None:
        """GOOGLE_AI_BACKEND='vertex' routes script, TTS Alnilam, and Imagen 3 to GCP; 'aistudio' reverts cleanly."""
        import wave as _wave
        from src.tts_engine import _synthesize_gemini_tts
        from src.vertex_ai import is_vertex_active, vertex_synthesize_tts

        fake_sa = '{"type":"service_account","project_id":"demo-gcp-123","client_email":"bot@demo.iam.gserviceaccount.com"}'
        cfg_vtx = Config(google_ai_backend="vertex", gcp_sa_json=fake_sa, gemini_api_key="AIzaShouldNotBeUsed")
        cfg_ais = Config(google_ai_backend="aistudio", gcp_sa_json=fake_sa, gemini_api_key="AIzaStudioActive")
        cfg_missing = Config(google_ai_backend="vertex", gcp_sa_json="", gemini_api_key="AIzaFallback")

        self.assertTrue(is_vertex_active(cfg_vtx))
        self.assertFalse(is_vertex_active(cfg_ais))
        self.assertFalse(is_vertex_active(cfg_missing))
        self.assertIn("Vertex TTS (Alnilam", cfg_vtx.voice_profile_label)
        self.assertIn("Gemini TTS (Alnilam", cfg_ais.voice_profile_label)

        # 1) Vertex Cloud TTS fallback uses Chirp3-HD-Alnilam + Bearer token (zero AI Studio calls)
        buf = io.BytesIO()
        with _wave.open(buf, "wb") as wf:
            wf.setnchannels(1)
            wf.setsampwidth(2)
            wf.setframerate(24000)
            wf.writeframes(b"\x00\x00" * 24000)
        wav_b64 = base64.b64encode(buf.getvalue()).decode("ascii")

        seen_vtx_urls: list[str] = []

        def fake_vtx_tts_post(url, headers=None, json=None, timeout=120):
            seen_vtx_urls.append(url)
            if "texttospeech.googleapis.com" in url:
                resp = mock.MagicMock(status_code=200, ok=True, text="ok")
                resp.json.return_value = {"audioContent": wav_b64}
                return resp
            return mock.MagicMock(status_code=404, ok=False, text="not enabled")

        with (
            mock.patch("src.vertex_ai.get_vertex_auth", return_value=("ya29.fake_token", "demo-gcp-123")),
            mock.patch("src.vertex_ai.requests.post", side_effect=fake_vtx_tts_post),
        ):
            audio_bytes, tts_lbl = vertex_synthesize_tts("Relato nocturno de prueba.", "Narra:", cfg_vtx)
            self.assertTrue(audio_bytes.startswith(b"RIFF"))
            self.assertIn("Chirp3-HD-Alnilam", tts_lbl)
            self.assertTrue(any("texttospeech.googleapis.com" in u for u in seen_vtx_urls))
            self.assertFalse(any("generativelanguage.googleapis.com" in u for u in seen_vtx_urls))

            with tempfile.TemporaryDirectory() as tmp:
                out_mp3 = Path(tmp) / "vtx.mp3"
                dur, _ = _synthesize_gemini_tts("Relato nocturno de prueba.", out_mp3, cfg_vtx)
                self.assertTrue(out_mp3.exists())
                self.assertGreater(dur, 0.5)

        # 2) Vertex Imagen 3 image generation routes through aiplatform :predict
        png_buf = io.BytesIO()
        Image.new("RGB", (64, 64), (20, 40, 70)).save(png_buf, format="PNG")
        img_b64 = base64.b64encode(png_buf.getvalue()).decode("ascii")

        def fake_vtx_img_post(url, headers=None, json=None, timeout=90):
            self.assertIn("aiplatform.googleapis.com", url)
            self.assertIn(":predict", url)
            resp = mock.MagicMock(status_code=200, ok=True, text="ok")
            resp.json.return_value = {"predictions": [{"bytesBase64Encoded": img_b64}]}
            return resp

        state = VisualRunState()
        with (
            mock.patch("src.vertex_ai.get_vertex_auth", return_value=("ya29.fake_token", "demo-gcp-123")),
            mock.patch("src.vertex_ai.requests.post", side_effect=fake_vtx_img_post),
        ):
            img, lbl = _fetch_gemini_image("Ancient Maya temple at dusk", cfg_vtx, state, biome="ruins")
        self.assertIsNotNone(img)
        self.assertIn("Vertex Imagen 3", lbl)
        self.assertEqual(state.google_image_calls, 1)

    def test_video_catalog_tracks_pending_partial_and_published_videos(self) -> None:
        """Video catalog DB records 90-day generated videos and updates per-platform publish status."""
        from src.video_catalog import (
            list_pending_videos,
            load_video_catalog,
            record_generated_video,
            record_published_video,
        )

        with tempfile.TemporaryDirectory() as tmp:
            state_dir = Path(tmp) / "state"
            meta = {
                "titulo": "Hunahpú e Ixbalanqué contra Xibalbá",
                "topic": "Los Héroes Gemelos del Popol Vuh",
                "video_format": "short",
                "visual_style": "cinematic",
                "narrative_tone": "mistico",
                "archetype_label": "📜 Mito / Leyenda inmersiva",
                "duration_seconds": 105.4,
                "google_ai_backend": "vertex",
            }
            record_generated_video(state_dir, meta, run_id="123456789", retention_days=90)
            pending = list_pending_videos(state_dir)
            self.assertEqual(len(pending), 1)
            self.assertEqual(pending[0]["status"], "pending")
            self.assertEqual(pending[0]["run_id"], "123456789")

            # Publish to FB & TikTok -> partial (still shows up in /pendientes for YouTube!)
            record_published_video(
                state_dir,
                "123456789",
                {
                    "facebook": "OK: https://fb.com/v/1",
                    "tiktok": "OK: TikTok OK (inbox)",
                    "youtube": "ERROR: token expired",
                },
            )
            pending_after = list_pending_videos(state_dir)
            self.assertEqual(len(pending_after), 1)
            self.assertEqual(pending_after[0]["status"], "partial")
            self.assertTrue(pending_after[0]["published"]["facebook"].startswith("https://"))
            self.assertEqual(pending_after[0]["published"]["youtube"], "")

            # Now publish to YouTube -> fully published (leaves pending list!)
            record_published_video(
                state_dir,
                "123456789",
                {"youtube": "OK: https://youtube.com/shorts/abc"},
            )
            self.assertEqual(list_pending_videos(state_dir), [])
            all_rows = load_video_catalog(state_dir)
            self.assertEqual(all_rows[0]["status"], "published")

            # Sync existing GitHub artifacts: imports new live video-bundle-999, skips expired & existing 123456789
            import zipfile as _zipfile
            from src.video_catalog import sync_existing_github_artifacts

            zbuf = io.BytesIO()
            with _zipfile.ZipFile(zbuf, "w") as zf:
                zf.writestr(
                    "metadata.json",
                    '{"titulo":"El Barco Mary Celeste","video_format":"short","visual_style":"atlas","duration_seconds":92.0}',
                )
            zip_bytes = zbuf.getvalue()

            def fake_get(url, headers=None, timeout=45):
                if "/actions/artifacts" in url:
                    r = mock.MagicMock(status_code=200, ok=True)
                    r.json.return_value = {
                        "artifacts": [
                            {
                                "name": "video-bundle-999",
                                "expired": False,
                                "created_at": "2026-12-09T10:00:00Z",
                                "expires_at": "2099-12-16T10:00:00Z",
                                "archive_download_url": "https://api.github.com/download/999",
                            },
                            {
                                "name": "video-bundle-123456789",
                                "expired": False,
                                "created_at": "2026-12-08T10:00:00Z",
                                "expires_at": "2099-12-15T10:00:00Z",
                                "archive_download_url": "https://api.github.com/download/123",
                            },
                            {
                                "name": "video-bundle-old",
                                "expired": True,
                                "created_at": "2026-11-01T10:00:00Z",
                                "expires_at": "2026-11-08T10:00:00Z",
                                "archive_download_url": "https://api.github.com/download/old",
                            },
                        ]
                    }
                    return r
                r = mock.MagicMock(status_code=200, ok=True, content=zip_bytes)
                return r

            with mock.patch("src.video_catalog.requests.get", side_effect=fake_get):
                imp, skp = sync_existing_github_artifacts(state_dir, "user/bot-paranormalV2", "ghp_fake")
            self.assertEqual(imp, 1)
            self.assertEqual(skp, 1)
            pending_sync = list_pending_videos(state_dir)
            self.assertEqual(len(pending_sync), 1)
            self.assertEqual(pending_sync[0]["run_id"], "999")
            self.assertEqual(pending_sync[0]["titulo"], "El Barco Mary Celeste")

    def test_main_subject_lock_copyright_ai_recreation_waveform_sync_and_instagram_suite(self) -> None:
        """Verify Virgen de Guadalupe main subject lock, copyright AI recreation, waveform/Whisper sync, and IG/Post/Story suite."""
        import math as _math
        import struct as _struct
        import wave as _wave
        from src.branding import generate_feed_post_card, generate_story_card
        from src.publishers import get_social_post_caption
        from src.tts_engine import _align_words_via_groq_whisper, align_words_by_waveform
        from src.visuals_v2 import _select_contextual_wiki_queries, _validate_and_download_wiki_imageinfo

        # 1) Main Subject Guarantee + Context Gate:
        # Scene 1 introduces Virgen de Guadalupe -> selects primary_subject;
        # Scene 4 talks purely about emotion/prayer without mentioning 'Fray Juan de Zumárraga' -> does NOT pull Zumárraga!
        st = VisualRunState()
        q1, is_prim1 = _select_contextual_wiki_queries(
            {"narracion": "En el cerro del Tepeyac quedó grabada una imagen imposible.", "search_query": ""},
            0,
            "Nuestra Señora de Guadalupe",
            ["Nuestra Señora de Guadalupe", "Juan de Zumárraga"],
            st,
        )
        self.assertTrue(is_prim1)
        self.assertEqual(q1[0], "Nuestra Señora de Guadalupe")
        st.primary_subject_shown = True
        st.used_archive_entities.add("nuestra senora de guadalupe")

        q_unrelated, _ = _select_contextual_wiki_queries(
            {"narracion": "Miles caminaron en silencio bajo la lluvia fría del amanecer.", "search_query": ""},
            3,
            "Nuestra Señora de Guadalupe",
            ["Nuestra Señora de Guadalupe", "Juan de Zumárraga"],
            st,
        )
        self.assertEqual(q_unrelated, [])

        # 2) Copyright-safe AI Reference Capture + Rose/Flower description NOT rejected on primary subject!
        copyrighted_pages = {
            "1": {
                "title": "Archivo:Tilma_moderna.jpg",
                "imageinfo": [{
                    "mime": "image/jpeg",
                    "width": 900,
                    "height": 1200,
                    "extmetadata": {
                        "LicenseShortName": {"value": "Copyrighted / Fair use"},
                        "ObjectName": {"value": "Tilma del Tepeyac"},
                        "ImageDescription": {"value": "<p>Imagen rodeada de rosas y estrellas doradas</p>"},
                    },
                }],
            }
        }
        img_cp, _ = _validate_and_download_wiki_imageinfo(
            copyrighted_pages, {"rose", "roses", "flowers"}, st, "Wiki", relax_biome_for_primary=True
        )
        self.assertIsNone(img_cp)
        self.assertIn("Tilma del Tepeyac", st.last_copyright_reference)
        self.assertIn("rosas", st.last_copyright_reference)

        # 3) Waveform energy & pause alignment + Whisper forced alignment
        with tempfile.TemporaryDirectory() as tmp:
            tmp_p = Path(tmp)
            wav_p = tmp_p / "bursts.wav"
            sr = 16000
            # 0.40s leading silence + 0.60s burst 1 + 0.70s dramatic pause + 0.60s burst 2 + 0.20s tail = 2.50s
            samples: list[int] = []
            for i in range(int(2.5 * sr)):
                t = i / sr
                if (0.40 <= t <= 1.00) or (1.70 <= t <= 2.30):
                    val = int(14000 * _math.sin(2 * _math.pi * 220 * t))
                else:
                    val = 0
                samples.append(val)
            with _wave.open(str(wav_p), "wb") as wf:
                wf.setnchannels(1)
                wf.setsampwidth(2)
                wf.setframerate(sr)
                wf.writeframes(_struct.pack(f"<{len(samples)}h", *samples))

            aligned = align_words_by_waveform("Primera frase corta. Segunda frase final.", wav_p, 2.5)
            self.assertEqual(len(aligned), 6)
            # First word starts near speech onset (~0.38s+), NOT at 0.0s!
            self.assertGreaterEqual(aligned[0].start, 0.35)
            # Second burst ("Segunda") begins after the 0.70s middle pause (>1.0s)!
            self.assertGreaterEqual(aligned[3].end, 1.55)

            # Mocked Groq Whisper word-level alignment preserves exact script spelling & Whisper timestamps
            fake_w_resp = mock.MagicMock(status_code=200, ok=True)
            fake_w_resp.json.return_value = {
                "words": [
                    {"word": "Primera", "start": 0.42, "end": 0.68},
                    {"word": "frase", "start": 0.69, "end": 0.98},
                    {"word": "final", "start": 1.72, "end": 2.25},
                ]
            }
            with mock.patch("src.tts_engine.requests.post", return_value=fake_w_resp):
                w_aligned = _align_words_via_groq_whisper("Primera frase final.", wav_p, 2.5, "gsk_test")
            self.assertIsNotNone(w_aligned)
            assert w_aligned is not None
            self.assertAlmostEqual(w_aligned[0].start, 0.42, places=2)
            self.assertEqual(w_aligned[2].text, "final.")
            self.assertAlmostEqual(w_aligned[2].start, 1.72, places=2)

            # 4) Branding Post (4:5) & Story (9:16) cards + Instagram/Posts/Stories platform routing
            src_im = tmp_p / "base.jpg"
            Image.new("RGB", (800, 1200), (24, 38, 66)).save(src_im)
            cfg_ig = Config(ig_user_id="17841400001", fb_page_id="12345", tiktok_access_token="tok_tt")
            post_card = generate_feed_post_card(src_im, "¿Qué oculta el ayate original?", tmp_p / "post_card.jpg", cfg_ig)
            story_card = generate_story_card(src_im, "El detalle microscópico que nadie explicó", "El Ayate", tmp_p / "story.jpg", cfg_ig)
            self.assertTrue(post_card.exists())
            self.assertTrue(story_card.exists())
            with Image.open(post_card) as pim:
                self.assertEqual(pim.size, (1080, 1350))
            with Image.open(story_card) as sim:
                self.assertEqual(sim.size, (1080, 1920))

            self.assertEqual(resolve_platforms("all", cfg_ig), ["youtube", "facebook", "tiktok", "instagram"])
            self.assertEqual(resolve_platforms("posts", cfg_ig), ["post_instagram", "post_facebook", "post_tiktok"])
            self.assertEqual(resolve_platforms("stories", cfg_ig), ["story_instagram", "story_facebook", "story_tiktok"])

            meta_social = {
                "titulo": "El Misterio del Tepeyac",
                "pregunta_debate": "¿Símbolo o milagro?",
                "social_posts": {
                    "extracto": "En diciembre de 1531 algo quedó impreso en fibras de maguey... Mira el video completo.",
                    "historia_completa": "Historia completa detallada de principio a fin.",
                },
                "plataformas": {"instagram": {"hashtags": ["#document_ai", "#historia"]}},
            }
            cap_ext = get_social_post_caption(meta_social, mode="extracto", platform="instagram")
            cap_full = get_social_post_caption(meta_social, mode="completo", platform="facebook")
            self.assertIn("fibras de maguey", cap_ext)
            self.assertIn("Historia completa detallada", cap_full)

    def test_vertex_full_auto_create_script_through_call_llm_json(self) -> None:
        import json as _json

        cfg_vtx = Config(
            google_ai_backend="vertex",
            gcp_sa_json='{"type":"service_account","project_id":"demo","client_email":"a@b.c","private_key":"k"}',
            narrative_tone="auto",
            visual_style="auto",
            video_format="short",
            num_scenes=4,
        )
        vertex_replies = [
            (
                "Ryker Webb desapareció el 3 de junio de 2022 en Bull Lake, Montana, y fue hallado con vida dos días después.\n"
                "SUJETO_VISUAL_PRINCIPAL: Bull Lake (Montana)\n"
                "ENTIDADES_ARCHIVO: Ryker Webb | Lincoln County Sheriff's Office | Bull Lake (Montana)",
                ["Lincoln County Sheriff", "AP News"],
                "gemini-3.5-flash-lite@global",
            ),
            (
                _json.dumps({"arquetipo": "expediente", "estilo_visual": "atlas", "razon": "Búsqueda geográfica en bosque de Montana"}),
                [],
                "gemini-2.5-flash@us-central1",
            ),
            (
                _json.dumps({
                    "titulo": "48 Horas en el Bosque de Montana",
                    "sujeto_visual_principal": "Bull Lake (Montana)",
                    "tipo_bioma": "forest",
                    "entorno_visual": "dense rainy Montana pine forest",
                    "ubicacion_lugar": "Bull Lake, Montana",
                    "ubicacion_etiqueta": "BULL LAKE, MONTANA",
                    "escenas": [
                        {"narracion": f"Escena real verificada {i} sobre la búsqueda en Bull Lake.", "prompt_imagen": "dense pine forest"}
                        for i in range(1, 5)
                    ],
                }),
                [],
                "gemini-2.5-flash@us-central1",
            ),
        ]
        with (
            mock.patch("src.script_gen.is_vertex_active", return_value=True),
            mock.patch("src.script_gen.vertex_generate_text", side_effect=vertex_replies) as vtx_mock,
        ):
            script = create_script_v2(
                "El caso de Ryker Webb, un niño de 3 años que desapareció el 3 de junio de 2022 en la zona de Bull Lake, Montana",
                cfg_vtx,
            )
        self.assertEqual(vtx_mock.call_count, 3)
        self.assertEqual(script["narrative_archetype"], "expediente")
        self.assertEqual(script["script_style"], "in_media_res")
        self.assertEqual(script["visual_style"], "atlas")
        self.assertEqual(len(script["escenas"]), 4)


if __name__ == "__main__":
    unittest.main()
