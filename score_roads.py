#!/usr/bin/env python3

from __future__ import annotations

import argparse
from collections import Counter
from functools import cache
from pathlib import Path

import networkx as nx
import numpy as np
import osmnx as ox
import pandas as pd
import shapely

from calm_score import (
    CAR_FREE,
    LEVELS,
    RARELY_RECORDED,
    RIDEABLE_SHOULDER_FT,
    TYPICAL,
    Road,
    calm_level,
    calm_score,
    has_bike_lane,
    osm_lanes,
    osm_speed_mph,
    road_kind,
)
from graph_rendering import MapStyle, save_road_map, street_lines
from nearby_roads import estimate_from_nearby, in_built_up_area
from road_pruning import iter_streets, street_key
from state_roads import (
    download_county_limits,
    download_state_roads,
    match_state_roads,
)

METERS_PER_MILE = 1609.344
# Colors change evenly between these scores. The middle is gold, because gray would be
# lost among the background map's own roads. Blue to orange stays readable with
# red-green color blindness. Score 0 is not on the scale: it has its own color.
COLOR_SCALE = ((1, "#d9541e"), (50, "#c4930f"), (75, "#5fa8b8"), (100, "#2166ac"))
AVOID_COLOR = "#7d0a22"
RECORDED = {"state", "osm", "county"}  # any other source is an estimate for this road
SCORE_FIELDS = (
    "calm_score",
    "calm_level",
    "speed_mph",
    "speed_source",
    "cars_per_day",
    "cars_source",
    "own_space",
)
MAP_LEGEND = {100: "100 (calmest)", 75: "75", 50: "50", 25: "25", 1: "1", 0: "0 (avoid)"}


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Score how calm each road is for cycling, then draw the result."
    )
    parser.add_argument(
        "input",
        nargs="?",
        type=Path,
        default=Path("output/roads_no_dead_ends.graphml"),
        help="Road graph (.graphml) written by prune_dead_end_roads.py.",
    )
    return parser.parse_args()


@cache
def score_color(score: int) -> str:
    if score == 0:
        return AVOID_COLOR
    scores = [at for at, _ in COLOR_SCALE]
    channels = zip(*(bytes.fromhex(color[1:]) for _, color in COLOR_SCALE))
    mixed = [round(float(np.interp(score, scores, values))) for values in channels]
    return "#" + bytes(mixed).hex()


def _first_known(*choices: tuple[float | None, str]) -> tuple[float, str]:
    return next((v, source) for v, source in choices if v is not None and pd.notna(v))


def _nearby_values(
    graph: nx.MultiDiGraph, state: pd.DataFrame, county_speeds: pd.Series
) -> pd.DataFrame:
    """Estimate speed and traffic for streets that have neither recorded."""
    streets = [tags for _, _, tags in iter_streets(graph)]
    kinds = np.array([road_kind(tags) for tags in streets], dtype=object)
    lines = np.array([shapely.LineString(line) for line in street_lines(graph)])
    middles = shapely.line_interpolate_point(lines, 0.5, normalized=True)
    points = shapely.get_coordinates(middles)

    osm_speeds = pd.Series([osm_speed_mph(tags) for tags in streets], dtype=float)
    speeds = state["speed_mph"].fillna(osm_speeds).fillna(county_speeds).to_numpy()
    cars = state["cars_per_day"].to_numpy(dtype=float)
    often_recorded = ~np.isin(kinds, [*CAR_FREE, *RARELY_RECORDED])
    # Country lanes are often called residential, and are faster than city streets.
    country_lane = kinds == "residential"
    is_street = ~np.isin(kinds, [*CAR_FREE, "service"])
    country_lane[is_street] &= ~in_built_up_area(
        points[is_street], shapely.length(lines[is_street])
    )
    found = {
        "speed_mph": (speeds, often_recorded | country_lane),
        "cars_per_day": (cars, often_recorded),
    }
    nearby = pd.DataFrame(np.nan, index=range(len(streets)), columns=list(found))
    for column, (values, wanted) in found.items():
        nearby.loc[wanted, column] = estimate_from_nearby(
            points[wanted], kinds[wanted].astype(str), values[wanted]
        )
    return nearby


