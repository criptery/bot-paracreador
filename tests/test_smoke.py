"""Automated smoke & invariant tests for bot-paranormalV2 ('best of Rust in Python')."""

from __future__ import annotations

import datetime
import importlib
import py_compile
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch

from src import atlas_gfx, daily_ideas, publish_queue, schemas, script_gen, visuals_v2
from src.config import Config

ROOT_DIR = Path(__file__).resolve().parent.parent


class SmokeTests(unittest.TestCase):
    def test_all_src_modules_compile_and_import(self) -> None:
        src_dir = ROOT_DIR / "src"
        py_files = sorted(p for p in src_dir.rglob("*.py") if "__pycache__" not in p.parts)
        self.assertGreaterEqual(len(py_files), 15)
        for py_file in py_files:
            py_compile.compile(str(py_file), doraise=True)
            rel = py_file.relative_to(ROOT_DIR).with_suffix("")
            mod_name = ".".join(rel.parts)
            if mod_name.endswith(".__init__"):
                mod_name = mod_name[: -len(".__init__")]
            importlib.import_module(mod_name)

    def test_pydantic_schemas_validation(self) -> None:
        if not schemas.PYDANTIC_AVAILABLE:
            self.skipTest("pydantic no instalado en este entorno")

        valid_script = {
            "topic": "Paso Dyatlov (1959)",
            "titulo": "El misterio del Paso Dyatlov",
            "video_format": "long",
            "visual_style": "cinematic",
            "narrative_tone": "tecnico",
            "escenas": [{"index": 1, "narracion": "Febrero de 1959 en los Urales."}],
        }
        out = schemas.validate_script_data(valid_script)
        self.assertEqual(out["video_format"], "long")

        with self.assertRaises(Exception):
            schemas.validate_script_data({**valid_script, "video_format": "invalid_fmt"})

        valid_q = {
            "id": "123:video",
            "run_id": "123",
            "title": "Test",
            "step": "video",
            "platforms": "all",
            "due_at": "2026-12-26T19:30:00Z",
            "status": "pending",
            "attempts": 0,
        }
        self.assertEqual(schemas.validate_queue_item(valid_q)["step"], "video")
        with self.assertRaises(Exception):
            schemas.validate_queue_item({**valid_q, "step": "bad_step"})

    def test_country_border_map_projection_offline(self) -> None:
        geojson_path = ROOT_DIR / "assets" / "geo" / "countries_110m.geojson"
        self.assertTrue(geojson_path.exists(), "Falta assets/geo/countries_110m.geojson")

        cases = [
            ("MX", "Coyame, Chihuahua", 29.46, -105.09, "short"),
            ("US", "Pascagoula, Mississippi", 30.36, -88.55, "short"),
            ("CM", "Lago Nyos, Camerún", 6.44, 10.30, "short"),
            ("RU", "Paso Dyatlov, Rusia", 61.75, 59.46, "long"),
            ("FR", "Estrasburgo, Francia", 48.57, 7.75, "short"),
        ]
        with tempfile.TemporaryDirectory(prefix="v2_map_test_") as td:
            for cc, place, lat, lon, vfmt in cases:
                cfg = Config(video_format=vfmt, visual_style="cinematic")
                fake_geo = {
                    "lat": lat,
                    "lon": lon,
                    "span": 0.5,
                    "ptype": "town",
                    "country_code": cc,
                    "country_name": cc,
                }
                out_img = Path(td) / f"map_{cc}.jpg"
                with patch.object(atlas_gfx, "geocode_location_full", return_value=fake_geo), patch.object(
                    atlas_gfx, "_fetch_viewport_map", return_value=None
                ):
                    path, meta = atlas_gfx.build_country_context_map(
                        place, place, out_img, cfg, epoca_o_dato="1959", allow_network=True, draw_static_overlays=False
                    )
                self.assertTrue(path.exists())
                self.assertTrue(meta["borderSvgPaths"], f"Sin fronteras SVG para {cc}")
                self.assertGreaterEqual(meta["pinX"], 0)
                self.assertLessEqual(meta["pinX"], cfg.width)
                self.assertGreaterEqual(meta["pinY"], 0)
                self.assertLessEqual(meta["pinY"], cfg.height)
                self.assertGreaterEqual(meta["arrowStartX"], 0)
                self.assertLessEqual(meta["arrowStartX"], cfg.width)
                self.assertGreaterEqual(meta["arrowStartY"], 0)
                self.assertLessEqual(meta["arrowStartY"], cfg.height)
                if schemas.PYDANTIC_AVAILABLE:
                    schemas.validate_country_map_meta(meta)

    def test_visual_run_state_thread_safety(self) -> None:
        state = visuals_v2.VisualRunState()

        def worker(i: int) -> None:
            for _ in range(50):
                state.record("Vertex Gemini Image")
                state.add_google_usage(image_call=True, usd=0.01)

        with ThreadPoolExecutor(max_workers=8) as pool:
            list(pool.map(worker, range(8)))

        self.assertEqual(state.source_counts.get("Vertex Gemini Image"), 400)
        self.assertEqual(state.google_image_calls, 400)
        self.assertAlmostEqual(state.estimated_google_usd, 4.0, places=4)

    def test_existing_editorial_and_queue_invariants(self) -> None:
        # Public-figure Wikipedia gating
        self.assertTrue(
            visuals_v2._is_relevant_wiki_article(
                {"title": "Clint Eastwood", "description": "American actor and film director"},
                "Clint Eastwood",
                "El accidente aéreo de Clint Eastwood (California, 1951)",
                is_primary_subject=True,
            )
        )
        self.assertFalse(
            visuals_v2._is_relevant_wiki_article(
                {"title": "Clint Eastwood", "description": "American actor and film director"},
                "Eastwood",
                "El misterio del Paso Dyatlov (1959)",
                is_primary_subject=False,
            )
        )
        # Hook formulas & trending focus
        self.assertGreaterEqual(len(script_gen.FOCUS_HOOK_FORMULAS), 6)
        self.assertTrue(daily_ideas._is_trending_focus("hoy"))
        self.assertFalse(daily_ideas._is_trending_focus("Clint Eastwood"))
        # Weekly calendar slots
        self.assertEqual(publish_queue.WEEKLY_FORMAT_WEEKDAYS["long"], (2, 5))
        self.assertEqual(publish_queue.WEEKLY_FORMAT_WEEKDAYS["micro"], (0, 3))
        self.assertEqual(publish_queue.WEEKLY_FORMAT_WEEKDAYS["short"], (1, 4, 6))
        p_tr = daily_ideas._build_ideas_prompt(3, focus="tendencias", target_format="short")
        self.assertIn(datetime.date.today().isoformat(), p_tr)

    def test_country_map_never_defaults_to_mexico_for_uk(self) -> None:
        cfg = Config(video_format="short", visual_style="cinematic")
        with tempfile.TemporaryDirectory(prefix="v2_map_uk_") as td:
            out_img = Path(td) / "map_uk.jpg"
            with patch.object(atlas_gfx, "geocode_location_full", return_value=None), patch.object(
                atlas_gfx, "_fetch_viewport_map", return_value=None
            ):
                path, meta = atlas_gfx.build_country_context_map(
                    "Burgh Marsh, Cumbria, Reino Unido",
                    "CUMBRIA, REINO UNIDO",
                    out_img,
                    cfg,
                    epoca_o_dato="23 DE MAYO DE 1964",
                    allow_network=True,
                )
            self.assertIsNotNone(path)
            self.assertTrue(meta["borderSvgPaths"])
            cname = str(meta["countryName"]).upper()
            self.assertIn(cname, {"REINO UNIDO", "UNITED KINGDOM"})
            self.assertNotIn("MEX", cname)

            out_unknown = Path(td) / "map_unknown.jpg"
            with patch.object(atlas_gfx, "geocode_location_full", return_value=None):
                path2, meta2 = atlas_gfx.build_country_context_map(
                    "Lugar Ficticio Inexistente XYZ",
                    "XYZ",
                    out_unknown,
                    cfg,
                    allow_network=True,
                )
            self.assertIsNone(path2)
            self.assertEqual(meta2, {})

    def test_wikipedia_rejects_kodak_black_homonym(self) -> None:
        self.assertFalse(
            visuals_v2._is_relevant_wiki_article(
                {"title": "Kodak Black", "description": "American rapper"},
                "Kodak",
                "La fotografía del astronauta de Solway (Cumbria, 1964)",
                is_primary_subject=False,
            )
        )
        self.assertTrue(
            visuals_v2._is_relevant_wiki_article(
                {"title": "Eastman Kodak", "description": "American photography company"},
                "Kodak",
                "La fotografía del astronauta de Solway (Cumbria, 1964)",
                is_primary_subject=False,
            )
        )

    def test_analytics_report_cross_reference_and_snapshot(self) -> None:
        from src import analytics_report

        catalog = [
            {
                "run_id": "101",
                "titulo": "El caso de Billy Meier",
                "topic": "Billy Meier fraude OVNI maquetas",
                "video_format": "short",
                "narrative_archetype": "expediente",
                "published": {"youtube": "https://youtube.com/shorts/abc12345678"},
            }
        ]
        yt = {
            "ok": True,
            "subscribers": 16,
            "channel_views": 4056,
            "items": [{"id": "abc12345678", "title": "El caso de Billy Meier", "views": 108, "likes": 12, "comments": 2}],
            "note": "",
        }
        ig = {
            "ok": True,
            "followers": 25,
            "media_count": 10,
            "items": [{"id": "ig1", "title": "El caso de Billy Meier", "reach": 200, "likes": 18, "saved": 5, "shares": 3}],
            "note": "",
        }
        fb = {"ok": False, "followers": 0, "items": [], "note": "Sin datos"}

        snapshot, report_html = analytics_report.build_analytics_summary(yt, ig, fb, catalog)
        self.assertTrue(snapshot["youtube"]["ok"])
        self.assertEqual(snapshot["winning_formats"][0]["format"], "short")
        self.assertEqual(snapshot["winning_archetypes"][0]["archetype"], "expediente")
        self.assertIn("YouTube", report_html)
        self.assertIn("Instagram", report_html)

        with tempfile.TemporaryDirectory(prefix="v2_stats_test_") as td:
            sd = Path(td)
            analytics_report.save_analytics_snapshot(sd, snapshot)
            hint = daily_ideas._load_analytics_hint(sd)
            self.assertIn("expediente", hint)
            prompt = daily_ideas._build_ideas_prompt(3, focus="", target_format="short", analytics_hint=hint)
            self.assertIn("SEÑALES DE AUDIENCIA REAL", prompt)

    def test_post_jan2_caption_cta_and_weekday_focus(self) -> None:
        from src import publishers

        meta_with_debate = {
            "titulo": "El caso de Billy Meier",
            "pregunta_debate": "¿Fraude o contacto real?",
            "social_posts": {"extracto": "Un agricultor suizo mostró fotos imposibles."},
            "plataformas": {"tiktok": {"hashtags": ["#document_ai", "#ovnis"]}},
        }
        cap_tt = publishers.get_social_post_caption(meta_with_debate, mode="extracto", platform="tiktok")
        self.assertIn("¿Fraude o contacto real?", cap_tt)
        self.assertIn("Te leo en comentarios", cap_tt)
        self.assertIn(publishers.FOLLOW_CTA_BY_PLATFORM["tiktok"], cap_tt)

        meta_no_debate = {
            "titulo": "El mecanismo de Anticitera",
            "social_posts": {"extracto": "Engranajes griegos de hace dos mil años."},
            "plataformas": {"tiktok": {"hashtags": ["#document_ai"]}},
        }
        cap_fb = publishers.get_social_post_caption(meta_no_debate, mode="extracto", platform="tiktok")
        self.assertTrue(any(f in cap_fb for f in publishers.DEBATE_FALLBACKS))

        meta_long = {
            "titulo": "Caso muy extenso",
            "pregunta_debate": "¿Qué opinas de este expediente?",
            "social_posts": {"historia_completa": "A" * 3000},
            "plataformas": {"tiktok": {"hashtags": ["#document_ai", "#misterio"]}},
        }
        cap_long = publishers.get_social_post_caption(meta_long, mode="completo", platform="tiktok")
        self.assertLessEqual(len(cap_long), 2150)
        self.assertIn(publishers.FOLLOW_CTA_BY_PLATFORM["tiktok"], cap_long)
        self.assertIn("#document_ai", cap_long)

        self.assertEqual(len(daily_ideas.WEEKDAY_EDITORIAL_FOCUS), 7)
        p_friday = daily_ideas._build_ideas_prompt(
            3, focus="", target_format="short", weekday_focus=daily_ideas.WEEKDAY_EDITORIAL_FOCUS[4]
        )
        self.assertIn("PRIORIDAD DEL DÍA", p_friday)
        self.assertIn("Billy Meier", p_friday)
        p_focus = daily_ideas._build_ideas_prompt(
            3, focus="Clint Eastwood", target_format="short", weekday_focus=daily_ideas.WEEKDAY_EDITORIAL_FOCUS[4]
        )
        self.assertNotIn("PRIORIDAD DEL DÍA", p_focus)

    def test_map_country_guard_visual_bible_and_micro_outro(self) -> None:
        from src import remotion_bridge

        cfg_short = Config(video_format="short", visual_style="cinematic")
        with tempfile.TemporaryDirectory(prefix="v2_map_guard_") as td:
            td_p = Path(td)
            bogus_mx = {
                "lat": 27.5,
                "lon": -110.0,
                "span": 0.5,
                "ptype": "administrative",
                "country_code": "MX",
                "country_name": "México",
            }
            with patch.object(atlas_gfx, "_geocode_nominatim", return_value=bogus_mx), patch.object(
                atlas_gfx, "_geocode_photon", return_value=bogus_mx
            ), patch.object(atlas_gfx, "_fetch_viewport_map", return_value=None):
                path_ng, meta_ng = atlas_gfx.build_country_context_map(
                    "Atlántico Norte, Nigeria",
                    "ATLÁNTICO NORTE, NIGERIA",
                    td_p / "map_ng.jpg",
                    cfg_short,
                    allow_network=True,
                )
            self.assertIsNotNone(path_ng)
            self.assertEqual(meta_ng.get("countryName"), "NIGERIA")
            self.assertNotIn("MÉXICO", str(meta_ng.get("countryName") or ""))

            # Mythic / multi-country region (Scandinavia) must never map to Wisconsin / USA
            path_sc, meta_sc = atlas_gfx.build_country_context_map(
                "Escandinavia, época vikinga",
                "ESCANDINAVIA, ÉPOCA VIKINGA",
                td_p / "map_sc.jpg",
                cfg_short,
                allow_network=False,
            )
            self.assertIsNone(path_sc)
            self.assertEqual(meta_sc, {})

            # Clean word-boundary truncation (never cuts 'VIKINGA' -> 'VIKING')
            trunc = atlas_gfx._smart_truncate("ESCANDINAVIA, ÉPOCA VIKINGA", 26)
            self.assertLessEqual(len(trunc), 26)
            self.assertFalse(trunc.endswith("VIKING"))

            # Micro format sets outroDurationInFrames == 0 in Remotion props
            from PIL import Image

            cfg_micro = Config(video_format="micro", visual_style="cinematic")
            fake_audio = td_p / "a1.mp3"
            fake_audio.write_bytes(b"\x00" * 1024)
            fake_img = td_p / "s1.jpg"
            Image.new("RGB", (64, 64), (10, 20, 30)).save(fake_img)
            with patch.object(remotion_bridge, "remotion_studio_dir", return_value=td_p / "studio"):
                _props_p, props, _total_sec = remotion_bridge.prepare_remotion_bundle(
                    script_data={"titulo": "Micro Test", "ubicacion_etiqueta": "TEST"},
                    scene_assets=[
                        {
                            "index": 1,
                            "duration": 5.0,
                            "audio_path": fake_audio,
                            "media_path": fake_img,
                            "timings": [],
                            "is_full_bleed_hook": True,
                        }
                    ],
                    thumb_path=None,
                    config=cfg_micro,
                    allow_network=False,
                )
            self.assertEqual(props["outroDurationInFrames"], 0)

        # Visual Bible human/body-part detector (hands, arms, couples)
        self.assertTrue(
            visuals_v2._prompt_mentions_human_or_body("Close-up of a survivor's hand gripping a yellow diver glove")
        )
        self.assertFalse(visuals_v2._prompt_mentions_human_or_body("Wide misty forest at dawn"))


if __name__ == "__main__":
    unittest.main()
