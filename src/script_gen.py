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

VALID_ARCHETYPES = ("mito", "expediente", "cronica", "ciencia", "civilizacion")

ARCHETYPE_LABELS: dict[str, str] = {
    "mito": "📜 Mito / Leyenda inmersiva",
    "expediente": "📂 Expediente / Enigma abierto",
    "cronica": "🕰️ Crónica histórica insólita",
    "ciencia": "🔬 Fenómeno / Ciencia asombrosa",
    "civilizacion": "🏛️ Civilización / Lugar olvidado",
}

CHANNEL_PERSONALITY_AC = (
    "PERSONALIDAD DEL CANAL (A+C — EL ARCHIVO INTELIGENTE CON GIRO CULTURAL, estilo Lemmino/CartoVerso + Damián Kuc/Veritasium): "
    "narración elegante, curiosa, cinematográfica y rigurosa, PERO conversacional y ágil (cero tono robótico o enciclopédico). "
    "Construye tensión real y revela un GIRO claro que haga pensar al espectador («lo que parecía X, en realidad revelaba Y»)."
)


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
    if visual_style == "pokemon":
        return "Game Boy Advance Pokemon FireRed/Emerald pixel art aesthetic (no HUD, no text)"
    if visual_style == "retro16":
        return "16-bit SNES atmospheric pixel art documentary illustration (no text, no HUD)"
    if visual_style == "real":
        return "Authentic archival historical documentary photography and realistic terrain"
    return (
        "Dark cinematic documentary cinematography, 35mm anamorphic lens, moody volumetric lighting, "
        "photorealistic historical & geographic accuracy, zero text or watermarks"
    )


def _heuristic_archetype(topic: str, dossier: str = "") -> str:
    """Deterministic zero-LLM fallback classifier grounded on topic + dossier text."""
    blob = f"{topic} {dossier}".lower()
    if any(k in blob for k in ("popol vuh", "mito", "mitolog", "leyenda", "dioses", "dios ", "inframundo", "xibalb", "quetzalc", "charro negro", "llorona", "folclor", "deidad", "héroes gemelos", "heroes gemelos", "nahual")):
        return "mito"
    if any(k in blob for k in ("civilizaci", "ciudad perdida", "ruinas", "pirámide", "piramide", "templo", "arqueolog", "göbekli", "gobekli", "atlántida", "atlantida", "catacumb", "reliquia", "antiguo imperio")):
        return "civilizacion"
    if any(k in blob for k in ("fenómeno natural", "fenomeno natural", "geolog", "plasma", "atmósfer", "atmosfer", "acústic", "acustic", "ojo del sahara", "hessdalen", "biolog", "científico", "cientifico", "anomalía magnética", "anomalia magnetica")):
        return "ciencia"
    if any(k in blob for k in ("plaga del baile", "1518", "guerra del em", "crónica", "cronica", "históric", "historic", "expedición", "expedicion", "naufragio", "siglo xvi", "siglo xvii", "siglo xviii", "siglo xix", "medieval", "tragedia real")):
        return "cronica"
    return "expediente"


