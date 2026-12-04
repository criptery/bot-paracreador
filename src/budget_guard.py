"""Weekly quota tracker to maximize Google AI Pro tools without hitting limits."""

from __future__ import annotations

import datetime
import json
from dataclasses import asdict, dataclass
from pathlib import Path

from .config import Config

# Conservative credit cost estimates for Google Flow (Veo 3.1 Lite) & Colab Pro
VEO_31_LITE_CREDITS_PER_CLIP = 10
NANO_BANANA_CREDITS_PER_IMAGE = 1
COLAB_T4_CU_PER_VIDEO = 1.5
COLAB_L4_CU_PER_VIDEO = 3.5


@dataclass
class WeeklyUsage:
    iso_week: str
    flow_credits_used: int = 0
    colab_cu_used: float = 0.0
    pro_research_sessions: int = 0
    videos_built: int = 0
    veo_clips_used: int = 0


def current_iso_week(today: datetime.date | None = None) -> str:
    d = today or datetime.date.today()
    iso = d.isocalendar()
    return f"{iso.year}-W{iso.week:02d}"


def _budget_file(config: Config) -> Path:
    return config.state_dir / "weekly_budget.json"


def load_weekly_usage(config: Config, today: datetime.date | None = None) -> WeeklyUsage:
    """Load current ISO week usage, auto-resetting cleanly on Monday."""
    week = current_iso_week(today)
    path = _budget_file(config)
    if path.exists():
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
            if raw.get("iso_week") == week:
                return WeeklyUsage(
                    iso_week=week,
                    flow_credits_used=int(raw.get("flow_credits_used", 0)),
                    colab_cu_used=float(raw.get("colab_cu_used", 0.0)),
                    pro_research_sessions=int(raw.get("pro_research_sessions", 0)),
                    videos_built=int(raw.get("videos_built", 0)),
                    veo_clips_used=int(raw.get("veo_clips_used", 0)),
                )
        except Exception:
            pass
    return WeeklyUsage(iso_week=week)


def save_weekly_usage(usage: WeeklyUsage, config: Config) -> Path:
    path = _budget_file(config)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(asdict(usage), indent=2, ensure_ascii=False), encoding="utf-8")
    return path


def estimate_plan_cost(
    hero_veo_clips: int,
    nano_banana_images: int = 0,
    use_colab_gpu: bool = False,
    colab_gpu_tier: str = "T4",
) -> dict[str, float | int]:
    """Estimate Flow credits and Colab Compute Units for a planned video."""
    flow_credits = (
        hero_veo_clips * VEO_31_LITE_CREDITS_PER_CLIP
        + nano_banana_images * NANO_BANANA_CREDITS_PER_IMAGE
    )
    colab_cu = (
        (COLAB_L4_CU_PER_VIDEO if colab_gpu_tier.upper() == "L4" else COLAB_T4_CU_PER_VIDEO)
        if use_colab_gpu
        else 0.0
    )
    return {
        "flow_credits": flow_credits,
        "colab_cu": round(colab_cu, 2),
        "veo_clips": hero_veo_clips,
    }


def record_video_usage(
    config: Config,
    veo_clips_used: int = 0,
    nano_banana_images: int = 0,
    colab_cu_used: float = 0.0,
    pro_research_sessions: int = 0,
    today: datetime.date | None = None,
) -> WeeklyUsage:
    """Persist actual weekly consumption after planning or building a video."""
    usage = load_weekly_usage(config, today=today)
    usage.flow_credits_used += (
        veo_clips_used * VEO_31_LITE_CREDITS_PER_CLIP
        + nano_banana_images * NANO_BANANA_CREDITS_PER_IMAGE
    )
    usage.veo_clips_used += veo_clips_used
    usage.colab_cu_used = round(usage.colab_cu_used + colab_cu_used, 2)
    usage.pro_research_sessions += pro_research_sessions
    usage.videos_built += 1
    save_weekly_usage(usage, config)
    return usage


def check_budget_health(config: Config, today: datetime.date | None = None) -> dict[str, object]:
    """Evaluate remaining weekly Google AI Pro headroom and recommend safe mode."""
    usage = load_weekly_usage(config, today=today)
    flow_pct = (usage.flow_credits_used / max(1, config.weekly_flow_credits_cap)) * 100.0
    colab_pct = (usage.colab_cu_used / max(0.1, config.weekly_colab_cu_cap)) * 100.0
    pro_pct = (usage.pro_research_sessions / max(1, config.weekly_pro_sessions_cap)) * 100.0

    warnings: list[str] = []
    if flow_pct >= 80:
        warnings.append(
            f"Flow/Veo al {flow_pct:.0f}% del tope semanal ({usage.flow_credits_used}/{config.weekly_flow_credits_cap}): "
            "usa solo los 50 créditos diarios gratuitos o cambia a Colab GPU / imágenes estáticas."
        )
    if colab_pct >= 80:
        warnings.append(
            f"Colab Pro al {colab_pct:.0f}% del tope semanal ({usage.colab_cu_used}/{config.weekly_colab_cu_cap} CU): "
            "cambia a GPU T4 o modo auto_cloud hasta el lunes."
        )
    if pro_pct >= 80:
        warnings.append(
            f"Sesiones Gemini Pro/Deep Research al {pro_pct:.0f}% ({usage.pro_research_sessions}/{config.weekly_pro_sessions_cap}): "
            "usa Gemini Flash o Groq para borradores."
        )

    if flow_pct < 80:
        recommended = "studio_hybrid (2-3 clips Veo 3.1 Lite + Colab/Imágenes)"
    elif colab_pct < 80:
        recommended = "colab_gpu (FLUX + Ken Burns / Depth 2.5D sin gastar créditos Flow)"
    else:
        recommended = "auto_cloud (Groq/Gemini Flash + Pixabay/Wikimedia/Cloudflare)"

    return {
        "usage": usage,
        "flow_pct": round(flow_pct, 1),
        "colab_pct": round(colab_pct, 1),
        "pro_pct": round(pro_pct, 1),
        "warnings": warnings,
        "recommended_mode": recommended,
    }


def format_budget_report(config: Config, today: datetime.date | None = None) -> str:
    """Return a readable summary of weekly Google AI Pro budget usage."""
    info = check_budget_health(config, today=today)
    u: WeeklyUsage = info["usage"]  # type: ignore[assignment]
    lines = [
        f"📊 Presupuesto Semanal Google AI Pro ({u.iso_week})",
        f"• Google Flow / Veo: {u.flow_credits_used}/{config.weekly_flow_credits_cap} créditos ({info['flow_pct']}%) · {u.veo_clips_used} clips Veo",
        f"• Google Colab GPU:  {u.colab_cu_used}/{config.weekly_colab_cu_cap} CU ({info['colab_pct']}%)",
        f"• Deep Research/Pro: {u.pro_research_sessions}/{config.weekly_pro_sessions_cap} sesiones ({info['pro_pct']}%)",
        f"• Videos producidos: {u.videos_built}",
        f"• Modo recomendado:  {info['recommended_mode']}",
    ]
    for w in info["warnings"]:  # type: ignore[union-attr]
        lines.append(f"⚠️ {w}")
    return "\n".join(lines)
