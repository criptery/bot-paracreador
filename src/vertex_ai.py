"""Vertex AI & Google Cloud Text-to-Speech backend (consumes GCP Free Credit via Service Account JSON)."""

from __future__ import annotations

import base64
import json
import time
from pathlib import Path
from typing import Any

import requests

from .config import Config

_TOKEN_CACHE: dict[str, tuple[Any, str]] = {}

CLOUD_PLATFORM_SCOPES = ["https://www.googleapis.com/auth/cloud-platform"]


def _parse_service_account_info(raw_sa: str) -> dict[str, Any]:
    """Parse GCP_SA_JSON from raw JSON text, file path, or base64-encoded JSON."""
    cleaned = (raw_sa or "").strip()
    if not cleaned:
        raise RuntimeError("GCP_SA_JSON está vacío.")

    if cleaned.startswith("{"):
        return json.loads(cleaned)

    candidate_path = Path(cleaned)
    if len(cleaned) < 260 and candidate_path.exists():
        return json.loads(candidate_path.read_text(encoding="utf-8"))

    try:
        decoded = base64.b64decode(cleaned).decode("utf-8")
        if decoded.strip().startswith("{"):
            return json.loads(decoded)
    except Exception:
        pass

    raise RuntimeError("GCP_SA_JSON no es un JSON válido de Cuenta de Servicio de Google Cloud.")


def has_vertex_credentials(config: Config) -> bool:
    return bool((config.gcp_sa_json or "").strip())


def is_vertex_active(config: Config) -> bool:
    """Return True when GOOGLE_AI_BACKEND selects Vertex AI and GCP_SA_JSON is present."""
    mode = (config.google_ai_backend or "aistudio").strip().lower()
    if mode == "vertex":
        if has_vertex_credentials(config):
            return True
        if config.gemini_api_key:
            print("⚠️ GOOGLE_AI_BACKEND='vertex' pero falta GCP_SA_JSON; usando respaldo AI Studio (GEMINI_API_KEY).")
        return False
    if mode == "auto":
        return has_vertex_credentials(config)
    return False


def get_vertex_auth(config: Config) -> tuple[str, str]:
    """Return (oauth_access_token, project_id) from GCP_SA_JSON, refreshing token automatically."""
    from google.auth.transport.requests import Request
    from google.oauth2 import service_account

    raw_sa = (config.gcp_sa_json or "").strip()
    cache_key = str(hash(raw_sa))
    cached = _TOKEN_CACHE.get(cache_key)
    if cached is not None:
        creds, project_id = cached
        if not creds.valid or creds.expired:
            creds.refresh(Request())
        eff_project = (config.gcp_project_id or "").strip() or project_id
        if not eff_project:
            raise RuntimeError("No se encontró 'project_id' en GCP_SA_JSON ni en GCP_PROJECT_ID.")
        return str(creds.token), eff_project

    info = _parse_service_account_info(raw_sa)
    project_id = str(info.get("project_id") or "").strip()
    creds = service_account.Credentials.from_service_account_info(info, scopes=CLOUD_PLATFORM_SCOPES)
    creds.refresh(Request())
    _TOKEN_CACHE[cache_key] = (creds, project_id)

    eff_project = (config.gcp_project_id or "").strip() or project_id
    if not eff_project:
        raise RuntimeError("No se encontró 'project_id' en GCP_SA_JSON ni en GCP_PROJECT_ID.")
    return str(creds.token), eff_project


def vertex_model_url(project_id: str, location: str, model: str, action: str = "generateContent") -> str:
    loc = (location or "us-central1").strip().lower()
    if loc == "global":
        host = "https://aiplatform.googleapis.com"
    else:
        host = f"https://{loc}-aiplatform.googleapis.com"
    return f"{host}/v1/projects/{project_id}/locations/{loc}/publishers/google/models/{model}:{action}"


