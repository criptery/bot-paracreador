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
from .publish_queue import DEFAULT_TZ_OFFSET_H, WEEKLY_FORMAT_WEEKDAYS, _parse_iso, load_queue
from .script_gen import call_llm_json
from .telegram_client import send_message
from .vertex_ai import is_vertex_active, vertex_generate_text

WEEKDAY_NAMES_ES: tuple[str, ...] = (
    "Lunes", "Martes", "Miércoles", "Jueves", "Viernes", "Sábado", "Domingo",
)
MONTH_NAMES_ES: tuple[str, ...] = (
    "Ene", "Feb", "Mar", "Abr", "May", "Jun", "Jul", "Ago", "Sep", "Oct", "Nov", "Dic",
)
FORMAT_LABELS_ES: dict[str, str] = {
    "micro": "🔥 Micro 40s (9:16)",
    "short": "⚡ Corto 9:16 (60–90s)",
    "long": "🎬 Largo 16:9 (4:30–5:30m)",
}

WEEKDAY_EDITORIAL_FOCUS: dict[int, str] = {
    0: "Artefacto imposible, ciencia misteriosa o personalidad famosa que sobrevivió a algo extremo (estilo Mecanismo de Anticitera, Clint Eastwood 1951). PROHIBIDO clima, nevadas o trivia sin misterio",
    1: "Folclore, leyenda o enigma de México y Latinoamérica (estilo Charro Negro, Nahual de Texcoco, OVNI en Córdoba)",
    2: "Caso global icónico de misterio o expediente con documentación extensa (estilo Betty y Barney Hill, Paso Dyatlov, Colonia Roanoke)",
    3: "Misterio histórico o suceso insólito famoso que se entienda en 40 segundos (estilo OVNI de la NASA en 1965, robo de la Mona Lisa en 1911)",
    4: "¿Fraude o real? Expediente OVNI o paranormal polémico con evidencia discutida (estilo Billy Meier, Roswell, Latoya Ammons)",
    5: "Historia, leyenda o icono religioso/cultural de México o Latinoamérica con documentación extensa (estilo Virgen de Guadalupe y la tilma, Caída de Tenochtitlan, Popol Vuh)",
    6: "Desaparición real o caso humano inquietante (estilo Ryker Webb, Mujer de Isdal, granja Perron de El Conjuro)",
}


def _format_for_weekday(weekday: int) -> str:
    for fmt, days in WEEKLY_FORMAT_WEEKDAYS.items():
        if weekday in days:
            return fmt
    return "short"


def _resolve_next_gap_target(
    state_dir: Path,
    tz_offset_hours: int = DEFAULT_TZ_OFFSET_H,
) -> dict[str, Any]:
    """Check publish_queue.json: if today has no scheduled/published video, target today; else find the next free day."""
    tz = datetime.timezone(datetime.timedelta(hours=tz_offset_hours))
    now_local = datetime.datetime.now(datetime.timezone.utc).astimezone(tz)
    today = now_local.date()

    occupied_days: set[str] = set()
    for it in load_queue(state_dir):
        if it.get("step") == "video" and it.get("status") in {"pending", "done"}:
            due = str(it.get("due_at") or "").strip()
            if due:
                try:
                    occupied_days.add(_parse_iso(due).astimezone(tz).date().isoformat())
                except Exception:
                    pass

    today_covered = today.isoformat() in occupied_days
    target_date = today
    if today_covered:
        for offset in range(1, 30):
            cand = today + datetime.timedelta(days=offset)
            if cand.isoformat() not in occupied_days:
                target_date = cand
                break

    target_fmt = _format_for_weekday(target_date.weekday())
    return {
        "today_label": f"{WEEKDAY_NAMES_ES[today.weekday()]} {today.day:02d}/{MONTH_NAMES_ES[today.month - 1]}",
        "target_label": f"{WEEKDAY_NAMES_ES[target_date.weekday()]} {target_date.day:02d}/{MONTH_NAMES_ES[target_date.month - 1]}",
        "today_covered": today_covered,
        "target_format": target_fmt,
        "target_format_label": FORMAT_LABELS_ES.get(target_fmt, FORMAT_LABELS_ES["short"]),
        "target_weekday": target_date.weekday(),
    }

