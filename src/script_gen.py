"""V2 Script generator: Deep Research/NotebookLM dossier grounding, biome lock, Atlas metadata, Veo hero tagging."""

from __future__ import annotations

import json
import re
import time
from pathlib import Path
from typing import Any

import requests
from groq import Groq

from .config import Config
from .vertex_ai import is_vertex_active, vertex_generate_text

PREFERRED_GROQ_MODELS = [
    "llama-3.3-70b-versatile",
    "openai/gpt-oss-120b",
    "openai/gpt-oss-20b",
    "qwen/qwen3-32b",
    "llama-3.1-8b-instant",
]

EXCLUDED_GROQ_MODELS = {
    "whisper-large-v3",
    "whisper-large-v3-turbo",
    "meta-llama/llama-prompt-guard-2-22m",
    "meta-llama/llama-prompt-guard-2-86m",
    "openai/gpt-oss-safeguard-20b",
    "canopylabs/orpheus-arabic-saudi",
    "canopylabs/orpheus-v1-english",
}

VALID_BIOMES = {"desert", "forest", "mountain", "ocean", "urban", "medieval", "ruins", "arctic"}
ACTIVE_VISUAL_STYLES = ("cinematic", "atlas", "retro16")

VALID_ARCHETYPES = ("mito", "expediente", "cronica", "ciencia", "civilizacion", "retrato")

ARCHETYPE_LABELS: dict[str, str] = {
    "mito": "📜 Códice Vivo · Relato Mitológico",
    "expediente": "🕵️ Thriller In Media Res · Expediente",
    "cronica": "⏱️ Bitácora Minuto a Minuto · Crónica",
    "ciencia": "🧪 Ensayo de Paradoja · Ciencia",
    "civilizacion": "🏛️ Efecto Dominó · Mundo Perdido",
    "retrato": "🖼️ Retrato Íntimo · Icono Cultural",
}

FOCUS_HOOK_FORMULAS: tuple[str, ...] = (
    "Pregunta directa: '¿Sabías que [Nombre/Foco] ...?'",
    "Antes de la fama: 'Antes de ser famoso, [Nombre/Foco] casi ...'",
    "Acción directa al frente: '[Nombre/Foco] sobrevivió a / enfrentó / descubrió ...'",
    "Nombre + detonante + fecha: '[Nombre/Foco] vivió algo que casi nadie conoce en [Año]...'",
    "Verdad oculta: 'Casi nadie sabe que [Nombre/Foco] ...'",
    "Peligro límite: 'Un accidente / una noche estuvo a punto de borrar a [Nombre/Foco] de la historia...'",
    "Doble faceta / contraste: 'Mucho antes de [su faceta conocida], [Nombre/Foco] ...'",
)


def _pick_focus_hook_formula(topic: str) -> str:
    """Deterministically rotate 5-second focus-first hook formulas across videos to prevent repetition."""
    import hashlib

    digest = hashlib.md5((topic or "").strip().lower().encode("utf-8")).digest()
    idx = int.from_bytes(digest[:4], "big") % len(FOCUS_HOOK_FORMULAS)
    return FOCUS_HOOK_FORMULAS[idx]

# 1-to-1 coupling: each narrative archetype owns a distinct script format AND a distinct Alnilam vocal delivery
SCRIPT_STYLE_BLUEPRINTS: dict[str, dict[str, str]] = {
    "mito": {
        "script_style": "codice_vivo",
        "narration_delivery": "epico_inmersivo",
        "voice_tone": "mistico",
        "default_visual": "cinematic",
        "grammar": (
            "FORMATO DE GUION 'CÓDICE VIVO / TRADICIÓN ORAL' (Storytelling literario puro): "
            "escribe con imágenes sensoriales vivas (fuego, piedra, obsiana, viento), verbos de acción directa "
            "y ritmo cinematográfico ágil. CERO lenguaje de expediente, CERO escepticismo y CERO explicaciones académicas secas."
        ),
    },
    "expediente": {
        "script_style": "in_media_res",
        "narration_delivery": "suspenso_tenso",
        "voice_tone": "tecnico",
        "default_visual": "atlas",
        "grammar": (
            "FORMATO DE GUION 'THRILLER IN MEDIA RES' (estilo Lemmino / documental de suspenso): "
            "la Escena 1 lanza al espectador EN MITAD del instante más tenso sin preámbulos; la Escena 2 hace un "
            "corte temporal hacia atrás («Horas antes…» / «Todo había empezado cuando…») para reconstruir las pistas "
            "hasta regresar al punto crítico con la pieza que faltaba."
        ),
    },
    "cronica": {
        "script_style": "cronica_forense",
        "narration_delivery": "cronista_urgente",
        "voice_tone": "tecnico",
        "default_visual": "cinematic",
        "grammar": (
            "FORMATO DE GUION 'BITÁCORA FORENSE MINUTO A MINUTO' (estilo CartoVerso / Damián Kuc): "
            "avanza por marcas concretas de tiempo y lugar; trata cartas, crónicas, médicos o testigos como "
            "personajes activos en presente histórico («Es julio de 1518. En medio de la plaza…»). Ritmo eléctrico."
        ),
    },
    "ciencia": {
        "script_style": "ensayo_paradoja",
        "narration_delivery": "analitico_curioso",
        "voice_tone": "tecnico",
        "default_visual": "cinematic",
        "grammar": (
            "FORMATO DE GUION 'ENSAYO DE PARADOJA' (estilo Veritasium / Vox): "
            "abre con una contradicción que desafía la intuición, avanza encadenando micro-preguntas donde cada "
            "respuesta abre una pregunta más grande, desmonta la creencia superficial y revela el mecanismo real con asombro."
        ),
    },
    "civilizacion": {
        "script_style": "efecto_domino",
        "narration_delivery": "revelador_agil",
        "voice_tone": "tecnico",
        "default_visual": "atlas",
        "grammar": (
            "FORMATO DE GUION 'EFECTO DOMINÓ' (Micro-ensayo arqueológico/histórico): "
            "parte de un hallazgo físico concreto (una piedra tallada, una inscripción, una ruina imposible) y "
            "muestra eslabón por eslabón cómo ese detalle obligó a reescribir la historia de toda una civilización."
        ),
    },
    "retrato": {
        "script_style": "retrato_icono",
        "narration_delivery": "intimo_emotivo",
        "voice_tone": "mistico",
        "default_visual": "cinematic",
        "grammar": (
            "FORMATO DE GUION 'RETRATO ÍNTIMO DE UN SÍMBOLO / ICONO' (biografía cultural o aparición histórica): "
            "abre haciendo foco directo en la imagen, reliquia, obra o figura central (ej. el ayate de la Virgen de Guadalupe, "
            "un retrato, un manuscrito), explora el momento humano e histórico de su origen y revela por qué se convirtió "
            "en un símbolo capaz de mover millones de personas, con respeto cultural absoluto."
        ),
    },
}

CHANNEL_PERSONALITY_AC = (
    "PERSONALIDAD DEL CANAL (TONO A — CONVERSACIONAL CLARO TIPO PODCAST / DAMIÁN KUC): "
    "habla en español cotidiano, natural, directo y cercano — como alguien inteligente contándote una historia "
    "fascinante frente a frente, con rigor documental pero CERO palabras rebuscadas de diccionario viejo "
    "(PROHIBIDO decir 'infante', 'parajes', 'cuadro ambiental nocturno', 'suspicacia', 'inexorablemente', "
    "'perifoneo', 'idiosincrasia', 'acervo', 'verosimilitud', 'coyuntura' o 'acontecer'; di 'niño', 'bosque', "
    "'el frío de la noche', 'sospechas', 'sin detenerse'). "
    "PROHIBIDO USAR MULETILLAS ROBÓTICAS: jamás escribas 'el clímax de la historia', 'llega el clímax', "
    "'los expertos antropólogos sugieren', 'los antropólogos sugieren', 'los científicos sugieren', "
    "'los expertos señalan', 'la situación dio un giro cuando', 'el giro ocurre cuando', 'aquí viene el giro', "
    "'en conclusión', 'para resumir' ni 'acto dos/tres'. Nombra directamente el hecho, la fuente o la persona real."
)


def _clean_cover_hook(raw: str, fallback: str = "", max_chars: int = 68) -> str:
    """Keep cover hook complete without ever chopping mid-word or leaving dangling prepositions."""
    text = " ".join((raw or "").strip().split())
    if not text:
        text = " ".join((fallback or "").strip().split())
    if not text:
        return "EXPEDIENTE ABIERTO"
    if len(text) <= max_chars:
        if "¿" in text and "?" not in text:
            text = f"{text.rstrip('.,;:') }?"
        return text
    # Trim cleanly at word boundary and drop trailing articles/prepositions
    dangling = {"el", "la", "los", "las", "un", "una", "en", "de", "del", "al", "por", "para", "con", "sin", "que", "su", "y", "o", "a"}
    had_q = "¿" in text or "?" in text
    words = text.rstrip("?!.,;: ").split()
    kept: list[str] = []
    for w in words:
        cand = " ".join(kept + [w])
        if len(cand) > (max_chars - (1 if had_q else 0)):
            break
        kept.append(w)
    while len(kept) > 2 and kept[-1].lower().strip("¿¡.,;:") in dangling:
        kept.pop()
    result = " ".join(kept).rstrip(".,;:")
    if had_q and not result.endswith("?"):
        result += "?"
    return result or text[:max_chars].strip()


def slugify_topic(topic: str) -> str:
    clean = re.sub(r"[^a-zA-Z0-9]+", "-", topic.lower()).strip("-")
    return clean[:48] or "documental"


def strip_narration_artifacts(narration: str) -> str:
    """Strip accidental production tags ('ESCENA HÉROE:', 'Escena 1:') and channel intros."""
    cleaned = narration.strip()
    patterns = [
        r"^(?:escena\s+(?:h[eé]roe|\d+)|clip\s+h[eé]roe|toma\s+\d+|narraci[oó]n)[\s,:;.!\-—]+",
        r"^(?:hola[\s,!¡.]*)?(?:bienvenidos|bienvenido|hoy|en\s+este\s+(?:video|episodio|documental))\s+(?:a|en)\s+['\"“”]?document[_\s-]?ai['\"“”]?[\s,:;.!\-—]*",
        r"^(?:hola[\s,!¡.]*)?en\s+['\"“”]?document[_\s-]?ai['\"“”]?[\s,:;.!\-—]*",
        r"^bienvenidos\s+(?:a\s+un\s+nuevo\s+video|al\s+canal)[\s,:;.!\-—]*",
    ]
    for _ in range(2):
        for pat in patterns:
            updated = re.sub(pat, "", cleaned, flags=re.IGNORECASE).strip()
            if updated and len(updated) >= 12:
                cleaned = updated[0].upper() + updated[1:]
    return cleaned


