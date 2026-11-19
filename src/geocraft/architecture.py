"""Vanilla-block facade grammar inferred from Swiss building dimensions.

These are plausible, intentionally synthetic architectural details, not
measured window positions or a claim about a building's actual function.
"""
from __future__ import annotations

from dataclasses import dataclass
import math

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


def decorate_footprint(extras, window, ground_y, roof_y, grammar: BuildingGrammar,
                       *, interiors=True, seed=7139, terrain_depth=0,
                       mapped_layout=(), bounds=None, resolution=1):
    """Add bays, doors, cornices and optionally furnish walkable interiors.

    window is the tight (rows, cols, mask) window of an exterior polygon.
    Interior floors are omitted for oversized footprints to protect memory.
    """
    import numpy as np

    if window is None:
        return {"windows": 0, "rooms": 0, "doors": 0}
    rs, cs, mask = window
    area = int(mask.sum())
    if area < 7 or roof_y - ground_y < 4:
        return {"windows": 0, "rooms": 0, "doors": 0}
    # Do not turn very large industrial footprints into millions of detail cells.
    create_rooms = interiors and area <= 1800 and roof_y - ground_y <= 50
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
    floors = list(range(int(ground_y), int(roof_y) - 2, grammar.floor_height))
    windows = rooms = stairs = cellars = 0
    for r, c in indices:
        ix, iz = cs.start + int(c), rs.start + int(r)
        x, z = extras.x0 + ix, extras.z0 + iz
        if (r, c) == doorway:
            for y in (ground_y + 1, ground_y + 2):
                extras.set(x, y, z, AIR)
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
    if create_rooms:
        inside_r, inside_c = np.nonzero(interior)
        for level in floors:
            for r, c in zip(inside_r, inside_c):
                x, z = extras.x0 + cs.start + int(c), extras.z0 + rs.start + int(r)
                extras.set(x, level, z, SPRUCE_PLANKS)
            if level + 3 >= roof_y:
                continue
            # A longitudinal partition, with two-block openings.
            mid_c = mask.shape[1] // 2
            if mask.shape[1] >= 7:
                for r in range(2, mask.shape[0] - 2):
                    if not interior[r, mid_c] or r % 7 in (0, 1):
                        continue
                    x, z = extras.x0 + cs.start + mid_c, extras.z0 + rs.start + r
                    for y in range(level + 1, min(level + 4, roof_y - 1)):
                        extras.set(x, y, z, grammar.trim)
                rooms += 2
            else:
                rooms += 1
            # Generic classroom furniture: reading shelf, bench, ceiling light.
            if len(inside_r) > 10:
                index = len(inside_r) // 3
                r, c = int(inside_r[index]), int(inside_c[index])
                x, z = extras.x0 + cs.start + c, extras.z0 + rs.start + r
                extras.set(x, level + 1, z, BOOKSHELF)
                extras.set(x + 1, level + 1, z, SPRUCE_PLANKS)
                extras.set(x, min(roof_y - 1, level + grammar.floor_height - 1), z, GLOWSTONE)
    mapped_counts = {}
    if interiors and mapped_layout:
        from .passages import apply_plan
        mapped_counts = apply_plan(mapped_layout, window, ground_y, roof_y, extras,
                                   bounds, resolution, grammar.floor_height)
    if create_rooms:
        # Actual full-block stairs make the upper floors reachable in Survival
        # without relying on unsupported block entities or command blocks.
        for r in range(1, max(1, mask.shape[0] - grammar.floor_height)):
            for c in range(1, mask.shape[1] - 1):
                if not all(interior[r + step, c] for step in range(grammar.floor_height)):
                    continue
                for level in floors[:-1]:
                    for step in range(grammar.floor_height):
                        x = extras.x0 + cs.start + c
                        z = extras.z0 + rs.start + r + step
                        y = level + step + 1
                        extras.set(x, y, z, STONE_BRICKS)
                        # Remove the upper floor where the stair head crosses it.
                        for clear_y in (y + 1, y + 2):
                            extras.set(x, clear_y, z, AIR)
                        stairs += 1
                break
            if stairs:
                break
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
    return {"windows": windows, "rooms": rooms, "doors": 1,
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
