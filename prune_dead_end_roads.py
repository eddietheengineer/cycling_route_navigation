#!/usr/bin/env python3

from __future__ import annotations

import argparse
from collections import deque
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
from scipy import ndimage as ndi
from skan import csr
from skimage import morphology, segmentation

# Increase PIL's image pixel limit to handle large images
Image.MAX_IMAGE_PIXELS = None


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Remove dead-end roads from a black-on-white road PNG."
    )
    parser.add_argument(
        "input",
        nargs="?",
        default="output/roads_expanded.png",
        help="Input PNG path.",
    )
    parser.add_argument(
        "--output",
        default="output/roads_no_dead_ends.png",
        help="Output PNG path.",
    )
    parser.add_argument(
        "--reference",
        help="Reference image to match output resolution to. If provided, output will be rescaled to match the reference's resolution.",
    )
    parser.add_argument(
        "--threshold",
        type=int,
        default=128,
        help="Pixels darker than this grayscale value are treated as roads.",
    )
    parser.add_argument(
        "--centerline-only",
        action="store_true",
        help="Write the pruned skeleton instead of restoring the original road width.",
    )
    parser.add_argument(
        "--max-iterations",
        type=int,
        default=64,
        help="Maximum number of iterative dead-end pruning passes to run.",
    )
    parser.add_argument(
        "--workers",
        type=int,
        default=DEFAULT_WORKERS,
        help=(
            "Best-effort worker count for the numeric libraries used during "
            "skeletonization, distance transforms, and segmentation."
        ),
    )
    parser.add_argument(
        "--artifact-output",
        help=(
            "Optional compressed artifact path. Defaults to the output image path "
            "with a .npz suffix."
        ),
    )
    parser.add_argument(
        "--map-metadata",
        help=(
            "Optional metadata JSON from generate_map.py. Defaults to the input image "
            "path with a .map.json suffix."
        ),
    )
    return parser.parse_args()


def load_road_mask(image_path: Path, threshold: int) -> np.ndarray:
    grayscale = Image.open(image_path).convert("L")
    return np.asarray(grayscale) < threshold


def compute_two_core_skeleton(skeleton: np.ndarray) -> tuple[np.ndarray, int]:
    if not skeleton.any():
        return skeleton.copy(), 0

    graph, coordinates = csr.skeleton_to_csgraph(skeleton)
    rows, cols = coordinates
    degrees = graph.getnnz(axis=1).astype(np.int32)
    leaf_nodes = int(np.count_nonzero(degrees < 2))
    removed = np.zeros(degrees.shape[0], dtype=bool)
    queue: deque[int] = deque(np.flatnonzero(degrees < 2).tolist())

    while queue:
        node = queue.popleft()
        if removed[node] or degrees[node] >= 2:
            continue

        removed[node] = True
        start, end = graph.indptr[node], graph.indptr[node + 1]
        for neighbor in graph.indices[start:end]:
            if removed[neighbor]:
                continue

            degrees[neighbor] -= 1
            if degrees[neighbor] < 2:
                queue.append(int(neighbor))

    kept = ~removed
    kept_skeleton = np.zeros_like(skeleton, dtype=bool)
    kept_skeleton[rows[kept], cols[kept]] = True
    return kept_skeleton, leaf_nodes


