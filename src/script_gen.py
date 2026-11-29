"""Script, chapter outline, and per-platform social metadata generation."""

from __future__ import annotations

import json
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
    for scene in scenes:
        if not isinstance(scene, dict):
            raise ValueError("Cada escena debe ser un objeto JSON.")
        narracion = str(scene.get("narracion", "")).strip()
        prompt_imagen = str(scene.get("prompt_imagen", "")).strip()
        search_query = str(scene.get("search_query", "")).strip()
        if not narracion or not prompt_imagen:
            raise ValueError("Cada escena requiere 'narracion' y 'prompt_imagen'.")
        item = {"narracion": narracion, "prompt_imagen": prompt_imagen}
        if search_query:
            item["search_query"] = search_query
        normalized.append(item)
    return normalized


def _style_visual_guidance(visual_style: str) -> str:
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
    """Generate a chapter outline so long-form videos stay structured without repeating."""
    prompt = f"""
Eres director editorial de un canal documental llamado "document_ai".
Diseña una escaleta de investigación profunda para un video largo de {total_scenes} escenas sobre: "{topic}".
Devuelve ÚNICAMENTE un objeto JSON válido:
{{
  "capitulos": [
    "Capítulo 1 (Escenas 1-4): Gancho inicial, título y origen exacto (lugar y fecha)",
    "Capítulo 2 (Escenas 5-9): Contexto histórico y antecedentes verificables",
    "Capítulo 3 (Escenas 10-15): Primeras investigaciones, crónicas y testimonios",
    "Capítulo 4 (Escenas 16-20): Análisis de evidencias, hipótesis científicas vs misterio",
    "Capítulo 5 (Escenas 21-{total_scenes}): Misterios sin resolver o conclusión documentada, agradecimiento y CTA"
  ]
}}
Ajusta los títulos de cada capítulo específicamente al tema "{topic}" sin inventar datos falsos.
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
    topic: str, title: str, scenes: list[dict[str, str]], config: Config
) -> dict[str, Any]:
    """Generate tailored titles, descriptions, and hashtags for YouTube, TikTok, and Facebook."""
    summary = " ".join(s["narracion"] for s in scenes[:3])[:500]
    shorts_note = (
        "El video dura menos de 3 minutos (YouTube Shorts)."
        if not config.is_long
        else "El video es un documental largo horizontal 16:9."
    )
    prompt = f"""
Genera metadatos optimizados por red social para el canal "document_ai" sobre el tema: "{topic}".
Título base: "{title}". {shorts_note}
Resumen inicial: "{summary}"

