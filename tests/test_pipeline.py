"""Unit and FFmpeg smoke tests for short/long, multi-style, branding, and publishers."""

from __future__ import annotations

import json
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from PIL import Image

from src.atlas_gfx import (
    build_atlas_map_background,
    build_location_context_map,
    compose_atlas_comparison_card,
    compose_atlas_scene_frame,
    detect_scene_location_for_map,
)
from src.branding import (
    generate_cover_flash_clip,
    generate_outro_clip,
    generate_thumbnail,
    generate_watermark_png,
)
from src.config import VOICE_PROFILES, Config
from src.editor_ffmpeg import (
    _procedural_soundscape_expr,
    assemble_final_video,
    escape_ffmpeg_path,
    render_scene_clip,
)
from src.pipeline_publish import format_tiktok_copy_block, resolve_platforms
from src.publishers import get_platform_meta
from src.publishers.facebook import publish_facebook
from src.publishers.tiktok import (
    _format_tiktok_error,
    _poll_tiktok_publish_status,
    compute_tiktok_chunks,
)
from src.daily_ideas import build_topic_step1_keyboard, format_idea_card
from src.script_gen import strip_channel_intro, strip_json_fences, validate_batch
from src.telegram_client import build_approval_keyboard, format_visual_sources_summary
from src.tts_subs import (
    build_ass_subtitles,
    fallback_word_timings,
    format_ass_time,
    group_words_into_cues,
    group_words_progressive,
    highlight_ass_cue,
)
from src.visuals import (
    VisualRunState,
    _broaden_query,
    _fetch_cloudflare_ai,
    _has_skip_term,
    _pick_atmospheric_queries,
    apply_retro_pixel_art_filter,
    apply_visual_style,
    create_procedural_pixel_art,
    generate_scene_image,
    is_candidate_relevant,
    sanitize_visual_prompt,
)


class ConfigAndMetadataTests(unittest.TestCase):
    def test_short_and_long_config_defaults(self) -> None:
        short_cfg = Config(video_format="short")
        self.assertEqual((short_cfg.width, short_cfg.height), (1080, 1920))
        self.assertEqual(short_cfg.max_seconds, 172)
        self.assertEqual(short_cfg.num_scenes, 10)

        long_cfg = Config(video_format="long", narrative_tone="mistico", voice_style="mx_femenina", ai_horde_api_key="")
        self.assertEqual((long_cfg.width, long_cfg.height), (1920, 1080))
        self.assertEqual(long_cfg.max_seconds, 900)
        self.assertEqual(long_cfg.num_scenes, 18)
        self.assertEqual(long_cfg.tts_voice, "es-MX-DaliaNeural")
        self.assertTrue(long_cfg.tts_rate.startswith("+"))
        self.assertEqual(long_cfg.ai_horde_api_key, "0000000000")
        self.assertTrue(long_cfg.is_long)

        # Verify all voice profiles are dynamic (positive rate) and auto picks a valid profile
        self.assertGreaterEqual(len(VOICE_PROFILES), 7)
        for p in VOICE_PROFILES.values():
            self.assertTrue(p["rate"].startswith("+"))
        auto_cfg = Config(video_format="short", narrative_tone="tecnico", voice_style="auto")
        self.assertIn(auto_cfg.voice_style, VOICE_PROFILES)
        self.assertNotEqual(
            _procedural_soundscape_expr("tecnico")[:20],
            _procedural_soundscape_expr("mistico")[:20],
        )

    def test_get_platform_meta_uses_tailored_fields_and_credits(self) -> None:
        meta = {
            "titulo": "Base",
            "plataformas": {
                "youtube": {"titulo": "YT SEO", "descripcion": "Desc YT", "hashtags": ["#Shorts", "doc"]},
                "tiktok": {"titulo": "TT Hook?", "descripcion": "Desc TT", "hashtags": ["misterio"]},
                "facebook": {"titulo": "FB Title", "descripcion": "Desc FB", "hashtags": ["#Historia"]},
            },
            "attributions": ["Wikimedia: Krampus.jpg (CC BY 4.0)"],
        }
        yt_t, yt_d, yt_tags = get_platform_meta(meta, "youtube")
        tt_t, _, tt_tags = get_platform_meta(meta, "tiktok")
        self.assertEqual(yt_t, "YT SEO")
        self.assertIn("Wikimedia: Krampus.jpg", yt_d)
        self.assertEqual(yt_tags, ["#Shorts", "#doc"])
        self.assertEqual(tt_t, "TT Hook?")
        self.assertEqual(tt_tags, ["#misterio"])


