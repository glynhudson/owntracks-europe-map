"""Render static (Cartopy/Matplotlib) and interactive (Folium/Leaflet) maps of Europe."""

from __future__ import annotations

import json
from collections import defaultdict
from datetime import datetime, timezone
from typing import Dict, List, Sequence

import cartopy.crs as ccrs
import cartopy.feature as cfeature
import folium
import matplotlib.pyplot as plt
from matplotlib.collections import LineCollection
from matplotlib.lines import Line2D

from downsample import CrossingGap, TripSegment

KM_TO_MI = 0.621371192237334

# Distinct, colorblind-aware palette for dark basemaps
YEAR_PALETTE = [
    "#38bdf8",  # sky blue (2019)
    "#4ade80",  # bright green (2020)
    "#facc15",  # gold yellow (2021)
    "#fb7185",  # coral rose (2022)
    "#a78bfa",  # violet (2023)
    "#fb923c",  # orange (2024)
    "#22d3ee",  # bright cyan (2025)
    "#f472b6",  # magenta pink (2026)
    "#e2e8f0",  # silver
    "#a3e635",  # lime
]


def _year_color_map(years: Sequence[int]) -> Dict[int, str]:
    sorted_years = sorted(set(years))
    return {yr: YEAR_PALETTE[i % len(YEAR_PALETTE)] for i, yr in enumerate(sorted_years)}


def _compute_europe_extent(segments: Sequence[TripSegment]) -> tuple[float, float, float, float]:
    """Compute [lon_min, lon_max, lat_min, lat_max] framed nicely for Europe."""
    lats = [pt[0] for seg in segments for pt in seg.points]
    lons = [pt[1] for seg in segments for pt in seg.points]
    if not lats or not lons:
        return (-12.0, 26.0, 35.0, 61.0)

    min_lon = min(-11.5, min(lons) - 2.0)
    max_lon = max(25.0, max(lons) + 2.5)
    min_lat = min(35.5, min(lats) - 1.8)
    max_lat = max(60.0, max(lats) + 1.8)
    return (min_lon, max_lon, min_lat, max_lat)


def render_static_map(
    segments: Sequence[TripSegment],
    crossings: Sequence[CrossingGap],
    output_path: str,
    stats: dict,
    show_crossings: bool = True,
    dpi: int = 300,
) -> None:
    """Render a high-resolution static map of Europe with all downsampled tracks."""
    years = sorted({seg.year for seg in segments})
    colors = _year_color_map(years)
    extent = _compute_europe_extent(segments)

    proj = ccrs.LambertAzimuthalEqualArea(central_longitude=7.0, central_latitude=49.0)
    data_crs = ccrs.PlateCarree()

    fig = plt.figure(figsize=(14, 11), dpi=dpi, facecolor="#0b1622")
    ax = fig.add_subplot(1, 1, 1, projection=proj, facecolor="#0b1622")
    ax.set_extent(extent, crs=data_crs)

    # Geographic context (50m resolution balances crispness and speed)
    ax.add_feature(cfeature.OCEAN.with_scale("50m"), facecolor="#0b1622", zorder=0)
    ax.add_feature(cfeature.LAND.with_scale("50m"), facecolor="#15202b", zorder=1)
    ax.add_feature(cfeature.LAKES.with_scale("50m"), facecolor="#0b1622", edgecolor="#253646", linewidth=0.4, zorder=2)
    ax.add_feature(cfeature.BORDERS.with_scale("50m"), edgecolor="#2b3f52", linewidth=0.65, linestyle="-", zorder=3)
    ax.add_feature(cfeature.COASTLINE.with_scale("50m"), edgecolor="#3c556e", linewidth=0.7, zorder=4)

    gl = ax.gridlines(
        crs=data_crs,
        draw_labels=False,
        linewidth=0.35,
        color="#233342",
        alpha=0.6,
        linestyle=":",
        zorder=2,
    )
    gl.xlines = True
    gl.ylines = True

    # Optional sea/tunnel/long-gap connectors
    if show_crossings and crossings:
        gap_lines = [
            [(c.start_lon, c.start_lat), (c.end_lon, c.end_lat)]
            for c in crossings
            if c.distance_km <= 400.0
        ]
        if gap_lines:
            gap_lc = LineCollection(
                gap_lines,
                transform=data_crs,
                colors="#94a3b8",
                linewidths=0.85,
                linestyles="--",
                alpha=0.45,
                zorder=5,
            )
            ax.add_collection(gap_lc)

    # Group polylines by year for fast LineCollection rendering
    by_year: Dict[int, list] = defaultdict(list)
    mi_by_year: Dict[int, float] = defaultdict(float)
    for seg in segments:
        coords = [(lon, lat) for lat, lon in seg.points]
        if len(coords) >= 2:
            by_year[seg.year].append(coords)
            mi_by_year[seg.year] += seg.distance_km * KM_TO_MI

    for yr in years:
        lines = by_year.get(yr, [])
        if not lines:
            continue
        col = colors[yr]
        # Subtle glow layer
        glow = LineCollection(
            lines,
            transform=data_crs,
            colors=col,
            linewidths=2.6,
            alpha=0.14,
            capstyle="round",
            joinstyle="round",
            zorder=6,
        )
        # Crisp foreground route layer
        core = LineCollection(
            lines,
            transform=data_crs,
            colors=col,
            linewidths=1.05,
            alpha=0.78,
            capstyle="round",
            joinstyle="round",
            zorder=7,
        )
        ax.add_collection(glow)
        ax.add_collection(core)

    # Title and summary header
    start_dt = datetime.fromtimestamp(min(s.start_ts for s in segments), tz=timezone.utc).strftime("%b %Y")
    end_dt = datetime.fromtimestamp(max(s.end_ts for s in segments), tz=timezone.utc).strftime("%b %Y")

    fig.text(
        0.04,
        0.955,
        "European Vehicle Travel History",
        color="#f1f5f9",
        fontsize=19,
        fontweight="bold",
        family="sans-serif",
    )
    fig.text(
        0.04,
        0.928,
        (
            f"{start_dt} – {end_dt}   |   "
            f"{stats['raw_valid_points']:,} raw GPS logs → {stats['simplified_points']:,} downsampled vertices   |   "
            f"{stats['segments']:,} driving segments   |   "
            f"~{stats['total_distance_km'] * KM_TO_MI:,.0f} mi"
        ),
        color="#94a3b8",
        fontsize=10.5,
        family="sans-serif",
    )

    # Legend for years
    handles = [
        Line2D(
            [0],
            [0],
            color=colors[yr],
            lw=2.5,
            label=f"{yr}  ({mi_by_year[yr]:,.0f} mi)",
        )
        for yr in years
    ]
    if show_crossings and crossings:
        handles.append(
            Line2D([0], [0], color="#94a3b8", lw=1.2, ls="--", alpha=0.75, label="Ferry / Tunnel / Gap")
        )

    leg = ax.legend(
        handles=handles,
        loc="upper right",
        frameon=True,
        facecolor="#0f172a",
        edgecolor="#334155",
        framealpha=0.90,
        fontsize=9.2,
        labelcolor="#e2e8f0",
        title="Year (Logged Driving)",
        title_fontsize=9.5,
        borderpad=0.8,
    )
    leg.get_title().set_color("#f8fafc")
    leg.get_title().set_fontweight("bold")

    # Subtle border around map frame
    for spine in ax.spines.values():
        spine.set_edgecolor("#334155")
        spine.set_linewidth(1.0)

    plt.subplots_adjust(left=0.03, right=0.98, top=0.905, bottom=0.03)
    fig.savefig(output_path, dpi=dpi, facecolor=fig.get_facecolor())
    plt.close(fig)