def remove_bridge_neighborhoods(skeleton: np.ndarray) -> tuple[np.ndarray, int]:
    """Remove subgraphs reachable from the rest of the network via only one
    bridge edge (pocket neighbourhoods with a single entrance/exit road).

    After ``compute_two_core_skeleton`` has eliminated simple dead ends every
    remaining node has degree >= 2, but a cycle of roads that connects to the
    main grid through a single road is still present.  This function finds
    those *leaf* 2-edge-connected components in the bridge tree and removes
    them, then cascades to clean up the now-dangling bridge paths.  The
    process repeats until no further changes occur.

    The largest component is always protected so the main arterial network is
    never accidentally erased when the whole surviving skeleton happens to be
    shaped like a two-leaf bridge tree.
    """
    import networkx as nx

    if not skeleton.any():
        return skeleton.copy(), 0

    graph, coordinates = csr.skeleton_to_csgraph(skeleton)
    rows, cols = coordinates
    n = len(rows)
    if n == 0:
        return skeleton.copy(), 0

    # Build an undirected graph.  skeleton_to_csgraph returns a symmetric
    # matrix, so we take the upper triangle to avoid duplicate edges.
    cx = graph.tocoo()
    upper = cx.row < cx.col
    G: nx.Graph = nx.Graph()
    G.add_nodes_from(range(n))
    G.add_edges_from(zip(cx.row[upper].tolist(), cx.col[upper].tolist()))

    total_removed = 0

    while True:
        if G.number_of_edges() == 0:
            break

        bridges = list(nx.bridges(G))
        if not bridges:
            break

        # Remove all bridge edges to expose the 2-edge-connected components.
        G_no_bridges = G.copy()
        G_no_bridges.remove_edges_from(bridges)

        components = list(nx.connected_components(G_no_bridges))
        node_to_comp = {
            node: i for i, comp in enumerate(components) for node in comp
        }

        # Count how many bridge edges touch each component.
        comp_bridge_count = [0] * len(components)
        for u, v in bridges:
            cu = node_to_comp.get(u)
            cv = node_to_comp.get(v)
            if cu is not None and cv is not None and cu != cv:
                comp_bridge_count[cu] += 1
                comp_bridge_count[cv] += 1

        # Leaf components (exactly 1 bridge) are pocket neighbourhoods.
        leaf_comps = [i for i, cnt in enumerate(comp_bridge_count) if cnt == 1]
        if not leaf_comps:
            break

        # Always protect the largest component.  For a real road network the
        # main arterial grid is by far the largest; protecting it prevents the
        # algorithm from removing the core when it happens to be a bridge-tree
        # leaf (e.g. a small test map with only two loops joined by one road).
        largest_comp = max(
            range(len(components)), key=lambda i: len(components[i])
        )
        leaf_comps = [i for i in leaf_comps if i != largest_comp]
        if not leaf_comps:
            break

        nodes_to_remove: set[int] = set()
        for i in leaf_comps:
            nodes_to_remove.update(components[i])

        G.remove_nodes_from(nodes_to_remove)
        total_removed += len(nodes_to_remove)

        # The bridge paths that connected the removed components to the
        # network are now dangling dead-end chains.  Prune them before the
        # next bridge-finding pass so the graph stays clean.
        queue: deque[int] = deque(
            node for node in G.nodes() if G.degree(node) < 2
        )
        while queue:
            node = queue.popleft()
            if node not in G:
                continue
            if G.degree(node) >= 2:
                continue
            neighbors = list(G.neighbors(node))
            G.remove_node(node)
            total_removed += 1
            for nb in neighbors:
                if nb in G and G.degree(nb) < 2:
                    queue.append(nb)

    # Reconstruct the pruned skeleton image from the surviving nodes.
    kept_nodes = set(G.nodes())
    kept_skeleton = np.zeros_like(skeleton, dtype=bool)
    for node in kept_nodes:
        if 0 <= node < n:
            kept_skeleton[rows[node], cols[node]] = True

    return kept_skeleton, total_removed


def restore_width(
    roads: np.ndarray, skeleton: np.ndarray, kept_skeleton: np.ndarray
) -> np.ndarray:
    removed_skeleton = skeleton & ~kept_skeleton
    if not kept_skeleton.any():
        return np.zeros_like(roads, dtype=bool)
    if not removed_skeleton.any():
        return roads.copy()

    markers = np.zeros(roads.shape, dtype=np.uint8)
    markers[kept_skeleton] = 1
    markers[removed_skeleton] = 2
    distance = ndi.distance_transform_edt(roads)
    labels = segmentation.watershed(-distance, markers=markers, mask=roads)
    return labels == 1


def get_affected_region(
    old_mask: np.ndarray, new_mask: np.ndarray, padding: int = 50
) -> tuple[slice, slice]:
    """Get a bounding box around regions that changed, with padding."""
    changed = old_mask != new_mask
    if not changed.any():
        return slice(0, 0), slice(0, 0)

    rows, cols = np.where(changed)
    min_row = max(0, rows.min() - padding)
    max_row = min(old_mask.shape[0], rows.max() + padding + 1)
    min_col = max(0, cols.min() - padding)
    max_col = min(old_mask.shape[1], cols.max() + padding + 1)

    return slice(min_row, max_row), slice(min_col, max_col)


def prune_roads(
    roads: np.ndarray, *, centerline_only: bool, max_iterations: int
) -> tuple[np.ndarray, int, int]:
    current = roads.copy()
    focus_threshold = 20  # Switch to focused mode if fewer nodes removed per iteration
    removal_history = deque(maxlen=3)  # Track last 3 iterations' removal counts

    for iteration in range(1, max_iterations + 1):
        skeleton = morphology.skeletonize(current)

        # Pass 1 – remove simple dead-end nodes (degree < 2).
        kept_skeleton, leaf_nodes = compute_two_core_skeleton(skeleton)

        # Pass 2 – remove pocket neighbourhoods that only connect to the rest
        # of the network via a single bridge road (cycle-shaped dead ends that
        # pass 1 cannot detect).
        kept_skeleton, neighborhood_nodes = remove_bridge_neighborhoods(
            kept_skeleton
        )

        total_removed = leaf_nodes + neighborhood_nodes
        removal_history.append(total_removed)

        if total_removed == 0:
            return current, iteration - 1, 0

        next_roads = (
            kept_skeleton
            if centerline_only
            else restore_width(current, skeleton, kept_skeleton)
        )
        print(
            f"Iteration {iteration}: removed {leaf_nodes} dead-end nodes, "
            f"{neighborhood_nodes} pocket-neighbourhood nodes"
        )

        if np.array_equal(next_roads, current):
            break

        # Switch to focused mode if removal rate drops below threshold
        if (
            len(removal_history) == 3
            and all(r < focus_threshold for r in removal_history)
        ):
            print(
                f"Switching to focused pruning mode (removal rate: "
                f"{sum(removal_history) / 3:.1f} nodes/iteration)"
            )
            current = next_roads
            current = _prune_roads_focused(
                current,
                centerline_only=centerline_only,
                max_iterations=max_iterations - iteration,
            )
            break

        current = next_roads

    final_skeleton = morphology.skeletonize(current)
    _, remaining_leaf_nodes = compute_two_core_skeleton(final_skeleton)
    return current, max_iterations, remaining_leaf_nodes


