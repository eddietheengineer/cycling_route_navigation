"""Tests for the zoomable map's data. No network access."""

from __future__ import annotations

import base64
import gzip
import json
from pathlib import Path
import re
import sys
import unittest

import networkx as nx
from shapely.geometry import LineString

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from make_web_map import web_map_data, web_page
from score_roads import score_color

STREET = {
    "highway": "residential",
    "calm_score": 100,
    "calm_level": "calm",
    "speed_mph": 25,
    "speed_source": "typical",
    "cars_per_day": 500,
    "cars_source": "typical",
    "own_space": "False",  # GraphML gives text back
}


def small_graph() -> nx.MultiDiGraph:
    graph = nx.MultiDiGraph(crs="epsg:4326")
    for node, (x, y) in {1: (-85.7, 38.2), 2: (-85.69, 38.21), 3: (-85.68, 38.2)}.items():
        graph.add_node(node, x=x, y=y)
    bend = LineString([(-85.7, 38.2), (-85.7, 38.21), (-85.69, 38.21)])
    graph.add_edge(1, 2, geometry=bend, name=["First St", "</script>"], **STREET)
    graph.add_edge(2, 1, geometry=bend.reverse(), name=["First St", "</script>"], **STREET)
    graph.add_edge(2, 3, highway="cycleway", calm_score=100, calm_level="calm")
    return graph


class WebMap(unittest.TestCase):
    def test_each_street_is_included_once_in_the_right_place(self):
        street, path = web_map_data(small_graph())["roads"]
        self.assertEqual(street[0], [-8570000, 3820000, 0, 1000, 1000, 0])
        self.assertEqual(street[2:6], ["residential", "local", 100, "calm"])
        self.assertEqual(street[6:], [25, "typical", 500, "typical", False])
        self.assertEqual(path[2:], ["cycleway", "path", 100, "calm"])

    def test_roads_without_a_recorded_speed_limit_can_be_gray(self):
        def level(speed_source, cars_source):
            graph = small_graph()
            for _, _, tags in graph.edges(1, data=True):
                tags.update(speed_source=speed_source, cars_source=cars_source)
            street, path = web_map_data(graph, gray_unknown_speed=True)["roads"]
            self.assertEqual(path[5], "calm")  # no cars, so it needs no speed limit
            return street[5]

        for speed_source in ("state", "osm", "county"):
            self.assertEqual(level(speed_source, "typical"), "calm")
        for speed_source in ("legal", "nearby", "typical"):
            self.assertEqual(level(speed_source, "state"), "unknown")
        self.assertEqual(web_map_data(small_graph())["roads"][0][5], "calm")
        gray = "Speed limit unknown"
        self.assertIn(gray, web_page(web_map_data(small_graph(), gray_unknown_speed=True)))
        self.assertNotIn(gray, web_page(web_map_data(small_graph())))

    def test_page_contains_the_data_and_no_road_name_can_break_it(self):
        data = web_map_data(small_graph())
        page = web_page(data)
        packed = re.search(r'type="text/plain">([^<]+)</script>', page)[1]
        self.assertEqual(json.loads(gzip.decompress(base64.b64decode(packed))), data)
        self.assertNotIn("First St", page)
        self.assertIsNone(re.search(r"__[A-Z]+__", page))

    def test_avoid_has_its_own_color_and_the_rest_change_gradually(self):
        colors = [bytes.fromhex(score_color(score)[1:]) for score in range(101)]
        steps = [max(abs(x - y) for x, y in zip(a, b)) for a, b in zip(colors, colors[1:])]
        self.assertGreater(steps[0], 60)
        self.assertLessEqual(max(steps[1:]), 8)


if __name__ == "__main__":
    unittest.main()
