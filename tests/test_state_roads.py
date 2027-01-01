"""Tests for matching state data to roads. No network access."""

from __future__ import annotations

from pathlib import Path
import sys
import tempfile
import unittest
from unittest import mock

import geopandas as gpd
import networkx as nx
import pandas as pd
from shapely.geometry import LineString, MultiLineString

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from score_roads import copy_scores, score_streets
from state_roads import (
    INDIANA,
    KENTUCKY,
    download_county_limits,
    download_state_roads,
    match_state_roads,
    normalize_name,
)

METERS = "epsg:32616"


def road_graph(*roads):
    """Each road is (u, v, points, tags) in meters, stored in both directions."""
    graph = nx.MultiDiGraph(crs=METERS)
    for u, v, points, tags in roads:
        graph.add_node(u, x=points[0][0], y=points[0][1])
        graph.add_node(v, x=points[-1][0], y=points[-1][1])
        line = LineString(points)
        data = {"length": line.length, "highway": "tertiary", **tags}
        graph.add_edge(u, v, geometry=line, **data)
        graph.add_edge(v, u, geometry=line.reverse(), **data)
    return graph


def state_roads(*roads):
    """Each road is (points, name, speed)."""
    return gpd.GeoDataFrame(
        {
            "name": [name for _, name, _ in roads],
            "speed_mph": [float(speed) for _, _, speed in roads],
            "legal_speed_mph": float("nan"),
            "cars_per_day": [100.0 * speed for _, _, speed in roads],
            "lanes": 2.0,
            "shoulder_ft": 0.0,
        },
        geometry=[MultiLineString([points]) for points, _, _ in roads],
        crs=METERS,
    )


class Matching(unittest.TestCase):
    def speeds(self, graph, state):
        return match_state_roads(graph, state)["speed_mph"].tolist()

    def assert_unmatched(self, graph, state):
        self.assertTrue(pd.isna(self.speeds(graph, state)[0]))

    def test_nearby_road_matches_once_for_both_directions(self):
        graph = road_graph((1, 2, [(0, 0), (500, 0)], {"name": "Main Street"}))
        state = state_roads(([(600, 5), (-100, 5)], "MAIN ST", 35))
        self.assertEqual(self.speeds(graph, state), [35])

    def test_crossing_road_does_not_match(self):
        graph = road_graph((1, 2, [(0, 0), (30, 0)], {}))
        self.assert_unmatched(graph, state_roads(([(15, -200), (15, 200)], "X", 55)))

    def test_distant_road_does_not_match(self):
        graph = road_graph((1, 2, [(0, 0), (500, 0)], {}))
        self.assert_unmatched(graph, state_roads(([(0, 40), (500, 40)], "X", 55)))

    def test_road_followed_for_only_part_of_its_length_does_not_match(self):
        graph = road_graph((1, 2, [(0, 0), (500, 0)], {}))
        self.assert_unmatched(graph, state_roads(([(0, 0), (200, 0)], "X", 55)))

    def test_same_name_wins_over_a_slightly_closer_road(self):
        graph = road_graph((1, 2, [(0, 0), (500, 0)], {"name": "Frontage Road"}))
        state = state_roads(
            ([(0, 4), (500, 4)], "BIG HWY", 55),
            ([(0, -9), (500, -9)], "FRONTAGE RD", 25),
        )
        self.assertEqual(self.speeds(graph, state), [25])

    def test_path_beside_a_road_does_not_match(self):
        for kind in ("cycleway", "service"):
            graph = road_graph((1, 2, [(0, 0), (500, 0)], {"highway": kind}))
            self.assert_unmatched(graph, state_roads(([(0, 5), (500, 5)], "X", 55)))

    def test_no_state_data(self):
        graph = road_graph((1, 2, [(0, 0), (500, 0)], {}))
        nothing = state_roads(([(0, 0), (1, 0)], "X", 1)).iloc[:0]
        self.assert_unmatched(graph, nothing)

    def test_names(self):
        expected = "S HURSTBOURNE PKWY"
        self.assertEqual(normalize_name("South Hurstbourne Parkway"), expected)
        self.assertEqual(normalize_name("S HURSTBOURNE PKWY NC"), expected)