def _prune_roads_focused(
    roads: np.ndarray, *, centerline_only: bool, max_iterations: int
) -> np.ndarray:
    """Focused pruning mode: only process regions with detected changes."""
    current = roads.copy()
    stable_iterations = 0
    stable_threshold = 10  # Stop if 10 consecutive iterations remove <=2 nodes

    for iteration in range(1, max_iterations + 1):
        skeleton = morphology.skeletonize(current)

        kept_skeleton, leaf_nodes = compute_two_core_skeleton(skeleton)
        kept_skeleton, neighborhood_nodes = remove_bridge_neighborhoods(
            kept_skeleton
        )

        total_removed = leaf_nodes + neighborhood_nodes

        if total_removed == 0:
            print(f"Focused iteration {iteration}: Complete (no nodes removed)")
            break

        if total_removed <= 2:
            stable_iterations += 1
            if stable_iterations >= stable_threshold:
                print(
                    f"Focused iteration {iteration}: Reached stability "
                    f"(10+ iterations with <=2 removals)"
                )
                break
        else:
            stable_iterations = 0

        next_roads = (
            kept_skeleton
            if centerline_only
            else restore_width(current, skeleton, kept_skeleton)
        )
        print(
            f"Focused iteration {iteration}: removed {leaf_nodes} dead-end nodes, "
            f"{neighborhood_nodes} pocket-neighbourhood nodes"
        )

        if np.array_equal(next_roads, current):
            break

        current = next_roads

    return current


def get_reference_resolution(reference_path: Path) -> tuple[int, int]:
    """Get the resolution of the reference image."""
    img = Image.open(reference_path)
    return img.size


def rescale_mask_to_resolution(
    mask: np.ndarray, target_size: tuple[int, int]
) -> np.ndarray:
    """Rescale a boolean mask to match target resolution using PIL."""
    image = np.where(mask, 0, 255).astype(np.uint8)
    pil_image = Image.fromarray(image)
    resized = pil_image.resize(target_size, Image.Resampling.LANCZOS)
    rescaled_array = np.asarray(resized)
    return rescaled_array < 128


def save_mask(mask: np.ndarray, output_path: Path) -> None:
    output_path.parent.mkdir(parents=True, exist_ok=True)
    image = np.where(mask, 0, 255).astype(np.uint8)
    Image.fromarray(image).save(output_path)


def main() -> None:
    args = parse_args()
    input_path = Path(args.input).expanduser().resolve()
    output_path = Path(args.output).expanduser().resolve()
    artifact_output = (
        Path(args.artifact_output).expanduser().resolve()
        if args.artifact_output
        else output_path.with_suffix(".npz")
    )
    map_metadata_path = (
        Path(args.map_metadata).expanduser().resolve()
        if args.map_metadata
        else input_path.with_name(f"{input_path.stem}.map.json")
    )

    roads = load_road_mask(input_path, args.threshold)
    result, iterations_run, remaining_leaf_nodes = prune_roads(
        roads,
        centerline_only=args.centerline_only,
        max_iterations=args.max_iterations,
    )
    final_skeleton = morphology.skeletonize(result)

    # Rescale if reference image is provided
    if args.reference:
        reference_path = Path(args.reference).expanduser().resolve()
        target_size = get_reference_resolution(reference_path)
        result = rescale_mask_to_resolution(result, target_size)
        final_skeleton = morphology.skeletonize(result)
        print(f"Rescaled output to match reference resolution: {target_size}")

    save_mask(result, output_path)
    np.savez_compressed(
        artifact_output,
        mask=result,
        skeleton=final_skeleton,
        input_image=str(input_path),
        output_image=str(output_path),
        map_metadata=str(map_metadata_path),
        threshold=args.threshold,
        centerline_only=args.centerline_only,
        max_iterations=args.max_iterations,
    )
    print(
        "Saved pruned map to "
        f"{output_path} after {iterations_run} iteration(s); "
        f"remaining leaf nodes: {remaining_leaf_nodes}"
    )
    print(f"Saved pruning artifact to {artifact_output}")


if __name__ == "__main__":
    main()
