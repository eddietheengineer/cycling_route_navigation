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

Generates a black-on-white road map using [OSMnx](https://osmnx.readthedocs.io/).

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
- `--workers`: Number of worker threads for numeric operations (default: auto-detected)
- `--graph-output`: Optional GraphML path saved alongside the image for later overlays
- `--metadata-output`: Optional JSON metadata path saved alongside the image
- `--mask-output`: Optional `.npz` road-mask artifact for faster downstream loading

**Examples with Options:**

```bash
# Generate a hiking network map
python generate_map.py --place "Boulder, Colorado, USA" --network-type walk

# Generate a high-resolution map
python generate_map.py --place "Portland, Oregon, USA" --dpi 1200

# Generate a larger area map
python generate_map.py --place "Denver, Colorado, USA" --expand-miles 10

# Generate an SVG vector map
python generate_map.py --place "Austin, Texas, USA" --output output/austin_map.svg
```

### prune_dead_end_roads.py

Removes dead-end roads from a `.npz` road-mask artifact using skeletonization and graph algorithms.

**Usage:**

```bash
python prune_dead_end_roads.py                    # uses output/roads.mask.npz by default
python prune_dead_end_roads.py output/roads_complete.mask.npz
```

The script writes both outputs in the same directory as the input:
- `<input_stem>_no_dead_ends.png`
- `<input_stem>_no_dead_ends.npz`

### render_live_traffic.py

Renders live traffic colors on top of the pruned road map using TomTom flow data.

**Usage:**

```bash
export TOMTOM_TRAFFIC_API_KEY=...
python render_live_traffic.py
# or explicitly:
python render_live_traffic.py --artifact output/roads_no_dead_ends.npz --output output/roads_no_dead_ends_live_traffic.png
```

### visualize_removed_roads.py

Creates a visualization comparing original and pruned road maps, showing removed roads in red.

**Usage:**

```bash
python visualize_removed_roads.py --original output/roads_expanded.png --pruned output/roads_no_dead_ends.png
```

## Output

Generated maps and visualizations are saved in the `output/` folder:

- `roads.png` - Original road map
- `roads.graphml` - Reusable original road graph
- `roads.map.json` - Rendering metadata for the graph/map pair
- `roads.mask.npz` - Reusable binary road-mask artifact from map generation
- `roads_expanded.png` - Expanded road map
- `roads_no_dead_ends.png` - Pruned road map (dead ends removed)
- `roads_no_dead_ends.npz` - Reusable pruning artifact
- `roads_removed_visualization.png` - Visualization of removed roads
- `roads_live_traffic.png` - Live traffic overlay

## Cache

Downloaded OSM data is cached in the `cache/` folder to avoid re-downloading during development.
