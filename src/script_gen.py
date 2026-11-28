"""Script and metadata generation using free-tier LLMs (Groq + Gemini fallback)."""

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


def _call_gemini(prompt: str, api_key: str) -> str:
    url = (
        "https://generativelanguage.googleapis.com/v1beta/models/"
        f"gemini-2.5-flash:generateContent?key={api_key}"
    )
    payload = {
        "contents": [{"parts": [{"text": prompt}]}],
        "generationConfig": {"temperature": 0.35, "responseMimeType": "application/json"},
    }
    resp = requests.post(url, json=payload, timeout=45)
    resp.raise_for_status()
    data = resp.json()
    return data["candidates"][0]["content"]["parts"][0]["text"]


def _generate_json_with_retries(prompt: str, config: Config) -> dict[str, Any]:
    """Call Groq (primary, multi-model fallback) or Gemini and return parsed JSON."""
    providers: list[tuple[str, str]] = []
    if config.groq_api_key:
        for groq_model in detect_groq_models(Groq(api_key=config.groq_api_key))[:3]:
            providers.append(("groq", groq_model))
    if config.gemini_api_key:
        providers.append(("gemini", "gemini-2.5-flash"))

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
                    else _call_gemini(current_prompt, config.gemini_api_key)
                )
                parsed = json.loads(strip_json_fences(raw))
                if isinstance(parsed, dict):
                    return parsed
            except Exception as exc:
                last_error = f"{provider} ({model}) intento {attempt + 1}: {exc}"
                time.sleep(2)
    raise RuntimeError(f"Error generando lote de guion: {last_error}")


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


