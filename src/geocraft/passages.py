"""Mapped crossings and indoor plans, with inferred vertical clearances."""

from collections import Counter, defaultdict
from heapq import heapify, heappop, heappush
import math

import numpy as np
from shapely import STRtree

from .minecraft import (
    AIR,
    COBBLE,
    GRAVEL,
    MIN_Y,
    RAIL_EW,
    RAIL_NS,
    SPRUCE_PLANKS,
    STONE_BRICKS,
    WATER,
)


def distinct_routes(routes, resolution):
    """Prefer matching measured TLM alignments over coincident OSM segments."""
    native = [(f, r) for f, r in routes if f["properties"].get("_semantic_source") != "osm_waterways"]
    index = STRtree([f["geometry"] for f, _ in native])
    for feature, rule in routes:
        line = feature["geometry"]
        if feature["properties"].get("_semantic_source") == "osm_waterways" and native and line.length:
            corridor = line.buffer(max(2, 2 * resolution))
            matching = [
                native[i][0]["geometry"]
                for i in index.query(corridor)
                if native[i][1].class_name == rule.class_name
            ]
            if matching:
                from shapely import union_all

                remaining = line.difference(union_all(matching).buffer(max(2, 2 * resolution)))
                if remaining.is_empty or remaining.length < min(resolution, 0.05 * line.length):
                    continue
                feature = dict(feature, geometry=remaining)
        yield feature, rule


def draw_tunnels(
    routes, extras, heights, surfaces, depths, bounds, resolution, zref, base, scale, cancelled
):
    from shapely.geometry import box

    extent = box(*bounds)
    records = []
    joints = Counter()

    def key(point, kind):
        return (round(point[0]), round(point[1]), kind)

    for feature, rule in distinct_routes(routes, resolution):
        geom = feature["geometry"]
        for segment in getattr(geom, "geoms", (geom,)):
            if segment.geom_type != "LineString":
                continue
            clipped = segment.intersection(extent)
            for line in getattr(clipped, "geoms", (clipped,)):
                if line.geom_type != "LineString" or line.length < resolution:
                    continue
                ends = [key(line.coords[i], rule.class_name) for i in (0, -1)]
                joints.update(ends)
                records.append(
                    (line, rule, ends, feature["properties"].get("tunnel") == "building_passage")
                )
    counts = Counter()
    # Joined OSM ways describe one passage. Resolve their shared cross sections
    # together so a second way cannot insert a floor into the first way's headroom.
    parent = {}

    def root(point):
        parent.setdefault(point, point)
        while point != parent[point]:
            parent[point] = parent[parent[point]]
            point = parent[point]
        return point

    for _, _, (a, b), _ in records:
        parent[root(b)] = root(a)
    groups = defaultdict(list)
    for record in records:
        groups[root(record[2][0])].append(record)

    ny, nx = heights.shape
    for records_in_group in groups.values():
        cells = {}
        tracks = {}
        for line, rule, ends, passage in records_in_group:
            if cancelled and cancelled():
                raise InterruptedError("Tunnelbau abgebrochen.")
            count = max(2, math.ceil(line.length / resolution * 1.4) + 1)
            coords = np.array(
                [line.interpolate(v, normalized=True).coords[0] for v in np.linspace(0, 1, count)]
            )
            cols = np.clip(np.floor((coords[:, 0] - bounds[0]) / resolution).astype(int), 0, nx - 1)
            rows = np.clip(np.floor((bounds[3] - coords[:, 1]) / resolution).astype(int), 0, ny - 1)
            h = heights[rows, cols].astype(int)
            culvert = rule.class_name == "culvert"
            clearance = 2 if culvert else max(3, min(7, round(4 * scale / resolution)))
            radius = max(1, min(8, round(rule.buffer_m / resolution)))
            depth = depths[rows, cols] if depths is not None else (surfaces[rows, cols] == WATER) * 3
            # Intersecting tagged segments share a buried joint. Portals are only
            # inferred at real route ends, never at an artificial map boundary.
            portal = np.zeros(count, float)
            for end, idx in enumerate((0, -1)):
                if (
                    joints[ends[end]] == 1
                    and extent.boundary.distance(line.interpolate(0 if idx == 0 else line.length))
                    > resolution
                ):
                    distance = np.arange(count) if idx == 0 else np.arange(count)[::-1]
                    portal = np.maximum(portal, np.maximum(0, clearance + 2 - distance / 2))
            cover = np.ceil(clearance + 2 - portal).astype(int)
            if passage:
                cover[:] = 0
            profile = h - cover
            if coords.shape[1] >= 3 and np.isfinite(coords[:, 2]).all():
                measured = np.floor(base + (coords[:, 2] - zref) * scale / resolution).astype(int)
                profile = np.minimum(profile, measured)
            wet = surfaces[rows, cols] == WATER
            profile[wet] = np.minimum(profile[wet], h[wet] - depth[wet] - clearance - 2)
            # Limit vertical steps between adjacent samples even at a steep bank.
            for i in range(1, count):
                profile[i] = min(profile[i], profile[i - 1] + 1)
            for i in range(count - 2, -1, -1):
                profile[i] = min(profile[i], profile[i + 1] + 1)
            for r, c, y in zip(rows, cols, profile):
                for dz in range(-radius, radius + 1):
                    for dx in range(-radius, radius + 1):
                        if dx * dx + dz * dz > (radius + 0.45) ** 2:
                            continue
                        rr, cc = int(r + dz), int(c + dx)
                        if 0 <= rr < ny and 0 <= cc < nx:
                            floor_y = int(y)
                            if surfaces[rr, cc] == WATER:
                                bed = int(heights[rr, cc]) - (
                                    int(depths[rr, cc]) if depths is not None else 3
                                )
                                floor_y = min(floor_y, bed - clearance - 2)
                            cells[rr, cc] = min(cells.get((rr, cc), floor_y), floor_y)
            if rule.class_name == "rail_tunnel":
                for i, (row, col) in enumerate(zip(rows, cols)):
                    before, after = max(0, i - 1), min(count - 1, i + 1)
                    east_west = abs(cols[after] - cols[before]) > abs(rows[after] - rows[before])
                    tracks[int(row), int(col)] = RAIL_EW if east_west else RAIL_NS
            counts[rule.class_name] += 1
        if not cells:
            continue
        # Relax adjacent floors to a maximum one-block step, including at
        # different-width junctions and at the bank of an overlying river.
        pending = [(y, row, col) for (row, col), y in cells.items()]
        heapify(pending)
        while pending:
            y, row, col = heappop(pending)
            if y != cells[row, col]:
                continue
            for neighbor in ((row - 1, col), (row + 1, col), (row, col - 1), (row, col + 1)):
                if cells.get(neighbor, y) > y + 1:
                    cells[neighbor] = y + 1
                    heappush(pending, (y + 1, *neighbor))
        # A floor at MIN_Y also needs space for its foundation. All other
        # out-of-world writes are recorded by extras.set for the relief retry.
        lowest_support = min(cells.values()) - 1
        if lowest_support < MIN_Y:
            extras.record_vertical_overflow(lowest_support)
        for (r, c), y in cells.items():
            x, z = extras.x0 + c, extras.z0 + r
            extras.set(
                x, y, z, STONE_BRICKS if culvert else GRAVEL if rule.class_name == "rail_tunnel" else COBBLE
            )
            for dy in range(1, clearance + 1):
                extras.set(x, y + dy, z, WATER if culvert and dy == 1 else AIR)
            if y + clearance + 1 < heights[r, c]:
                extras.set(x, y + clearance + 1, z, STONE_BRICKS)
        for (row, col), track in tracks.items():
            floor = cells.get((row, col))
            if floor is not None:
                extras.set(extras.x0 + col, floor + 1, extras.z0 + row, track)
    return counts


