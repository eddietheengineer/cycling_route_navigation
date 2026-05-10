#!/usr/bin/env python3

from __future__ import annotations

import argparse
from collections import deque
import os
from pathlib import Path
import sys
import time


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


configure_worker_count(sys.argv[1:])

import numpy as np
from PIL import Image
from scipy import ndimage as ndi
from skan import csr
from skimage import morphology, segmentation

# Increase PIL's image pixel limit to handle large images
Image.MAX_IMAGE_PIXELS = None


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Remove dead-end roads from a .npz road-mask artifact."
    )
    parser.add_argument(
        "input",
        nargs="?",
        default="output/roads.mask.npz",
        help="Input .npz mask artifact path (must contain a 'mask' array).",
    )
    return parser.parse_args()


def derive_output_paths(input_path: Path) -> tuple[Path, Path]:
    stem = input_path.stem[:-5] if input_path.stem.endswith(".mask") else input_path.stem
    output_png = input_path.with_name(f"{stem}_no_dead_ends.png")
    output_npz = input_path.with_name(f"{stem}_no_dead_ends.npz")
    return output_png, output_npz


def load_road_mask(artifact_path: Path) -> tuple[np.ndarray, Path | None]:
    if artifact_path.suffix.lower() != ".npz":
        raise ValueError(
            f"Input '{artifact_path}' must be a .npz mask artifact produced by generate_map.py."
        )
    with np.load(artifact_path, allow_pickle=False) as artifact:
        if "mask" not in artifact:
            raise ValueError(
                f"Mask artifact '{artifact_path}' is missing required 'mask' data."
            )
        map_metadata_path: Path | None = None
        if "map_metadata" in artifact:
            raw = artifact["map_metadata"]
            value = str(raw.item() if getattr(raw, "shape", ()) == () else raw[0]).strip()
            if value:
                map_metadata_path = Path(value).expanduser().resolve()
        return np.asarray(artifact["mask"], dtype=bool), map_metadata_path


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


def prune_roads(roads: np.ndarray) -> tuple[np.ndarray, int, int]:
    current = roads.copy()

    total_start = time.perf_counter()
    print("Prune progress: 1/4 skeletonizing road mask...", flush=True)
    phase_start = time.perf_counter()
    skeleton = morphology.skeletonize(current)
    print(
        f"Prune progress: 1/4 complete in {time.perf_counter() - phase_start:.2f}s",
        flush=True,
    )

    # Pass 1 – remove simple dead-end nodes (degree < 2).
    print("Prune progress: 2/4 removing dead-end nodes...", flush=True)
    phase_start = time.perf_counter()
    kept_skeleton, leaf_nodes = compute_two_core_skeleton(skeleton)
    print(
        f"Prune progress: 2/4 complete in {time.perf_counter() - phase_start:.2f}s",
        flush=True,
    )

    # Pass 2 – remove pocket neighbourhoods that only connect to the rest
    # of the network via a single bridge road (cycle-shaped dead ends that
    # pass 1 cannot detect).
    print("Prune progress: 3/4 removing pocket neighbourhoods...", flush=True)
    phase_start = time.perf_counter()
    kept_skeleton, neighborhood_nodes = remove_bridge_neighborhoods(kept_skeleton)
    print(
        f"Prune progress: 3/4 complete in {time.perf_counter() - phase_start:.2f}s",
        flush=True,
    )

    total_removed = leaf_nodes + neighborhood_nodes
    iteration_duration = time.perf_counter() - total_start
    if total_removed == 0:
        print(f"Iteration 1: removed 0 nodes in {iteration_duration:.2f}s")
        return current, 0, 0

    print("Prune progress: 4/4 restoring road width...", flush=True)
    phase_start = time.perf_counter()
    current = restore_width(current, skeleton, kept_skeleton)
    print(
        f"Prune progress: 4/4 complete in {time.perf_counter() - phase_start:.2f}s",
        flush=True,
    )
    print(
        f"Iteration 1: removed {leaf_nodes} dead-end nodes, "
        f"{neighborhood_nodes} pocket-neighbourhood nodes "
        f"in {iteration_duration:.2f}s"
    )

    final_skeleton = morphology.skeletonize(current)
    _, remaining_leaf_nodes = compute_two_core_skeleton(final_skeleton)
    return current, 1, remaining_leaf_nodes


def save_mask(mask: np.ndarray, output_path: Path) -> None:
    output_path.parent.mkdir(parents=True, exist_ok=True)
    image = np.where(mask, 0, 255).astype(np.uint8)
    Image.fromarray(image).save(output_path)


def main() -> None:
    args = parse_args()
    input_path = Path(args.input).expanduser().resolve()
    output_path, artifact_output = derive_output_paths(input_path)
    print(f"Loading pruning artifact: {input_path}", flush=True)
    roads, map_metadata_path = load_road_mask(input_path)
    print(f"Loaded mask shape: {roads.shape}", flush=True)
    result, iterations_run, remaining_leaf_nodes = prune_roads(roads)
    final_skeleton = morphology.skeletonize(result)

    save_mask(result, output_path)
    np.savez_compressed(
        artifact_output,
        mask=result,
        skeleton=final_skeleton,
        input_image=str(input_path),
        output_image=str(output_path),
        map_metadata=str(map_metadata_path) if map_metadata_path else "",
    )
    print(
        "Saved pruned map to "
        f"{output_path} after {iterations_run} iteration(s); "
        f"remaining leaf nodes: {remaining_leaf_nodes}"
    )
    print(f"Saved pruning artifact to {artifact_output}")


if __name__ == "__main__":
    main()
