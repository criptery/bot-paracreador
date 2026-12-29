"""Automated cross-platform analytics report (/stats) for YouTube, Instagram, and Facebook.

Saves state/analytics_snapshot.json so daily_ideas.py can reinforce winning formats and archetypes.
"""

from __future__ import annotations

import argparse
import datetime
import html
import json
import os
import re
import unicodedata
from pathlib import Path
from typing import Any

import requests

from .config import Config, load_config
from .publishers.facebook import GRAPH_API_BASE, _resolve_page_access_token
from .telegram_client import send_message
from .video_catalog import load_video_catalog

SNAPSHOT_FILENAME = "analytics_snapshot.json"


def snapshot_path(state_dir: Path) -> Path:
    return state_dir / SNAPSHOT_FILENAME


def _utcnow_iso() -> str:
    return datetime.datetime.now(datetime.timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _norm_tokens(text: str) -> set[str]:
    decomposed = unicodedata.normalize("NFKD", text or "")
    ascii_low = "".join(ch for ch in decomposed if not unicodedata.combining(ch)).lower()
    stop = {"para", "como", "sobre", "entre", "desde", "caso", "misterio", "historia", "shorts", "document"}
    return {t for t in re.findall(r"[a-z0-9]{4,}", ascii_low) if t not in stop}


def _extract_yt_id(url: str) -> str:
    s = str(url or "").strip()
    if not s:
        return ""
    for pat in (r"youtu\.be/([A-Za-z0-9_-]{11})", r"/shorts/([A-Za-z0-9_-]{11})", r"[?&]v=([A-Za-z0-9_-]{11})"):
        m = re.search(pat, s)
        if m:
            return m.group(1)
    return ""


def _safe_int(val: Any) -> int:
    try:
        return int(val or 0)
    except Exception:
        return 0


def fetch_youtube_stats(config: Config, catalog: list[dict[str, Any]]) -> dict[str, Any]:
    """Fetch YouTube channel & recent video statistics via OAuth2 (readonly) or API key fallback."""
    result: dict[str, Any] = {
        "ok": False,
        "subscribers": 0,
        "channel_views": 0,
        "video_count": 0,
        "items": [],
        "note": "",
    }
    catalog_yt_ids = []
    for rec in catalog:
        pub = rec.get("published") if isinstance(rec.get("published"), dict) else {}
        vid = _extract_yt_id(str(pub.get("youtube") or ""))
        if vid and vid not in catalog_yt_ids:
            catalog_yt_ids.append(vid)

    # 1) Try OAuth2 refresh token (works when token includes youtube.readonly or youtube)
    if config.youtube_client_id and config.youtube_client_secret and config.youtube_refresh_token:
        try:
            from google.auth.transport.requests import Request
            from google.oauth2.credentials import Credentials
            from googleapiclient.discovery import build

            creds = Credentials(
                token=None,
                refresh_token=config.youtube_refresh_token,
                token_uri="https://oauth2.googleapis.com/token",
                client_id=config.youtube_client_id,
                client_secret=config.youtube_client_secret,
            )
            creds.refresh(Request())
            yt = build("youtube", "v3", credentials=creds)
            ch_resp = yt.channels().list(mine=True, part="statistics,contentDetails,snippet").execute()
            ch_items = ch_resp.get("items") or []
            if ch_items:
                ch = ch_items[0]
                stats = ch.get("statistics") or {}
                result["subscribers"] = _safe_int(stats.get("subscriberCount"))
                result["channel_views"] = _safe_int(stats.get("viewCount"))
                result["video_count"] = _safe_int(stats.get("videoCount"))
                uploads_pl = ((ch.get("contentDetails") or {}).get("relatedPlaylists") or {}).get("uploads")
                vid_ids: list[str] = list(catalog_yt_ids[:25])
                if uploads_pl:
                    pl_resp = yt.playlistItems().list(
                        playlistId=uploads_pl, part="contentDetails", maxResults=25
                    ).execute()
                    for pi in pl_resp.get("items") or []:
                        v_id = str((pi.get("contentDetails") or {}).get("videoId") or "")
                        if v_id and v_id not in vid_ids:
                            vid_ids.append(v_id)
                for chunk_start in range(0, min(len(vid_ids), 50), 25):
                    batch = vid_ids[chunk_start : chunk_start + 25]
                    v_resp = yt.videos().list(part="snippet,statistics", id=",".join(batch)).execute()
                    for v in v_resp.get("items") or []:
                        sn = v.get("snippet") or {}
                        vs = v.get("statistics") or {}
                        result["items"].append(
                            {
                                "id": str(v.get("id") or ""),
                                "title": str(sn.get("title") or "").strip(),
                                "published_at": str(sn.get("publishedAt") or ""),
                                "views": _safe_int(vs.get("viewCount")),
                                "likes": _safe_int(vs.get("likeCount")),
                                "comments": _safe_int(vs.get("commentCount")),
                            }
                        )
                result["items"].sort(key=lambda x: x["views"], reverse=True)
                result["ok"] = True
                return result
        except Exception as exc:
            msg = str(exc)
            if "insufficient" in msg.lower() or "403" in msg:
                result["note"] = "OAuth de YouTube solo tiene permiso de subida (agrega scope youtube.readonly o YOUTUBE_API_KEY)."
            else:
                result["note"] = f"YouTube OAuth omitido ({msg[:90]})"

    # 2) Public API key fallback for catalog video IDs
    api_key = os.getenv("YOUTUBE_API_KEY", "").strip()
    if api_key and catalog_yt_ids:
        try:
            for chunk_start in range(0, min(len(catalog_yt_ids), 50), 25):
                batch = catalog_yt_ids[chunk_start : chunk_start + 25]
                resp = requests.get(
                    "https://www.googleapis.com/youtube/v3/videos",
                    params={"part": "snippet,statistics", "id": ",".join(batch), "key": api_key},
                    timeout=20,
                )
                if not resp.ok:
                    break
                for v in resp.json().get("items") or []:
                    sn = v.get("snippet") or {}
                    vs = v.get("statistics") or {}
                    result["items"].append(
                        {
                            "id": str(v.get("id") or ""),
                            "title": str(sn.get("title") or "").strip(),
                            "published_at": str(sn.get("publishedAt") or ""),
                            "views": _safe_int(vs.get("viewCount")),
                            "likes": _safe_int(vs.get("likeCount")),
                            "comments": _safe_int(vs.get("commentCount")),
                        }
                    )
            if result["items"]:
                result["items"].sort(key=lambda x: x["views"], reverse=True)
                result["ok"] = True
                result["note"] = "Lectura por YOUTUBE_API_KEY (videos del catálogo)."
                return result
        except Exception as exc:
            result["note"] = f"YouTube API Key omitido ({str(exc)[:90]})"

    if not result["note"]:
        result["note"] = "Sin credenciales de lectura de YouTube configuradas."
    return result


def fetch_instagram_stats(config: Config) -> dict[str, Any]:
    """Fetch Instagram account summary and recent media performance via Graph API v21.0."""
    result: dict[str, Any] = {
        "ok": False,
        "followers": 0,
        "media_count": 0,
        "items": [],
        "note": "",
    }
    ig_id = (config.ig_user_id or "").strip()
    token = (config.ig_access_token or config.fb_page_access_token or "").strip()
    if not (ig_id and token):
        result["note"] = "Faltan IG_USER_ID o IG_ACCESS_TOKEN."
        return result

    try:
        acc_resp = requests.get(
            f"{GRAPH_API_BASE}/{ig_id}",
            params={"fields": "followers_count,media_count,username", "access_token": token},
            timeout=20,
        )
        if not acc_resp.ok:
            result["note"] = f"Instagram HTTP {acc_resp.status_code}: {acc_resp.text[:100]}"
            return result
        acc = acc_resp.json()
        result["followers"] = _safe_int(acc.get("followers_count"))
        result["media_count"] = _safe_int(acc.get("media_count"))

        m_resp = requests.get(
            f"{GRAPH_API_BASE}/{ig_id}/media",
            params={
                "fields": "id,caption,media_type,timestamp,like_count,comments_count,permalink",
                "limit": 25,
                "access_token": token,
            },
            timeout=25,
        )
        if m_resp.ok:
            raw_media = m_resp.json().get("data") or []
            for idx, m in enumerate(raw_media):
                mid = str(m.get("id") or "")
                caption = str(m.get("caption") or "").strip().splitlines()[0][:85] if m.get("caption") else "Sin título"
                reach = 0
                saved = 0
                shares = 0
                if idx < 10 and mid:
                    try:
                        ins_resp = requests.get(
                            f"{GRAPH_API_BASE}/{mid}/insights",
                            params={"metric": "reach,saved,shares", "access_token": token},
                            timeout=12,
                        )
                        if ins_resp.ok:
                            for row in ins_resp.json().get("data") or []:
                                mname = str(row.get("name") or "")
                                vals = row.get("values") or [{}]
                                v = _safe_int((vals[0] or {}).get("value"))
                                if mname == "reach":
                                    reach = v
                                elif mname == "saved":
                                    saved = v
                                elif mname == "shares":
                                    shares = v
                    except Exception:
                        pass
                result["items"].append(
                    {
                        "id": mid,
                        "title": caption,
                        "media_type": str(m.get("media_type") or ""),
                        "published_at": str(m.get("timestamp") or ""),
                        "reach": reach,
                        "likes": _safe_int(m.get("like_count")),
                        "comments": _safe_int(m.get("comments_count")),
                        "saved": saved,
                        "shares": shares,
                    }
                )
        result["items"].sort(key=lambda x: (x["reach"], x["likes"] + x["saved"] + x["shares"]), reverse=True)
        result["ok"] = True
    except Exception as exc:
        result["note"] = f"Instagram omitido ({str(exc)[:90]})"
    return result


def fetch_facebook_stats(config: Config) -> dict[str, Any]:
    """Fetch Facebook Page followers and recent videos/posts engagement via Graph API v21.0."""
    result: dict[str, Any] = {
        "ok": False,
        "followers": 0,
        "items": [],
        "note": "",
    }
    if not (config.fb_page_id and (config.fb_page_access_token or config.ig_access_token)):
        result["note"] = "Faltan FB_PAGE_ID o FB_PAGE_ACCESS_TOKEN."
        return result

    try:
        page_token = _resolve_page_access_token(config)
        p_resp = requests.get(
            f"{GRAPH_API_BASE}/{config.fb_page_id}",
            params={"fields": "name,followers_count,fan_count", "access_token": page_token},
            timeout=20,
        )
        if not p_resp.ok:
            result["note"] = f"Facebook HTTP {p_resp.status_code}: {p_resp.text[:100]}"
            return result
        p_data = p_resp.json()
        result["followers"] = _safe_int(p_data.get("followers_count") or p_data.get("fan_count"))

        v_resp = requests.get(
            f"{GRAPH_API_BASE}/{config.fb_page_id}/videos",
            params={
                "fields": "id,title,description,created_time,views,likes.summary(true),comments.summary(true)",
                "limit": 20,
                "access_token": page_token,
            },
            timeout=25,
        )
        if v_resp.ok:
            for v in v_resp.json().get("data") or []:
                raw_t = str(v.get("title") or v.get("description") or "Video FB").strip()
                first_line = raw_t.splitlines()[0][:85] if raw_t else "Video FB"
                likes = _safe_int(((v.get("likes") or {}).get("summary") or {}).get("total_count"))
                comments = _safe_int(((v.get("comments") or {}).get("summary") or {}).get("total_count"))
                result["items"].append(
                    {
                        "id": str(v.get("id") or ""),
                        "title": first_line,
                        "media_type": "VIDEO",
                        "published_at": str(v.get("created_time") or ""),
                        "views": _safe_int(v.get("views")),
                        "likes": likes,
                        "comments": comments,
                    }
                )
        result["items"].sort(key=lambda x: (x["views"], x["likes"]), reverse=True)
        result["ok"] = True
    except Exception as exc:
        result["note"] = f"Facebook omitido ({str(exc)[:90]})"
    return result


def _match_catalog_record(title: str, yt_id: str, catalog: list[dict[str, Any]]) -> dict[str, Any] | None:
    if yt_id:
        for rec in catalog:
            pub = rec.get("published") if isinstance(rec.get("published"), dict) else {}
            if _extract_yt_id(str(pub.get("youtube") or "")) == yt_id:
                return rec
    t_toks = _norm_tokens(title)
    if not t_toks:
        return None
    best_rec = None
    best_hits = 0
    for rec in catalog:
        r_toks = _norm_tokens(f"{rec.get('titulo', '')} {rec.get('topic', '')}")
        hits = len(t_toks & r_toks)
        if hits >= 2 and hits > best_hits:
            best_hits = hits
            best_rec = rec
    return best_rec


def build_analytics_summary(
    yt: dict[str, Any],
    ig: dict[str, Any],
    fb: dict[str, Any],
    catalog: list[dict[str, Any]],
) -> tuple[dict[str, Any], str]:
    """Cross-reference platform metrics against video_catalog.json and produce (snapshot_dict, telegram_html)."""
    fmt_scores: dict[str, list[int]] = {}
    arch_scores: dict[str, list[int]] = {}
    top_titles: list[str] = []

    def _accumulate(item: dict[str, Any], score: int, is_yt: bool = False) -> None:
        title = str(item.get("title") or "").strip()
        if title and len(top_titles) < 6 and score > 0 and title not in top_titles:
            top_titles.append(title[:80])
        rec = _match_catalog_record(title, str(item.get("id") or "") if is_yt else "", catalog)
        if not rec:
            return
        fmt = str(rec.get("video_format") or "short").strip().lower()
        fmt_scores.setdefault(fmt, []).append(score)
        arch = str(rec.get("narrative_archetype") or rec.get("visual_style") or "").strip().lower()
        if arch:
            arch_scores.setdefault(arch, []).append(score)

    for it in (yt.get("items") or [])[:15]:
        _accumulate(it, _safe_int(it.get("views")) + _safe_int(it.get("likes")) * 10, is_yt=True)
    for it in (ig.get("items") or [])[:15]:
        _accumulate(
            it,
            _safe_int(it.get("reach")) + (_safe_int(it.get("likes")) + _safe_int(it.get("saved")) * 2) * 8,
        )
    for it in (fb.get("items") or [])[:15]:
        _accumulate(it, _safe_int(it.get("views")) + _safe_int(it.get("likes")) * 8)

    winning_formats = sorted(
        ((k, round(sum(v) / len(v), 1), len(v)) for k, v in fmt_scores.items() if v),
        key=lambda x: x[1],
        reverse=True,
    )
    winning_archetypes = sorted(
        ((k, round(sum(v) / len(v), 1), len(v)) for k, v in arch_scores.items() if v),
        key=lambda x: x[1],
        reverse=True,
    )

    hint_parts: list[str] = []
    if winning_archetypes:
        hint_parts.append(f"Enfoques con mejor respuesta reciente: {', '.join(a[0] for a in winning_archetypes[:2])}")
    if winning_formats:
        hint_parts.append(f"Formato líder en engagement: {winning_formats[0][0]}")
    if top_titles:
        hint_parts.append(f"Temas ganadores recientes: {' | '.join(top_titles[:3])}")
    editorial_hint = ". ".join(hint_parts)

    snapshot: dict[str, Any] = {
        "updated_at": _utcnow_iso(),
        "youtube": {
            "ok": bool(yt.get("ok")),
            "subscribers": _safe_int(yt.get("subscribers")),
            "channel_views": _safe_int(yt.get("channel_views")),
            "top": (yt.get("items") or [])[:5],
            "note": str(yt.get("note") or ""),
        },
        "instagram": {
            "ok": bool(ig.get("ok")),
            "followers": _safe_int(ig.get("followers")),
            "media_count": _safe_int(ig.get("media_count")),
            "top": (ig.get("items") or [])[:5],
            "note": str(ig.get("note") or ""),
        },
        "facebook": {
            "ok": bool(fb.get("ok")),
            "followers": _safe_int(fb.get("followers")),
            "top": (fb.get("items") or [])[:5],
            "note": str(fb.get("note") or ""),
        },
        "top_titles": top_titles,
        "winning_formats": [{"format": f, "avg_score": s, "count": c} for f, s, c in winning_formats],
        "winning_archetypes": [{"archetype": a, "avg_score": s, "count": c} for a, s, c in winning_archetypes],
        "editorial_hint": editorial_hint,
    }

    lines = ["📊 <b>Reporte Automático V2 — /stats</b>"]
    if yt.get("ok"):
        lines.append(
            f"\n📺 <b>YouTube</b> · Subs: <b>{snapshot['youtube']['subscribers']}</b>"
            + (f" · Vistas canal: <b>{snapshot['youtube']['channel_views']}</b>" if snapshot["youtube"]["channel_views"] else "")
        )
        for it in snapshot["youtube"]["top"][:3]:
            lines.append(
                f"  • {html.escape(it['title'][:58])} — <b>{it['views']}</b> vistas · {it['likes']} likes"
            )
    else:
        lines.append(f"\n📺 <b>YouTube:</b> <i>{html.escape(str(yt.get('note') or 'Sin datos'))}</i>")

    if ig.get("ok"):
        lines.append(
            f"\n📸 <b>Instagram</b> · Seguidores: <b>{snapshot['instagram']['followers']}</b> · Posts: <b>{snapshot['instagram']['media_count']}</b>"
        )
        for it in snapshot["instagram"]["top"][:3]:
            extra = f" · {it['reach']} alc." if it.get("reach") else ""
            lines.append(
                f"  • {html.escape(it['title'][:58])}{extra} · {it['likes']} likes · {it['saved']} guard."
            )
    else:
        lines.append(f"\n📸 <b>Instagram:</b> <i>{html.escape(str(ig.get('note') or 'Sin datos'))}</i>")

    if fb.get("ok"):
        lines.append(f"\n📘 <b>Facebook</b> · Seguidores: <b>{snapshot['facebook']['followers']}</b>")
        for it in snapshot["facebook"]["top"][:3]:
            lines.append(
                f"  • {html.escape(it['title'][:58])} — <b>{it['views']}</b> vistas · {it['likes']} likes"
            )
    else:
        lines.append(f"\n📘 <b>Facebook:</b> <i>{html.escape(str(fb.get('note') or 'Sin datos'))}</i>")

    if winning_formats or winning_archetypes:
        lines.append("\n🧠 <b>Aprendizaje conectado a /ideas</b>")
        if winning_formats:
            lines.append("  • Formato top: <b>" + html.escape(winning_formats[0][0]) + f"</b> ({winning_formats[0][2]} videos)")
        if winning_archetypes:
            lines.append("  • Enfoque top: <b>" + html.escape(winning_archetypes[0][0]) + f"</b> ({winning_archetypes[0][2]} videos)")

    lines.append("\n<i>🎵 Nota: las métricas de retención de TikTok se revisan en TikTok Studio (API restringida).</i>")
    return snapshot, "\n".join(lines)


def save_analytics_snapshot(state_dir: Path, snapshot: dict[str, Any]) -> Path:
    path = snapshot_path(state_dir)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(snapshot, ensure_ascii=False, indent=2), encoding="utf-8")
    return path


def run_stats_report(config: Config, send_telegram: bool = True) -> dict[str, Any]:
    catalog = load_video_catalog(config.state_dir)
    yt = fetch_youtube_stats(config, catalog)
    ig = fetch_instagram_stats(config)
    fb = fetch_facebook_stats(config)
    snapshot, report_html = build_analytics_summary(yt, ig, fb, catalog)
    save_analytics_snapshot(config.state_dir, snapshot)
    print(report_html)
    if send_telegram:
        send_message(report_html, config)
    return snapshot


def main() -> None:
    parser = argparse.ArgumentParser(description="Genera el reporte /stats de YouTube, Instagram y Facebook.")
    parser.add_argument("--no-send", action="store_true", help="Guardar snapshot sin enviar a Telegram.")
    args = parser.parse_args()
    cfg = load_config()
    run_stats_report(cfg, send_telegram=not args.no_send)


if __name__ == "__main__":
    main()
