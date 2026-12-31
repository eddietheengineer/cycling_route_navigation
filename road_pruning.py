"""Remove dead ends from a road network, before anything is drawn.

A road is kept if, whichever single road is closed, you could still get from it to
the main network or off the edge of the map. See docs/adr/0002-what-counts-as-a-dead-end.md.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Hashable, Iterable, Iterator
from dataclasses import dataclass

import networkx as nx

Street = tuple[Hashable, Hashable, dict]

# Set only on junctions outside the mapped area; saved in the GraphML file.
BEYOND_BOUNDARY = "beyond_boundary"
_OUTSIDE = object()


@dataclass(frozen=True)
class PruneResult:
    kept: nx.MultiDiGraph
    removed: nx.MultiDiGraph


def _shape(data: dict) -> tuple | None:
    """A road's shape, ignoring direction. None means a straight line."""
    geometry = data.get("geometry")
    if geometry is None:
        return None
    coords = tuple(geometry.coords)
    return min(coords, coords[::-1])


def street_key(u: Hashable, v: Hashable, data: dict) -> tuple:
    """Identify a physical street, whichever direction its edge runs."""
    return frozenset((u, v)), _shape(data)


def iter_streets(graph: nx.MultiDiGraph) -> Iterator[Street]:
    """Yield each physical street once.

    OSMnx stores a two-way street as two directed edges with the same shape.
    Different shapes between the same two junctions are separate streets.
    """
    seen = set()
    for u, v, data in graph.edges(data=True):
        key = street_key(u, v, data)
        if key not in seen:
            seen.add(key)
            yield u, v, data


def street_length_m(graph: nx.MultiDiGraph) -> float:
    return sum(float(data["length"]) for _, _, data in iter_streets(graph))


def _loop_networks(streets: list[tuple[Hashable, Hashable]]) -> list[set[Hashable]]:
    """Group junctions that stay connected whichever single street is closed."""
    streets_between = Counter(frozenset(street) for street in streets)
    connections = nx.Graph()
    connections.add_nodes_from(node for street in streets for node in street)
    connections.add_edges_from((u, v) for u, v in streets if u != v)

    # A bridge is the only link between two parts of the network. Two different
    # streets between the same junctions already form a loop.
    bridges = [
        edge
        for edge in nx.bridges(connections)
        if streets_between[frozenset(edge)] == 1
    ]
    connections.remove_edges_from(bridges)
    return list(nx.connected_components(connections))


def _longest_loop_network(graph: nx.MultiDiGraph) -> set[Hashable]:
    """Return the junctions of the loop network with the most road in it."""
    streets = list(iter_streets(graph))
    networks = _loop_networks([(u, v) for u, v, _ in streets])
    network_of = {node: i for i, nodes in enumerate(networks) for node in nodes}
    total_length = [0.0] * len(networks)
    for u, v, data in streets:
        if network_of[u] == network_of[v]:
            total_length[network_of[u]] += float(data["length"])

    if not any(total_length):
        return set()
    return networks[total_length.index(max(total_length))]


def mark_beyond_boundary(graph: nx.MultiDiGraph, nodes: Iterable[Hashable]) -> None:
    """Mark junctions outside the mapped area, where roads continue off the map."""
    for node in nodes:
        graph.nodes[node][BEYOND_BOUNDARY] = True


def prune_dead_ends(graph: nx.MultiDiGraph) -> PruneResult:
    """Split a road graph into the roads to keep and the roads to remove.

    One-way restrictions are ignored: this is about how roads connect, not about
    legal routing. The input graph is not modified.
    """
    main = _longest_loop_network(graph)

    # Roads that leave the mapped area carry on, so treat everything beyond the
    # boundary as one place that is well connected to the main network.
    def place(node: Hashable) -> Hashable:
        return _OUTSIDE if graph.nodes[node].get(BEYOND_BOUNDARY) else node

    streets = [(place(u), place(v)) for u, v, _ in iter_streets(graph)]
    home = _OUTSIDE if any(_OUTSIDE in street for street in streets) else None
    if main:
        anchor = place(next(iter(main)))
        if home is not None:
            streets += [(anchor, _OUTSIDE)] * 2
        home = anchor

    kept_places: set[Hashable] = set()
    if home is not None:
        kept_places = next(n for n in _loop_networks(streets) if home in n)

    kept, removed = [], []
    for u, v, key in graph.edges(keys=True):
        stays = place(u) in kept_places and place(v) in kept_places
        (kept if stays else removed).append((u, v, key))
    return PruneResult(
        kept=graph.edge_subgraph(kept).copy(),
        removed=graph.edge_subgraph(removed).copy(),
    )
