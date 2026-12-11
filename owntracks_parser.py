"""Parse and clean Owntracks .rec files."""

from __future__ import annotations

import glob
import json
import os
from dataclasses import dataclass
from typing import Iterator, List


@dataclass(frozen=True, slots=True)
class TrackPoint:
    """A single valid GPS location record."""

    timestamp: float  # Unix seconds (UTC)
    lat: float
    lon: float


def iter_rec_files(input_dir: str) -> List[str]:
    """Return sorted list of .rec file paths in input_dir."""
    pattern = os.path.join(input_dir, "*.rec")
    files = sorted(glob.glob(pattern))
    if not files:
        raise FileNotFoundError(f"No .rec files found in {input_dir}")
    return files


def parse_rec_file(path: str) -> Iterator[TrackPoint]:
    """Yield cleaned TrackPoint records from one Owntracks .rec file."""
    with open(path, "r", encoding="utf-8", errors="replace") as fh:
        for line in fh:
            parts = line.split("\t", 2)
            if len(parts) < 3:
                continue
            payload = parts[2].strip()
            if not payload or '"_type":"location"' not in payload and '"_type": "location"' not in payload:
                # Fast pre-check before json.loads; still handles spaced JSON if needed
                if '"location"' not in payload:
                    continue
            try:
                data = json.loads(payload)
            except json.JSONDecodeError:
                continue

            if data.get("_type") != "location":
                continue

            lat = data.get("lat")
            lon = data.get("lon")
            tst = data.get("tst")
            if lat is None or lon is None or tst is None:
                continue

            try:
                lat_f = float(lat)
                lon_f = float(lon)
                tst_f = float(tst)
            except (TypeError, ValueError):
                continue

            # Filter null-island / invalid coordinates
            if lat_f == 0.0 and lon_f == 0.0:
                continue
            if not (-90.0 <= lat_f <= 90.0 and -180.0 <= lon_f <= 180.0):
                continue

            # Normalize millisecond timestamps (e.g. early 2019 +51682-*.rec files)
            if tst_f > 1e11:
                tst_f /= 1000.0

            yield TrackPoint(timestamp=tst_f, lat=lat_f, lon=lon_f)


def load_all_points(input_dir: str) -> tuple[List[TrackPoint], dict]:
    """Load, clean, sort, and deduplicate all location records from input_dir."""
    files = iter_rec_files(input_dir)
    points: List[TrackPoint] = []
    for path in files:
        points.extend(parse_rec_file(path))

    raw_count = len(points)
    points.sort(key=lambda p: p.timestamp)

    # Deduplicate identical timestamps (keep first occurrence)
    deduped: List[TrackPoint] = []
    last_ts = None
    for pt in points:
        if pt.timestamp != last_ts:
            deduped.append(pt)
            last_ts = pt.timestamp

    stats = {
        "file_count": len(files),
        "raw_valid_points": raw_count,
        "deduped_points": len(deduped),
    }
    return deduped, stats
