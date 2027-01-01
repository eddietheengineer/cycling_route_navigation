# Cycling Route Navigation

Tools for generating and analyzing cycling route maps from OpenStreetMap data.

## Setup

### Create and Activate Virtual Environment

Create a virtual environment:

```bash
python -m venv venv
```

Activate the virtual environment:

**macOS/Linux:**
```bash
source venv/bin/activate
```

**Windows:**
```bash
venv\Scripts\activate
```

### Install Dependencies

Install required packages:

```bash
pip install -r requirements.txt
```

## Scripts

### generate_map.py

Downloads the roads for an area with [OSMnx](https://osmnx.readthedocs.io/), saves them as a road graph (`.graphml`), and draws a black-on-white map. Roads that cross the area's boundary are followed to their first junction outside.

**Basic Usage:**

```bash
python generate_map.py --place "Your Location"
```

**Examples:**

Generate a map of Louisville, Kentucky:
```bash
python generate_map.py --place "Louisville, Kentucky, USA"
```

Generate a map of a specific region:
```bash
python generate_map.py --place "San Francisco, California, USA"
```

Generate a map with custom output path:
```bash
python generate_map.py --place "Brooklyn, New York, USA" --output output/brooklyn_map.png
```

**Finding Location Information:**

1. **City, State, Country**: Use standard geographic names
   - Example: `"Seattle, Washington, USA"`
   - Example: `"Paris, France"`

2. **County/Region Names**: For larger areas
   - Example: `"Jefferson County, Kentucky, USA"`
   - Example: `"Los Angeles County, California, USA"`

3. **Neighborhoods**: Include city and country
   - Example: `"Greenwich Village, New York, USA"`

4. **Custom Boundaries**: Use OSM relation IDs (advanced)
   - OSM relation IDs can be found at [OpenStreetMap](https://www.openstreetmap.org/)

**Available Options:**

- `--place`: Location name to download from OpenStreetMap (default: "Jefferson County, Kentucky, USA")
- `--output`: Output image path, supports .png or .svg (default: "output/roads.png")
- `--network-type`: Road network type to render (default: "bike")
  - Options: `all`, `all_public`, `bike`, `drive`, `drive_service`, `walk`
- `--figsize`: Figure size in inches for both width and height (default: 16.0)
- `--dpi`: Raster DPI for PNG output (default: 600)
- `--line-width`: Road line width in pixels (default: 0.4)
- `--expand-miles`: Expand the area by this many miles in each direction (default: 0.0)
- `--radius-miles`: Use a circle this many miles around the center of the place, instead of its boundary
- `--overpass-url`: OpenStreetMap download server, in case the default one is overloaded. Finished pieces of a download are cached, so running the same command again continues it

**Examples with Options:**

```bash
# Generate a hiking network map
python generate_map.py --place "Boulder, Colorado, USA" --network-type walk

# Generate a high-resolution map
python generate_map.py --place "Portland, Oregon, USA" --dpi 1200

# Generate a larger area map
python generate_map.py --place "Denver, Colorado, USA" --expand-miles 10

# Everything within 40 miles of Louisville
python generate_map.py --place "Louisville, Kentucky, USA" --radius-miles 40 --output output/louisville_40mi.png

# Generate an SVG vector map
python generate_map.py --place "Austin, Texas, USA" --output output/austin_map.svg
```

### prune_dead_end_roads.py

Removes dead ends from the road graph, then draws the result. It keeps roads that leave the area. [ADR 2](docs/adr/0002-what-counts-as-a-dead-end.md) lists exactly what is kept and removed.

**Usage:**

```bash
python prune_dead_end_roads.py                      # uses output/roads.graphml
python prune_dead_end_roads.py output/austin_map.graphml
```

### score_roads.py

Scores how calm each road is for cycling, from 0 (avoid) to 100, using official road data for Kentucky and Indiana: speed limits, traffic counts, lanes and shoulders. Four counties around Louisville also have local speed limits from Kentucky's 911 road file. Missing values are estimated from nearby roads of the same kind. [ADR 4](docs/adr/0004-where-road-data-comes-from.md) explains the sources and [ADR 6](docs/adr/0006-estimates-from-nearby-roads.md) the estimates. [ADR 5](docs/adr/0005-calm-score.md) explains the score.

**Usage:**

```bash
python score_roads.py                               # uses output/roads_no_dead_ends.graphml
```

Road graphs made before this script was added have no bike lane data. Run `generate_map.py` and `prune_dead_end_roads.py` again to include it.

### make_web_map.py

Turns the scored roads into one web page with a zoomable map. Click a road for its name, speed limit, traffic count and score. Neighborhood streets, then driveways and parking aisles (gray), appear as you zoom in.

**Usage:**

```bash
python make_web_map.py                              # uses output/roads_scored.graphml
python make_web_map.py --gray-unknown-speed         # only colors roads with a recorded speed limit
```

With `--gray-unknown-speed`, roads are gray and have no score unless their speed limit is recorded. Their traffic may still be assumed: click a road to see. This goes in a separate page, `roads_calm_known.html`.

Open the `.html` file in a browser. It needs an internet connection for the map library and the [OpenFreeMap](https://openfreemap.org/) background.

## Output

Files are saved next to the generated map, in `output/` by default:

- `roads.png` - All roads
- `roads.graphml` - Road graph, the input for pruning
- `roads_no_dead_ends.png` - Roads left after pruning
- `roads_no_dead_ends.graphml` - Road graph after pruning
- `roads_removed.png` - Kept roads in black, removed roads in red
- `roads_calm.png` - Roads colored by how calm they are
- `roads_scored.graphml` - Road graph with scores and the values behind them
- `roads_calm.html` - Zoomable map of the scores

## Tests

```bash
python -m unittest discover tests
```

GitHub runs them on every pull request and every push to `main`.

## Design decisions

1. [Prune roads, not pixels](docs/adr/0001-prune-roads-not-pixels.md)
2. [What counts as a dead end](docs/adr/0002-what-counts-as-a-dead-end.md)
3. [No live traffic yet](docs/adr/0003-no-live-traffic-yet.md)
4. [Where road data comes from](docs/adr/0004-where-road-data-comes-from.md)
5. [The calm score](docs/adr/0005-calm-score.md)

## Cache

Downloaded OSM and state road data is cached in the `cache/` folder to avoid re-downloading during development.
