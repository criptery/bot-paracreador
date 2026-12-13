"""Generate fresh, non-repeating anti-hallucination documentary ideas with persistent history."""

from __future__ import annotations

import argparse
import datetime
import html
import json
import random
import re
import unicodedata
from pathlib import Path
from typing import Any

from .config import Config, load_config
from .script_gen import call_llm_json
from .telegram_client import send_message
from .vertex_ai import is_vertex_active

VALID_STYLES = {"atlas", "cinematic", "retro16"}
STYLE_BADGES: dict[str, str] = {
    "atlas": "🗺️ atlas",
    "cinematic": "🎬 cinematic (IA + fotos reales)",
    "retro16": "🕹️ retro16",
}

SUB_NICHE_POOL: tuple[str, ...] = (
    "Crónica histórica insólita: episodio médico, social o colectivo real documentado que parece ficción (Europa, Asia o América)",
    "Crónica histórica insólita: expedición olvidada, fallo épico de ingeniería o conflicto militar surrealista real",
    "Supervivencia extrema real: rescate imposible en bosque, montaña, desierto o selva que conmocionó a la prensa",
    "Supervivencia extrema y mar: náufragos reales, expediciones polares o desapariciones navales documentadas",
    "Caso humano real viral: desaparición o suceso insólito contemporáneo con fuerte debate en redes y explicación oficial",
    "Icono cultural o reliquia sagrada: imagen, templo o reliquia famosa con historia humana e investigación material real",
    "Arte y tesoros con historia: pintura robada, obra con secretos ocultos bajo rayos X o tesoro histórico perdido",
    "Manuscritos, códigos e inventos antiguos: textos sin descifrar o mecanismos antiguos adelantados a su época",
    "Ciencia asombrosa — Geología y clima: lagos explosivos, cráteres, el año sin verano o fenómenos atmosféricos extremos",
    "Ciencia asombrosa — Océano y espacio: sonidos abisales reales, anomalías magnéticas o señales astronómicas documentadas",
    "Ciencia asombrosa — Biología y naturaleza: especies imposibles, migraciones inexplicables o ecosistemas extremos reales",
    "Civilizaciones perdidas: ciudades subterráneas, metrópolis devoradas por la selva o imperios olvidados",
    "Hallazgos arqueológicos que reescriben la historia: estructuras megalíticas, tumbas intactas o escrituras perdidas",
    "Mitología mesoamericana o andina profunda: dioses, cosmogonía o epopeyas (Popol Vuh, mexica, inca, zapoteca)",
    "Mitología del mundo menos contada: relatos épicos nórdicos, egipcios, japoneses, celtas, mesopotámicos o africanos",
    "Expediente abierto documentado: misterio aeronáutico, naval o de radar oficial (sin abusar de clichés OVNI)",
)

STOPWORDS_KEY = {
    "el", "la", "los", "las", "un", "una", "de", "del", "en", "y", "o", "a",
    "al", "por", "para", "con", "sin", "sobre", "caso", "misterio", "leyenda",
    "enigma", "historia", "ovni", "incidente", "fenomeno", "supuesto", "supuesta",
}


def _norm_key(text: str) -> str:
    core = (text or "").split("(")[0].strip()
    decomposed = unicodedata.normalize("NFKD", core)
    ascii_low = "".join(ch for ch in decomposed if not unicodedata.combining(ch)).lower()
    tokens = [t for t in re.findall(r"[a-z0-9]+", ascii_low) if len(t) >= 3 and t not in STOPWORDS_KEY]
    return " ".join(tokens[:5]) or re.sub(r"[^a-z0-9]+", "", ascii_low)[:32]


def _is_topic_seen(candidate: str, history: list[str]) -> bool:
    cand_key = _norm_key(candidate)
    if not cand_key:
        return False
    cand_tokens = set(cand_key.split())
    for prev in history:
        prev_key = _norm_key(prev)
        if not prev_key:
            continue
        if cand_key == prev_key or cand_key in prev_key or prev_key in cand_key:
            return True
        prev_tokens = set(prev_key.split())
        if len(cand_tokens) >= 2 and len(cand_tokens & prev_tokens) >= max(2, min(len(cand_tokens), len(prev_tokens))):
            return True
    return False


def history_file_path(state_dir: Path) -> Path:
    return state_dir / "ideas_history.json"


def load_ideas_history(state_dir: Path) -> list[str]:
    path = history_file_path(state_dir)
    if not path.exists():
        return []
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(raw, dict) and isinstance(raw.get("topics"), list):
            return [str(t).strip() for t in raw["topics"] if str(t).strip()]
        if isinstance(raw, list):
            return [str(t).strip() for t in raw if str(t).strip()]
    except Exception:
        pass
    return []


