"""Atlas / Expediente visual engine: dark cartographic maps, PiP archival cards, and summary boards."""

from __future__ import annotations

import io
import json
import math
import re
import textwrap
import unicodedata
from pathlib import Path
from typing import Any

import requests
from PIL import Image, ImageDraw, ImageFilter, ImageFont, ImageOps

from .config import Config

USER_AGENT = "DocumentAIBot/2.1 (atlas documentary cartography pipeline)"

FONT_BOLD_CANDIDATES = [
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    "C:/Windows/Fonts/arialbd.ttf",
    "C:/Windows/Fonts/segoeuib.ttf",
]
FONT_REG_CANDIDATES = [
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    "C:/Windows/Fonts/arial.ttf",
    "C:/Windows/Fonts/segoeui.ttf",
]


def _load_font(size: int, bold: bool = True) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    candidates = FONT_BOLD_CANDIDATES if bold else FONT_REG_CANDIDATES
    for path in candidates:
        if Path(path).exists():
            try:
                return ImageFont.truetype(path, size)
            except Exception:
                continue
    return ImageFont.load_default()


_COUNTRY_ALIASES_ISO: dict[str, str] = {
    "reino unido": "GB", "inglaterra": "GB", "escocia": "GB", "gales": "GB",
    "uk": "GB", "united kingdom": "GB", "great britain": "GB", "cumbria": "GB",
    "estados unidos": "US", "ee uu": "US", "eeuu": "US", "usa": "US", "united states": "US",
    "mexico": "MX", "rusia": "RU", "francia": "FR", "espana": "ES", "alemania": "DE",
    "italia": "IT", "japon": "JP", "brasil": "BR", "argentina": "AR", "peru": "PE",
    "colombia": "CO", "chile": "CL", "camerun": "CM", "egipto": "EG", "grecia": "GR",
    "china": "CN", "india": "IN", "australia": "AU", "canada": "CA", "irlanda": "IE",
    "suiza": "CH", "noruega": "NO", "suecia": "SE", "islandia": "IS", "turquia": "TR",
    "polonia": "PL", "ucrania": "UA", "bolivia": "BO", "guatemala": "GT", "cuba": "CU",
    "puerto rico": "PR", "venezuela": "VE", "ecuador": "EC", "uruguay": "UY",
    "paraguay": "PY", "portugal": "PT", "paises bajos": "NL", "holanda": "NL",
    "belgica": "BE", "austria": "AT", "rumania": "RO", "sudafrica": "ZA",
    "marruecos": "MA", "nueva zelanda": "NZ", "corea del sur": "KR", "corea del norte": "KP",
    "nigeria": "NG", "kenia": "KE", "kenya": "KE", "etiopia": "ET", "ghana": "GH",
    "argelia": "DZ", "libia": "LY", "arabia saudita": "SA", "iran": "IR", "irak": "IQ",
    "iraq": "IQ", "israel": "IL", "jordania": "JO", "siria": "SY", "filipinas": "PH",
    "indonesia": "ID", "tailandia": "TH", "vietnam": "VN", "dinamarca": "DK",
    "finlandia": "FI", "republica checa": "CZ", "hungria": "HU", "croacia": "HR",
    "serbia": "RS", "bulgaria": "BG", "costa rica": "CR", "panama": "PA",
    "honduras": "HN", "el salvador": "SV", "nicaragua": "NI", "republica dominicana": "DO",
    "haiti": "HT", "jamaica": "JM",
}

_NON_COUNTRY_REGION_TERMS: tuple[str, ...] = (
    "escandinavia", "scandinavia", "mesopotamia", "atlantida", "atlantis",
    "olimpo", "olympus", "valhalla", "asgard", "midgard", "yggdrasil",
    "xibalba", "inframundo", "el dorado", "hiperborea", "hyperborea",
    "lemuria", "epoca vikinga", "mundo antiguo", "medio oriente",
    "europa medieval", "europa del norte", "norte de europa",
)


def _clean_place_query_for_geocoding(raw: str) -> str:
    """Strip historical era/time clauses (e.g. ', época vikinga', ', siglo XIII', ', 1951') from map queries."""
    text = (raw or "").strip()
    if not text:
        return ""
    parts = [p.strip() for p in text.split(",") if p.strip()]
    kept: list[str] = []
    era_pat = re.compile(
        r"^(epoca|era|siglo|ano|anos|a\.?\s*c\.?|d\.?\s*c\.?|antigua|antiguo|medieval|vikinga|vikingo|prehispanica|prehispanico|colonial|\d{3,4}(\s*[-–]\s*\d{2,4})?)\b"
    )
    for part in parts:
        norm_p = _norm_ascii(part).strip()
        if not norm_p:
            continue
        if era_pat.match(norm_p):
            continue
        kept.append(part)
    cleaned = ", ".join(kept) if kept else text
    cleaned = re.sub(r"\s+", " ", cleaned).strip(" ,.-:;/")
    return cleaned


def _smart_truncate(text: str, max_chars: int = 32) -> str:
    """Truncate text cleanly on a word boundary so words like 'VIKINGA' are never chopped mid-word."""
    clean = re.sub(r"\s+", " ", (text or "").strip()).strip(" ,.-:;/")
    if len(clean) <= max_chars:
        return clean
    cut = clean[:max_chars].rstrip()
    if max_chars < len(clean) and clean[max_chars].isalnum() and " " in cut:
        cut = cut.rsplit(" ", 1)[0]
    return cut.strip(" ,.-:;/")


def _is_non_country_region(text: str, base_dir: Path) -> bool:
    """Return True for mythic or multi-country regions (e.g. Scandinavia, Asgard) with no single country border."""
    if _lookup_country_iso_from_text(text, base_dir):
        return False
    norm = re.sub(r"[^a-z0-9]+", " ", _norm_ascii(text or "")).strip()
    if not norm:
        return False
    return any(re.search(rf"\b{re.escape(term)}\b", norm) for term in _NON_COUNTRY_REGION_TERMS)


def _lookup_country_iso_from_text(text: str, base_dir: Path) -> str:
    """Resolve an ISO-2 country code offline from Spanish/English country or region text."""
    norm = re.sub(r"[^a-z0-9]+", " ", _norm_ascii(text or "")).strip()
    if not norm:
        return ""
    for name in sorted(_COUNTRY_ALIASES_ISO, key=len, reverse=True):
        if re.search(rf"\b{re.escape(name)}\b", norm):
            return _COUNTRY_ALIASES_ISO[name]

    fc = _load_country_geojson(base_dir)
    for feat in fc.get("features") or []:
        props = feat.get("properties") or {}
        iso = str(props.get("ISO_A2_EH") or props.get("ISO_A2") or "").strip().upper()
        if not iso or iso == "-99":
            continue
        for key in ("NAME_ES", "NAME", "ADMIN"):
            val = re.sub(r"[^a-z0-9]+", " ", _norm_ascii(str(props.get(key) or ""))).strip()
            if len(val) >= 4 and re.search(rf"\b{re.escape(val)}\b", norm):
                return iso
    return ""


