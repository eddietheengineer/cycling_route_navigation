#!/usr/bin/env python3

from __future__ import annotations

import io
from collections.abc import Sequence

import matplotlib

matplotlib.use("Agg")

import matplotlib.pyplot as plt
from matplotlib.collections import LineCollection
import numpy as np
import osmnx as ox
from PIL import Image


def _geometry_to_segments(geometry) -> list[np.ndarray]:
    if geometry is None:
        return []
    if geometry.geom_type == "LineString":
        coords = np.asarray(geometry.coords, dtype=float)
        return [coords[:, :2]] if len(coords) >= 2 else []
    if geometry.geom_type == "MultiLineString":
        segments: list[np.ndarray] = []
        for part in geometry.geoms:
            coords = np.asarray(part.coords, dtype=float)
            if len(coords) >= 2:
                segments.append(coords[:, :2])
        return segments
    return []


def build_graph_figure(
    graph,
    *,
    edge_colors: Sequence[str] | str,
    figsize: float,
    dpi: int,
    line_width: float,
):
    """Build a matplotlib figure for a graph using one color per edge."""
    projected = ox.project_graph(graph)
    edges = ox.graph_to_gdfs(projected, nodes=False, fill_edge_geometry=True)
    if edges.empty:
        raise ValueError("Cannot render an empty graph.")

    if isinstance(edge_colors, str):
        colors = [edge_colors] * len(edges)
    else:
        colors = list(edge_colors)
        if len(colors) != len(edges):
            raise ValueError(
                f"edge_colors has {len(colors)} entries but graph has {len(edges)} edges"
            )

    segments: list[np.ndarray] = []
    expanded_colors: list[str] = []
    for color, geometry in zip(colors, edges.geometry, strict=True):
        geometry_segments = _geometry_to_segments(geometry)
        for segment in geometry_segments:
            segments.append(segment)
            expanded_colors.append(color)

    if not segments:
        raise ValueError("No drawable road segments were found in the graph.")

    fig, ax = plt.subplots(figsize=(figsize, figsize), dpi=dpi)
    line_collection = LineCollection(
        segments,
        colors=expanded_colors,
        linewidths=line_width,
        capstyle="round",
        joinstyle="round",
        antialiaseds=True,
    )
    ax.add_collection(line_collection)

    xs = np.concatenate([segment[:, 0] for segment in segments])
    ys = np.concatenate([segment[:, 1] for segment in segments])
    x_range = float(xs.max() - xs.min())
    y_range = float(ys.max() - ys.min())
    x_pad = max(x_range * 0.02, 1.0)
    y_pad = max(y_range * 0.02, 1.0)

    ax.set_xlim(float(xs.min() - x_pad), float(xs.max() + x_pad))
    ax.set_ylim(float(ys.min() - y_pad), float(ys.max() + y_pad))
    ax.set_aspect("equal", adjustable="box")
    ax.set_axis_off()
    ax.set_facecolor("white")
    fig.patch.set_facecolor("white")
    return fig


def save_graph_to_path(
    graph,
    *,
    edge_colors: Sequence[str] | str,
    figsize: float,
    dpi: int,
    line_width: float,
    output_path,
) -> None:
    fig = build_graph_figure(
        graph,
        edge_colors=edge_colors,
        figsize=figsize,
        dpi=dpi,
        line_width=line_width,
    )
    savefig_kwargs = {
        "bbox_inches": "tight",
        "pad_inches": 0,
        "facecolor": "white",
        "edgecolor": "white",
    }
    if str(output_path).lower().endswith(".png"):
        savefig_kwargs["dpi"] = dpi
    fig.savefig(output_path, **savefig_kwargs)
    plt.close(fig)


def render_graph_image(
    graph,
    *,
    edge_colors: Sequence[str] | str,
    figsize: float,
    dpi: int,
    line_width: float,
) -> Image.Image:
    """Render a graph to an RGBA image using one color per edge."""
    fig = build_graph_figure(
        graph,
        edge_colors=edge_colors,
        figsize=figsize,
        dpi=dpi,
        line_width=line_width,
    )

    buffer = io.BytesIO()
    fig.savefig(
        buffer,
        format="png",
        dpi=dpi,
        bbox_inches="tight",
        pad_inches=0,
        facecolor="white",
        edgecolor="white",
    )
    plt.close(fig)
    buffer.seek(0)
    return Image.open(buffer).convert("RGBA").copy()
