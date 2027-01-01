#!/usr/bin/env python3

from __future__ import annotations

import argparse
from pathlib import Path

import geopandas as gpd
import networkx as nx
import osmnx as ox
from shapely.geometry import LineString, Point, box
from shapely.geometry.base import BaseGeometry
from shapely.prepared import prep

from graph_rendering import MapStyle, save_road_map
from road_pruning import mark_beyond_boundary


DEFAULT_PLACE = "Jefferson County, Kentucky, USA"
METERS_PER_MILE = 1609.344
BIKE_LANE_TAGS = ["cycleway", "cycleway:both", "cycleway:left", "cycleway:right"]


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Generate a black-on-white road map with OSMnx."
    )
    parser.add_argument(
        "--place",
        default=DEFAULT_PLACE,
        help=(
            "Place or boundary name to download from OpenStreetMap. Defaults to "
            "Jefferson County because the OSM Louisville city boundary contains "
            "interior holes that omit roads in incorporated municipalities."
        ),
    )
    parser.add_argument(
        "--output",
        default="output/roads.png",
        help="Output image path. Use .png for raster output or .svg for vector output.",
    )
    parser.add_argument(
        "--network-type",
        default="bike",
        choices=["all", "all_public", "bike", "drive", "drive_service", "walk"],
        help="OSMnx network type to render.",
    )
    parser.add_argument(
        "--figsize",
        type=float,
        default=16.0,
        help="Figure size in inches for both width and height.",
    )
    parser.add_argument(
        "--dpi",
        type=int,
        default=600,
        help="Raster DPI. Ignored by vector formats such as SVG.",
    )
    parser.add_argument(
        "--line-width",
        type=float,
        default=0.4,
        help="Road line width.",
    )
    area = parser.add_mutually_exclusive_group()
    area.add_argument(
        "--expand-miles",
        type=float,
        default=0.0,
        help="Expand the area by this many miles in each direction from the place boundary.",
    )
    area.add_argument(
        "--radius-miles",
        type=float,
        help="Use a circle this many miles around the center of the place, not its boundary.",
    )
    parser.add_argument(
        "--overpass-url",
        default=ox.settings.overpass_url,
        help="OpenStreetMap download server. Try another one if the default refuses.",
    )
    args = parser.parse_args()
    if args.radius_miles is not None and args.radius_miles <= 0:
        parser.error("--radius-miles must be more than 0")
    return args


def circle_around(lat: float, lon: float, miles: float) -> BaseGeometry:
    center = gpd.GeoSeries([Point(lon, lat)], crs="epsg:4326")
    flat = center.to_crs(center.estimate_utm_crs())
    return flat.buffer(miles * METERS_PER_MILE, quad_segs=32).to_crs("epsg:4326").iloc[0]


def download_roads(area: BaseGeometry, network_type: str) -> nx.MultiDiGraph:
    """Download the roads in an area, following roads that cross its boundary.

    Those roads run to their first junction outside, which is marked so that
    pruning knows they continue.
    """
    graph = ox.graph_from_polygon(
        area,
        network_type=network_type,
        simplify=True,
        retain_all=True,
        truncate_by_edge=True,
    )
    points = ox.graph_to_gdfs(graph, edges=False).geometry
    outside = set(points.index[~points.intersects(area)])

    # Drop roads that never enter the area.
    prepared_area = prep(area)
    never_inside = []
    for u, v, key, data in graph.edges(keys=True, data=True):
        if u in outside and v in outside:
            line = data.get("geometry") or LineString([points[u], points[v]])
            if not prepared_area.intersects(line):
                never_inside.append((u, v, key))
    graph.remove_edges_from(never_inside)

    mark_beyond_boundary(graph, outside)
    return graph


def main() -> None:
    args = parse_args()
    output_path = Path(args.output).expanduser().resolve()
    output_path.parent.mkdir(parents=True, exist_ok=True)
    graph_path = output_path.with_suffix(".graphml")

    ox.settings.use_cache = True
    ox.settings.overpass_url = args.overpass_url
    ox.settings.log_console = True
    ox.settings.useful_tags_way = [*ox.settings.useful_tags_way, *BIKE_LANE_TAGS]

    figsize = args.figsize
    if args.radius_miles is not None:
        lat, lon = ox.geocode(args.place)
        area = circle_around(lat, lon, args.radius_miles)
        print(f"Using {args.radius_miles:g} miles around {lat:.4f}, {lon:.4f}")
    else:
        gdf = ox.geocode_to_gdf(args.place)
        area = gdf.union_all()
    if args.expand_miles > 0:
        # Get bounds of the place and expand by the specified distance
        bounds = gdf.total_bounds  # [minx, miny, maxx, maxy]
        
        # Convert miles to degrees (approximate at this latitude)
        # 1 degree latitude ≈ 69 miles
        # 1 degree longitude ≈ 54 miles at ~38°N latitude (Louisville area)
        lat_expansion = args.expand_miles / 69.0
        lon_expansion = args.expand_miles / 54.0
        
        # bounds format: [minx, miny, maxx, maxy] = [west, south, east, north]
        north = bounds[3] + lat_expansion
        south = bounds[1] - lat_expansion
        east = bounds[2] + lon_expansion
        west = bounds[0] - lon_expansion
        
        # Calculate original bounds dimensions in miles
        original_lat_miles = (bounds[3] - bounds[1]) * 69.0
        original_lon_miles = (bounds[2] - bounds[0]) * 54.0
        
        # Calculate expanded bounds dimensions in miles
        expanded_lat_miles = (north - south) * 69.0
        expanded_lon_miles = (east - west) * 54.0
        
        # Scale figsize proportionally to maintain resolution per mile
        lat_scale = expanded_lat_miles / original_lat_miles if original_lat_miles > 0 else 1.0
        lon_scale = expanded_lon_miles / original_lon_miles if original_lon_miles > 0 else 1.0
        figsize = args.figsize * max(lat_scale, lon_scale)
        
        area = box(west, south, east, north)
        print(f"Expanded area by {args.expand_miles} miles in each direction")
        print(f"Adjusted figsize from {args.figsize} to {figsize:.1f} to maintain resolution")

    graph = download_roads(area, args.network_type)
    style = MapStyle(figsize=figsize, dpi=args.dpi, line_width=args.line_width)
    style.store_on(graph)
    ox.save_graphml(graph, graph_path)

    projected = ox.project_graph(graph)
    save_road_map(output_path, [(projected, "black")], extent=projected, style=style)
    print(f"Saved map to {output_path}")
    print(f"Saved road graph to {graph_path}")


if __name__ == "__main__":
    main()
