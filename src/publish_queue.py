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
from .video_catalog import load_video_catalog, mark_video_discarded, register_generated_video

QUEUE_FILENAME = "publish_queue.json"
DEFAULT_STORY_DELAY_H = 4.0
DEFAULT_POST_DELAY_H = 21.0
DEFAULT_VIDEO_GAP_H = 11.0
DEFAULT_TZ_OFFSET_H = -6  # America/Mexico_City (UTC-6)
# Weekly 1-video/day editorial calendar (Python weekday: 0=Mon .. 6=Sun)
# Aligned to :30 slots so the hourly Cloudflare Cron (:28) triggers right on time.
WEEKLY_FORMAT_WEEKDAYS: dict[str, tuple[int, ...]] = {
    "micro": (0, 3),      # Lunes, Jueves (19:30)
    "short": (1, 4, 6),   # Martes, Viernes, Domingo (19:30)
    "long": (2, 5),       # Miércoles, Sábado (14:30)
}
DEFAULT_MICRO_SLOTS = ("19:30",)
DEFAULT_SHORT_SLOTS = ("19:30",)
DEFAULT_LONG_SLOTS = ("14:30",)


def _parse_slot_hm(slot_str: str) -> tuple[int, int]:
    parts = slot_str.strip().split(":")
    return int(parts[0]) % 24, int(parts[1]) % 60 if len(parts) > 1 else 0


def _next_fixed_video_slot_utc(
    occupied_utc: set[str],
    now_utc: datetime.datetime,
    *,
    tz_offset_hours: int = DEFAULT_TZ_OFFSET_H,
    slots_local: tuple[str, ...] = DEFAULT_SHORT_SLOTS,
    allowed_weekdays: tuple[int, ...] | None = None,
    occupied_local_days: set[str] | None = None,
) -> datetime.datetime:
    """Return the earliest upcoming local slot matching allowed_weekdays with max 1 item/day."""
    tz = datetime.timezone(datetime.timedelta(hours=tz_offset_hours))
    now_local = now_utc.astimezone(tz)
    parsed_slots = sorted(_parse_slot_hm(s) for s in slots_local)
    min_allowed = now_utc - datetime.timedelta(minutes=5)
    occ_days = occupied_local_days or set()
    for day_offset in range(0, 180):
        day = now_local.date() + datetime.timedelta(days=day_offset)
        if allowed_weekdays is not None and day.weekday() not in allowed_weekdays:
            continue
        if day.isoformat() in occ_days:
            continue
        for hh, mm in parsed_slots:
            cand_local = datetime.datetime(day.year, day.month, day.day, hh, mm, 0, tzinfo=tz)
            cand_utc = cand_local.astimezone(datetime.timezone.utc)
            if cand_utc < min_allowed:
                continue
            if _fmt_iso(cand_utc) not in occupied_utc:
                return cand_utc
    return now_utc


def _aligned_story_and_post_utc(
    video_due_utc: datetime.datetime,
    *,
    video_format: str = "short",
    tz_offset_hours: int = DEFAULT_TZ_OFFSET_H,
) -> tuple[datetime.datetime, datetime.datetime]:
    """Place Story same day and Post next day at 12:30 (max 1 Video + 1 Story + 1 Post/day):
      - Micro / Short (19:30) -> Story 21:30 -> Post next day 12:30
      - Long (14:30)          -> Story 18:30 -> Post next day 12:30
    """
    tz = datetime.timezone(datetime.timedelta(hours=tz_offset_hours))
    v_local = video_due_utc.astimezone(tz)
    next_day = v_local.date() + datetime.timedelta(days=1)
    if (video_format or "short").lower() == "long" or (12 <= v_local.hour < 17):
        story_local = datetime.datetime(v_local.year, v_local.month, v_local.day, 18, 30, 0, tzinfo=tz)
    else:
        story_local = datetime.datetime(v_local.year, v_local.month, v_local.day, 21, 30, 0, tzinfo=tz)
    post_local = datetime.datetime(next_day.year, next_day.month, next_day.day, 12, 30, 0, tzinfo=tz)
    return story_local.astimezone(datetime.timezone.utc), post_local.astimezone(datetime.timezone.utc)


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


def _lookup_catalog_record(state_dir: Path, run_id: str) -> dict[str, Any] | None:
    for rec in load_video_catalog(state_dir):
        if str(rec.get("run_id") or "") == str(run_id):
            return rec
    return None