class Scoring(unittest.TestCase):
    def setUp(self):
        self.graph = road_graph(
            (1, 2, [(0, 0), (500, 0)], {"name": "Fast Road"}),
            (2, 3, [(500, 0), (500, 500)], {"highway": "residential"}),
            (3, 4, [(500, 500), (900, 500)], {"highway": "cycleway"}),
        )
        state = state_roads(([(0, 0), (500, 0)], "FAST RD", 55))
        score_streets(self.graph, match_state_roads(self.graph, state))

    def test_each_road_gets_its_own_score_in_both_directions(self):
        for u, v, level in ((1, 2, "avoid"), (2, 3, "calm"), (3, 4, "calm")):
            for tags in (self.graph.edges[u, v, 0], self.graph.edges[v, u, 0]):
                self.assertEqual(tags["calm_level"], level)

    def test_scores_say_where_values_came_from(self):
        self.assertEqual(self.graph.edges[1, 2, 0]["speed_source"], "state")
        self.assertEqual(self.graph.edges[1, 2, 0]["cars_per_day"], 5500)
        self.assertEqual(self.graph.edges[2, 3, 0]["cars_source"], "typical")

    def test_mapped_limit_beats_the_legal_limit_where_none_is_posted(self):
        state = state_roads(([(0, 0), (500, 0)], "FAST RD", 3))
        state = state.assign(speed_mph=float("nan"), legal_speed_mph=55.0)
        for tags, expected in (({}, (55, "legal")), ({"maxspeed": "30 mph"}, (30, "osm"))):
            graph = road_graph((1, 2, [(0, 0), (500, 0)], {"name": "Fast Road", **tags}))
            score_streets(graph, match_state_roads(graph, state))
            edge = graph.edges[1, 2, 0]
            self.assertEqual((edge["speed_mph"], edge["speed_source"]), expected)

    def test_missing_values_come_from_nearby_roads_of_the_same_kind(self):
        def road(y, kind, name=None):
            tags = {"highway": kind, **({"name": name} if name else {})}
            return (y, y + 1, [(0, y), (500, y)], tags)

        counted = [road(100 * i, "tertiary", "Counted Rd") for i in range(5)]
        graph = road_graph(*counted, road(900, "tertiary"), road(1000, "residential"))
        state = state_roads(
            *(([(0, 100 * i), (500, 100 * i)], "COUNTED RD", 45 + i) for i in range(5))
        )
        score_streets(graph, match_state_roads(graph, state))
        edge, street = graph.edges[900, 901, 0], graph.edges[1000, 1001, 0]
        self.assertEqual((edge["speed_mph"], edge["speed_source"]), (47, "nearby"))
        self.assertEqual((edge["cars_per_day"], edge["cars_source"]), (4700, "nearby"))
        self.assertEqual((street["speed_mph"], street["cars_per_day"]), (25, 500))

    def test_only_country_residential_roads_use_nearby_speeds(self):
        def speed_of_last_street(spacing):
            roads, rows = [], []
            for i in range(12):
                line = [(0, spacing * i), (500, spacing * i)]
                name = {"name": "Counted Rd"} if i < 11 else {}
                roads.append((2 * i, 2 * i + 1, line, {"highway": "residential", **name}))
                rows.append((line, "COUNTED RD", 45))
            graph = road_graph(*roads)
            score_streets(graph, match_state_roads(graph, state_roads(*rows[:11])))
            self.assertEqual(graph.edges[22, 23, 0]["cars_source"], "typical")
            return graph.edges[22, 23, 0]["speed_mph"]

        self.assertEqual(speed_of_last_street(spacing=100), 25)
        self.assertEqual(speed_of_last_street(spacing=800), 45)

    def test_county_limit_is_used_after_state_and_osm_limits(self):
        line = [(0, 0), (500, 0)]
        none, some = state_roads((line, "A", float("nan"))), state_roads((line, "A", 45))
        county = match_state_roads(road_graph((1, 2, line, {})), state_roads((line, "A", 30)))
        for state, tags, expected in (
            (none, {}, (30, "county")),
            (none, {"maxspeed": "20 mph"}, (20, "osm")),
            (some, {"maxspeed": "20 mph"}, (45, "state")),
        ):
            graph = road_graph((1, 2, line, tags))
            score_streets(graph, match_state_roads(graph, state), county["speed_mph"])
            edge = graph.edges[1, 2, 0]
            self.assertEqual((edge["speed_mph"], edge["speed_source"]), expected)

    def test_copying_scores_does_not_depend_on_road_order(self):
        reordered = nx.MultiDiGraph(crs=METERS)
        for u, v, key in reversed(list(self.graph.edges(keys=True))):
            reordered.add_edge(u, v, key)
        copy_scores(self.graph, reordered)
        for u, v, key, tags in reordered.edges(keys=True, data=True):
            original = self.graph.edges[u, v, key]
            self.assertEqual(tags["calm_score"], original["calm_score"])