class IndoorPlans:
    def __init__(self, features):
        self.features = [f for f in features if f["properties"].get("_osm_kind", "").startswith("indoor_")]
        self.index = STRtree([f["geometry"] for f in self.features])

    def for_building(self, footprint):
        return [
            self.features[i]
            for i in self.index.query(footprint, predicate="intersects")
            if footprint.covers(self.features[i]["geometry"].representative_point())
        ]


def apply_plan(layout, window, ground, roof, extras, bounds, resolution, storey):
    """Apply surveyed XY features only inside this building's footprint and shell."""
    from .processing import _mask

    rs, cs, mask = window
    from scipy.ndimage import binary_erosion

    interior = binary_erosion(mask)
    counts = Counter()
    order = {"indoor_room": 0, "indoor_wall": 1, "indoor_corridor": 2, "indoor_door": 3}
    for feature in sorted(layout, key=lambda f: order[f["properties"]["_osm_kind"]]):
        props, geom = feature["properties"], feature["geometry"]
        kind = props["_osm_kind"]
        for level in str(props.get("level", "0")).split(";"):
            try:
                number = float(level)
            except ValueError:
                continue
            if not math.isfinite(number) or abs(number) > 100:
                continue
            y = ground + round(number * storey)
            if y < MIN_Y + 2 or y + 3 >= roof:
                continue
            area = geom.buffer(0.8 * resolution) if geom.geom_type in ("Point", "LineString") else geom
            win = _mask(area, bounds, resolution, (extras.height, extras.width))
            if not win:
                continue
            rr, cc, inside = win
            edge = None
            if kind == "indoor_room":
                edge = inside & ~binary_erosion(inside)
            wrote = False
            for dr, dc in zip(*np.nonzero(inside)):
                row, col = rr.start + int(dr), cc.start + int(dc)
                if not (
                    rs.start <= row < rs.stop
                    and cs.start <= col < cs.stop
                    and mask[row - rs.start, col - cs.start]
                ):
                    continue
                if kind != "indoor_door" and not interior[row - rs.start, col - cs.start]:
                    continue
                x, z = extras.x0 + col, extras.z0 + row
                extras.set(x, y, z, SPRUCE_PLANKS)
                wall = kind == "indoor_wall" or (edge is not None and edge[dr, dc])
                for dy in range(1, min(storey, roof - y)):
                    extras.set(x, y + dy, z, STONE_BRICKS if wall else AIR)
                wrote = True
            if wrote:
                counts[kind] += 1
    return counts