def _geocode_photon(query: str) -> dict[str, Any] | None:
    """Backup free geocoder (Komoot Photon) used when Nominatim misses or rate-limits shared CI IPs."""
    q = (query or "").strip()
    if not q:
        return None
    try:
        resp = requests.get(
            "https://photon.komoot.io/api",
            headers={"User-Agent": USER_AGENT},
            params={"q": q, "limit": 1},
            timeout=8,
        )
        if not resp.ok:
            return None
        feats = resp.json().get("features") or []
        if not feats:
            return None
        f0 = feats[0]
        coords = (f0.get("geometry") or {}).get("coordinates") or []
        if len(coords) < 2:
            return None
        lon, lat = float(coords[0]), float(coords[1])
        props = f0.get("properties") or {}
        ext = props.get("extent") or []
        span = 0.5
        if len(ext) == 4:
            try:
                span = max(abs(float(ext[2]) - float(ext[0])), abs(float(ext[3]) - float(ext[1])))
            except Exception:
                span = 0.5
        return {
            "lat": lat,
            "lon": lon,
            "span": span,
            "ptype": str(props.get("osm_value") or props.get("type") or "").lower(),
            "country_code": str(props.get("countrycode") or "").strip().upper(),
            "country_name": str(props.get("country") or "").strip(),
        }
    except Exception:
        return None


def _geocode_nominatim(query: str, country_code: str = "") -> dict[str, Any] | None:
    try:
        params: dict[str, Any] = {"q": query, "format": "json", "limit": 1, "addressdetails": 1}
        if country_code:
            params["countrycodes"] = country_code.strip().lower()
        resp = requests.get(
            "https://nominatim.openstreetmap.org/search",
            headers={"User-Agent": USER_AGENT, "Accept-Language": "en,es"},
            params=params,
            timeout=10,
        )
        if not resp.ok:
            return None
        hits = resp.json()
        if not hits:
            return None
        h0 = hits[0]
        lat = float(h0["lat"])
        lon = float(h0["lon"])
        bbox = h0.get("boundingbox") or []
        span = 0.5
        if len(bbox) == 4:
            try:
                span = max(
                    abs(float(bbox[1]) - float(bbox[0])),
                    abs(float(bbox[3]) - float(bbox[2])),
                )
            except Exception:
                span = 0.5
        ptype = str(h0.get("addresstype") or h0.get("type") or "").lower()
        addr = h0.get("address") or {}
        return {
            "lat": lat,
            "lon": lon,
            "span": span,
            "ptype": ptype,
            "country_code": str(addr.get("country_code") or "").strip().upper(),
            "country_name": str(addr.get("country") or "").strip(),
        }
    except Exception:
        return None


def geocode_location_full(place_query: str, expected_country_code: str = "") -> dict[str, Any] | None:
    """Resolve a place name via progressive Nominatim + Photon cascade, enforcing expected country when known."""
    query = _clean_place_query_for_geocoding(place_query)
    if not query:
        return None
    parts = [p.strip() for p in query.split(",") if p.strip()]
    candidates: list[str] = [query]
    if len(parts) >= 2:
        tail = ", ".join(parts[1:])
        if tail not in candidates:
            candidates.append(tail)
        if parts[-1] not in candidates:
            candidates.append(parts[-1])

    exp_cc = (expected_country_code or "").strip().upper()
    for cand in candidates:
        hit = _geocode_nominatim(cand, country_code=exp_cc)
        if hit is not None:
            hit_cc = str(hit.get("country_code") or "").strip().upper()
            if not exp_cc or not hit_cc or hit_cc == exp_cc:
                return hit
        hit = _geocode_photon(cand)
        if hit is not None:
            hit_cc = str(hit.get("country_code") or "").strip().upper()
            if not exp_cc or not hit_cc or hit_cc == exp_cc:
                return hit
    return None


def geocode_location_details(place_query: str) -> tuple[float, float, float, str] | None:
    """Resolve a place name into (lat, lon, bbox_span_deg, place_type) via OpenStreetMap Nominatim."""
    info = geocode_location_full(place_query)
    if info is None:
        return None
    return float(info["lat"]), float(info["lon"]), float(info["span"]), str(info["ptype"])


def geocode_location(place_query: str) -> tuple[float, float] | None:
    """Resolve a place name into (lat, lon) via free OpenStreetMap Nominatim."""
    det = geocode_location_details(place_query)
    return (det[0], det[1]) if det is not None else None


def _select_atlas_zooms(bbox_span_deg: float, place_type: str, is_long: bool) -> tuple[int, int]:
    """Choose (macro_zoom, detail_zoom) from real feature size so islands & towns never vanish in empty water."""
    macro_z = 4
    pinpoint_types = {"island", "islet", "lighthouse", "peak", "volcano", "attraction", "monument", "building", "ruins"}
    if bbox_span_deg <= 0.09 or place_type in pinpoint_types:
        detail_z = 13
    elif bbox_span_deg <= 0.45:
        detail_z = 10
    elif bbox_span_deg <= 1.80:
        detail_z = 8
    else:
        detail_z = 6 if not is_long else 5
    return macro_z, detail_z


def _latlon_to_tile_xy(lat: float, lon: float, zoom: int) -> tuple[float, float]:
    lat_rad = math.radians(max(-85.0, min(85.0, lat)))
    n = 2.0 ** zoom
    x = (lon + 180.0) / 360.0 * n
    y = (1.0 - math.asinh(math.tan(lat_rad)) / math.pi) / 2.0 * n
    return x, y


def _grade_physical_relief_to_carto_dark(tile_canvas: Image.Image) -> Image.Image:
    """Color-grade Esri World_Physical_Map 3D relief into dark CartoVerso emerald/teal style."""
    rgb = tile_canvas.convert("RGB")
    r_ch, g_ch, b_ch = rgb.split()
    r_px = r_ch.load()
    g_px = g_ch.load()
    b_px = b_ch.load()
    w, h = rgb.size
    out = Image.new("RGB", (w, h))
    o_px = out.load()
    for y in range(h):
        for x in range(w):
            r, g, b = r_px[x, y], g_px[x, y], b_px[x, y]
            if b > r + 14 and b > g + 4:
                # Ocean bathymetry -> deep midnight teal
                depth = b / 255.0
                o_px[x, y] = (
                    int(6 + 10 * depth),
                    int(24 + 34 * depth),
                    int(38 + 46 * depth),
                )
            else:
                # Land topographic relief -> moody dark emerald with mountain highlights
                lum = (0.3 * r + 0.59 * g + 0.11 * b) / 255.0
                o_px[x, y] = (
                    int(14 + 38 * lum),
                    int(40 + 68 * lum),
                    int(28 + 42 * lum),
                )
    return out


def _grade_dark_gray_to_carto_dark(tile_canvas: Image.Image) -> Image.Image:
    """Remap Esri World_Dark_Gray_Base luminance into emerald land & deep-teal ocean."""
    gray = tile_canvas.convert("L")
    r_lut, g_lut, b_lut = [], [], []
    for v in range(256):
        if v <= 42:
            t = v / 42.0
            r_lut.append(int(7 + 10 * t))
            g_lut.append(int(26 + 26 * t))
            b_lut.append(int(42 + 30 * t))
        else:
            t = min(1.0, (v - 42) / 140.0)
            r_lut.append(int(22 + 36 * t))
            g_lut.append(int(58 + 48 * t))
            b_lut.append(int(44 + 32 * t))
    return Image.merge("RGB", (gray.point(r_lut), gray.point(g_lut), gray.point(b_lut)))