Devuelve ÚNICAMENTE un objeto JSON válido:
{{
  "youtube": {{
    "titulo": "Título SEO atractivo (máx 85 caracteres)",
    "descripcion": "Descripción informativa SEO de 3-4 líneas mencionando origen, investigación e invitando a suscribirse.",
    "hashtags": ["#document_ai", "#Investigacion", "#Historia", "#Misterio"]
  }},
  "tiktok": {{
    "titulo": "Gancho corto + pregunta para generar comentarios (máx 120 caracteres)",
    "descripcion": "Texto breve directo para TikTok",
    "hashtags": ["#document_ai", "#misterio", "#datoscuriosos", "#historia", "#paranormal"]
  }},
  "facebook": {{
    "titulo": "Título atractivo para Facebook Watch (máx 90 caracteres)",
    "descripcion": "Texto conversacional de 2-3 líneas invitando a comentar y compartir.",
    "hashtags": ["#document_ai", "#Documental", "#Misterios", "#HistoriaReal"]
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
                    for t in (block.get("hashtags") or ["#document_ai"])[:7]
                ]
                if net == "youtube" and not config.is_long and "#shorts" not in [t.lower() for t in tags]:
                    tags.insert(0, "#Shorts")
                result[net] = {
                    "titulo": str(block.get("titulo") or title).strip()[:95],
                    "descripcion": str(block.get("descripcion") or title).strip(),
                    "hashtags": tags,
                }
        if len(result) == 3:
            return result
    except Exception as exc:
        print(f"⚠️ Error generando metadatos por plataforma ({exc}); usando respaldo.")

    base_tags = ["#Shorts", "#document_ai", "#Investigacion", "#Misterio"] if not config.is_long else ["#document_ai", "#Documental", "#Investigacion", "#Misterio"]
    return {
        "youtube": {"titulo": title, "descripcion": f"Investigación documental sobre {topic}.", "hashtags": base_tags},
        "tiktok": {"titulo": f"{title} ¿Tú qué opinas?", "descripcion": f"Caso investigado: {topic}", "hashtags": ["#document_ai", "#misterio", "#historia", "#investigacion"]},
        "facebook": {"titulo": title, "descripcion": f"Conoce los detalles documentados sobre {topic}. Comparte tu opinión.", "hashtags": ["#document_ai", "#Documental", "#Historia"]},
    }


def create_script(topic: str, config: Config) -> dict[str, Any]:
    """Generate a documentary script (short or long) with tailored visuals and social metadata."""
    total_scenes = max(4, config.num_scenes)
    batch_size = 5
    all_scenes: list[dict[str, str]] = []
    title = f"Caso: {topic}"
    description = f"Documental de investigación sobre {topic}."
    hashtags = ["#Shorts", "#document_ai", "#Investigacion"] if not config.is_long else ["#document_ai", "#Documental", "#Investigacion"]

    outline = _generate_long_outline(topic, total_scenes, config) if config.is_long else []
    outline_text = (
        "Escaleta oficial del documental (respétala estrictamente):\n" + "\n".join(f"- {c}" for c in outline)
        if outline
        else ""
    )
    visual_guidance = _style_visual_guidance(config.visual_style)
    prefer_gemini = bool(config.gemini_api_key and config.is_long)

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

        if include_meta:
            batch_structure = (
                "- ESTRUCTURA DE ESTE PRIMER LOTE (Gancho inicial e Investigación):\n"
                "  * Escena 1 (OBLIGATORIA - Título/Gancho + Preámbulo): Menciona explícitamente el nombre del caso/tema (ej. 'El misterio de...' o 'Hoy en document_ai investigamos...') seguido de un gancho de 1 frase situando lugar o época.\n"
                "  * Escena 2 (Origen documentado): LUGAR geográfico exacto, FECHA o siglo/época y primer registro real.\n"
                "  * Escenas 3-4 (Contexto histórico): trasfondo social, cultural o histórico verificable.\n"
                "  * Escena 5 (Inicio del desarrollo): primeros reportes o evidencias clave, dejando el expediente abierto."
            )
        elif is_final_batch:
            batch_structure = (
                "- ESTRUCTURA DE ESTE LOTE FINAL (Cierre y Llamado a la acción):\n"
                "  * Primeras escenas del lote: hipótesis racionales frente a misterios aún sin resolver o conclusión oficial si existe.\n"
                "  * ÚLTIMA escena (OBLIGATORIA - Agradecimiento y CTA): Agradece brevemente por ver esta investigación e invita al público a suscribirse, dar like, comentar su teoría y compartir el video si les gustó."
            )
        else:
            batch_structure = (
                "- ESTRUCTURA DE ESTE LOTE INTERMEDIO (Desarrollo de la investigación):\n"
                "  * Profundiza en evidencias físicas, crónicas históricas, testimonios documentados o reportes oficiales sin cerrar aún el caso."
            )

        meta_fields = (
            '"titulo": "Título tipo documental (máx 65 caracteres)",\n'
            '  "descripcion": "Descripción informativa breve (2 líneas)",\n'
            '  "hashtags": ["#document_ai", "#Investigacion", "#Historia", "#Misterio"],\n'
            if include_meta
            else ""
        )

        duration_target = "8 a 12 minutos" if config.is_long else "2m20s a 2m50s (Shorts < 3 min)"
        prompt = f"""
Eres un periodista documentalista e investigador histórico del canal "document_ai".
Tema a investigar: "{topic}".
{outline_text}
{previous_summary}

Devuelve ÚNICAMENTE un objeto JSON válido (sin Markdown ni comentarios).
Genera exactamente {count} escenas secuenciales (escenas {start + 1} a {start + count} de {total_scenes}).

Reglas estrictas:
- Estilo narrativo: documental de investigación serio, objetivo e intrigante. NO inventes cuentos de ficción ni nombres falsos; si no conoces un dato exacto, usa formulaciones precisas como "crónicas de la época".
- Duración objetivo total del video: {duration_target}.
- SEGURIDAD PG-13: Prohibido sangre, cadáveres, heridas, desnudos o violencia gráfica.
{batch_structure}
- Cada "narracion" debe tener entre {config.words_per_scene_min} y {config.words_per_scene_max} palabras en español.
- {visual_guidance}
- Cada "prompt_imagen" debe estar en INGLÉS (22 a 32 palabras) describiendo con exactitud visual la escena de esa narración (sustantivos concretos, sin texto ni HUD).
- Incluye "search_query": de 2 a 4 palabras clave en inglés MUY específicas del tema/objeto/lugar exacto de esa escena (ejemplo para Krampus: "Krampus traditional illustration", "Krampus Alpine folklore costume").
- No uses comillas dobles sin escapar dentro de los valores.

Formato JSON exacto:
{{
  {meta_fields}"escenas": [
    {{
      "narracion": "Texto narrado para esta escena.",
      "prompt_imagen": "Detailed concrete English visual description matching the narration",
      "search_query": "exact English topic keywords"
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

    platforms = _generate_platform_metadata(topic, title, all_scenes, config)

    return {
        "topic": topic,
        "video_format": config.video_format,
        "visual_style": config.visual_style,
        "titulo": title,
        "descripcion": description,
        "hashtags": hashtags,
        "plataformas": platforms,
        "escenas": all_scenes,
    }
