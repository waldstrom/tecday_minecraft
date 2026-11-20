"""Vanilla-block facade grammar inferred from Swiss building dimensions.

These are plausible, intentionally synthetic architectural details, not
measured window positions or a claim about a building's actual function.
"""
from __future__ import annotations

from dataclasses import dataclass
import math

from .models import ProceduralOptions
from .minecraft import (
    AIR, AMETHYST, BOOKSHELF, BRICKS, COBBLE, GLASS, GLOWSTONE,
    MIN_Y, PALETTE, SEA_LANTERN, SPRUCE_LOG, SPRUCE_PLANKS, STONE_BRICKS,
)

WHITE = next(i for i, (n, _, _) in enumerate(PALETTE) if n == "white_concrete")
LIGHT_GRAY = next(i for i, (n, _, _) in enumerate(PALETTE) if n == "light_gray_concrete")
ANDESITE = next(i for i, (n, _, _) in enumerate(PALETTE) if n == "polished_andesite")


@dataclass(frozen=True)
class BuildingGrammar:
    archetype: str
    cladding: int
    trim: int
    span: int
    floor_height: int


def infer_building(area_m2: float, height_m: float, label: str = "") -> BuildingGrammar:
    """Distinguish sheds/chalets, homes, institutions, industrial and towers."""
    label = label.casefold()
    if any(word in label for word in ("sakral", "kirche", "kapelle", "church", "chapel")):
        return BuildingGrammar("chapel", STONE_BRICKS, ANDESITE, 4, 6)
    if height_m >= 24 or (area_m2 >= 500 and height_m >= 18):
        return BuildingGrammar("tower", LIGHT_GRAY, ANDESITE, 3, 4)
    if area_m2 >= 500 or (area_m2 >= 200 and height_m <= 7):
        return BuildingGrammar("workshop", BRICKS, COBBLE, 5, 5)
    if area_m2 < 35 or height_m < 5:
        return BuildingGrammar("chalet", SPRUCE_PLANKS, SPRUCE_LOG, 3, 4)
    return BuildingGrammar("house", WHITE, SPRUCE_LOG, 4, 4)


MATERIAL = {name: i for i, (name, _, _) in enumerate(PALETTE)}
# Floors, fitted furniture and luminous inlays for four different room uses.
ROOMS = (
    (MATERIAL["cherry_planks"], BOOKSHELF, GLOWSTONE),
    (MATERIAL["polished_deepslate"], AMETHYST, SEA_LANTERN),
    (MATERIAL["mangrove_planks"], MATERIAL["calcite"], SEA_LANTERN),
    (MATERIAL["smooth_basalt"], MATERIAL["copper_ore"], GLOWSTONE),
)


def stair_flight(interior, height):
    """Find a straight run with a clear return aisle along either footprint axis."""
    import numpy as np

    for dr, dc in ((1, 0), (0, 1)):
        view = interior if dr else interior.T
        if view.shape[0] < height or view.shape[1] < 2:
            continue
        strip = np.lib.stride_tricks.sliding_window_view(view, (height, 2))
        starts = np.flatnonzero(strip.all(axis=(-2, -1)))
        if starts.size:
            r, c = np.unravel_index(starts[0], strip.shape[:2])
            if dc:
                r, c = c, r
            return [(int(r) + i * dr, int(c) + i * dc, dc, dr) for i in range(height)]
    return []