def strip_json_fences(raw: str) -> str:
    cleaned = raw.strip()
    if cleaned.startswith("```"):
        parts = cleaned.split("```")
        if len(parts) >= 2:
            cleaned = parts[1].strip()
            if cleaned.lower().startswith("json"):
                cleaned = cleaned[4:].strip()
    start = cleaned.find("{")
    end = cleaned.rfind("}")
    if start != -1 and end > start:
        return cleaned[start : end + 1]
    return cleaned


def detect_groq_models(client: Groq) -> list[str]:
    ordered: list[str] = []
    try:
        models = client.models.list()
        active = {m.id for m in models.data if getattr(m, "active", True)}
        for candidate in PREFERRED_GROQ_MODELS:
            if candidate in active:
                ordered.append(candidate)
        for m in sorted(active):
            if m not in EXCLUDED_GROQ_MODELS and m not in ordered:
                ordered.append(m)
    except Exception:
        pass
    return ordered or ["llama-3.3-70b-versatile", "openai/gpt-oss-20b"]


def _call_groq(prompt: str, api_key: str, model: str, temperature: float = 0.35) -> str:
    client = Groq(api_key=api_key)
    kwargs: dict[str, Any] = {
        "messages": [{"role": "user", "content": prompt}],
        "model": model,
        "max_completion_tokens": 8192,
        "temperature": temperature,
        "response_format": {"type": "json_object"},
    }
    try:
        resp = client.chat.completions.create(**kwargs)
    except Exception:
        kwargs.pop("response_format", None)
        resp = client.chat.completions.create(**kwargs)
    return resp.choices[0].message.content or ""


def _call_gemini(prompt: str, api_key: str, model: str, temperature: float = 0.35) -> str:
    url = (
        "https://generativelanguage.googleapis.com/v1beta/models/"
        f"{model}:generateContent?key={api_key}"
    )
    payload = {
        "contents": [{"parts": [{"text": prompt}]}],
        "generationConfig": {"temperature": temperature, "responseMimeType": "application/json"},
    }
    resp = requests.post(url, json=payload, timeout=75)
    resp.raise_for_status()
    data = resp.json()
    return data["candidates"][0]["content"]["parts"][0]["text"]


def call_llm_json(
    prompt: str,
    config: Config,
    prefer_gemini: bool = True,
    temperature: float = 0.35,
) -> dict[str, Any]:
    """Call Vertex AI Gemini, AI Studio Gemini, or Groq with retries and strict JSON extraction."""
    groq_providers: list[tuple[str, str]] = []
    gemini_providers: list[tuple[str, str]] = []
    use_vertex = is_vertex_active(config)

    if use_vertex:
        gemini_providers.append(("vertex", config.gemini_model or "gemini-2.5-flash"))
    elif config.gemini_api_key:
        for gm in (config.gemini_model, "gemini-3.8-flash", "gemini-2.5-flash"):
            if ("gemini", gm) not in gemini_providers:
                gemini_providers.append(("gemini", gm))
    if config.groq_api_key:
        for m in detect_groq_models(Groq(api_key=config.groq_api_key))[:3]:
            groq_providers.append(("groq", m))

    providers = (gemini_providers + groq_providers) if prefer_gemini else (groq_providers + gemini_providers)
    if not providers:
        raise RuntimeError("Configura GCP_SA_JSON (Vertex), GEMINI_API_KEY o GROQ_API_KEY para generar el guion V2.")

    last_err = "Sin respuesta"
    for provider, model in providers:
        for attempt in range(3):
            try:
                if provider == "vertex":
                    raw, _, _ = vertex_generate_text(
                        prompt, config, temperature=temperature, json_mode=True, use_google_search=False
                    )
                elif provider == "gemini":
                    raw = _call_gemini(prompt, config.gemini_api_key, model, temperature=temperature)
                else:
                    raw = _call_groq(prompt, config.groq_api_key, model, temperature=temperature)
                parsed = json.loads(strip_json_fences(raw))
                if isinstance(parsed, dict):
                    return parsed
            except Exception as exc:
                last_err = f"{provider}/{model}: {exc}"
                if any(tok in str(exc) for tok in ("404", "400", "401", "403", "decommissioned", "Permiso denegado")):
                    break
                time.sleep(2 * (attempt + 1))
    raise RuntimeError(f"No se pudo generar JSON válido: {last_err}")


