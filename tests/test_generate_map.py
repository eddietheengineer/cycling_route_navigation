"""Tests that roads crossing the boundary are found. No network access."""

from __future__ import annotations

from pathlib import Path
import sys
import unittest
from unittest import mock

import networkx as nx
import osmnx as ox
from shapely.geometry import LineString, box

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from generate_map import METERS_PER_MILE, circle_around, download_roads
from road_pruning import BEYOND_BOUNDARY


class CircleAround(unittest.TestCase):
    def test_reaches_the_same_distance_in_every_direction(self):
        lat, lon = 38.25, -85.76
        circle = circle_around(lat, lon, 40)
        for x, y in circle.exterior.coords:
            miles = ox.distance.great_circle(lat, lon, y, x) / METERS_PER_MILE
            self.assertAlmostEqual(miles, 40, delta=0.2)


class DownloadRoads(unittest.TestCase):
    def test_marks_junctions_outside_and_drops_roads_that_never_enter(self):
        downloaded = nx.MultiDiGraph(crs="epsg:4326")
        points = {1: (1, 1), 2: (9, 9), 3: (12, 5), 4: (12, 8), 5: (9.9, 1), 6: (5, 12)}
        for node, (x, y) in points.items():
            downloaded.add_node(node, x=x, y=y)
        downloaded.add_edge(1, 2)
        downloaded.add_edge(2, 3)  # crosses the boundary
        downloaded.add_edge(2, 4)  # crosses the boundary
        downloaded.add_edge(3, 4)  # entirely outside
        downloaded.add_edge(1, 5)  # ends just inside, without crossing
        downloaded.add_edge(2, 6)  # crosses the boundary
        downloaded.add_edge(3, 6, geometry=LineString([(12, 5), (5, 5), (5, 12)]))

        with mock.patch("osmnx.graph_from_polygon", return_value=downloaded):
            graph = download_roads(box(0, 0, 10, 10), "bike")

        marked = {n for n, d in graph.nodes(data=True) if d.get(BEYOND_BOUNDARY)}
        self.assertEqual(marked, {3, 4, 6})
        self.assertFalse(graph.has_edge(3, 4))
        self.assertTrue(graph.has_edge(3, 6), "passes through the area")
        self.assertEqual(graph.number_of_edges(), 6)


if __name__ == "__main__":
    unittest.main()
