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


def _call_groq(prompt: str, api_key: str, model: str) -> str:
    client = Groq(api_key=api_key)
    kwargs: dict[str, Any] = {
        "messages": [{"role": "user", "content": prompt}],
        "model": model,
        "max_completion_tokens": 8192,
        "temperature": 0.35,
        "response_format": {"type": "json_object"},
    }
    try:
        resp = client.chat.completions.create(**kwargs)
    except Exception:
        kwargs.pop("response_format", None)
        resp = client.chat.completions.create(**kwargs)
    return resp.choices[0].message.content or ""


def _call_gemini(prompt: str, api_key: str, model: str) -> str:
    url = (
        "https://generativelanguage.googleapis.com/v1beta/models/"
        f"{model}:generateContent?key={api_key}"
    )
    payload = {
        "contents": [{"parts": [{"text": prompt}]}],
        "generationConfig": {"temperature": 0.35, "responseMimeType": "application/json"},
    }
    resp = requests.post(url, json=payload, timeout=60)
    resp.raise_for_status()
    data = resp.json()
    return data["candidates"][0]["content"]["parts"][0]["text"]


def call_llm_json(prompt: str, config: Config, prefer_gemini: bool = True) -> dict[str, Any]:
    """Call Gemini (Flash/Pro) or Groq with retries and strict JSON extraction."""
    groq_providers: list[tuple[str, str]] = []
    gemini_providers: list[tuple[str, str]] = []

    if config.gemini_api_key:
        for gm in (config.gemini_model, "gemini-3.8-flash", "gemini-2.5-flash"):
            if ("gemini", gm) not in gemini_providers:
                gemini_providers.append(("gemini", gm))
    if config.groq_api_key:
        for m in detect_groq_models(Groq(api_key=config.groq_api_key))[:3]:
            groq_providers.append(("groq", m))

    providers = (gemini_providers + groq_providers) if prefer_gemini else (groq_providers + gemini_providers)
    if not providers:
        raise RuntimeError("Configura GEMINI_API_KEY o GROQ_API_KEY para generar el guion V2.")

    last_err = "Sin respuesta"
    for provider, model in providers:
        for attempt in range(3):
            try:
                raw = (
                    _call_gemini(prompt, config.gemini_api_key, model)
                    if provider == "gemini"
                    else _call_groq(prompt, config.groq_api_key, model)
                )
                parsed = json.loads(strip_json_fences(raw))
                if isinstance(parsed, dict):
                    return parsed
            except Exception as exc:
                last_err = f"{provider}/{model}: {exc}"
                if any(tok in str(exc) for tok in ("404", "400", "401", "403", "decommissioned")):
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