class Download(unittest.TestCase):
    def segment(self, **values):
        attributes = {
            "Road_Name": "MAIN ST",
            "Speed_Limit_Posted_MPH": 35,
            "Traffic_Last_Count": 0,
            "Lanes_Total_Number_Driving": 2,
            "Shoulder_Surface_Width_C_R_Ft": 6,
            "Shoulder_Surface_Width_NC_R_Ft": 2,
        }
        return {
            "attributes": {**attributes, **values},
            "geometry": {"paths": [[[-85.7, 38.2], [-85.6, 38.2]]]},
        }

    def test_gets_every_page_then_uses_the_saved_copy(self):
        pages = [
            {"features": [self.segment()] * 2, "exceededTransferLimit": True},
            {"features": [self.segment(Shoulder_Surface_Width_NC_R_Ft=None)]},
        ]
        with tempfile.TemporaryDirectory() as folder:
            with (
                mock.patch("state_roads.SOURCES", (KENTUCKY,)),
                mock.patch("state_roads.requests.post") as post,
            ):
                post.return_value.json.side_effect = pages
                table = download_state_roads((-86, 38, -85, 39), Path(folder))
                again = download_state_roads((-86, 38, -85, 39), Path(folder))
        offsets = [call.kwargs["data"]["resultOffset"] for call in post.call_args_list]
        self.assertEqual(offsets, [0, 2])
        self.assertEqual((len(table), len(again)), (3, 3))
        self.assertTrue(table["cars_per_day"].isna().all(), "0 means not counted")
        self.assertEqual(table["shoulder_ft"].tolist(), [2, 2, 6])

    def indiana(self, **values):
        attributes = {
            "routename": None,
            "speed_limit": 999,
            "aadt": 300,
            "through_lanes": 2,
            "shoulder_width_r": 5,
            "shoulder_type": 2,
            "urban_id": 99999,
        }
        road = {"attributes": {**attributes, **values}}
        return {**road, "geometry": {"paths": [[[-85.9, 38.4], [-85.8, 38.4]]]}}

    def indiana_table(self, *features):
        with tempfile.TemporaryDirectory() as folder:
            with (
                mock.patch("state_roads.SOURCES", (INDIANA,)),
                mock.patch("state_roads.requests.post") as post,
            ):
                post.return_value.json.return_value = {"features": list(features)}
                return download_state_roads((-86, 38, -85, 39), Path(folder))

    def test_indiana_legal_limit_is_used_only_on_counted_country_roads(self):
        table = self.indiana_table(
            self.indiana(),
            self.indiana(speed_limit=40),
            self.indiana(aadt=None),
            self.indiana(urban_id=51755),
        )
        self.assertEqual(table["legal_speed_mph"][0], 55)
        self.assertTrue(table["legal_speed_mph"][1:].isna().all())
        self.assertEqual(table["speed_mph"].dropna().tolist(), [40])

    def test_indiana_shoulder_counts_only_if_paved(self):
        table = self.indiana_table(
            self.indiana(),
            self.indiana(shoulder_type=4),
            self.indiana(shoulder_type=None, shoulder_width_r=None),
        )
        self.assertEqual(table["shoulder_ft"].tolist()[:2], [5, 0])
        self.assertTrue(pd.isna(table["shoulder_ft"][2]))

    def test_county_limits_leave_out_walkways_and_missing_values(self):
        lines = {"paths": [[[-85.9, 38.4], [-85.8, 38.4]]]}
        features = [
            {"attributes": {"St_Name": "A", "SpeedLimit": limit}, "geometry": lines}
            for limit in (25, 3, 0, None)
        ]
        with tempfile.TemporaryDirectory() as folder:
            with mock.patch("state_roads.requests.post") as post:
                post.return_value.json.return_value = {"features": features}
                table = download_county_limits((-86, 38, -85, 39), Path(folder))
            where = post.call_args.kwargs["data"]["where"]
        self.assertEqual(table["speed_mph"].dropna().tolist(), [25])
        self.assertEqual(len(table), 4, "kept, so streets can match their own row")
        self.assertIn("'JEFFERSON COUNTY'", where)
        self.assertNotIn("Nelson", where)

    def test_both_states_are_combined(self):
        def answer(url, **_):
            road = self.indiana() if url == INDIANA.url else self.segment()
            return mock.Mock(json=lambda: {"features": [road]})

        with tempfile.TemporaryDirectory() as folder:
            with mock.patch("state_roads.requests.post", side_effect=answer):
                table = download_state_roads((-86, 38, -85, 39), Path(folder))
        self.assertEqual(table["cars_per_day"].dropna().tolist(), [300])
        self.assertEqual(table["speed_mph"].dropna().tolist(), [35])

    def test_server_error_is_reported_and_not_saved(self):
        with tempfile.TemporaryDirectory() as folder:
            with mock.patch("state_roads.requests.post") as post:
                post.return_value.json.return_value = {"error": {"code": 400}}
                with self.assertRaises(RuntimeError):
                    download_state_roads((-86, 38, -85, 39), Path(folder))
            self.assertEqual(list(Path(folder).iterdir()), [])


if __name__ == "__main__":
    unittest.main()
