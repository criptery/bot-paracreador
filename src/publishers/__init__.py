"""Platform publishers package and shared metadata helper."""

from __future__ import annotations

from typing import Any


def get_platform_meta(metadata: dict[str, Any], platform: str) -> tuple[str, str, list[str]]:
    plat_block = (metadata.get("plataformas") or {}).get(platform, {})
    title = str(plat_block.get("titulo") or metadata.get("titulo") or "Documental").strip()
    desc = str(plat_block.get("descripcion") or metadata.get("descripcion") or "").strip()
    tags = plat_block.get("hashtags") or metadata.get("hashtags") or ["#document_ai"]
    clean_tags = [t if str(t).startswith("#") else f"#{t}" for t in tags]

    attributions = metadata.get("attributions") or []
    if attributions and platform in {"youtube", "facebook", "instagram"}:
        credits = "\n".join(f"- {a}" for a in attributions[:6])
        desc = f"{desc}\n\nCréditos de imágenes (CC):\n{credits}".strip()

    return title, desc, clean_tags


def get_social_post_caption(metadata: dict[str, Any], mode: str = "extracto", platform: str = "instagram") -> str:
    """Build an engaging written Feed Post caption ('extracto' 70% cliffhanger or 'completo' full story)."""
    title, desc, clean_tags = get_platform_meta(metadata, platform)
    social = metadata.get("social_posts") if isinstance(metadata.get("social_posts"), dict) else {}
    use_full = (mode or "extracto").strip().lower() in {"completo", "full", "historia_completa"}
    body = str(
        (social.get("historia_completa") if use_full else social.get("extracto"))
        or social.get("extracto")
        or social.get("historia_completa")
        or ""
    ).strip()

    if not body:
        # Fallback: synthesize a 3-beat teaser from the first scenes without giving away the final twist
        escenas = metadata.get("escenas") or []
        parts = [str(s.get("narracion") or "").strip() for s in escenas[:3] if isinstance(s, dict)]
        joined = " ".join(p for p in parts if p)
        body = f"{joined}\n\n🎬 Mira el desenlace completo en nuestro último video." if joined else desc

    debate = str(metadata.get("pregunta_debate") or "").strip()
    tags_str = " ".join(clean_tags[:8])
    blocks = [f"📌 {title}", body]
    if debate and debate.lower() not in body.lower():
        blocks.append(f"💬 {debate}")
    if tags_str:
        blocks.append(tags_str)
    return "\n\n".join(b for b in blocks if b).strip()[:2150]