def _tone_instructions(narrative_tone: str) -> str:
    if narrative_tone == "mistico":
        return (
            "TONO MÍSTICO Y DINÁMICO: narración envolvente, respetuosa con la tradición y simbología, "
            "frases claras con ritmo vivo (nada lento ni relleno)."
        )
    return (
        "TONO TÉCNICO E INVESTIGATIVO ÁGIL: narración directa de archivo (estilo CartoVerso/Vox), "
        "precisa en hechos reales, lugares y contraste entre ciencia y misterio."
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
    """Run live Google Search Grounding via Gemini to build a verified factual dossier + archive entities."""
    if not (config.gemini_api_key and config.enable_google_search_research):
        return "", [], []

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

    hero_indices = select_hero_scene_indices(config.num_scenes, config.hero_clips_budget)
    style_dir = _style_visual_direction(config.visual_style)
    tone_dir = _tone_instructions(config.narrative_tone)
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
    batch_size = 5
    total = config.num_scenes

    for start in range(0, total, batch_size):
        count = min(batch_size, total - start)
        end = start + count
        need_meta = start == 0
        history = "\n".join(
            f"Escena {i + 1}: {s['narracion']}" for i, s in enumerate(all_scenes[-4:])
        )
        batch_heroes = [i + 1 for i in range(start, end) if i in hero_indices]
        biome_anchor = str(metadata.get("entorno_visual") or "").strip()

        meta_schema = (
            '  "titulo": "Título principal atractivo (máx 65 chars)",\n'
            '  "tipo_bioma": "EXACTAMENTE uno de: desert, forest, mountain, ocean, urban, medieval, ruins, arctic",\n'
            '  "entorno_visual": "Ancla geográfica exacta en inglés (ej. arid Mexican Chihuahuan desert, dry red dirt, scrubland, rocky mesa, no green forests or flowers)",\n'
            '  "ubicacion_lugar": "Lugar real para geocodificar en mapa (ej. Mapimí, Durango, Mexico)",\n'
            '  "ubicacion_etiqueta": "LUGAR EN MAYÚSCULAS (máx 24 chars, ej. DURANGO, MÉXICO)",\n'
            '  "pregunta_gancho": "Titular corto de portada (máx 42 chars, ej. ¿Qué oculta la Zona del Silencio?)",\n'
            '  "epoca_o_dato": "Año o dato breve (ej. DESDE 1970)",\n'
            '  "pregunta_debate": "Pregunta binaria corta para generar comentarios",\n'
            '  "comparativa": {\n'
            '    "titulo_izq": "EVIDENCIA / CIENCIA",\n'
            '    "texto_izq": "Síntesis clara en máx 80 caracteres",\n'
            '    "titulo_der": "INCÓGNITA / MISTERIO",\n'
            '    "texto_der": "Síntesis clara en máx 80 caracteres"\n'
            "  },\n"
            '  "plataformas": {\n'
            '    "youtube": {"titulo": "SEO máx 75 chars", "descripcion": "2 párrafos + pregunta de debate", "hashtags": ["#document_ai", "#misterio"]},\n'
            '    "tiktok": {"titulo": "Gancho corto máx 85 chars", "descripcion": "2 frases virales + pregunta binaria", "hashtags": ["#historiasreales", "#misterio", "#document_ai"]},\n'
            '    "facebook": {"titulo": "Título conversacional", "descripcion": "2 párrafos + pregunta final", "hashtags": ["#document_ai", "#documental"]}\n'
            "  },\n"
            if need_meta
            else ""
        )

        special_rules: list[str] = [
            "PROHIBIDO escribir etiquetas internas como 'ESCENA HÉROE:', 'Escena 1:' o saludos como 'Hoy en document_ai' dentro del campo 'narracion'.",
            "PROHIBIDO usar la palabra 'bioma' en 'narracion' o dedicar una escena de relleno a describir el clima o el terreno; 'tipo_bioma' y 'entorno_visual' son SOLO guías internas para las imágenes. Menciona el lugar brevemente solo si aporta a la historia.",
            "GANCHO VISUAL OBLIGATORIO DEL TEMA CENTRAL: aunque el tono sea técnico o el fenómeno no esté comprobado científicamente, 'prompt_imagen' y 'prompt_veo' de la Escena 1 (y de al menos una escena clave de clímax) DEBEN mostrar explícitamente y de forma cinematográfica al PROTAGONISTA CENTRAL DEL CASO en el lugar real (ej.: si es un OVNI, una nave/disco metálico brillante o luces anómalas surcando el cielo sobre el desierto; si es el Charro Negro, un jinete oscuro con sombrero charro en un camino colonial nocturno; si es un críptido/fantasma/criatura, su silueta inquietante en la bruma; si es un barco fantasma, un velero espectral en la niebla). PROHIBIDO mostrar solo un paisaje vacío en la Escena 1 cuando el tema promete un fenómeno o entidad concreta.",
            "VARIEDAD VISUAL ESTRICTA (PROHIBIDO REPETIR ENCUADRES): CADA escena DEBE tener un sujeto principal, plano y luz TOTALMENTE DISTINTOS a la escena anterior. Alterna entre: (1) plano amplio del fenómeno en el cielo/horizonte, (2) primer plano macro de un objeto o pista (radar de época, radio antigua, brújula, restos metálicos, documento de archivo, instrumento científico), (3) interior oscuro o sala de control/investigación, (4) carretera nocturna con faros o siluetas de testigos/investigadores, (5) edificio, monumento o lugar histórico concreto. NUNCA describas dos paisajes vacíos similares seguidos.",
            "En 'search_query' escribe en CADA escena una entidad o sujeto concreto y DIFERENTE buscable en Wikipedia/Wikimedia (ej. 'Coyame del Sotol', 'Athena RTV rocket', 'USAF radar station 1970s', 'Chihuahuan Desert', 'Cessna aircraft').",
            "En los campos visuales en inglés ('prompt_imagen', 'prompt_veo'), respeta la geografía real exacta (ej. en desiertos de México/América: NUNCA camellos, pirámides de Egipto, flores ni bosques verdes).",
        ]
        if start == 0:
            special_rules.append(
                "Escena 1: arranca DIRECTO en el segundo 0 con un gancho impactante o pregunta del caso (prohibido presentarse o saludar)."
            )
        if end == total:
            if config.is_long:
                special_rules.append(
                    f"Escena {total} (FINAL): concluye el enigma, lanza una pregunta de debate e invita brevemente a suscribirse y comentar."
                )
            else:
                special_rules.append(
                    f"Escena {total} (FINAL): remata el enigma y lanza una pregunta binaria corta para comentarios (ej. '¿Fenómeno natural o algo más? Te leo'). PROHIBIDO decir 'suscríbete' en formato corto."
                )
        if batch_heroes:
            special_rules.append(
                f"Para las escenas {batch_heroes}, rellena el campo 'prompt_veo' (NO modifiques 'narracion'!) con una toma cinematográfica en inglés (máx 45 palabras) "
                f"con movimiento de cámara ({aspect}, slow dolly/tracking/aerial), bioma real exacto y sonido ambiente sutil sin diálogos."
            )

        biome_line = f"BIOMA OBLIGATORIO PARA TODAS LAS ESCENAS: {biome_anchor}\n" if biome_anchor else ""
        base_prompt = (
            f'Guion documental V2 sobre: "{topic}".\n'
            f"Lote: escenas {start + 1} a {end} de {total} totales.\n"
            f"CANTIDAD OBLIGATORIA: el array 'escenas' DEBE contener EXACTAMENTE {count} objetos (ni más ni menos).\n"
            f"{tone_dir}\n"
            f"ESTILO VISUAL ({aspect}): {style_dir}\n"
            f"{biome_line}"
            "SEGURIDAD PG-13: sin sangre, violencia gráfica ni contenido explícito.\n"
            f"{dossier_block}\n"
            + (f"CONTINUIDAD PREVIA:\n{history}\n\n" if history else "")
            + f"Cada escena debe tener {config.words_per_scene_min}-{config.words_per_scene_max} palabras en español natural y ágil.\n"
            + "\n".join(f"- {r}" for r in special_rules)
            + "\n\nDevuelve ÚNICAMENTE JSON válido:\n{\n"
            + meta_schema
            + '  "escenas": [\n'
            "    {\n"
            '      "narracion": "Texto narrado limpio en español (sin prefijos ni etiquetas)",\n'
            '      "prompt_imagen": "Prompt visual en inglés fiel al bioma real (sin texto ni marcas)",\n'
            '      "prompt_veo": "Prompt cinematográfico en inglés para Veo 3.1 (o vacío si no es escena héroe)",\n'
            '      "search_query": "2-4 palabras en inglés precisas del lugar/bioma real",\n'
            '      "capitulo": "RÓTULO BREVE EN MAYÚSCULAS",\n'
            '      "pie_foto": "Pie de foto documental breve en español",\n'
            '      "ubicacion_mapa": "Lugar concreto solo si esta escena menciona una ubicación para mapa, si no deja vacío"\n'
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
        "ubicacion_lugar": metadata.get("ubicacion_lugar", ""),
        "ubicacion_etiqueta": metadata.get("ubicacion_etiqueta", ""),
        "pregunta_gancho": metadata.get("pregunta_gancho", ""),
        "epoca_o_dato": metadata.get("epoca_o_dato", ""),
        "pregunta_debate": metadata.get("pregunta_debate", ""),
        "comparativa": metadata.get("comparativa") or {},
        "plataformas": metadata.get("plataformas") or {},
        "video_format": config.video_format,
        "visual_style": config.visual_style,
        "narrative_tone": config.narrative_tone,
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