VALID_STYLES = {"atlas", "cinematic", "retro16"}
STYLE_BADGES: dict[str, str] = {
    "atlas": "🗺️ atlas",
    "cinematic": "🎬 cinematic (IA + fotos reales)",
    "retro16": "🕹️ retro16",
}

SUB_NICHE_POOL: tuple[str, ...] = (
    "Expediente clásico de alto alcance mundial: caso famoso de misterio, abducción o fenómeno documentado (estilo Betty y Barney Hill, Paso de Dyatlov, Faro de las Islas Flannan)",
    "Desaparición histórica icónica: enigmas célebres que todo el mundo busca en YouTube (estilo Colonia de Roanoke, Amelia Earhart, Mary Celeste, Percy Fawcett / Ciudad Perdida de Z)",
    "Supervivencia extrema de fama mundial: tragedias y rescates reales que paralizaron al mundo (estilo Náufragos de los Andes, Juliane Koepcke, Ernest Shackleton, 33 mineros)",
    "Crónica histórica insólita muy buscada: episodios reales tan extremos que parecen ficción (estilo Plaga del Baile de 1518, Guerra del Emú, Año Sin Verano de 1816, Experimento Filadelfia)",
    "Enigma arqueológico o reliquia célebre: hallazgos icónicos con millones de búsquedas (estilo Mecanismo de Anticitera, Manuscrito Voynich, Göbekli Tepe, Derinkuyu, Maldición de Tutankamón)",
    "Civilizaciones y ciudades perdidas legendarias: historias épicas de imperios y catástrofes antiguas (estilo Pompeya minuto a minuto, Biblioteca de Alejandría, Caída de Tenochtitlan, Petra)",
    "Ciencia asombrosa y anomalías famosas: fenómenos naturales o espaciales virales (estilo Señal Wow!, Sonido Bloop, Lago Nyos, Ojo del Sahara, Luces de Hessdalen)",
    "Mitología épica icónica con trasfondo cultural profundo: grandes mitos universales (estilo Popol Vuh / Xibalbá, Ragnarok / Jörmungandr, Osiris y el Pesaje del Corazón, Quetzalcóatl, Mitología Japonesa)",
    "Iconos culturales, arte y tesoros con historia real: obras famosas, reliquias sagradas o robos legendarios con alto interés en búsquedas",
    "Misterios modernos virales y expedientes oficiales: casos reales contemporáneos con gran impacto en prensa y redes sociales",
    "Acontecimiento real impresionante de una personalidad icónica: episodio poco conocido y verificable de supervivencia, valentía, espionaje o ingenio vivido por una figura mundialmente famosa (estilo Clint Eastwood sobreviviendo a un accidente aéreo en 1951, Hedy Lamarr inventando la tecnología base del Wi-Fi, Christopher Lee comando en la Segunda Guerra Mundial, Roald Dahl piloto y espía, Harrison Ford rescatando excursionistas en helicóptero)",
    "Tendencia, efeméride o acontecimiento del día a día conectado con historia real: noticia cultural reciente, descubrimiento científico de esta semana, aniversario histórico de esta fecha o historia poco conocida de una figura que hoy está en boca de todos",
)

TRENDING_FOCUS_KEYWORDS = {
    "hoy", "tendencias", "tendencia", "actualidad", "noticias",
    "reciente", "virales", "viral", "efemerides",
}


def _is_trending_focus(focus: str) -> bool:
    tokens = set(_extract_tokens(focus or ""))
    return bool(tokens and (tokens & TRENDING_FOCUS_KEYWORDS))

STOPWORDS_KEY = {
    "el", "la", "los", "las", "un", "una", "de", "del", "en", "y", "o", "a",
    "al", "por", "para", "con", "sin", "sobre", "caso", "misterio", "leyenda",
    "enigma", "historia", "ovni", "incidente", "fenomeno", "supuesto", "supuesta",
}


def _extract_tokens(text: str, extra_stop: set[str] | None = None) -> list[str]:
    decomposed = unicodedata.normalize("NFKD", text or "")
    ascii_low = "".join(ch for ch in decomposed if not unicodedata.combining(ch)).lower()
    banned = STOPWORDS_KEY | (extra_stop or set())
    return [t for t in re.findall(r"[a-z0-9]+", ascii_low) if len(t) >= 3 and t not in banned]