class ScriptGenTests(unittest.TestCase):
    def test_strip_json_fences_and_validate(self) -> None:
        raw = '```json\n{"titulo":"Test","escenas":[{"narracion":"Hoy en document_ai, en 1981 aparecieron luces extrañas","prompt_imagen":"dark forest","prompt_imagen_2":"glowing lantern","search_query":"krampus illustration","search_query_2":"alpine winter forest","capitulo":"EL HALLAZGO","pie_foto":"Archivo histórico 1981"}]}\n```'
        parsed = json.loads(strip_json_fences(raw))
        scenes = validate_batch(parsed, expected_count=1, require_metadata=True)
        self.assertEqual(len(scenes), 1)
        self.assertNotIn("document_ai", scenes[0]["narracion"].lower())
        self.assertTrue(scenes[0]["narracion"].startswith("En 1981"))
        self.assertEqual(scenes[0]["capitulo"], "EL HALLAZGO")
        self.assertEqual(scenes[0]["pie_foto"], "Archivo histórico 1981")
        self.assertEqual(scenes[0]["search_query"], "krampus illustration")
        self.assertEqual(scenes[0]["prompt_imagen_2"], "glowing lantern")
        self.assertEqual(
            strip_channel_intro("Bienvenidos a document_ai: ¿Por qué ocurrió esto?"),
            "¿Por qué ocurrió esto?",
        )


class SubtitlesTests(unittest.TestCase):
    def test_ass_time_and_wrapping(self) -> None:
        self.assertEqual(format_ass_time(65.5), "0:01:05.50")
        timings = fallback_word_timings("uno dos tres cuatro cinco", 5.0)
        cues = group_words_into_cues(timings, words_per_cue=3)
        self.assertEqual(cues[0][2], "UNO DOS TRES")

        highlighted = highlight_ass_cue("EN 1981 LAS LUCES")
        self.assertIn("{\\c&H0047D4FF&}1981{\\c&H00FFFFFF&}", highlighted)

        long_timings = fallback_word_timings("EXPERIMENTARON EXTRAÑOS RUIDOS NOCTURNOS", 4.0)
        long_cues = group_words_into_cues(long_timings, words_per_cue=4, max_chars_per_line=18)
        self.assertIn("\\N", long_cues[0][2])

        with tempfile.TemporaryDirectory() as tmp:
            ass_16_9 = build_ass_subtitles(long_cues, Path(tmp) / "subs.ass", width=1920, height=1080)
            content = ass_16_9.read_text(encoding="utf-8")
            self.assertIn("PlayResX: 1920", content)
            self.assertIn("PlayResY: 1080", content)
            self.assertIn("{\\c&H0047D4FF&}", content)

            prog_cues = group_words_progressive(timings, words_per_cue=3, max_chars_per_line=16)
            self.assertEqual(len(prog_cues), 5)
            ass_retro = build_ass_subtitles(
                prog_cues, Path(tmp) / "retro.ass", width=1080, height=1920, visual_style="retro16", already_styled=True
            )
            self.assertIn(",8,85,85,235,1", ass_retro.read_text(encoding="utf-8"))
            ass_atlas = build_ass_subtitles(
                prog_cues, Path(tmp) / "atlas.ass", width=1080, height=1920, visual_style="atlas", already_styled=True
            )
            self.assertIn(",2,95,95,415,1", ass_atlas.read_text(encoding="utf-8"))


