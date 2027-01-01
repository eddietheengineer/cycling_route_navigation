# Cycling Route Navigation – Copilot Instructions

## Setup

```bash
python -m venv venv
source venv/bin/activate   # Windows: venv\Scripts\activate
pip install -r requirements.txt
```

## Running the scripts

```bash
python generate_map.py --place "Louisville, Kentucky, USA"   # writes output/roads.png and .graphml
python prune_dead_end_roads.py output/roads.graphml          # removes dead ends and draws the result
python score_roads.py output/roads_no_dead_ends.graphml       # scores how calm each road is
python make_web_map.py output/roads_scored.graphml            # makes a zoomable web page
python -m unittest discover tests
```

## Architecture

- **`road_pruning.py`** - The pruning rule. Works on the road graph only; knows nothing about images.
- **`graph_rendering.py`** - Draws one or more road graphs as colored layers.
- **`generate_map.py`** - Downloads roads, marks junctions beyond the boundary, saves the graph and draws it.
- **`prune_dead_end_roads.py`** - Loads the graph, prunes it, saves and draws the result.
- **`state_roads.py`** - Downloads official road data for Kentucky and Indiana and matches it to the graph. Each `Source` describes one state.
- **`nearby_roads.py`** - Estimates missing speed limits and traffic from the nearest recorded roads of the same kind.
- **`calm_score.py`** - The calm score. Works on plain values; knows nothing about graphs or images.
- **`score_roads.py`** - Combines these, then saves and draws the result.
- **`make_web_map.py`** - Packs the scored roads into `web_map.html`, the page template.

## Key conventions

- **Prune roads, never pixels.** See `docs/adr/0001-prune-roads-not-pixels.md`.
- **The pruning rule is defined in `docs/adr/0002-what-counts-as-a-dead-end.md`.** Change the ADR, the tests and the code together, and run the tests after any change to `road_pruning.py`.
- **The calm score is defined in `docs/adr/0005-calm-score.md`.** Change the ADR, the values and the tests together.
- **Never match roads between two graphs by position.** Projecting a graph can reorder its roads; use `(u, v, key)` or `street_key`.
- **Do not call TomTom.** See `docs/adr/0003-no-live-traffic-yet.md`.
- **Use `iter_streets` to visit roads.** OSMnx stores a two-way street as two directed edges.
- **`from __future__ import annotations`** is used in every module.
- **Output goes to `output/`**, downloads to `cache/`.
