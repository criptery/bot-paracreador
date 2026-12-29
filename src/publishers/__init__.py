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


FOLLOW_CTA_BY_PLATFORM: dict[str, str] = {
    "tiktok": "➕ Síguenos: cada día abrimos un expediente real nuevo.",
    "instagram": "➕ Guarda este post y síguenos: cada día abrimos un expediente real nuevo.",
    "facebook": "➕ Síguenos: cada día abrimos un expediente real nuevo.",
}

DEBATE_FALLBACKS: tuple[str, ...] = (
    "¿Montaje, error humano o algo que aún no se explica? Responde 1, 2 o 3 👇",
    "¿Tú qué crees que pasó realmente? Te leo en comentarios 👇",
    "¿Evidencia real o la historia creció con los años? Te leo abajo 👇",
)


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
    if debate and debate.lower() not in body.lower():
        if "coment" in debate.lower() or "👇" in debate:
            debate_line = f"💬 {debate}"
        else:
            debate_line = f"💬 {debate} Te leo en comentarios 👇"
    elif debate:
        debate_line = "💬 Te leo en comentarios 👇"
    else:
        fallback = DEBATE_FALLBACKS[sum(ord(c) for c in title) % len(DEBATE_FALLBACKS)]
        debate_line = f"💬 {fallback}"

    cta_line = FOLLOW_CTA_BY_PLATFORM.get(platform.strip().lower(), FOLLOW_CTA_BY_PLATFORM["tiktok"])
    tags_str = " ".join(clean_tags[:8])

    header = f"📌 {title}"
    tail_blocks = [b for b in (debate_line, cta_line, tags_str) if b]

    max_len = 2150
    fixed_parts = [header, *tail_blocks]
    if body:
        # Reserve space for body's own "\n\n" separator so debate, CTA, and tags are never truncated
        fixed_len = sum(len(p) for p in fixed_parts) + 2 * (len(fixed_parts))
        budget = max_len - fixed_len
        if budget <= 1:
            body_final = ""
        elif len(body) > budget:
            body_final = body[: budget - 1].rstrip() + "…"
        else:
            body_final = body
    else:
        body_final = ""

    blocks = [header]
    if body_final:
        blocks.append(body_final)
    blocks.extend(tail_blocks)
    return "\n\n".join(b for b in blocks if b).strip()
