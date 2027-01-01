"""Tests for estimating values from nearby roads."""

from __future__ import annotations

from pathlib import Path
import sys
import unittest

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from nearby_roads import MAX_DISTANCE_M, estimate_from_nearby, in_built_up_area

NONE = float("nan")


def estimate(*roads):
    """Each road is (x, kind, value)."""
    x, kinds, values = zip(*roads)
    points = np.column_stack([x, np.zeros(len(x))]).astype(float)
    return estimate_from_nearby(points, np.array(kinds), np.array(values, dtype=float))


class EstimateFromNearby(unittest.TestCase):
    def test_uses_the_median_of_the_nearest_roads_of_the_same_kind(self):
        near = [(i, "a", value) for i, value in enumerate((30, 30, 35, 55, 55))]
        far = [(5000 + i, "a", 70) for i in range(20)]
        other = [(1, "b", 10)] * 10
        result = estimate((2, "a", NONE), *near, *far, *other)
        self.assertEqual(result[0], 35)
        self.assertTrue(np.isnan(result[1:]).all(), "recorded roads get no estimate")

    def test_gives_nothing_without_enough_recorded_roads_nearby(self):
        few = [(i, "a", 30) for i in range(4)]
        self.assertTrue(np.isnan(estimate((0, "a", NONE), *few)[0]))
        too_far = (MAX_DISTANCE_M + 100, "a", 30)
        self.assertTrue(np.isnan(estimate((0, "a", NONE), *few, too_far)[0]))

    def test_every_road_is_estimated_when_there_are_many(self):
        recorded = [(i, "a", 40) for i in range(5)]
        result = estimate(*recorded, *[(i, "a", NONE) for i in range(1201)])
        self.assertTrue((result[5:] == 40).all())

    def test_built_up_areas_have_many_streets_close_together(self):
        x = np.append(np.arange(0, 1000, 100), [5000, 9000])
        points = np.column_stack([x, np.zeros(len(x))]).astype(float)
        built_up = in_built_up_area(points, np.full(len(x), 600.0))
        self.assertEqual(built_up.tolist(), [True] * 10 + [False] * 2)


if __name__ == "__main__":
    unittest.main()
