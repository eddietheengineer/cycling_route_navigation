#!/usr/bin/env python3
"""Turn scored roads into one web page with a zoomable map."""

from __future__ import annotations

import argparse
import base64
import gzip
import json
from pathlib import Path

import networkx as nx
import numpy as np
import osmnx as ox
import shapely

from calm_score import CAR_FREE, road_kind
from graph_rendering import street_lines
from road_pruning import iter_streets
from score_roads import AVOID_COLOR, COLOR_SCALE, RECORDED, score_color

TEMPLATE = Path(__file__).with_name("web_map.html")
# Coordinates are stored as whole steps of this many degrees (about 1 m).
STEP_DEG = 1e-5
SIMPLIFY_DEG = 2e-5
LOCAL = {"residential", "living_street"}
GRAY = "#b5b5b5"
# Level, label, and the scores to show in the legend from left to right.
LEGEND = (
    ("calm", "Calm (85-100)", (85, 100)),
    ("okay", "Okay (50-84)", (50, 75, 84)),
    ("busy", "Busy (1-49)", (1, 49)),
    ("avoid", "Avoid (0)", (0, 0)),
)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Make a zoomable web page from scored roads."
    )
    parser.add_argument(
        "input",
        nargs="?",
        type=Path,
        default=Path("output/roads_scored.graphml"),
        help="Road graph (.graphml) written by score_roads.py.",
    )
    parser.add_argument(
        "--gray-assumed",
        action="store_true",
        help="Draw roads in gray, without a score, if their speed limit or traffic "
        "count is assumed. Writes a separate page.",
    )
    return parser.parse_args()


def road_group(kind: str) -> str:
    """Decides how far in you have to zoom before a road is drawn."""
    if kind in CAR_FREE:
        return "path"
    if kind == "service":
        return "service"
    return "local" if kind in LOCAL else "main"


def is_assumed(tags: dict) -> bool:
    """True if the speed limit or traffic count is an estimate."""
    return "speed_mph" in tags and not (
        tags["speed_source"] in RECORDED and tags["cars_source"] in RECORDED
    )


def web_map_data(graph: nx.MultiDiGraph, gray_assumed: bool = False) -> dict:
    """Return the streets of an unprojected scored graph in a compact form.

    Each road is [line, name, kind, group, score, level, speed, speed source, cars,
    cars source, own space]. A line is x, y, then the steps to each next point.
    """
    shapes = [shapely.LineString(points) for points in street_lines(graph)]
    lines = shapely.simplify(np.array(shapes, dtype=object), SIMPLIFY_DEG)
    roads = []
    for (_, _, tags), line in zip(iter_streets(graph), lines, strict=True):
        steps = np.rint(shapely.get_coordinates(line) / STEP_DEG).astype(int)
        steps[1:] -= steps[:-1].copy()
        name = tags.get("name") or ""
        kind = road_kind(tags)
        road = [
            steps.ravel().tolist(),
            " / ".join(name) if isinstance(name, list) else name,
            kind,
            road_group(kind),
            int(tags["calm_score"]),
            "assumed" if gray_assumed and is_assumed(tags) else tags["calm_level"],
        ]
        if "speed_mph" in tags:
            road += [
                int(tags["speed_mph"]),
                tags["speed_source"],
                int(tags["cars_per_day"]),
                tags["cars_source"],
                str(tags["own_space"]) == "True",
            ]
        roads.append(road)
    west, south, east, north = shapely.total_bounds(lines).tolist()
    return {"step": STEP_DEG, "bounds": [west, south, east, north], "roads": roads}


def web_page(data: dict) -> str:
    packed = gzip.compress(json.dumps(data, separators=(",", ":")).encode())
    levels = [
        [level, label, [score_color(score) for score in scores]]
        for level, label, scores in LEGEND
    ]
    if any(road[5] == "assumed" for road in data["roads"]):
        levels.append(["assumed", "Not enough data", [GRAY, GRAY]])
    return (
        TEMPLATE.read_text(encoding="utf-8")
        .replace("__LEVELS__", json.dumps(levels))
        .replace("__SCALE__", json.dumps(COLOR_SCALE))
        .replace("__AVOID__", json.dumps(AVOID_COLOR))
        .replace("__GRAY__", json.dumps(GRAY))
        .replace("__DATA__", base64.b64encode(packed).decode())
    )


def main() -> None:
    args = parse_args()
    input_path = args.input.expanduser().resolve()
    if input_path.suffix.lower() != ".graphml" or not input_path.exists():
        raise SystemExit(f"{input_path} is not a road graph. Run score_roads.py first.")

    print(f"Loading {input_path}", flush=True)
    graph = ox.load_graphml(input_path)
    if not all("calm_score" in tags for _, _, tags in graph.edges(data=True)):
        raise SystemExit(f"{input_path.name} has no scores. Run score_roads.py first.")
    data = web_map_data(graph, args.gray_assumed)

    ending = "_calm_known.html" if args.gray_assumed else "_calm.html"
    output_path = input_path.with_name(
        input_path.stem.removesuffix("_scored") + ending
    )
    output_path.write_text(web_page(data), encoding="utf-8")
    size_mb = output_path.stat().st_size / 1e6
    print(f"Saved {len(data['roads']):,} roads to {output_path} ({size_mb:.0f} MB)")


if __name__ == "__main__":
    main()
