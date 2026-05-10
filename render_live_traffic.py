#!/usr/bin/env python3

from __future__ import annotations

import argparse
import concurrent.futures
import functools
import json
import os
from pathlib import Path
import sys
import time
import urllib.error
import urllib.parse
import urllib.request


THREAD_ENV_VARS = (
    "OMP_NUM_THREADS",
    "OPENBLAS_NUM_THREADS",
    "MKL_NUM_THREADS",
    "NUMEXPR_NUM_THREADS",
    "VECLIB_MAXIMUM_THREADS",
)


def configure_worker_count(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(add_help=False)
    parser.add_argument("--workers", type=int, default=max(1, os.cpu_count() or 1))
    args, _ = parser.parse_known_args(argv)
    workers = max(1, args.workers)
    for env_var in THREAD_ENV_VARS:
        os.environ[env_var] = str(workers)
    return workers


DEFAULT_WORKERS = configure_worker_count(sys.argv[1:])

import numpy as np
import osmnx as ox
from PIL import Image

from graph_rendering import render_graph_image


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Render a pruned road map with live traffic colors."
    )
    parser.add_argument(
        "--artifact",
        default="output/roads_no_dead_ends.npz",
        help="Compressed pruning artifact produced by prune_dead_end_roads.py.",
    )
    parser.add_argument(
        "--output",
        help=(
            "Output PNG path. Defaults to the artifact path with a "
            "_live_traffic.png suffix."
        ),
    )
    parser.add_argument(
        "--graph",
        help=(
            "Optional GraphML path for the original road graph. Defaults to the path "
            "recorded in the pruning artifact's metadata."
        ),
    )
    parser.add_argument(
        "--api-key",
        help="TomTom API key. If omitted, the TOMTOM_TRAFFIC_API_KEY environment variable is used.",
    )
    parser.add_argument(
        "--api-key-env",
        default="TOMTOM_TRAFFIC_API_KEY",
        help="Environment variable containing the TomTom API key.",
    )
    parser.add_argument(
        "--style",
        default="absolute",
        choices=["absolute", "relative", "relative0", "relative0-dark", "relative-delay", "reduced-sensitivity"],
        help="TomTom traffic flow style.",
    )
    parser.add_argument(
        "--zoom",
        type=int,
        default=10,
        help="TomTom flow segment zoom level.",
    )
    parser.add_argument(
        "--traffic-workers",
        type=int,
        default=8,
        help="Concurrent HTTP requests to use when fetching live traffic segments.",
    )
    parser.add_argument(
        "--unit",
        default="kmph",
        choices=["kmph", "mph"],
        help="Speed unit requested from TomTom.",
    )
    return parser.parse_args()


def load_artifact(artifact_path: Path) -> dict[str, object]:
    with np.load(artifact_path, allow_pickle=False) as data:
        return {key: data[key] for key in data.files}


def load_metadata(metadata_path: Path) -> dict[str, object]:
    return json.loads(metadata_path.read_text())


def midpoint_latlon(geometry) -> tuple[float, float]:
    midpoint = geometry.interpolate(0.5, normalized=True)
    return float(midpoint.y), float(midpoint.x)


def _traffic_color(ratio: float) -> str:
    ratio = float(max(0.0, min(1.0, ratio)))
    red = np.array([215, 48, 39], dtype=float)
    yellow = np.array([253, 174, 97], dtype=float)
    green = np.array([26, 152, 80], dtype=float)
    if ratio <= 0.5:
        t = ratio / 0.5
        rgb = red * (1.0 - t) + yellow * t
    else:
        t = (ratio - 0.5) / 0.5
        rgb = yellow * (1.0 - t) + green * t
    return "#%02x%02x%02x" % tuple(int(round(v)) for v in rgb)


class TomTomTrafficClient:
    def __init__(self, api_key: str, *, style: str, zoom: int, unit: str) -> None:
        self.api_key = api_key
        self.style = style
        self.zoom = zoom
        self.unit = unit

    @functools.lru_cache(maxsize=8192)
    def fetch_segment(self, lat: float, lon: float) -> dict[str, object]:
        query = urllib.parse.urlencode(
            {
                "key": self.api_key,
                "point": f"{lat:.6f},{lon:.6f}",
                "format": "json",
                "unit": self.unit,
            }
        )
        url = (
            f"https://api.tomtom.com/traffic/services/4/flowSegmentData/"
            f"{self.style}/{self.zoom}/json?{query}"
        )
        request = urllib.request.Request(url, method="GET")
        try:
            with urllib.request.urlopen(request, timeout=30) as response:
                payload = json.load(response)
        except urllib.error.HTTPError as error:
            raise RuntimeError(
                f"TomTom traffic request failed for {lat:.6f},{lon:.6f}: "
                f"HTTP {error.code}"
            ) from error
        except urllib.error.URLError as error:
            raise RuntimeError(
                f"TomTom traffic request failed for {lat:.6f},{lon:.6f}: {error.reason}"
            ) from error

        if "flowSegmentData" in payload:
            return payload["flowSegmentData"]
        if "detailedError" in payload:
            error_details = payload["detailedError"]
            raise RuntimeError(
                f"TomTom traffic returned an error for {lat:.6f},{lon:.6f}: "
                f"{error_details.get('code')}: {error_details.get('message')}"
            )
        raise RuntimeError(
            f"TomTom traffic returned an unexpected payload for {lat:.6f},{lon:.6f}"
        )