def classify_narrative_archetype(
    topic: str,
    dossier: str,
    config: Config,
) -> tuple[str, str, str]:
    """Grounded Auto-Director: pick 1 of 5 narrative archetypes from real dossier (temp 0.1) + map voice tone.

    Returns (archetype, effective_tone, brief_reason).
    """
    req_tone = (config.narrative_tone or "auto").strip().lower()
    if req_tone == "mistico":
        return "mito", "mistico", "Modo místico seleccionado manualmente"

    allowed = VALID_ARCHETYPES if req_tone == "auto" else ("expediente", "cronica", "ciencia", "civilizacion")
    fallback_arch = _heuristic_archetype(topic, dossier)
    if fallback_arch not in allowed:
        fallback_arch = "expediente"

    # Grounded low-temperature LLM classification when Auto-Director ('auto') is active
    if (config.gemini_api_key or config.groq_api_key or is_vertex_active(config)) and req_tone == "auto":
        opts_desc = "\n".join(
            f'- "{k}": {ARCHETYPE_LABELS[k]}' for k in allowed
        )
        cls_prompt = (
            "Clasifica el siguiente tema documental en EXACTAMENTE UNO de los arquetipos permitidos, "
            "basándote ÚNICAMENTE en los hechos reales del dossier (prohibido inventar o asumir que todo es paranormal).\n\n"
            f'TEMA: "{topic}"\n'
            + (f"DOSSIER VERIFICADO:\n{dossier[:1800]}\n\n" if dossier else "\n")
            + f"ARQUETIPOS PERMITIDOS:\n{opts_desc}\n\n"
            "GUÍA RÁPIDA:\n"
            "- 'mito': mitología, dioses, héroes tradicionales, leyendas folclóricas o relatos sagrados.\n"
            "- 'cronica': sucesos históricos reales insólitos o sorprendentes (epidemias raras, hechos históricos verificados).\n"
            "- 'ciencia': fenómenos naturales, físicos, geológicos o descubrimientos científicos asombrosos.\n"
            "- 'civilizacion': culturas antiguas, ciudades perdidas, arquitectura monumental o hallazgos arqueológicos.\n"
            "- 'expediente': misterios modernos sin resolver, avistamientos documentados, desapariciones o archivos desclasificados.\n\n"
            'Devuelve ÚNICAMENTE JSON válido: {"arquetipo": "<uno_de_los_permitidos>", "razon": "Máx 12 palabras"}'
        )
        try:
            res = call_llm_json(cls_prompt, config, prefer_gemini=True, temperature=0.1)
            picked = str(res.get("arquetipo") or "").strip().lower()
            reason = str(res.get("razon") or "").strip()[:100]
            if picked in allowed:
                eff_tone = "mistico" if picked == "mito" else "tecnico"
                print(
                    f"🧠 Auto-Director: {ARCHETYPE_LABELS[picked]} (tono vocal: {eff_tone})"
                    + (f" — {reason}" if reason else "")
                )
                return picked, eff_tone, reason or ARCHETYPE_LABELS[picked]
        except Exception as exc:
            print(f"   ℹ️ Clasificador Auto-Director usó respaldo heurístico ({exc}).")

    eff_tone = "mistico" if fallback_arch == "mito" else "tecnico"
    return fallback_arch, eff_tone, f"Clasificación heurística ({ARCHETYPE_LABELS[fallback_arch]})"


def _tone_instructions(narrative_tone: str, is_long: bool = False, archetype: str = "expediente") -> str:
    if archetype == "mito" or narrative_tone == "mistico":
        extra = (
            " Complementa el relato con su origen histórico-cultural y sus posibles funciones políticas, "
            "religiosas y sociales."
            if is_long
            else " Céntrate en contar el mito completo (su breve origen, el relato principal y su legado simbólico) con ritmo ágil."
        )
        return (
            f"{CHANNEL_PERSONALITY_AC}\n"
            "ENFOQUE MITOLÓGICO E INMERSIVO CON RITMO ÁGIL: cuenta el mito o la leyenda desde adentro, con respeto "
            "profundo por la tradición y los símbolos, PERO usando frases cortas, verbos de acción y giros rápidos "
            "(PROHIBIDO escribir párrafos lentos, solemnes o descriptivos que aburran; cada escena debe avanzar la acción). "
            "PROHIBIDO cuestionar la veracidad literal de los hechos, desmentir la leyenda o usar lenguaje escéptico "
            f"('no hay pruebas', 'es solo un mito', 'no ocurrió realmente').{extra}"
        )
    if archetype == "cronica":
        return (
            f"{CHANNEL_PERSONALITY_AC}\n"
            "ENFOQUE CRÓNICA HISTÓRICA INSÓLITA: cuenta un suceso histórico real sorprendente con tensión "
            "narrativa, contexto humano y un giro revelador sobre qué lo provocó realmente (NO lo fuerces a "
            "parecer un caso paranormal ni un debate escéptico artificial)."
        )
    if archetype == "ciencia":
        return (
            f"{CHANNEL_PERSONALITY_AC}\n"
            "ENFOQUE FENÓMENO / CIENCIA ASOMBROSA: arranca con lo desconcertante que parecía el fenómeno y "
            "construye un giro revelador donde la explicación física, geológica o natural resulta aún más "
            "fascinante que el rumor inicial."
        )
    if archetype == "civilizacion":
        return (
            f"{CHANNEL_PERSONALITY_AC}\n"
            "ENFOQUE CIVILIZACIÓN / LUGAR OLVIDADO: combina asombro arqueológico con rigor histórico; muestra "
            "el hallazgo, cómo vivían sus creadores y el giro que obligó a replantear lo que creíamos saber."
        )
    return (
        f"{CHANNEL_PERSONALITY_AC}\n"
        "ENFOQUE EXPEDIENTE / ENIGMA ABIERTO: narración directa de archivo con ritmo ágil, cronología "
        "verificable, testimonios precisos y un giro investigativo que contraste evidencia e incógnita."
    )


