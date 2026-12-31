# 1. Prune roads, not pixels

Status: accepted (2026-12-31)

## Context

Dead ends used to be found in the finished PNG: thin every line to one pixel,
treat each pixel as a point in a graph, prune, redraw, and repeat. For Jefferson
County that took 6.6 minutes on one core, whatever `--workers` was set to.

It also gave answers that depended on the drawing. At county scale a line covers
about 22 m of ground, so separate roads that nearly touch became connected, and
roads crossing at an overpass became a junction.

## Decision

Prune the OpenStreetMap road graph before drawing. The road graph
(`roads.graphml`) is what the scripts pass to each other. Images are only output.

## Consequences

- Pruning takes seconds and does not depend on `--dpi`, `--figsize` or
  `--line-width`.
- It needs no multithreading, so the `--workers` options were removed.
- Results differ from the image method, because they follow real connections.
- Quality depends on OpenStreetMap. Two roads that meet on the ground but are not
  joined in the data are not connected here either.