def _compute_missing_steps(
    catalog_rec: dict[str, Any] | None,
    config: Config | None = None,
) -> tuple[str | None, str | None, str | None, list[str]]:
    """Inspect video_catalog.json and return (video_plats, story_plats, post_plats, skipped_labels)."""
    pub = catalog_rec.get("published") if (catalog_rec and isinstance(catalog_rec.get("published"), dict)) else {}
    pause_fb = bool(config and config.pause_facebook_queue)
    if not pub and not pause_fb:
        return "all", "stories", "posts", []
    has_ig = bool(config and config.ig_user_id) if config is not None else True
    has_fb = (not pause_fb) and (bool(config and config.fb_page_id) if config is not None else True)
    has_tt = bool(config and (config.tiktok_access_token or config.tiktok_refresh_token)) if config is not None else True

    vid_expected = ["youtube"] + (["facebook"] if has_fb else []) + ["tiktok"] + (["instagram"] if has_ig else [])
    vid_missing = [p for p in vid_expected if not pub.get(p)]

    st_expected = (["story_instagram"] if has_ig else []) + (["story_facebook"] if has_fb else []) + (["story_tiktok"] if has_tt else [])
    st_missing = [p for p in st_expected if not pub.get(p)]

    po_expected = (["post_instagram"] if has_ig else []) + (["post_facebook"] if has_fb else []) + (["post_tiktok"] if has_tt else [])
    po_missing = [p for p in po_expected if not pub.get(p)]

    skipped: list[str] = []
    if not vid_missing:
        vid_arg: str | None = None
        skipped.append("🎬 Video (ya publicado)")
    elif (not pause_fb) and len(vid_missing) == len(vid_expected):
        vid_arg = "all"
    else:
        vid_arg = ",".join(vid_missing)

    if not st_missing:
        st_arg: str | None = None
        skipped.append("📲 Stories (ya publicadas)")
    elif (not pause_fb) and len(st_missing) == len(st_expected):
        st_arg = "stories"
    else:
        st_arg = ",".join(st_missing)

    if not po_missing:
        po_arg: str | None = None
        skipped.append("📰 Posts (ya publicados)")
    elif (not pause_fb) and len(po_missing) == len(po_expected):
        po_arg = "posts"
    else:
        po_arg = ",".join(po_missing)

    return vid_arg, st_arg, po_arg, skipped


