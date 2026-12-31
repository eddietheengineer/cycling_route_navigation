# 4. Where road data comes from

Status: accepted (2026-12-31)

## Context

[Issue 4](https://github.com/eddietheengineer/cycling_route_navigation/issues/4)
asks for speed limits, lanes, shoulders and traffic volume. In Jefferson County,
OpenStreetMap has a speed limit for 18% of street miles, lanes for 10%, and no
traffic counts.

## Decision

Use the first of these that has a value:

1. **Kentucky state data (KYTC).** One free layer has speed limits, traffic counts,
   lanes and shoulder widths. It covers most collectors and arterials, and few
   local streets.
2. **OpenStreetMap**, for speed limits, lanes and bike lanes.
3. **A typical value** for the kind of road, for speed and traffic.

Every scored road records which one was used (`speed_source`, `cars_source`).

## Matching state data to roads

Points every 20 m along a road look for a state road within 15 m that runs the same
way, preferring the same name. At least 60% of the points must find one. Paths,
driveways and parking aisles are never matched, because they often run beside a road
the state does cover.

In Jefferson County, 94% or more of matched miles on each main kind of road have the
same name in both sources. Where both have a speed limit, they agree on 91% of roads.

## Not used

- **TomTom:** it reports current speed, not how many cars use a road. See
  [ADR 3](0003-no-live-traffic-yet.md).
- **Strava heatmap:** [Strava's terms](https://www.strava.com/legal/terms) prohibit
  automated collection.
- **`lane_markings`, `divider` and `width` tags:** on 1% or less of street miles.

## Limits

The state data covers only Kentucky. Elsewhere, scores use OpenStreetMap and typical
values.