def _norm_key(text: str) -> str:
    core = (text or "").split("(")[0].strip()
    tokens = _extract_tokens(core)
    if tokens:
        return " ".join(tokens[:5])
    decomposed = unicodedata.normalize("NFKD", core)
    ascii_low = "".join(ch for ch in decomposed if not unicodedata.combining(ch)).lower()
    return re.sub(r"[^a-z0-9]+", "", ascii_low)[:32]


def _is_topic_seen(candidate: str, history: list[str], ignore_focus: str = "") -> bool:
    focus_tokens = set(_extract_tokens(ignore_focus)) if (ignore_focus or "").strip() else set()
    if focus_tokens:
        c_tokens = _extract_tokens(candidate, extra_stop=focus_tokens)
        c_set = set(c_tokens)
        if not c_set:
            return False
        c_key = " ".join(c_tokens[:6])
        for prev in history:
            p_tokens = _extract_tokens(prev, extra_stop=focus_tokens)
            p_set = set(p_tokens)
            if not p_set:
                continue
            p_key = " ".join(p_tokens[:6])
            if c_key == p_key or (min(len(c_key), len(p_key)) >= 10 and (c_key in p_key or p_key in c_key)):
                return True
            if len(c_set) >= 2 and len(c_set & p_set) >= max(2, min(len(c_set), len(p_set))):
                return True
        return False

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


def record_topics_in_history(
    state_dir: Path,
    topics: list[str],
    max_items: int = 120,
    ignore_focus: str = "",
) -> Path:
    """Persist suggested, generated, or discarded topics so /ideas never repeats them."""
    path = history_file_path(state_dir)
    path.parent.mkdir(parents=True, exist_ok=True)
    existing = load_ideas_history(state_dir)
    for topic in topics:
        clean = str(topic or "").strip()
        if clean and not _is_topic_seen(clean, existing, ignore_focus=ignore_focus):
            existing.append(clean)
    trimmed = existing[-max_items:]
    payload = {
        "updated_at": datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds"),
        "topics": trimmed,
    }
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    return path


def build_topic_step1_keyboard(target_format: str = "short") -> dict[str, Any]:
    """Ultra-clean 1-tap Todo Auto buttons compatible with cloudflare_worker/worker.js ('go:auto:<fmt>:auto')."""
    tf = (target_format or "short").strip().lower()
    return {
        "inline_keyboard": [
            [
                {"text": "🔥 Micro Auto ⭐" if tf == "micro" else "🔥 Micro Auto", "callback_data": "go:auto:micro:auto"},
                {"text": "⚡ Corto Auto ⭐" if tf == "short" else "⚡ Corto Auto", "callback_data": "go:auto:short:auto"},
                {"text": "🎬 Largo Auto ⭐" if tf == "long" else "🎬 Largo Auto", "callback_data": "go:auto:long:auto"},
            ],
            [{"text": "❌ Descartar idea", "callback_data": "tone:cancel:0"}],
        ]
    }


def _research_focus_facts(focus: str, config: Config) -> str:
    """Lightweight live Google Search grounding for /ideas <focus> (or daily trending topics)."""
    clean_focus = (focus or "").strip()
    if not clean_focus or not is_vertex_active(config):
        return ""
    if _is_trending_focus(clean_focus):
        today = datetime.date.today().isoformat()
        prompt = (
            f"Hoy es {today}. Investiga en Google 5 a 6 acontecimientos REALES y verificables de hoy o de esta semana: "
            "descubrimientos científicos recientes, noticias culturales, efemérides históricas importantes de esta fecha "
            "o historias reales poco conocidas de personalidades que hoy están en tendencia.\n"
            "Cero chismes baratos de farándula y cero política partidista. "
            "Incluye fecha/año exacto, lugar y el dato clave verificable en 1-2 líneas cada uno. Máximo 350 palabras en español."
        )
    else:
        prompt = (
            f'Investiga en fuentes confiables 5 a 6 acontecimientos, episodios, anécdotas históricas o ángulos REALES, '
            f'sorprendentes y verificables sobre: "{clean_focus}".\n'
            "Para cada uno incluye: año exacto, lugar y hecho verificable en 1-2 líneas. "
            "Nada de chismes de farándula ni rumores sin fuente. Máximo 350 palabras en español."
        )
    try:
        brief, _sources, _model = vertex_generate_text(
            prompt, config, temperature=0.2, json_mode=False, use_google_search=True
        )
        return (brief or "").strip()[:2200]
    except Exception:
        return ""


