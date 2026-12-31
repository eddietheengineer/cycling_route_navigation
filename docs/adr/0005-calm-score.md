# 5. The calm score

Status: accepted (2026-12-31)

## Decision

Each road starts at 100 and loses points. Car-free paths stay at 100.

| Speed limit | Points lost |
|---|---|
| up to 25 mph | 0 |
| up to 30 mph | 10 |
| up to 35 mph | 20 |
| up to 40 mph | 35 |
| above 40 mph | 50 |

| Cars per day | Points lost |
|---|---|
| up to 1,000 | 0 |
| up to 2,500 | 10 |
| up to 4,000 | 20 |
| up to 10,000 | 40 |
| above 10,000 | 55 |

- Four or more lanes: lose 15 more.
- Bike lane in each direction, or a paved shoulder of at least 4 ft: lose half as much.
- **45 mph or more without either of those: the score is 0**, however quiet the road.

| Level | Score |
|---|---|
| Calm | 85-100 |
| Okay | 50-84 |
| Busy | 1-49 |
| Avoid | 0 |

Roads are scored, not removed. Taking out busy roads could cut calm areas off from
each other, and a route may need a short stretch of one.

## Limits

- The points are a starting judgment, not fitted to data. Adjust them after comparing
  the map with roads you know.
- Most local streets have no traffic count and are assumed quiet, so a busy
  cut-through street can look calm.
- Surface, hills and intersections are not considered.

The values are in `calm_score.py`, with tests in `tests/test_calm_score.py`. Change
this document, the values and the tests together.