class VisualsAndBrandingTests(unittest.TestCase):
    def test_relevance_filter_and_styles(self) -> None:
        self.assertTrue(is_candidate_relevant("Traditional Krampus postcard 1900", "alpine costume", "Krampus"))
        self.assertFalse(is_candidate_relevant("Sunny tropical beach palm tree", "krampus costume", "Krampus"))
        self.assertFalse(is_candidate_relevant("Egypt Giza desert", "Mayan pyramid temple", "Los mayas y el nahual"))
        self.assertFalse(is_candidate_relevant("Machu Picchu Peru ruins", "Mayan temple", "Los mayas y el nahual"))
        self.assertTrue(is_candidate_relevant("Chichen Itza Mayan jungle", "Mayan temple", "Los mayas y el nahual"))

        src = Image.new("RGB", (600, 400), (80, 120, 160))
        real_img = apply_visual_style(src, "krampus", Config(video_format="long", visual_style="real", width=640, height=360))
        poke_img = apply_visual_style(src, "ufo abduction", Config(video_format="short", visual_style="pokemon", width=360, height=640))
        self.assertEqual(real_img.size, (640, 360))
        self.assertEqual(poke_img.size, (360, 640))

    def test_procedural_pokemon_and_branding_images(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            poke_proc = tmp_path / "poke.jpg"
            create_procedural_pixel_art("ufo beam over path", poke_proc, width=640, height=360, visual_style="pokemon")
            self.assertTrue(poke_proc.exists())

            wm = generate_watermark_png("document_ai", tmp_path / "wm.png")
            self.assertTrue(wm.exists())

            thumb_long = generate_thumbnail(poke_proc, "El misterio de Krampus", tmp_path / "thumb.jpg", Config(video_format="long"))
            with Image.open(thumb_long) as im:
                self.assertEqual(im.size, (1280, 720))

    def test_real_photo_mode_no_pixelation(self) -> None:
        sample = Image.new("RGB", (600, 900), (45, 70, 95))
        with tempfile.TemporaryDirectory() as tmp:
            cfg = Config(visual_style="real", width=360, height=640)
            out = Path(tmp) / "real.jpg"
            with patch("src.visuals._fetch_wikipedia_topic_image", return_value=sample):
                generate_scene_image("Krampus in Vienna", out, cfg, search_query="Krampus", topic="Krampus")
            self.assertTrue(out.exists())

    def test_broaden_and_sanitize(self) -> None:
        self.assertEqual(_broaden_query("glowing river pathway"), ["glowing river pathway", "river pathway"])
        cleaned = sanitize_visual_prompt("blood and gore near a corpse")
        self.assertNotIn("blood", cleaned.lower())
        self.assertNotIn("corpse", cleaned.lower())

    def test_cloudflare_retries_on_429(self) -> None:
        import io as _io

        buf = _io.BytesIO()
        Image.new("RGB", (64, 64), (10, 20, 30)).save(buf, format="JPEG")

        class FakeCFResp:
            def __init__(self, status: int, content: bytes = b"") -> None:
                self.status_code = status
                self.content = content
                self.text = ""
                self.headers = {"Content-Type": "image/jpeg"}

            def raise_for_status(self) -> None:
                if self.status_code >= 400:
                    raise RuntimeError(f"HTTP {self.status_code}")

        cfg = Config(cf_account_id="acc", cf_api_token="tok")
        with patch("src.visuals.time.sleep"):
            with patch(
                "src.visuals.requests.post",
                side_effect=[FakeCFResp(429), FakeCFResp(200, buf.getvalue())],
            ) as mock_post:
                img = _fetch_cloudflare_ai("medieval village", cfg)
        self.assertIsNotNone(img)
        self.assertEqual(mock_post.call_count, 2)

    def test_circuit_breaker_and_atmospheric_fallback(self) -> None:
        self.assertIn("old castle", _pick_atmospheric_queries("medieval village in Suffolk", "Woolpit"))
        self.assertFalse(_has_skip_term("germany, manor, fog, surface"))
        self.assertTrue(_has_skip_term("portrait, smiling man, city"))
        sample = Image.new("RGB", (600, 400), (30, 50, 70))
        state = VisualRunState()
        with tempfile.TemporaryDirectory() as tmp:
            cfg = Config(visual_style="pokemon", width=360, height=640, hf_token="fake")
            out1 = Path(tmp) / "s1.jpg"
            out2 = Path(tmp) / "s2.jpg"
            out3 = Path(tmp) / "s3.jpg"
            with patch("src.visuals._fetch_cloudflare_ai", side_effect=RuntimeError("Cloudflare cuota diaria 429")), \
                 patch("src.visuals._fetch_huggingface_flux", side_effect=RuntimeError("402 Payment Required")) as mock_hf, \
                 patch("src.visuals._fetch_ai_horde", return_value=None), \
                 patch("src.visuals._fetch_pollinations", return_value=None), \
                 patch("src.visuals._fetch_wikipedia_topic_image", return_value=None), \
                 patch("src.visuals._fetch_wikimedia_commons", return_value=None), \
                 patch("src.visuals._fetch_pexels", return_value=None), \
                 patch("src.visuals._fetch_pixabay", return_value=None), \
                 patch("src.visuals._fetch_atmospheric_fallback", return_value=(sample, "Pixabay (atmósfera)")):
                generate_scene_image("medieval abbey ruins", out1, cfg, topic="Woolpit", run_state=state)
                generate_scene_image("misty village path", out2, cfg, topic="Woolpit", run_state=state)
            self.assertEqual(mock_hf.call_count, 1)
            self.assertIn("huggingface", state.disabled_providers)
            self.assertIn("cloudflare", state.disabled_providers)
            self.assertEqual(state.source_counts.get("Pixabay (atmósfera)"), 2)

            # Even if atmospheric fallback also fails on scene 3, reframe previous real image instead of procedural
            with patch("src.visuals._fetch_ai_horde", return_value=None), \
                 patch("src.visuals._fetch_pollinations", return_value=None), \
                 patch("src.visuals._fetch_wikipedia_topic_image", return_value=None), \
                 patch("src.visuals._fetch_wikimedia_commons", return_value=None), \
                 patch("src.visuals._fetch_pexels", return_value=None), \
                 patch("src.visuals._fetch_pixabay", return_value=None), \
                 patch("src.visuals._fetch_atmospheric_fallback", return_value=(None, "")):
                generate_scene_image("magnetic fragments", out3, cfg, topic="Woolpit", scene_index=2, run_state=state)
            self.assertEqual(state.source_counts.get("Reencuadre escena previa"), 1)
            self.assertIsNone(state.source_counts.get("Respaldo procedural"))

    def test_atlas_map_pip_and_comparison_frames(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            photo = tmp_path / "photo.jpg"
            Image.new("RGB", (800, 600), (90, 120, 140)).save(photo)

            for fmt, expected_size in (("short", (1080, 1920)), ("long", (1920, 1080))):
                cfg = Config(video_format=fmt, visual_style="atlas")
                bg = build_atlas_map_background(
                    "Suffolk, England", "SUFFOLK, INGLATERRA", tmp_path / f"map_{fmt}.jpg", cfg, allow_network=False
                )
                pip = compose_atlas_scene_frame(
                    bg, photo, "SUFFOLK, INGLATERRA", "¿De dónde salieron?", "Crónica medieval s. XII", tmp_path / f"pip_{fmt}.jpg", cfg
                )
                comp = compose_atlas_comparison_card(
                    bg,
                    "BALANCE DEL CASO",
                    {
                        "titulo_izq": "EVIDENCIA",
                        "texto_izq": "Dos crónicas independientes del siglo XII.",
                        "titulo_der": "INCÓGNITA",
                        "texto_der": "El origen exacto de su idioma y piel verdosa.",
                    },
                    tmp_path / f"comp_{fmt}.jpg",
                    cfg,
                )
                for p in (bg, pip, comp):
                    self.assertTrue(p.exists())
                    with Image.open(p) as im:
                        self.assertEqual(im.size, expected_size)

            # Contextual location map detection & centered rendering for non-atlas modes
            used_locs: set[str] = set()
            script_meta = {"ubicacion_lugar": "Durango, México", "ubicacion_etiqueta": "DURANGO, MÉXICO"}
            hit = detect_scene_location_for_map(
                {"narracion": "En el desierto de Durango ocurrió una anomalía inexplicable."},
                0,
                script_meta,
                used_locs,
            )
            self.assertEqual(hit, ("Durango, México", "DURANGO, MÉXICO"))
            used_locs.add("durango, mexico")
            # Explicit second location on a later scene
            hit2 = detect_scene_location_for_map(
                {"narracion": "Un cohete lanzado desde Nuevo México se desvió.", "ubicacion_mapa": "New Mexico, USA"},
                3,
                script_meta,
                used_locs,
            )
            self.assertEqual(hit2, ("New Mexico, USA", "NEW MEXICO, USA"))
            ctx_map = build_location_context_map(
                "Durango, México", "DURANGO, MÉXICO", tmp_path / "ctx_map.jpg", Config(video_format="short", visual_style="retro16"), epoca_o_dato="DESDE 1970", allow_network=False
            )
            self.assertTrue(ctx_map.exists())
            with Image.open(ctx_map) as im:
                self.assertEqual(im.size, (1080, 1920))


class TelegramAndPublishTests(unittest.TestCase):
    def test_visual_sources_summary_and_daily_ideas(self) -> None:
        summary = format_visual_sources_summary({
            "visual_sources": {"Cloudflare FLUX": 8, "Wikimedia Commons": 2},
            "disabled_providers": ["huggingface"],
        })
        self.assertIn("Cloudflare FLUX x8", summary)
        self.assertIn("huggingface", summary)

        card = format_idea_card(1, {
            "tema": "Las Luces de Hessdalen (Noruega, 1981 — Fenómeno luminoso científico)",
            "tono_sugerido": "tecnico",
            "formato_sugerido": "short",
            "estilo_sugerido": "retro16",
            "gancho": "Estaciones científicas registran esferas inexplicadas.",
        })
        self.assertIn("<b>Tema:</b> Las Luces de Hessdalen", card)
        kb = build_topic_step1_keyboard()
        for row in kb["inline_keyboard"]:
            for btn in row:
                self.assertLessEqual(len(btn["callback_data"].encode("utf-8")), 64)
    def test_approval_keyboard_and_platforms(self) -> None:
        kb = build_approval_keyboard("12345678901")
        for row in kb["inline_keyboard"]:
            for btn in row:
                self.assertLessEqual(len(btn["callback_data"].encode("utf-8")), 64)
        self.assertEqual(resolve_platforms("all"), ["youtube", "facebook", "tiktok"])
        self.assertEqual(resolve_platforms("youtube, tiktok"), ["youtube", "tiktok"])

        msg = format_tiktok_copy_block({
            "plataformas": {
                "tiktok": {
                    "titulo": "¿Real o mito?",
                    "descripcion": "Resumen <breve>",
                    "hashtags": ["#document_ai", "#misterio"],
                }
            }
        })
        self.assertIn("<pre>", msg)
        self.assertIn("&lt;breve&gt;", msg)
        self.assertIn("#document_ai #misterio", msg)

    def test_facebook_resumable_upload_flow(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            vid = Path(tmp) / "video.mp4"
            vid.write_bytes(b"0123456789")
            cfg = Config(fb_page_id="12345", fb_page_access_token="tok")

            class FakeResp:
                def __init__(self, payload: dict) -> None:
                    self.ok = True
                    self.status_code = 200
                    self._payload = payload
                    self.text = json.dumps(payload)

                def json(self) -> dict:
                    return self._payload

            responses = [
                FakeResp({"upload_session_id": "sess1", "video_id": "999", "start_offset": "0", "end_offset": "10"}),
                FakeResp({"start_offset": "10", "end_offset": "10"}),
                FakeResp({"success": True}),
            ]
            with patch("src.publishers.facebook.requests.post", side_effect=responses) as mock_post:
                url = publish_facebook(vid, {"titulo": "Test FB"}, cfg)
            self.assertEqual(url, "https://www.facebook.com/12345/videos/999")
            self.assertEqual(mock_post.call_count, 3)

    def test_tiktok_chunks_and_pending_share_error(self) -> None:
        self.assertEqual(compute_tiktok_chunks(20 * 1024 * 1024), (20 * 1024 * 1024, 1))
        chunk_sz, count = compute_tiktok_chunks(75 * 1024 * 1024)
        self.assertEqual(chunk_sz, 10 * 1024 * 1024)
        self.assertEqual(count, 7)

        class FakeErrResp:
            status_code = 400
            text = '{"error":{"code":"spam_risk_too_many_pending_share","message":"too many"}}'

            def json(self) -> dict:
                return {"error": {"code": "spam_risk_too_many_pending_share", "message": "too many"}}

        msg = _format_tiktok_error(FakeErrResp())
        self.assertIn("máximo 5 en 24h", msg)

        class StatusResp:
            def __init__(self, status: str, fail_reason: str = "") -> None:
                self.ok = True
                self._data = {"data": {"status": status, "fail_reason": fail_reason}}

            def json(self) -> dict:
                return self._data

        with patch("src.publishers.tiktok.time.sleep"):
            with patch("src.publishers.tiktok.requests.post", return_value=StatusResp("SEND_TO_USER_INBOX")):
                self.assertEqual(_poll_tiktok_publish_status("pub123", "tok"), "SEND_TO_USER_INBOX")
            with patch("src.publishers.tiktok.requests.post", return_value=StatusResp("FAILED", "duration_check_failed")):
                with self.assertRaises(RuntimeError):
                    _poll_tiktok_publish_status("pub123", "tok")


class FFmpegSmokeTest(unittest.TestCase):
    @unittest.skipIf(shutil.which("ffmpeg") is None, "FFmpeg no instalado")
    def test_render_outro_watermark_and_assemble(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            cfg = Config(
                temp_dir=tmp_path / "temp",
                output_dir=tmp_path / "output",
                assets_music_dir=tmp_path / "no_music",
                video_format="long",
                visual_style="retro16",
                width=640,
                height=360,
                fps=12,
                max_seconds=5,
            )
            cfg.temp_dir.mkdir(parents=True, exist_ok=True)

            img_a = cfg.temp_dir / "scene_a.jpg"
            img_b = cfg.temp_dir / "scene_b.jpg"
            create_procedural_pixel_art("dark castle night", img_a, width=cfg.width, height=cfg.height)
            create_procedural_pixel_art("glowing river mist", img_b, width=cfg.width, height=cfg.height)

            audio_path = cfg.temp_dir / "tone.mp3"
            subprocess.run(
                ["ffmpeg", "-y", "-f", "lavfi", "-i", "sine=frequency=440:duration=2.5", "-c:a", "libmp3lame", str(audio_path)],
                check=True,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )

            clip_a = cfg.temp_dir / "clip_0.mkv"
            _, dur_a = render_scene_clip([img_a, img_b], audio_path, 2.5, clip_a, 0, cfg)
            outro_clip, dur_outro = generate_outro_clip(cfg.temp_dir / "outro.mkv", cfg, duration=2.0)

            ass_path = build_ass_subtitles(
                [(0.0, 1.8, "DOCUMENT_AI TEST 16:9")],
                cfg.temp_dir / "subs.ass",
                width=cfg.width,
                height=cfg.height,
            )
            out_video, preview_video, final_dur = assemble_final_video(
                [clip_a, outro_clip],
                ass_path,
                cfg.output_dir / "video.mp4",
                cfg,
                total_duration=dur_a + dur_outro,
            )
            self.assertTrue(out_video.exists())
            self.assertTrue(preview_video.exists())
            self.assertGreater(final_dur, 3.0)
            self.assertIn("subs.ass", escape_ffmpeg_path(ass_path))


if __name__ == "__main__":
    unittest.main()
