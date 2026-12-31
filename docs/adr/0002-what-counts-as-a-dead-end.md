# 2. What counts as a dead end

Status: accepted (2026-12-31)

## Decision

Keep a road if, **whichever single road is closed, you could still get from it to
the main network or off the edge of the map**. Remove every other road.

The main network is the group of roads, joined by loops, with the most road in it.

| Case | Result |
|---|---|
| Dead-end street, with any branches | removed |
| Neighborhood with one road in | removed |
| Neighborhood with two roads in | kept |
| Cul-de-sac loop at the end of a street | removed |
| Loop that starts and ends at the same kept junction | kept |
| Two different roads between the same junctions | kept (a loop) |
| Road that crosses the map boundary | kept, even if it is the only one |
| Road that stops just inside the boundary | removed |
| Road from outside that stops inside the area | removed |
| Roads not connected to the main network | removed, unless they pass through the area |

One-way restrictions are ignored. A two-way street is stored as two edges but
counts as one road.

## Roads that cross the boundary

`generate_map.py` keeps each crossing road up to its first junction outside the
area and marks that junction `beyond_boundary`. Pruning treats everything outside
as one place that is well connected to the main network. Being near the boundary
is not enough: the road has to cross it.

A cul-de-sac that crosses the line and ends just outside is therefore kept.

## How this is protected

- `tests/test_road_pruning.py` has a test for each case in the table.
- It also compares the result with a slow, literal version of the rule on 500
  random networks, and has a time limit on a county-sized network.

Change this document and the tests together.