def _grade_satellite_to_carto_dark(tile_canvas: Image.Image) -> Image.Image:
    """Fast C-level Pillow LUT grade of Esri World_Imagery into moody CartoVerso documentary tones."""
    rgb = tile_canvas.convert("RGB")
    r_ch, g_ch, b_ch = rgb.split()
    # Deepen darks and slightly cool ocean shadows while keeping land & surf crisp (also tones down polar glare)
    r_out = r_ch.point([min(210, int(8 + (v / 255.0) ** 1.08 * 192)) for v in range(256)])
    g_out = g_ch.point([min(225, int(18 + (v / 255.0) ** 1.04 * 204)) for v in range(256)])
    b_out = b_ch.point([min(220, int(28 + (v / 255.0) ** 1.06 * 188)) for v in range(256)])
    return Image.merge("RGB", (r_out, g_out, b_out))


def _overlay_reference_borders(
    canvas: Image.Image,
    lat: float,
    lon: float,
    width: int,
    height: int,
    target_pin_x: int,
    target_pin_y: int,
    zoom: int,
) -> Image.Image:
    """Composite crisp real Esri country/coastline borders & place labels on top of the map plate."""
    if zoom > 13:
        return canvas
    fx, fy = _latlon_to_tile_xy(lat, lon, zoom)
    n = 1 << zoom
    render_tile = 512
    origin_x = fx * render_tile - target_pin_x
    origin_y = fy * render_tile - target_pin_y
    tx_min = int(math.floor(origin_x / render_tile))
    tx_max = int(math.floor((origin_x + width) / render_tile))
    ty_min = max(0, int(math.floor(origin_y / render_tile)))
    ty_max = min(n - 1, int(math.floor((origin_y + height) / render_tile)))

    ref_layer = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    fetched = 0
    tpl = "https://server.arcgisonline.com/ArcGIS/rest/services/Reference/World_Boundaries_and_Places/MapServer/tile/{z}/{y}/{x}"
    for ty in range(ty_min, ty_max + 1):
        for tx in range(tx_min, tx_max + 1):
            try:
                resp = requests.get(tpl.format(z=zoom, y=ty, x=tx % n), headers={"User-Agent": USER_AGENT}, timeout=8)
                if resp.ok and "image/" in resp.headers.get("Content-Type", ""):
                    rt = Image.open(io.BytesIO(resp.content)).convert("RGBA")
                    if rt.size != (render_tile, render_tile):
                        rt = rt.resize((render_tile, render_tile), Image.Resampling.LANCZOS)
                    # Soften alpha slightly so map labels & borders blend naturally
                    r_c, g_c, b_c, a_c = rt.split()
                    a_c = a_c.point(lambda a: int(a * 0.82))
                    rt = Image.merge("RGBA", (r_c, g_c, b_c, a_c))
                    px = int(round(tx * render_tile - origin_x))
                    py = int(round(ty * render_tile - origin_y))
                    ref_layer.paste(rt, (px, py), rt)
                    fetched += 1
            except Exception:
                continue
    if fetched == 0:
        return canvas
    return Image.alpha_composite(canvas.convert("RGBA"), ref_layer).convert("RGB")


