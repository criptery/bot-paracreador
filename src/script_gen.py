"""Script, chapter outline, and per-platform social metadata generation."""

from __future__ import annotations

import json
import re
import time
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


def strip_json_fences(raw: str) -> str:
    """Extract JSON object from optional Markdown fences or surrounding text."""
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
    """Return ordered list of active text generation models on the Groq account."""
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
    except Exception as exc:
        print(f"⚠️ No se pudieron listar modelos de Groq: {exc}")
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
    resp = requests.post(url, json=payload, timeout=50)
    resp.raise_for_status()
    data = resp.json()
    return data["candidates"][0]["content"]["parts"][0]["text"]


def call_llm_json(prompt: str, config: Config, prefer_gemini: bool = False) -> dict[str, Any]:
    """Call Groq or Gemini with retries and return a parsed JSON dictionary."""
    groq_providers: list[tuple[str, str]] = []
    gemini_providers: list[tuple[str, str]] = []

    if config.groq_api_key:
        for groq_model in detect_groq_models(Groq(api_key=config.groq_api_key))[:3]:
            groq_providers.append(("groq", groq_model))
    if config.gemini_api_key:
        for gm in (config.gemini_model, "gemini-3.8-flash"):
            if ("gemini", gm) not in gemini_providers:
                gemini_providers.append(("gemini", gm))

    providers = (gemini_providers + groq_providers) if prefer_gemini else (groq_providers + gemini_providers)
    if not providers:
        raise RuntimeError(
            "Configura GROQ_API_KEY o GEMINI_API_KEY antes de generar el guion."
        )

    last_error = "Sin respuesta"
    for provider, model in providers:
        for attempt in range(3):
            current_prompt = prompt
            if attempt > 0:
                current_prompt += (
                    "\nIMPORTANTE: La respuesta anterior no fue JSON válido. "
                    "Devuelve únicamente un único objeto JSON válido y completo."
                )
            try:
                raw = (
                    _call_groq(current_prompt, config.groq_api_key, model)
                    if provider == "groq"
                    else _call_gemini(current_prompt, config.gemini_api_key, model)
                )
                parsed = json.loads(strip_json_fences(raw))
                if isinstance(parsed, dict):
                    return parsed
            except Exception as exc:
                last_error = f"{provider} ({model}) intento {attempt + 1}: {exc}"
                time.sleep(2)
    raise RuntimeError(f"Error generando respuesta JSON: {last_error}")


def _trim_words(text: str, max_len: int) -> str:
    """Trim text cleanly at word boundaries without cutting words in half."""
    cleaned = " ".join(str(text).split()).strip()
    if len(cleaned) <= max_len:
        return cleaned
    cut = cleaned[:max_len].rsplit(" ", 1)[0].rstrip(" ,;:-")
    return cut or cleaned[:max_len]


def strip_channel_intro(narration: str) -> str:
    """Remove accidental 'Hoy en document_ai...' / academic openers from Scene 1."""
    cleaned = narration.strip()
    patterns = [
        r"^(?:hola[\s,!¡.]*)?(?:bienvenidos|bienvenido|hoy|en\s+este\s+(?:video|episodio|documental))\s+(?:a|en)\s+['\"“”]?document[_\s-]?ai['\"“”]?[\s,:;.!\-—]*",
        r"^(?:hola[\s,!¡.]*)?en\s+['\"“”]?document[_\s-]?ai['\"“”]?[\s,:;.!\-—]*",
        r"^bienvenidos\s+(?:a\s+un\s+nuevo\s+video|al\s+canal)[\s,:;.!\-—]*",
        r"^en\s+apenas\s+(?:un|dos|tres)\s+minutos[\s,:;.!\-—]*",
    ]
    for pat in patterns:
        updated = re.sub(pat, "", cleaned, flags=re.IGNORECASE).strip()
        if updated and len(updated) >= 15:
            cleaned = updated[0].upper() + updated[1:]
    return cleaned


