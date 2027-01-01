"""Tests for the calm score. Run with: python -m unittest discover tests"""

from __future__ import annotations

from itertools import product
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from calm_score import (
    Road,
    calm_level,
    calm_score,
    has_bike_lane,
    osm_lanes,
    osm_speed_mph,
    road_kind,
)


def level(kind, speed, cars, lanes=2, own_space=False, counted=False):
    return calm_level(calm_score(Road(kind, speed, cars, lanes, own_space, counted)))


class CalmScore(unittest.TestCase):
    def test_example_roads(self):
        self.assertEqual(level("residential", 25, 500), "calm")
        self.assertEqual(level("unclassified", 30, 900), "calm")
        self.assertEqual(level("tertiary", 35, 1500), "okay")
        self.assertEqual(level("tertiary", 35, 5000), "busy")
        self.assertEqual(level("secondary", 35, 12000, lanes=4), "busy")

    def test_fast_road_without_space_for_bikes_depends_on_counted_cars(self):
        self.assertEqual(level("tertiary", 55, 500, counted=True), "okay")
        self.assertEqual(level("tertiary", 55, 1000, counted=True), "busy")
        self.assertEqual(level("tertiary", 55, 2000, counted=True), "avoid")
        self.assertEqual(level("tertiary", 55, 20000, counted=True), "avoid")

    def test_speed_matters_less_on_quiet_roads(self):
        def lost_to_speed(cars):
            slow, fast = (Road("tertiary", mph, cars, cars_known=True) for mph in (25, 55))
            return calm_score(slow) - calm_score(fast)

        self.assertEqual([lost_to_speed(cars) for cars in (50, 100, 1000)], [20, 20, 50])
        self.assertGreater(lost_to_speed(400), lost_to_speed(200))

    def test_a_few_more_cars_never_change_the_score_much(self):
        for mph in (25, 35, 40, 55):
            scores = [
                calm_score(Road("tertiary", mph, cars, 2, False, True))
                for cars in range(0, 20000, 10)
            ]
            steps = [a - b for a, b in zip(scores, scores[1:])]
            self.assertLessEqual(max(steps), 2)

    def test_fast_road_is_avoided_if_its_traffic_is_only_assumed(self):
        self.assertEqual(level("tertiary", 45, 300), "avoid")
        self.assertEqual(level("unclassified", 55, 300), "avoid")

    def test_own_space_helps_but_does_not_make_a_fast_busy_road_calm(self):
        self.assertEqual(level("secondary", 55, 12000, own_space=True), "busy")
        self.assertEqual(level("tertiary", 35, 5000, own_space=True), "okay")

    def test_car_free_paths_are_calmest(self):
        self.assertEqual(calm_score(Road("cycleway", 0, 0)), 100)

    def test_worse_conditions_never_raise_the_score(self):
        speeds = range(15, 70, 5)
        counts = [0, 500, 501, 1000, 1001, 2500, 4000, 9000, 10001, 40000]
        for own_space, counted in product((False, True), repeat=2):
            for lanes in (2, 4):
                grid = [
                    [
                        calm_score(
                            Road("tertiary", mph, cars, lanes, own_space, counted)
                        )
                        for mph in speeds
                    ]
                    for cars in counts
                ]
                for scores in [*grid, *zip(*grid)]:
                    self.assertEqual(list(scores), sorted(scores, reverse=True))
                    self.assertTrue(all(0 <= score <= 100 for score in scores))


class ReadingTags(unittest.TestCase):
    def test_joined_road_uses_its_busiest_kind_and_highest_speed(self):
        tags = {
            "highway": ["residential", "tertiary"],
            "maxspeed": ["25 mph", "35 mph"],
        }
        self.assertEqual(road_kind(tags), "tertiary")
        self.assertEqual(osm_speed_mph(tags), 35)

    def test_road_kinds(self):
        self.assertEqual(road_kind({"highway": "primary_link"}), "primary")
        self.assertEqual(road_kind({"highway": "cycleway"}), "cycleway")
        self.assertEqual(road_kind({"highway": ["path", "residential"]}), "residential")
        self.assertEqual(road_kind({"highway": "something_new"}), "unclassified")

    def test_unclear_speed_is_ignored(self):
        self.assertIsNone(osm_speed_mph({"maxspeed": "signals"}))
        self.assertIsNone(osm_speed_mph({}))

    def test_lanes_on_one_way_streets_are_ignored(self):
        self.assertEqual(osm_lanes({"lanes": ["2", "4"], "oneway": False}), 4)
        self.assertIsNone(osm_lanes({"lanes": "2", "oneway": True}))

    def test_bike_lane_must_cover_both_directions(self):
        both_sides = {"cycleway:left": "lane", "cycleway:right": "track"}
        self.assertTrue(has_bike_lane(both_sides))
        self.assertTrue(has_bike_lane({"cycleway": "lane"}))
        self.assertTrue(has_bike_lane({"cycleway:both": "track"}))
        self.assertTrue(has_bike_lane({"cycleway:right": "lane", "oneway": True}))
        self.assertFalse(has_bike_lane({"cycleway:right": "lane"}))
        self.assertFalse(has_bike_lane({"cycleway": "shared_lane"}))
        self.assertFalse(has_bike_lane({"cycleway": ["lane", "no"]}))
        self.assertFalse(has_bike_lane({}))


if __name__ == "__main__":
    unittest.main()
