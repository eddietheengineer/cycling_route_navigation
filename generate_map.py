#!/usr/bin/env python3

from __future__ import annotations

import argparse
import json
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

import numpy as np
import osmnx as ox
from PIL import Image

from graph_rendering import save_graph_to_path


DEFAULT_PLACE = "Jefferson County, Kentucky, USA"
RASTER_IMAGE_EXTENSIONS = {".png", ".jpg", ".jpeg", ".bmp", ".tif", ".tiff"}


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
        default="output/roads.png",
        help="Output image path. Use .png for raster output or .svg for vector output.",
    )
    parser.add_argument(
        "--network-type",
        default="bike",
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
    parser.add_argument(
        "--graph-output",
        help=(
            "Optional GraphML output path. Defaults to the image path with a .graphml "
            "suffix so the traffic renderer can reuse the original road graph."
        ),
    )
    parser.add_argument(
        "--metadata-output",
        help=(
            "Optional JSON metadata path. Defaults to the image path with a .map.json "
            "suffix."
        ),
    )
    parser.add_argument(
        "--mask-output",
        help=(
            "Optional compressed road-mask artifact path (.npz). Defaults to the "
            "image path with a .mask.npz suffix for raster outputs."
        ),
    )
    return parser.parse_args()


def save_mask_artifact(
    image_path: Path, mask_output: Path, map_metadata: Path, threshold: int = 128
) -> None:
    with Image.open(image_path) as image:
        mask = np.asarray(image.convert("L")) < threshold
    mask_output.parent.mkdir(parents=True, exist_ok=True)
    np.savez_compressed(
        mask_output,
        mask=mask,
        source_image=str(image_path),
        map_metadata=str(map_metadata),
        threshold=threshold,
    )


def main() -> None:
    args = parse_args()
    output_path = Path(args.output).expanduser().resolve()
    output_path.parent.mkdir(parents=True, exist_ok=True)
    graph_output = (
        Path(args.graph_output).expanduser().resolve()
        if args.graph_output
        else output_path.with_name(f"{output_path.stem}.graphml")
    )
    metadata_output = (
        Path(args.metadata_output).expanduser().resolve()
        if args.metadata_output
        else output_path.with_name(f"{output_path.stem}.map.json")
    )
    output_is_raster = output_path.suffix.lower() in RASTER_IMAGE_EXTENSIONS
    if args.mask_output:
        if not output_is_raster:
            raise ValueError(
                "Cannot generate --mask-output from a non-raster image output. "
                "Use a raster format like .png."
            )
        mask_output = Path(args.mask_output).expanduser().resolve()
    elif output_is_raster:
        mask_output = output_path.with_name(f"{output_path.stem}.mask.npz")
    else:
        mask_output = None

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

    ox.save_graphml(graph, graph_output)
    save_graph_to_path(
        graph,
        edge_colors="black",
        figsize=figsize,
        dpi=args.dpi,
        line_width=args.line_width,
        output_path=output_path,
    )
    if mask_output is not None:
        save_mask_artifact(output_path, mask_output, metadata_output)

    metadata = {
        "place": args.place,
        "network_type": args.network_type,
        "figsize": figsize,
        "dpi": args.dpi,
        "line_width": args.line_width,
        "expand_miles": args.expand_miles,
        "graph_output": str(graph_output),
        "output": str(output_path),
        "mask_output": str(mask_output) if mask_output is not None else None,
    }
    metadata_output.write_text(json.dumps(metadata, indent=2, sort_keys=True))

    print(f"Saved map to {output_path}")
    if mask_output is not None:
        print(f"Saved mask artifact to {mask_output}")
    print(f"Saved graph to {graph_output}")
    print(f"Saved metadata to {metadata_output}")


if __name__ == "__main__":
    main()
