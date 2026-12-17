"""Render a hillshade of the DTM with OSM roads on top, to eyeball data quality and alignment."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
import rasterio  # noqa: E402
from pyproj import Transformer  # noqa: E402

from .core import manifest  # noqa: E402
from .core.area import Area  # noqa: E402
from .core.files import read_line

ROAD_COLORS = {
    "primary": "#d62728",
    "secondary": "#ff7f0e",
    "tertiary": "#e6c229",
    "unclassified": "#1f77b4",
    "track": "#8c564b",
}

MARK_COLORS = {"start": "#2e7dff", "finish": "#2e7dff", "stop": "#2e7dff", "split": "#e53935", "surface": "#ffb000"}


def hillshade(z: np.ndarray, res: float, azimuth: float = 315.0, altitude: float = 45.0) -> np.ndarray:
    dy, dx = np.gradient(z, res)
    slope = np.arctan(np.hypot(dx, dy))
    aspect = np.arctan2(-dx, dy)
    az, alt = np.radians(azimuth), np.radians(altitude)
    hs = np.sin(alt) * np.cos(slope) + np.cos(alt) * np.sin(slope) * np.cos(az - aspect)
    return np.clip(hs, 0, 1)


def render_preview(
    area: Area,
    out: Path | None = None,
    max_px: int = 4000,
    waypoints: list[tuple[float, float]] | None = None,  # WGS84 (lon, lat), drawn as numbered markers
) -> Path:
    out = out or area.data_dir / "preview.png"
    dtm_path = manifest.layer_path(area, "terrain")
    if dtm_path is None:
        raise FileNotFoundError(f"no terrain layer for {area.name!r}; run: build {area.name}")
    with rasterio.open(dtm_path) as src:
        step = max(1, int(np.ceil(max(src.width, src.height) / max_px)))
        z = src.read(1)[::step, ::step].astype(np.float64)
        nodata = src.nodata
        b = src.bounds
        res = src.res[0] * step
    mask = z == nodata
    z[mask] = np.nan
    fill = np.nanmean(z)
    hs = hillshade(np.where(mask, fill, z), res)
    hs[mask] = np.nan

    extent = (b.left, b.right, b.bottom, b.top)
    h, w = hs.shape
    fig, ax = plt.subplots(figsize=(w / 200, h / 200), dpi=200)
    ax.imshow(hs, cmap="gray", extent=extent, interpolation="bilinear")

    roads_path = manifest.layer_path(area, "roads")
    if roads_path is not None:
        for f in json.loads(roads_path.read_text(encoding="utf-8"))["features"]:
            hw = f["properties"].get("highway", "")
            color = ROAD_COLORS.get(hw.removesuffix("_link"), "#2ca02c")
            xy = np.array(f["geometry"]["coordinates"])
            ax.plot(xy[:, 0], xy[:, 1], color=color, linewidth=0.6, alpha=0.8)

    for kind, color, lw in (("route", "#1f77b4", 0.8), ("centreline", "#ff00ff", 0.8)):
        lp = manifest.layer_path(area, kind)
        if lp is not None:
            xy = read_line(lp)
            ax.plot(xy[:, 0], xy[:, 1], color=color, linewidth=lw, alpha=0.9)

    if waypoints:
        t = Transformer.from_crs("EPSG:4326", area.crs, always_xy=True)
        for k, (lon, lat) in enumerate(waypoints):
            x, y = t.transform(lon, lat)
            ax.plot(x, y, "o", ms=6, mfc="white", mec="black", mew=0.8)
            ax.annotate(str(k), (x, y), fontsize=4, ha="center", va="center")

    ax.set_xlim(extent[0], extent[1])
    ax.set_ylim(extent[2], extent[3])
    ax.set_axis_off()
    ax.text(
        0.005,
        0.005,
        " · ".join(manifest.attributions(area)),
        transform=ax.transAxes,
        fontsize=5,
        color="black",
        ha="left",
        va="bottom",
        bbox={"facecolor": "white", "alpha": 0.7, "edgecolor": "none", "pad": 1.5},
    )
    fig.subplots_adjust(0, 0, 1, 1)
    fig.savefig(out, dpi=200)
    plt.close(fig)
    print(f"wrote {out}")
    return out


# route colours in the check view: the three common surfaces, then one colour per menu category
SURFACE_COLORS = {"TarmacSmooth": "#4fd1ff", "GravelHard": "#e8d080", "GravelFine": "#ffb000"}
CATEGORY_COLORS = {"Tarmac": "#9fb6ff", "Gravel": "#c98a3d", "Snow": "#f2f7ff"}


def surface_color(name: str) -> str:
    from .core.surfaces import SURFACES

    if name in SURFACE_COLORS:
        return SURFACE_COLORS[name]
    return CATEGORY_COLORS.get(SURFACES[name].category, "#2e7dff") if name in SURFACES else "#2e7dff"


def _aerial(crs: str, bbox: tuple[float, float, float, float], px: int = 2000):
    """(RGB array, attribution) of aerial imagery for a bbox in `crs`, or (None, None) when no provider covers it."""
    try:
        from .core import registry
        from .core.area import Area
        from .core.image import read_rgb

        inv = Transformer.from_crs(crs, "EPSG:4326", always_xy=True)
        x0, y0, x1, y1 = bbox
        lons, lats = zip(*(inv.transform(x, y) for x in (x0, x1) for y in (y0, y1)))
        provider = registry.select(
            "imagery", Area("view", "view", min(lons), min(lats), max(lons), max(lats), crs, 1.0)
        )
        fetch = getattr(provider, "fetch_jpeg", None)
        if fetch is None:
            return None, None
        return read_rgb(fetch(bbox, px, crs)), manifest.dated(provider.info.attribution, datetime.now(UTC))
    except Exception as e:  # no provider here, or the service is down: the plot falls back to OSM roads
        print(f"  (no aerial background: {e})")
        return None, None


def render_import(
    features: list[dict],
    trace_xy: np.ndarray,
    route_xy: np.ndarray,
    waypoints_xy: list[tuple[float, float]],
    out: Path,
    title: str = "",
    margin: float = 250.0,
    marks: list[dict] | None = None,  # {name, xy, kind}: timing points and surface changes on the route
    segments: list[tuple[np.ndarray, str]] | None = None,  # route pieces: (xy, "runup" / "runout" / a surface)
    crs: str | None = None,  # working CRS; with it the background is aerial imagery where a provider has some
) -> Path:
    """import-route check plot: the route coloured by surface, run-up / run-out dashed, the placemarks with their
    names and distances, the drawn line (red dashes, visible where it leaves the route). Background: aerial imagery
    (e.g. IGN BD ORTHO in France) or the OSM roads."""
    import matplotlib.patheffects as pe
    from matplotlib.lines import Line2D

    x0, y0 = np.minimum(trace_xy.min(axis=0), route_xy.min(axis=0)) - margin
    x1, y1 = np.maximum(trace_xy.max(axis=0), route_xy.max(axis=0)) + margin
    w, h = x1 - x0, y1 - y0
    fig, ax = plt.subplots(figsize=(10, max(4.0, 10 * h / w)), dpi=180)
    rgb, attribution = _aerial(crs, (x0, y0, x1, y1)) if crs else (None, None)
    if rgb is not None:
        ax.imshow(rgb, extent=(x0, x1, y0, y1), interpolation="bilinear", zorder=0)
        ax.imshow(np.zeros((1, 1, 4)) + [0, 0, 0, 0.25], extent=(x0, x1, y0, y1), zorder=0)  # darken a little
        ink, halo_c = "white", "black"
    else:
        for f in features:
            xy = np.array(f["geometry"]["coordinates"])
            if xy[:, 0].max() < x0 or xy[:, 0].min() > x1 or xy[:, 1].max() < y0 or xy[:, 1].min() > y1:
                continue
            lw = 1.0 if f["properties"].get("ref") else 0.6
            ax.plot(xy[:, 0], xy[:, 1], color="#999999", linewidth=lw, zorder=1)
        ink, halo_c = "black", "white"
    halo = [pe.Stroke(linewidth=6, foreground=halo_c, alpha=0.6), pe.Normal()]
    text_halo = [pe.withStroke(linewidth=3, foreground=halo_c)]

    legend = []
    for xy, style in segments or [(route_xy, "route")]:
        if len(xy) < 2:
            continue
        if style in ("runup", "runout"):
            ax.plot(xy[:, 0], xy[:, 1], color=ink, lw=2, ls=(0, (3, 2)), path_effects=halo, zorder=3)
        else:
            c = surface_color(style)
            ax.plot(xy[:, 0], xy[:, 1], color=c, lw=3.2, path_effects=halo, zorder=4)
        legend.append(style)
    ax.plot(trace_xy[:, 0], trace_xy[:, 1], color="#ff3b30", lw=1.0, ls="--", alpha=0.9, zorder=5)

    for x, y in waypoints_xy:
        ax.plot(x, y, "o", color="#111111", ms=6, mec="white", mew=1.5, zorder=6)
    placed = []
    for m in marks or []:
        c = MARK_COLORS.get(m["kind"], surface_color(m.get("surface", "")) if m.get("surface") else "#ffb000")
        q = np.asarray(m["xy"], dtype=float)
        ax.plot(*q, "o", ms=9, color=c, mec="white", mew=2, zorder=7)
        near = any(np.hypot(*(q - p)) < max(w, h) / 25 for p in placed)  # a neighbour is labelled on the right
        placed.append(q)
        ax.annotate(
            m["name"],
            q,
            xytext=(-9, -13) if near else (9, 5),
            textcoords="offset points",
            ha="right" if near else "left",
            fontsize=8,
            color=ink,
            weight="bold",
            zorder=8,
            path_effects=text_halo,
        )

    names = {"runup": "run-up / run-out (not timed)", "runout": None, "route": "route (OSM)"}
    handles = []
    for style in dict.fromkeys(legend):
        label = names.get(style, style)
        if label is None:
            continue
        if style in ("runup", "runout"):
            handles.append(Line2D([], [], color=ink if rgb is None else "black", lw=2, ls=(0, (3, 2)), label=label))
        else:
            handles.append(Line2D([], [], color=surface_color(style), lw=3.2, label=label))
    handles.append(Line2D([], [], color="#ff3b30", lw=1.0, ls="--", label="drawn line"))
    for kind, label in (("start", "start / finish / stop"), ("split", "split")):
        if any(m["kind"] == kind for m in marks or []):
            handles.append(Line2D([], [], marker="o", color=MARK_COLORS[kind], lw=0, ms=8, mec="white", label=label))
    ax.legend(handles=handles, loc="upper left", fontsize=8, framealpha=0.85)

    bar = 500.0 if max(w, h) < 6000 else 1000.0
    sx, sy = x1 - 0.05 * w - bar, y0 + 0.04 * h
    ax.plot([sx, sx + bar], [sy, sy], color=ink, lw=3, path_effects=halo, zorder=8)
    ax.annotate(
        f"{bar:.0f} m" if bar < 1000 else "1 km",
        (sx + bar / 2, sy),
        xytext=(0, 5),
        textcoords="offset points",
        ha="center",
        color=ink,
        fontsize=8,
        weight="bold",
        path_effects=text_halo,
    )
    credit = (
        f"Imagery {attribution} · " if attribution else ""
    ) + "Roads © OpenStreetMap contributors (ODbL) · north up"
    ax.text(0.995, 0.005, credit, transform=ax.transAxes, ha="right", va="bottom", fontsize=6.5, color=ink,
            path_effects=[pe.withStroke(linewidth=2, foreground=halo_c)])  # fmt: skip
    ax.set_xlim(x0, x1)
    ax.set_ylim(y0, y1)
    ax.set_aspect("equal")
    ax.set_xticks([])
    ax.set_yticks([])
    if title:
        ax.set_title(title, fontsize=10)
    fig.tight_layout()
    out.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(out)
    plt.close(fig)
    return out


LEAFLET = "https://unpkg.com/leaflet@1.9.4/dist"


def render_import_html(
    trace_ll: list[tuple[float, float]],
    route_ll: list[tuple[float, float]],
    waypoints: list[dict],
    out: Path,
    title: str = "",
    marks: list[dict] | None = None,  # {name, lat, lon, kind}
) -> Path:
    """import-route check page: trace, matched route and waypoints on OpenStreetMap tiles (opens in a browser).

    Coordinates are WGS84 (lon, lat); waypoints are {name, lat, lon}. The browser loads the map tiles."""
    import html

    data = {
        "trace": [[lat, lon] for lon, lat in trace_ll],
        "route": [[lat, lon] for lon, lat in route_ll],
        "waypoints": [{"name": w["name"], "lat": w["lat"], "lon": w["lon"]} for w in waypoints],
        "marks": [
            {"name": m["name"], "lat": m["lat"], "lon": m["lon"], "color": MARK_COLORS.get(m["kind"], "#ffb000")}
            for m in marks or []
        ],
    }
    payload = json.dumps(data).replace("</", "<\\/")
    page = f"""<!doctype html>