def create_script(topic: str, config: Config) -> dict[str, Any]:
    """Generate a cohesive Shorts script (<= 172s) with literal platformer pixel-art prompts."""
    total_scenes = max(4, config.num_scenes)
    batch_size = 5
    all_scenes: list[dict[str, str]] = []
    title = f"Caso: {topic}"
    description = f"Documental corto sobre {topic}. #Shorts"
    hashtags = ["#Shorts", "#Misterio", "#Terror", "#PixelArt"]

    for start in range(0, total_scenes, batch_size):
        count = min(batch_size, total_scenes - start)
        include_meta = start == 0
        is_final_batch = (start + count) >= total_scenes
        previous_summary = ""
        if all_scenes:
            history = "\n".join(
                f"  - Escena {i + 1}: {s['narracion']}"
                for i, s in enumerate(all_scenes)
            )
            previous_summary = (
                "Escenas ya narradas (continúa exactamente donde terminó la última escena; "
                "NO repitas el inicio ni cierres la historia hasta el final):\n"
                f"{history}"
            )
        ending_rule = (
            "- ESTRUCTURA DE ESTE LOTE FINAL (Desarrollo avanzado y Cierre):\n"
            "  * Primeras escenas del lote: evidencias, registros, archivos, testimonios documentados o análisis de investigadores.\n"
            "  * Últimas escenas del lote: hipótesis racionales vs. inexplicables, qué misterios siguen sin resolverse hoy o cuál fue la conclusión oficial/documentada si existe."
            if is_final_batch
            else "- ESTRUCTURA DE ESTE PRIMER LOTE (Gancho inicial e Investigación):\n"
            "  * Escena 1 (OBLIGATORIA - Título/Gancho + Preámbulo): Debe mencionar explícitamente el nombre del caso/tema como apertura breve (ejemplo: 'El misterio de...' o 'Hoy investigamos...') seguido de un gancho intrigante de 1 frase que atrape al público y sitúe el lugar o época.\n"
            "  * Escena 2 (Origen documentado): LUGAR geográfico exacto, FECHA o siglo/época y primer registro o detonante real.\n"
            "  * Escenas 3-4 (Contexto histórico): trasfondo social, cultural o histórico real de esa época y lugar.\n"
            "  * Escena 5 (Inicio del desarrollo e investigación): primeros reportes o testimonios clave, dejando abierto el expediente para continuar."
        )
        meta_fields = (
            '"titulo": "Título tipo documental corto (máx 65 caracteres)",\n'
            '  "descripcion": "Descripción informativa para YouTube Shorts/TikTok/Facebook (2 líneas)",\n'
            '  "hashtags": ["#Shorts", "#Investigacion", "#Historia", "#Misterio"],\n'
            if include_meta
            else ""
        )
        prompt = f"""
Eres un periodista documentalista e investigador histórico para videos verticales (YouTube Shorts, TikTok, Facebook) ilustrados con estética retro pixel art 16-bit.
Tema a investigar: "{topic}".
{previous_summary}

Devuelve ÚNICAMENTE un objeto JSON válido (sin Markdown ni comentarios).
Genera exactamente {count} escenas secuenciales (escenas {start + 1} a {start + count} de {total_scenes}) con tono de **investigación documental periodística** (NO inventes cuentos de ficción con viajeros o diarios mágicos).

Reglas estrictas:
- Estilo narrativo: documental de investigación serio, objetivo e intrigante. Menciona lugares, fechas o épocas reales, crónicas, archivos, estudios o hipótesis concretas.
- RIGOR HISTÓRICO (NO INVENTAR DATOS): Usa únicamente fechas, lugares, personajes o instituciones reales que conozcas con certeza (por ejemplo, para La Llorona: crónicas novohispanas, Cihuacóatl o Fray Bernardino de Sahagún). Si no estás seguro de una fecha o nombre específico de investigador/archivo, NO inventes nombres propios ni años falsos; usa formulaciones precisas como "crónicas del siglo XVI" o "testimonios recopilados en la región".
- Duración objetivo total del video completo: 2m20s a 2m50s (apto para YouTube Shorts < 3 min).
- SEGURIDAD PARA REDES SOCIALES (PG-13): Todo el guion y las descripciones visuales deben ser aptos para YouTube, TikTok y Facebook. PROHIBIDO incluir sangre, cadáveres, violencia gráfica, heridas, desnudos, contenido sexual, suicidio, demonios explícitos o palabras sensibles (blood, gore, corpse, naked, kill, murder, wound). Enfócate en datos históricos, investigación, archivos, arquitectura y misterio.
{ending_rule}
- Cada "narracion" debe tener entre {config.words_per_scene_min} y {config.words_per_scene_max} palabras en español, tono claro, documental y envolvente.
- Cada "prompt_imagen" debe estar en INGLÉS (22 a 32 palabras) y describir con GRAN DETALLE VISUAL lo que ocurre en esa "narracion" con enfoque en arquitectura, iluminación dramática y objetos clave (estilo ilustración ambiental 16-bit detallada, sin muñecos caricaturescos ni texto/HUD):
  * Usa sustantivos visuales concretos y sin ambigüedad (ejemplo: si dice "caían cuadros", escribe "framed oil paintings tilting and falling off a vintage wallpapered living room wall", NUNCA uses "frames" solo ni "squares/blocks").
  * Describe la habitación/entorno, muebles u objetos clave, iluminación (rayos de luz, velas, lámparas, amanecer) y composición cinematográfica.
- Incluye también "search_query": de 3 a 5 palabras clave en inglés concretas para buscar una foto real libre de derechos que represente esa escena (ejemplo: "vintage dining room chandelier", "old wooden attic window sunlight").
- No uses comillas dobles sin escapar dentro de los valores.

Formato JSON exacto:
{{
  {meta_fields}"escenas": [
    {{
      "narracion": "Texto narrado para esta escena.",
      "prompt_imagen": "16-bit atmospheric pixel art interior, detailed room, dramatic lighting and key objects matching the narration",
      "search_query": "vintage haunted hallway lamp"
    }}
  ]
}}
""".strip()

        for attempt in range(3):
            data = _generate_json_with_retries(prompt, config)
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
                    if "#Shorts" not in hashtags and "#shorts" not in [h.lower() for h in hashtags]:
                        hashtags.insert(0, "#Shorts")
                all_scenes.extend(scenes)
                break
            except ValueError as exc:
                if attempt == 2:
                    raise RuntimeError(f"Guion inválido tras reintentos: {exc}") from exc

    return {
        "topic": topic,
        "titulo": title,
        "descripcion": description,
        "hashtags": hashtags,
        "escenas": all_scenes,
    }
