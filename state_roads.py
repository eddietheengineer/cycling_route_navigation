"""Speed limits, traffic counts, lanes and shoulders from official road data.

Sources: Kentucky Transportation Cabinet (KYTC), "All Road Assets" layer, and for
Indiana the US Department of Transportation's Highway Performance Monitoring System
(HPMS), which Indiana reports to. County speed limits come from Kentucky's 911 road
file. See docs/adr/0004-where-road-data-comes-from.md.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
import hashlib
import json
from pathlib import Path
import re

import geopandas as gpd
import networkx as nx
import numpy as np
import pandas as pd
import requests
import shapely

from calm_score import CAR_FREE, road_kind
from graph_rendering import street_lines
from road_pruning import iter_streets

# legal_speed_mph is the limit set by law where no limit is posted.
VALUES = ["speed_mph", "legal_speed_mph", "cars_per_day", "lanes", "shoulder_ft"]


@dataclass(frozen=True)
class Source:
    label: str
    url: str
    id_field: str
    fields: dict[str, str]  # source field -> our name
    where: str
    clean: Callable[[pd.DataFrame], None]  # fixes what is special to this source


def _clean_kentucky(table: pd.DataFrame) -> None:
    table["legal_speed_mph"] = np.nan
    # Use the narrower side. Divided roads have a separate row for each side.
    table["shoulder_ft"] = table[["shoulder_right_ft", "shoulder_left_ft"]].min(axis=1)


NOT_POSTED = 999
RURAL = 99999
INDIANA_RURAL_LIMIT_MPH = 55
PAVED_SHOULDERS = (2, 3)


def _clean_indiana(table: pd.DataFrame) -> None:
    """Give counted, unposted country roads the legal limit. Keep only paved shoulders.

    Without a traffic count the limit stays unknown: most of those are small county
    roads where few people drive that fast, and the score could not tell them apart.
    """
    not_posted = table["speed_mph"] == NOT_POSTED
    use_legal_limit = (
        not_posted & (table["area"] == RURAL) & (table["cars_per_day"] > 0)
    )
    table.loc[not_posted, "speed_mph"] = np.nan
    table["legal_speed_mph"] = np.where(
        use_legal_limit, INDIANA_RURAL_LIMIT_MPH, np.nan
    )
    unpaved = table["shoulder_type"].notna() & ~table["shoulder_type"].isin(
        PAVED_SHOULDERS
    )
    table["shoulder_ft"] = table["shoulder_ft"].mask(unpaved, 0.0)


KENTUCKY = Source(
    label="Kentucky",
    url=(
        "https://kygisserver.ky.gov/arcgis/rest/services/WGS84WM_Services/"
        "Ky_AllRoad_Assets_Flattened_WGS84WM/MapServer/0/query"
    ),
    id_field="OBJECTID",
    fields={
        "Road_Name": "name",
        "Speed_Limit_Posted_MPH": "speed_mph",
        "Traffic_Last_Count": "cars_per_day",
        "Lanes_Total_Number_Driving": "lanes",
        "Shoulder_Surface_Width_C_R_Ft": "shoulder_right_ft",
        "Shoulder_Surface_Width_NC_R_Ft": "shoulder_left_ft",
    },
    # Bikes are not allowed on these, so they can only be matched by mistake.
    where=(
        "(Speed_Limit_Posted_MPH > 0 OR Traffic_Last_Count > 0)"
        " AND Functional_Class NOT LIKE '%Interstate%'"
        " AND Functional_Class NOT LIKE '%Freeway%'"
    ),
    clean=_clean_kentucky,
)
INDIANA = Source(
    label="Indiana",
    url=(
        "https://geo.dot.gov/server/rest/services/Hosted/"
        "HPMS_FULL_IN_2024/FeatureServer/0/query"
    ),
    id_field="objectid",
    fields={
        "routename": "name",
        "speed_limit": "speed_mph",
        "aadt": "cars_per_day",
        "through_lanes": "lanes",
        "shoulder_width_r": "shoulder_ft",
        "shoulder_type": "shoulder_type",
        "urban_id": "area",
    },
    # Leaves out interstates, other freeways, ramps, and the far side of divided
    # roads, which has no values. Roads without values stay in: many have no name, so
    # a street has to find its own row and not a busier one beside it.
    where=(
        "(f_system IS NULL OR f_system > 2)"
        " AND (facility_type IS NULL OR facility_type < 4)"
    ),
    clean=_clean_indiana,
)
SOURCES = (KENTUCKY, INDIANA)

# Counties whose limits agree with the state's. Nelson's do not, and the others near
# Louisville leave the limit empty. Spelled as in the data.
COUNTIES_WITH_LIMITS = (
    "JEFFERSON COUNTY",
    "Henry County",
    "Spencer County",
    "Trimble County",
)
SLOWEST_STREET_MPH = 10  # lower values mark walkways and private drives


def _clean_county_limits(table: pd.DataFrame) -> None:
    speed = table["speed_mph"]
    table["speed_mph"] = speed.where(speed >= SLOWEST_STREET_MPH)
    table[["legal_speed_mph", "cars_per_day", "lanes", "shoulder_ft"]] = np.nan


COUNTY_LIMITS = Source(
    label="Kentucky 911",
    url=(
        "https://services3.arcgis.com/ghsX9CKghMvyYjBU/arcgis/rest/services/"
        "Ky_911_Road_Centerlines_gdb/FeatureServer/2/query"
    ),
    id_field="OBJECTID",
    fields={"St_Name": "name", "SpeedLimit": "speed_mph"},
    where="County_L IN ({})".format(
        ", ".join(f"'{county}'" for county in COUNTIES_WITH_LIMITS)
    ),
    clean=_clean_county_limits,
)

# The state has no useful data on these, but they often run beside a road it covers.
NEVER_MATCHED = CAR_FREE | {"service"}

SAMPLE_SPACING_M = 20.0
MAX_DISTANCE_M = 15.0
MAX_ANGLE_DEG = 25.0
DIFFERENT_NAME_PENALTY_M = 10.0
MIN_MATCHED_SHARE = 0.6


def download_state_roads(
    bounds: tuple[float, float, float, float], cache_dir: Path = Path("cache")
) -> gpd.GeoDataFrame:
    """Get official road segments inside (west, south, east, north) degrees."""
    tables = [_download_source(source, bounds, cache_dir) for source in SOURCES]
    found = [table for table in tables if not table.empty]
    return pd.concat(found, ignore_index=True) if found else tables[0]


def download_county_limits(
    bounds: tuple[float, float, float, float], cache_dir: Path = Path("cache")
) -> gpd.GeoDataFrame:
    """Get local speed limits. Kept apart from state roads, which are more reliable."""
    return _download_source(COUNTY_LIMITS, bounds, cache_dir)


def _download_source(
    source: Source, bounds: tuple[float, float, float, float], cache_dir: Path
) -> gpd.GeoDataFrame:
    params = {
        "f": "json",
        "where": source.where,
        "geometry": ",".join(f"{value:.5f}" for value in bounds),
        "geometryType": "esriGeometryEnvelope",
        "inSR": 4326,
        "outSR": 4326,
        "outFields": ",".join(source.fields),
        "orderByFields": source.id_field,
        "geometryPrecision": 6,
    }
    key = hashlib.sha1(json.dumps([source.url, params]).encode()).hexdigest()
    cache_path = cache_dir / f"state_roads_{key}.json"
    if cache_path.exists():
        features = json.loads(cache_path.read_text())
    else:
        features = _download_pages(source, params)
        cache_dir.mkdir(parents=True, exist_ok=True)
        unfinished = cache_path.with_suffix(".part")
        unfinished.write_text(json.dumps(features))
        unfinished.replace(cache_path)
    return _to_table(source, features)


def _download_pages(source: Source, params: dict) -> list[dict]:
    features: list[dict] = []
    while True:
        response = requests.post(
            source.url, data={**params, "resultOffset": len(features)}, timeout=60
        )
        response.raise_for_status()
        page = response.json()
        if "error" in page:  # these servers report errors with status 200
            raise RuntimeError(
                f"{source.label} road data request failed: {page['error']}"
            )
        features += page["features"]
        if not page.get("exceededTransferLimit") or not page["features"]:
            return features


def _to_table(source: Source, features: list[dict]) -> gpd.GeoDataFrame:
    features = [f for f in features if (f.get("geometry") or {}).get("paths")]
    table = pd.DataFrame(
        [f["attributes"] for f in features], columns=list(source.fields)
    ).rename(columns=source.fields)
    numbers = [column for column in table if column != "name"]
    table[numbers] = table[numbers].apply(pd.to_numeric).astype(float)
    source.clean(table)
    # 0 means "not recorded" here. A 0 ft shoulder is a real value.
    for column in ("speed_mph", "cars_per_day", "lanes"):
        table[column] = table[column].where(table[column] > 0)
    return gpd.GeoDataFrame(
        table[["name", *VALUES]],
        geometry=[shapely.MultiLineString(f["geometry"]["paths"]) for f in features],
        crs="epsg:4326",
    )


_ABBREVIATIONS = {
    "STREET": "ST", "ROAD": "RD", "AVENUE": "AVE", "AV": "AVE", "BOULEVARD": "BLVD",
    "PARKWAY": "PKWY", "PKY": "PKWY", "TURNPIKE": "TPKE", "TRACE": "TRCE", "HIGHWAY": "HWY", "LANE": "LN", "DRIVE": "DR", "COURT": "CT",
    "PLACE": "PL", "TERRACE": "TER", "CIRCLE": "CIR", "TRAIL": "TRL", "NORTH": "N",
    "SOUTH": "S", "EAST": "E", "WEST": "W", "SAINT": "ST", "MOUNT": "MT",
}  # fmt: skip


def normalize_name(name: str) -> str:
    words = re.sub(r"[^A-Z0-9 ]", "", name.upper()).split()
    if words[-1:] == ["NC"]:  # the state's mark for the far side of a divided road
        words.pop()
    return " ".join(_ABBREVIATIONS.get(word, word) for word in words)


def _names(value) -> set[str]:
    values = value if isinstance(value, list) else [value]
    return {normalize_name(v) for v in values if isinstance(v, str) and v.strip()}


def _bearing(vectors: np.ndarray) -> np.ndarray:
    return np.degrees(np.arctan2(vectors[:, 1], vectors[:, 0])) % 180


def match_state_roads(
    graph: nx.MultiDiGraph, state: gpd.GeoDataFrame
) -> pd.DataFrame:
    """Find the state values for each street of a projected graph.

    Points along each street look for a state road that is close by and runs the
    same way, preferring one with the same name. Returns one row per street, in
    ``iter_streets`` order; streets without a reliable match have empty values.
    """
    streets = list(iter_streets(graph))
    empty = pd.DataFrame(
        np.nan, index=range(len(streets)), columns=[*VALUES, "matched_share"]
    )
    if not streets or state.empty:
        return empty

    # Cut state roads into straight pieces, so each has one direction.
    parts, row_of_part = shapely.get_parts(
        state.to_crs(graph.graph["crs"]).geometry.to_numpy(), return_index=True
    )
    points, part_of_point = shapely.get_coordinates(parts, return_index=True)
    joined = part_of_point[1:] == part_of_point[:-1]
    starts, ends = points[:-1][joined], points[1:][joined]
    row_of_piece = row_of_part[part_of_point[:-1][joined]]
    pieces = shapely.linestrings(np.stack([starts, ends], axis=1))
    piece_bearing = _bearing(ends - starts)

    # Sample each street at the middle of equal sections.
    lines = shapely.from_ragged_array(
        shapely.GeometryType.LINESTRING, *_ragged(street_lines(graph))
    )
    lengths = shapely.length(lines)
    samples_per_street = np.maximum(1, np.ceil(lengths / SAMPLE_SPACING_M)).astype(int)
    street_of_sample = np.repeat(np.arange(len(streets)), samples_per_street)
    first = np.repeat(
        np.cumsum(samples_per_street) - samples_per_street, samples_per_street
    )
    position = (
        (np.arange(len(street_of_sample)) - first + 0.5)
        / samples_per_street[street_of_sample]
        * lengths[street_of_sample]
    )
    sampled_lines = lines[street_of_sample]
    samples = shapely.line_interpolate_point(sampled_lines, position)
    before = shapely.line_interpolate_point(sampled_lines, np.maximum(position - 2, 0))
    after = shapely.line_interpolate_point(sampled_lines, position + 2)
    sample_bearing = _bearing(
        shapely.get_coordinates(after) - shapely.get_coordinates(before)
    )

    sample, piece = shapely.STRtree(pieces).query(
        samples, predicate="dwithin", distance=MAX_DISTANCE_M
    )
    turn = np.abs(sample_bearing[sample] - piece_bearing[piece])
    parallel = np.minimum(turn, 180 - turn) <= MAX_ANGLE_DEG
    sample, piece = sample[parallel], piece[parallel]

    street_names = [_names(data.get("name")) for _, _, data in streets]
    state_names = [_names(name) for name in state["name"]]
    same_name = np.fromiter(
        (
            bool(street_names[s] & state_names[r])
            for s, r in zip(street_of_sample[sample], row_of_piece[piece])
        ),
        dtype=bool,
        count=len(sample),
    )
    cost = shapely.distance(samples[sample], pieces[piece])
    cost = cost + np.where(same_name, 0.0, DIFFERENT_NAME_PENALTY_M)
    order = np.lexsort((cost, sample))
    _, best = np.unique(sample[order], return_index=True)
    best = order[best]

    matches = state[VALUES].iloc[row_of_piece[piece[best]]].reset_index(drop=True)
    by_street = matches.groupby(street_of_sample[sample[best]])
    result = by_street.median().reindex(empty.index)
    share = by_street.size().reindex(empty.index, fill_value=0) / samples_per_street
    matchable = [road_kind(tags) not in NEVER_MATCHED for _, _, tags in streets]
    result[(share < MIN_MATCHED_SHARE) | ~np.array(matchable)] = np.nan
    result["matched_share"] = share
    return result


def _ragged(lines: list[np.ndarray]) -> tuple[np.ndarray, tuple[np.ndarray]]:
    offsets = np.concatenate([[0], np.cumsum([len(line) for line in lines])])
    return np.concatenate(lines), (offsets,)
