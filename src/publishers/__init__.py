"""Platform publishers package and shared metadata helper."""

from __future__ import annotations

from typing import Any


def get_platform_meta(metadata: dict[str, Any], platform: str) -> tuple[str, str, list[str]]:
    """Return (title, description, hashtags) tailored for a specific platform."""
    plat_block = (metadata.get("plataformas") or {}).get(platform, {})
    title = str(plat_block.get("titulo") or metadata.get("titulo") or "Documental").strip()
    desc = str(plat_block.get("descripcion") or metadata.get("descripcion") or "").strip()
    tags = plat_block.get("hashtags") or metadata.get("hashtags") or ["#document_ai"]
    clean_tags = [t if str(t).startswith("#") else f"#{t}" for t in tags]

    attributions = metadata.get("attributions") or []
    if attributions and platform in {"youtube", "facebook"}:
        credits = "\n".join(f"- {a}" for a in attributions[:6])
        desc = f"{desc}\n\nCréditos de imágenes (CC):\n{credits}".strip()

    return title, desc, clean_tags
