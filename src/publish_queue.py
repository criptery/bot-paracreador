"""Automated staggered publishing queue for V2: Video -> Story (+4h) -> Post (+21h), 12h gap between videos."""

from __future__ import annotations

import argparse
import datetime
import html
import io
import json
import os
import tempfile
import zipfile
from pathlib import Path
from typing import Any

import requests

from .config import Config, load_config
from .pipeline_publish import run_publish
from .telegram_client import send_message
from .video_catalog import load_video_catalog

QUEUE_FILENAME = "publish_queue.json"
DEFAULT_STORY_DELAY_H = 4.0
DEFAULT_POST_DELAY_H = 21.0
DEFAULT_VIDEO_GAP_H = 12.0
DEFAULT_TZ_OFFSET_H = -6  # America/Mexico_City (UTC-6)


def queue_path(state_dir: Path) -> Path:
    return state_dir / QUEUE_FILENAME


def _utcnow() -> datetime.datetime:
    return datetime.datetime.now(datetime.timezone.utc).replace(microsecond=0)


def _parse_iso(raw: str) -> datetime.datetime:
    text = (raw or "").strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    dt = datetime.datetime.fromisoformat(text)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=datetime.timezone.utc)
    return dt.astimezone(datetime.timezone.utc)


def _fmt_iso(dt: datetime.datetime) -> str:
    return dt.astimezone(datetime.timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def format_local_dt(iso_utc: str, tz_offset_hours: int = DEFAULT_TZ_OFFSET_H) -> str:
    """Format a UTC ISO string into human-friendly local time (e.g. '14/Dic 15:15')."""
    try:
        dt = _parse_iso(iso_utc) + datetime.timedelta(hours=tz_offset_hours)
        months = ("Ene", "Feb", "Mar", "Abr", "May", "Jun", "Jul", "Ago", "Sep", "Oct", "Nov", "Dic")
        return f"{dt.day:02d}/{months[dt.month - 1]} {dt.hour:02d}:{dt.minute:02d}"
    except Exception:
        return iso_utc


def load_queue(state_dir: Path) -> list[dict[str, Any]]:
    path = queue_path(state_dir)
    if not path.exists():
        return []
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(raw, dict) and isinstance(raw.get("items"), list):
            return [x for x in raw["items"] if isinstance(x, dict)]
        if isinstance(raw, list):
            return [x for x in raw if isinstance(x, dict)]
    except Exception:
        pass
    return []


def save_queue(state_dir: Path, items: list[dict[str, Any]], max_items: int = 300) -> Path:
    path = queue_path(state_dir)
    path.parent.mkdir(parents=True, exist_ok=True)
    # Keep all pending items + most recent completed/failed items
    pending = [it for it in items if it.get("status") == "pending"]
    done = [it for it in items if it.get("status") != "pending"][-max_items:]
    payload = {
        "updated_at": _fmt_iso(_utcnow()),
        "items": pending + done,
    }
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    return path


def _lookup_catalog_title(state_dir: Path, run_id: str) -> str:
    for rec in load_video_catalog(state_dir):
        if str(rec.get("run_id") or "") == str(run_id):
            return str(rec.get("titulo") or rec.get("topic") or "").strip()
    return ""


def enqueue_video_sequence(
    state_dir: Path,
    run_id: str,
    title: str = "",
    *,
    story_delay_hours: float = DEFAULT_STORY_DELAY_H,
    post_delay_hours: float = DEFAULT_POST_DELAY_H,
    video_gap_hours: float = DEFAULT_VIDEO_GAP_H,
    now: datetime.datetime | None = None,
) -> tuple[list[dict[str, Any]], bool]:
    """Schedule Option A (Video -> Story +4h -> Post +21h) spaced >=12h from other queued videos.

    Returns (created_or_existing_items, already_scheduled).
    """
    rid = str(run_id).strip()
    if not rid:
        raise ValueError("run_id vacío.")

    items = load_queue(state_dir)
    existing = [it for it in items if str(it.get("run_id")) == rid and it.get("status") == "pending"]
    if existing:
        existing.sort(key=lambda x: str(x.get("due_at") or ""))
        return existing, True

    cur_now = (now or _utcnow()).astimezone(datetime.timezone.utc).replace(microsecond=0)
    resolved_title = (title or "").strip() or _lookup_catalog_title(state_dir, rid) or f"Video {rid}"

    # Find latest pending (or recently executed) video slot so consecutive approvals space out by video_gap_hours
    video_due = cur_now
    video_times: list[datetime.datetime] = []
    for it in items:
        if it.get("step") == "video" and it.get("status") in {"pending", "done"}:
            ref_iso = str(it.get("due_at") or it.get("executed_at") or "").strip()
            if ref_iso:
                try:
                    dt = _parse_iso(ref_iso)
                    if dt >= cur_now - datetime.timedelta(hours=video_gap_hours):
                        video_times.append(dt)
                except Exception:
                    continue
    if video_times:
        latest_vid = max(video_times)
        next_slot = latest_vid + datetime.timedelta(hours=video_gap_hours)
        if next_slot > cur_now:
            video_due = next_slot

    story_due = video_due + datetime.timedelta(hours=story_delay_hours)
    post_due = video_due + datetime.timedelta(hours=post_delay_hours)

    new_items = [
        {
            "id": f"{rid}:video",
            "run_id": rid,
            "title": resolved_title,
            "step": "video",
            "platforms": "all",
            "due_at": _fmt_iso(video_due),
            "status": "pending",
            "attempts": 0,
            "created_at": _fmt_iso(cur_now),
        },
        {
            "id": f"{rid}:stories",
            "run_id": rid,
            "title": resolved_title,
            "step": "stories",
            "platforms": "stories",
            "due_at": _fmt_iso(story_due),
            "status": "pending",
            "attempts": 0,
            "created_at": _fmt_iso(cur_now),
        },
        {
            "id": f"{rid}:posts",
            "run_id": rid,
            "title": resolved_title,
            "step": "posts",
            "platforms": "posts",
            "due_at": _fmt_iso(post_due),
            "status": "pending",
            "attempts": 0,
            "created_at": _fmt_iso(cur_now),
        },
    ]
    items.extend(new_items)
    save_queue(state_dir, items)
    return new_items, False


def cancel_video_sequence(state_dir: Path, run_id: str) -> int:
    rid = str(run_id).strip()
    items = load_queue(state_dir)
    removed = 0
    kept: list[dict[str, Any]] = []
    for it in items:
        if str(it.get("run_id")) == rid and it.get("status") == "pending":
            removed += 1
            continue
        kept.append(it)
    if removed:
        save_queue(state_dir, kept)
    return removed


def list_due_items(
    state_dir: Path,
    now: datetime.datetime | None = None,
    grace_minutes: int = 15,
) -> list[dict[str, Any]]:
    cur_now = (now or _utcnow()).astimezone(datetime.timezone.utc)
    cutoff = cur_now + datetime.timedelta(minutes=max(0, grace_minutes))
    due: list[dict[str, Any]] = []
    for it in load_queue(state_dir):
        if it.get("status") != "pending":
            continue
        try:
            if _parse_iso(str(it.get("due_at") or "")) <= cutoff:
                due.append(it)
        except Exception:
            continue
    due.sort(key=lambda x: str(x.get("due_at") or ""))
    return due


def _download_run_artifact(run_id: str, dest_dir: Path, config: Config) -> Path:
    """Download and extract video-bundle-<run_id> artifact from GitHub Actions API."""
    repo = (config.github_repository or "").strip()
    gh_token = (config.github_token or "").strip()
    if not (repo and gh_token):
        raise RuntimeError("Se requieren GITHUB_REPOSITORY y GITHUB_TOKEN para descargar el artifact programado.")

    headers = {
        "Authorization": f"Bearer {gh_token}",
        "Accept": "application/vnd.github+json",
        "User-Agent": "bot-paranormalV2-scheduler",
    }
    list_url = f"https://api.github.com/repos/{repo}/actions/runs/{run_id}/artifacts"
    resp = requests.get(list_url, headers=headers, timeout=30)
    resp.raise_for_status()
    artifacts = resp.json().get("artifacts") or []
    target_name = f"video-bundle-{run_id}"
    chosen = next((a for a in artifacts if str(a.get("name")) == target_name and not a.get("expired")), None)
    if chosen is None:
        chosen = next((a for a in artifacts if str(a.get("name", "")).startswith("video-bundle-") and not a.get("expired")), None)
    if chosen is None:
        raise FileNotFoundError(f"No se encontró artifact activo '{target_name}' para run_id={run_id}.")

    dl_url = str(chosen.get("archive_download_url") or "")
    dl = requests.get(dl_url, headers=headers, timeout=240)
    dl.raise_for_status()
    dest_dir.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(io.BytesIO(dl.content)) as zf:
        zf.extractall(dest_dir)
    return dest_dir


def run_due_queue(config: Config, now: datetime.datetime | None = None) -> list[dict[str, Any]]:
    """Execute all due scheduled publish items, updating publish_queue.json & video_catalog.json."""
    cur_now = (now or _utcnow()).astimezone(datetime.timezone.utc)
    due = list_due_items(config.state_dir, now=cur_now)
    if not due:
        print("⏰ Cola de publicación: no hay tareas vencidas en esta hora.")
        return []

    items = load_queue(config.state_dir)
    by_id = {str(it.get("id")): it for it in items}
    executed: list[dict[str, Any]] = []

    # Cache extracted artifacts per run_id in case 2 steps of the same run are due together
    with tempfile.TemporaryDirectory(prefix="v2_sched_") as td:
        extracted_dirs: dict[str, Path] = {}
        for due_item in due:
            item_id = str(due_item.get("id"))
            rid = str(due_item.get("run_id"))
            platforms = str(due_item.get("platforms") or "all")
            rec = by_id.get(item_id, due_item)
            rec["attempts"] = int(rec.get("attempts") or 0) + 1
            print(f"📅 Ejecutando tarea programada {item_id} (run_id={rid}, platforms={platforms})...")
            try:
                if rid not in extracted_dirs:
                    extracted_dirs[rid] = _download_run_artifact(rid, Path(td) / f"run_{rid}", config)
                results = run_publish(platforms, config, output_dir=extracted_dirs[rid], run_id=rid)
                has_ok = any(str(v).startswith("OK:") for v in results.values())
                all_err = bool(results) and all(str(v).startswith("ERROR:") for v in results.values())
                if all_err and rec["attempts"] < 2:
                    # Retry once on the next hourly tick if every platform failed transiently (e.g. Meta 500)
                    rec["last_error"] = "; ".join(f"{k}: {v}" for k, v in results.items())[:280]
                    print(f"   ⚠️ Fallo temporal en {item_id}; se reintentará automáticamente en la próxima hora.")
                else:
                    rec["status"] = "done" if has_ok else "failed"
                    rec["executed_at"] = _fmt_iso(_utcnow())
                    rec["summary"] = "; ".join(f"{k}: {v}" for k, v in results.items())[:300]
            except Exception as exc:
                rec["last_error"] = str(exc)[:280]
                if rec["attempts"] >= 2:
                    rec["status"] = "failed"
                    rec["executed_at"] = _fmt_iso(_utcnow())
                print(f"   ❌ Error ejecutando {item_id}: {exc}")
            executed.append(rec)

    save_queue(config.state_dir, items)
    return executed


def format_queue_telegram(state_dir: Path, tz_offset_hours: int = DEFAULT_TZ_OFFSET_H) -> str:
    pending = [it for it in load_queue(state_dir) if it.get("status") == "pending"]
    if not pending:
        return (
            "📅 <b>Cola automática V2</b>\n"
            "No hay publicaciones programadas en este momento.\n"
            "Usa el botón <b>📅 Programar secuencia</b> en cualquier video listo o en <code>/pendientes</code>."
        )
    grouped: dict[str, list[dict[str, Any]]] = {}
    for it in sorted(pending, key=lambda x: str(x.get("due_at") or "")):
        grouped.setdefault(str(it.get("run_id")), []).append(it)

    step_icons = {"video": "🎬 Video", "stories": "📲 Stories", "posts": "📰 Posts"}
    lines = [f"📅 <b>Cola automática V2 ({len(grouped)} video(s) · {len(pending)} envíos pendientes)</b>\n"]
    for rid, steps in list(grouped.items())[:10]:
        title = html.escape(str(steps[0].get("title") or f"Video {rid}")[:64])
        step_str = " · ".join(
            f"{step_icons.get(str(s.get('step')), str(s.get('step')))}: <b>{format_local_dt(str(s.get('due_at') or ''), tz_offset_hours)}</b>"
            for s in steps
        )
        lines.append(f"• <b>{title}</b> (<code>{html.escape(rid)}</code>)\n  {step_str}")
    lines.append("\n<i>Horario local (UTC-6). Para cancelar un video: <code>/cancelar_cola RUN_ID</code></i>")
    return "\n".join(lines)


def main() -> None:
    parser = argparse.ArgumentParser(description="Gestiona y ejecuta la cola automática de publicaciones V2.")
    parser.add_argument("action", choices=["enqueue", "run_due", "cancel", "list", "has_due"])
    parser.add_argument("--run-id", default="")
    parser.add_argument("--title", default="")
    args = parser.parse_args()

    cfg = load_config()
    story_h = float(os.getenv("SCHEDULE_STORY_DELAY_HOURS", str(DEFAULT_STORY_DELAY_H)) or DEFAULT_STORY_DELAY_H)
    post_h = float(os.getenv("SCHEDULE_POST_DELAY_HOURS", str(DEFAULT_POST_DELAY_H)) or DEFAULT_POST_DELAY_H)
    gap_h = float(os.getenv("SCHEDULE_VIDEO_GAP_HOURS", str(DEFAULT_VIDEO_GAP_H)) or DEFAULT_VIDEO_GAP_H)
    tz_h = int(os.getenv("SCHEDULE_TZ_OFFSET", str(DEFAULT_TZ_OFFSET_H)) or DEFAULT_TZ_OFFSET_H)

    if args.action == "has_due":
        due = list_due_items(cfg.state_dir)
        print("true" if due else "false")
        return

    if args.action == "enqueue":
        created, already = enqueue_video_sequence(
            cfg.state_dir,
            args.run_id,
            title=args.title,
            story_delay_hours=story_h,
            post_delay_hours=post_h,
            video_gap_hours=gap_h,
        )
        vid_t = format_local_dt(created[0]["due_at"], tz_h)
        st_t = format_local_dt(created[1]["due_at"], tz_h) if len(created) > 1 else ""
        po_t = format_local_dt(created[2]["due_at"], tz_h) if len(created) > 2 else ""
        title_esc = html.escape(str(created[0].get("title") or args.run_id))
        hdr = "ℹ️ <b>Este video ya estaba programado</b>" if already else "📅 <b>Secuencia automática programada</b>"
        send_message(
            f"{hdr}\n<b>Título:</b> {title_esc}\n"
            f"1️⃣ 🎬 <b>Video (YT/FB/IG/TT):</b> {vid_t}\n"
            f"2️⃣ 📲 <b>Stories (+{int(story_h)}h):</b> {st_t}\n"
            f"3️⃣ 📰 <b>Posts/Carrusel (+{int(post_h)}h):</b> {po_t}\n"
            f"<i>Run ID: <code>{html.escape(args.run_id)}</code> · Usa /cola para ver tu calendario.</i>",
            cfg,
        )
        # If Video slot is due right now (queue was free), execute it immediately so there's zero wait!
        if list_due_items(cfg.state_dir):
            run_due_queue(cfg)
        return

    if args.action == "cancel":
        removed = cancel_video_sequence(cfg.state_dir, args.run_id)
        send_message(
            f"🗑️ <b>Cola actualizada:</b> se cancelaron <b>{removed}</b> envío(s) pendiente(s) del video <code>{html.escape(args.run_id)}</code>.",
            cfg,
        )
        return

    if args.action == "list":
        send_message(format_queue_telegram(cfg.state_dir, tz_offset_hours=tz_h), cfg)
        return

    if args.action == "run_due":
        run_due_queue(cfg)


if __name__ == "__main__":
    main()
