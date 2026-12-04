"""Generate daily anti-hallucination documentary topic ideas and send them to Telegram."""

from __future__ import annotations

import argparse
import datetime
import html
from typing import Any

from .config import Config, load_config
from .script_gen import call_llm_json
from .telegram_client import send_message


def build_topic_step1_keyboard() -> dict[str, Any]:
    """Inline buttons compatible with cloudflare_worker/worker.js Step 1 handler."""
    return {
        "inline_keyboard": [
            [
                {"text": "🔬 Técnico · Corto 9:16", "callback_data": "tone:tecnico:short"},
                {"text": "🔬 Técnico · Largo 16:9", "callback_data": "tone:tecnico:long"},
            ],
            [
                {"text": "🔮 Místico · Corto 9:16", "callback_data": "tone:mistico:short"},
                {"text": "🔮 Místico · Largo 16:9", "callback_data": "tone:mistico:long"},
            ],
            [{"text": "❌ Descartar idea", "callback_data": "tone:cancel:0"}],
        ]
    }


def _build_ideas_prompt(count: int, focus: str = "") -> str:
    today = datetime.date.today().isoformat()
    focus_line = f"Enfoque adicional pedido hoy: {focus}.\n" if focus else ""
    return (
        f"Eres el director editorial del canal '@document_ai7' (hoy es {today}).\n"
        f"{focus_line}"
        f"Genera exactamente {count} propuestas de temas REALES, documentados o de folclore clásico, "
        "ENFOCADOS EXCLUSIVAMENTE en nuestro nicho ganador de mayor alcance en Latinoamérica:\n"
        "  • Leyendas oscuras y folclore inquietante de México y Latinoamérica (ej. Charro Negro, Nahuales, Cadejo, Silbón, Chupacabras, Luz Mala, Caleuche).\n"
        "  • Casos OVNI, luces inexplicables y anomalías aéreas o subterráneas documentadas en México, Argentina, Chile, Perú, Colombia o casos clásicos mundiales de alto impacto (ej. Córdoba 1995, Zona del Silencio, Cerro Uritorco, Operación Prato, Colares, Ovni de Coyame).\n"
        "  • Críptidos regionales, pueblos fantasma y misterios paranormales históricos verificables.\n\n"
        "PROHIBIDO (fuera de nicho):\n"
        "- Nada de cultura pop, celebridades modernas (Elon Musk, etc.), costumbres ligeras (siesta, comida), ni sondas espaciales técnicas aburridas.\n\n"
        "REGLAS ESTRICTAS ANTI-ALUCINACIÓN:\n"
        "1. CADA tema DEBE existir en registros reales (archivos, prensa, folclore reconocido o Wikipedia).\n"
        "2. PROHIBIDO inventar nombres de personas o usar solo el nombre de una persona sin contexto.\n"
        "3. Formato OBLIGATORIO del campo 'tema':\n"
        "   'Nombre del Caso (Lugar exacto, época/año — Breve hecho verificable en máximo 12 palabras)'\n"
        "   Ejemplo: 'La Zona del Silencio (Mapimí, Durango, México, desde 1970 — Anomalías de radio y caída del cohete Athena)'\n"
        "4. Evita violencia gráfica o suicidios.\n"
        "5. Sugiere ÚNICAMENTE estilo 'atlas' o 'retro16', y prioriza formato 'short' (65-80s viral para TikTok/Shorts; recuerda subir máx 1-2 videos/día).\n\n"
        "Devuelve ÚNICAMENTE JSON válido con esta estructura exacta:\n"
        "{\n"
        '  "ideas": [\n'
        "    {\n"
        '      "tema": "Nombre (Lugar, época — Hecho verificable)",\n'
        '      "tono_sugerido": "tecnico o mistico",\n'
        '      "formato_sugerido": "short",\n'
        '      "estilo_sugerido": "atlas o retro16",\n'
        '      "gancho": "Pregunta o contraste brutal de 1 frase para los primeros 3 segundos"\n'
        "    }\n"
        "  ]\n"
        "}"
    )


def generate_daily_ideas(
    config: Config, count: int = 4, focus: str = ""
) -> list[dict[str, str]]:
    """Call Gemini/Groq to produce verified documentary topic proposals."""
    prompt = _build_ideas_prompt(count=count, focus=focus)
    data = call_llm_json(prompt, config, prefer_gemini=bool(config.gemini_api_key))
    raw_ideas = data.get("ideas")
    if not isinstance(raw_ideas, list) or not raw_ideas:
        raise ValueError("El LLM no devolvió la lista 'ideas'.")

    cleaned: list[dict[str, str]] = []
    for item in raw_ideas[:count]:
        if not isinstance(item, dict):
            continue
        tema = str(item.get("tema", "")).strip()
        if not tema:
            continue
        estilo = str(item.get("estilo_sugerido", "atlas")).strip().lower()
        if estilo not in {"atlas", "retro16"}:
            estilo = "atlas"
        cleaned.append(
            {
                "tema": tema,
                "tono_sugerido": str(item.get("tono_sugerido", "tecnico")).strip().lower(),
                "formato_sugerido": str(item.get("formato_sugerido", "short")).strip().lower(),
                "estilo_sugerido": estilo,
                "gancho": str(item.get("gancho", "")).strip(),
            }
        )
    if not cleaned:
        raise ValueError("No se obtuvieron ideas válidas.")
    return cleaned


def format_idea_card(idx: int, idea: dict[str, str]) -> str:
    """Format an idea card ending with 'Tema: ...' so worker.js callbacks extract it cleanly."""
    tone = "🔮 Místico" if idea.get("tono_sugerido") == "mistico" else "🔬 Técnico"
    fmt = "Largo 16:9" if idea.get("formato_sugerido") == "long" else "Corto 9:16"
    style = html.escape(idea.get("estilo_sugerido", "retro16"))
    gancho = html.escape(idea.get("gancho", ""))
    tema = html.escape(idea["tema"])
    return (
        f"💡 <b>Idea diaria #{idx}</b>\n"
        f"<b>Sugerencia:</b> {tone} · {fmt} · estilo <code>{style}</code>\n"
        + (f"<i>{gancho}</i>\n" if gancho else "")
        + f"\n<b>Tema:</b> {tema}"
    )


def send_daily_ideas(config: Config, count: int = 3, focus: str = "") -> list[dict[str, str]]:
    """Generate daily ideas and push interactive cards to Telegram."""
    ideas = generate_daily_ideas(config, count=count, focus=focus)
    send_message(
        f"🗞️ <b>Ideas diarias de nicho ganador ({len(ideas)} opciones · Atlas / Retro16)</b>\n"
        "Elige <b>1 o 2 máximo hoy</b> (espaciados 8h para cuidar el alcance en TikTok):",
        config,
    )
    keyboard = build_topic_step1_keyboard()
    for idx, idea in enumerate(ideas, start=1):
        send_message(format_idea_card(idx, idea), config, reply_markup=keyboard)
    print(f"✅ {len(ideas)} ideas diarias enviadas correctamente.")
    return ideas


def main() -> None:
    parser = argparse.ArgumentParser(description="Genera y envía ideas diarias verificadas a Telegram.")
    parser.add_argument("--count", type=int, default=3, help="Cantidad de ideas (1-6)")
    parser.add_argument("--focus", default="", help="Enfoque opcional (ej. folclore mexicano, ovnis)")
    args = parser.parse_args()

    cfg = load_config()
    send_daily_ideas(cfg, count=max(1, min(6, args.count)), focus=args.focus.strip())


if __name__ == "__main__":
    main()
