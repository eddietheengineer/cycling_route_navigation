#!/usr/bin/env python3

from __future__ import annotations

import argparse
import os
from pathlib import Path
import sys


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

import matplotlib

matplotlib.use("Agg")

import matplotlib.pyplot as plt
import osmnx as ox


DEFAULT_PLACE = "Jefferson County, Kentucky, USA"


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Generate a black-on-white road map with OSMnx."
    )
    parser.add_argument(
        "--place",
        default=DEFAULT_PLACE,
        help=(
            "Place or boundary name to download from OpenStreetMap. Defaults to "
            "Jefferson County because the OSM Louisville city boundary contains "
            "interior holes that omit roads in incorporated municipalities."
        ),
    )
    parser.add_argument(
        "--output",
        default="louisville_roads.png",
        help="Output image path. Use .png for raster output or .svg for vector output.",
    )
    parser.add_argument(
        "--network-type",
        default="drive_service",
        choices=["all", "all_public", "bike", "drive", "drive_service", "walk"],
        help="OSMnx network type to render.",
    )
    parser.add_argument(
        "--figsize",
        type=float,
        default=16.0,
        help="Figure size in inches for both width and height.",
    )
    parser.add_argument(
        "--dpi",
        type=int,
        default=600,
        help="Raster DPI. Ignored by vector formats such as SVG.",
    )
    parser.add_argument(
        "--line-width",
        type=float,
        default=0.4,
        help="Road line width.",
    )
    parser.add_argument(
        "--workers",
        type=int,
        default=DEFAULT_WORKERS,
        help=(
            "Best-effort worker count for the numeric libraries used during "
            "projection and rendering. The OSM download itself remains a single request."
        ),
    )
    parser.add_argument(
        "--expand-miles",
        type=float,
        default=0.0,
        help="Expand the area by this many miles in each direction from the place boundary.",
    )
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    output_path = Path(args.output).expanduser().resolve()
    output_path.parent.mkdir(parents=True, exist_ok=True)

    ox.settings.use_cache = True
    ox.settings.log_console = True

    figsize = args.figsize
    if args.expand_miles > 0:
        # Get bounds of the place and expand by the specified distance
        gdf = ox.geocode_to_gdf(args.place)
        bounds = gdf.total_bounds  # [minx, miny, maxx, maxy]
        
        # Convert miles to degrees (approximate at this latitude)
        # 1 degree latitude ≈ 69 miles
        # 1 degree longitude ≈ 54 miles at ~38°N latitude (Louisville area)
        lat_expansion = args.expand_miles / 69.0
        lon_expansion = args.expand_miles / 54.0
        
        # bounds format: [minx, miny, maxx, maxy] = [west, south, east, north]
        north = bounds[3] + lat_expansion
        south = bounds[1] - lat_expansion
        east = bounds[2] + lon_expansion
        west = bounds[0] - lon_expansion
        
        # Calculate original bounds dimensions in miles
        original_lat_miles = (bounds[3] - bounds[1]) * 69.0
        original_lon_miles = (bounds[2] - bounds[0]) * 54.0
        
        # Calculate expanded bounds dimensions in miles
        expanded_lat_miles = (north - south) * 69.0
        expanded_lon_miles = (east - west) * 54.0
        
        # Scale figsize proportionally to maintain resolution per mile
        lat_scale = expanded_lat_miles / original_lat_miles if original_lat_miles > 0 else 1.0
        lon_scale = expanded_lon_miles / original_lon_miles if original_lon_miles > 0 else 1.0
        figsize = args.figsize * max(lat_scale, lon_scale)
        
        # bbox format for OSMnx: (left, bottom, right, top) = (west, south, east, north)
        bbox = (west, south, east, north)
        
        graph = ox.graph_from_bbox(
            bbox,
            network_type=args.network_type,
            simplify=True,
            retain_all=True,
            truncate_by_edge=False,
        )
        print(f"Expanded area by {args.expand_miles} miles in each direction")
        print(f"Adjusted figsize from {args.figsize} to {figsize:.1f} to maintain resolution")
    else:
        graph = ox.graph_from_place(
            args.place,
            network_type=args.network_type,
            simplify=True,
            retain_all=True,
            truncate_by_edge=False,
        )
    
    graph = ox.project_graph(graph)

    fig, ax = ox.plot_graph(
        graph,
        bgcolor="white",
        node_size=0,
        edge_color="black",
        edge_linewidth=args.line_width,
        edge_alpha=1.0,
        show=False,
        close=False,
        figsize=(figsize, figsize),
    )

    ax.set_axis_off()
    ax.set_facecolor("white")
    fig.patch.set_facecolor("white")
    fig.savefig(
        output_path,
        dpi=args.dpi,
        bbox_inches="tight",
        pad_inches=0,
        facecolor="white",
        edgecolor="white",
    )
    plt.close(fig)

    print(f"Saved map to {output_path}")


if __name__ == "__main__":
    main()