def build_stairs(extras, window, interior, ceilings, floors, height, roof, custom_layout):
    """A continuous spiral with a landing at each storey, or a narrow straight flight."""
    import numpy as np

    if len(floors) < 2:
        return 0
    rs, cs, _ = window
    usable = interior if ceilings is None else interior & (ceilings >= floors[-1] + 3)
    if custom_layout and min(usable.shape) >= 5:
        squares = np.lib.stride_tricks.sliding_window_view(usable, (5, 5))
        starts = np.flatnonzero(squares.all(axis=(-2, -1)))
        if starts.size:
            r, c = np.unravel_index(starts[0], squares.shape[:2])
            x, z = extras.x0 + cs.start + int(c) + 2, extras.z0 + rs.start + int(r) + 2
            ring = ((-1,-1), (0,-1), (1,-1), (1,0), (1,1), (0,1), (-1,1), (-1,0))
            for step, y in enumerate(range(floors[0], floors[-1] + 1)):
                dx, dz = ring[step % len(ring)]
                extras.set(x + dx, y, z + dz, STONE_BRICKS)
                ceiling = roof if ceilings is None else ceilings[r + 2 + dz, c + 2 + dx]
                for yy in range(y + 1, min(y + 4, ceiling)):
                    extras.set(x + dx, yy, z + dz, AIR)
                if step % height == 0:
                    # At corners choose one cardinal neighbour outside the helix.
                    ax, az = (dx, 0) if dx else (0, dz)
                    extras.set(x + dx + ax, y, z + dz + az, STONE_BRICKS)
                    for dy in (1, 2):
                        extras.set(x + dx + ax, y + dy, z + dz + az, AIR)
            return floors[-1] - floors[0]
    # A 2 × 2 core can serve a narrow footprint where a whole flight cannot fit.
    if min(usable.shape) >= 2 and not stair_flight(usable, height):
        small = np.lib.stride_tricks.sliding_window_view(usable, (2, 2))
        starts = np.flatnonzero(small.all(axis=(-2, -1)))
        if starts.size:
            r, c = np.unravel_index(starts[0], small.shape[:2])
            ring = ((0, 0), (1, 0), (1, 1), (0, 1))
            for step, y in enumerate(range(floors[0], floors[-1] + 1)):
                dx, dz = ring[step % 4]
                x, z = extras.x0 + cs.start + int(c) + dx, extras.z0 + rs.start + int(r) + dz
                extras.set(x, y, z, STONE_BRICKS)
                ceiling = roof if ceilings is None else ceilings[r + dz, c + dx]
                for yy in range(y + 1, min(y + 4, ceiling)):
                    extras.set(x, yy, z, AIR)
            return floors[-1] - floors[0]
    stairs = 0
    for index, (level, upper) in enumerate(zip(floors, floors[1:])):
        usable = interior if ceilings is None else interior & (ceilings >= upper + 3)
        flight = stair_flight(usable, height)
        reverse = custom_layout and index % 2
        if reverse:
            flight.reverse()
        for step, (r, c, ar, ac) in enumerate(flight, start=1):
            x, z = extras.x0 + cs.start + c, extras.z0 + rs.start + r
            if reverse:
                x, z, ar, ac = x + ac, z + ar, -ar, -ac
            y = level + step
            extras.set(x, y, z, STONE_BRICKS)
            # The third block over the departing foot is needed during a jump.
            for yy in range(y + 1, min(y + 4, upper + 3)):
                extras.set(x, yy, z, AIR)
            if step == height:
                extras.set(x + ac, upper, z + ar, STONE_BRICKS)
                for dy in (1, 2):
                    extras.set(x + ac, upper + dy, z + ar, AIR)
            stairs += 1
    return stairs