<html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>{html.escape(title or "import-route")}</title>
<link rel="stylesheet" href="{LEAFLET}/leaflet.css">
<script src="{LEAFLET}/leaflet.js"></script>
<style>html,body,#map{{height:100%;margin:0}} .lbl{{background:#fff;border:1px solid #333;padding:0 3px;font:bold 12px sans-serif}}</style>
</head><body><div id="map"></div><script>
const d = {payload};
const map = L.map("map");
L.tileLayer("https://tile.openstreetmap.org/{{z}}/{{x}}/{{y}}.png", {{maxZoom: 19,
  attribution: '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors'}}).addTo(map);
const route = L.polyline(d.route, {{color: "#1f77b4", weight: 6, opacity: 0.6}}).addTo(map).bindTooltip("route (OSM)");
L.polyline(d.trace, {{color: "#d62728", weight: 2, dashArray: "6 4"}}).addTo(map).bindTooltip("trace");
d.waypoints.forEach((w, i) => {{
  const c = i === 0 ? "#2ca02c" : i === d.waypoints.length - 1 ? "#000" : "#ff7f0e";
  L.circleMarker([w.lat, w.lon], {{radius: 7, color: "#fff", weight: 2, fillColor: c, fillOpacity: 1}}).addTo(map)
    .bindTooltip((i + 1) + ". " + w.name, {{permanent: true, direction: "right", className: "lbl"}});
}});
d.marks.forEach(m => {{
  L.circleMarker([m.lat, m.lon], {{radius: 6, color: "#fff", weight: 2, fillColor: m.color, fillOpacity: 1}}).addTo(map)
    .bindTooltip(m.name, {{permanent: true, direction: "left", className: "lbl"}});
}});
map.fitBounds(route.getBounds().pad(0.1));
L.control.scale({{imperial: false}}).addTo(map);
</script></body></html>
"""
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(page, encoding="utf-8")
    return out