def select_hero_scene_indices(num_scenes: int, hero_budget: int) -> set[int]:
    """Deterministically pick the highest-impact scenes (Hook, Climax, Finale) for Veo 3.1."""
    if num_scenes <= 0 or hero_budget <= 0:
        return set()
    if hero_budget >= num_scenes:
        return set(range(num_scenes))
    if hero_budget == 1:
        return {0}
    if hero_budget == 2:
        return {0, max(1, num_scenes // 2)}
    finale_idx = max(1, num_scenes - 2)
    chosen = {0, finale_idx}
    remaining = hero_budget - len(chosen)
    for k in range(1, remaining + 1):
        mid = round(finale_idx * k / (remaining + 1))
        chosen.add(max(1, min(finale_idx - 1, mid)))
    return chosen


def load_dossier_text(dossier_path: Path | None, max_chars: int = 12000) -> str:
    if dossier_path is None or not dossier_path.exists():
        return ""
    return dossier_path.read_text(encoding="utf-8", errors="ignore").strip()[:max_chars]


def _style_visual_direction(visual_style: str) -> str:
    if visual_style == "atlas":
        return "Archival documentary photography and historical scenes for dark Atlas PiP cards (no pixel art, no text)"
    if visual_style == "retro16":
        return "16-bit SNES atmospheric pixel art documentary illustration (no text, no HUD)"
    return (
        "Dark cinematic documentary cinematography blended with authentic historical photography, "
        "35mm anamorphic lens, moody volumetric lighting, photorealistic historical & cultural accuracy, zero text or watermarks"
    )


def _heuristic_visual_style(topic: str, dossier: str, archetype: str) -> str:
    """Pick the ideal visual style ('atlas', 'cinematic', or 'retro16') from topic + Deep Research dossier."""
    blob = f"{topic} {dossier}".lower()
    geo_hits = sum(
        1
        for k in (
            "isla", "estrecho", "océano", "oceano", "ruta", "expedición", "expedicion",
            "frontera", "marina", "radar", "vuelo", "coordenadas", "triángulo", "triangulo",
            "desierto de", "antártida", "antartida", "mapa", "territorio",
        )
        if k in blob
    )
    if geo_hits >= 2 or (archetype == "expediente" and geo_hits >= 1):
        return "atlas"
    if any(k in blob for k in ("videojuego", "arcade", "16-bit", "leyenda urbana de internet", "creepypasta")):
        return "retro16"
    return SCRIPT_STYLE_BLUEPRINTS.get(archetype, {}).get("default_visual", "cinematic")


def _heuristic_archetype(topic: str, dossier: str = "") -> str:
    """Deterministic zero-LLM fallback classifier grounded on topic + dossier text."""
    blob = f"{topic} {dossier}".lower()
    if any(k in blob for k in ("virgen de guadalupe", "aparición", "aparicion", "santo", "santa ", "reliquia sagrada", "tilma", "juan diego", "biografía", "biografia", "pintura", "retrato")):
        return "retrato"
    if any(k in blob for k in ("popol vuh", "mito", "mitolog", "leyenda", "dioses", "dios ", "inframundo", "xibalb", "quetzalc", "charro negro", "llorona", "folclor", "deidad", "héroes gemelos", "heroes gemelos", "nahual")):
        return "mito"
    if any(k in blob for k in ("civilizaci", "ciudad perdida", "ruinas", "pirámide", "piramide", "templo", "arqueolog", "göbekli", "gobekli", "atlántida", "atlantida", "catacumb", "antiguo imperio")):
        return "civilizacion"
    if any(k in blob for k in ("fenómeno natural", "fenomeno natural", "geolog", "plasma", "atmósfer", "atmosfer", "acústic", "acustic", "ojo del sahara", "hessdalen", "biolog", "científico", "cientifico", "anomalía magnética", "anomalia magnetica")):
        return "ciencia"
    if any(k in blob for k in ("plaga del baile", "1518", "guerra del em", "crónica", "cronica", "históric", "historic", "expedición", "expedicion", "naufragio", "siglo xvi", "siglo xvii", "siglo xviii", "siglo xix", "medieval", "tragedia real")):
        return "cronica"
    return "expediente"


def classify_editorial_plan(
    topic: str,
    dossier: str,
    config: Config,
) -> tuple[str, str, str, str]:
    """Stage 2 (post-Deep Research): choose (archetype, effective_tone, resolved_visual_style, reason)."""
    req_tone = (config.narrative_tone or "auto").strip().lower()
    req_vis = (config.visual_style or "auto").strip().lower()
    fixed_vis = req_vis if req_vis in ACTIVE_VISUAL_STYLES else ""

    if req_tone in VALID_ARCHETYPES:
        bp = SCRIPT_STYLE_BLUEPRINTS[req_tone]
        vis = fixed_vis or _heuristic_visual_style(topic, dossier, req_tone)
        return req_tone, bp["voice_tone"], vis, f"Estilo '{req_tone}' seleccionado"

    if req_tone == "mistico":
        arch = "retrato" if _heuristic_archetype(topic, dossier) == "retrato" else "mito"
        vis = fixed_vis or _heuristic_visual_style(topic, dossier, arch)
        return arch, "mistico", vis, "Modo místico seleccionado manualmente"

    allowed = VALID_ARCHETYPES if req_tone == "auto" else ("expediente", "cronica", "ciencia", "civilizacion")
    fallback_arch = _heuristic_archetype(topic, dossier)
    if fallback_arch not in allowed:
        fallback_arch = "expediente"
    fallback_vis = fixed_vis or _heuristic_visual_style(topic, dossier, fallback_arch)

    if (config.gemini_api_key or config.groq_api_key or is_vertex_active(config)) and req_tone == "auto":
        opts_desc = "\n".join(
            f'- "{k}": {ARCHETYPE_LABELS[k]} ({SCRIPT_STYLE_BLUEPRINTS[k]["script_style"]})' for k in allowed
        )
        cls_prompt = (
            "Eres el director editorial de un canal documental. Con base ÚNICAMENTE en el dossier de Deep Research, "
            "elige el ARQUETIPO DE GUION + NARRACIÓN y el ESTILO VISUAL más orgánicos para esta historia.\n\n"
            f'TEMA: "{topic}"\n'
            + (f"DOSSIER DEEP RESEARCH:\n{dossier[:2200]}\n\n" if dossier else "\n")
            + f"ARQUETIPOS PERMITIDOS:\n{opts_desc}\n\n"
            "GUÍA DE ARQUETIPOS (CADA UNO TIENE SU PROPIA ESTRUCTURA DE GUION):\n"
            "- 'mito' (codice_vivo): mitología, dioses, héroes sagrados o leyendas folclóricas puras.\n"
            "- 'retrato' (retrato_icono): apariciones/iconos religiosos o culturales (ej. Virgen de Guadalupe), reliquias famosas o perfiles biográficos/culturales de personajes históricos.\n"
            "- 'cronica' (cronica_forense): episodios históricos reales sorprendentes reconstruidos minuto a minuto (incluye episodios de acción/supervivencia vividos por figuras famosas, ej. el accidente aéreo de Clint Eastwood en 1951).\n"
            "- 'ciencia' (ensayo_paradoja): fenómenos naturales, astronómicos, físicos o paradojas científicas.\n"
            "- 'civilizacion' (efecto_domino): ciudades perdidas, hallazgos arqueológicos o caída de civilizaciones.\n"
            "- 'expediente' (in_media_res): misterios modernos abiertos, incidentes aéreos/navales o archivos desclasificados.\n\n"
            "ESTILOS VISUALES PERMITIDOS ('estilo_visual'):\n"
            "- 'cinematic': fotografía histórica real verificada + cine documental 35mm (ideal para 'retrato', 'cronica', 'mito', 'ciencia').\n"
            "- 'atlas': mapas satelitales tácticos + tarjetas de archivo (ideal cuando la geografía, islas, rutas o coordenadas son protagonistas).\n"
            "- 'retro16': pixel art atmosférico de 16 bits (solo para leyendas nocturnas/folclore donde la estética retro potencie la atmósfera).\n\n"
            'Devuelve ÚNICAMENTE JSON válido: {"arquetipo": "<permitido>", "estilo_visual": "cinematic|atlas|retro16", "razon": "Máx 14 palabras"}'
        )
        try:
            res = call_llm_json(cls_prompt, config, prefer_gemini=True, temperature=0.1)
            picked = str(res.get("arquetipo") or "").strip().lower()
            picked_vis = str(res.get("estilo_visual") or "").strip().lower()
            reason = str(res.get("razon") or "").strip()[:110]
            if picked in allowed:
                eff_tone = SCRIPT_STYLE_BLUEPRINTS[picked]["voice_tone"]
                final_vis = fixed_vis or (picked_vis if picked_vis in ACTIVE_VISUAL_STYLES else _heuristic_visual_style(topic, dossier, picked))
                print(
                    f"🧠 Auto-Director: {ARCHETYPE_LABELS[picked]} · Guion: {SCRIPT_STYLE_BLUEPRINTS[picked]['script_style']} "
                    f"· Visual: {final_vis} · Voz: {eff_tone}"
                    + (f" — {reason}" if reason else "")
                )
                return picked, eff_tone, final_vis, reason or ARCHETYPE_LABELS[picked]
        except Exception as exc:
            print(f"   ℹ️ Clasificador Auto-Director usó respaldo heurístico ({exc}).")

    eff_tone = SCRIPT_STYLE_BLUEPRINTS[fallback_arch]["voice_tone"]
    return fallback_arch, eff_tone, fallback_vis, f"Clasificación heurística ({ARCHETYPE_LABELS[fallback_arch]})"


def classify_narrative_archetype(
    topic: str,
    dossier: str,
    config: Config,
) -> tuple[str, str, str]:
    """Backward-compatible wrapper returning (archetype, effective_tone, reason)."""
    arch, eff_tone, _vis, reason = classify_editorial_plan(topic, dossier, config)
    return arch, eff_tone, reason


def _tone_instructions(narrative_tone: str, is_long: bool = False, archetype: str = "expediente") -> str:
    bp_grammar = SCRIPT_STYLE_BLUEPRINTS.get(archetype, SCRIPT_STYLE_BLUEPRINTS["expediente"])["grammar"]
    if archetype == "mito" or (narrative_tone == "mistico" and archetype != "retrato"):
        extra = (
            " Complementa el relato con su origen histórico-cultural y sus posibles funciones políticas, "
            "religiosas y sociales tejidas dentro de la historia."
            if is_long
            else " Céntrate en contar el mito completo (su breve origen, el relato principal y su legado simbólico) con ritmo ágil."
        )
        return (
            f"{CHANNEL_PERSONALITY_AC}\n{bp_grammar}\n"
            "PROHIBIDO cuestionar la veracidad literal de los hechos, desmentir la leyenda o usar lenguaje escéptico "
            f"('no hay pruebas', 'es solo un mito', 'no ocurrió realmente').{extra}"
        )
    if archetype == "retrato":
        return (
            f"{CHANNEL_PERSONALITY_AC}\n{bp_grammar}\n"
            "Trata el símbolo, aparición o personaje central con máximo respeto histórico y cultural; describe "
            "su imagen/reliquia icónica con detalle visual concreto y explica su impacto humano y social."
        )
    return f"{CHANNEL_PERSONALITY_AC}\n{bp_grammar}"


def _parse_research_tags(brief: str) -> tuple[str, list[str], str]:
    """Extract 'SUJETO_VISUAL_PRINCIPAL: X' and 'ENTIDADES_ARCHIVO: A | B | C' from research output."""
    entities: list[str] = []
    primary_subject = ""
    clean_lines: list[str] = []
    for line in brief.splitlines():
        up = line.strip().upper()
        if up.startswith("SUJETO_VISUAL_PRINCIPAL:"):
            val = line.split(":", 1)[1].strip(" .-•*\"'")
            if 3 <= len(val) <= 80:
                primary_subject = val
        elif up.startswith("ENTIDADES_ARCHIVO:"):
            raw = line.split(":", 1)[1]
            for item in re.split(r"[|,;]", raw):
                ent = item.strip(" .-•*\"'")
                if 3 <= len(ent) <= 68 and ent not in entities:
                    entities.append(ent)
        else:
            clean_lines.append(line)
    if primary_subject and primary_subject not in entities:
        entities.insert(0, primary_subject)
    return "\n".join(clean_lines).strip(), entities[:6], primary_subject


def _parse_archive_entities(brief: str) -> tuple[str, list[str]]:
    clean_brief, entities, _ = _parse_research_tags(brief)
    return clean_brief, entities[:5]


def _try_deep_research_background_agent(topic: str, config: Config) -> str:
    """Optional official Gemini Deep Research agent (deep-research-preview-04-2026) when enabled on AI Studio."""
    if not (config.enable_deep_research_agent and config.gemini_api_key and not is_vertex_active(config)):
        return ""
    headers = {
        "x-goog-api-key": config.gemini_api_key,
        "Content-Type": "application/json",
        "Api-Revision": "2026-05-20",
    }
    prompt = (
        f'Investiga en profundidad para un documental riguroso el tema: "{topic}". '
        "Incluye fuentes primarias, cronología exacta, paradojas o giros clave, iconografía real existente en "
        "Wikimedia/archivos históricos y contexto cultural. Responde en español conciso (máx 550 palabras) "
        "y añade al final:\nSUJETO_VISUAL_PRINCIPAL: <nombre exacto de la imagen/icono/objeto central>\n"
        "ENTIDADES_ARCHIVO: Entidad 1 | Entidad 2 | Entidad 3 | Entidad 4"
    )
    try:
        init = requests.post(
            "https://generativelanguage.googleapis.com/v1beta/interactions",
            headers=headers,
            json={
                "agent": "deep-research-preview-04-2026",
                "input": prompt,
                "tools": [{"type": "google_search"}],
                "background": True,
            },
            timeout=30,
        )
        if not init.ok:
            return ""
        inter_id = str(init.json().get("id") or "").strip()
        if not inter_id:
            return ""
        print(f"🔬 Deep Research Agent iniciado ({inter_id}); recopilando fuentes profundas...")
        deadline = time.monotonic() + 110
        while time.monotonic() < deadline:
            time.sleep(6)
            poll = requests.get(
                f"https://generativelanguage.googleapis.com/v1beta/interactions/{inter_id}",
                headers=headers,
                timeout=25,
            )
            if not poll.ok:
                break
            pdata = poll.json()
            status = str(pdata.get("status") or "").lower()
            if status in {"completed", "succeeded", "done"}:
                texts: list[str] = []
                for step in pdata.get("steps") or pdata.get("outputs") or []:
                    for c in (step.get("content") or [step]) if isinstance(step, dict) else []:
                        if isinstance(c, dict) and c.get("text"):
                            texts.append(str(c["text"]).strip())
                joined = "\n".join(texts).strip()
                if len(joined) >= 120:
                    return joined[:5000]
                break
            if status in {"failed", "cancelled", "error"}:
                break
    except Exception:
        pass
    return ""


def research_topic_with_google_search(topic: str, config: Config) -> tuple[str, list[str], list[str]]:
    """Run live Google Search Grounding via Vertex AI or AI Studio Gemini to build a verified dossier."""
    use_vertex = is_vertex_active(config)
    if not ((use_vertex or config.gemini_api_key) and config.enable_google_search_research):
        return "", [], []

    if config.narrative_tone == "auto":
        depth_note = (
            "Realiza una SÍNTESIS TIPO DEEP RESEARCH cruzando múltiples ángulos (historia, fuentes primarias, "
            "iconografía real existente y contexto cultural/científico):\n"
            if config.enable_deep_research
            else ""
        )
        research_prompt = (
            f'Investiga de forma NEUTRAL en fuentes históricas, científicas, antropológicas o periodísticas confiables el tema: "{topic}".\n'
            f"{depth_note}"
            "Redacta un dossier factual denso y conciso en español (máximo 420 palabras) sin asumir de antemano si es misterio, ciencia o mito:\n"
            "1. Naturaleza real del tema (¿mito/leyenda, icono/aparición histórica, crónica real, fenómeno científico, civilización antigua o expediente abierto?), lugar y fecha exacta.\n"
            "2. Fuentes primarias concretas (códices, crónicas, actas, estudios, testigos históricos reales) y cronología verificable.\n"
            "3. El detalle menos conocido, perturbador o giro más revelador respaldado por fuentes reales (incluyendo cómo reaccionaron testigos/sobrevivientes y el motivo exacto por el que el caso se volvió famoso o viral).\n"
            "4. Iconografía y representación visual real del protagonista/objeto central (ej. cómo luce exactamente la obra, reliquia, foto viral, monumento o fenómeno).\n"
            "5. Repercusión, teorías populares o debate en internet vs. explicación oficial/científica (distinguiendo con claridad qué es dato confirmado y qué son teorías que circularon entre el público).\n"
            "Prohibido inventar datos, porcentajes, citas o testigos.\n"
            "Al final añade estas DOS líneas exactas (poniendo PRIMERO el icono/protagonista visual principal buscable en Wikipedia/Wikimedia):\n"
            "SUJETO_VISUAL_PRINCIPAL: Nombre exacto en Wikipedia del icono/protagonista visual principal\n"
            "ENTIDADES_ARCHIVO: Sujeto principal | Entidad 2 | Entidad 3 | Entidad 4"
        )
    elif config.narrative_tone == "mistico":
        if config.is_long:
            research_prompt = (
                f'Investiga en fuentes históricas, antropológicas y literarias confiables el mito o leyenda: "{topic}".\n'
                "Redacta un dossier conciso en español (máximo 350 palabras) enfocado en el mito y su significado cultural "
                "(PROHIBIDO adoptar enfoque escéptico o desmentir si el mito 'ocurrió realmente'):\n"
                "1. Cultura, región, época y fuentes de origen del mito o leyenda (códices, textos sagrados como el Popol Vuh, "
                "cronistas o tradición oral).\n"
                "2. Relato fiel y cronología de la leyenda: protagonistas, pruebas, símbolos, clímax y desenlace tradicional.\n"
                "3. Posibles funciones RELIGIOSAS y cosmológicas (rituales, deidades, ciclos de vida/muerte, orden del cosmos).\n"
                "4. Posibles funciones POLÍTICAS (legitimación de gobernantes, linajes dinásticos, poder sagrado o territorio).\n"
                "5. Posibles funciones SOCIALES y morales (valores comunitarios, cohesión, advertencias, identidad o legado).\n"
                "Prohibido inventar fuentes o citas inexistentes.\n"
                "Al final añade una última línea exacta con hasta 4 entidades reales buscables en Wikipedia/Wikimedia "
                "(códices, ruinas, templos, esculturas, culturas o lugares sagrados del mito), separadas por '|':\n"
                "ENTIDADES_ARCHIVO: Entidad 1 | Entidad 2 | Entidad 3"
            )
        else:
            research_prompt = (
                f'Investiga en fuentes históricas, mitológicas y literarias confiables el mito o leyenda: "{topic}".\n'
                "Redacta un dossier conciso en español (máximo 320 palabras) enfocado en contar el mito y su legado "
                "(PROHIBIDO adoptar enfoque escéptico o desmentir si el mito 'ocurrió realmente'):\n"
                "1. Cultura, región, época y fuente de origen (códices, textos sagrados como el Popol Vuh o tradición oral).\n"
                "2. Relato completo y cronológico del mito: protagonistas, pruebas, enfrentamientos, símbolos, clímax y desenlace.\n"
                "3. Legado simbólico y huella cultural que dejó el mito hasta hoy.\n"
                "Prohibido inventar fuentes o citas inexistentes.\n"
                "Al final añade una última línea exacta con hasta 4 entidades reales buscables en Wikipedia/Wikimedia "
                "(códices, ruinas, templos, esculturas, culturas o lugares sagrados del mito), separadas por '|':\n"
                "ENTIDADES_ARCHIVO: Entidad 1 | Entidad 2 | Entidad 3"
            )
    else:
        research_prompt = (
            f'Investiga en fuentes reales y confiables el tema documental: "{topic}".\n'
            "Redacta un dossier factual conciso en español (máximo 350 palabras) enfocado en la historia del caso:\n"
            "1. Lugar y fecha exacta del caso (breve, sin extenderse en geografía ni clima).\n"
            "2. Cronología verificable de los hechos o del origen documentado de la leyenda.\n"
            "3. Datos confirmados por prensa, historia, ciencia o registros oficiales.\n"
            "4. Explicación científica/escéptica vs. versión folclórica o del misterio.\n"
            "5. Qué afirmaciones populares NO tienen evidencia confirmada (para no presentarlas como hechos).\n"
            "Prohibido inventar datos, porcentajes o testigos.\n"
            "Al final añade una última línea exacta con hasta 4 entidades reales buscables en Wikipedia/Wikimedia "
            "(lugares exactos, edificios, aeronaves, monumentos o artefactos históricos del caso), separadas por '|':\n"
            "ENTIDADES_ARCHIVO: Entidad 1 | Entidad 2 | Entidad 3"
        )
    # Optional official Deep Research Agent when explicitly enabled on AI Studio
    agent_raw = _try_deep_research_background_agent(topic, config)
    if agent_raw:
        brief, entities = _parse_archive_entities(agent_raw)
        return brief[:4800], ["Gemini Deep Research Agent"], entities

    if use_vertex:
        try:
            raw_brief, sources, vtx_model = vertex_generate_text(
                research_prompt, config, temperature=0.2, json_mode=False, use_google_search=True
            )
            if raw_brief and len(raw_brief) >= 80:
                brief, entities = _parse_archive_entities(raw_brief)
                print(
                    f"🔎 Investigación en vivo en Vertex AI ({vtx_model}): {len(sources)} fuentes"
                    + (f" · entidades archivo: {', '.join(entities[:3])}" if entities else "")
                )
                return brief[:4500], sources[:6], entities
        except Exception as exc:
            print(f"   ℹ️ Investigación Google Search en Vertex AI omitida ({exc}).")
        return "", [], []

    payload = {
        "contents": [{"parts": [{"text": research_prompt}]}],
        "tools": [{"google_search": {}}],
        "generationConfig": {"temperature": 0.2},
    }
    headers = {"x-goog-api-key": config.gemini_api_key, "Content-Type": "application/json"}

    models_to_try: list[str] = []
    for gm in (config.gemini_model, "gemini-3.8-flash", "gemini-2.5-flash"):
        if gm and gm not in models_to_try:
            models_to_try.append(gm)

    for model in models_to_try:
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
        try:
            resp = requests.post(url, headers=headers, json=payload, timeout=45)
            if resp.status_code in {400, 404}:
                continue
            if resp.status_code in {401, 403, 429}:
                break
            resp.raise_for_status()
            data = resp.json()
            cand = (data.get("candidates") or [{}])[0]
            parts = cand.get("content", {}).get("parts") or []
            raw_brief = "\n".join(str(p.get("text", "")).strip() for p in parts if p.get("text")).strip()
            if not raw_brief or len(raw_brief) < 80:
                continue

            brief, entities = _parse_archive_entities(raw_brief)
            sources: list[str] = []
            chunks = (cand.get("groundingMetadata") or {}).get("groundingChunks") or []
            for ch in chunks:
                web = ch.get("web") or {}
                label = str(web.get("title") or web.get("uri") or "").strip()
                if label and label not in sources:
                    sources.append(label[:70])
            print(
                f"🔎 Investigación en vivo con Google Search ({model}): {len(sources)} fuentes"
                + (f" · entidades archivo: {', '.join(entities[:3])}" if entities else "")
            )
            return brief[:4500], sources[:6], entities
        except Exception:
            continue
    return "", [], []


def create_script_v2(
    topic: str,
    config: Config,
    dossier_path: Path | None = None,
) -> dict[str, Any]:
    """Generate a V2 documentary script using Deep Research -> Auto Category (6 Script Styles + Auto Visual) -> Script."""
    dossier = load_dossier_text(dossier_path)
    search_sources: list[str] = []
    archive_entities: list[str] = []
    primary_visual_subject = ""
    if not dossier:
        dossier, search_sources, archive_entities = research_topic_with_google_search(topic, config)
    if archive_entities:
        primary_visual_subject = archive_entities[0]

    # Stage 2: Deep Research -> Category (Script Format + Narration Delivery + Auto Visual Style)
    archetype, effective_tone, resolved_visual_style, archetype_reason = classify_editorial_plan(topic, dossier, config)
    archetype_label = ARCHETYPE_LABELS.get(archetype, ARCHETYPE_LABELS["expediente"])
    bp = SCRIPT_STYLE_BLUEPRINTS.get(archetype, SCRIPT_STYLE_BLUEPRINTS["expediente"])
    script_style_code = bp["script_style"]
    narration_delivery = bp["narration_delivery"]

    hero_indices = select_hero_scene_indices(config.num_scenes, config.hero_clips_budget)
    style_dir = _style_visual_direction(resolved_visual_style)
    tone_dir = _tone_instructions(effective_tone, is_long=config.is_long, archetype=archetype)
    aspect = "16:9 widescreen" if config.is_long else "9:16 vertical"

    dossier_source_label = (
        "Google Search Grounding en vivo" if search_sources else "Gemini Deep Research / NotebookLM"
    )
    dossier_block = (
        f"\nFUENTE DE VERDAD VERIFICADA ({dossier_source_label}):\n"
        f"Usa ÚNICAMENTE hechos compatibles con este dossier. Prohibido contradecirlo o inventar datos:\n"
        f"---\n{dossier}\n---\n"
        if dossier
        else (
            "\nREGLA ESTRICTA ANTI-ALUCINACIÓN:\n"
            "Básate EXCLUSIVAMENTE en hechos históricos, geográficos, científicos o folclóricos reales y verificables. "
            "PROHIBIDO inventar porcentajes exactos, estudios ficticios de instituciones (UNAM/INEGI/NASA), "
            "testigos inventados (ej. pescadores en lagunas secas), ni contradecir el clima/bioma real del lugar.\n"
        )
    )

    all_scenes: list[dict[str, Any]] = []
    metadata: dict[str, Any] = {}
    total = config.num_scenes
    # Run up to 16 scenes (Micro, Short, and Long) in ONE cohesive JSON call to guarantee zero repetition or premature conclusion!
    batch_size = total if total <= 16 else 8

    for start in range(0, total, batch_size):
        count = min(batch_size, total - start)
        end = start + count
        need_meta = start == 0
        history = "\n".join(
            f"Escena {i + 1}: {s['narracion']}" for i, s in enumerate(all_scenes)
        )
        batch_heroes = [i + 1 for i in range(start, end) if i in hero_indices]
        biome_anchor = str(metadata.get("entorno_visual") or "").strip()

        is_mistico = effective_tone == "mistico" or archetype in {"mito", "retrato"}
        comp_titles = {
            "mito": ("ORIGEN Y RELATO", "LEGADO CULTURAL"),
            "retrato": ("EL SÍMBOLO ORIGINAL", "SU IMPACTO HISTÓRICO"),
            "cronica": ("LO QUE OCURRIÓ", "EL GIRO HISTÓRICO"),
            "ciencia": ("LA PARADOJA", "LA REVELACIÓN REAL"),
            "civilizacion": ("EL ESLABÓN INICIAL", "QUÉ CAMBIÓ"),
            "expediente": ("EVIDENCIA / ARCHIVO", "INCÓGNITA ABIERTA"),
        }
        comp_left, comp_right = comp_titles.get(archetype, ("EVIDENCIA / ARCHIVO", "INCÓGNITA ABIERTA"))
        meta_schema = (
            '  "titulo": "Título principal magnético y humano (máx 65 chars)",\n'
            '  "sujeto_visual_principal": "Nombre real exacto en Wikipedia del protagonista/icono visual #1 que DEBE aparecer en imagen real o recreación fiel (ej. Nuestra Señora de Guadalupe)",\n'
            '  "tipo_bioma": "EXACTAMENTE uno de: desert, forest, mountain, ocean, urban, medieval, ruins, arctic",\n'
            '  "entorno_visual": "Ancla geográfica breve en inglés (ej. 16th century Tepeyac hill Mexico City)",\n'
            '  "biblia_visual": "Global cinematography bible in English (max 240 chars): exact historical decade/era, color palette, lighting, and 35mm documentary lens texture. DO NOT describe any person/protagonist here (that goes in protagonista_visual)",\n'
            '  "protagonista_visual": "Exact English physical description of recurring human protagonist(s): MANDATORY biological sex/gender (man/woman/boy/girl), exact skin tone & ethnicity (e.g. dark-skinned Black Nigerian man, white Caucasian woman), age, hair/face, fixed period clothing. If a COUPLE or DUO recurs (e.g. Ed & Lorraine Warren, Betty & Barney Hill), explicitly describe BOTH people with distinct genders & ethnicities (e.g. middle-aged white MAN in dark suit AND middle-aged white WOMAN in vintage coat — never duplicate gender). Empty string only if no human recurs",\n'
            '  "prompt_portada": "Single unmistakable cinematic 35mm cover-hook image prompt in English synthesizing the CENTRAL SUBJECT of the entire video (e.g. a frightened 3-year-old toddler in pajamas standing alone amid towering misty Montana pines with distant rescue flashlight beams, OR a glowing UFO hovering over dark coastal waves). Place the central subject clearly in the center/lower-center with darker atmospheric headroom at top for title legibility; zero text, zero collage",\n'
            '  "ubicacion_lugar": "Lugar real para geocodificar en mapa (ej. Villa de Guadalupe, Ciudad de México)",\n'
            '  "ubicacion_etiqueta": "CIUDAD Y PAÍS/ESTADO EN MAYÚSCULAS SIN ABREVIATURAS INVENTADAS (máx 30 chars, ej. ROANOKE, EE. UU. o TEPEYAC, MÉXICO — PROHIBIDO siglas inventadas como MTO.)",\n'
            '  "pregunta_gancho": "Titular gancho COMPLETO de 3 a 6 palabras gigantes de alto impacto (máx 44 chars en 16:9, máx 54 chars en 9:16; que se entienda solo sin cortarse)",\n'
            '  "epoca_o_dato": "Año o dato breve (ej. DICIEMBRE 1531)",\n'
            '  "pregunta_debate": "Pregunta de ELECCIÓN REAL de 2 o 3 opciones concretas (ej. ¿Fe, arte o algo que aún no sabemos explicar? — PROHIBIDO preguntar genéricamente qué opinas)",\n'
            '  "comparativa": {\n'
            f'    "titulo_izq": "{comp_left}",\n'
            '    "texto_izq": "Síntesis clara en máx 80 caracteres",\n'
            f'    "titulo_der": "{comp_right}",\n'
            '    "texto_der": "Síntesis clara en máx 80 caracteres"\n'
            "  },\n"
            '  "social_posts": {\n'
            '    "story_hook": "Frase ultra-impactante de máx 9 palabras para Historia 24h (IG/FB/TikTok)",\n'
            '    "extracto": "Micro-relato adictivo de 3 párrafos cortos (110-145 palabras) que abre DIRECTO con el detalle más raro del caso (PROHIBIDO abrir con Investigamos/Analizamos/Descubre) y corta en máxima tensión",\n'
            '    "historia_completa": "Crónica escrita completa y envolvente (200-260 palabras) lista para leerse como publicación de blog/carrusel en Facebook o Instagram"\n'
            "  },\n"
            '  "plataformas": {\n'
            '    "youtube": {"titulo": "Título magnético SEO máx 75 chars (sin relleno)", "descripcion": "Abre DIRECTO con el gancho más raro (PROHIBIDO abrir con Investigamos/Analizamos/Descubre) + 1 párrafo breve + pregunta de elección real de 2-3 opciones", "hashtags": ["#document_ai", "#historia"]},\n'
            '    "tiktok": {"titulo": "Gancho brutal de 1 frase máx 85 chars", "descripcion": "Abre DIRECTO con el caso/pregunta + 1 frase + elección real de 2-3 opciones", "hashtags": ["#historiasreales", "#curiosidades", "#document_ai"]},\n'
            '    "facebook": {"titulo": "Gancho directo sin marca", "descripcion": "Abre DIRECTO con el gancho más raro (PROHIBIDO Investigamos/Analizamos/Te contamos) + 1 párrafo + pregunta de elección real de 2-3 opciones", "hashtags": ["#document_ai", "#documental"]},\n'
            '    "instagram": {"titulo": "Gancho limpio máx 75 chars", "descripcion": "Abre DIRECTO con el gancho + micro-contexto + pregunta de elección real de 2-3 opciones", "hashtags": ["#document_ai", "#reelsespanol", "#historia"]}\n'
            "  },\n"
            if need_meta
            else ""
        )

        mid_end = max(3, int(total * 0.55))
        turn_start = mid_end + 1
        turn_end = max(turn_start, total - 2)
        if config.is_micro:
            arc_guide = (
                "ESTRUCTURA RELÁMPAGO 'MICRO 35-45 SEGUNDOS' EN 4 ESCENAS (MÁXIMA RETENCIÓN PARA REELS / TIKTOK):\n"
                "  • Escena 1 (0 a 2s — GANCHO BRUTAL, 10-15 palabras): las primeras 5 palabras YA dicen el dato imposible o el conflicto; luego el caso concreto. CERO intro de marca, CERO saludos, CERO fecha o lugar al inicio. PROHIBIDO abrir con 'En [lugar/época]...' (jamás 'En la Escandinavia vikinga...').\n"
                "  • Escena 2 (3 a 20s — EVIDENCIA O DATO DOCUMENTADO, 20-26 palabras): fecha, lugar y qué se cuenta en las crónicas, reportes o mitos (en mitología cita el códice/tradición como las Eddas o el Popol Vuh; JAMÁS llames 'registros' a un mito; usa 'se afirma', 'según testigos' o 'reportan' cuando no haya prueba concluyente).\n"
                "  • Escena 3 (20 a 35s — EL DATO QUE NADIE ESPERA, 20-26 palabras): revela el giro que sorprende o lo que nadie esperaba (PROHIBIDO repetir literalmente 'la contradicción real', 'un giro inquietante' o 'los registros revelan').\n"
                "  • Escena 4 (35 a 45s — PREGUNTA DE ELECCIÓN REAL, 12-18 palabras): cierra con una pregunta de elección real coherente con lo que narraste (si la causa ya fue confirmada por la ciencia, NO preguntes si fue maldición vs ciencia; pregunta qué pasaría si ocurriera hoy o qué decisión tomarías). En mitos, NUNCA preguntes si fue un mapa/objeto físico real; haz una pregunta sobre su significado o símbolo. PROHIBIDO decir 'suscríbete' o 'déjanos tu opinión'."
            )
        elif archetype == "mito" and config.is_long:
            arc_guide = (
                f"ESTRUCTURA ORGÁNICA DE GUION 'CÓDICE VIVO' EN 4 MOVIMIENTOS (MODO MÍSTICO LARGO — RELATO DEL MITO Y FUNCIÓN CULTURAL PROFUNDA):\n"
                f"  • Escena 1 (APERTURA ÉPICA DE 2 SEGUNDOS): entra directo en medio de la acción o imagen más poderosa del mito. PROHIBIDO empezar con 'En la [región/época]...' (entra directo con la imagen o acción mítica en las primeras 5 palabras). Cero saludos, cero escepticismo.\n"
                f"  • Escenas 2 a {mid_end} (ORIGEN Y VIAJE MÍTICO): teje de forma natural de dónde nace el relato (cultura, códice o tradición oral) y cuenta la historia con tensión viva — pruebas, símbolos y desenlace — sin usar palabras meta como 'clímax'.\n"
                f"  • Escenas {turn_start} a {turn_end} (FUNCIONES POLÍTICAS, RELIGIOSAS Y SOCIALES): revela por qué este relato era vital para su pueblo — sus funciones RELIGIOSAS (rituales, cosmos), POLÍTICAS (legitimación de linajes o poder sagrado) y SOCIALES (cohesión e identidad).\n"
                f"  • Escenas {turn_end + 1} a {total} (ECO VIVO Y CIERRE): conecta la herencia simbólica con el presente y cierra con una pregunta reflexiva corta (NUNCA preguntes si fue real o falso)."
            )
        elif archetype == "mito":
            relato_end = max(2, total - 2)
            arc_guide = (
                f"ESTRUCTURA ORGÁNICA DE GUION 'CÓDICE VIVO' (MODO MÍSTICO CORTO — GANCHO, RELATO Y LEGADO):\n"
                f"  • Escena 1 (APERTURA ÉPICA DE 2 SEGUNDOS): entra directo dentro del instante más magnético del mito o leyenda. PROHIBIDO empezar con 'En la [región/época]...' (entra directo con la imagen o acción mítica en las primeras 5 palabras). PROHIBIDO saludar o cuestionar su veracidad.\n"
                f"  • Escenas 2 a {relato_end} (EL RELATO VIVO): menciona en media frase su origen cultural y sumerge al espectador en la aventura completa con verbos de acción, diálogos indirectos o imágenes potentes — SIN decir frases de plantilla como 'llega el clímax' ni añadir análisis académicos.\n"
                f"  • Escenas {relato_end + 1} a {total} (LEGADO Y CIERRE): muestra por qué ese símbolo sigue vivo hoy y cierra con una pregunta evocadora corta (NUNCA preguntes si fue real o falso)."
            )
        elif archetype == "retrato":
            arc_guide = (
                f"ESTRUCTURA ORGÁNICA DE GUION 'RETRATO ÍNTIMO DE UN SÍMBOLO' ({total} ESCENAS):\n"
                f"  • Escena 1 (EL ICONO FRENTE A TUS OJOS): abre describiendo un detalle físico fascinante o desconcertante de la imagen, reliquia o personaje principal (ej. el tejido de la tilma de Guadalupe, los ojos, el documento original).\n"
                f"  • Escenas 2 a {mid_end} (EL MOMENTO HUMANO E HISTÓRICO): viaja al año y lugar exacto donde surgió; narra a las personas reales involucradas, las crónicas antiguas (ej. Nican Mopohua, códices o cartas) y el choque cultural de su época.\n"
                f"  • Escenas {turn_start} a {turn_end} (EL PODER TRANSFORMADOR): revela qué detalles materiales, artísticos o simbólicos asombran a historiadores e investigadores y cómo unió o transformó a toda una sociedad.\n"
                f"  • Escenas {turn_end + 1} a {total} (HUELLA ACTUAL): conecta con su presencia viva hoy y lanza una pregunta respetuosa y profunda."
            )
        elif archetype == "cronica":
            arc_guide = (
                f"ESTRUCTURA ORGÁNICA DE GUION 'BITÁCORA MINUTO A MINUTO' (CRÓNICA HISTÓRICA INSÓLITA — PERSONALIDAD A+C):\n"
                f"  • Escena 1 (GOLPE DE 2 SEGUNDOS): abre con el hecho real más insólito en las primeras 5 palabras y SOLO DESPUÉS la fecha y el lugar («Una mujer bailó seis días sin parar. Estrasburgo, julio de 1518…»).\n"
                f"  • Escenas 2 a {mid_end} (LA ESCALADA REAL): avanza día por día o semana por semana usando registros médicos, municipales o de prensa reales como motores de la trama.\n"
                f"  • Escenas {turn_start} a {turn_end} (EL DETONANTE OCULTO — EL GIRO HISTÓRICO): revela la presión humana, social o política real que explica cómo pudo ocurrir algo tan extremo.\n"
                f"  • Escenas {turn_end + 1} a {total} (ECO HUMANO): cierra mostrando qué cambió después de ese episodio y lanza una pregunta que invite a reflexionar."
            )
        elif archetype == "ciencia":
            arc_guide = (
                f"ESTRUCTURA ORGÁNICA DE GUION 'ENSAYO DE PARADOJA' (CIENCIA ASOMBROSA — PERSONALIDAD A+C):\n"
                f"  • Escena 1 (LA CONTRADICCIÓN): plantea en ≤10 palabras (el golpe en las primeras 5) algo real que parece violar las reglas de la naturaleza.\n"
                f"  • Escenas 2 a {mid_end} (LA PISTA FALSA): cuenta qué creyó la gente —e incluso los primeros científicos— al verlo por primera vez, encadenando preguntas.\n"
                f"  • Escenas {turn_start} a {turn_end} (LA EXPLICACIÓN QUE SUPERA AL MITO): revela de forma visual y sencilla el fenómeno físico, químico o geológico real.\n"
                f"  • Escenas {turn_end + 1} a {total} (PERSPECTIVA FINAL): deja al espectador con asombro genuino y una pregunta curiosa."
            )
        elif archetype == "civilizacion":
            arc_guide = (
                f"ESTRUCTURA ORGÁNICA DE GUION 'EFECTO DOMINÓ' (MUNDO PERDIDO — PERSONALIDAD A+C):\n"
                f"  • Escena 1 (LA PIEZA FUERA DE LUGAR): abre sobre un objeto, muro o hallazgo concreto cuya edad o precisión no encajaba en los libros.\n"
                f"  • Escenas 2 a {mid_end} (LA CADENA DE PISTAS): muestra cómo cada excavación o pista reveló cómo vivían, construían o pensaban sus creadores.\n"
                f"  • Escenas {turn_start} a {turn_end} (EL DERRUMBE DEL PARADIGMA): explica por qué ese sitio cambió nuestra línea del tiempo humana o por qué colapsó.\n"
                f"  • Escenas {turn_end + 1} a {total} (LO QUE FALTA DESCUBRIR): cierra con lo que sigue oculto y una pregunta abierta."
            )
        else:
            arc_guide = (
                f"ESTRUCTURA ORGÁNICA DE GUION 'THRILLER IN MEDIA RES' (EXPEDIENTE ABIERTO — PERSONALIDAD A+C):\n"
                f"  • Escena 1 (IN MEDIA RES — EN PLENO ENCUENTRO): arranca directo en el segundo más crítico del avistamiento o hallazgo, sin introducción.\n"
                f"  • Escenas 2 a {mid_end} (FLASHBACK Y PISTAS): retrocede brevemente al inicio del caso y reconstruye testimonios, radares o documentos verificados (sin adelantar conclusiones antes de la escena {turn_start}).\n"
                f"  • Escenas {turn_start} a {turn_end} (LA PIEZA DE ARCHIVO — EL GIRO INVESTIGATIVO): cruza los informes oficiales con el detalle que ninguna hipótesis terminó de cerrar.\n"
                f"  • Escenas {turn_end + 1} a {total} (EXPEDIENTE ABIERTO): contrasta las dos posturas con elegancia y lanza una pregunta directa para comentarios."
            )

        hook_words = "22-30" if config.is_long else "16-22"
        climax_min = config.words_per_scene_max
        climax_max = config.words_per_scene_max + (10 if config.is_long else 6)
        subj_hint = f' (ej. "{primary_visual_subject}")' if primary_visual_subject else ""
        picked_hook = _pick_focus_hook_formula(topic)
        special_rules: list[str] = [
            "PROHIBIDO USAR MULETILLAS O FRASES DE PLANTILLA: jamás digas 'el clímax de la historia', 'llega el clímax', 'un giro inquietante', 'los registros revelan', 'los expertos antropólogos sugieren', 'los expertos sugieren', 'los científicos sugieren', 'los especialistas sugieren', 'patologías no diagnosticadas', 'la situación dio un giro cuando', 'el giro ocurre cuando', 'en conclusión' ni 'acto tres'. Narra con español cotidiano y natural (di 'niño' en vez de 'infante', 'bosque' en vez de 'parajes', 'sospechas' en vez de 'suspicacia', 'volcó' o 'se hundió' en vez de 'zozobró', 'su nombre antiguo significa' en vez de 'su nombre etimológico' o 'etimológico', 'trastornos sin diagnóstico' en vez de 'patologías no diagnosticadas').",
            "COHERENCIA DE CIFRAS: no contradigas tiempos ni cantidades entre escenas (ej. si dices '60 horas' en Escena 1, no digas 'tres días' en otra escena sin aclarar 'casi tres días').",
            f"REGLA DE LOS PRIMEROS 2 SEGUNDOS (ESCENA 1 — GOLPE INMEDIATO Y NOMBRE DEL FOCO AL FRENTE): la audiencia decide en el segundo 2 si se va o se queda, así que las PRIMERAS 5–6 PALABRAS de la Escena 1 DEBEN contener ya el hecho imposible, conflicto o contradicción (ej. 'Nueve alpinistas huyeron descalzos a -25 °C', 'Un suizo engañó al mundo con tapas de basura'). PROHIBIDO abrir con fecha sola, lugar solo, contexto, 'En el año…', 'Esta es la historia de…', 'Imagina…' o 'Hace muchos años…' — fecha y lugar van DESPUÉS del golpe. La primera oración tiene máximo 10 palabras y la Escena 1 completa debe ser eléctrica ({hook_words} palabras). Cuando el tema trate sobre una persona famosa, figura histórica, icono o noticia actual (ej. Clint Eastwood, Hedy Lamarr, Paso Dyatlov), el NOMBRE EXACTO del protagonista/foco DEBE aparecer dentro de las primeras 6 palabras de la Escena 1. Para variar los ganchos entre videos y NO repetir siempre '¿Sabías que...?', usa preferentemente esta estructura de apertura para este video: {picked_hook}.",
            "PRIMER FOTOGRAMA DE IMPACTO (ESCENA 1): 'prompt_imagen' y 'prompt_veo' de la Escena 1 DEBEN mostrar el momento más impactante del caso con el sujeto visible y acción desde el primer fotograma — PROHIBIDO paneos lentos de paisaje vacío, planos generales sin sujeto, fundidos a negro o tomas de establecimiento tranquilas.",
            f"PROFUNDIDAD Y RITMO VARIABLE DE ESCENAS (NO RECORTAR NI RESUMIR DE MÁS): Escena 1 directa y magnética ({hook_words} palabras); escenas 2 a {total - 1} ricas en detalle humano y datos concretos ({config.words_per_scene_min}-{config.words_per_scene_max} palabras CADA UNA — PROHIBIDO escribir escenas flacas de 15-20 palabras); escena cumbre aún más envolvente ({climax_min}-{climax_max} palabras).",
            "NO DEJES FUERA EL DETALLE VIRAL NI LAS TEORÍAS QUE HICIERON FAMOSO EL CASO: si el dossier menciona un detalle inquietante o viral (ej. la expresión perturbada o mirada perdida de un sobreviviente en una foto, un testimonio desconcertante o teorías que explotaron en redes/internet), DEBES narrarlo con fidelidad en las escenas finales/giro, diferenciando entre hechos oficiales y teorías populares. PROHIBIDO suavizar o inventar emociones falsas (jamás digas 'sonriente' si la foto o testimonio real muestra shock, desorientación o miedo).",
            "PROHIBIDO escribir etiquetas internas como 'ESCENA HÉROE:', 'Escena 1:' o saludos como 'Hoy en document_ai' dentro del campo 'narracion'.",
            "PROHIBIDO repetir la misma idea en dos escenas distintas; cada escena DEBE empujar la historia hacia adelante.",
            "PROHIBIDO usar la palabra 'bioma' en 'narracion' o rellenar con descripciones climáticas vacías.",
            f"PRESENCIA OBLIGATORIA DE LA IMAGEN DEL TEMA PRINCIPAL{subj_hint}: si el tema trata sobre una imagen, figura, aparición, monumento u objeto real famoso (ej. la Virgen de Guadalupe, un códice, una catedral, un artefacto), la Escena 1 y las escenas que hablen directamente de él DEBEN poner su nombre real exacto de Wikipedia en 'search_query' y describirlo con fidelidad exacta en 'prompt_imagen'.",
            "COHERENCIA ESTRICTA IMAGEN <-> NARRACIÓN (CERO IMÁGENES FUERA DE CONTEXTO NI MAPAS VIEJOS): en 'search_query' pon un nombre real de Wikipedia ÚNICAMENTE si el narrador menciona un monumento, reliquia, obra de arte, vehículo o edificio concreto fotografiable en ESA escena. NUNCA pongas nombres genéricos de estados, regiones o lagos pequeños que solo tengan mapas en Wikipedia; si la escena narra un suceso humano, bosque, rescate o diálogo, DEJA 'search_query' VACÍO (\"\") para generar una fotografía cinematográfica exacta.",
            "VARIEDAD VISUAL ESTRICTA Y UNA SOLA TOMA POR IMAGEN: cada escena DEBE cambiar de plano y sujeto respecto a la anterior, respetando 'biblia_visual'; en Micros de 4 escenas, NINGUNA de las escenas sin mapa puede repetir el mismo objeto o motivo (ej. JAMÁS 3 imágenes de árboles; alterna mito/entidad, runas/códice, escena humana y plano simbólico). Un solo cuadro continuo, PROHIBIDO collages, paneles divididos (split-screen) o texto inventado en objetos (crucifijos, carteles, libros).",
            "PROHIBIDO JUEGOS DE PALABRAS LITERALES EN IMÁGENES: si la narración menciona un nombre propio como 'revista Time', 'El Sol' o 'Proyecto Libro Azul', describe el objeto histórico real (ej. 'vintage 1936 printed news magazine on a wooden desk, blurred unreadable masthead') y JAMÁS objetos literales absurdos (como un reloj de bolsillo por 'Time').",
            "CUIDADO EDITORIAL DOCUMENTAL: cuando un dato venga de reportes, expedientes abiertos o leyendas sin prueba concluyente, usa formulaciones claras como 'se afirma', 'según testigos', 'reportan' o 'la tradición cuenta' (sin vender teorías como hechos probados).",
            "CAPTIONS SIN APERTURAS FLOJAS: en TODOS los campos de 'plataformas.*.descripcion', PROHIBIDO empezar con 'Investigamos…', 'Analizamos…', 'Exploramos…', 'Descubre…', 'Te contamos…' o 'En document_ai…'. Abre directo con el gancho o pregunta más rara del caso.",
            "En 'ubicacion_mapa': pon un lugar SOLO en la primera escena donde se ubica la historia (y en otra únicamente si viaja a OTRA ciudad/país distinto). Para temas puramente mitológicos o regiones de varios países sin un país único (ej. Escandinavia vikinga, Asgard, Olimpo, Atlántida), deja 'ubicacion_mapa' vacío (\"\") y NO fuerces mapa.",
            "BIBLIA VISUAL Y CONTINUIDAD DE PROTAGONISTA (GÉNERO, TONO DE PIEL Y PAREJAS): marca 'mismo_protagonista': true en TODAS las escenas donde el/los protagonista(s) aparezcan visiblemente en cámara — INCLUIDOS primeros planos de sus manos, brazos, espalda o silueta (para mantener mismo tono de piel y mangas) y TODAS las escenas donde aparezca una pareja o dúo (ej. Ed y Lorraine Warren, Betty y Barney Hill) — y false en paisajes puros, mapas o documentos sin ellos. En 'prompt_portada', 'prompt_imagen', 'prompt_imagen_b' y 'prompt_veo', reafirma SIEMPRE el género biológico y tono de piel exacto cuando aparezcan (ej. 'a dark-skinned Black man's hand', 'a middle-aged white MAN and a middle-aged white WOMAN paranormal investigators — one male, one female').",
            "FIGURAS PÚBLICAS Y CELEBRIDADES REALES (CERO BLOQUEOS EN VERTEX/VEO): si la historia trata sobre una personalidad famosa real (ej. Clint Eastwood, Hedy Lamarr, Harrison Ford), pon su nombre real exacto en 'sujeto_visual_principal' y en 'search_query' de la escena que lo presenta para usar su foto real libre de Wikipedia/Wikimedia; pero en 'prompt_imagen', 'prompt_imagen_b' y 'prompt_veo' JAMÁS escribas el nombre propio de una celebridad viva (Vertex/Veo bloquean rostros de famosos). Describe en su lugar la acción histórica de época por silueta, espalda, vehículo o rasgos acordes a su edad en ese año (ej. 'a rugged 21-year-old 1951 US Army recruit swimming through dark cold Pacific waves toward the California coast, 35mm documentary cinematography').",
        ]
        if is_mistico:
            focus_tail = (
                "su origen histórico-cultural y sus funciones políticas, religiosas y sociales."
                if config.is_long
                else "su breve origen, el relato completo de la leyenda y su legado simbólico."
            )
            special_rules.insert(
                0,
                "PROHIBICIÓN ABSOLUTA DE ESCEPTICISMO EN MODO MÍSTICO: JAMÁS cuestiones la veracidad literal del mito ni incluyas frases como 'no hay pruebas', 'no ocurrió realmente', 'es solo una fantasía', 'científicamente imposible' o 'los escépticos señalan'. Enfócate exclusivamente en narrar la leyenda con profundidad, "
                + focus_tail,
            )
        if end < total:
            special_rules.append(
                f"ESTE LOTE TERMINA EN LA ESCENA {end} DE {total} (NO ES EL FINAL): PROHIBIDO concluir el caso, hablar del legado cultural/cinematográfico, hacer el debate final o lanzar preguntas de cierre antes de la escena {total}."
            )
        if config.is_long:
            special_rules.append(
                "DOBLE PLANO VISUAL (CORTES CADA 8-10 SEGUNDOS EN LARGO): en CADA escena rellena 'prompt_imagen' (para la primera mitad de 'narracion') y 'prompt_imagen_b' (un SEGUNDO plano/ángulo completamente distinto que ilustre la segunda mitad de 'narracion', sin split-screen ni texto)."
            )
        if end == total:
            if config.is_long:
                special_rules.append(
                    f"Escena {total} (FINAL): cierra el caso y lanza una pregunta de ELECCIÓN REAL de 2 o 3 opciones concretas (ej. '¿Error humano, encubrimiento o fenómeno sin explicación?') + invitación breve a seguir la serie."
                )
            else:
                special_rules.append(
                    f"Escena {total} (FINAL): remata con una pregunta de ELECCIÓN REAL de 2 o 3 opciones concretas (ej. '¿Fe, arte o algo que aún no sabemos explicar?'). PROHIBIDO decir 'suscríbete' o 'déjanos tu opinión' genérico en formato corto."
                )
        if batch_heroes:
            special_rules.append(
                f"Para las escenas {batch_heroes}, rellena 'prompt_veo' (sin tocar 'narracion') con una toma en inglés (máx 45 palabras) "
                f"con movimiento cinematográfico ({aspect}), protagonista central del misterio y sonido ambiente sutil sin diálogos."
            )

        biome_line = f"ENTORNO INTERNO DE REFERENCIA (NO MENCIONAR 'BIOMA' EN VOZ): {biome_anchor}\n" if biome_anchor else ""
        safety_lexicon = (
            "DICCIONARIO ANTI-BLOQUEOS (MODO LARGO YOUTUBE/FACEBOOK — EQUIVALENTES NATURALES Y DOCUMENTALES):\n"
            "- matar/asesinar -> 'quitar la vida' / 'acabar con él' | suicidio -> 'quitarse la vida' | "
            "cadáver -> 'restos' / 'cuerpo sin vida' | sangre -> 'rastros rojos' / 'escena cruda' | "
            "masacre -> 'tragedia masiva' | tortura -> 'trato inhumano' / 'sufrimiento extremo' | "
            "secuestro -> 'desaparición forzada' / 'se lo llevaron sin rastro' | drogas/sobredosis -> 'sustancias prohibidas' / 'intoxicación grave' | "
            "pistola/disparar -> 'detonación' / 'proyectil' | histeria/psicosis -> 'pánico colectivo' / 'colapso mental'.\n"
            if config.is_long
            else "DICCIONARIO ANTI-BLOQUEOS (MODO CORTO TIKTOK/REELS — LENGUAJE SEGURO DE CREADORES):\n"
            "- matar/asesinar -> 'desvivir' | suicidio -> 'auto-desvivirse' | "
            "cadáver -> 'persona sin signos vitales' | sangre -> 'manchas oscuras' / 'escena cruda' | "
            "masacre -> 'tragedia sin precedentes' | tortura -> 'maltrato extremo' | "
            "secuestro -> 'privación de la libertad' | drogas/sobredosis -> 'sustancias ilícitas' | "
            "pistola/disparar -> 'detonar' / 'objeto peligroso' | histeria/psicosis -> 'crisis colectiva'.\n"
        )
        base_prompt = (
            f'Guion documental profesional V2 sobre: "{topic}".\n'
            f"Lote: escenas {start + 1} a {end} de {total} totales.\n"
            f"CANTIDAD OBLIGATORIA: el array 'escenas' DEBE contener EXACTAMENTE {count} objetos (ni más ni menos).\n"
            f"{arc_guide}\n\n"
            f"{tone_dir}\n"
            f"ESTILO VISUAL ({aspect}): {style_dir}\n"
            f"{biome_line}"
            "SEGURIDAD PG-13 Y NORMAS DE COMUNIDAD TIKTOK/YOUTUBE/META (CRÍTICO — EVITAR BLOQUEOS):\n"
            "- Sin sangre, violencia gráfica ni contenido explícito en imágenes ni texto.\n"
            "- PROHIBIDO escribir literalmente 'matar', 'asesinar', 'suicidio', 'cadáver', 'sangre', 'masacre', 'tortura', 'secuestro', 'sobredosis', 'pistola', 'disparar', 'histeria' o 'autolesión' en 'narracion' o 'titulo'.\n"
            f"{safety_lexicon}"
            f"{dossier_block}\n"
            + (f"ESCENAS YA NARRADAS (PROHIBIDO REPETIR ESTAS IDEAS):\n{history}\n\n" if history else "")
            + f"Cada escena debe tener {config.words_per_scene_min}-{config.words_per_scene_max} palabras en español cotidiano, claro, ágil y envolvente (cero palabras rebuscadas).\n"
            + "\n".join(f"- {r}" for r in special_rules)
            + "\n\nDevuelve ÚNICAMENTE JSON válido:\n{\n"
            + meta_schema
            + '  "escenas": [\n'
            "    {\n"
            '      "narracion": "Texto narrado envolvente en español (sin prefijos ni etiquetas)",\n'
            '      "prompt_imagen": "Single full-bleed photograph prompt in English for the first half of the scene (no collage, no split panels, no text)",\n'
            + (
                '      "prompt_imagen_b": "Distinct second full-bleed photograph prompt in English for the second half of the scene (different angle/subject, no collage, no split panels, no text)",\n'
                if config.is_long
                else ""
            )
            + '      "prompt_veo": "Cinematic motion video prompt in English (or empty if not hero scene)",\n'
            '      "search_query": "Concrete real place or historical object name (or empty)",\n'
            '      "capitulo": "RÓTULO BREVE EN MAYÚSCULAS",\n'
            '      "pie_foto": "",\n'
            '      "mismo_protagonista": false,\n'
            '      "ubicacion_mapa": "Solo si esta escena introduce un lugar geográfico NUEVO, si no deja vacío"\n'
            "    }\n"
            "  ]\n}"
        )

        best_data: dict[str, Any] = {}
        best_scenes: list[dict[str, Any]] = []
        best_avg_words = 0.0
        min_avg_target = (
            max(44.0, float(config.words_per_scene_min) - 4.0)
            if config.is_long
            else max(23.0, float(config.words_per_scene_min) - 5.0)
        )
        target_dur_str = "~5:00 min (documental largo de YouTube)" if config.is_long else "~1:50 min"
        target_sent_str = "3 a 4 oraciones completas y detalladas" if config.is_long else "2 a 3 oraciones completas"
        retry_reason = ""
        for batch_attempt in range(3):
            attempt_prompt = base_prompt
            if batch_attempt > 0 and retry_reason == "short_words":
                attempt_prompt += (
                    f"\n\nCORRECCIÓN CRÍTICA DE EXTENSIÓN (intento {batch_attempt + 1}): tu borrador anterior promedió solo "
                    f"{best_avg_words:.0f} palabras por escena (demasiado breve). "
                    f"REESCRIBE las {count} escenas con {config.words_per_scene_min}-{config.words_per_scene_max} palabras "
                    f"CADA UNA ({target_sent_str} por escena) para alcanzar {target_dur_str}, desarrollando a fondo los hechos "
                    "documentados, testimonios, cronología, contexto histórico y teorías sin repetir ideas entre escenas."
                )
            elif batch_attempt > 0:
                attempt_prompt += (
                    f"\n\nCORRECCIÓN CRÍTICA (intento {batch_attempt + 1}): anteriormente devolviste solo "
                    f"{len(best_scenes)} escenas. NECESITO EXACTAMENTE {count} escenas completas y válidas "
                    f"dentro del array 'escenas'."
                )
            has_gemini = bool(config.gemini_api_key or is_vertex_active(config))
            prefer_gem = has_gemini if batch_attempt < 2 else not bool(config.groq_api_key)
            data = call_llm_json(attempt_prompt, config, prefer_gemini=prefer_gem)
            candidate_raw = data.get("escenas") or []
            valid_raw = [
                sc for sc in candidate_raw
                if isinstance(sc, dict) and str(sc.get("narracion", "")).strip()
            ] if isinstance(candidate_raw, list) else []
            avg_words = (
                sum(len(str(sc.get("narracion", "")).split()) for sc in valid_raw) / len(valid_raw)
                if valid_raw
                else 0.0
            )
            if (len(valid_raw), avg_words) > (len(best_scenes), best_avg_words):
                best_data = data
                best_scenes = valid_raw
                best_avg_words = avg_words
            if len(valid_raw) >= count:
                max_expand_attempts = 2 if config.is_long else 1
                if count >= 6 and batch_attempt < max_expand_attempts and avg_words < min_avg_target:
                    retry_reason = "short_words"
                    print(
                        f"   ℹ️ Guion demasiado breve ({avg_words:.1f} palabras/escena < {min_avg_target:.0f}); "
                        "expandiendo profundidad narrativa..."
                    )
                    continue
                break
            retry_reason = "count"
            print(
                f"   ⚠️ Lote {start + 1}-{end} devolvió {len(valid_raw)}/{count} escenas "
                f"(reintento {batch_attempt + 1}/3)..."
            )

        if not best_scenes:
            raise ValueError(f"Lote {start + 1}-{end} no devolvió escenas válidas tras 3 intentos.")
        if len(best_scenes) < count:
            print(
                f"   ℹ️ Lote {start + 1}-{end}: continuando con {len(best_scenes)}/{count} escenas válidas "
                "para completar el documental sin errores."
            )

        data = best_data
        if need_meta:
            raw_biome = str(data.get("tipo_bioma") or "").strip().lower()
            loc_default = topic.split("(")[0].strip()
            raw_subj = str(data.get("sujeto_visual_principal") or primary_visual_subject or "").strip()[:80]
            if raw_subj and raw_subj not in archive_entities:
                archive_entities.insert(0, raw_subj)
            metadata = {
                "titulo": str(data.get("titulo") or topic).strip()[:95],
                "sujeto_visual_principal": raw_subj,
                "tipo_bioma": raw_biome if raw_biome in VALID_BIOMES else "",
                "entorno_visual": str(data.get("entorno_visual") or "").strip(),
                "biblia_visual": str(data.get("biblia_visual") or "").strip()[:300],
                "protagonista_visual": str(data.get("protagonista_visual") or "").strip()[:340],
                "prompt_portada": str(data.get("prompt_portada") or "").strip()[:360],
                "ubicacion_lugar": str(data.get("ubicacion_lugar") or loc_default).strip(),
                "ubicacion_etiqueta": str(data.get("ubicacion_etiqueta") or loc_default).strip().upper()[:32],
                "pregunta_gancho": _clean_cover_hook(
                    str(data.get("pregunta_gancho") or ""),
                    str(data.get("titulo") or topic),
                    max_chars=68,
                ),
                "epoca_o_dato": str(data.get("epoca_o_dato") or "").strip()[:30],
                "pregunta_debate": str(data.get("pregunta_debate") or "").strip(),
                "comparativa": data.get("comparativa") if isinstance(data.get("comparativa"), dict) else {},
                "social_posts": data.get("social_posts") if isinstance(data.get("social_posts"), dict) else {},
                "plataformas": data.get("plataformas") or {},
            }
            biome_anchor = metadata["entorno_visual"]

        for sc in best_scenes[:count]:
            global_idx = len(all_scenes)
            is_hero = global_idx in hero_indices
            narr = strip_narration_artifacts(str(sc.get("narracion", "")))
            prompt_img = str(sc.get("prompt_imagen", "")).strip()
            # Only append a short location hint if the prompt is an unanchored outdoor landscape
            # (NEVER copy-paste the full long biome_anchor onto every scene — that causes repetitive AI frames!)
            non_landscape_hints = (
                "indoor", "interior", "room", "office", "laboratory", "desk", "archive", "map",
                "close-up", "closeup", "macro", "radar", "radio", "compass", "document",
                "newspaper", "press", "headline", "screen", "control", "cockpit", "vehicle",
                "truck", "jeep", "aircraft", "tape", "recorder", "reel", "microphone",
                "police", "sheriff", "station", "interrogation", "hospital", "clinic",
                "court", "trial", "interview", "crowd", "humanoid", "creature", "entity", "ufo",
            )
            short_anchor = biome_anchor.split(",")[0].strip() if biome_anchor else ""
            if (
                short_anchor
                and not any(h in prompt_img.lower() for h in non_landscape_hints)
                and short_anchor.lower() not in prompt_img.lower()
            ):
                prompt_img = f"{prompt_img}, set in {short_anchor}"
            prompt_img_b = str(sc.get("prompt_imagen_b", "")).strip() if config.is_long else ""
            if (
                prompt_img_b
                and short_anchor
                and not any(h in prompt_img_b.lower() for h in non_landscape_hints)
                and short_anchor.lower() not in prompt_img_b.lower()
            ):
                prompt_img_b = f"{prompt_img_b}, set in {short_anchor}"
            prompt_veo = str(sc.get("prompt_veo", "")).strip()
            if is_hero and not prompt_veo:
                prompt_veo = (
                    f"Slow cinematic camera push-in, {prompt_img}, {aspect}, "
                    "subtle atmospheric motion, ambient environmental sound only, no speech"
                )
            all_scenes.append(
                {
                    "index": global_idx + 1,
                    "is_hero": is_hero,
                    "narracion": narr,
                    "prompt_imagen": prompt_img,
                    "prompt_imagen_b": prompt_img_b,
                    "prompt_veo": prompt_veo if is_hero else "",
                    "search_query": str(sc.get("search_query", "")).strip(),
                    "capitulo": str(sc.get("capitulo", "")).strip()[:34],
                    "pie_foto": str(sc.get("pie_foto", "")).strip()[:48],
                    "mismo_protagonista": bool(sc.get("mismo_protagonista", False)),
                    "ubicacion_mapa": str(sc.get("ubicacion_mapa", "")).strip()[:44],
                }
            )

    return {
        "topic": topic,
        "slug": slugify_topic(topic),
        "titulo": metadata.get("titulo") or topic,
        "sujeto_visual_principal": metadata.get("sujeto_visual_principal", ""),
        "tipo_bioma": metadata.get("tipo_bioma", ""),
        "entorno_visual": metadata.get("entorno_visual", ""),
        "biblia_visual": metadata.get("biblia_visual", ""),
        "protagonista_visual": metadata.get("protagonista_visual", ""),
        "prompt_portada": metadata.get("prompt_portada", ""),
        "ubicacion_lugar": metadata.get("ubicacion_lugar", ""),
        "ubicacion_etiqueta": metadata.get("ubicacion_etiqueta", ""),
        "pregunta_gancho": metadata.get("pregunta_gancho", ""),
        "epoca_o_dato": metadata.get("epoca_o_dato", ""),
        "pregunta_debate": metadata.get("pregunta_debate", ""),
        "comparativa": metadata.get("comparativa") or {},
        "social_posts": metadata.get("social_posts") or {},
        "plataformas": metadata.get("plataformas") or {},
        "video_format": config.video_format,
        "visual_style": resolved_visual_style,
        "narrative_tone": effective_tone,
        "narrative_archetype": archetype,
        "script_style": script_style_code,
        "narration_delivery": narration_delivery,
        "archetype_label": archetype_label,
        "archetype_reason": archetype_reason,
        "voice_style": config.voice_style,
        "voice_profile_label": config.voice_profile_label,
        "tts_provider": config.tts_provider,
        "production_mode": config.production_mode,
        "grounded_with_dossier": bool(dossier),
        "grounded_with_search": bool(search_sources),
        "research_sources": search_sources,
        "entidades_archivo": archive_entities,
        "hero_scenes": [sc["index"] for sc in all_scenes if sc.get("is_hero")],
        "escenas": all_scenes,
    }
