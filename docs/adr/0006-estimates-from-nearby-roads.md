# 6. Estimate missing values from nearby roads

Status: accepted (2026-12-31)

## Why

Roads without a recorded speed limit or traffic count got one fixed value per kind of
road. Near Louisville those values were far off: 35 mph and 5,000 cars a day for a
tertiary road, where the recorded middle values are 55 mph and about 770. They suit
cities, and most of the area is rural.

## Decision

Use the median of the 5 nearest recorded roads of the same kind, up to 32 km away.
Speed limits and traffic counts are estimated separately.

Exceptions:

- **Traffic on residential streets stays at 500 cars a day.** Mostly the busier ones
  are counted, so their neighbors would look too busy. On country residential roads
  that the states class as "local", the recorded middle value is about 280, and 75%
  have 500 or fewer.
- **Residential streets in built-up areas stay at 25 mph**, for the same reason. About
  85% of those with a limit in OpenStreetMap have 25 or less. Built up means at least
  5 km of street within 1 km.
- With too few recorded roads nearby, the fixed values in `calm_score.py` are used.

Estimates are used like counts on fast roads (see [ADR 5](0005-calm-score.md)). Fixed
traffic values are not, except on residential streets.

Every estimate is labeled: `speed_source` and `cars_source` are "nearby" or "typical".

## How well it works

Test: hide the recorded values of whole roads within 40 miles of Louisville, estimate
them from the others, and compare.

| All but residential, both values hidden | Fixed values | Nearby roads |
|---|---|---|
| Same level as with real values | 34% of miles | 77% |
| Average score error | 19.6 | 10.1 |
| "Avoid" roads shown as okay or calm | 1% | **8%** |

Across all kinds, the average speed error falls from 10.2 to 2.9 mph. Using 15 or 40
roads instead of 5 was worse.

Fixed values rarely missed an "avoid" road because they made most roads look busy.

## Limits

- **About 1 in 13 "avoid" roads with no recorded values could look okay or calm.** For
  tertiary and smaller roads it is nearly half, though few of those are "avoid". With a recorded speed
  limit and only the traffic estimated, it is about 1 in 55, or 1 in 8 for the smaller
  roads. `make_web_map.py --gray-unknown-speed` shows only roads with a recorded limit.
- The test was done before Kentucky's 911 speed limits were added.
- The test uses roads that have recorded values. Roads without them may differ.
