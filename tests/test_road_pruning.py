"""Tests for the pruning rule. Run with: python -m unittest discover tests"""

from __future__ import annotations

from pathlib import Path
import random
import sys
import tempfile
import time
import unittest

import networkx as nx
import osmnx as ox
from shapely.geometry import LineString

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from road_pruning import (
    BEYOND_BOUNDARY,
    iter_streets,
    mark_beyond_boundary,
    prune_dead_ends,
    street_length_m,
)


def road_graph(*streets, one_way=(), outside=()):
    """Build a graph like OSMnx does. Each street is (u, v) or (u, v, bend).

    Two-way streets become two directed edges. ``bend`` gives a street its own
    shape, so two streets can join the same pair of junctions. ``outside`` lists
    the junctions beyond the boundary of the map.
    """
    graph = nx.MultiDiGraph(crs="epsg:4326")
    for street in [*streets, *one_way]:
        for node in street[:2]:
            graph.add_node(node, x=float(node % 10), y=float(node // 10))
    for street in [*streets, *one_way]:
        u, v, *bend = street
        data = {"length": 100.0, "osmid": 1}
        if bend:
            start, end = graph.nodes[u], graph.nodes[v]
            data["geometry"] = LineString(
                [(start["x"], start["y"]), (bend[0], bend[0]), (end["x"], end["y"])]
            )
        graph.add_edge(u, v, **data)
        if street not in one_way:
            reverse = dict(data)
            if bend:
                reverse["geometry"] = data["geometry"].reverse()
            graph.add_edge(v, u, **reverse)
    mark_beyond_boundary(graph, outside)
    return graph


# The main network in most tests: a block with a diagonal, 500 m of street.
MAIN = [(1, 2), (2, 3), (3, 4), (4, 1), (1, 3)]


def pairs(graph):
    return {frozenset((u, v)) for u, v in graph.edges()}


def expected(*streets):
    return {frozenset(street[:2]) for street in streets}


class PruningRules(unittest.TestCase):
    def assert_keeps(self, graph, *streets):
        self.assertEqual(pairs(prune_dead_ends(graph).kept), expected(*streets))

    def test_network_without_dead_ends_is_unchanged(self):
        graph = road_graph(*MAIN)
        result = prune_dead_ends(graph)
        self.assertEqual(set(result.kept.edges(keys=True)), set(graph.edges(keys=True)))
        self.assertEqual(result.removed.number_of_edges(), 0)

    def test_dead_end_is_removed(self):
        self.assert_keeps(road_graph(*MAIN, (1, 5)), *MAIN)

    def test_branching_dead_end_is_removed_completely(self):
        graph = road_graph(*MAIN, (1, 5), (5, 6), (6, 7), (6, 8))
        self.assert_keeps(graph, *MAIN)

    def test_neighborhood_with_one_entrance_is_removed(self):
        graph = road_graph(*MAIN, (1, 5), (5, 6), (6, 7), (7, 5))
        self.assert_keeps(graph, *MAIN)

    def test_chain_of_neighborhoods_with_one_entrance_is_removed(self):
        graph = road_graph(
            *MAIN, (1, 5), (5, 6), (6, 7), (7, 5), (7, 8), (8, 9), (9, 10), (10, 8)
        )
        self.assert_keeps(graph, *MAIN)

    def test_neighborhood_with_two_entrances_is_kept(self):
        streets = [*MAIN, (1, 5), (5, 6), (6, 7), (7, 5), (7, 2)]
        self.assert_keeps(road_graph(*streets), *streets)

    def test_cul_de_sac_loop_at_the_end_of_a_street_is_removed(self):
        self.assert_keeps(road_graph(*MAIN, (1, 5), (5, 5, 9)), *MAIN)

    def test_loop_starting_and_ending_at_a_kept_junction_is_kept(self):
        streets = [*MAIN, (1, 1, 9)]
        self.assert_keeps(road_graph(*streets), *streets)

    def test_two_way_street_does_not_count_as_a_loop(self):
        self.assert_keeps(road_graph(*MAIN, (1, 5, 7)), *MAIN)

    def test_two_streets_between_the_same_junctions_are_a_loop(self):
        streets = [*MAIN, (1, 5, 7), (1, 5, 8)]
        self.assert_keeps(road_graph(*streets), *streets)

    def test_opposite_one_way_streets_with_different_shapes_are_a_loop(self):
        one_way = [(1, 5, 7), (5, 1, 8)]
        self.assert_keeps(road_graph(*MAIN, one_way=one_way), *MAIN, *one_way)

    def test_one_way_direction_does_not_matter(self):
        one_way = [(5, 1), (5, 2)]  # legally you can only leave 5
        self.assert_keeps(road_graph(*MAIN, one_way=one_way), *MAIN, *one_way)

    def test_disconnected_roads_are_removed(self):
        graph = road_graph(*MAIN, (20, 21), (21, 22), (22, 20))
        self.assert_keeps(graph, *MAIN)

    def test_network_without_loops_keeps_nothing(self):
        self.assert_keeps(road_graph((1, 2), (2, 3), (2, 4)))

    def test_empty_network(self):
        self.assert_keeps(nx.MultiDiGraph())


class RoadsCrossingTheBoundary(unittest.TestCase):
    def assert_keeps(self, graph, *streets):
        self.assertEqual(pairs(prune_dead_ends(graph).kept), expected(*streets))

    def test_only_road_out_of_the_area_is_kept(self):
        streets = [*MAIN, (1, 5), (5, 6)]
        self.assert_keeps(road_graph(*streets, outside=[6]), *streets)

    def test_side_street_off_a_road_out_is_still_removed(self):
        streets = [*MAIN, (1, 5), (5, 6)]
        self.assert_keeps(road_graph(*streets, (5, 7), outside=[6]), *streets)

    def test_dead_end_inside_the_boundary_is_still_removed(self):
        streets = [*MAIN, (1, 5)]
        self.assert_keeps(road_graph(*streets, (2, 6), outside=[5]), *streets)

    def test_road_from_outside_that_stops_inside_is_removed(self):
        self.assert_keeps(road_graph(*MAIN, (20, 21), outside=[20]), *MAIN)

    def test_road_passing_through_the_area_is_kept(self):
        streets = [*MAIN, (20, 21), (21, 22)]
        self.assert_keeps(road_graph(*streets, outside=[20, 22]), *streets)

    def test_through_road_is_kept_when_there_are_no_loops(self):
        streets = [(20, 21), (21, 22)]
        self.assert_keeps(road_graph(*streets, (21, 23), outside=[20, 22]), *streets)


class PruningGuarantees(unittest.TestCase):
    def random_graph(self, rng):
        size = rng.randint(2, 25)
        streets = {
            (rng.randrange(size), rng.randrange(size), rng.choice([7, 8]))
            for _ in range(rng.randint(1, size * 2))
        }
        split = rng.randint(0, len(streets))
        streets = sorted(streets)
        rng.shuffle(streets)
        used = sorted({node for street in streets for node in street[:2]})
        outside = rng.sample(used, rng.choice([0, 0, 1, min(3, len(used))]))
        return road_graph(*streets[:split], one_way=streets[split:], outside=outside)

    def main_networks(self, graph):
        """Close each street in turn: streets whose ends stay connected are on a
        loop. Return the longest connected set of those (several if tied)."""
        streets = [(u, v, float(d["length"])) for u, v, d in iter_streets(graph)]
        loops = nx.MultiGraph()
        for i, (u, v, length) in enumerate(streets):
            others = nx.Graph()
            others.add_nodes_from(graph)
            others.add_edges_from(s[:2] for j, s in enumerate(streets) if j != i)
            if nx.has_path(others, u, v):
                loops.add_edge(u, v, length=length)
        networks = list(nx.connected_components(loops))
        lengths = [loops.subgraph(n).size(weight="length") for n in networks]
        return [n for n, size in zip(networks, lengths) if size == max(lengths)]

    def brute_force(self, graph):
        """The rule as written in the ADR: whichever single street is closed, a
        kept junction can still reach the main network or the outside."""
        streets = [(u, v) for u, v, _ in iter_streets(graph)]
        outside = {n for n, d in graph.nodes(data=True) if d.get(BEYOND_BOUNDARY)}
        answers = []
        for main in self.main_networks(graph) or [set()]:
            safe = set(graph)
            for i in range(len(streets)):
                others = nx.Graph()
                others.add_nodes_from(graph)
                others.add_edges_from(s for j, s in enumerate(streets) if j != i)
                others.add_edges_from(("home", node) for node in main | outside)
                others.add_node("home")
                safe &= nx.node_connected_component(others, "home")
            answers.append({frozenset(s) for s in streets if set(s) <= safe})
        return answers

    def test_matches_brute_force_on_random_networks(self):
        rng = random.Random(1)
        for case in range(500):
            graph = self.random_graph(rng)
            with self.subTest(case=case):
                # Equal-length main networks are a tie, so either is correct.
                kept = pairs(prune_dead_ends(graph).kept)
                self.assertIn(kept, self.brute_force(graph))

    def test_every_road_is_kept_or_removed_and_pruning_is_stable(self):
        rng = random.Random(2)
        for case in range(200):
            graph = self.random_graph(rng)
            before = set(graph.edges(keys=True))
            with self.subTest(case=case):
                result = prune_dead_ends(graph)
                kept = set(result.kept.edges(keys=True))
                removed = set(result.removed.edges(keys=True))
                self.assertEqual(kept | removed, before)
                self.assertFalse(kept & removed)
                self.assertEqual(set(graph.edges(keys=True)), before)
                again = prune_dead_ends(result.kept)
                self.assertEqual(set(again.kept.edges(keys=True)), kept)

    def test_result_survives_saving_and_loading(self):
        graph = road_graph(*MAIN, (1, 5, 7), (5, 6), (6, 7), (7, 5), (2, 8, 7), (2, 8, 8), (3, 9), outside=[9])
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "roads.graphml"
            ox.save_graphml(graph, path)
            loaded = ox.load_graphml(path)
        self.assertEqual(
            set(prune_dead_ends(loaded).kept.edges(keys=True)),
            set(prune_dead_ends(graph).kept.edges(keys=True)),
        )

    def test_length_counts_a_two_way_street_once(self):
        self.assertEqual(street_length_m(road_graph(*MAIN)), 500.0)

    def test_county_sized_network_is_fast(self):
        # About the size of Jefferson County, KY. Normally around a second; the
        # limit is loose so it only fails if the algorithm itself gets slow.
        side = 300
        rng = random.Random(3)
        graph = nx.MultiDiGraph()
        for node in range(side * side):
            for other, inside in (
                (node + 1, (node + 1) % side),
                (node + side, node + side < side * side),
            ):
                if inside and rng.random() < 0.7:
                    graph.add_edge(node, other, length=100.0)
                    graph.add_edge(other, node, length=100.0)
        started = time.perf_counter()
        prune_dead_ends(graph)
        self.assertLess(time.perf_counter() - started, 15)


if __name__ == "__main__":
    unittest.main()
