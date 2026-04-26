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

import numpy as np
from PIL import Image

# Increase PIL's max image size limit to handle large maps
Image.MAX_IMAGE_PIXELS = None


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Visualize removed roads in red and remaining roads in black."
    )
    parser.add_argument(
        "--original",
        default="louisville_roads_expanded.png",
        help="Path to the original road map.",
    )
    parser.add_argument(
        "--pruned",
        default="louisville_roads_no_dead_ends.png",
        help="Path to the pruned road map.",
    )
    parser.add_argument(
        "--output",
        default="louisville_roads_removed_visualization.png",
        help="Output PNG path.",
    )
    parser.add_argument(
        "--threshold",
        type=int,
        default=128,
        help="Pixels darker than this grayscale value are treated as roads.",
    )
    parser.add_argument(
        "--workers",
        type=int,
        default=DEFAULT_WORKERS,
        help="Best-effort worker count for numeric libraries.",
    )
    return parser.parse_args()


def load_road_mask(image_path: Path, threshold: int) -> np.ndarray:
    """Load a road mask from an image file."""
    grayscale = Image.open(image_path).convert("L")
    return np.asarray(grayscale) < threshold


def main() -> None:
    args = parse_args()
    original_path = Path(args.original).expanduser().resolve()
    pruned_path = Path(args.pruned).expanduser().resolve()
    output_path = Path(args.output).expanduser().resolve()

    # Load road masks
    original_roads = load_road_mask(original_path, args.threshold)
    pruned_roads = load_road_mask(pruned_path, args.threshold)

    # Identify removed roads (in original but not in pruned)
    removed_roads = original_roads & ~pruned_roads
    remaining_roads = pruned_roads

    # Create RGB image
    height, width = original_roads.shape
    image = np.ones((height, width, 3), dtype=np.uint8) * 255  # White background

    # Color remaining roads black
    image[remaining_roads] = [0, 0, 0]

    # Color removed roads red
    image[removed_roads] = [255, 0, 0]

    # Save the result
    output_path.parent.mkdir(parents=True, exist_ok=True)
    Image.fromarray(image).save(output_path)
    print(f"Saved visualization to {output_path}")


if __name__ == "__main__":
    main()
