# 5. The calm score

Status: accepted (2026-12-31)

## Decision

Each road starts at 100 and loses points. Car-free paths stay at 100.

Points change evenly between the values below, and stay flat outside them. For
example, 750 cars a day loses 2.5. Small differences in traffic therefore make small
differences in the score.

| Speed limit | Points lost |
|---|---|
| 25 mph or less | 0 |
| 30 mph | 10 |
| 35 mph | 20 |
| 40 mph | 35 |
| 45 mph or more | 50 |

**Speed counts for less on quiet roads**, because few cars pass. The points above are
multiplied by a share that grows with traffic:

| Cars per day | Share of the speed points |
|---|---|
| 100 or fewer | 40% |
| 550 | 70% |
| 1,000 or more | 100% |

| Cars per day | Points lost |
|---|---|
| 500 or fewer | 0 |
| 1,000 | 5 |
| 2,500 | 15 |
| 4,000 | 30 |
| 10,000 or more | 55 |

- Four or more lanes: lose 15 more.
- Bike lane in each direction, or a paved shoulder of at least 4 ft: lose half as much.
- **45 mph or more without either of those: the score is 0, unless there are few
  cars.**

| Cars per day, at 45 mph or more | Result |
|---|---|
| 100 | 80, "okay" |
| 500 | 67, "okay" |
| 1,000 | 45, "busy" |
| 1,500 | 17, "busy" |
| about 1,800 or more, or not known | 0, "avoid" |

Above 1,000 cars a day these roads lose extra points, 50 more by 2,000. Quiet ones are
spared because most Kentucky country roads have a 55 mph limit, and many of them are
pleasant lanes with little traffic. Traffic is known if it was counted or estimated from counts nearby. A fixed value for the kind
of road is not enough, except on residential streets. See
[ADR 6](0006-estimates-from-nearby-roads.md).

| Level | Score |
|---|---|
| Calm | 85-100 |
| Okay | 50-84 |
| Busy | 1-49 |
| Avoid | 0 |

The levels are names for parts of the scale. Maps color roads by score, from blue
through gold to orange, so roads on either side of a level boundary look alike. Only
"avoid" has a separate color, dark red, because it is a warning and not just a low
score.

Roads are scored, not removed. Taking out busy roads could cut calm areas off from
each other, and a route may need a short stretch of one.

## Limits

- The points are a starting judgment, not fitted to data. Adjust them after comparing
  the map with roads you know.
- Most roads have estimated values, not recorded ones. The smooth scale does not make
  those scores more exact.
- Most local streets have no traffic count and are assumed quiet, so a busy
  cut-through street can look calm.
- A quiet fast road can still have fast passes, poor sight lines and no shoulder.
  "Okay" means few cars, not safe.
- Surface, hills and intersections are not considered.

The values are in `calm_score.py`, with tests in `tests/test_calm_score.py`. Change
this document, the values and the tests together.
