"""Estimate missing speed limits and traffic from nearby roads of the same kind.

How well this works is measured in docs/adr/0006-estimates-from-nearby-roads.md.
"""

from __future__ import annotations

import numpy as np
import shapely

ROADS_COMPARED = 5
MAX_DISTANCE_M = 32_000
# A street is in a built-up area if this much street lies around it.
BUILT_UP_RADIUS_M = 1000
BUILT_UP_STREET_M = 5000
_BATCH = 500  # roads compared at once, to keep memory use low


def in_built_up_area(points: np.ndarray, lengths: np.ndarray) -> np.ndarray:
    """True for each street with many others around it. Everything is in meters."""
    middles = shapely.points(points)
    street, neighbor = shapely.STRtree(middles).query(
        middles, predicate="dwithin", distance=BUILT_UP_RADIUS_M
    )
    around = np.bincount(street, weights=lengths[neighbor], minlength=len(points))
    return around >= BUILT_UP_STREET_M


def estimate_from_nearby(
    points: np.ndarray, kinds: np.ndarray, values: np.ndarray
) -> np.ndarray:
    """Return the median value of each road's nearest recorded roads of its own kind.

    ``points`` has one x, y in meters per road. ``values`` is NaN where nothing is
    recorded. Only those roads get an estimate; the rest of the result is NaN. So is a
    road without enough recorded roads within MAX_DISTANCE_M.
    """
    estimates = np.full(len(values), np.nan)
    missing = np.isnan(values)
    for kind in np.unique(kinds[missing]):
        recorded = np.flatnonzero((kinds == kind) & ~missing)
        if len(recorded) < ROADS_COMPARED:
            continue
        wanted = np.flatnonzero((kinds == kind) & missing)
        for start in range(0, len(wanted), _BATCH):
            batch = wanted[start : start + _BATCH]
            apart = points[batch, None] - points[None, recorded]
            distance = np.hypot(apart[..., 0], apart[..., 1])
            nearest = np.argpartition(distance, ROADS_COMPARED - 1)[:, :ROADS_COMPARED]
            farthest = np.take_along_axis(distance, nearest, axis=1).max(axis=1)
            median = np.median(values[recorded][nearest], axis=1)
            estimates[batch] = np.where(farthest <= MAX_DISTANCE_M, median, np.nan)
    return estimates