def record_topics_in_history(state_dir: Path, topics: list[str], max_items: int = 120) -> Path:
    """Persist suggested, generated, or discarded topics so /ideas never repeats them."""
    path = history_file_path(state_dir)
    path.parent.mkdir(parents=True, exist_ok=True)
    existing = load_ideas_history(state_dir)
    for topic in topics:
        clean = str(topic or "").strip()
        if clean and not _is_topic_seen(clean, existing):
            existing.append(clean)
    trimmed = existing[-max_items:]
    payload = {
        "updated_at": datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds"),
        "topics": trimmed,
    }
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    return path


def build_topic_step1_keyboard() -> dict[str, Any]:
    """Inline buttons compatible with cloudflare_worker/worker.js Step 1 handler."""
    return {
        "inline_keyboard": [
            [
                {"text": "✨ Auto · Corto 9:16", "callback_data": "tone:auto:short"},
                {"text": "✨ Auto · Largo 16:9", "callback_data": "tone:auto:long"},
            ],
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


def _build_ideas_prompt(
    count: int,
    focus: str = "",
    avoid_topics: list[str] | None = None,
    chosen_subniches: list[str] | None = None,
) -> str:
    today = datetime.date.today().isoformat()
    focus_line = f"Enfoque adicional pedido hoy: {focus}.\n" if focus else ""
    subniches = chosen_subniches or random.sample(list(SUB_NICHE_POOL), k=min(count, len(SUB_NICHE_POOL)))
    subniche_lines = "\n".join(f"  {i + 1}. {sn}" for i, sn in enumerate(subniches))

    blacklist_block = ""
    if avoid_topics:
        recent = avoid_topics[-60:]
        blacklist_block = (
            "\nLISTA NEGRA ABSOLUTA (ESTOS TEMAS YA SE PROPUSIERON, CREARON O DESCARTARON — "
            "ESTÁ TERMINANTEMENTE PROHIBIDO REPETIRLOS O PROPONER VARIANTES SUYAS):\n"
            + "\n".join(f"  - {t}" for t in recent)
            + "\n"
        )

    return (
        f"Eres el director editorial del canal '@document_ai7' (hoy es {today}, semilla creativa #{random.randint(1000, 9999)}).\n"
        f"{focus_line}"
        f"Genera exactamente {count} propuestas TOTALMENTE FRESCAS, DIFERENTES ENTRE SÍ Y VERIFICABLES, "
        "asignando UNA propuesta a cada uno de estos sub-nichos rotativos de hoy:\n"
        f"{subniche_lines}\n"
        f"{blacklist_block}\n"
        "PROHIBIDO (fuera de nicho o clichés repetitivos):\n"
        "- PROHIBIDO concentrarte en avistamientos OVNI o leyendas rurales repetidas; busca verdadera diversidad global (América Latina, Europa, Asia, África, Oceanía, Ártico).\n"
        "- PROHIBIDO repetir clichés sobreexplotados (Triángulo de las Bermudas, Área 51, La Llorona, Chupacabras, Titanic, Chernóbil) ni temas ya incluidos en la lista negra.\n"
        "- Nada de chismes de celebridades modernas ni temas ligeros sin historia documental.\n\n"
        "REGLAS ESTRICTAS ANTI-ALUCINACIÓN Y CALIDAD V2:\n"
        "1. CADA tema DEBE existir en registros reales (archivos, prensa, ciencia, historia, mitología reconocida o Wikipedia en español/inglés) para que nuestro Deep Research encuentre fuentes verificables.\n"
        "2. CADA tema DEBE tener una imagen o protagonista visual potente para los primeros 3 segundos (un rescate, un hallazgo arqueológico, una reliquia, un fenómeno natural extremo o un mito épico).\n"
        "3. PROHIBIDO inventar nombres de personas o usar solo el nombre de una persona sin contexto.\n"
        "4. Formato OBLIGATORIO del campo 'tema':\n"
        "   'Nombre del Caso (Lugar exacto, época/año — Breve hecho verificable en máximo 12 palabras)'\n"
        "5. Evita violencia gráfica o suicidios.\n"
        "6. Elige el mejor 'estilo_sugerido' entre los 3 modos V2 activos (varíalos en las propuestas de hoy):\n"
        "   - 'atlas': casos geográficos, OVNI, rutas o anomalías de zona con mapa satelital + fotos reales.\n"
        "   - 'cinematic': cine documental combinando fotos históricas reales verificadas + reconstrucciones IA.\n"
        "   - 'retro16': leyendas oscuras, críptidos nocturnos y folclore en pixel art 16-bit SNES.\n"
        "7. Prioriza formato 'short' (90-110s viral para TikTok/Shorts/Reels; ocasionalmente sugiere 'long' si el caso da para documental extenso).\n\n"
        "Devuelve ÚNICAMENTE JSON válido con esta estructura exacta:\n"
        "{\n"
        '  "ideas": [\n'
        "    {\n"
        '      "tema": "Nombre (Lugar, época — Hecho verificable)",\n'
        '      "tono_sugerido": "auto, tecnico o mistico",\n'
        '      "formato_sugerido": "short o long",\n'
        '      "estilo_sugerido": "atlas, cinematic o retro16",\n'
        '      "gancho": "Pregunta o contraste brutal de 1 frase para los primeros 3 segundos"\n'
        "    }\n"
        "  ]\n"
        "}"
    )


def generate_daily_ideas(
    config: Config,
    count: int = 3,
    focus: str = "",
    avoid_topics: list[str] | None = None,
) -> list[dict[str, str]]:
    """Call Gemini/Groq at creative temperature to produce fresh, non-repeating verified proposals."""
    history = list(avoid_topics) if avoid_topics is not None else load_ideas_history(config.state_dir)
    collected: list[dict[str, str]] = []
    seen_now: list[str] = list(history)

    for attempt in range(2):
        needed = count - len(collected)
        if needed <= 0:
            break
        subniches = random.sample(list(SUB_NICHE_POOL), k=min(max(needed, 3), len(SUB_NICHE_POOL)))
        prompt = _build_ideas_prompt(
            count=max(needed, count),
            focus=focus,
            avoid_topics=seen_now,
            chosen_subniches=subniches,
        )
        data = call_llm_json(
            prompt,
            config,
            prefer_gemini=bool(config.gemini_api_key or is_vertex_active(config)),
            temperature=0.92 if attempt == 0 else 1.0,
        )
        raw_ideas = data.get("ideas")
        if not isinstance(raw_ideas, list) or not raw_ideas:
            continue

        for item in raw_ideas:
            if len(collected) >= count:
                break
            if not isinstance(item, dict):
                continue
            tema = str(item.get("tema", "")).strip()
            if not tema or _is_topic_seen(tema, seen_now):
                continue
            estilo = str(item.get("estilo_sugerido", "cinematic")).strip().lower()
            if estilo not in VALID_STYLES:
                estilo = "cinematic"
            collected.append(
                {
                    "tema": tema,
                    "tono_sugerido": str(item.get("tono_sugerido", "tecnico")).strip().lower(),
                    "formato_sugerido": str(item.get("formato_sugerido", "short")).strip().lower(),
                    "estilo_sugerido": estilo,
                    "gancho": str(item.get("gancho", "")).strip(),
                }
            )
            seen_now.append(tema)

    if not collected:
        raise ValueError("No se obtuvieron ideas nuevas válidas.")
    return collected


def format_idea_card(idx: int, idea: dict[str, str]) -> str:
    """Format an idea card ending with 'Tema: ...' so worker.js callbacks extract it cleanly."""
    raw_tone = str(idea.get("tono_sugerido") or "auto").strip().lower()
    tone = "🔮 Místico" if raw_tone == "mistico" else ("🔬 Técnico" if raw_tone == "tecnico" else "✨ Auto")
    fmt = "Largo 16:9" if idea.get("formato_sugerido") == "long" else "Corto 9:16"
    style_raw = str(idea.get("estilo_sugerido", "cinematic")).strip().lower()
    style = html.escape(STYLE_BADGES.get(style_raw, style_raw))
    gancho = html.escape(idea.get("gancho", ""))
    tema = html.escape(idea["tema"])
    return (
        f"💡 <b>Idea diaria #{idx}</b>\n"
        f"<b>Sugerencia:</b> {tone} · {fmt} · {style}\n"
        + (f"<i>{gancho}</i>\n" if gancho else "")
        + f"\n<b>Tema:</b> {tema}"
    )


def send_daily_ideas(config: Config, count: int = 3, focus: str = "") -> list[dict[str, str]]:
    """Generate fresh non-repeating ideas, persist them to history, and push interactive cards to Telegram."""
    ideas = generate_daily_ideas(config, count=count, focus=focus)
    record_topics_in_history(config.state_dir, [i["tema"] for i in ideas])
    send_message(
        f"🗞️ <b>Ideas diarias V2 — {len(ideas)} casos nuevos sin repetir</b>\n"
        "Cada idea se guarda en el historial para no volver a repetirse (la elijas o la descartes).\n"
        "Elige <b>1 o 2 máximo hoy</b> (espaciados 8h para cuidar el alcance en TikTok):",
        config,
    )
    keyboard = build_topic_step1_keyboard()
    for idx, idea in enumerate(ideas, start=1):
        send_message(format_idea_card(idx, idea), config, reply_markup=keyboard)
    print(f"✅ {len(ideas)} ideas diarias nuevas enviadas y registradas en historial.")
    return ideas


def main() -> None:
    parser = argparse.ArgumentParser(description="Genera y envía ideas diarias verificadas sin repetir a Telegram.")
    parser.add_argument("--count", type=int, default=3, help="Cantidad de ideas (1-6)")
    parser.add_argument("--focus", default="", help="Enfoque opcional (ej. folclore mexicano, ovnis)")
    args = parser.parse_args()

    cfg = load_config()
    send_daily_ideas(cfg, count=max(1, min(6, args.count)), focus=args.focus.strip())


if __name__ == "__main__":
    main()
