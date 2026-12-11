# Owntracks Europe Travel Map

Downsamples multi-year Owntracks `.rec` logs and renders both a high-resolution static map of Europe (`europe_travel_map.png`) and a zoomable interactive Leaflet map (`europe_travel_map.html`).

## Downsampling Pipeline

1. **Cleanup & Timestamp Normalization**: Removes `(0, 0)` GPS dropouts and normalizes early millisecond timestamps (`tst > 1e11`, e.g. `+51682-*.rec` from Sep 2019).
2. **Stationary Collapse (`--min-step-m`, default `50m`)**: Collapses stationary/parked GPS jitter (reducing ~3.66M raw records to ~50k–70k moving points).
3. **Trip Segmentation (`--max-gap-minutes 45`, `--max-jump-km 25`)**: Splits routes on long stops, year boundaries, or sea/tunnel/logger gaps so crossings don't draw misleading road lines.
4. **Ramer-Douglas-Peucker Simplification (`--rdp-tolerance-m`, default `200m`)**: Preserves highway and road geometry at European scale while keeping vertex count small and fast to render.
5. **Optional Privacy Exclusion (`--exclude-lat`, `--exclude-lon`, `--exclude-radius-mi`, `--exclude-jitter-mi`)**: Removes all points within a radius (plus random per-crossing extra distance) around a center coordinate and splits segments cleanly without drawing connectors across the excluded zone.

## Usage

```bash
.venv/bin/python plot_europe.py --input-dir /home/glyn/Documents/owntracks/env200
```

Outputs are written to `output/`:
- `output/europe_travel_map.png` — Static Lambert Azimuthal Equal-Area map of Europe, color-coded by year
- `output/europe_travel_map.html` — Interactive Canvas-accelerated Leaflet map with per-year toggle layers