def vertex_generate_text(
    prompt: str,
    config: Config,
    temperature: float = 0.35,
    json_mode: bool = False,
    use_google_search: bool = False,
) -> tuple[str, list[str], str]:
    """Call Gemini on Vertex AI (with optional Google Search Grounding). Returns (text, sources, model_used)."""
    token, project_id = get_vertex_auth(config)
    headers = {"Authorization": f"Bearer {token}", "Content-Type": "application/json"}
    pref_loc = (config.gcp_location or "us-central1").strip()

    models: list[str] = []
    for candidate in (
        config.gemini_model,
        "gemini-2.5-flash",
        "gemini-2.5-flash-lite",
        "gemini-2.0-flash-001",
    ):
        clean = (candidate or "").strip()
        if clean and clean not in models:
            models.append(clean)

    locations = [pref_loc] + (["global"] if pref_loc != "global" else ["us-central1"])
    gen_cfg: dict[str, Any] = {"temperature": temperature}
    if json_mode and not use_google_search:
        gen_cfg["responseMimeType"] = "application/json"

    payload: dict[str, Any] = {
        "contents": [{"role": "user", "parts": [{"text": prompt}]}],
        "generationConfig": gen_cfg,
    }
    if use_google_search:
        payload["tools"] = [{"googleSearch": {}}]

    last_err = "Sin respuesta de Vertex AI"
    for model in models:
        for loc in locations:
            url = vertex_model_url(project_id, loc, model, "generateContent")
            try:
                resp = requests.post(url, headers=headers, json=payload, timeout=75)
                if resp.status_code in {400, 404}:
                    last_err = f"{model}@{loc}: HTTP {resp.status_code} {(resp.text or '')[:160]}"
                    continue
                if resp.status_code in {401, 403}:
                    raise RuntimeError(f"Permiso denegado en Vertex AI ({model}@{loc}): {(resp.text or '')[:200]}")
                resp.raise_for_status()
                data = resp.json()
                cands = data.get("candidates") or []
                if not cands:
                    continue
                parts = (cands[0].get("content") or {}).get("parts") or []
                text = "\n".join(str(p.get("text", "")).strip() for p in parts if p.get("text")).strip()
                if not text:
                    continue

                sources: list[str] = []
                chunks = (cands[0].get("groundingMetadata") or {}).get("groundingChunks") or []
                for ch in chunks:
                    web = ch.get("web") or {}
                    lbl = str(web.get("title") or web.get("uri") or "").strip()
                    if lbl and lbl not in sources:
                        sources.append(lbl[:70])
                return text, sources[:6], f"{model}@{loc}"
            except RuntimeError:
                raise
            except Exception as exc:
                last_err = f"{model}@{loc}: {exc}"
                continue

    raise RuntimeError(f"Vertex AI texto falló: {last_err}")