def decorate_footprint(extras, window, ground_y, roof_y, grammar: BuildingGrammar,
                       *, interiors=True, seed=7139, terrain_depth=0,
                       mapped_layout=(), bounds=None, resolution=1, options=None, link_grids=None, ceilings=None):
    """Add bays, doors, cornices and optionally furnish walkable interiors.

    window is the tight (rows, cols, mask) window of an exterior polygon.
    Interior floors are omitted for oversized footprints to protect memory.
    """
    import numpy as np

    if window is None:
        return {"windows": 0, "rooms": 0, "doors": 0}
    rs, cs, mask = window
    area = int(mask.sum())
    interior_roof = int(ceilings.max()) if ceilings is not None else roof_y
    if area < 7 or interior_roof - ground_y < 4:
        return {"windows": 0, "rooms": 0, "doors": 0}
    options = options or ProceduralOptions()
    floor_height = options.floor_height or grammar.floor_height
    floors = list(range(int(ground_y), int(interior_roof) - 2, floor_height))
    if options.max_storeys:
        floors = floors[:options.max_storeys]
    # Bound per-building cost. Explicit floors also work in tall and broad buildings.
    affordable = (area * len(floors) <= 300000 if options.custom_storeys else
                  area <= 1800 and roof_y - ground_y <= 50)
    create_rooms = interiors and options.building_detail > 0 and affordable
    interior = mask.copy()
    interior[1:, :] &= mask[:-1, :]
    interior[:-1, :] &= mask[1:, :]
    interior[:, 1:] &= mask[:, :-1]
    interior[:, :-1] &= mask[:, 1:]
    interior[0, :] = interior[-1, :] = False
    interior[:, 0] = interior[:, -1] = False
    perimeter = mask & ~interior
    indices = list(zip(*np.nonzero(perimeter)))
    if not indices:
        return {"windows": 0, "rooms": 0, "doors": 0}
    # The door faces a stable cardinal direction, near the middle of the wall.
    south = max(r for r, c in indices)
    south_cells = [(r, c) for r, c in indices if r == south]
    doorway = min(south_cells, key=lambda p: abs(p[1] - mask.shape[1] // 2))
    windows = rooms = stairs = cellars = 0
    for r, c in indices:
        ix, iz = cs.start + int(c), rs.start + int(r)
        x, z = extras.x0 + ix, extras.z0 + iz
        if (r, c) == doorway:
            for y in (ground_y + 1, ground_y + 2):
                extras.set(x, y, z, AIR)
                # A surveyed south wall on a cell boundary voxelizes one cell
                # outside the rasterized footprint. Open that wall as well.
                wall = extras.chunks.get((x // 16, (z + 1) // 16))
                key = ((y - MIN_Y) << 8) | (((z + 1) & 15) << 4) | (x & 15)
                if wall and wall.get(key) in (grammar.cladding, grammar.trim, GLASS):
                    extras.set(x, y, z + 1, AIR)
            extras.set(x, ground_y, z, SPRUCE_PLANKS)
            extras.set(x, ground_y + 3, z, grammar.trim)
            continue
        # Cornice and vertical bands keep large claddings visually articulated.
        if (ix + iz + seed) % max(3, grammar.span * 2) == 0:
            for y in range(ground_y + 1, roof_y - 1):
                extras.set(x, y, z, grammar.trim)
        else:
            for level in floors:
                if level + 2 >= roof_y - 1:
                    continue
                if (ix * 3 + iz + seed) % grammar.span not in (0, 1):
                    continue
                for dy in range(2, 4 if grammar.archetype != "chalet" else 3):
                    if level + dy < roof_y - 1:
                        extras.set(x, level + dy, z, GLASS)
                        windows += 1
                if level + 4 < roof_y:
                    extras.set(x, level + 4, z, grammar.trim)
    built_storeys = 0
    if create_rooms:
        inside_r, inside_c = np.nonzero(interior)
        for storey, level in enumerate(floors):
            rich = options.building_detail >= 2
            module = 13 - options.building_detail * 2
            usable = interior if ceilings is None else interior & (ceilings >= level + 3)
            rows, cols = (inside_r, inside_c) if ceilings is None else np.nonzero(usable)
            if not len(rows):
                break
            built_storeys += 1
            for r, c in zip(rows, cols):
                x, z = extras.x0 + cs.start + int(c), extras.z0 + rs.start + int(r)
                ceiling = roof_y if ceilings is None else int(ceilings[r, c])
                if rich:
                    theme = (seed + cs.start + rs.start + storey + r // module + c // module) % len(ROOMS)
                    floor, fixture, lamp = ROOMS[theme]
                    extras.set(x, level, z, floor)
                    # Keep a continuous aisle on both axes around every bay.
                    fr, fc = r % module, c % module
                    if fr == 2 and fc in (2, 3) and c != doorway[1]:
                        extras.set(x, level + 1, z, fixture)
                        extras.set(x, min(ceiling - 1, level + floor_height - 1), z, lamp)
                    elif options.building_detail >= 3 and fr == 3 and fc == 2:
                        if theme == 0:  # reading nook
                            extras.set(x, level + 1, z, SPRUCE_PLANKS)
                        elif theme == 1:  # illuminated mineral case
                            extras.set(x, level, z, SEA_LANTERN)
                            extras.set(x, level + 1, z, GLASS)
                        elif theme == 2:  # indoor winter garden
                            extras.set(x, level, z, MATERIAL["moss_block"])
                            extras.set(x, level + 1, z, MATERIAL["flowering_azalea"])
                        else:  # specimen bench
                            extras.set(x, level + 1, z, MATERIAL["lapis_ore"])
                else:
                    extras.set(x, level, z, SPRUCE_PLANKS)
            if level + 3 >= interior_roof:
                continue
            # A longitudinal partition, with two-block openings.
            mid_c = mask.shape[1] // 2
            if mask.shape[1] >= 7:
                for r in range(2, mask.shape[0] - 2):
                    if not usable[r, mid_c] or r % 7 in (0, 1) or (rich and r % module <= 1):
                        continue
                    x, z = extras.x0 + cs.start + mid_c, extras.z0 + rs.start + r
                    wall_top = int(ceilings[r, mid_c]) if ceilings is not None else roof_y
                    for y in range(level + 1, min(level + 4, wall_top - 1, level + floor_height)):
                        extras.set(x, y, z, grammar.trim)
                rooms += 2
            else:
                rooms += 1
            # Generic classroom furniture: reading shelf, bench, ceiling light.
            if len(rows) > 10 and not rich:
                index = len(rows) // 3
                r, c = int(rows[index]), int(cols[index])
                x, z = extras.x0 + cs.start + c, extras.z0 + rs.start + r
                extras.set(x, level + 1, z, BOOKSHELF)
                if c + 1 < usable.shape[1] and usable[r, c + 1]:
                    extras.set(x + 1, level + 1, z, SPRUCE_PLANKS)
                lamp_y = min(int(ceilings[r, c]) if ceilings is not None else roof_y, level + floor_height) - 1
                extras.set(x, lamp_y, z, GLOWSTONE)
    mapped_counts = {}
    if interiors and options.building_detail > 0 and mapped_layout:
        from .passages import apply_plan
        plan_roof = min(roof_y, floors[-1] + floor_height) if options.max_storeys and floors else roof_y
        mapped_counts = apply_plan(mapped_layout, window, ground_y, plan_roof, extras,
                                   bounds, resolution, floor_height)
    if create_rooms:
        # Actual full-block stairs make the upper floors reachable in Survival
        # without relying on unsupported block entities or command blocks.
        stairs = build_stairs(extras, window, interior, ceilings, floors[:built_storeys], floor_height,
                              roof_y, options.custom_storeys)
        # A discoverable cellar/grotto, carved below smaller buildings, with a
        # six-block descending walk and an illuminated playable chamber.
        if (terrain_depth >= 12 and ground_y - 7 >= MIN_Y and
                36 <= area <= 900 and mask.shape[0] >= 9):
            door_r, door_c = doorway
            corridor = [(door_r - step, door_c) for step in range(1, 7)]
            if all(0 <= r < interior.shape[0] and interior[r, c] for r, c in corridor):
                for r, c in zip(inside_r, inside_c):
                    x = extras.x0 + cs.start + int(c)
                    z = extras.z0 + rs.start + int(r)
                    extras.set(x, ground_y - 6, z, STONE_BRICKS)
                    for y in range(ground_y - 5, ground_y):
                        extras.set(x, y, z, AIR)
                for step, (r, c) in enumerate(corridor):
                    x, z = extras.x0 + cs.start + c, extras.z0 + rs.start + r
                    foot_y = ground_y - step
                    extras.set(x, foot_y - 1, z, STONE_BRICKS)
                    for clear_y in (foot_y, foot_y + 1, foot_y + 2):
                        extras.set(x, clear_y, z, AIR)
                r, c = int(inside_r[len(inside_r) // 2]), int(inside_c[len(inside_c) // 2])
                x, z = extras.x0 + cs.start + c, extras.z0 + rs.start + r
                extras.set(x, ground_y - 6, z, AMETHYST)
                extras.set(x, ground_y - 1, z, SEA_LANTERN)
                cellars = 1
    cave_links = 0
    if create_rooms and link_grids is not None and options.building_cave_links:
        from scipy.ndimage import binary_erosion
        from .galleries import connect_stair
        # The complete shaft fits inside the measured footprint. Prefer a corner
        # away from the front door and the short straight cellar staircase.
        candidates = np.argwhere(binary_erosion(interior, structure=np.ones((5, 5), bool)))
        for r, c in candidates[:1]:
            x, z = extras.x0 + cs.start + int(c), extras.z0 + rs.start + int(r)
            cave_links = int(connect_stair(extras, x, z, ground_y - (6 if cellars else 0),
                                           *link_grids, seed, options.cave_density))
    return {"windows": windows, "rooms": rooms, "doors": 1,
            "storeys": built_storeys,
            "building_cave_links": cave_links,
            "stairs": stairs, "cellars": cellars, **mapped_counts}


def decorate_vertical_wall(extras, polygon, bounds, resolution, zref, base_y,
                           vertical_scale, grammar: BuildingGrammar, seed=7139):
    """Windows on measured 3-D wall faces, without flattening a 3-D roof.

    Each candidate is checked against the face polygon in its best orthogonal
    projection. This prevents windows from leaking outside triangular gables.
    """
    from shapely.geometry import Point, Polygon
    import numpy as np

    points = np.asarray(polygon.exterior.coords, dtype=float)
    if points.shape[1] < 3 or len(points) < 3:
        return 0
    span_x, span_n, span_h = np.ptp(points[:, 0]), np.ptp(points[:, 1]), np.ptp(points[:, 2])
    if span_h / resolution * vertical_scale < 4 or max(span_x, span_n) / resolution < 4:
        return 0
    axis = 0 if span_x >= span_n else 1
    face = Polygon([(p[axis], p[2]) for p in points])
    if not face.is_valid or face.area < resolution ** 2:
        return 0
    bottom = math.ceil(base_y + (points[:, 2].min() - zref) / resolution * vertical_scale)
    top = math.floor(base_y + (points[:, 2].max() - zref) / resolution * vertical_scale)
    minimum = float(points[:, axis].min())
    maximum = float(points[:, axis].max())
    panes = 0
    pmin = points[int(np.argmin(points[:, axis]))]
    pmax = points[int(np.argmax(points[:, axis]))]
    for position in np.arange(minimum + resolution * 1.5, maximum - resolution, resolution * grammar.span):
        share = (position - minimum) / max(1e-9, maximum - minimum)
        north_or_east = pmin[1 - axis] + share * (pmax[1 - axis] - pmin[1 - axis])
        east = position if axis == 0 else north_or_east
        north = position if axis == 1 else north_or_east
        ix = int((east - bounds[0]) / resolution)
        iz = int((bounds[3] - north) / resolution)
        for y in range(bottom + 2, top - 1, grammar.floor_height):
            for dy in (0, 1):
                source_height = zref + (y + dy - base_y + .5) * resolution / vertical_scale
                if not face.covers(Point(position, source_height)):
                    continue
                extras.set(extras.x0 + ix, y + dy, extras.z0 + iz, GLASS)
                panes += 1
            if y + 2 < top:
                extras.set(extras.x0 + ix, y + 2, extras.z0 + iz, grammar.trim)
    return panes