def _load_analytics_hint(state_dir: Path) -> str:
    """Read editorial feedback hint from state/analytics_snapshot.json (produced by /stats)."""
    snap_path = state_dir / "analytics_snapshot.json"
    if not snap_path.exists():
        return ""
    try:
        raw = json.loads(snap_path.read_text(encoding="utf-8"))
        if isinstance(raw, dict):
            hint = str(raw.get("editorial_hint") or "").strip()
            if hint:
                return hint[:420]
            top = raw.get("top_titles") or []
            if isinstance(top, list) and top:
                return "Temas ganadores recientes: " + " | ".join(str(x)[:60] for x in top[:3])
    except Exception:
        pass
    return ""


def _build_ideas_prompt(
    count: int,
    focus: str = "",
    avoid_topics: list[str] | None = None,
    chosen_subniches: list[str] | None = None,
    target_format: str = "short",
    focus_facts: str = "",
    analytics_hint: str = "",
    weekday_focus: str = "",
) -> str:
    today = datetime.date.today().isoformat()
    clean_focus = (focus or "").strip()
    if clean_focus and _is_trending_focus(clean_focus):
        facts_block = (
            f"\nACONTECIMIENTOS Y TENDENCIAS VERIFICADAS HOY ({today}):\n{focus_facts.strip()}\n"
            if (focus_facts or "").strip()
            else ""
        )
        scope_block = (
            f"ENFOQUE DE ACTUALIDAD / TENDENCIAS DEL DÍA ({today}):\n"
            f"Convierte acontecimientos reales que están pasando hoy o esta semana —descubrimientos científicos recientes, "
            f"noticias culturales, efemérides históricas de esta fecha o historias poco conocidas de figuras que hoy están en tendencia— "
            f"en exactamente {count} ideas de video documentales verificables (cero política partidista ni chismes baratos).\n"
            f"{facts_block}"
        )
        variety_rule = (
            "2. Asegura variedad entre las 3 ideas de actualidad (ciencia, cultura/efeméride y personaje en tendencia) y respeta estrictamente la lista negra.\n"
        )
    elif clean_focus:
        facts_block = (
            f"\nHECHOS REALES VERIFICADOS EN GOOGLE SEARCH SOBRE ESTE ENFOQUE "
            f"(básate en estos hechos reales y no inventes):\n{focus_facts.strip()}\n"
            if (focus_facts or "").strip()
            else ""
        )
        scope_block = (
            f'ENFOQUE EXCLUSIVO PEDIDO POR EL USUARIO: "{clean_focus}".\n'
            f'REGLA OBLIGATORIA DE ENFOQUE: TODAS LAS {count} PROPUESTAS DEBEN TRATAR DIRECTAMENTE SOBRE "{clean_focus}", '
            "pero CADA UNA debe cubrir un ACONTECIMIENTO, EPISODIO, ANÉCDOTA HISTÓRICA O ÁNGULO COMPLETAMENTE DISTINTO Y VERIFICABLE "
            "(prohibido repetir el mismo suceso con distinto título).\n"
            f"{facts_block}"
        )
        variety_rule = (
            f"2. Asegura variedad de ángulos/épocas dentro de \"{clean_focus}\" (ej. supervivencia, carrera temprana, hechos poco conocidos, impacto histórico) y respeta estrictamente la lista negra.\n"
        )
    else:
        subniches = chosen_subniches or random.sample(list(SUB_NICHE_POOL), k=min(count, len(SUB_NICHE_POOL)))
        subniche_lines = "\n".join(f"  {i + 1}. {sn}" for i, sn in enumerate(subniches))
        hint_block = (
            f"\nSEÑALES DE AUDIENCIA REAL (PRIORIZAR ENFOQUES GANADORES SIN PERDER VARIEDAD):\n{analytics_hint.strip()}\n"
            if (analytics_hint or "").strip()
            else ""
        )
        weekday_block = (
            f"\n⭐ PRIORIDAD DEL DÍA (lo que mejor funciona con la audiencia este día): {weekday_focus.strip()}.\n"
            "La propuesta #1 DEBE pertenecer a esta prioridad; las demás mantienen variedad con los sub-nichos listados.\n"
            if (weekday_focus or "").strip()
            else ""
        )
        scope_block = (
            f"Genera exactamente {count} propuestas TOTALMENTE FRESCAS, DIFERENTES ENTRE SÍ Y VERIFICABLES, "
            "asignando UNA propuesta a cada uno de estos sub-nichos rotativos de hoy:\n"
            f"{subniche_lines}\n"
            f"{weekday_block}"
            f"{hint_block}"
        )
        variety_rule = (
            "2. Varía los nichos en cada entrega (NO metas 3 casos OVNI seguidos; mezcla misterio clásico, historia épica, supervivencia, arqueología, ciencia y mitología) y respeta estrictamente la lista negra.\n"
        )

    blacklist_block = ""
    if avoid_topics:
        recent = avoid_topics[-60:]
        blacklist_block = (
            "\nLISTA NEGRA ABSOLUTA (ESTOS TEMAS YA SE PROPUSIERON, CREARON O DESCARTARON — "
            "ESTÁ TERMINANTEMENTE PROHIBIDO REPETIRLOS O PROPONER VARIANTES SUYAS):\n"
            + "\n".join(f"  - {t}" for t in recent)
            + "\n"
        )

    tf = (target_format or "short").strip().lower()
    if tf == "micro":
        fmt_directive = (
            "FORMATO OBJETIVO OBLIGATORIO DE HOY: 'micro' (35–45 segundos 9:16 para máxima retención en TikTok/Reels).\n"
            "- Selecciona EXACTAMENTE 3 casos ideales para MICRO: UNA anomalía científica, paradoja real, objeto imposible, "
            "fenómeno natural extremo o misterio puntual ultra-viral que se entienda y golpee en 40 segundos "
            "(estilo Lago Nyos, Señal Wow!, Sonido Bloop, Mecanismo de Anticitera, Piedras Navegantes), "
            "o un episodio real asombroso y poco conocido vivido por una personalidad famosa (estilo Clint Eastwood accidente aéreo 1951, Hedy Lamarr Wi-Fi).\n"
            "- EVITA sagas históricas largas con 15 personajes que no quepan en 40 segundos.\n"
            "- EVITA trivia climática o curiosidades sin misterio (ej. una nevada inusual): en TikTok no retienen.\n"
            "- Pon 'formato_sugerido': 'micro' en TODAS las propuestas."
        )
    elif tf == "long":
        fmt_directive = (
            "FORMATO OBJETIVO OBLIGATORIO DE HOY: 'long' (documental 16:9 de 4:30–5:30 min para YouTube).\n"
            "- DOCUMENTACIÓN EXTENSA OBLIGATORIA (CERO RELLENO): CADA tema DEBE tener suficiente historia real verificable "
            "para 4 actos distintos SIN repetirse: (a) antecedentes y contexto, (b) desarrollo con personajes reales y cronología, "
            "(c) investigación oficial o giro clave, y (d) secuelas, impacto cultural o teorías.\n"
            "- Prioriza casos ICÓNICOS de altísimo alcance mundial que la gente busca en YouTube "
            "(estilo Paso de Dyatlov, Faro de las Islas Flannan, Mary Celeste, Náufragos de los Andes, Pompeya, Derinkuyu).\n"
            "- Pon 'formato_sugerido': 'long' en TODAS las propuestas."
        )
    else:
        fmt_directive = (
            "FORMATO OBJETIVO OBLIGATORIO DE HOY: 'short' (60–90 segundos 9:16 con giro fuerte).\n"
            "- Selecciona casos reales con un GIRO narrativo potente, testimonio oficial desconcertante, leyenda icónica "
            "o un acontecimiento extraordinario real vivido por una figura célebre (supervivencia, espionaje, rescate o invento) "
            "que brille en 1m 30s sin quedar apretada ni con relleno (estilo Pascagoula, Ryker Webb, Plaga del Baile, Guerra del Emú).\n"
            "- Pon 'formato_sugerido': 'short' en TODAS las propuestas."
        )

    return (
        f"Eres el director editorial del canal '@document_ai7' (hoy es {today}, semilla creativa #{random.randint(1000, 9999)}).\n"
        f"{fmt_directive}\n\n"
        f"{scope_block}"
        f"{blacklist_block}\n"
        "REGLAS ESTRICTAS ANTI-ALUCINACIÓN Y CALIDAD V2:\n"
        "1. PRIORIZA TEMAS ICÓNICOS Y RECONOCIBLES que la audiencia YA busca en YouTube/TikTok; evita temas hiper-locales que nadie buscaría.\n"
        f"{variety_rule}"
        "3. CADA tema DEBE tener una imagen o protagonista visual icónico para la portada y los primeros 3 segundos.\n"
        "4. PROHIBIDO inventar nombres de personas o usar solo el nombre de una persona sin contexto.\n"
        "5. Formato OBLIGATORIO del campo 'tema':\n"
        "   'Nombre del Caso Icónico (Lugar exacto, época/año — Hecho o enigma central en máximo 12 palabras)'\n"
        "6. Evita violencia gráfica o suicidios.\n"
        "7. Nada de chismes de farándula ni romances; si el tema involucra a una celebridad, DEBE ser un acontecimiento histórico, de supervivencia, ciencia o valentía real y verificable con fecha y lugar concretos (jamás solo el nombre de la persona).\n"
        "8. Elige el mejor 'estilo_sugerido' entre 'cinematic', 'atlas' o 'retro16'.\n"
        "9. REGLA DE GANCHO (PRIMEROS 5 SEGUNDOS — NOMBRE DEL FOCO AL FRENTE Y SIN REPETIR): en temas de personalidades o actualidad, el campo 'gancho' DEBE mencionar el nombre exacto de la persona o foco dentro de las primeras 6 palabras. Además, las 3 ideas de esta entrega DEBEN usar 3 estructuras de apertura DISTINTAS (rotando entre '¿Sabías que [Nombre]...?', 'Antes de ser famoso, [Nombre]...', '[Nombre] sobrevivió a / logró...', 'Casi nadie sabe que [Nombre]...', '[Nombre] en [Año]: ...', 'Un accidente/suceso estuvo a punto de cambiar a [Nombre]...'). PROHIBIDO empezar las 3 ideas con '¿Sabías que...?'.\n\n"
        "Devuelve ÚNICAMENTE JSON válido con esta estructura exacta:\n"
        "{\n"
        '  "ideas": [\n'
        "    {\n"
        '      "tema": "Nombre (Lugar, época — Hecho verificable)",\n'
        '      "tono_sugerido": "auto, tecnico o mistico",\n'
        f'      "formato_sugerido": "{tf}",\n'
        '      "estilo_sugerido": "atlas, cinematic o retro16",\n'
        '      "gancho": "Gancho máx 14 palabras con el NOMBRE del foco en las primeras 6 palabras y fórmula distinta en cada idea"\n'
        "    }\n"
        "  ]\n"
        "}"
    )