def vertex_generate_image(
    full_prompt: str,
    aspect_ratio: str,
    config: Config,
    reference_image_bytes: bytes | None = None,
) -> tuple[bytes | None, str]:
    """Generate an image on Vertex AI using Gemini Flash Image (when reference_image_bytes is given for Level-3 Visual Bible consistency) or Imagen 3 (:predict)."""
    token, project_id = get_vertex_auth(config)
    headers = {"Authorization": f"Bearer {token}", "Content-Type": "application/json"}
    pref_loc = (config.gcp_location or "us-central1").strip()

    # Level-3 Visual Bible: when a protagonist/style reference frame is provided, call multimodal Gemini Flash Image FIRST
    if reference_image_bytes:
        b64_ref = base64.b64encode(reference_image_bytes).decode("ascii")
        ref_prompt = (
            "VISUAL BIBLE REFERENCE ANCHOR: Preserve the EXACT same protagonist face, age, hair, clothing, "
            "historical era, color palette, and 35mm documentary lighting shown in this reference image, "
            f"while creating this new distinct camera angle and scene: {full_prompt}"
        )
        for model in ("gemini-2.5-flash-image", "gemini-3.1-flash-image-preview"):
            for loc in (pref_loc, "global"):
                url = vertex_model_url(project_id, loc, model, "generateContent")
                payload = {
                    "contents": [
                        {
                            "role": "user",
                            "parts": [
                                {"inlineData": {"mimeType": "image/jpeg", "data": b64_ref}},
                                {"text": ref_prompt},
                            ],
                        }
                    ],
                    "generationConfig": {
                        "responseModalities": ["IMAGE"],
                        "imageConfig": {"aspectRatio": aspect_ratio},
                    },
                }
                try:
                    resp = requests.post(url, headers=headers, json=payload, timeout=90)
                    if not resp.ok:
                        continue
                    for cand in resp.json().get("candidates") or []:
                        for part in (cand.get("content") or {}).get("parts") or []:
                            inline = part.get("inlineData") or part.get("inline_data")
                            if inline and inline.get("data"):
                                return base64.b64decode(inline["data"]), f"Vertex Gemini Ref ({model})"
                except Exception:
                    continue

    # 1) Primary on Vertex AI (text-only): Imagen 3 (:predict)
    imagen_models: list[str] = []
    if config.gemini_image_model and config.gemini_image_model.lower() != "auto" and "imagen" in config.gemini_image_model.lower():
        imagen_models.append(config.gemini_image_model.strip())
    for im_m in ("imagen-3.0-generate-002", "imagen-3.0-fast-generate-001", "imagen-3.0-generate-001"):
        if im_m not in imagen_models:
            imagen_models.append(im_m)

    imagen_payload = {
        "instances": [{"prompt": full_prompt}],
        "parameters": {
            "sampleCount": 1,
            "aspectRatio": aspect_ratio,
            "personGeneration": "allow_adult",
        },
    }
    for model in imagen_models:
        url = vertex_model_url(project_id, pref_loc, model, "predict")
        try:
            resp = requests.post(url, headers=headers, json=imagen_payload, timeout=90)
            if resp.status_code in {400, 404}:
                continue
            if resp.status_code in {401, 403, 429}:
                err_snip = (resp.text or "").replace("\n", " ")[:180]
                print(f"   ℹ️ Vertex Imagen ({model}) HTTP {resp.status_code}: {err_snip}")
                if resp.status_code in {401, 403}:
                    break
                continue
            if not resp.ok:
                continue
            preds = resp.json().get("predictions") or []
            for pred in preds:
                b64 = pred.get("bytesBase64Encoded")
                if b64:
                    return base64.b64decode(b64), f"Vertex Imagen 3 ({model})"
        except Exception:
            continue

    # 2) Secondary on Vertex AI: Gemini Flash Image (:generateContent)
    gem_img_models = ["gemini-2.5-flash-image", "gemini-3.1-flash-image-preview"]
    for model in gem_img_models:
        for loc in (pref_loc, "global"):
            url = vertex_model_url(project_id, loc, model, "generateContent")
            payload = {
                "contents": [{"role": "user", "parts": [{"text": full_prompt}]}],
                "generationConfig": {
                    "responseModalities": ["IMAGE"],
                    "imageConfig": {"aspectRatio": aspect_ratio},
                },
            }
            try:
                resp = requests.post(url, headers=headers, json=payload, timeout=90)
                if not resp.ok:
                    continue
                for cand in resp.json().get("candidates") or []:
                    for part in (cand.get("content") or {}).get("parts") or []:
                        inline = part.get("inlineData") or part.get("inline_data")
                        if inline and inline.get("data"):
                            return base64.b64decode(inline["data"]), f"Vertex Gemini Image ({model})"
            except Exception:
                continue

    return None, ""


