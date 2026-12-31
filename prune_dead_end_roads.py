#!/usr/bin/env python3

from __future__ import annotations

import argparse
from pathlib import Path
import time

import osmnx as ox

from graph_rendering import MapStyle, save_road_map
from road_pruning import prune_dead_ends, street_length_m

METERS_PER_MILE = 1609.344


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Remove dead-end roads from a road graph, then draw the result."
    )
    parser.add_argument(
        "input",
        nargs="?",
        type=Path,
        default=Path("output/roads.graphml"),
        help="Road graph (.graphml) written by generate_map.py.",
    )
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    input_path = args.input.expanduser().resolve()
    if input_path.suffix.lower() != ".graphml":
        raise SystemExit(
            f"{input_path.name} is not a .graphml road graph. Pruning works on roads, "
            "not images; use the .graphml file that generate_map.py writes."
        )
    if not input_path.exists():
        raise SystemExit(f"{input_path} does not exist. Run generate_map.py first.")

    print(f"Loading {input_path}", flush=True)
    graph = ox.load_graphml(input_path)
    style = MapStyle.from_graph(graph)

    started = time.perf_counter()
    result = prune_dead_ends(graph)
    elapsed = time.perf_counter() - started
    if result.kept.number_of_edges() == 0:
        raise SystemExit("No roads left: this network has no loops and no roads leaving the area.")
    print(
        f"Pruned in {elapsed:.2f}s: "
        f"kept {street_length_m(result.kept) / METERS_PER_MILE:,.0f} miles, "
        f"removed {street_length_m(result.removed) / METERS_PER_MILE:,.0f} miles",
        flush=True,
    )

    graph_path = input_path.with_name(f"{input_path.stem}_no_dead_ends.graphml")
    pruned_map = graph_path.with_suffix(".png")
    removed_map = input_path.with_name(f"{input_path.stem}_removed.png")

    ox.save_graphml(result.kept, graph_path)
    projected = ox.project_graph(graph)
    kept = projected.edge_subgraph(result.kept.edges(keys=True))
    save_road_map(pruned_map, [(kept, "black")], extent=projected, style=style)
    save_road_map(
        removed_map,
        [(projected, "red"), (kept, "black")],
        extent=projected,
        style=style,
    )
    for path in (graph_path, pruned_map, removed_map):
        print(f"Saved {path}")


if __name__ == "__main__":
    main()