def generate_daily_ideas(
    config: Config,
    count: int = 3,
    focus: str = "",
    avoid_topics: list[str] | None = None,
    target_format: str = "short",
    weekday_focus: str = "",
) -> list[dict[str, str]]:
    """Call Gemini/Groq at creative temperature to produce fresh, non-repeating verified proposals."""
    history = list(avoid_topics) if avoid_topics is not None else load_ideas_history(config.state_dir)
    collected: list[dict[str, str]] = []
    seen_now: list[str] = list(history)

    clean_focus = (focus or "").strip()
    focus_facts = _research_focus_facts(clean_focus, config) if clean_focus else ""
    analytics_hint = "" if clean_focus else _load_analytics_hint(config.state_dir)

    for attempt in range(2):
        needed = count - len(collected)
        if needed <= 0:
            break
        subniches = (
            []
            if clean_focus
            else random.sample(list(SUB_NICHE_POOL), k=min(max(needed, 3), len(SUB_NICHE_POOL)))
        )
        prompt = _build_ideas_prompt(
            count=max(needed, count),
            focus=clean_focus,
            avoid_topics=seen_now,
            chosen_subniches=subniches,
            target_format=target_format,
            focus_facts=focus_facts,
            analytics_hint=analytics_hint,
            weekday_focus="" if clean_focus else weekday_focus,
        )
        data = call_llm_json(
            prompt,
            config,
            prefer_gemini=bool(config.gemini_api_key or is_vertex_active(config)),
            temperature=0.65 if clean_focus else (0.92 if attempt == 0 else 1.0),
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
            if not tema or _is_topic_seen(tema, seen_now, ignore_focus=clean_focus):
                continue
            estilo = str(item.get("estilo_sugerido", "cinematic")).strip().lower()
            if estilo not in VALID_STYLES:
                estilo = "cinematic"
            collected.append(
                {
                    "tema": tema,
                    "tono_sugerido": str(item.get("tono_sugerido", "auto")).strip().lower(),
                    "formato_sugerido": target_format if target_format in {"micro", "short", "long"} else str(item.get("formato_sugerido", "short")).strip().lower(),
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
    fmt_raw = str(idea.get("formato_sugerido") or "short").strip().lower()
    fmt = FORMAT_LABELS_ES.get(fmt_raw, "⚡ Corto 9:16 (60–90s)")
    style_raw = str(idea.get("estilo_sugerido", "cinematic")).strip().lower()
    style = html.escape(STYLE_BADGES.get(style_raw, style_raw))
    gancho = html.escape(idea.get("gancho", ""))
    tema = html.escape(idea["tema"])
    return (
        f"💡 <b>Idea diaria #{idx}</b>\n"
        f"<b>Sugerencia:</b> {fmt} · ✨ Auto-Director\n"
        + (f"<i>{gancho}</i>\n" if gancho else "")
        + f"\n<b>Tema:</b> {tema}"
    )


def send_daily_ideas(config: Config, count: int = 3, focus: str = "") -> list[dict[str, str]]:
    """Generate fresh non-repeating ideas matched to the next free weekly calendar slot and send to Telegram."""
    clean_focus = (focus or "").strip()
    gap = _resolve_next_gap_target(config.state_dir)
    target_fmt = str(gap["target_format"])
    weekday_focus = "" if clean_focus else WEEKDAY_EDITORIAL_FOCUS.get(int(gap.get("target_weekday", -1)), "")
    ideas = generate_daily_ideas(
        config,
        count=count,
        focus=clean_focus,
        target_format=target_fmt,
        weekday_focus=weekday_focus,
    )
    record_topics_in_history(
        config.state_dir,
        [i["tema"] for i in ideas],
        ignore_focus=clean_focus,
    )

    focus_header = f"🎯 <b>Enfoque pedido:</b> {html.escape(clean_focus)}\n" if clean_focus else ""
    if gap["today_covered"]:
        slot_line = (
            f"✅ <b>Hoy ({gap['today_label']})</b> ya tiene video en <code>/cola</code>.\n"
            f"📅 <b>Próximo hueco libre:</b> {gap['target_label']} → <b>{gap['target_format_label']}</b>"
        )
    else:
        slot_line = (
            f"📅 <b>Hoy ({gap['today_label']})</b> aún está libre en <code>/cola</code> → "
            f"<b>{gap['target_format_label']}</b>"
        )

    priority_line = (
        f"⭐ <b>Prioridad del día:</b> {html.escape(weekday_focus.split(' (')[0])}\n"
        if weekday_focus
        else ""
    )
    send_message(
        f"🗞️ <b>Ideas diarias V2 — {len(ideas)} casos nuevos sin repetir</b>\n"
        f"{focus_header}"
        f"{slot_line}\n"
        f"{priority_line}"
        "Toca el botón con ⭐ para crear directo en <b>Todo Auto</b> (1 video/día):",
        config,
    )
    keyboard = build_topic_step1_keyboard(target_format=target_fmt)
    for idx, idea in enumerate(ideas, start=1):
        send_message(format_idea_card(idx, idea), config, reply_markup=keyboard)
    print(
        f"✅ {len(ideas)} ideas diarias nuevas ({target_fmt} para {gap['target_label']}) enviadas y registradas en historial."
    )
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