def _draw_tactical_graticule(canvas: Image.Image) -> Image.Image:
    """Add subtle cartographic lat/lon gridlines so even open-ocean charts show camera motion & scale."""
    rgba = canvas.convert("RGBA")
    grid = Image.new("RGBA", canvas.size, (0, 0, 0, 0))
    gd = ImageDraw.Draw(grid)
    w, h = canvas.size
    step = max(120, min(w, h) // 7)
    for gx in range(step, w, step):
        gd.line([(gx, 0), (gx, h)], fill=(120, 210, 255, 24), width=1)
    for gy in range(step, h, step):
        gd.line([(0, gy), (w, gy)], fill=(120, 210, 255, 24), width=1)
    return Image.alpha_composite(rgba, grid).convert("RGB")


def _fetch_viewport_map(
    lat: float,
    lon: float,
    width: int,
    height: int,
    target_pin_x: int,
    target_pin_y: int,
    zoom: int = 6,
    with_borders: bool = True,
) -> Image.Image | None:
    """Fetch exact zero-watermark Esri satellite/relief tiles covering viewport with (lat, lon) at target pin."""
    fx, fy = _latlon_to_tile_xy(lat, lon, zoom)
    n = 1 << zoom
    render_tile = 512  # Crisp 2x Lanczos upscale

    world_pin_x = fx * render_tile
    world_pin_y = fy * render_tile
    origin_x = world_pin_x - target_pin_x
    origin_y = world_pin_y - target_pin_y

    tx_min = int(math.floor(origin_x / render_tile))
    tx_max = int(math.floor((origin_x + width) / render_tile))
    ty_min = max(0, int(math.floor(origin_y / render_tile)))
    ty_max = min(n - 1, int(math.floor((origin_y + height) / render_tile)))

    # At zoom >= 8, World_Physical_Map serves blank placeholder tiles; prioritize real World_Imagery satellite!
    if zoom >= 8:
        tile_sources = [
            (
                "https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}",
                _grade_satellite_to_carto_dark,
            ),
            (
                "https://server.arcgisonline.com/ArcGIS/rest/services/Canvas/World_Dark_Gray_Base/MapServer/tile/{z}/{y}/{x}",
                _grade_dark_gray_to_carto_dark,
            ),
        ]
    else:
        tile_sources = [
            (
                "https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}",
                _grade_satellite_to_carto_dark,
            ),
            (
                "https://server.arcgisonline.com/ArcGIS/rest/services/World_Physical_Map/MapServer/tile/{z}/{y}/{x}",
                _grade_physical_relief_to_carto_dark,
            ),
            (
                "https://server.arcgisonline.com/ArcGIS/rest/services/Canvas/World_Dark_Gray_Base/MapServer/tile/{z}/{y}/{x}",
                _grade_dark_gray_to_carto_dark,
            ),
        ]

    for template, grader in tile_sources:
        canvas = Image.new("RGB", (width, height), (10, 32, 48))
        fetched = 0
        total = max(1, (tx_max - tx_min + 1) * (ty_max - ty_min + 1))
        for ty in range(ty_min, ty_max + 1):
            for tx in range(tx_min, tx_max + 1):
                url = template.format(z=zoom, y=ty, x=tx % n)
                try:
                    resp = requests.get(url, headers={"User-Agent": USER_AGENT}, timeout=10)
                    min_bytes = 2600 if "World_Physical_Map" in template and zoom >= 8 else 600
                    if resp.ok and "image/" in resp.headers.get("Content-Type", "") and len(resp.content) > min_bytes:
                        tile = Image.open(io.BytesIO(resp.content)).convert("RGB")
                        tile = grader(tile)
                        if tile.size != (render_tile, render_tile):
                            tile = tile.resize((render_tile, render_tile), Image.Resampling.LANCZOS)
                        paste_x = int(round(tx * render_tile - origin_x))
                        paste_y = int(round(ty * render_tile - origin_y))
                        canvas.paste(tile, (paste_x, paste_y))
                        fetched += 1
                except Exception:
                    continue
        if fetched >= max(1, total // 2):
            if with_borders:
                canvas = _overlay_reference_borders(canvas, lat, lon, width, height, target_pin_x, target_pin_y, zoom)
            return _draw_tactical_graticule(canvas)

    return None


def _render_vector_fallback_map(width: int, height: int) -> Image.Image:
    """Clean dark topographic cartography canvas when offline or ungeocoded."""
    canvas = Image.new("RGB", (width, height), (9, 32, 48))
    draw = ImageDraw.Draw(canvas)
    for y in range(height):
        f = y / max(1, height)
        col = (int(8 + 8 * f), int(28 + 18 * f), int(44 + 14 * f))
        draw.line([(0, y), (width, y)], fill=col)

    # Stylized organic landmass silhouette
    cx, cy = int(width * 0.42), int(height * 0.44)
    rx, ry = int(width * 0.36), int(height * 0.28)
    pts: list[tuple[int, int]] = []
    for deg in range(0, 360, 12):
        rad = math.radians(deg)
        wobble = 1.0 + 0.14 * math.sin(rad * 3.0 + 0.7) + 0.08 * math.cos(rad * 5.0)
        pts.append((int(cx + math.cos(rad) * rx * wobble), int(cy + math.sin(rad) * ry * wobble)))
    draw.polygon(pts, fill=(24, 62, 46), outline=(56, 114, 92))

    # Subtle lat/lon graticule grid
    step = max(90, min(width, height) // 9)
    for gx in range(step, width, step):
        draw.line([(gx, 0), (gx, height)], fill=(22, 54, 68), width=1)
    for gy in range(step, height, step):
        draw.line([(0, gy), (width, gy)], fill=(22, 54, 68), width=1)
    return canvas


def _apply_vignette(img: Image.Image) -> Image.Image:
    w, h = img.size
    rgba = img.convert("RGBA")
    overlay = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    od = ImageDraw.Draw(overlay)
    # Dark top & bottom readability gradients
    top_h = int(h * 0.24)
    for y in range(top_h):
        alpha = int(150 * (1.0 - y / max(1, top_h)))
        od.line([(0, y), (w, y)], fill=(4, 10, 18, alpha))
    bot_h = int(h * 0.28)
    for y in range(h - bot_h, h):
        alpha = int(165 * ((y - (h - bot_h)) / max(1, bot_h)))
        od.line([(0, y), (w, y)], fill=(4, 10, 18, alpha))
    return Image.alpha_composite(rgba, overlay).convert("RGB")


def build_atlas_dual_plates(
    place_query: str,
    macro_out_path: Path,
    detail_out_path: Path,
    config: Config,
    allow_network: bool = True,
) -> tuple[Path, Path, tuple[float, float] | None, float, float, int, int]:
    """Export BOTH a Continental Macro Plate and a High-Res Satellite Detail Plate for Remotion zoom-through."""
    w, h = config.width, config.height
    pin_x_pct = 0.24 if config.is_long else 0.50
    pin_y_pct = 0.55 if config.is_long else 0.24
    pin_x = int(w * pin_x_pct)
    pin_y = int(h * pin_y_pct)

    geo = geocode_location_details(place_query) if allow_network else None
    coords: tuple[float, float] | None = None
    macro_z, detail_z = (3 if config.is_long else 4), (6 if not config.is_long else 5)
    macro_img: Image.Image | None = None
    detail_img: Image.Image | None = None

    if geo is not None and allow_network:
        lat, lon, span, ptype = geo
        coords = (lat, lon)
        macro_z, detail_z = _select_atlas_zooms(span, ptype, config.is_long)
        macro_img = _fetch_viewport_map(lat, lon, w, h, pin_x, pin_y, zoom=macro_z, with_borders=True)
        detail_img = _fetch_viewport_map(lat, lon, w, h, pin_x, pin_y, zoom=detail_z, with_borders=True)
        if detail_img is None and detail_z > 8:
            detail_z = 8
            detail_img = _fetch_viewport_map(lat, lon, w, h, pin_x, pin_y, zoom=detail_z, with_borders=True)

    if macro_img is None:
        macro_img = _render_vector_fallback_map(w, h)
    if detail_img is None:
        detail_img = macro_img.copy()

    macro_out_path.parent.mkdir(parents=True, exist_ok=True)
    detail_out_path.parent.mkdir(parents=True, exist_ok=True)
    macro_img.convert("RGB").save(macro_out_path, quality=95)
    detail_img.convert("RGB").save(detail_out_path, quality=95)
    return macro_out_path, detail_out_path, coords, pin_x_pct, pin_y_pct, macro_z, detail_z


def build_atlas_map_plate(
    place_query: str,
    out_path: Path,
    config: Config,
    allow_network: bool = True,
) -> tuple[Path, tuple[float, float] | None, float, float]:
    """Export a clean, pin-free high-res satellite/relief map plate + pin anchor."""
    w, h = config.width, config.height
    pin_x_pct = 0.24 if config.is_long else 0.50
    pin_y_pct = 0.55 if config.is_long else 0.23
    pin_x = int(w * pin_x_pct)
    pin_y = int(h * pin_y_pct)

    geo = geocode_location_details(place_query) if allow_network else None
    coords: tuple[float, float] | None = None
    map_img: Image.Image | None = None
    if geo is not None and allow_network:
        lat, lon, span, ptype = geo
        coords = (lat, lon)
        _, detail_z = _select_atlas_zooms(span, ptype, config.is_long)
        map_img = _fetch_viewport_map(lat, lon, w, h, pin_x, pin_y, zoom=detail_z, with_borders=True)
    if map_img is None:
        map_img = _render_vector_fallback_map(w, h)

    out_path.parent.mkdir(parents=True, exist_ok=True)
    map_img.convert("RGB").save(out_path, quality=95)
    return out_path, coords, pin_x_pct, pin_y_pct


def build_atlas_map_background(
    place_query: str,
    location_label: str,
    out_path: Path,
    config: Config,
    allow_network: bool = True,
) -> Path:
    """Build a crisp dark cartographic map background with glowing amber locator pin."""
    w, h = config.width, config.height
    geo = geocode_location_details(place_query) if allow_network else None
    coords = (geo[0], geo[1]) if geo is not None else None
    pin_x = int(w * (0.24 if config.is_long else 0.50))
    pin_y = int(h * (0.55 if config.is_long else 0.23))

    map_img: Image.Image | None = None
    if geo is not None and allow_network:
        lat, lon, span, ptype = geo
        _, detail_z = _select_atlas_zooms(span, ptype, config.is_long)
        map_img = _fetch_viewport_map(lat, lon, w, h, pin_x, pin_y, zoom=detail_z, with_borders=True)

    if map_img is None:
        map_img = _render_vector_fallback_map(w, h)

    map_img = _apply_vignette(map_img)
    rgba = map_img.convert("RGBA")
    glow = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    gd = ImageDraw.Draw(glow)

    # Glowing CartoVerso amber/gold beacon at location
    for radius, alpha in ((54, 40), (34, 80), (19, 140)):
        gd.ellipse(
            [pin_x - radius, pin_y - radius, pin_x + radius, pin_y + radius],
            fill=(255, 196, 54, alpha),
        )
    gd.ellipse([pin_x - 10, pin_y - 10, pin_x + 10, pin_y + 10], fill=(255, 224, 102, 255), outline=(255, 255, 255, 255), width=2)
    # Subtle coordinate crosshair lines
    gd.line([(pin_x - 36, pin_y), (pin_x - 14, pin_y)], fill=(255, 212, 71, 175), width=2)
    gd.line([(pin_x + 14, pin_y), (pin_x + 36, pin_y)], fill=(255, 212, 71, 175), width=2)
    gd.line([(pin_x, pin_y - 36), (pin_x, pin_y - 14)], fill=(255, 212, 71, 175), width=2)
    gd.line([(pin_x, pin_y + 14), (pin_x, pin_y + 36)], fill=(255, 212, 71, 175), width=2)

    # Floating location pill safely clear of the PiP card
    coord_txt = (
        f"{abs(coords[0]):.1f}°{'N' if coords[0] >= 0 else 'S'} · "
        f"{abs(coords[1]):.1f}°{'E' if coords[1] >= 0 else 'W'}"
        if coords is not None
        else "ARCHIVO GEOGRÁFICO"
    )
    pill_text = f"{(location_label or place_query).upper()[:30]}  |  {coord_txt}"
    p_font = _load_font(22 if config.is_long else 24, bold=True)
    bbox = gd.textbbox((0, 0), pill_text, font=p_font)
    pw_box = (bbox[2] - bbox[0]) + 28
    ph_box = (bbox[3] - bbox[1]) + 16
    max_right = int(w * 0.47) if config.is_long else (w - 32)
    px = max(32, min(max_right - pw_box, pin_x - pw_box // 2))
    py = min(h - ph_box - 32, pin_y + 34)
    gd.rounded_rectangle(
        [px, py, px + pw_box, py + ph_box],
        radius=8,
        fill=(10, 22, 36, 215),
        outline=(255, 212, 71, 210),
        width=2,
    )
    gd.text((px + 14, py + 7 - bbox[1]), pill_text, font=p_font, fill=(255, 236, 170, 255))

    final = Image.alpha_composite(rgba, glow).convert("RGB")
    out_path.parent.mkdir(parents=True, exist_ok=True)
    final.save(out_path, quality=95)
    return out_path


def _draw_chapter_header(
    canvas: Image.Image,
    headline: str,
    subtitle: str,
    config: Config,
) -> Image.Image:
    """Draw CartoVerso-style top-left yellow accent bar + bold title + white subtitle."""
    w, h = canvas.size
    rgba = canvas.convert("RGBA")
    layer = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    draw = ImageDraw.Draw(layer)

    x0 = 76 if config.is_long else 62
    y0 = 54 if config.is_long else 92
    head_font = _load_font(52 if config.is_long else 46, bold=True)
    sub_font = _load_font(32 if config.is_long else 30, bold=True)

    # Signature yellow accent bar above title
    draw.rectangle([x0, y0, x0 + (92 if config.is_long else 84), y0 + 7], fill=(255, 212, 71, 255))

    head_clean = (headline or "EXPEDIENTE").upper()[:28]
    hy = y0 + 18
    draw.text((x0 + 3, hy + 3), head_clean, font=head_font, fill=(0, 0, 0, 220))
    draw.text((x0, hy), head_clean, font=head_font, fill=(255, 212, 71, 255))

    if subtitle:
        sub_lines = textwrap.wrap(subtitle.strip(), width=34 if config.is_long else 30)[:2]
        sy = hy + (60 if config.is_long else 54)
        for line in sub_lines:
            draw.text((x0 + 2, sy + 2), line, font=sub_font, fill=(0, 0, 0, 220))
            draw.text((x0, sy), line, font=sub_font, fill=(248, 250, 252, 255))
            sy += 38

    return Image.alpha_composite(rgba, layer).convert("RGB")


def compose_atlas_scene_frame(
    map_bg_path: Path,
    photo_path: Path,
    headline: str,
    subtitle: str,
    photo_caption: str,
    out_path: Path,
    config: Config,
) -> Path:
    """Compose a CartoVerso-style documentary frame: dark map + top-left header + PiP card."""
    w, h = config.width, config.height
    with Image.open(map_bg_path) as m_im:
        canvas = m_im.convert("RGB").resize((w, h), Image.Resampling.LANCZOS)

    canvas = _draw_chapter_header(canvas, headline, subtitle, config)
    rgba = canvas.convert("RGBA")

    if config.is_long:
        # 16:9: Right-side framed archival PiP card (map & pin stay visible on left)
        card_w, card_h = int(w * 0.45), int(h * 0.56)
        card_x = int(w * 0.50)
        card_y = int((h - card_h) * 0.50)
    else:
        # 9:16: PiP card below map pin/pill, leaving clear subtitle lane underneath
        card_w, card_h = int(w * 0.86), int(h * 0.34)
        card_x = (w - card_w) // 2
        card_y = int(h * 0.36)

    # Clean edge-to-edge archival photo inside the gold-bordered card (no bottom caption bar)
    photo_h = card_h

    # Soft drop shadow behind PiP card
    shadow = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    sd = ImageDraw.Draw(shadow)
    sd.rounded_rectangle(
        [card_x + 10, card_y + 12, card_x + card_w + 10, card_y + card_h + 12],
        radius=16,
        fill=(0, 0, 0, 165),
    )
    shadow = shadow.filter(ImageFilter.GaussianBlur(radius=14))
    rgba = Image.alpha_composite(rgba, shadow)

    # Fit archival/AI photo cleanly into card (no awkward stretching)
    with Image.open(photo_path) as p_im:
        fitted = ImageOps.fit(p_im.convert("RGB"), (card_w, photo_h), method=Image.Resampling.LANCZOS)

    card_layer = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    card_layer.paste(fitted.convert("RGBA"), (card_x, card_y))
    cd = ImageDraw.Draw(card_layer)

    # Crisp dark-gold archival frame border
    cd.rectangle(
        [card_x, card_y, card_x + card_w, card_y + card_h],
        outline=(255, 212, 71, 215),
        width=3,
    )

    final = Image.alpha_composite(rgba, card_layer).convert("RGB")
    out_path.parent.mkdir(parents=True, exist_ok=True)
    final.save(out_path, quality=95)
    return out_path


def compose_atlas_comparison_card(
    map_bg_path: Path,
    headline: str,
    comparativa: dict[str, str],
    out_path: Path,
    config: Config,
) -> Path:
    """Render a CartoVerso-style 2-box comparison summary board (Evidence vs Mystery)."""
    w, h = config.width, config.height
    with Image.open(map_bg_path) as m_im:
        base = m_im.convert("RGBA").resize((w, h), Image.Resampling.LANCZOS)

    dim = Image.new("RGBA", (w, h), (5, 12, 22, 145))
    canvas = Image.alpha_composite(base, dim).convert("RGB")
    canvas = _draw_chapter_header(canvas, headline or "BALANCE DEL CASO", "¿Evidencia o misterio abierto?", config)
    rgba = canvas.convert("RGBA")
    layer = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    draw = ImageDraw.Draw(layer)

    t_left = str(comparativa.get("titulo_izq", "EVIDENCIA DOCUMENTADA")).upper()[:26]
    b_left = str(comparativa.get("texto_izq", "Registros históricos y testimonios coincidentes."))[:110]
    t_right = str(comparativa.get("titulo_der", "INCÓGNITA ABIERTA")).upper()[:26]
    b_right = str(comparativa.get("texto_der", "Detalles clave que aún siguen sin explicación definitiva."))[:110]

    cards_spec = [
        (t_left, b_left, (56, 189, 248, 255)),   # Cyan documentary accent
        (t_right, b_right, (255, 212, 71, 255)),  # Gold mystery accent
    ]

    title_font = _load_font(36 if config.is_long else 36, bold=True)
    body_font = _load_font(32 if config.is_long else 34, bold=False)

    if config.is_long:
        cw, ch = int(w * 0.41), int(h * 0.42)
        gap = int(w * 0.04)
        start_x = (w - (cw * 2 + gap)) // 2
        y0 = int(h * 0.34)
        boxes = [(start_x, y0, cw, ch), (start_x + cw + gap, y0, cw, ch)]
        wrap_w = 27
    else:
        cw, ch = int(w * 0.86), int(h * 0.165)
        cx = (w - cw) // 2
        boxes = [(cx, int(h * 0.30), cw, ch), (cx, int(h * 0.495), cw, ch)]
        wrap_w = 28

    for (title_txt, body_txt, accent), (bx, by, bw, bh) in zip(cards_spec, boxes):
        draw.rounded_rectangle(
            [bx, by, bx + bw, by + bh],
            radius=18,
            fill=(10, 20, 34, 232),
            outline=accent,
            width=3,
        )
        draw.rectangle([bx + 26, by + 24, bx + 116, by + 31], fill=accent)
        draw.text((bx + 26, by + 44), title_txt, font=title_font, fill=accent)
        ty = by + 102
        for line in textwrap.wrap(body_txt, width=wrap_w)[:4]:
            draw.text((bx + 26, ty), line, font=body_font, fill=(240, 246, 252, 255))
            ty += 46

    final = Image.alpha_composite(rgba, layer).convert("RGB")
    out_path.parent.mkdir(parents=True, exist_ok=True)
    final.save(out_path, quality=95)
    return out_path


def _norm_ascii(text: str) -> str:
    decomposed = unicodedata.normalize("NFKD", text or "")
    return "".join(ch for ch in decomposed if not unicodedata.combining(ch)).lower()


_LOC_STOPWORDS = {
    "caso", "misterio", "leyenda", "historia", "pueblo", "ciudad", "region",
    "valle", "zona", "cerro", "monte", "rio", "lago", "isla", "siglo", "norte",
    "sur", "este", "oeste", "entre", "sobre", "desde", "hasta", "para", "como",
}


def _place_overlaps_used(candidate: str, used_locations: set[str]) -> bool:
    """Prevent duplicate maps for aliases of the same place (e.g., 'Coyame, Chihuahua' vs 'Coyame del Sotol')."""
    cand_key = _norm_ascii(candidate)
    if not cand_key:
        return True
    if cand_key in used_locations:
        return True
    cand_tokens = {t for t in re.findall(r"[a-z]{4,}", cand_key) if t not in _LOC_STOPWORDS}
    for prev in used_locations:
        prev_tokens = {t for t in re.findall(r"[a-z]{4,}", prev) if t not in _LOC_STOPWORDS}
        if cand_tokens and prev_tokens and (cand_tokens & prev_tokens):
            return True
    return False


def detect_scene_location_for_map(
    scene: dict[str, str],
    scene_idx: int,
    script_data: dict,
    used_locations: set[str],
    max_maps: int = 2,
) -> tuple[str, str] | None:
    """Detect whether a scene mentions a NEW distinct location warranting a contextual Atlas map."""
    if len(used_locations) >= max_maps:
        return None

    narr_norm = _norm_ascii(scene.get("narracion", ""))

    # 1. Explicit per-scene location emitted by script_gen (skip if alias of already-mapped location!)
    explicit_loc = str(scene.get("ubicacion_mapa", "")).strip()
    if explicit_loc and not _place_overlaps_used(explicit_loc, used_locations):
        clean_exp = _clean_place_query_for_geocoding(explicit_loc).upper() or explicit_loc.upper()
        return explicit_loc, _smart_truncate(clean_exp, 28)

    # 2. Match main case location tokens in scene narration (or fallback on Scene 2 / origin)
    main_place = str(script_data.get("ubicacion_lugar") or "").strip()
    raw_main_lbl = str(script_data.get("ubicacion_etiqueta") or main_place).strip()
    clean_main_lbl = _clean_place_query_for_geocoding(raw_main_lbl).upper() or raw_main_lbl.upper()
    main_label = _smart_truncate(clean_main_lbl, 28)
    if not main_place or _place_overlaps_used(main_place, used_locations):
        return None

    main_key = _norm_ascii(main_place)
    tokens = [
        t for t in re.findall(r"[a-z]{4,}", f"{main_key} {_norm_ascii(main_label)}")
        if t not in _LOC_STOPWORDS
    ]
    if any(re.search(rf"\b{re.escape(tok)}\b", narr_norm) for tok in tokens):
        return main_place, main_label

    if scene_idx == 1 and not used_locations:
        return main_place, main_label

    return None


_GEOJSON_CACHE: dict[str, dict[str, Any]] = {}


def _load_country_geojson(base_dir: Path) -> dict[str, Any]:
    """Load and cache compact Natural Earth 110m country borders GeoJSON."""
    path = base_dir / "assets" / "geo" / "countries_110m.geojson"
    key = str(path.resolve())
    if key in _GEOJSON_CACHE:
        return _GEOJSON_CACHE[key]
    if not path.exists():
        return {"type": "FeatureCollection", "features": []}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(data, dict):
            _GEOJSON_CACHE[key] = data
            return data
    except Exception:
        pass
    return {"type": "FeatureCollection", "features": []}


def _point_in_ring(lon: float, lat: float, ring: list[tuple[float, float]]) -> bool:
    """Ray-casting point-in-polygon check."""
    inside = False
    n = len(ring)
    if n < 3:
        return False
    j = n - 1
    for i in range(n):
        xi, yi = ring[i]
        xj, yj = ring[j]
        if ((yi > lat) != (yj > lat)) and (lon < (xj - xi) * (lat - yi) / ((yj - yi) or 1e-12) + xi):
            inside = not inside
        j = i
    return inside


def _ring_bbox(ring: list[tuple[float, float]]) -> tuple[float, float, float, float]:
    lons = [p[0] for p in ring]
    lats = [p[1] for p in ring]
    return min(lons), min(lats), max(lons), max(lats)


def _ring_centroid(ring: list[tuple[float, float]]) -> tuple[float, float]:
    if not ring:
        return 0.0, 0.0
    return sum(p[0] for p in ring) / len(ring), sum(p[1] for p in ring) / len(ring)


def _select_country_rings(
    country_code: str,
    lat: float,
    lon: float,
    base_dir: Path,
    prefer_largest_when_no_pin: bool = False,
) -> tuple[str, list[list[tuple[float, float]]]]:
    """Return (country_display_name, contiguous_outer_rings) for the country matching ISO code or pin location."""
    cc = (country_code or "").strip().upper()
    fc = _load_country_geojson(base_dir)
    features = fc.get("features") or []

    matched_feat: dict[str, Any] | None = None
    if cc:
        for feat in features:
            props = feat.get("properties") or {}
            iso2 = str(props.get("ISO_A2") or "").strip().upper()
            iso2_eh = str(props.get("ISO_A2_EH") or "").strip().upper()
            if cc in {iso2, iso2_eh} and cc != "-99":
                matched_feat = feat
                break

    def _extract_outer_rings(feat: dict[str, Any]) -> list[list[tuple[float, float]]]:
        geom = feat.get("geometry") or {}
        gtype = str(geom.get("type") or "")
        coords = geom.get("coordinates") or []
        raw_rings: list[list[tuple[float, float]]] = []
        if gtype == "Polygon" and coords:
            raw_rings.append([(float(p[0]), float(p[1])) for p in coords[0] if len(p) >= 2])
        elif gtype == "MultiPolygon":
            for poly in coords:
                if poly and poly[0]:
                    raw_rings.append([(float(p[0]), float(p[1])) for p in poly[0] if len(p) >= 2])
        return [r for r in raw_rings if len(r) >= 3]

    # Spatial fallback if Nominatim didn't return country_code
    if matched_feat is None:
        for feat in features:
            for ring in _extract_outer_rings(feat):
                min_x, min_y, max_x, max_y = _ring_bbox(ring)
                if min_x <= lon <= max_x and min_y <= lat <= max_y and _point_in_ring(lon, lat, ring):
                    matched_feat = feat
                    break
            if matched_feat is not None:
                break

    if matched_feat is None:
        return "", []

    props = matched_feat.get("properties") or {}
    c_name = str(props.get("NAME_ES") or props.get("NAME") or props.get("ADMIN") or "").strip()
    all_rings = _extract_outer_rings(matched_feat)
    if not all_rings:
        return c_name, []

    # Find anchor ring containing the pin (or largest ring when no pin, else closest ring by centroid distance)
    anchor = None
    if prefer_largest_when_no_pin:
        anchor = max(all_rings, key=len)
    else:
        for ring in all_rings:
            min_x, min_y, max_x, max_y = _ring_bbox(ring)
            if min_x <= lon <= max_x and min_y <= lat <= max_y and _point_in_ring(lon, lat, ring):
                anchor = ring
                break
        if anchor is None:
            anchor = min(
                all_rings,
                key=lambda r: ((_ring_centroid(r)[0] - lon) ** 2 + (_ring_centroid(r)[1] - lat) ** 2),
            )

    a_min_x, a_min_y, a_max_x, a_max_y = _ring_bbox(anchor)
    selected: list[list[tuple[float, float]]] = []
    for ring in all_rings:
        if ring is anchor:
            selected.append(ring)
            continue
        cx, cy = _ring_centroid(ring)
        # Keep only mainland/nearby islands so overseas territories (Alaska/Hawaii/French Guiana) don't shrink the country!
        if abs(cx - max(a_min_x, min(a_max_x, cx))) <= 22.0 and abs(cy - max(a_min_y, min(a_max_y, cy))) <= 14.0:
            # Drop tiny antimeridian wrap fragments for Russia unless anchor itself spans near ±180°
            if abs(a_max_x - a_min_x) < 160.0 and (cx > 170.0 or cx < -170.0) and abs(cx - _ring_centroid(anchor)[0]) > 40.0:
                continue
            selected.append(ring)

    return c_name, selected


def _mercator_to_lat(fy: float, zoom: int) -> float:
    n = 2.0 ** zoom
    return math.degrees(math.atan(math.sinh(math.pi * (1.0 - 2.0 * fy / n))))


def _choose_country_zoom_and_center(
    rings: list[list[tuple[float, float]]],
    pin_lat: float,
    pin_lon: float,
    w: int,
    h: int,
    target_center_x: int,
    target_center_y: int,
    is_long: bool,
) -> tuple[int, float, float]:
    """Pick the highest integer zoom where the selected country rings fit comfortably in the safe viewport."""
    all_pts = [pt for ring in rings for pt in ring] + [(pin_lon, pin_lat)]
    min_lon = min(p[0] for p in all_pts)
    max_lon = max(p[0] for p in all_pts)
    min_lat = max(-80.0, min(p[1] for p in all_pts))
    max_lat = min(82.0, max(p[1] for p in all_pts))

    safe_w = w * (0.72 if is_long else 0.80)
    safe_h = h * (0.64 if is_long else 0.42)
    render_tile = 512.0

    best_z = 2
    for z in range(7, 1, -1):
        fx1, fy1 = _latlon_to_tile_xy(max_lat, min_lon, z)
        fx2, fy2 = _latlon_to_tile_xy(min_lat, max_lon, z)
        px_w = abs(fx2 - fx1) * render_tile
        px_h = abs(fy2 - fy1) * render_tile
        if px_w <= safe_w and px_h <= safe_h:
            best_z = z
            break

    fx1, fy1 = _latlon_to_tile_xy(max_lat, min_lon, best_z)
    fx2, fy2 = _latlon_to_tile_xy(min_lat, max_lon, best_z)
    mid_fx = (fx1 + fx2) * 0.5
    mid_fy = (fy1 + fy2) * 0.5
    n = 2.0 ** best_z
    center_lon = mid_fx / n * 360.0 - 180.0
    center_lat = _mercator_to_lat(mid_fy, best_z)
    return best_z, center_lat, center_lon


def _rings_to_svg_paths(
    rings: list[list[tuple[float, float]]],
    center_lat: float,
    center_lon: float,
    zoom: int,
    target_cx: int,
    target_cy: int,
) -> list[str]:
    """Project (lon, lat) country rings into canvas pixel SVG path strings, dropping sub-2px segments."""
    render_tile = 512.0
    cfx, cfy = _latlon_to_tile_xy(center_lat, center_lon, zoom)
    origin_x = cfx * render_tile - target_cx
    origin_y = cfy * render_tile - target_cy

    svg_paths: list[str] = []
    for ring in rings:
        pts: list[tuple[float, float]] = []
        for r_lon, r_lat in ring:
            fx, fy = _latlon_to_tile_xy(r_lat, r_lon, zoom)
            px = round(fx * render_tile - origin_x, 1)
            py = round(fy * render_tile - origin_y, 1)
            if not pts or abs(px - pts[-1][0]) >= 2.0 or abs(py - pts[-1][1]) >= 2.0:
                pts.append((px, py))
        if len(pts) >= 3:
            segs = [f"M{pts[0][0]},{pts[0][1]}"] + [f"L{p[0]},{p[1]}" for p in pts[1:]] + ["Z"]
            svg_paths.append("".join(segs))
    return svg_paths


def build_country_context_map(
    place_query: str,
    location_label: str,
    out_path: Path,
    config: Config,
    epoca_o_dato: str = "",
    allow_network: bool = True,
    draw_static_overlays: bool = False,
) -> tuple[Path | None, dict[str, Any]]:
    """Build a full-country dark satellite plate + animated SVG border/arrow metadata for Remotion.

    Returns (None, {}) if neither geocoding nor offline country-name matching can identify the country
    (NEVER defaults blindly to Mexico).
    """
    w, h = config.width, config.height
    combined_place_text = f"{place_query} {location_label}"
    if _is_non_country_region(combined_place_text, config.base_dir):
        return None, {}

    expected_iso = _lookup_country_iso_from_text(combined_place_text, config.base_dir)
    clean_q = _clean_place_query_for_geocoding(place_query) or place_query
    if allow_network:
        try:
            geo = geocode_location_full(clean_q, expected_country_code=expected_iso) if expected_iso else geocode_location_full(clean_q)
        except TypeError:
            geo = geocode_location_full(clean_q)
    else:
        geo = None

    if geo is not None and expected_iso:
        got_cc = str(geo.get("country_code") or "").strip().upper()
        if got_cc and got_cc != expected_iso:
            geo = None

    target_cx = w // 2
    target_cy = int(h * (0.48 if config.is_long else 0.42))

    if geo is not None:
        lat = float(geo["lat"])
        lon = float(geo["lon"])
        cc = str(geo["country_code"])
        cname_fallback = str(geo["country_name"])
        c_name, rings = _select_country_rings(cc, lat, lon, config.base_dir, prefer_largest_when_no_pin=False)
    else:
        cc = expected_iso
        if not cc:
            return None, {}
        cname_fallback = ""
        c_name, rings = _select_country_rings(cc, 0.0, 0.0, config.base_dir, prefer_largest_when_no_pin=True)
        if not rings:
            return None, {}
        lon, lat = _ring_centroid(max(rings, key=len))

    country_display = (c_name or cname_fallback or "").strip()

    has_country_poly = bool(rings)
    if has_country_poly:
        zoom, center_lat, center_lon = _choose_country_zoom_and_center(
            rings, lat, lon, w, h, target_cx, target_cy, config.is_long
        )
    else:
        span = float(geo["span"]) if geo else 1.0
        ptype = str(geo["ptype"]) if geo else ""
        _, detail_z = _select_atlas_zooms(span, ptype, config.is_long)
        zoom, center_lat, center_lon = detail_z, lat, lon

    map_img: Image.Image | None = None
    if allow_network and (geo is not None or has_country_poly):
        map_img = _fetch_viewport_map(
            center_lat,
            center_lon,
            w,
            h,
            target_cx,
            target_cy,
            zoom=zoom,
            with_borders=not has_country_poly,
        )
    if map_img is None:
        map_img = _render_vector_fallback_map(w, h)

    map_img = _apply_vignette(map_img)

    # Project SVG country borders & exact pin position
    border_svg_paths = (
        _rings_to_svg_paths(rings, center_lat, center_lon, zoom, target_cx, target_cy)
        if has_country_poly
        else []
    )
    render_tile = 512.0
    cfx, cfy = _latlon_to_tile_xy(center_lat, center_lon, zoom)
    origin_x = cfx * render_tile - target_cx
    origin_y = cfy * render_tile - target_cy
    pfx, pfy = _latlon_to_tile_xy(lat, lon, zoom)
    pin_x = max(80.0, min(float(w - 80), pfx * render_tile - origin_x))
    pin_y = max(140.0 if not config.is_long else 90.0, min(float(h - (540 if not config.is_long else 160)), pfy * render_tile - origin_y))

    # Choose curved arrow origin on the less-crowded side pointing cleanly at (pin_x, pin_y)
    dx_sign = -1.0 if pin_x >= w * 0.5 else 1.0
    dy_sign = -1.0 if pin_y >= h * 0.40 else 1.0
    arrow_len_x = 220.0 if config.is_long else 190.0
    arrow_len_y = 140.0 if config.is_long else 165.0
    arrow_start_x = round(max(70.0, min(float(w - 70), pin_x + dx_sign * arrow_len_x)), 1)
    arrow_start_y = round(max(190.0 if not config.is_long else 110.0, min(float(h - (560 if not config.is_long else 200)), pin_y + dy_sign * arrow_len_y)), 1)
    arrow_ctrl_x = round((arrow_start_x + pin_x) * 0.5 + dx_sign * 34.0, 1)
    arrow_ctrl_y = round(min(arrow_start_y, pin_y) - 52.0, 1)

    coord_txt = (
        f"{abs(lat):.1f}°{'N' if lat >= 0 else 'S'} · {abs(lon):.1f}°{'E' if lon >= 0 else 'W'}"
        if geo is not None
        else "UBICACIÓN DEL CASO"
    )
    raw_label_up = (location_label or place_query).upper()
    clean_label = _smart_truncate(_clean_place_query_for_geocoding(raw_label_up).upper() or raw_label_up, 30)
    clean_epoca = _smart_truncate((epoca_o_dato or "").strip().upper(), 30)

    country_map_meta: dict[str, Any] = {
        "countryName": country_display.upper()[:30],
        "locationLabel": clean_label,
        "coordText": coord_txt,
        "epocaText": clean_epoca,
        "pinX": round(pin_x, 1),
        "pinY": round(pin_y, 1),
        "borderSvgPaths": border_svg_paths,
        "arrowStartX": arrow_start_x,
        "arrowStartY": arrow_start_y,
        "arrowCtrlX": arrow_ctrl_x,
        "arrowCtrlY": arrow_ctrl_y,
    }

    if draw_static_overlays:
        rgba = map_img.convert("RGBA")
        overlay = Image.new("RGBA", (w, h), (0, 0, 0, 0))
        od = ImageDraw.Draw(overlay)
        # Draw simple golden border outline for FFmpeg fallback
        for ring in rings:
            pts = []
            for r_lon, r_lat in ring:
                fx, fy = _latlon_to_tile_xy(r_lat, r_lon, zoom)
                pts.append((fx * render_tile - origin_x, fy * render_tile - origin_y))
            if len(pts) >= 3:
                od.line(pts + [pts[0]], fill=(255, 212, 71, 220), width=4)
        px_i, py_i = int(round(pin_x)), int(round(pin_y))
        for radius, alpha in ((84, 30), (54, 56), (30, 100)):
            od.ellipse([px_i - radius, py_i - radius, px_i + radius, py_i + radius], fill=(255, 196, 54, alpha))
        od.ellipse([px_i - 10, py_i - 10, px_i + 10, py_i + 10], fill=(255, 226, 108, 255), outline=(255, 255, 255, 255), width=3)
        od.line([(int(arrow_start_x), int(arrow_start_y)), (px_i, py_i)], fill=(255, 212, 71, 235), width=5)

        sub_txt = f"{coord_txt}  •  {clean_epoca}" if clean_epoca else coord_txt
        t_font = _load_font(38 if config.is_long else 40, bold=True)
        s_font = _load_font(24 if config.is_long else 25, bold=False)
        tb = od.textbbox((0, 0), clean_label, font=t_font)
        sb = od.textbbox((0, 0), sub_txt, font=s_font)
        card_w = max(tb[2] - tb[0], sb[2] - sb[0]) + 64
        card_h = (tb[3] - tb[1]) + (sb[3] - sb[1]) + 46
        cx = (w - card_w) // 2
        cy = min(h - card_h - (160 if config.is_long else 560), max(int(h * 0.56), py_i + 62))
        od.rounded_rectangle([cx, cy, cx + card_w, cy + card_h], radius=16, fill=(8, 18, 32, 230), outline=(255, 212, 71, 230), width=3)
        od.text((cx + (card_w - (tb[2] - tb[0])) // 2, cy + 14 - tb[1]), clean_label, font=t_font, fill=(255, 220, 88, 255))
        od.text((cx + (card_w - (sb[2] - sb[0])) // 2, cy + 26 + (tb[3] - tb[1]) - sb[1]), sub_txt, font=s_font, fill=(216, 234, 248, 245))
        map_img = Image.alpha_composite(rgba, overlay).convert("RGB")

    out_path.parent.mkdir(parents=True, exist_ok=True)
    map_img.save(out_path, quality=95)
    return out_path, country_map_meta


def build_location_context_map(
    place_query: str,
    location_label: str,
    out_path: Path,
    config: Config,
    epoca_o_dato: str = "",
    allow_network: bool = True,
) -> Path:
    """Backward-compatible wrapper returning a static country-border map image path (FFmpeg fallback)."""
    img_path, _ = build_country_context_map(
        place_query,
        location_label,
        out_path,
        config,
        epoca_o_dato=epoca_o_dato,
        allow_network=allow_network,
        draw_static_overlays=True,
    )
    if img_path is not None:
        return img_path
    out_path.parent.mkdir(parents=True, exist_ok=True)
    _apply_vignette(_render_vector_fallback_map(config.width, config.height)).save(out_path, quality=95)
    return out_path
