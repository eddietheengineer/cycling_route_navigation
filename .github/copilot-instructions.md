# Cycling Route Navigation – Copilot Instructions

## Setup

```bash
python -m venv venv
source venv/bin/activate   # Windows: venv\Scripts\activate
pip install -r requirements.txt
```

## Running the scripts

```bash
# Generate a road map PNG from OSM data
python generate_map.py --place "Louisville, Kentucky, USA"

# Remove dead-end roads from the generated map
python prune_dead_end_roads.py output/roads.png

# Visualize what was removed (remaining=black, removed=red)
python visualize_removed_roads.py --original output/roads_expanded.png --pruned output/roads_no_dead_ends.png
```

## Architecture

Three independent CLI scripts form a pipeline:

1. **`generate_map.py`** – Downloads a road network via OSMnx from OpenStreetMap and renders a black-on-white PNG (or SVG). Supports bbox expansion (`--expand-miles`) which automatically scales `--figsize` to preserve resolution. OSM data is cached in `cache/` to avoid repeated downloads.

2. **`prune_dead_end_roads.py`** – Takes a black-on-white road PNG and removes dead ends using a two-pass algorithm:
   - Pass 1 (`compute_two_core_skeleton`): skeletonizes the image, then iteratively removes nodes with degree < 2 via a CSR graph (skan/scipy).
   - Pass 2 (`remove_bridge_neighborhoods`): removes "pocket neighbourhoods" — cycles reachable from the main network by only one bridge edge — using NetworkX bridge detection. Always protects the largest connected component.
   - After pruning the skeleton, `restore_width` uses a watershed segmentation to restore original road thickness.
   - Switches to a focused pruning mode (`_prune_roads_focused`) when the removal rate drops below 20 nodes/iteration for 3 consecutive iterations.

3. **`visualize_removed_roads.py`** – Overlays two road masks to produce an RGB comparison image.

## Key conventions

- **Thread count is set at module import time.** Each script runs `configure_worker_count(sys.argv)` before importing numpy/scipy/numba and sets `OMP_NUM_THREADS`, `OPENBLAS_NUM_THREADS`, `MKL_NUM_THREADS`, `NUMEXPR_NUM_THREADS`, and `VECLIB_MAXIMUM_THREADS`. Any new script that uses these libraries must follow the same pattern.

- **Road masks are `bool` numpy arrays** where `True` = road pixel. The threshold (default 128) converts a grayscale image: pixels darker than the threshold are roads. `save_mask` converts back: road pixels → 0 (black), background → 255 (white).

- **`Image.MAX_IMAGE_PIXELS = None`** is set globally in scripts that load large map images to bypass PIL's decompression-bomb guard.

- **`from __future__ import annotations`** is used in every script for deferred type evaluation.

- **Output goes to `output/`**, cache to `cache/`. Both directories are created automatically (`mkdir(parents=True, exist_ok=True)`).

- **`numpy<2` constraint is intentional** — skan and related libraries require the NumPy 1.x API.
