"""Export Google Flow (Veo 3.1 / Nano Banana) prompt packs and Colab storyboards."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from .budget_guard import (
    VEO_31_LITE_CREDITS_PER_CLIP,
    check_budget_health,
    estimate_plan_cost,
)
from .config import Config


def export_studio_pack(
    script_data: dict[str, Any],
    config: Config,
) -> tuple[Path, Path, Path]:
    """Create project workspace with FLOW_PROMPTS.md, storyboard.json, and media/ drop folder."""
    slug = str(script_data.get("slug") or "documental")
    project_dir = config.projects_dir / slug
    media_dir = project_dir / "media"
    media_dir.mkdir(parents=True, exist_ok=True)

    storyboard_path = project_dir / "storyboard.json"
    storyboard_path.write_text(
        json.dumps(script_data, ensure_ascii=False, indent=2), encoding="utf-8"
    )

    scenes: list[dict[str, Any]] = script_data.get("escenas", [])
    hero_scenes = [s for s in scenes if s.get("is_hero")]
    support_scenes = [s for s in scenes if not s.get("is_hero")]
    cost = estimate_plan_cost(
        hero_veo_clips=len(hero_scenes),
        nano_banana_images=0,
        use_colab_gpu=(config.production_mode == "colab_gpu"),
    )
    budget = check_budget_health(config)
    aspect = "16:9" if config.is_long else "9:16"

    lines = [
        f"# Studio Pack V2 — {script_data.get('titulo', slug)}",
        "",
        f"- **Formato:** `{config.video_format}` ({aspect}) · **Estilo:** `{config.visual_style}` · **Tono:** `{config.narrative_tone}`",
        f"- **Escenas totales:** {len(scenes)} · **Escenas Héroe (Veo 3.1 Lite):** {len(hero_scenes)}",
        f"- **Costo estimado en Google Flow:** ~**{cost['flow_credits']} créditos** ({len(hero_scenes)} × {VEO_31_LITE_CREDITS_PER_CLIP} créditos en Veo 3.1 Lite)",
        f"- **Modo recomendado según tu presupuesto semanal:** {budget['recommended_mode']}",
        f"- **Carpeta de archivos:** `{media_dir.as_posix()}`",
        "",
        "## Cómo usarlo sin rebasar tus límites semanales",
        "1. Abre **Google Flow** (incluido en tu Google AI Pro) y elige **Veo 3.1 Lite** en relación `" + aspect + "`.",
        "2. Genera **SOLO las escenas héroe** de la lista de abajo (2 a 4 clips cortos de 6–8s) y descárgalos en `media/` con el nombre exacto indicado (ej. `scene_01.mp4`).",
        "3. Para el **resto de escenas**, NO gastes créditos de Flow: déjalas vacías para que el bot las genere en **Google Colab Pro GPU (FLUX)** o con el pipeline automático (Cloudflare / Pixabay / Wikimedia) con movimiento Ken Burns + `xfade`.",
        f"4. Ejecuta: `python -m src.pipeline_v2 build --project {project_dir.as_posix()}`",
        "",
        "---",
        "",
        "## 🎬 Escenas Héroe — Prompts para Google Flow (Veo 3.1 Lite)",
        "",
    ]

    for sc in hero_scenes:
        idx = int(sc["index"])
        fname = f"scene_{idx:02d}.mp4"
        lines.extend(
            [
                f"### Escena {idx:02d} → Guardar como `media/{fname}`",
                f"> **Narración:** {sc.get('narracion', '')}",
                "",
                "```text",
                sc.get("prompt_veo") or sc.get("prompt_imagen", ""),
                "```",
                "",
            ]
        )

    lines.extend(
        [
            "---",
            "",
            "## 🖼️ Escenas de Apoyo (Automáticas en Colab GPU / Nano Banana opcional)",
            "",
            "Si deseas hacer alguna imagen manual en **Nano Banana (Flow/Gemini)**, guárdala como `media/scene_XX.png` o `media/scene_XX.jpg`:",
            "",
        ]
    )

    for sc in support_scenes:
        idx = int(sc["index"])
        lines.extend(
            [
                f"- **Escena {idx:02d}** (`media/scene_{idx:02d}.png`): `{sc.get('prompt_imagen', '')}`",
            ]
        )

    prompts_path = project_dir / "FLOW_PROMPTS.md"
    prompts_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return project_dir, storyboard_path, prompts_path