def enqueue_video_sequence(
    state_dir: Path,
    run_id: str,
    title: str = "",
    *,
    story_delay_hours: float = DEFAULT_STORY_DELAY_H,
    post_delay_hours: float = DEFAULT_POST_DELAY_H,
    video_gap_hours: float = DEFAULT_VIDEO_GAP_H,
    now: datetime.datetime | None = None,
    config: Config | None = None,
    tz_offset_hours: int = DEFAULT_TZ_OFFSET_H,
    short_slots_local: tuple[str, ...] = DEFAULT_SHORT_SLOTS,
    long_slots_local: tuple[str, ...] = DEFAULT_LONG_SLOTS,
) -> tuple[list[dict[str, Any]], bool]:
    """Schedule Option A on format-aware daily slots:
      - Short 9:16 -> 08:30 / 19:30 (YT+FB+IG+TT) -> Story (12:30 / 22:30) -> Post (10:30 / 16:30 next day)
      - Long 16:9  -> 14:30 (YT+FB only)          -> Story (17:30)         -> Post (13:30 next day)
    Skips any steps already published in video_catalog.json.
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
    cat_rec = _lookup_catalog_record(state_dir, rid)
    if cat_rec is None and config is not None and config.github_repository and config.github_token:
        try:
            with tempfile.TemporaryDirectory(prefix="v2_meta_lookup_") as tmp_dir:
                _download_run_artifact(rid, Path(tmp_dir), config)
                meta_p = Path(tmp_dir) / "metadata.json"
                if meta_p.exists():
                    meta_obj = json.loads(meta_p.read_text(encoding="utf-8"))
                    if isinstance(meta_obj, dict):
                        register_generated_video(state_dir, rid, meta_obj)
                        cat_rec = _lookup_catalog_record(state_dir, rid)
        except Exception:
            pass
    cat_title = str((cat_rec or {}).get("titulo") or (cat_rec or {}).get("topic") or "").strip()
    resolved_title = (title or "").strip() or cat_title or f"Video {rid}"
    video_format = str((cat_rec or {}).get("video_format") or "short").strip().lower()
    if video_format == "long":
        target_slots = long_slots_local
        target_weekdays = WEEKLY_FORMAT_WEEKDAYS["long"]
    elif video_format == "micro":
        target_slots = DEFAULT_MICRO_SLOTS
        target_weekdays = WEEKLY_FORMAT_WEEKDAYS["micro"]
    else:
        target_slots = short_slots_local
        target_weekdays = WEEKLY_FORMAT_WEEKDAYS["short"]

    vid_arg, st_arg, po_arg, _skipped = _compute_missing_steps(cat_rec, config=config)
    if not (vid_arg or st_arg or po_arg):
        return [], False

    tz = datetime.timezone(datetime.timedelta(hours=tz_offset_hours))
    occupied_vid_slots: set[str] = set()
    occupied_vid_days: set[str] = set()
    occupied_post_days: set[str] = set()
    occupied_story_days: set[str] = set()
    for it in items:
        if it.get("status") not in {"pending", "done"}:
            continue
        ref_iso = str(it.get("due_at") or "").strip()
        if not ref_iso:
            continue
        try:
            local_day = _parse_iso(ref_iso).astimezone(tz).date().isoformat()
        except Exception:
            local_day = ""
        step_name = str(it.get("step") or "")
        if step_name == "video":
            occupied_vid_slots.add(ref_iso)
            if local_day:
                occupied_vid_days.add(local_day)
        elif step_name == "posts" and local_day:
            occupied_post_days.add(local_day)
        elif step_name == "stories" and local_day:
            occupied_story_days.add(local_day)

    new_items: list[dict[str, Any]] = []
    if vid_arg is not None:
        base_due = _next_fixed_video_slot_utc(
            occupied_vid_slots,
            cur_now,
            tz_offset_hours=tz_offset_hours,
            slots_local=target_slots,
            allowed_weekdays=target_weekdays,
            occupied_local_days=occupied_vid_days,
        )
        new_items.append(
            {
                "id": f"{rid}:video",
                "run_id": rid,
                "title": resolved_title,
                "video_format": video_format,
                "step": "video",
                "platforms": vid_arg,
                "due_at": _fmt_iso(base_due),
                "status": "pending",
                "attempts": 0,
                "created_at": _fmt_iso(cur_now),
            }
        )
        story_due, post_due = _aligned_story_and_post_utc(
            base_due, video_format=video_format, tz_offset_hours=tz_offset_hours
        )
    else:
        # Video already published -> place remaining Stories/Posts in next free days (max 1/day, never stacking)
        story_due = _next_fixed_video_slot_utc(
            set(),
            cur_now,
            tz_offset_hours=tz_offset_hours,
            slots_local=("18:30", "21:30"),
            occupied_local_days=occupied_story_days,
        )
        post_due = _next_fixed_video_slot_utc(
            set(),
            (story_due + datetime.timedelta(hours=2)) if st_arg else cur_now,
            tz_offset_hours=tz_offset_hours,
            slots_local=("12:30",),
            occupied_local_days=occupied_post_days,
        )

    if st_arg is not None:
        new_items.append(
            {
                "id": f"{rid}:stories",
                "run_id": rid,
                "title": resolved_title,
                "step": "stories",
                "platforms": st_arg,
                "due_at": _fmt_iso(story_due),
                "status": "pending",
                "attempts": 0,
                "created_at": _fmt_iso(cur_now),
            }
        )
    if po_arg is not None:
        new_items.append(
            {
                "id": f"{rid}:posts",
                "run_id": rid,
                "title": resolved_title,
                "step": "posts",
                "platforms": po_arg,
                "due_at": _fmt_iso(post_due),
                "status": "pending",
                "attempts": 0,
                "created_at": _fmt_iso(cur_now),
            }
        )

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
    grace_minutes: int = 10,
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
            step = str(due_item.get("step") or "")
            platforms = str(due_item.get("platforms") or "all")
            rec = by_id.get(item_id, due_item)

            # Anti-duplicate guard: cross-check video_catalog.json right before publishing!
            cat_rec = _lookup_catalog_record(config.state_dir, rid)
            if cat_rec and (cat_rec.get("discarded") or cat_rec.get("status") == "discarded"):
                rec["status"] = "cancelled"
                rec["executed_at"] = _fmt_iso(_utcnow())
                rec["summary"] = "Omitido (video descartado)"
                executed.append(rec)
                continue
            vid_m, st_m, po_m, _ = _compute_missing_steps(cat_rec, config=config)
            step_missing = {"video": vid_m, "stories": st_m, "posts": po_m}.get(step, platforms)
            if step in {"video", "stories", "posts"} and step_missing is None:
                rec["status"] = "done"
                rec["executed_at"] = _fmt_iso(_utcnow())
                rec["summary"] = "Ya publicado previamente en catálogo (evitado duplicado)"
                print(f"   ✅ {item_id} ya estaba publicado en catálogo; omitiendo duplicado.")
                executed.append(rec)
                continue
            if step in {"video", "stories", "posts"} and step_missing:
                platforms = step_missing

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
    parser.add_argument("action", choices=["enqueue", "run_due", "cancel", "discard", "list", "has_due"])
    parser.add_argument("--run-id", default="")
    parser.add_argument("--title", default="")
    args = parser.parse_args()

    cfg = load_config()
    story_h = float(os.getenv("SCHEDULE_STORY_DELAY_HOURS", str(DEFAULT_STORY_DELAY_H)) or DEFAULT_STORY_DELAY_H)
    post_h = float(os.getenv("SCHEDULE_POST_DELAY_HOURS", str(DEFAULT_POST_DELAY_H)) or DEFAULT_POST_DELAY_H)
    gap_h = float(os.getenv("SCHEDULE_VIDEO_GAP_HOURS", str(DEFAULT_VIDEO_GAP_H)) or DEFAULT_VIDEO_GAP_H)
    tz_h = int(os.getenv("SCHEDULE_TZ_OFFSET", str(DEFAULT_TZ_OFFSET_H)) or DEFAULT_TZ_OFFSET_H)
    slots_short_raw = (os.getenv("SCHEDULE_SHORT_SLOTS") or os.getenv("SCHEDULE_VIDEO_SLOTS") or "08:30,19:30").strip()
    short_slots = tuple(s.strip() for s in slots_short_raw.split(",") if ":" in s) or DEFAULT_SHORT_SLOTS
    slots_long_raw = (os.getenv("SCHEDULE_LONG_SLOTS", "14:30") or "14:30").strip()
    long_slots = tuple(s.strip() for s in slots_long_raw.split(",") if ":" in s) or DEFAULT_LONG_SLOTS

    if args.action == "has_due":
        due = list_due_items(cfg.state_dir)
        print("true" if due else "false")
        return

    if args.action == "enqueue":
        cat_rec = _lookup_catalog_record(cfg.state_dir, args.run_id)
        _, _, _, skipped_labels = _compute_missing_steps(cat_rec, config=cfg)
        created, already = enqueue_video_sequence(
            cfg.state_dir,
            args.run_id,
            title=args.title,
            story_delay_hours=story_h,
            post_delay_hours=post_h,
            video_gap_hours=gap_h,
            config=cfg,
            tz_offset_hours=tz_h,
            short_slots_local=short_slots,
            long_slots_local=long_slots,
        )
        if not created:
            send_message(
                f"✅ <b>Nada pendiente por programar</b> para <code>{html.escape(args.run_id)}</code>.\n"
                "Este video ya tiene publicados Video, Stories y Posts en todas tus redes.",
                cfg,
            )
            return
        step_icons = {"video": "🎬 Video", "stories": "📲 Stories", "posts": "📰 Posts/Carrusel"}
        title_esc = html.escape(str(created[0].get("title") or args.run_id))
        hdr = "ℹ️ <b>Este video ya estaba programado</b>" if already else "📅 <b>Secuencia automática programada</b>"
        sched_lines = [
            f"• {step_icons.get(str(it.get('step')), str(it.get('step')))} (<code>{html.escape(str(it.get('platforms')))}</code>): "
            f"<b>{format_local_dt(str(it.get('due_at') or ''), tz_h)}</b>"
            for it in created
        ]
        skip_line = (
            "\n<b>Omitido (ya publicado):</b> " + " · ".join(skipped_labels)
            if skipped_labels and not already
            else ""
        )
        send_message(
            f"{hdr}\n<b>Título:</b> {title_esc}\n"
            + "\n".join(sched_lines)
            + skip_line
            + f"\n<i>Run ID: <code>{html.escape(args.run_id)}</code> · Usa /cola para ver tu calendario.</i>",
            cfg,
        )
        # If first scheduled step is due right now (queue was free), execute it immediately so there's zero wait!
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

    if args.action == "discard":
        mark_video_discarded(cfg.state_dir, args.run_id)
        cancel_video_sequence(cfg.state_dir, args.run_id)
        print(f"🗑️ Video {args.run_id} marcado como descartado en catálogo y cola.")
        return

    if args.action == "list":
        send_message(format_queue_telegram(cfg.state_dir, tz_offset_hours=tz_h), cfg)
        return

    if args.action == "run_due":
        run_due_queue(cfg)


if __name__ == "__main__":
    main()