def _parse_archive_entities(brief: str) -> tuple[str, list[str]]:
    """Extract optional 'ENTIDADES_ARCHIVO: A | B | C' line from Google Search research brief."""
    entities: list[str] = []
    clean_lines: list[str] = []
    for line in brief.splitlines():
        if line.strip().upper().startswith("ENTIDADES_ARCHIVO:"):
            raw = line.split(":", 1)[1]
            for item in re.split(r"[|,;]", raw):
                ent = item.strip(" .-•*\"'")
                if 3 <= len(ent) <= 64 and ent not in entities:
                    entities.append(ent)
        else:
            clean_lines.append(line)
    return "\n".join(clean_lines).strip(), entities[:5]


def research_topic_with_google_search(topic: str, config: Config) -> tuple[str, list[str], list[str]]:
    """Run live Google Search Grounding via Vertex AI or AI Studio Gemini to build a verified dossier."""
    use_vertex = is_vertex_active(config)
    if not ((use_vertex or config.gemini_api_key) and config.enable_google_search_research):
        return "", [], []

    if config.narrative_tone == "auto":
        research_prompt = (
            f'Investiga de forma NEUTRAL en fuentes históricas, científicas, antropológicas o periodísticas confiables el tema: "{topic}".\n'
            "Redacta un dossier factual conciso en español (máximo 350 palabras) sin asumir de antemano si es misterio, ciencia o mito:\n"
            "1. Naturaleza real del tema (¿es un mito/leyenda tradicional, un evento histórico real, un fenómeno científico, una civilización antigua o un enigma sin resolver?), lugar y época exacta.\n"
            "2. Cronología fiel y verificable de los hechos, hallazgos o del relato tradicional según sus fuentes originales.\n"
            "3. El dato o giro más sorprendente o revelador respaldado por fuentes reales.\n"
            "4. Significado cultural, humano o científico (si es mito, incluye su origen y posibles funciones políticas, religiosas o sociales; si es caso/fenómeno, incluye los datos oficiales o hallazgos clave).\n"
            "Prohibido inventar datos, porcentajes, citas o testigos.\n"
            "Al final añade una última línea exacta con hasta 4 entidades reales buscables en Wikipedia/Wikimedia "
            "(lugares exactos, códices, templos, edificios, monumentos, aeronaves o artefactos históricos del tema), separadas por '|':\n"
            "ENTIDADES_ARCHIVO: Entidad 1 | Entidad 2 | Entidad 3"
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
    """Generate a V2 documentary script with live Google Search research, visual hook subject, and resilient batches."""
    dossier = load_dossier_text(dossier_path)
    search_sources: list[str] = []
    archive_entities: list[str] = []
    if not dossier:
        dossier, search_sources, archive_entities = research_topic_with_google_search(topic, config)

    archetype, effective_tone, archetype_reason = classify_narrative_archetype(topic, dossier, config)
    archetype_label = ARCHETYPE_LABELS.get(archetype, ARCHETYPE_LABELS["expediente"])

    hero_indices = select_hero_scene_indices(config.num_scenes, config.hero_clips_budget)
    style_dir = _style_visual_direction(config.visual_style)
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
    # Shorts (<=10 scenes) run in ONE cohesive call so there is zero repetition or premature conclusion between batches!
    batch_size = total if total <= 10 else 8

    for start in range(0, total, batch_size):
        count = min(batch_size, total - start)
        end = start + count
        need_meta = start == 0
        history = "\n".join(
            f"Escena {i + 1}: {s['narracion']}" for i, s in enumerate(all_scenes[-5:])
        )
        batch_heroes = [i + 1 for i in range(start, end) if i in hero_indices]
        biome_anchor = str(metadata.get("entorno_visual") or "").strip()

        is_mistico = effective_tone == "mistico" or archetype == "mito"
        comp_titles = {
            "mito": ("ORIGEN Y RELATO", "LEGADO CULTURAL"),
            "cronica": ("LO QUE OCURRIÓ", "EL GIRO HISTÓRICO"),
            "ciencia": ("LO QUE PARECÍA", "LA REVELACIÓN REAL"),
            "civilizacion": ("EL HALLAZGO", "QUÉ CAMBIÓ"),
            "expediente": ("EVIDENCIA / ARCHIVO", "INCÓGNITA / GIRO"),
        }
        comp_left, comp_right = comp_titles.get(archetype, ("EVIDENCIA / ARCHIVO", "INCÓGNITA / GIRO"))
        meta_schema = (
            '  "titulo": "Título principal atractivo (máx 65 chars)",\n'
            '  "tipo_bioma": "EXACTAMENTE uno de: desert, forest, mountain, ocean, urban, medieval, ruins, arctic",\n'
            '  "entorno_visual": "Ancla geográfica breve en inglés (ej. arid Mexican Chihuahuan desert)",\n'
            '  "biblia_visual": "1 concise English sentence defining consistent era, color palette, lighting, and protagonist look across all scenes (e.g. 16th-century Strasbourg cobblestone dusk, muted teal-amber candlelit palette, dark wool cloaks, 35mm documentary film grain)",\n'
            '  "ubicacion_lugar": "Lugar real para geocodificar en mapa (ej. Mapimí, Durango, Mexico)",\n'
            '  "ubicacion_etiqueta": "LUGAR EN MAYÚSCULAS (máx 24 chars, ej. DURANGO, MÉXICO)",\n'
            '  "pregunta_gancho": "Titular corto de portada (máx 42 chars, ej. ¿Qué oculta la Zona del Silencio?)",\n'
            '  "epoca_o_dato": "Año o dato breve (ej. DESDE 1970)",\n'
            '  "pregunta_debate": "Pregunta corta para generar comentarios",\n'
            '  "comparativa": {\n'
            f'    "titulo_izq": "{comp_left}",\n'
            '    "texto_izq": "Síntesis clara en máx 80 caracteres",\n'
            f'    "titulo_der": "{comp_right}",\n'
            '    "texto_der": "Síntesis clara en máx 80 caracteres"\n'
            "  },\n"
            '  "plataformas": {\n'
            '    "youtube": {"titulo": "SEO máx 75 chars", "descripcion": "2 párrafos + pregunta de debate", "hashtags": ["#document_ai", "#historia"]},\n'
            '    "tiktok": {"titulo": "Gancho corto máx 85 chars", "descripcion": "2 frases virales + pregunta", "hashtags": ["#historiasreales", "#curiosidades", "#document_ai"]},\n'
            '    "facebook": {"titulo": "Título conversacional", "descripcion": "2 párrafos + pregunta final", "hashtags": ["#document_ai", "#documental"]}\n'
            "  },\n"
            if need_meta
            else ""
        )

        mid_end = max(3, int(total * 0.55))
        turn_start = mid_end + 1
        turn_end = max(turn_start, total - 2)
        if archetype == "mito" and config.is_long:
            arc_guide = (
                f"ESTRUCTURA NARRATIVA OBLIGATORIA EN 4 ACTOS (MODO MÍSTICO LARGO — RELATO DEL MITO Y FUNCIÓN CULTURAL PROFUNDA):\n"
                f"  • ACTO 1 — Escena 1 (GANCHO DE 3 SEGUNDOS): arranca directo en el segundo 0 dentro de la escena más poderosa o simbólica del mito o leyenda. PROHIBIDO saludar, presentarse o decir si es real o falso.\n"
                f"  • ACTO 2 — Escenas 2 a {mid_end} (ORIGEN Y RELATO COMPLETO DEL MITO): sitúa brevemente de dónde proviene el mito (cultura, región, época y fuente como códices, Popol Vuh o tradición oral) y narra paso a paso la leyenda completa — protagonistas, desafíos, símbolos, enfrentamientos y clímax — como un relato vivo y envolvente, SIN romper jamás la inmersión ni cuestionar su veracidad.\n"
                f"  • ACTO 3 — Escenas {turn_start} a {turn_end} (FUNCIONES POLÍTICAS, RELIGIOSAS Y SOCIALES): revela el trasfondo profundo del mito para la sociedad que lo creó: sus posibles funciones RELIGIOSAS (cosmovisión, rituales, ciclos de vida/muerte), POLÍTICAS (legitimación de gobernantes, linajes o autoridad sagrada) y SOCIALES (valores, normas morales, cohesión comunitaria o identidad). Aporta un enfoque nuevo en cada escena sin repetir ideas.\n"
                f"  • ACTO 4 — Escenas {turn_end + 1} a {total} (LEGADO SIMBÓLICO Y CIERRE): conecta la fuerza simbólica del mito con su herencia cultural hoy y cierra con una pregunta reflexiva corta sobre su significado o enseñanza (NUNCA preguntes si fue real o falso)."
            )
        elif archetype == "mito":
            relato_end = max(2, total - 2)
            arc_guide = (
                f"ESTRUCTURA NARRATIVA OBLIGATORIA EN 3 ACTOS (MODO MÍSTICO CORTO — GANCHO, RELATO Y LEGADO):\n"
                f"  • ACTO 1 — Escena 1 (GANCHO DE 3 SEGUNDOS): arranca directo en el segundo 0 dentro del momento más poderoso o magnético del mito o leyenda. PROHIBIDO saludar, presentarse o cuestionar su veracidad.\n"
                f"  • ACTO 2 — Escenas 2 a {relato_end} (EL RELATO DEL MITO): menciona brevemente de dónde viene (cultura, región o fuente como el Popol Vuh o tradición oral) y dedica estas escenas a narrar la leyenda completa con ritmo cinematográfico — protagonistas, pruebas, enfrentamientos, símbolos, clímax y desenlace — SIN romper jamás la inmersión ni añadir análisis académicos extensos.\n"
                f"  • ACTO 3 — Escenas {relato_end + 1} a {total} (LEGADO Y CIERRE): conecta la huella simbólica del mito con su herencia cultural hasta hoy y cierra con una pregunta reflexiva corta para comentarios (NUNCA preguntes si fue real o falso)."
            )
        elif archetype == "cronica":
            arc_guide = (
                f"ESTRUCTURA NARRATIVA EN 4 ACTOS (CRÓNICA HISTÓRICA INSÓLITA — PERSONALIDAD A+C):\n"
                f"  • ACTO 1 — Escena 1 (GANCHO DE 3 SEGUNDOS): abre con el hecho real más desconcertante del suceso en una frase corta y magnética. Cero saludos.\n"
                f"  • ACTO 2 — Escenas 2 a {mid_end} (CÓMO ESCALÓ LO INCREÍBLE): narra paso a paso la cronología real, el contexto de la época y cómo reaccionaron los testigos o autoridades ante lo que parecía inexplicable.\n"
                f"  • ACTO 3 — Escenas {turn_start} a {turn_end} (EL GIRO HISTÓRICO Y HUMANO): revela la clave real detrás del episodio (factores sociales, políticos, humanos o históricos) que cambia por completo cómo vemos la historia.\n"
                f"  • ACTO 4 — Escenas {turn_end + 1} a {total} (REFLEXIÓN Y CIERRE): sintetiza la huella que dejó este episodio real y cierra con una pregunta inteligente que dispare debate."
            )
        elif archetype == "ciencia":
            arc_guide = (
                f"ESTRUCTURA NARRATIVA EN 4 ACTOS (FENÓMENO / CIENCIA ASOMBROSA — PERSONALIDAD A+C):\n"
                f"  • ACTO 1 — Escena 1 (GANCHO DE 3 SEGUNDOS): abre con lo imposible o desconcertante que parecía el fenómeno a primera vista. Cero saludos.\n"
                f"  • ACTO 2 — Escenas 2 a {mid_end} (EL ENIGMA INICIAL): muestra cómo fue observado, qué teorías despertó y por qué desconcertó incluso a expertos.\n"
                f"  • ACTO 3 — Escenas {turn_start} a {turn_end} (EL GIRO CIENTÍFICO): revela el mecanismo físico, geológico o natural real que lo produce — explicado de forma visual y fascinante, sin jerga aburrida.\n"
                f"  • ACTO 4 — Escenas {turn_end + 1} a {total} (ASOMBRO FINAL Y CIERRE): conecta ese hallazgo con lo poco que aún conocemos del planeta/universo y cierra con una pregunta corta para comentarios."
            )
        elif archetype == "civilizacion":
            arc_guide = (
                f"ESTRUCTURA NARRATIVA EN 4 ACTOS (CIVILIZACIÓN / LUGAR OLVIDADO — PERSONALIDAD A+C):\n"
                f"  • ACTO 1 — Escena 1 (GANCHO DE 3 SEGUNDOS): abre con el hallazgo o detalle arquitectónico/histórico que desafía la lógica. Cero saludos.\n"
                f"  • ACTO 2 — Escenas 2 a {mid_end} (EL MUNDO QUE LO CREÓ): reconstruye cómo vivía esa civilización, cómo construyeron o usaron el lugar y qué pistas quedaron.\n"
                f"  • ACTO 3 — Escenas {turn_start} a {turn_end} (EL GIRO QUE CAMBIÓ LA HISTORIA): revela qué descubrió la arqueología reciente y por qué obligó a reescribir lo que creíamos saber.\n"
                f"  • ACTO 4 — Escenas {turn_end + 1} a {total} (LEGADO Y CIERRE): resume lo que aún permanece bajo tierra o en silencio y lanza una pregunta reflexiva corta."
            )
        else:
            arc_guide = (
                f"ESTRUCTURA NARRATIVA OBLIGATORIA EN 4 ACTOS (EXPEDIENTE / ENIGMA ABIERTO — PERSONALIDAD A+C):\n"
                f"  • ACTO 1 — Escena 1 (GANCHO DE 3 SEGUNDOS): arranca directo en el segundo 0 con el momento más magnético o el dato más desconcertante del expediente. PROHIBIDO saludar o decir 'no hay pruebas' aquí.\n"
                f"  • ACTO 2 — Escenas 2 a {mid_end} (CRONOLOGÍA Y TESTIMONIOS): sumerge al espectador paso a paso en los hechos documentados, testimonios y detalles inquietantes (sin concluir antes de la escena {turn_start}).\n"
                f"  • ACTO 3 — Escenas {turn_start} a {turn_end} (EL GIRO INVESTIGATIVO): revela qué encontraron los archivos oficiales, la prensa de la época o las hipótesis más sólidas. Aporta un giro o dato nuevo en cada escena.\n"
                f"  • ACTO 4 — Escenas {turn_end + 1} a {total} (VEREDICTO ABIERTO Y CIERRE): sintetiza el choque entre evidencia e incógnita sin repetir frases previas y cierra con una pregunta binaria corta para comentarios."
            )

        hook_words = "22-30" if config.is_long else "16-22"
        climax_min = config.words_per_scene_max
        climax_max = config.words_per_scene_max + (10 if config.is_long else 6)
        special_rules: list[str] = [
            f"REGLA DE LOS PRIMEROS 3 SEGUNDOS (ESCENA 1): la PRIMERA oración de la Escena 1 DEBE tener máximo 12 palabras de alto impacto/curiosidad (cero relleno, cero saludos), y la Escena 1 completa debe ser ágil y eléctrica ({hook_words} palabras).",
            f"RITMO VARIABLE DE ESCENAS: Escena 1 corta y directa ({hook_words} palabras); escenas intermedias ágiles ({config.words_per_scene_min}-{config.words_per_scene_max} palabras); escena del clímax/giro principal ligeramente más rica ({climax_min}-{climax_max} palabras) para dar respiro dramático.",
            "PROHIBIDO escribir etiquetas internas como 'ESCENA HÉROE:', 'Escena 1:' o saludos como 'Hoy en document_ai' dentro del campo 'narracion'.",
            "PROHIBIDO repetir la misma idea o conclusión en dos escenas distintas; cada escena DEBE avanzar la historia con un dato, símbolo o giro nuevo.",
            "PROHIBIDO usar la palabra 'bioma' en 'narracion' o dedicar escenas de relleno a describir el terreno; menciona el lugar brevemente solo cuando sirva a la trama.",
            "GANCHO VISUAL OBLIGATORIO DEL TEMA CENTRAL: 'prompt_imagen' y 'prompt_veo' de la Escena 1 (y del clímax) DEBEN mostrar explícitamente al PROTAGONISTA CENTRAL DEL CASO O MITO en su escenario auténtico (ej.: Héroes Gemelos frente a Xibalbá, OVNI metálico sobre el desierto, jinete oscuro del Charro Negro, barco espectral). PROHIBIDO mostrar solo un paisaje vacío en la Escena 1.",
            "VARIEDAD VISUAL ESTRICTA Y UNA SOLA TOMA POR IMAGEN: cada escena DEBE tener un sujeto, plano y luz distintos a la escena anterior, manteniendo la coherencia de época y paleta definida en 'biblia_visual'. Cada 'prompt_imagen' debe describir UNA ÚNICA fotografía o escena vertical continua sin divisiones ni collages.",
            "En 'ubicacion_mapa': pon un lugar SOLO en la primera escena donde se ubica el caso o cultura de origen (y en otra escena únicamente si la historia se traslada a OTRA ciudad/región distinta; NUNCA repitas el mismo lugar).",
            "En 'search_query': escribe el nombre real del lugar, códice, templo u objeto histórico concreto de esa escena (o vacío si es una escena puramente mítica/dramática).",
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
        if end == total:
            if config.is_long:
                special_rules.append(
                    f"Escena {total} (FINAL): concluye el enigma, lanza una pregunta de debate e invita brevemente a suscribirse y comentar."
                )
            else:
                special_rules.append(
                    f"Escena {total} (FINAL): remata el enigma y lanza una pregunta binaria corta para comentarios. PROHIBIDO decir 'suscríbete' en formato corto."
                )
        if batch_heroes:
            special_rules.append(
                f"Para las escenas {batch_heroes}, rellena 'prompt_veo' (sin tocar 'narracion') con una toma en inglés (máx 45 palabras) "
                f"con movimiento cinematográfico ({aspect}), protagonista central del misterio y sonido ambiente sutil sin diálogos."
            )

        biome_line = f"ENTORNO INTERNO DE REFERENCIA (NO MENCIONAR 'BIOMA' EN VOZ): {biome_anchor}\n" if biome_anchor else ""
        base_prompt = (
            f'Guion documental profesional V2 sobre: "{topic}".\n'
            f"Lote: escenas {start + 1} a {end} de {total} totales.\n"
            f"CANTIDAD OBLIGATORIA: el array 'escenas' DEBE contener EXACTAMENTE {count} objetos (ni más ni menos).\n"
            f"{arc_guide}\n\n"
            f"{tone_dir}\n"
            f"ESTILO VISUAL ({aspect}): {style_dir}\n"
            f"{biome_line}"
            "SEGURIDAD PG-13 Y NORMAS DE COMUNIDAD TIKTOK/YOUTUBE (CRÍTICO — EVITAR BLOQUEOS AUTOMÁTICOS):\n"
            "- Sin sangre, violencia gráfica ni contenido explícito en imágenes ni texto.\n"
            "- En 'narracion' y 'titulo', EVITA palabras sensibles que los filtros automáticos de TikTok penalizan "
            "fuera de contexto histórico (como 'sangre', 'muertes masivas', 'suicidio', 'asesinato', 'cadáver', "
            "'masacre', 'histeria', 'enfermedad psicógena', 'hambrunas severas', 'autolesión'). "
            "Usa siempre equivalentes documentales respetuosos (ej.: 'fiebre intensa', 'pérdidas humanas', "
            "'tragedias', 'fallecimientos', 'colapso físico', 'fenómeno psicológico colectivo', 'crisis extrema').\n"
            f"{dossier_block}\n"
            + (f"ESCENAS YA NARRADAS (PROHIBIDO REPETIR ESTAS IDEAS):\n{history}\n\n" if history else "")
            + f"Cada escena debe tener {config.words_per_scene_min}-{config.words_per_scene_max} palabras en español rico, envolvente y cinematográfico.\n"
            + "\n".join(f"- {r}" for r in special_rules)
            + "\n\nDevuelve ÚNICAMENTE JSON válido:\n{\n"
            + meta_schema
            + '  "escenas": [\n'
            "    {\n"
            '      "narracion": "Texto narrado envolvente en español (sin prefijos ni etiquetas)",\n'
            '      "prompt_imagen": "Single full-bleed photograph prompt in English (no collage, no split panels, no text)",\n'
            '      "prompt_veo": "Cinematic motion video prompt in English (or empty if not hero scene)",\n'
            '      "search_query": "Concrete real place or historical object name (or empty)",\n'
            '      "capitulo": "RÓTULO BREVE EN MAYÚSCULAS",\n'
            '      "pie_foto": "",\n'
            '      "ubicacion_mapa": "Solo si esta escena introduce un lugar geográfico NUEVO, si no deja vacío"\n'
            "    }\n"
            "  ]\n}"
        )

        best_data: dict[str, Any] = {}
        best_scenes: list[dict[str, Any]] = []
        for batch_attempt in range(3):
            attempt_prompt = base_prompt
            if batch_attempt > 0:
                attempt_prompt += (
                    f"\n\nCORRECCIÓN CRÍTICA (intento {batch_attempt + 1}): anteriormente devolviste solo "
                    f"{len(best_scenes)} escenas. NECESITO EXACTAMENTE {count} escenas completas y válidas "
                    f"dentro del array 'escenas'."
                )
            prefer_gem = bool(config.gemini_api_key) if batch_attempt < 2 else not bool(config.groq_api_key)
            data = call_llm_json(attempt_prompt, config, prefer_gemini=prefer_gem)
            candidate_raw = data.get("escenas") or []
            valid_raw = [
                sc for sc in candidate_raw
                if isinstance(sc, dict) and str(sc.get("narracion", "")).strip()
            ] if isinstance(candidate_raw, list) else []
            if len(valid_raw) > len(best_scenes):
                best_data = data
                best_scenes = valid_raw
            if len(valid_raw) >= count:
                break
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
            metadata = {
                "titulo": str(data.get("titulo") or topic).strip()[:95],
                "tipo_bioma": raw_biome if raw_biome in VALID_BIOMES else "",
                "entorno_visual": str(data.get("entorno_visual") or "").strip(),
                "biblia_visual": str(data.get("biblia_visual") or "").strip()[:220],
                "ubicacion_lugar": str(data.get("ubicacion_lugar") or loc_default).strip(),
                "ubicacion_etiqueta": str(data.get("ubicacion_etiqueta") or loc_default).strip().upper()[:26],
                "pregunta_gancho": str(data.get("pregunta_gancho") or data.get("titulo") or topic).strip()[:48],
                "epoca_o_dato": str(data.get("epoca_o_dato") or "").strip()[:30],
                "pregunta_debate": str(data.get("pregunta_debate") or "").strip(),
                "comparativa": data.get("comparativa") if isinstance(data.get("comparativa"), dict) else {},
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
                "newspaper", "screen", "control", "cockpit", "vehicle", "truck", "jeep", "aircraft",
            )
            short_anchor = biome_anchor.split(",")[0].strip() if biome_anchor else ""
            if (
                short_anchor
                and not any(h in prompt_img.lower() for h in non_landscape_hints)
                and short_anchor.lower() not in prompt_img.lower()
            ):
                prompt_img = f"{prompt_img}, set in {short_anchor}"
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
                    "prompt_veo": prompt_veo if is_hero else "",
                    "search_query": str(sc.get("search_query", "")).strip(),
                    "capitulo": str(sc.get("capitulo", "")).strip()[:34],
                    "pie_foto": str(sc.get("pie_foto", "")).strip()[:48],
                    "ubicacion_mapa": str(sc.get("ubicacion_mapa", "")).strip()[:44],
                }
            )

    return {
        "topic": topic,
        "slug": slugify_topic(topic),
        "titulo": metadata.get("titulo") or topic,
        "tipo_bioma": metadata.get("tipo_bioma", ""),
        "entorno_visual": metadata.get("entorno_visual", ""),
        "biblia_visual": metadata.get("biblia_visual", ""),
        "ubicacion_lugar": metadata.get("ubicacion_lugar", ""),
        "ubicacion_etiqueta": metadata.get("ubicacion_etiqueta", ""),
        "pregunta_gancho": metadata.get("pregunta_gancho", ""),
        "epoca_o_dato": metadata.get("epoca_o_dato", ""),
        "pregunta_debate": metadata.get("pregunta_debate", ""),
        "comparativa": metadata.get("comparativa") or {},
        "plataformas": metadata.get("plataformas") or {},
        "video_format": config.video_format,
        "visual_style": config.visual_style,
        "narrative_tone": effective_tone,
        "narrative_archetype": archetype,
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