def score_streets(
    graph: nx.MultiDiGraph,
    state: pd.DataFrame,
    county_speeds: pd.Series | None = None,
) -> None:
    """Add calm_score, calm_level and the values behind them to every road.

    ``state`` and ``county_speeds`` have one row per street, from
    ``match_state_roads``. ``graph`` must be projected, in meters.
    """
    results = {}
    if county_speeds is None:
        county_speeds = pd.Series(np.nan, index=state.index)
    nearby = _nearby_values(graph, state, county_speeds)
    for (u, v, tags), known, county_speed, near in zip(
        iter_streets(graph),
        state.itertuples(),
        county_speeds,
        nearby.itertuples(),
        strict=True,
    ):
        kind = road_kind(tags)
        if kind in CAR_FREE:
            score = calm_score(Road(kind, 0, 0))
            values = {"calm_score": score, "calm_level": calm_level(score)}
        else:
            typical_speed, typical_cars = TYPICAL[kind]
            speed, speed_source = _first_known(
                (known.speed_mph, "state"),
                (osm_speed_mph(tags), "osm"),
                (county_speed, "county"),
                (known.legal_speed_mph, "legal"),
                (near.speed_mph, "nearby"),
                (typical_speed, "typical"),
            )
            cars, cars_source = _first_known(
                (known.cars_per_day, "state"),
                (near.cars_per_day, "nearby"),
                (typical_cars, "typical"),
            )
            lanes = known.lanes if pd.notna(known.lanes) else osm_lanes(tags)
            own_space = has_bike_lane(tags) or known.shoulder_ft >= RIDEABLE_SHOULDER_FT
            cars_known = cars_source != "typical" or kind in RARELY_RECORDED
            score = calm_score(Road(kind, speed, cars, lanes, own_space, cars_known))
            values = {
                "calm_score": score,
                "calm_level": calm_level(score),
                "speed_mph": round(speed),
                "speed_source": speed_source,
                "cars_per_day": round(cars),
                "cars_source": cars_source,
                "own_space": bool(own_space),
            }
        results[street_key(u, v, tags)] = values

    for u, v, tags in graph.edges(data=True):
        tags.update(results[street_key(u, v, tags)])


def copy_scores(scored: nx.MultiDiGraph, graph: nx.MultiDiGraph) -> None:
    """Copy scores road by road: projecting a graph can reorder its roads."""
    for u, v, key, tags in graph.edges(keys=True, data=True):
        source = scored.edges[u, v, key]
        tags.update({name: source[name] for name in SCORE_FIELDS if name in source})


def print_summary(graph: nx.MultiDiGraph) -> None:
    miles: Counter = Counter()
    for _, _, tags in iter_streets(graph):
        length = float(tags["length"]) / METERS_PER_MILE
        miles[tags["calm_level"]] += length
        if "cars_source" in tags and road_kind(tags) != "service":
            miles["streets"] += length
            miles["speed known"] += length * (tags["speed_source"] in RECORDED)
            miles["cars known"] += length * (tags["cars_source"] in RECORDED)
    print("Miles: " + ", ".join(f"{level} {miles[level]:,.0f}" for level in LEVELS))
    if miles["streets"]:
        print(
            f"Speed limit known for {miles['speed known'] / miles['streets']:.0%} of street "
            f"miles, traffic count for {miles['cars known'] / miles['streets']:.0%}. "
            "The rest are estimated. (Driveways and parking aisles are not counted here.)"
        )


def main() -> None:
    args = parse_args()
    input_path = args.input.expanduser().resolve()
    if input_path.suffix.lower() != ".graphml" or not input_path.exists():
        raise SystemExit(
            f"{input_path} is not a road graph. Run generate_map.py and "
            "prune_dead_end_roads.py first."
        )

    print(f"Loading {input_path}", flush=True)
    graph = ox.load_graphml(input_path)
    style = MapStyle.from_graph(graph)
    bounds = ox.graph_to_gdfs(graph, edges=False).total_bounds

    print("Getting official road data for Kentucky and Indiana", flush=True)
    state = download_state_roads(tuple(bounds))
    if state.empty:
        print("No official road data here (only Kentucky and Indiana are covered).")
    projected = ox.project_graph(graph)
    county = download_county_limits(tuple(bounds))
    score_streets(
        projected,
        match_state_roads(projected, state),
        match_state_roads(projected, county)["speed_mph"],
    )
    copy_scores(projected, graph)
    print_summary(graph)

    stem = input_path.stem.removesuffix("_no_dead_ends")
    graph_path = input_path.with_name(f"{stem}_scored.graphml")
    map_path = input_path.with_name(f"{stem}_calm.png")
    ox.save_graphml(graph, graph_path)

    edges_at: dict[int, list] = {}
    for u, v, key, score in projected.edges(keys=True, data="calm_score"):
        edges_at.setdefault(score, []).append((u, v, key))
    save_road_map(
        map_path,
        [
            (projected.edge_subgraph(edges_at[score]), score_color(score))
            for score in sorted(edges_at, reverse=True)
        ],
        extent=projected,
        style=style,
        legend={label: score_color(score) for score, label in MAP_LEGEND.items()},
    )
    print(f"Saved {graph_path}\nSaved {map_path}")


if __name__ == "__main__":
    main()