def traffic_color_for_segment(segment: dict[str, object]) -> str:
    if segment.get("roadClosure"):
        return "#7f0000"

    current_speed = float(segment.get("currentSpeed") or 0.0)
    free_flow_speed = float(segment.get("freeFlowSpeed") or 0.0)
    if free_flow_speed <= 0:
        return "#1a9850"
    return _traffic_color(current_speed / free_flow_speed)


def _extract_graph_path(
    artifact: dict[str, object], explicit_graph: str | None
) -> Path:
    if explicit_graph:
        return Path(explicit_graph).expanduser().resolve()

    metadata_value = artifact.get("map_metadata")
    if metadata_value is None:
        raise ValueError(
            "The pruning artifact does not contain map metadata and no --graph path was provided."
        )
    metadata_path = Path(str(metadata_value)).expanduser().resolve()
    metadata = load_metadata(metadata_path)
    graph_output = metadata.get("graph_output")
    if graph_output is None:
        raise ValueError(
            f"Map metadata {metadata_path} does not contain a graph_output path."
        )
    return Path(str(graph_output)).expanduser().resolve()


def _extract_render_params(metadata: dict[str, object]) -> tuple[float, int, float]:
    try:
        figsize = float(metadata["figsize"])
        dpi = int(metadata["dpi"])
        line_width = float(metadata["line_width"])
    except KeyError as error:
        raise ValueError(
            "Map metadata is missing figsize, dpi, or line_width required for rendering."
        ) from error
    return figsize, dpi, line_width


def main() -> None:
    args = parse_args()
    artifact_path = Path(args.artifact).expanduser().resolve()
    output_path = (
        Path(args.output).expanduser().resolve()
        if args.output
        else artifact_path.with_name(f"{artifact_path.stem}_live_traffic.png")
    )
    artifact = load_artifact(artifact_path)

    mask = np.asarray(artifact["mask"], dtype=bool)
    metadata_path = Path(str(artifact["map_metadata"])).expanduser().resolve()
    metadata = load_metadata(metadata_path)
    graph_path = _extract_graph_path(artifact, args.graph)
    figsize, dpi, line_width = _extract_render_params(metadata)

    api_key = args.api_key or os.getenv(args.api_key_env)
    if not api_key:
        raise ValueError(
            f"Missing TomTom API key. Set --api-key or {args.api_key_env}."
        )

    graph = ox.load_graphml(graph_path)
    edges = ox.graph_to_gdfs(graph, nodes=False, fill_edge_geometry=True)
    if edges.empty:
        raise ValueError(f"Graph {graph_path} has no edges to render.")

    traffic_client = TomTomTrafficClient(
        api_key,
        style=args.style,
        zoom=args.zoom,
        unit=args.unit,
    )

    points: list[tuple[float, float]] = []
    for geometry in edges.geometry:
        points.append(midpoint_latlon(geometry))

    rounded_points: dict[tuple[float, float], tuple[float, float]] = {}
    for lat, lon in points:
        rounded_points.setdefault((round(lat, 5), round(lon, 5)), (lat, lon))

    total_requests = len(rounded_points)
    if total_requests == 0:
        raise ValueError("Graph did not produce any segment sample points for traffic.")
    progress_interval = max(1, total_requests // 20)  # ~5% increments
    fetch_started = time.perf_counter()
    print(
        f"Fetching live traffic for {total_requests} unique road segments...",
        flush=True,
    )
    with concurrent.futures.ThreadPoolExecutor(max_workers=args.traffic_workers) as executor:
        future_to_point = {
            executor.submit(traffic_client.fetch_segment, lat, lon): (lat, lon)
            for lat, lon in rounded_points.values()
        }
        samples: dict[tuple[float, float], dict[str, object]] = {}
        completed = 0
        for future in concurrent.futures.as_completed(future_to_point):
            lat, lon = future_to_point[future]
            samples[(round(lat, 5), round(lon, 5))] = future.result()
            completed += 1
            if (
                completed == 1
                or completed == total_requests
                or completed % progress_interval == 0
            ):
                elapsed = time.perf_counter() - fetch_started
                rate = completed / elapsed if elapsed > 0 else 0.0
                remaining = total_requests - completed
                eta_seconds = remaining / rate if rate > 0 else float("inf")
                eta_display = f"{eta_seconds:.1f}s" if eta_seconds != float("inf") else "unknown"
                print(
                    f"Traffic fetch progress: {completed}/{total_requests} "
                    f"({(completed / total_requests) * 100:.0f}%) "
                    f"- ETA {eta_display}",
                    flush=True,
                )

    edge_colors = [
        traffic_color_for_segment(samples[(round(lat, 5), round(lon, 5))])
        for lat, lon in points
    ]

    rendered = render_graph_image(
        graph,
        edge_colors=edge_colors,
        figsize=figsize,
        dpi=dpi,
        line_width=line_width,
    )
    rgba = np.asarray(rendered).copy()
    if rgba.shape[:2] != mask.shape:
        raise ValueError(
            f"Rendered image shape {rgba.shape[:2]} does not match pruned mask shape {mask.shape}."
        )

    rgba[~mask] = [255, 255, 255, 255]
    output_path.parent.mkdir(parents=True, exist_ok=True)
    Image.fromarray(rgba, mode="RGBA").save(output_path)
    print(f"Saved live traffic overlay to {output_path}")


if __name__ == "__main__":
    main()