def vertex_synthesize_tts(
    text: str,
    style_cue: str,
    config: Config,
) -> tuple[bytes, str]:
    """Synthesize Alnilam voice on Google Cloud (1: Vertex Gemini TTS -> 2: Cloud TTS Chirp3-HD-Alnilam)."""
    token, project_id = get_vertex_auth(config)
    headers = {"Authorization": f"Bearer {token}", "Content-Type": "application/json"}
    pref_loc = (config.gcp_location or "us-central1").strip()
    voice_name = (config.gemini_tts_voice or "Alnilam").strip() or "Alnilam"

    # 1) Try Vertex Gemini TTS first (preserves full acting prompt mistico vs tecnico)
    vertex_tts_models = ["gemini-2.5-flash-tts", "gemini-2.5-flash-preview-tts"]
    tts_payload = {
        "contents": [{"role": "user", "parts": [{"text": f"{style_cue}{text}"}]}],
        "generationConfig": {
            "responseModalities": ["AUDIO"],
            "speechConfig": {
                "voiceConfig": {
                    "prebuiltVoiceConfig": {"voiceName": voice_name}
                }
            },
        },
    }
    errors: list[str] = []
    for model in vertex_tts_models:
        for loc in (pref_loc, "global"):
            url = vertex_model_url(project_id, loc, model, "generateContent")
            try:
                resp = requests.post(url, headers=headers, json=tts_payload, timeout=150)
                if not resp.ok:
                    errors.append(f"{model}@{loc}: HTTP {resp.status_code}")
                    continue
                cands = resp.json().get("candidates") or []
                parts = (cands[0].get("content") or {}).get("parts") or [] if cands else []
                inline = next((p.get("inlineData") or p.get("inline_data") for p in parts if (p.get("inlineData") or p.get("inline_data"))), None)
                if inline and inline.get("data"):
                    return base64.b64decode(inline["data"]), f"Vertex Gemini TTS ({voice_name})"
            except Exception as exc:
                errors.append(f"{model}@{loc}: {exc}")

    # 2) Enterprise Google Cloud Text-to-Speech API with Chirp 3 HD Alnilam (100% GCP Free Credit!)
    ctts_url = "https://texttospeech.googleapis.com/v1/text:synthesize"
    ctts_headers = {
        "Authorization": f"Bearer {token}",
        "x-goog-user-project": project_id,
        "Content-Type": "application/json",
    }
    # Keep mistico snappy and engaging (never slow/sleepy) while preserving Alnilam's deep timber
    is_mistico = (config.narrative_tone or "").lower() in {"mistico", "epico_inmersivo", "intimo_emotivo"}
    chirp_voices = [
        ("es-US", f"es-US-Chirp3-HD-{voice_name}"),
        ("es-ES", f"es-ES-Chirp3-HD-{voice_name}"),
        ("es-US", "es-US-Chirp3-HD-Alnilam"),
    ]
    for lang_code, full_voice in chirp_voices:
        ctts_payload: dict[str, Any] = {
            "input": {"text": text},
            "voice": {"languageCode": lang_code, "name": full_voice},
            "audioConfig": {
                "audioEncoding": "LINEAR16",
                "sampleRateHertz": 24000,
                "speakingRate": 1.04 if is_mistico else 1.05,
            },
        }
        try:
            resp = requests.post(ctts_url, headers=ctts_headers, json=ctts_payload, timeout=120)
            if resp.status_code == 400 and "speakingRate" in (resp.text or ""):
                # Some Chirp3-HD endpoints ignore custom speakingRate; retry clean
                ctts_payload["audioConfig"] = {"audioEncoding": "LINEAR16", "sampleRateHertz": 24000}
                resp = requests.post(ctts_url, headers=ctts_headers, json=ctts_payload, timeout=120)
            if not resp.ok:
                errors.append(f"CloudTTS({full_voice}): HTTP {resp.status_code} {(resp.text or '')[:140]}")
                continue
            audio_b64 = resp.json().get("audioContent")
            if audio_b64:
                return base64.b64decode(audio_b64), f"Vertex Cloud TTS ({full_voice})"
        except Exception as exc:
            errors.append(f"CloudTTS({full_voice}): {exc}")

    raise RuntimeError(" | ".join(errors[-3:]) or "Vertex TTS / Cloud TTS no disponible")


def vertex_generate_video(
    prompt: str,
    config: Config,
    *,
    aspect_ratio: str = "9:16",
    duration_seconds: int = 4,
    negative_prompt: str = "",
) -> tuple[bytes, str]:
    """Generate an MP4 clip via Vertex AI Veo (predictLongRunning + fetchPredictOperation) using GCP Free Credit."""
    token, project_id = get_vertex_auth(config)
    pref_loc = (config.gcp_location or "us-central1").strip()
    loc = pref_loc if pref_loc and pref_loc != "global" else "us-central1"
    headers = {"Authorization": f"Bearer {token}", "Content-Type": "application/json"}

    veo_dur = duration_seconds if duration_seconds in {4, 6, 8} else 4
    explicit = (config.veo_api_model or "").strip()
    if explicit and explicit.lower() != "auto":
        models = [explicit]
    else:
        models = [
            "veo-3.1-fast-generate-001",
            "veo-3.0-fast-generate-001",
            "veo-3.0-generate-001",
        ]

    errors: list[str] = []
    for model in models:
        init_url = vertex_model_url(project_id, loc, model, "predictLongRunning")
        fetch_url = vertex_model_url(project_id, loc, model, "fetchPredictOperation")
        param_variants = [
            {
                "aspectRatio": aspect_ratio,
                "durationSeconds": veo_dur,
                "resolution": "720p",
                "sampleCount": 1,
                "negativePrompt": negative_prompt,
                "generateAudio": False,
            },
            {
                "aspectRatio": aspect_ratio,
                "durationSeconds": veo_dur,
                "sampleCount": 1,
            },
        ]
        op_name = ""
        for p_idx, params in enumerate(param_variants):
            try:
                resp = requests.post(
                    init_url,
                    headers=headers,
                    json={"instances": [{"prompt": prompt}], "parameters": params},
                    timeout=45,
                )
                if resp.status_code == 400 and p_idx == 0:
                    continue
                if resp.status_code in {404, 403}:
                    errors.append(f"{model}@{loc}: HTTP {resp.status_code}")
                    break
                if not resp.ok:
                    errors.append(f"{model}@{loc}: HTTP {resp.status_code} {(resp.text or '')[:140]}")
                    break
                op_name = str(resp.json().get("name") or "").strip()
                break
            except Exception as exc:
                errors.append(f"{model}@{loc}: {exc}")
                break

        if not op_name:
            continue

        print(f"   🎬 Vertex Veo ({model}@{loc}) generando clip de {veo_dur}s...")
        deadline = time.monotonic() + 260
        poll_data: dict[str, Any] = {}
        while time.monotonic() < deadline:
            time.sleep(10)
            try:
                p_resp = requests.post(
                    fetch_url,
                    headers=headers,
                    json={"operationName": op_name},
                    timeout=35,
                )
                if not p_resp.ok:
                    continue
                poll_data = p_resp.json()
                if poll_data.get("done"):
                    break
            except Exception:
                continue

        if not poll_data.get("done") or poll_data.get("error"):
            err_msg = str(poll_data.get("error") or "timeout")[:160]
            errors.append(f"{model}@{loc}: {err_msg}")
            continue

        res_obj = poll_data.get("response") or {}
        samples = (
            res_obj.get("videos")
            or res_obj.get("generatedVideos")
            or (res_obj.get("generateVideoResponse") or {}).get("generatedSamples")
            or []
        )
        if not samples:
            errors.append(f"{model}@{loc}: sin videos en respuesta")
            continue

        first = samples[0]
        vid_obj = first.get("video") if isinstance(first, dict) and isinstance(first.get("video"), dict) else first
        b64 = str((vid_obj or {}).get("bytesBase64Encoded") or "").strip()
        if b64:
            return base64.b64decode(b64), f"Vertex Veo ({model})"
        errors.append(f"{model}@{loc}: respuesta sin bytesBase64Encoded")

    raise RuntimeError(" | ".join(errors[-3:]) or "Vertex Veo no disponible")


