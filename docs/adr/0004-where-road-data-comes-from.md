# 4. Where road data comes from

Status: accepted (2026-12-31)

## Context

[Issue 4](https://github.com/eddietheengineer/cycling_route_navigation/issues/4)
asks for speed limits, lanes, shoulders and traffic volume. In Jefferson County,
OpenStreetMap has a speed limit for 18% of street miles, lanes for 10%, and no
traffic counts.

## Decision

Use the first of these that has a value:

1. **Official road data.** Both layers are free and have speed limits, traffic counts,
   lanes and shoulder widths. They cover most collectors and arterials, and few local
   streets.
   - Kentucky: the state's own layer (KYTC).
   - Indiana: the federal Highway Performance Monitoring System (HPMS), 2024, which
     the Indiana Department of Transportation reports to.
2. **OpenStreetMap**, for speed limits, lanes and bike lanes.
3. **Kentucky's 911 road file**, for speed limits in Jefferson, Henry, Spencer and
   Trimble counties. It covers most local streets there, and is free to use (CC0).
4. **The legal limit**, 55 mph, for Indiana country roads that officially have no posted
   limit and do have a traffic count. Uncounted ones get an estimate instead: most
   are small county lanes, where few people drive that fast.
5. **An estimate from nearby roads** of the same kind, or a typical value where that
   does not work. See [ADR 6](0006-estimates-from-nearby-roads.md).

Every scored road records which one was used (`speed_source`, `cars_source`).

## Matching state data to roads

Points every 20 m along a road look for a state road within 15 m that runs the same
way, preferring the same name. At least 60% of the points must find one. Paths,
driveways and parking aisles are never matched, because they often run beside a road
the state does cover.

In Jefferson County, 94% or more of matched miles on each main kind of road have the
same name in both sources. Where both have a speed limit, they agree on 91% of roads.

## How good the Indiana data is

Within 40 miles of Louisville:

- It raises main roads with a real traffic count from 62% to 89% of miles.
- Lanes agree with OpenStreetMap on 92% of roads.
- **Posted limits agree with OpenStreetMap on only 57% of 189 miles**, and are within
  5 mph on 77%. They match Indiana DOT's own records on 99%, so the copy is faithful. A
  third source, from Purdue University, sides with each about equally where they
  differ. Treat Indiana speed limits as less certain than Kentucky's.
- They are still better than one fixed value per kind of road: on those miles they
  differ from OpenStreetMap by 4 mph on average, and fixed values by 10.

## How good the 911 speed limits are

Each county fills in its own part of the file, so each was compared with the state's
limits, by miles within 40 miles of Louisville:

| County | Same as the state | Used |
|---|---|---|
| Trimble | 98% | yes |
| Spencer | 95% | yes |
| Jefferson | 93% | yes |
| Henry | 86% | yes |
| Nelson | 45% | no |

The other counties here leave the limit empty. In Jefferson County, nearly all local
streets are listed as 25 mph, so those may be defaults and not signs. On residential
streets there, they still agree with OpenStreetMap on 95% of 196 miles.

## Not used

- **TomTom:** it reports current speed, not how many cars use a road. See
  [ADR 3](0003-no-live-traffic-yet.md).
- **Indiana's street centerlines:** the only speed limits near Louisville are from
  Clark County, and 95% of them are 30 mph, which looks like a placeholder.
- **Indiana's open traffic count layer (LRSE_AADT):** its counts are from 2014.
- **Strava heatmap:** [Strava's terms](https://www.strava.com/legal/terms) prohibit
  automated collection.
- **`lane_markings`, `divider` and `width` tags:** on 1% or less of street miles.

## Limits

Official data covers only Kentucky and Indiana. Elsewhere, scores use OpenStreetMap and
estimates. HPMS exists for every state, so others could be added the same way.