def validate_batch(
    batch: dict[str, Any], expected_count: int, require_metadata: bool
) -> list[dict[str, str]]:
    """Validate structure of a generated script batch."""
    scenes = batch.get("escenas")
    if not isinstance(scenes, list) or len(scenes) != expected_count:
        raise ValueError(f"Se esperaban {expected_count} escenas.")
    if require_metadata and not str(batch.get("titulo", "")).strip():
        raise ValueError("Falta el campo 'titulo'.")

    normalized: list[dict[str, str]] = []
    for idx, scene in enumerate(scenes):
        if not isinstance(scene, dict):
            raise ValueError("Cada escena debe ser un objeto JSON.")
        narracion = str(scene.get("narracion", "")).strip()
        if require_metadata and idx == 0:
            narracion = strip_channel_intro(narracion)
        prompt_imagen = str(scene.get("prompt_imagen", "")).strip()
        prompt_imagen_2 = str(scene.get("prompt_imagen_2", "")).strip()
        search_query = str(scene.get("search_query", "")).strip()
        search_query_2 = str(scene.get("search_query_2", "")).strip()
        capitulo = str(scene.get("capitulo", "")).strip()
        pie_foto = str(scene.get("pie_foto", "")).strip()
        dato_clave = str(scene.get("dato_clave", "")).strip()
        if not narracion or not prompt_imagen:
            raise ValueError("Cada escena requiere 'narracion' y 'prompt_imagen'.")
        item = {"narracion": narracion, "prompt_imagen": prompt_imagen}
        if prompt_imagen_2:
            item["prompt_imagen_2"] = prompt_imagen_2
        if search_query:
            item["search_query"] = search_query
        if search_query_2:
            item["search_query_2"] = search_query_2
        if capitulo:
            item["capitulo"] = capitulo[:34]
        if pie_foto:
            item["pie_foto"] = pie_foto[:48]
        if dato_clave:
            item["dato_clave"] = dato_clave.upper()[:28]
        normalized.append(item)
    return normalized


def _style_visual_guidance(visual_style: str) -> str:
    if visual_style == "atlas":
        return (
            "Estilo visual ATLAS / EXPEDIENTE DOCUMENTAL (tipo CartoVerso / Vox): "
            "describe fotografías históricas, mapas antiguos, lugares reales, documentos de archivo o reconstrucciones sobrias en inglés para mostrar dentro de tarjetas flotantes sobre un mapa oscuro, sin mencionar pixel art."
        )
    if visual_style == "pokemon":
        return (
            "Estilo visual GAME BOY / GBA PIXEL ART (inspirado en Pokémon clásico RPG): "
            "escenarios top-down o vista isométrica retro con paleta vibrante GBA, edificios/senderos/interiores en cuadrícula pixelada y ambiente misterioso."
        )
    if visual_style == "real":
        return (
            "Estilo visual DOCUMENTAL CON FOTOS REALES: "
            "describe fotografías documentales reales, históricas o periodísticas del lugar/sujeto exacto (ej. representación folclórica real, edificio real, archivo histórico), sin mencionar pixel art."
        )
    return (
        "Estilo visual ILUSTRACIÓN AMBIENTAL RETRO 16-BIT: "
        "arquitectura detallada, iluminación dramática con velas/lámparas/rayos de luz y objetos clave claros."
    )


def _generate_long_outline(topic: str, total_scenes: int, config: Config) -> list[str]:
    """Generate a chapter outline tailored to technical or mystical narrative tone."""
    is_mistico = config.narrative_tone == "mistico"
    tone_desc = (
        "narrativa mística, espiritual y creyente (fe, energías, testimonios vivenciales y simbolismo sagrado/ancestral)"
        if is_mistico
        else "investigación documental técnica, periodística e histórica (fechas, archivos, evidencia e hipótesis racionales)"
    )
    prompt = f"""
Eres director editorial del canal "document_ai".
Diseña una escaleta de {total_scenes} escenas con enfoque de {tone_desc} sobre: "{topic}".
Devuelve ÚNICAMENTE un objeto JSON válido:
{{
  "capitulos": [
    "Capítulo 1 (Escenas 1-4): Apertura envolvente, lugar y origen",
    "Capítulo 2 (Escenas 5-9): Tradición, antecedentes y contexto",
    "Capítulo 3 (Escenas 10-15): Relatos centrales, señales o registros clave",
    "Capítulo 4 (Escenas 16-20): Significado profundo o análisis de las manifestaciones",
    "Capítulo 5 (Escenas 21-{total_scenes}): Reflexión final, mensaje para el espectador y CTA"
  ]
}}
Ajusta los títulos específicamente al tema "{topic}" sin inventar datos falsos.
""".strip()
    try:
        data = call_llm_json(prompt, config, prefer_gemini=bool(config.gemini_api_key))
        caps = data.get("capitulos", [])
        if isinstance(caps, list) and caps:
            return [str(c).strip() for c in caps]
    except Exception as exc:
        print(f"⚠️ No se pudo generar escaleta previa ({exc}); continuando sin escaleta.")
    return []


