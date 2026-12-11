#!/usr/bin/env python3
"""CLI tool to downsample Owntracks .rec logs and plot European travel maps."""

from __future__ import annotations

import argparse
import os
import time

from downsample import downsample_tracks
from owntracks_parser import load_all_points
from render_maps import KM_TO_MI, render_interactive_map, render_static_map


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Downsample multi-year Owntracks .rec files and plot travel across Europe."
    )
    parser.add_argument(
        "--input-dir",
        default="/home/glyn/Documents/owntracks/env200",
        help="Directory containing Owntracks .rec files (default: %(default)s)",
    )
    parser.add_argument(
        "--output-dir",
        default=os.path.join(os.path.dirname(os.path.abspath(__file__)), "output"),
        help="Directory to write generated maps (default: %(default)s)",
    )
    parser.add_argument(
        "--min-step-m",
        type=float,
        default=50.0,
        help="Minimum movement in meters before keeping the next point (default: %(default)s)",
    )
    parser.add_argument(
        "--rdp-tolerance-m",
        type=float,
        default=200.0,
        help="Ramer-Douglas-Peucker simplification tolerance in meters (default: %(default)s)",
    )
    parser.add_argument(
        "--max-gap-minutes",
        type=float,
        default=45.0,
        help="Split into a new segment if time gap exceeds this many minutes (default: %(default)s)",
    )
    parser.add_argument(
        "--max-jump-km",
        type=float,
        default=25.0,
        help="Split segment if consecutive step exceeds this distance in km (default: %(default)s)",
    )
    parser.add_argument(
        "--no-crossings",
        action="store_true",
        help="Hide dashed ferry/tunnel/gap connectors between segments",
    )
    parser.add_argument(
        "--dpi",
        type=int,
        default=300,
        help="DPI for the static PNG map (default: %(default)s)",
    )
    parser.add_argument(
        "--static-only",
        action="store_true",
        help="Only generate the static PNG map",
    )
    parser.add_argument(
        "--interactive-only",
        action="store_true",
        help="Only generate the interactive HTML map",
    )
    parser.add_argument(
        "--exclude-lat",
        type=float,
        default=None,
        help="Optional privacy zone center latitude",
    )
    parser.add_argument(
        "--exclude-lon",
        type=float,
        default=None,
        help="Optional privacy zone center longitude",
    )
    parser.add_argument(
        "--exclude-radius-mi",
        type=float,
        default=0.0,
        help="Remove all points within this radius (miles) of the privacy center (default: %(default)s)",
    )
    parser.add_argument(
        "--exclude-jitter-mi",
        type=float,
        default=8.0,
        help="Random extra distance (miles) beyond exclude-radius-mi per crossing so endpoints do not trace a circle (default: %(default)s)",
    )
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    os.makedirs(args.output_dir, exist_ok=True)

    t0 = time.perf_counter()
    print(f"Loading .rec files from {args.input_dir} ...")
    points, load_stats = load_all_points(args.input_dir)
    t1 = time.perf_counter()
    print(
        f"Loaded {load_stats['raw_valid_points']:,} valid points "
        f"({load_stats['deduped_points']:,} unique timestamps) from {load_stats['file_count']} files "
        f"in {t1 - t0:.2f}s"
    )

    exclude_center = None
    if args.exclude_lat is not None and args.exclude_lon is not None and args.exclude_radius_mi > 0:
        exclude_center = (args.exclude_lat, args.exclude_lon)

    segments, crossings, ds_stats = downsample_tracks(
        points,
        min_step_m=args.min_step_m,
        max_gap_minutes=args.max_gap_minutes,
        max_jump_km=args.max_jump_km,
        rdp_tolerance_m=args.rdp_tolerance_m,
        exclude_center=exclude_center,
        exclude_radius_mi=args.exclude_radius_mi,
        exclude_jitter_mi=args.exclude_jitter_mi,
    )
    t2 = time.perf_counter()

    combined_stats = {**load_stats, **ds_stats}
    reduction = (
        100.0 * (1.0 - ds_stats["simplified_points"] / load_stats["raw_valid_points"])
        if load_stats["raw_valid_points"]
        else 0.0
    )
    excluded_note = (
        f", {ds_stats['excluded_points']:,} privacy-excluded"
        if ds_stats.get("excluded_points")
        else ""
    )
    print(
        f"Downsampled in {t2 - t1:.2f}s: "
        f"{ds_stats['moving_points']:,} moving points{excluded_note} -> "
        f"{ds_stats['simplified_points']:,} RDP vertices ({reduction:.2f}% reduction), "
        f"{ds_stats['segments']:,} segments, ~{ds_stats['total_distance_km'] * KM_TO_MI:,.1f} mi"
    )

    show_crossings = not args.no_crossings

    if not args.interactive_only:
        png_path = os.path.join(args.output_dir, "europe_travel_map.png")
        print(f"Rendering static map -> {png_path} ...")
        render_static_map(
            segments,
            crossings,
            png_path,
            combined_stats,
            show_crossings=show_crossings,
            dpi=args.dpi,
        )
        print(f"Saved static map in {time.perf_counter() - t2:.2f}s")

    if not args.static_only:
        t3 = time.perf_counter()
        html_path = os.path.join(args.output_dir, "europe_travel_map.html")
        print(f"Rendering interactive map -> {html_path} ...")
        render_interactive_map(
            segments,
            crossings,
            html_path,
            combined_stats,
            show_crossings=show_crossings,
        )
        print(f"Saved interactive map in {time.perf_counter() - t3:.2f}s")


if __name__ == "__main__":
    main()
