"""Draw road graphs. Every map drawn with the same extent graph lines up."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path

import matplotlib

matplotlib.use("Agg")

from matplotlib.collections import LineCollection
from matplotlib.lines import Line2D
import matplotlib.pyplot as plt
import networkx as nx
import numpy as np

from road_pruning import iter_streets


@dataclass(frozen=True)
class MapStyle:
    figsize: float = 16.0
    dpi: int = 600
    line_width: float = 0.4

    def store_on(self, graph: nx.MultiDiGraph) -> None:
        """Remember the style in the graph, so it is saved in its GraphML file."""
        graph.graph["map_figsize"] = self.figsize
        graph.graph["map_dpi"] = self.dpi
        graph.graph["map_line_width"] = self.line_width

    @classmethod
    def from_graph(cls, graph: nx.MultiDiGraph) -> MapStyle:
        attrs = graph.graph
        return cls(
            figsize=float(attrs.get("map_figsize", cls.figsize)),
            dpi=int(attrs.get("map_dpi", cls.dpi)),
            line_width=float(attrs.get("map_line_width", cls.line_width)),
        )


def street_lines(graph: nx.MultiDiGraph) -> list[np.ndarray]:
    """Return the points of each street, in ``iter_streets`` order."""
    nodes = graph.nodes
    lines = []
    for u, v, data in iter_streets(graph):
        if "geometry" in data:
            lines.append(np.asarray(data["geometry"].coords)[:, :2])
        else:
            lines.append(
                np.array(
                    [
                        (nodes[u]["x"], nodes[u]["y"]),
                        (nodes[v]["x"], nodes[v]["y"]),
                    ]
                )
            )
    return lines


def save_road_map(
    output_path: Path,
    layers: Sequence[tuple[nx.MultiDiGraph, str]],
    *,
    extent: nx.MultiDiGraph,
    style: MapStyle,
    legend: Mapping[str, str] | None = None,
) -> None:
    """Draw (projected graph, color) layers, first layer at the bottom.

    ``extent`` sets the area shown, so a pruned map lines up with the full one.
    ``legend`` maps labels to colors.
    """
    extent_lines = street_lines(extent)
    if not extent_lines:
        raise ValueError("Cannot draw a map of a graph with no roads.")
    points = np.concatenate(extent_lines)
    low, high = points.min(axis=0), points.max(axis=0)
    padding = np.maximum((high - low) * 0.02, 1.0)
    low, high = low - padding, high + padding

    fig = plt.figure(figsize=(style.figsize, style.figsize), facecolor="white")
    ax = fig.add_axes((0, 0, 1, 1))
    ax.set_xlim(low[0], high[0])
    ax.set_ylim(low[1], high[1])
    ax.set_aspect("equal", adjustable="box")
    ax.set_axis_off()
    for zorder, (graph, color) in enumerate(layers, start=1):
        lines = extent_lines if graph is extent else street_lines(graph)
        ax.add_collection(
            LineCollection(
                lines,
                colors=color,
                linewidths=style.line_width,
                capstyle="round",
                joinstyle="round",
                zorder=zorder,
            ),
            autolim=False,
        )

    if legend:
        ax.legend(
            [Line2D([], [], color=color, linewidth=3) for color in legend.values()],
            list(legend),
            loc="lower right",
            fontsize=style.figsize,
            frameon=False,
        )

    output_path.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(output_path, dpi=style.dpi, bbox_inches="tight", pad_inches=0)
    plt.close(fig)