def _generate_platform_metadata(
    topic: str,
    title: str,
    scenes: list[dict[str, str]],
    config: Config,
    debate_question: str = "",
) -> dict[str, Any]:
    """Generate tailored titles, descriptions, and hashtags for YouTube, TikTok, and Facebook."""
    summary = " ".join(s["narracion"] for s in scenes[:3])[:500]
    shorts_note = (
        "El video dura menos de 3 minutos (YouTube Shorts)."
        if not config.is_long
        else "El video es un documental largo horizontal 16:9."
    )
    is_mistico = config.narrative_tone == "mistico"
    tone_hint = (
        "Enfoque místico y espiritual (usa hashtags como #Espiritualidad #MisteriosAncestrales #Energias #Paranormal)."
        if is_mistico
        else "Enfoque de investigación técnica y documental (usa hashtags como #Investigacion #HistoriaReal #Archivos #Misterio)."
    )
    q_hint = (
        f'Incluye esta pregunta de debate específica al final de las descripciones: "{debate_question}"'
        if debate_question
        else "Cierra cada descripción con una pregunta específica y concreta sobre el caso que motive a comentar experiencias o teorías."
    )
    prompt = f"""
Genera metadatos completos y atractivos por red social sobre: "{topic}".
Título base: "{title}". {shorts_note} {tone_hint}
{q_hint}
Resumen inicial: "{summary}"

Devuelve ÚNICAMENTE un objeto JSON válido:
{{
  "youtube": {{
    "titulo": "Título SEO intrigante en formato pregunta o dato fuerte (máx 85 caracteres)",
    "descripcion": "Descripción de 3 líneas contando el gancho del caso + pregunta de debate al final.",
    "hashtags": ["#document_ai", "#Misterio", "#HistoriasReales", "#Latinoamerica"]
  }},
  "tiktok": {{
    "titulo": "Gancho emocional o pregunta impactante (máx 110 caracteres, frase completa sin cortar)",
    "descripcion": "2 frases directas con un dato sorprendente del caso + pregunta binaria de máx 8 palabras fácil de responder.",
    "hashtags": ["#historiasreales", "#curiosidadesenespañol", "#misterio", "#leyendas", "#document_ai"]
  }},
  "facebook": {{
    "titulo": "Título intrigante para Facebook Watch (máx 90 caracteres)",
    "descripcion": "2-3 líneas atrapantes cerrando con la pregunta de debate.",
    "hashtags": ["#document_ai", "#HistoriasReales", "#Misterios"]
  }}
}}
""".strip()
    try:
        data = call_llm_json(prompt, config, prefer_gemini=bool(config.gemini_api_key))
        result: dict[str, Any] = {}
        for net in ("youtube", "tiktok", "facebook"):
            block = data.get(net, {})
            if isinstance(block, dict):
                tags = [
                    t if str(t).startswith("#") else f"#{t}"
                    for t in (block.get("hashtags") or ["#document_ai"])[:6]
                ]
                if net == "youtube" and not config.is_long and "#shorts" not in [t.lower() for t in tags]:
                    tags.insert(0, "#Shorts")
                max_t = 135 if net == "tiktok" else 95
                t_val = _trim_words(str(block.get("titulo") or title), max_t)
                d_val = str(block.get("descripcion") or "").strip()
                if debate_question and "?" not in d_val and "¿" not in d_val:
                    d_val = f"{d_val}\n{debate_question}".strip()
                result[net] = {
                    "titulo": t_val,
                    "descripcion": d_val or title,
                    "hashtags": tags,
                }
        if len(result) == 3:
            return result
    except Exception as exc:
        print(f"⚠️ Error generando metadatos por plataforma ({exc}); usando respaldo.")

    default_tag = "#Espiritualidad" if is_mistico else "#HistoriasReales"
    q_tail = debate_question or "¿Crees que fue real o leyenda? Te leo."
    base_tags = (
        ["#Shorts", "#document_ai", default_tag, "#Misterio"]
        if not config.is_long
        else ["#document_ai", "#Documental", default_tag, "#Misterio"]
    )
    return {
        "youtube": {"titulo": _trim_words(title, 95), "descripcion": f"{title}\n\n{q_tail}", "hashtags": base_tags},
        "tiktok": {
            "titulo": _trim_words(title, 130),
            "descripcion": f"Uno de los casos más inquietantes documentados.\n{q_tail}",
            "hashtags": ["#historiasreales", "#curiosidadesenespañol", "#misterio", "#leyendas", "#document_ai"],
        },
        "facebook": {"titulo": _trim_words(title, 95), "descripcion": f"{title}\n\n{q_tail}", "hashtags": ["#document_ai", default_tag, "#Misterio"]},
    }


