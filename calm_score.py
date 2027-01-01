"""How calm a road is to cycle on, from 0 (avoid) to 100.

The rule and its limits are explained in docs/adr/0005-calm-score.md.
"""

from __future__ import annotations

from dataclasses import dataclass
import re

import numpy as np

CAR_FREE = {"cycleway", "path", "track", "footway", "pedestrian", "bridleway"}

# Typical (mph, cars per day), used only when a road has no real value and there are
# not enough recorded roads nearby to estimate one.
# Ordered from calmest to busiest.
TYPICAL = {
    "living_street": (15, 200),
    "service": (15, 200),
    "residential": (25, 500),
    "unclassified": (35, 1500),
    "tertiary": (35, 5000),
    "secondary": (35, 10000),
    "primary": (40, 18000),
    "trunk": (50, 33000),
    "motorway": (65, 60000),
}
# Streets where the typical values are used even if similar roads nearby are recorded.
# Mostly the busier ones are recorded, so they would make the others look too busy.
RARELY_RECORDED = {"living_street", "service", "residential"}
_BUSYNESS = {kind: rank for rank, kind in enumerate(TYPICAL)}

# (value, points lost). Points change evenly between these and stay flat outside.
SPEED_POINTS = ((25, 0), (30, 10), (35, 20), (40, 35), (45, 50))
# Speed matters less when few cars pass: (cars per day, share of SPEED_POINTS lost).
SPEED_SHARE = ((100, 0.4), (1000, 1.0))
CARS_POINTS = ((500, 0), (1000, 5), (2500, 15), (4000, 30), (10000, 55))
MANY_LANES, MANY_LANES_POINTS = 4, 15
FAST_MPH = 45
# Extra points lost to traffic on fast roads without space for bikes. If the traffic is
# not known well enough, the score is 0.
FAST_CARS_POINTS = ((1000, 0), (2000, 50))
RIDEABLE_SHOULDER_FT = 4

LEVELS = ("calm", "okay", "busy", "avoid")


@dataclass(frozen=True)
class Road:
    kind: str
    speed_mph: float
    cars_per_day: float
    lanes: float | None = None
    own_space: bool = False  # bike lane, or a shoulder wide enough to ride on
    cars_known: bool = False  # True if counted, or estimated from real counts


def _points(value: float, scale: tuple[tuple[float, float], ...]) -> float:
    return float(np.interp(value, *zip(*scale)))


def calm_score(road: Road) -> int:
    if road.kind in CAR_FREE:
        return 100
    lost = _points(road.speed_mph, SPEED_POINTS)
    lost *= _points(road.cars_per_day, SPEED_SHARE)
    if road.speed_mph >= FAST_MPH and not road.own_space:
        if not road.cars_known:
            return 0
        lost += _points(road.cars_per_day, FAST_CARS_POINTS)
    lost += _points(road.cars_per_day, CARS_POINTS)
    if road.lanes is not None and road.lanes >= MANY_LANES:
        lost += MANY_LANES_POINTS
    if road.own_space:
        lost /= 2
    return max(0, round(100 - lost))


def calm_level(score: int) -> str:
    if score >= 85:
        return "calm"
    if score >= 50:
        return "okay"
    return "busy" if score > 0 else "avoid"


def _tag_values(value) -> list[str]:
    """OSMnx gives a list when it joined road pieces with different tags."""
    if value is None:
        return []
    return [str(v) for v in value] if isinstance(value, list) else [str(value)]


def road_kind(tags: dict) -> str:
    """Return the busiest kind of road in the tags."""
    kinds = [v.removesuffix("_link") for v in _tag_values(tags.get("highway"))]
    streets = [kind for kind in kinds if kind in _BUSYNESS]
    if streets:
        return max(streets, key=_BUSYNESS.__getitem__)
    return kinds[0] if kinds and kinds[0] in CAR_FREE else "unclassified"


def osm_speed_mph(tags: dict) -> float | None:
    speeds = [
        float(match[1])
        for value in _tag_values(tags.get("maxspeed"))
        if (match := re.fullmatch(r"(\d+(?:\.\d+)?) ?mph", value))
    ]
    return max(speeds, default=None)


def osm_lanes(tags: dict) -> float | None:
    # On a one-way street the tag may cover only half of a divided road.
    if str(tags.get("oneway")) == "True":
        return None
    lanes = [float(v) for v in _tag_values(tags.get("lanes")) if v.isdigit()]
    return max(lanes, default=None)


def has_bike_lane(tags: dict) -> bool:
    """True if there is a bike lane or track for each direction of travel."""

    def lane(key: str) -> bool:
        values = _tag_values(tags.get(key))
        return bool(values) and all(v in {"lane", "track"} for v in values)

    left, right = lane("cycleway:left"), lane("cycleway:right")
    if lane("cycleway") or lane("cycleway:both"):
        return True
    if str(tags.get("oneway")) == "True":
        return left or right
    return left and right
