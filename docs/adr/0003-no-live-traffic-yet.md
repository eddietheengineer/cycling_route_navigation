# 3. No live traffic yet

Status: accepted (2026-12-31)

## Context

The `lookforTraffic` branch colors roads using TomTom. It looked up every road
before pruning was applied, which would be 125,427 requests for Jefferson County.
One failed request stopped the run and lost what had been fetched.

## Decision

Leave traffic out until pruning is settled. Nothing here calls TomTom. The old
script is still on the `lookforTraffic` branch.

## When it comes back

- Look up only the roads in `roads_no_dead_ends.graphml`.
- Save responses as they arrive, retry failures, and set a request limit.
- Draw traffic colors as layers with `graph_rendering.save_road_map`.
