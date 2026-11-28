"""Unit and FFmpeg smoke tests for the retro pixel-art Shorts pipeline."""

from __future__ import annotations

import json
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from PIL import Image

from src.config import Config
from src.editor_ffmpeg import assemble_final_video, escape_ffmpeg_path, render_scene_clip
from src.pipeline_publish import resolve_platforms
from src.script_gen import strip_json_fences, validate_batch
from src.telegram_client import build_approval_keyboard
from src.tts_subs import (
    WordTiming,
    build_ass_subtitles,
    fallback_word_timings,
    format_ass_time,
    group_words_into_cues,
)
from src.visuals import (
    _broaden_query,
    apply_retro_pixel_art_filter,
    create_procedural_pixel_art,
    generate_scene_image,
    sanitize_visual_prompt,
)


class ScriptGenTests(unittest.TestCase):
    def test_strip_json_fences_and_validate(self) -> None:
        raw = '```json\n{"titulo":"Test","escenas":[{"narracion":"Hola mundo","prompt_imagen":"dark forest","search_query":"dark forest night"}]}\n```'
        parsed = json.loads(strip_json_fences(raw))
        scenes = validate_batch(parsed, expected_count=1, require_metadata=True)
        self.assertEqual(len(scenes), 1)
        self.assertEqual(scenes[0]["prompt_imagen"], "dark forest")
        self.assertEqual(scenes[0]["search_query"], "dark forest night")


class SubtitlesTests(unittest.TestCase):
    def test_ass_time_and_fallback_cues(self) -> None:
        self.assertEqual(format_ass_time(65.5), "0:01:05.50")
        timings = fallback_word_timings("uno dos tres cuatro cinco", 5.0)
        self.assertEqual(len(timings), 5)
        self.assertAlmostEqual(timings[-1].end, 5.0, places=2)

        cues = group_words_into_cues(timings, words_per_cue=3)
        self.assertEqual(len(cues), 2)
        self.assertEqual(cues[0][2], "UNO DOS TRES")

        long_timings = fallback_word_timings("EXPERIMENTARON EXTRAÑOS RUIDOS NOCTURNOS", 4.0)
        long_cues = group_words_into_cues(long_timings, words_per_cue=4)
        self.assertIn("\\N", long_cues[0][2])
        for line in long_cues[0][2].split("\\N"):
            self.assertLessEqual(len(line), 24)

        with tempfile.TemporaryDirectory() as tmp:
            ass_file = build_ass_subtitles(cues, Path(tmp) / "subs.ass")
            content = ass_file.read_text(encoding="utf-8")
            self.assertIn("Style: RetroPixel", content)
            self.assertIn("UNO DOS TRES", content)


class VisualsTests(unittest.TestCase):
    def test_procedural_and_filter_retro_pixel_art(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "proc.jpg"
            create_procedural_pixel_art("haunted house in dark forest", out, width=360, height=640)
            self.assertTrue(out.exists())
            with Image.open(out) as img:
                self.assertEqual(img.size, (360, 640))

            src = Image.new("RGB", (400, 400), (120, 40, 40))
            filtered = apply_retro_pixel_art_filter(src, "blood shadow", width=360, height=640)
            self.assertEqual(filtered.size, (360, 640))

    def test_sanitize_visual_prompt(self) -> None:
        cleaned = sanitize_visual_prompt("blood and gore near a corpse")
        self.assertNotIn("blood", cleaned.lower())
        self.assertNotIn("gore", cleaned.lower())
        self.assertNotIn("corpse", cleaned.lower())

    def test_real_photo_mode_pixelates_cleanly(self) -> None:
        sample = Image.new("RGB", (600, 900), (45, 70, 95))
        with tempfile.TemporaryDirectory() as tmp:
            cfg = Config(visual_mode="real", width=360, height=640)
            out = Path(tmp) / "real_px.jpg"
            with patch("src.visuals._fetch_openverse_cc0", return_value=sample) as mock_ov:
                generate_scene_image(
                    "vintage house at night",
                    out,
                    cfg,
                    search_query="vintage house",
                    scene_index=0,
                    used_urls=set(),
                )
                mock_ov.assert_called_once()
            self.assertTrue(out.exists())
            with Image.open(out) as result:
                self.assertEqual(result.size, (360, 640))

    def test_broaden_query_and_river_procedural(self) -> None:
        expanded = _broaden_query("glowing river pathway")
        self.assertEqual(expanded, ["glowing river pathway", "river pathway"])
        with tempfile.TemporaryDirectory() as tmp:
            river_img = Path(tmp) / "river.jpg"
            create_procedural_pixel_art("spectral glowing river mist", river_img, width=360, height=640)
            self.assertTrue(river_img.exists())


class TelegramAndPublishTests(unittest.TestCase):
    def test_approval_keyboard_callback_lengths(self) -> None:
        kb = build_approval_keyboard("12345678901")
        for row in kb["inline_keyboard"]:
            for btn in row:
                self.assertLessEqual(len(btn["callback_data"].encode("utf-8")), 64)

    def test_resolve_platforms(self) -> None:
        self.assertEqual(resolve_platforms("all"), ["youtube", "facebook", "tiktok"])
        self.assertEqual(resolve_platforms("youtube, tiktok"), ["youtube", "tiktok"])
        self.assertEqual(resolve_platforms("invalid"), [])


class FFmpegSmokeTest(unittest.TestCase):
    @unittest.skipIf(shutil.which("ffmpeg") is None, "FFmpeg no instalado")
    def test_render_and_assemble_enforces_shorts_cap(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            cfg = Config(
                temp_dir=tmp_path / "temp",
                output_dir=tmp_path / "output",
                assets_music_dir=tmp_path / "no_music",
                width=270,
                height=480,
                fps=12,
                max_shorts_seconds=2,  # Force speed-up check on a 3s clip
            )
            cfg.temp_dir.mkdir(parents=True, exist_ok=True)

            img_path = cfg.temp_dir / "scene.jpg"
            create_procedural_pixel_art("dark ghost night", img_path, width=cfg.width, height=cfg.height)

            audio_path = cfg.temp_dir / "tone.mp3"
            subprocess.run(
                [
                    "ffmpeg", "-y", "-f", "lavfi", "-i", "sine=frequency=440:duration=3",
                    "-c:a", "libmp3lame", str(audio_path),
                ],
                check=True,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )

            clip_a = cfg.temp_dir / "clip_0.mkv"
            clip_b = cfg.temp_dir / "clip_1.mkv"
            _, dur_a = render_scene_clip(img_path, audio_path, 3.0, clip_a, 0, cfg)
            _, dur_b = render_scene_clip(img_path, audio_path, 3.0, clip_b, 1, cfg)
            self.assertTrue(clip_a.exists() and clip_b.exists())
            self.assertGreaterEqual(dur_a, 3.0)

            ass_path = build_ass_subtitles(
                [(0.0, 2.5, "PRUEBA RETRO PIXEL"), (3.0, 5.5, "SEGUNDA ESCENA")],
                cfg.temp_dir / "subs.ass",
                width=cfg.width,
                height=cfg.height,
            )
            out_video, preview_video, final_dur = assemble_final_video(
                [clip_a, clip_b],
                ass_path,
                cfg.output_dir / "video.mp4",
                cfg,
                total_duration=dur_a + dur_b,
            )
            self.assertTrue(out_video.exists())
            self.assertTrue(preview_video.exists())
            self.assertLessEqual(final_dur, 5.0)
            self.assertIn("subs.ass", escape_ffmpeg_path(ass_path))


if __name__ == "__main__":
    unittest.main()