def create_script(topic: str, config: Config) -> dict[str, Any]:
    """Generate a punchy, hook-first script with Atlas/Expediente metadata and dual visuals."""
    total_scenes = max(4, config.num_scenes)
    batch_size = 5
    all_scenes: list[dict[str, str]] = []
    title = f"Caso: {topic}"
    description = f"Documental sobre {topic}."
    ubicacion_lugar = topic.split("(")[0].strip()
    ubicacion_etiqueta = ubicacion_lugar.upper()[:24]
    pregunta_gancho = title[:42]
    epoca_o_dato = ""
    pregunta_debate = f"¿Cuál crees que es la verdadera explicación detrás de {ubicacion_lugar}?"
    comparativa: dict[str, str] = {
        "titulo_izq": "EVIDENCIA DOCUMENTADA",
        "texto_izq": "Registros históricos y testimonios coincidentes de la época.",
        "titulo_der": "INCÓGNITA ABIERTA",
        "texto_der": "Detalles clave que todavía dividen a historiadores y científicos.",
    }
    is_mistico = config.narrative_tone == "mistico"
    hashtags = (
        ["#Shorts", "#document_ai", "#Espiritualidad" if is_mistico else "#Investigacion"]
        if not config.is_long
        else ["#document_ai", "#Documental", "#Espiritualidad" if is_mistico else "#Investigacion"]
    )

    outline = _generate_long_outline(topic, total_scenes, config) if config.is_long else []
    outline_text = (
        "Escaleta oficial del documental (respétala estrictamente):\n" + "\n".join(f"- {c}" for c in outline)
        if outline
        else ""
    )
    visual_guidance = _style_visual_guidance(config.visual_style)
    prefer_gemini = bool(config.gemini_api_key and config.is_long)

    persona = (
        "Eres un narrador de relatos virales de misterio y folclore: cuentas historias vívidas que atrapan desde el primer segundo, jamás suenas como ensayo escolar ni noticiero."
        if is_mistico
        else "Eres un narrador viral de historias reales y enigmas (estilo Empty / Un Giro Curioso / CartoVerso): ritmo rápido, escenas sensoriales concretas y datos impactantes."
    )
    tone_rules = (
        "- STORYTELLING SENSORIAL MÍSTICO: describe lo que la gente vio, oyó y sintió en la oscuridad. Frases cortas con tensión creciente. PROHIBIDO usar muletillas académicas ('analizaremos', 'exploraremos', 'descubriremos', 'en apenas dos minutos')."
        if is_mistico
        else "- STORYTELLING SENSORIAL REAL: cuenta la historia como relato cinematográfico con hechos físicos tangibles (años, lugares, lo que sintieron los testigos). PROHIBIDO sonar a tarea escolar ('analizaremos', 'exploraremos', 'investigadores señalan que', 'en apenas dos minutos'). NO inventes datos falsos."
    )
    grounding_rule = (
        "- CONTROL ESTRICTO DE ALUCINACIONES (NOMBRES Y CASOS): Si el tema incluye el nombre de una persona (ej. 'Ann Hodges', 'Bob Lazar'), cíñete EXCLUSIVAMENTE al caso histórico/documentado real y verificado de esa persona (lugar, fecha y hechos reales). Si algún detalle no es seguro, NO inventes biografías, fechas ni testigos ficticios."
    )

    for start in range(0, total_scenes, batch_size):
        count = min(batch_size, total_scenes - start)
        include_meta = start == 0
        is_final_batch = (start + count) >= total_scenes

        previous_summary = ""
        if all_scenes:
            history = "\n".join(
                f"  - Escena {i + 1}: {s['narracion']}"
                for i, s in enumerate(all_scenes[-6:])
            )
            previous_summary = (
                f"Últimas escenas ya narradas (llevas {len(all_scenes)} de {total_scenes}; "
                "continúa exactamente desde aquí SIN repetir ni reiniciar):\n"
                f"{history}"
            )

        closing_cta = (
            "  * ÚLTIMA escena (OBLIGATORIA - Remate + pregunta binaria): Cierra con un dato o giro final memorable y lanza UNA pregunta binaria corta fácil de responder en comentarios (ej. '¿Real o montaje? Te leo'). PROHIBIDO decir 'suscríbete', 'document_ai' o pedir likes largos."
            if not config.is_long
            else "  * ÚLTIMA escena (OBLIGATORIA - Cierre + pregunta de debate): Cierra con el enigma abierto, una pregunta específica para comentarios y una invitación breve a suscribirse y guardar el video."
        )
        if include_meta and is_final_batch:
            batch_structure = (
                "- ESTRUCTURA COMPLETA DE ESTE RELATO CORTO VIRAL:\n"
                "  * Escena 1 (GANCHO 0-3s): PROHIBIDO saludar, mencionar 'document_ai' o decir 'analizaremos/exploraremos'. Arranca en seco con un contraste humano o pregunta brutal (ej. '¿Te imaginas vivir encima de un fuego?' o 'En 1995, un pueblo entero en Córdoba vio bajar una luz...').\n"
                "  * Escena 2: Escena cotidiana / línea base real (lugar, año y detonante físico).\n"
                "  * Escenas 3-4: Escalada sensorial de tensión (qué vieron, sintieron o registraron los testigos).\n"
                "  * Penúltima escena: El giro o contraste entre la explicación oficial y lo inexplicable.\n"
                f"{closing_cta}"
            )
        elif include_meta:
            batch_structure = (
                "- ESTRUCTURA DE ESTE PRIMER LOTE:\n"
                "  * Escena 1 (OBLIGATORIA - GANCHO 0-3s): PROHIBIDO saludar, presentarte o mencionar 'document_ai', 'hoy en', 'bienvenidos', 'analizaremos' o 'exploraremos'. Arranca INMEDIATAMENTE con un contraste humano impactante o una pregunta imposible de ignorar.\n"
                "  * Escena 2: Línea base real (lugar exacto, año y detonante concreto).\n"
                "  * Escenas 3-4: Escalada física/sensorial con testimonios y consecuencias reales.\n"
                "  * Escena 5: Primer giro inquietante o evidencia clave."
            )
        elif is_final_batch:
            batch_structure = (
                "- ESTRUCTURA DE ESTE LOTE FINAL:\n"
                "  * Penúltima escena: balance directo entre evidencia/ciencia e incógnita abierta.\n"
                f"{closing_cta}"
            )
        else:
            batch_structure = (
                "- ESTRUCTURA DE ESTE LOTE INTERMEDIO:\n"
                "  * Mantén tensión viva con 1 revelación o detalle físico sorprendente por escena sin repetir ni cerrar el relato."
            )

        meta_fields = (
            '"titulo": "Título atractivo (máx 65 caracteres)",\n'
            '  "descripcion": "Descripción breve con pregunta de debate (2 líneas)",\n'
            '  "hashtags": ["#document_ai", "#Misterio", "#Historia"],\n'
            '  "ubicacion_lugar": "Ciudad/región y país reales para ubicar en mapa (ej. Suffolk, England)",\n'
            '  "ubicacion_etiqueta": "LUGAR EN MAYÚSCULAS (máx 24 chars, ej. SUFFOLK, INGLATERRA)",\n'
            '  "pregunta_gancho": "Subtítulo corto estilo titular (máx 42 chars, ej. ¿De dónde salieron los niños verdes?)",\n'
            '  "epoca_o_dato": "Año o dato clave breve (ej. SIGLO XII · 1150)",\n'
            '  "pregunta_debate": "Pregunta específica para comentarios sobre este caso concreto",\n'
            '  "comparativa": {\n'
            '    "titulo_izq": "EVIDENCIA / CIENCIA",\n'
            '    "texto_izq": "Síntesis clara en máx 75 caracteres",\n'
            '    "titulo_der": "INCÓGNITA / MISTERIO",\n'
            '    "texto_der": "Síntesis clara en máx 75 caracteres"\n'
            "  },\n"
            if include_meta
            else ""
        )

        duration_target = "8 a 12 minutos" if config.is_long else "65 a 80 segundos (TikTok/Shorts viral)"
        prompt = f"""
{persona}
Tema: "{topic}".
{outline_text}
{previous_summary}

Devuelve ÚNICAMENTE un objeto JSON válido (sin Markdown ni comentarios).
Genera exactamente {count} escenas secuenciales (escenas {start + 1} a {start + count} de {total_scenes}).

Reglas estrictas:
{tone_rules}
{grounding_rule}
- Duración objetivo total del video: {duration_target}.
- SEGURIDAD PG-13: Prohibido sangre, cadáveres, heridas, desnudos o violencia gráfica.
{batch_structure}
- Cada "narracion" debe tener entre {config.words_per_scene_min} y {config.words_per_scene_max} palabras en español directo, sensorial y ágil.
- {visual_guidance}
- Para dar ritmo dinámico, CADA escena lleva DOS visuales distintos (primera mitad y segunda mitad de esa narración):
  * "prompt_imagen" (20-28 palabras en inglés): plano general/ambiente de la primera mitad.
  * "prompt_imagen_2" (20-28 palabras en inglés): plano detalle o acción de la segunda mitad.
  * "search_query" y "search_query_2" (2-4 palabras clave en inglés concretas y distintas entre sí para fotos/videos reales del tema).
  * "capitulo": rótulo breve en MAYÚSCULAS del bloque (2-3 palabras, ej. "EL HALLAZGO", "LOS TESTIGOS").
  * "dato_clave": etiqueta de impacto de 2-4 palabras en MAYÚSCULAS con año, cifra o hecho impactante (ej. "1962 · 1,000 PERSONAS", "EL PISO QUEMABA", "CÓRDOBA · 1995").
  * "pie_foto": pie de foto documental breve en español (3-6 palabras, ej. "Crónica medieval de Suffolk").
- No uses comillas dobles sin escapar dentro de los valores.

Formato JSON exacto:
{{
  {meta_fields}"escenas": [
    {{
      "narracion": "Texto narrado para esta escena.",
      "prompt_imagen": "Wide atmospheric English visual description for first half",
      "prompt_imagen_2": "Close-up or action English visual description for second half",
      "search_query": "exact topic keywords part 1",
      "search_query_2": "exact topic keywords part 2",
      "capitulo": "EL HALLAZGO",
      "dato_clave": "1981 · 20 LUCES POR SEMANA",
      "pie_foto": "Archivo histórico del lugar"
    }}
  ]
}}
""".strip()

        for attempt in range(3):
            data = call_llm_json(prompt, config, prefer_gemini=prefer_gemini)
            try:
                scenes = validate_batch(data, count, include_meta)
                if include_meta:
                    title = str(data["titulo"]).strip()[:95]
                    description = str(data.get("descripcion", description)).strip()
                    ubicacion_lugar = str(data.get("ubicacion_lugar") or ubicacion_lugar).strip()
                    ubicacion_etiqueta = str(data.get("ubicacion_etiqueta") or ubicacion_lugar).strip().upper()[:26]
                    pregunta_gancho = str(data.get("pregunta_gancho") or title).strip()[:48]
                    epoca_o_dato = str(data.get("epoca_o_dato") or "").strip()[:30]
                    pregunta_debate = str(data.get("pregunta_debate") or pregunta_debate).strip()
                    raw_comp = data.get("comparativa")
                    if isinstance(raw_comp, dict) and raw_comp.get("texto_izq") and raw_comp.get("texto_der"):
                        comparativa = {
                            "titulo_izq": str(raw_comp.get("titulo_izq", "EVIDENCIA")).strip()[:26],
                            "texto_izq": str(raw_comp.get("texto_izq", "")).strip()[:100],
                            "titulo_der": str(raw_comp.get("titulo_der", "INCÓGNITA")).strip()[:26],
                            "texto_der": str(raw_comp.get("texto_der", "")).strip()[:100],
                        }
                    raw_tags = data.get("hashtags", hashtags)
                    if isinstance(raw_tags, list) and raw_tags:
                        hashtags = [
                            t if str(t).startswith("#") else f"#{t}"
                            for t in raw_tags[:8]
                        ]
                all_scenes.extend(scenes)
                break
            except ValueError as exc:
                if attempt == 2:
                    raise RuntimeError(f"Guion inválido tras reintentos: {exc}") from exc

    platforms = _generate_platform_metadata(
        topic, title, all_scenes, config, debate_question=pregunta_debate
    )

    return {
        "topic": topic,
        "video_format": config.video_format,
        "visual_style": config.visual_style,
        "narrative_tone": config.narrative_tone,
        "voice_style": config.voice_style,
        "voice_profile_label": config.voice_profile_label,
        "tts_voice": config.tts_voice,
        "titulo": title,
        "descripcion": description,
        "hashtags": hashtags,
        "ubicacion_lugar": ubicacion_lugar,
        "ubicacion_etiqueta": ubicacion_etiqueta,
        "pregunta_gancho": pregunta_gancho,
        "epoca_o_dato": epoca_o_dato,
        "pregunta_debate": pregunta_debate,
        "comparativa": comparativa,
        "plataformas": platforms,
        "escenas": all_scenes,
    }
