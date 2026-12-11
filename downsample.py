"""Downsample GPS tracks: stationary collapse, trip segmentation, and RDP simplification."""

from __future__ import annotations

import math
import random
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import List, Optional, Sequence, Tuple

import numpy as np

from owntracks_parser import TrackPoint

EARTH_RADIUS_M = 6_371_000.0
METERS_PER_MILE = 1_609.344


@dataclass(slots=True)
class TripSegment:
    """A continuous downsampled driving segment."""

    year: int
    start_ts: float
    end_ts: float
    points: List[Tuple[float, float]]  # (lat, lon)
    distance_km: float


@dataclass(slots=True)
class CrossingGap:
    """A gap between segments (e.g. ferry, Eurotunnel, or GPS off) within max_crossing_km."""

    year: int
    start_lat: float
    start_lon: float
    end_lat: float
    end_lon: float
    distance_km: float
    duration_hours: float


def haversine_m(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Great-circle distance in meters between two WGS84 coordinates."""
    p1 = math.radians(lat1)
    p2 = math.radians(lat2)
    dp = math.radians(lat2 - lat1)
    dl = math.radians(lon2 - lon1)
    a = math.sin(dp * 0.5) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl * 0.5) ** 2
    return 2.0 * EARTH_RADIUS_M * math.asin(math.sqrt(min(1.0, a)))


def collapse_stationary(points: Sequence[TrackPoint], min_step_m: float = 50.0) -> List[TrackPoint]:
    """Keep points only when the vehicle has moved at least min_step_m from the last kept point."""
    if not points:
        return []
    kept: List[TrackPoint] = [points[0]]
    for pt in points[1:]:
        prev = kept[-1]
        if haversine_m(prev.lat, prev.lon, pt.lat, pt.lon) >= min_step_m:
            kept.append(pt)
    return kept


def _project_local_meters(lats: np.ndarray, lons: np.ndarray) -> Tuple[np.ndarray, np.ndarray]:
    """Project lat/lon onto local equirectangular meters around segment centroid."""
    lat0 = math.radians(float(np.mean(lats)))
    x = np.radians(lons) * EARTH_RADIUS_M * math.cos(lat0)
    y = np.radians(lats) * EARTH_RADIUS_M
    return x, y


def _rdp_indices(x: np.ndarray, y: np.ndarray, tolerance_m: float) -> np.ndarray:
    """Iterative Ramer-Douglas-Peucker simplification returning boolean keep mask."""
    n = len(x)
    keep = np.zeros(n, dtype=bool)
    keep[0] = True
    keep[-1] = True
    if n <= 2:
        return keep

    stack = [(0, n - 1)]
    tol_sq = tolerance_m * tolerance_m

    while stack:
        start, end = stack.pop()
        if end <= start + 1:
            continue

        x1, y1 = x[start], y[start]
        x2, y2 = x[end], y[end]
        dx = x2 - x1
        dy = y2 - y1
        seg_len_sq = dx * dx + dy * dy

        px = x[start + 1 : end]
        py = y[start + 1 : end]

        if seg_len_sq == 0.0:
            dist_sq = (px - x1) ** 2 + (py - y1) ** 2
        else:
            # Perpendicular distance squared to segment
            t = np.clip(((px - x1) * dx + (py - y1) * dy) / seg_len_sq, 0.0, 1.0)
            proj_x = x1 + t * dx
            proj_y = y1 + t * dy
            dist_sq = (px - proj_x) ** 2 + (py - proj_y) ** 2

        rel_idx = int(np.argmax(dist_sq))
        max_dist_sq = float(dist_sq[rel_idx])
        if max_dist_sq > tol_sq:
            split_idx = start + 1 + rel_idx
            keep[split_idx] = True
            stack.append((start, split_idx))
            stack.append((split_idx, end))

    return keep


def simplify_segment(points: Sequence[TrackPoint], tolerance_m: float) -> List[Tuple[float, float]]:
    """Simplify a sequence of TrackPoints using RDP in local meters."""
    if len(points) <= 2 or tolerance_m <= 0:
        return [(p.lat, p.lon) for p in points]

    lats = np.array([p.lat for p in points], dtype=np.float64)
    lons = np.array([p.lon for p in points], dtype=np.float64)
    x, y = _project_local_meters(lats, lons)
    mask = _rdp_indices(x, y, tolerance_m)
    return [(float(lats[i]), float(lons[i])) for i in np.flatnonzero(mask)]


def _segment_distance_km(coords: Sequence[Tuple[float, float]]) -> float:
    total = 0.0
    for i in range(1, len(coords)):
        total += haversine_m(coords[i - 1][0], coords[i - 1][1], coords[i][0], coords[i][1])
    return total / 1000.0


def downsample_tracks(
    points: Sequence[TrackPoint],
    min_step_m: float = 50.0,
    max_gap_minutes: float = 45.0,
    max_jump_km: float = 25.0,
    rdp_tolerance_m: float = 200.0,
    min_segment_points: int = 2,
    exclude_center: Optional[Tuple[float, float]] = None,
    exclude_radius_mi: float = 0.0,
    exclude_jitter_mi: float = 8.0,
) -> tuple[List[TripSegment], List[CrossingGap], dict]:
    """Run full downsampling pipeline and return segments, crossings, and summary stats."""
    moving = collapse_stationary(points, min_step_m=min_step_m)
    if not moving:
        return [], [], {"moving_points": 0, "simplified_points": 0, "segments": 0, "total_distance_km": 0.0}

    max_gap_s = max_gap_minutes * 60.0
    raw_segments: List[List[TrackPoint]] = []
    crossings: List[CrossingGap] = []

    use_privacy = exclude_center is not None and exclude_radius_mi > 0.0
    radius_m = exclude_radius_mi * METERS_PER_MILE
    band_outer_m = (exclude_radius_mi + max(0.0, exclude_jitter_mi)) * METERS_PER_MILE
    rng = random.SystemRandom()
    in_band = False
    cutoff_m = radius_m
    privacy_break = False
    excluded_points = 0
    last_seen_ts = moving[0].timestamp

    for pt in moving:
        if use_privacy and exclude_center is not None:
            d_home = haversine_m(exclude_center[0], exclude_center[1], pt.lat, pt.lon)
            if d_home <= band_outer_m:
                if not in_band or (pt.timestamp - last_seen_ts) > max_gap_s:
                    cutoff_m = rng.uniform(radius_m, band_outer_m) if band_outer_m > radius_m else radius_m
                    in_band = True
                last_seen_ts = pt.timestamp
                if d_home < cutoff_m:
                    excluded_points += 1
                    privacy_break = True
                    continue
            else:
                in_band = False
                last_seen_ts = pt.timestamp

        if not raw_segments:
            raw_segments.append([pt])
            privacy_break = False
            continue

        if privacy_break:
            raw_segments.append([pt])
            privacy_break = False
            continue

        prev = raw_segments[-1][-1]
        dt = pt.timestamp - prev.timestamp
        dist_km = haversine_m(prev.lat, prev.lon, pt.lat, pt.lon) / 1000.0
        year_change = (
            datetime.fromtimestamp(pt.timestamp, tz=timezone.utc).year
            != datetime.fromtimestamp(prev.timestamp, tz=timezone.utc).year
        )

        if dt > max_gap_s or dist_km > max_jump_km or year_change:
            if dist_km > max_jump_km:
                crossings.append(
                    CrossingGap(
                        year=datetime.fromtimestamp(pt.timestamp, tz=timezone.utc).year,
                        start_lat=prev.lat,
                        start_lon=prev.lon,
                        end_lat=pt.lat,
                        end_lon=pt.lon,
                        distance_km=dist_km,
                        duration_hours=dt / 3600.0,
                    )
                )
            raw_segments.append([pt])
        else:
            raw_segments[-1].append(pt)

    segments: List[TripSegment] = []
    simplified_total = 0
    total_distance_km = 0.0

    for seg in raw_segments:
        if len(seg) < min_segment_points:
            continue
        simplified_coords = simplify_segment(seg, tolerance_m=rdp_tolerance_m)
        dist_km = _segment_distance_km(simplified_coords)
        if dist_km <= 0.05:
            continue
        year = datetime.fromtimestamp(seg[0].timestamp, tz=timezone.utc).year
        segments.append(
            TripSegment(
                year=year,
                start_ts=seg[0].timestamp,
                end_ts=seg[-1].timestamp,
                points=simplified_coords,
                distance_km=dist_km,
            )
        )
        simplified_total += len(simplified_coords)
        total_distance_km += dist_km

    stats = {
        "moving_points": len(moving),
        "excluded_points": excluded_points,
        "simplified_points": simplified_total,
        "segments": len(segments),
        "crossings": len(crossings),
        "total_distance_km": round(total_distance_km, 1),
    }
    return segments, crossings, stats