def vertex_inspect_image(
    img_jpeg_bytes: bytes,
    narration: str,
    prompt_en: str,
    config: Config,
) -> tuple[bool, str]:
    """Fast Vision QA on Vertex AI (Gemini Flash Lite). Returns (ok, reason). Fails open on network errors."""
    if not img_jpeg_bytes:
        return True, ""
    token, project_id = get_vertex_auth(config)
    headers = {"Authorization": f"Bearer {token}", "Content-Type": "application/json"}
    pref_loc = (config.gcp_location or "us-central1").strip()
    b64_img = base64.b64encode(img_jpeg_bytes).decode("ascii")
    qa_prompt = (
        "You are a strict documentary visual quality inspector. Inspect this frame against the narration.\n"
        f"NARRATION: {(narration or '')[:260]}\n"
        f"INTENDED SHOT: {(prompt_en or '')[:220]}\n\n"
        "Mark ok=false ONLY if there is a CLEAR defect:\n"
        "1. Split-screen, multi-panel grid, collage, or picture-in-picture border.\n"
        "2. Prominent garbled/misspelled AI gibberish text, letters, or watermarks.\n"
        "3. Obvious literal pun or completely off-topic subject (e.g., a pocket watch when narrating 'Time magazine', "
        "or modern politicians/offices for a historical/forest/paranormal scene).\n"
        "Otherwise mark ok=true.\n"
        'Return ONLY valid JSON: {"ok": true, "reason": "short reason in English if false, empty if true"}'
    )
    payload: dict[str, Any] = {
        "contents": [
            {
                "role": "user",
                "parts": [
                    {"inlineData": {"mimeType": "image/jpeg", "data": b64_img}},
                    {"text": qa_prompt},
                ],
            }
        ],
        "generationConfig": {"temperature": 0.0, "responseMimeType": "application/json"},
    }
    for model in ("gemini-2.5-flash-lite", "gemini-2.5-flash"):
        for loc in (pref_loc, "global"):
            url = vertex_model_url(project_id, loc, model, "generateContent")
            try:
                resp = requests.post(url, headers=headers, json=payload, timeout=22)
                if not resp.ok:
                    continue
                cands = resp.json().get("candidates") or []
                if not cands:
                    continue
                parts = (cands[0].get("content") or {}).get("parts") or []
                raw = "".join(str(p.get("text", "")) for p in parts).strip()
                if not raw:
                    continue
                raw = raw.removeprefix("```json").removeprefix("```").removesuffix("```").strip()
                parsed = json.loads(raw)
                if isinstance(parsed, dict) and "ok" in parsed:
                    return bool(parsed.get("ok")), str(parsed.get("reason") or "").strip()[:140]
            except Exception:
                continue
    return True, ""