def render_interactive_map(
    segments: Sequence[TripSegment],
    crossings: Sequence[CrossingGap],
    output_path: str,
    stats: dict,
    show_crossings: bool = True,
) -> None:
    """Render an interactive Leaflet HTML map with Canvas rendering and per-year layers."""
    years = sorted({seg.year for seg in segments})
    colors = _year_color_map(years)

    all_lats = [pt[0] for seg in segments for pt in seg.points]
    all_lons = [pt[1] for seg in segments for pt in seg.points]
    center_lat = (min(all_lats) + max(all_lats)) / 2.0 if all_lats else 49.0
    center_lon = (min(all_lons) + max(all_lons)) / 2.0 if all_lons else 7.0

    m = folium.Map(
        location=[center_lat, center_lon],
        zoom_start=5,
        tiles=None,
        prefer_canvas=True,
        control_scale=True,
    )

    folium.TileLayer(
        tiles="https://server.arcgisonline.com/ArcGIS/rest/services/Canvas/World_Dark_Gray_Base/MapServer/tile/{z}/{y}/{x}",
        attr="Tiles &copy; Esri",
        name="Esri Dark Gray",
        max_zoom=19,
        max_native_zoom=16,
        show=True,
        control=True,
    ).add_to(m)
    folium.TileLayer(
        tiles="https://server.arcgisonline.com/ArcGIS/rest/services/Canvas/World_Light_Gray_Base/MapServer/tile/{z}/{y}/{x}",
        attr="Tiles &copy; Esri",
        name="Esri Light Gray",
        max_zoom=19,
        max_native_zoom=16,
        show=False,
        control=True,
    ).add_to(m)
    folium.TileLayer(
        tiles="https://server.arcgisonline.com/ArcGIS/rest/services/World_Street_Map/MapServer/tile/{z}/{y}/{x}",
        attr="Tiles &copy; Esri",
        name="Esri Street Map",
        max_zoom=19,
        max_native_zoom=18,
        show=False,
        control=True,
    ).add_to(m)
    folium.TileLayer(
        tiles="https://server.arcgisonline.com/ArcGIS/rest/services/World_Topo_Map/MapServer/tile/{z}/{y}/{x}",
        attr="Tiles &copy; Esri",
        name="Esri Topographic",
        max_zoom=19,
        max_native_zoom=18,
        show=False,
        control=True,
    ).add_to(m)
    folium.TileLayer(
        tiles="https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}",
        attr="Tiles &copy; Esri",
        name="Esri Satellite",
        max_zoom=19,
        max_native_zoom=18,
        show=False,
        control=True,
    ).add_to(m)
    folium.TileLayer(
        tiles="https://{s}.tile.opentopomap.org/{z}/{x}/{y}.png",
        attr="Map data &copy; OpenStreetMap contributors, SRTM | Map style &copy; OpenTopoMap (CC-BY-SA)",
        name="OpenTopoMap",
        max_zoom=19,
        max_native_zoom=17,
        show=False,
        control=True,
    ).add_to(m)

    by_year: Dict[int, List[TripSegment]] = defaultdict(list)
    for seg in segments:
        by_year[seg.year].append(seg)

    for yr in years:
        col = colors[yr]
        yr_segs = by_year[yr]
        yr_mi = sum(s.distance_km for s in yr_segs) * KM_TO_MI
        fg = folium.FeatureGroup(name=f"<span style='color:{col};font-weight:bold'>■</span> {yr} ({yr_mi:,.0f} mi)", show=True)

        # Build MultiLineString GeoJSON per year for very fast Canvas rendering
        features = []
        for seg in yr_segs:
            if len(seg.points) < 2:
                continue
            start_str = datetime.fromtimestamp(seg.start_ts, tz=timezone.utc).strftime("%Y-%m-%d %H:%M")
            end_str = datetime.fromtimestamp(seg.end_ts, tz=timezone.utc).strftime("%Y-%m-%d %H:%M")
            features.append(
                {
                    "type": "Feature",
                    "properties": {
                        "year": yr,
                        "start": start_str,
                        "end": end_str,
                        "distance_mi": round(seg.distance_km * KM_TO_MI, 1),
                    },
                    "geometry": {
                        "type": "LineString",
                        "coordinates": [[round(lon, 5), round(lat, 5)] for lat, lon in seg.points],
                    },
                }
            )

        geojson_obj = {"type": "FeatureCollection", "features": features}
        folium.GeoJson(
            data=json.dumps(geojson_obj),
            style_function=lambda _feat, c=col: {"color": c, "weight": 2.4, "opacity": 0.78},
            tooltip=folium.GeoJsonTooltip(
                fields=["year", "start", "end", "distance_mi"],
                aliases=["Year:", "Start (UTC):", "End (UTC):", "Distance (mi):"],
                sticky=False,
            ),
        ).add_to(fg)
        fg.add_to(m)

    if show_crossings and crossings:
        gap_fg = folium.FeatureGroup(name="Ferry / Tunnel / Gaps", show=True)
        gap_features = [
            {
                "type": "Feature",
                "properties": {
                    "year": c.year,
                    "distance_mi": round(c.distance_km * KM_TO_MI, 1),
                    "duration_h": round(c.duration_hours, 2),
                },
                "geometry": {
                    "type": "LineString",
                    "coordinates": [
                        [round(c.start_lon, 5), round(c.start_lat, 5)],
                        [round(c.end_lon, 5), round(c.end_lat, 5)],
                    ],
                },
            }
            for c in crossings
            if c.distance_km <= 400.0
        ]
        if gap_features:
            folium.GeoJson(
                data=json.dumps({"type": "FeatureCollection", "features": gap_features}),
                style_function=lambda _f: {"color": "#94a3b8", "weight": 1.6, "opacity": 0.55, "dashArray": "6, 6"},
                tooltip=folium.GeoJsonTooltip(
                    fields=["year", "distance_mi", "duration_h"],
                    aliases=["Year:", "Jump (mi):", "Gap (hours):"],
                ),
            ).add_to(gap_fg)
        gap_fg.add_to(m)

    if all_lats and all_lons:
        m.fit_bounds([[min(all_lats), min(all_lons)], [max(all_lats), max(all_lons)]])

    folium.LayerControl(collapsed=False).add_to(m)

    summary_html = f"""
    <div style="
        position: fixed;
        bottom: 18px;
        left: 18px;
        z-index: 9999;
        background: rgba(15, 23, 42, 0.88);
        color: #e2e8f0;
        padding: 10px 14px;
        border-radius: 8px;
        border: 1px solid #334155;
        font-family: system-ui, -apple-system, sans-serif;
        font-size: 12px;
        line-height: 1.5;
        box-shadow: 0 4px 14px rgba(0,0,0,0.4);
    ">
        <div style="font-weight: 700; font-size: 13.5px; color: #f8fafc; margin-bottom: 3px;">
            European Travel History (OwnTracks)
        </div>
        <div>Raw points: <b>{stats['raw_valid_points']:,}</b> → Downsampled: <b>{stats['simplified_points']:,}</b></div>
        <div>Segments: <b>{stats['segments']:,}</b> &nbsp;|&nbsp; Logged distance: <b>~{stats['total_distance_km'] * KM_TO_MI:,.0f} mi</b></div>
    </div>
    """
    m.get_root().html.add_child(folium.Element(summary_html))
    m.save(output_path)
