"""Chunk-local, reproducible adventure details for both Minecraft editions.

Only 2-D rasters and sparse man-made structures persist in memory. Underground
volume, aquatic habitats and small plants are generated once per 16 × 16
chunk and streamed to the selected edition writers.
"""
from __future__ import annotations

from dataclasses import dataclass

from .minecraft import (
    AIR, AMETHYST, AZALEA, BEDROCK, BROWN_MUSHROOM, COAL_ORE,
    COPPER_ORE, DEEPSLATE_DIAMOND_ORE, DEEPSLATE_IRON_ORE,
    DIAMOND_ORE, DIRT, FERN, FLOWERING_AZALEA, GLOWSTONE, GOLD_ORE,
    GRASS, GRAVEL, IRON_ORE, KELP, KELP_PLANT, LAPIS_ORE, MIN_Y, PALETTE,
    RED_MUSHROOM, REDSTONE_ORE, SEAGRASS, SEA_LANTERN, SHORT_GRASS,
    STONE, STONE_BRICKS, VoxelExtras, WATER,
)

DEEPSLATE = next(i for i, (name, _, _) in enumerate(PALETTE) if name == "deepslate")
TUFF = next(i for i, (name, _, _) in enumerate(PALETTE) if name == "tuff")
CALCITE = next(i for i, (name, _, _) in enumerate(PALETTE) if name == "calcite")
CLAY = next(i for i, (name, _, _) in enumerate(PALETTE) if name == "clay")
SAND = next(i for i, (name, _, _) in enumerate(PALETTE) if name == "sand")
MOSS_BLOCK = next(i for i, (name, _, _) in enumerate(PALETTE) if name == "moss_block")


PLANT_SOILS = tuple(i for i, (name, _, _) in enumerate(PALETTE)
                    if name in {"grass_block", "dirt", "moss_block", "coarse_dirt", "podzol"})


def hash2(x: int, z: int, seed: int = 7139) -> int:
    """Cheap coordinate hash; independent of invocation and chunk order."""
    value = ((int(x) * 0x9E3779B1) ^ (int(z) * 0x85EBCA77) ^
             (int(seed) * 0xC2B2AE3D)) & 0xFFFFFFFF
    value ^= value >> 16
    value = (value * 0x7FEB352D) & 0xFFFFFFFF
    value ^= value >> 15
    return (value * 0x846CA68B ^ (value >> 12)) & 0xFFFFFFFF


@dataclass
class DetailSettings:
    mode: str = "adventure"  # classic / lush / adventure
    water_depths: object = None
    forest_mask: object = None
    exclusion_mask: object = None
    seed: int = 7139
    floors: object = None
    cave_density: float = 1.
    water_density: float = 1.
    understory_density: float = 1.
    full_depth: bool = False

    def __post_init__(self):
        if self.mode not in ("classic", "lush", "adventure"):
            raise ValueError("Unbekannter Detailmodus.")


def water_depth_grid(surfaces, *, max_depth=32, bathymetry_depths=None):
    """Shoreline-aware proxy depths; genuine bathymetry overrides the proxy.

    The input terrain is generally a DTM, not a measured lake bottom. A raster
    distance transform makes progressively deeper beds without pretending that
    the result is surveyed bathymetry.
    """
    import numpy as np
    from scipy.ndimage import distance_transform_edt

    water = np.asarray(surfaces) == WATER
    result = np.zeros(water.shape, dtype=np.uint8)
    if not water.any():
        return result
    # Padding makes all-water windows gain a shoreline at the AOI boundary.
    shore_distance = distance_transform_edt(np.pad(water, 1, constant_values=False))[1:-1, 1:-1]
    result[water] = np.clip(2 + np.ceil(3 * np.sqrt(shore_distance[water])), 3,
                            max(3, int(max_depth))).astype(np.uint8)
    if bathymetry_depths is not None:
        measured = np.asarray(bathymetry_depths, dtype=float)
        valid = water & np.isfinite(measured) & (measured >= 1)
        result[valid] = np.clip(np.rint(measured[valid]), 1, max_depth).astype(np.uint8)
    return result


def relief_materials(elevation, resolution):
    """Procedural material fallback informed by measured slope and absolute elevation."""
    import numpy as np

    dz, dx = (np.gradient(elevation, resolution, axis=axis) if elevation.shape[axis] > 1 else 0.
              for axis in (0, 1))
    slope = np.hypot(dx, dz)
    surface = np.full(elevation.shape, GRASS, dtype=np.uint8)
    # Scree and exposed faces. High, shaded slopes retain snow on gentler shelves.
    surface[slope > .75] = GRAVEL
    surface[slope > 1.15] = STONE
    snow = next(i for i, (name, _, _) in enumerate(PALETTE) if name == "snow_block")
    snowline = 2900 - 160 * np.clip(dz, -1, 1)
    surface[(elevation > snowline) & (slope < 1.2)] = snow
    return surface


def terrain_floors(heights, terrain_depth, water_depths=None, *, full_depth=False, cave_density=1.):
    """Place a thin foundation on flats and retain rock under slopes and cliffs."""
    import numpy as np
    from scipy.ndimage import minimum_filter

    ground = np.asarray(heights, dtype=np.int16)
    if full_depth:
        return np.full(ground.shape, MIN_Y, dtype=np.int16)
    depth = int(terrain_depth)
    skin = min(depth, round(8 * max(1., cave_density)))
    valley = minimum_filter(ground, size=2 * depth + 1, mode="nearest")
    floor = np.maximum(ground - depth, valley - skin)
    # A sheer cliff needs a continuous exposed face down to its lowest neighbour.
    np.minimum(floor, minimum_filter(ground, size=3, mode="nearest") - 1, out=floor)
    if water_depths is not None:
        water = water_depths > 0
        floor[water] = np.minimum(floor[water], ground[water] - water_depths[water] - 2)
        # Seal the land face of an abrupt measured lake bed, also across chunk edges.
        shore = minimum_filter(np.where(water, floor, 32767).astype(np.int16), size=3, mode="nearest")
        np.minimum(floor, shore, out=floor)
    np.maximum(floor, MIN_Y, out=floor)
    return floor


def world_floor(heights, surfaces, terrain_depth, detail: DetailSettings | None):
    import numpy as np

    if detail is not None and detail.floors is not None:
        return int(detail.floors.min())
    if detail is not None and detail.full_depth:
        return MIN_Y
    floor = int(np.min(heights)) - int(terrain_depth)
    if detail is not None and detail.water_depths is not None:
        wet = (np.asarray(surfaces) == WATER)
        if wet.any():
            floor = min(floor, int(np.min(np.asarray(heights)[wet].astype("int32") -
                                          np.asarray(detail.water_depths)[wet])) - 3)
    return max(MIN_Y, floor)


def fill_chunk(cx, cz, heights, surfaces, extras, floor, section_floor, section_ceiling,
               detail: DetailSettings | None = None):
    """Generate one complete chunk; explicit geometry is the final override."""
    import numpy as np

    ny, nx = heights.shape
    blocks = np.zeros((section_ceiling - section_floor, 16, 16), dtype=np.uint8)
    x0, z0 = cx * 16 - extras.x0, cz * 16 - extras.z0
    row = slice(max(0, z0), min(ny, z0 + 16))
    col = slice(max(0, x0), min(nx, x0 + 16))
    lz = slice(row.start - z0, row.stop - z0)
    lx = slice(col.start - x0, col.stop - x0)
    local_heights = np.full((16, 16), MIN_Y - 512, dtype=np.int16)
    local_heights[lz, lx] = heights[row, col]
    surface = np.zeros((16, 16), dtype=np.uint8)
    surface[lz, lx] = surfaces[row, col]
    mode = detail.mode if detail is not None else "classic"
    floors = np.full((16, 16), floor, dtype=np.int16)
    if detail is not None and detail.floors is not None:
        floors[lz, lx] = detail.floors[row, col]
    ys = np.arange(section_floor, section_ceiling, dtype=np.int16)[:, None, None]
    depth = local_heights - ys
    solid = (ys >= floors) & (depth >= 0)
    blocks[solid] = STONE
    blocks[solid & (depth <= 3)] = DIRT
    blocks[solid & (ys == floors)] = BEDROCK
    np.copyto(blocks, surface, where=solid & (depth == 0))
    if mode == "classic":
        blocks[solid & (surface == WATER) & (depth <= 2) & (ys > floors)] = WATER
    else:
        xs = np.arange(cx * 16, cx * 16 + 16).astype(np.uint32)[None, :]
        zs = np.arange(cz * 16, cz * 16 + 16).astype(np.uint32)[:, None]
        random = xs * np.uint32(0x9E3779B1) ^ zs * np.uint32(0x85EBCA77)
        random ^= np.uint32((detail.seed * 0xC2B2AE3D) & 0xffffffff)
        random ^= random >> 16
        random *= np.uint32(0x7FEB352D)
        random ^= random >> 15
        random = random * np.uint32(0x846CA68B) ^ (random >> 12)
        thickness = local_heights - floors
        blocks[solid & (depth >= 24) & (ys > floors)] = DEEPSLATE
        vein_y = floors + 5 + ((random >> 9) % np.maximum(1, thickness - 24).astype(np.uint32)).astype(np.int16)
        veins = (thickness > 26) & (random % 11 < 3) & (ys >= vein_y) & (ys < vein_y + 3) & (depth > 4)
        np.copyto(blocks, np.asarray([TUFF, CALCITE, GRAVEL], dtype=np.uint8)[random % 3], where=veins)

    if mode == "adventure" and detail.cave_density > 0 and np.any(local_heights - floors > 9):
        # The wave field is continuous across chunk edges. The three components
        # vary at different scales, so caverns have passages, bays and pockets.
        xs = (np.arange(16, dtype=np.float32) + cx * 16)[None, None, :]
        zs = (np.arange(16, dtype=np.float32) + cz * 16)[None, :, None]
        ys = np.arange(section_floor, section_ceiling, dtype=np.float32)[:, None, None]
        offset = (hash2(0, 0, detail.seed) % 6283) / 1000.
        phase = (np.sin(xs * .085 + ys * .043 + offset) + np.cos(zs * .079 - ys * .052 - offset) +
                 np.sin(ys * .14 + xs * .023 + zs * .032))
        within_rock = ((ys > floors + 4) & (ys < local_heights[None, :, :] - 4))
        if detail.water_depths is not None:
            lake = np.zeros((16, 16), dtype=np.int16)
            lake[lz, lx] = detail.water_depths[row, col]
            within_rock &= (lake == 0) | (ys < local_heights - lake - 2)
        openness = np.log2(detail.cave_density) * .39
        caves = (phase > 1.82 - openness) & within_rock & (blocks == STONE)
        caves |= (phase > 1.66 - openness) & within_rock & (blocks == DEEPSLATE)
        blocks[caves] = AIR
        # Exposed cave floors gain moss, tuff, occasional amethyst and light.
        under_air = ((blocks[:-1] == STONE) | (blocks[:-1] == DEEPSLATE)) & caves[1:]
        xhash = (np.arange(16, dtype=np.int64) + cx * 16).astype("uint32") * np.uint32(73856093)
        zhash = (np.arange(16, dtype=np.int64) + cz * 16).astype("uint32") * np.uint32(19349663)
        yhash = (np.arange(section_floor, section_ceiling - 1, dtype=np.int64) & 0xFFFFFFFF).astype("uint32") * np.uint32(83492791)
        flecks = ((yhash[:, None, None] ^ zhash[None, :, None] ^
                   xhash[None, None, :] ^ np.uint32(detail.seed)) >> 12) & 255
        blocks[:-1][under_air & (flecks < 13)] = MOSS_BLOCK
        blocks[:-1][under_air & (flecks == 24)] = AMETHYST
        blocks[:-1][under_air & (flecks == 25)] = GLOWSTONE

        if detail.full_depth:
            from .galleries import carve_galleries
            carve_galleries(blocks, xs, ys, zs, within_rock, detail.seed, detail.cave_density)

        # Mineable, seeded 4³ ore pockets: cluster hashes are continuous across
        # chunk boundaries, and valuable ores concentrate in deeper strata.
        # All ores are synthetic gameplay elements, not mineral survey results.
        xcell = ((np.arange(16, dtype=np.int64) + cx * 16) // 4).astype("uint32")
        zcell = ((np.arange(16, dtype=np.int64) + cz * 16) // 4).astype("uint32")
        ycell = (np.arange(section_floor, section_ceiling, dtype=np.int64) // 4).astype("uint32")
        ore_hash = (xcell[None, None, :] * np.uint32(0x9E3779B1) ^
                    zcell[None, :, None] * np.uint32(0x85EBCA77) ^
                    ycell[:, None, None] * np.uint32(0xC2B2AE3D) ^
                    np.uint32(detail.seed))
        ore_hash ^= ore_hash >> 13
        ore_hash *= np.uint32(0x7FEB352D)
        ore_hash ^= ore_hash >> 16
        depth = local_heights[None, :, :] - ys
        rock = ((blocks == STONE) | (blocks == DEEPSLATE))
        ore_region = rock & (depth >= 6) & (ys >= floors + 3) & (((ore_hash >> 14) & 1023) < 27)
        kind = (ore_hash >> 5) & 63
        for condition, normal, deep in (
            (kind < 22, COAL_ORE, COAL_ORE),
            ((kind >= 22) & (kind < 38), IRON_ORE, DEEPSLATE_IRON_ORE),
            ((kind >= 38) & (kind < 50), COPPER_ORE, COPPER_ORE),
            ((kind >= 50) & (kind < 54), GOLD_ORE, GOLD_ORE),
            ((kind >= 54) & (kind < 59), LAPIS_ORE, LAPIS_ORE),
            ((kind >= 59) & (kind < 63), REDSTONE_ORE, REDSTONE_ORE),
            ((kind == 63) & (depth >= 20), DIAMOND_ORE, DEEPSLATE_DIAMOND_ORE),
        ):
            selected = ore_region & condition
            blocks[selected & (blocks == STONE)] = normal
            blocks[selected & (blocks == DEEPSLATE)] = deep

    if mode != "classic":
        wet = surface == WATER
        if wet.any():
            depths = np.full((16, 16), 3, dtype=np.int16)
            if detail.water_depths is not None:
                depths[lz, lx] = detail.water_depths[row, col]
            bottom = np.maximum(floors + 1, local_heights - depths)
            depths = local_heights - bottom
            bed = np.asarray([SAND, GRAVEL, CLAY], dtype=np.uint8)[(random >> 8) % 3]
            density = detail.water_density
            aquatic = wet & (density > 0)
            def interval(base):
                return max(2, round(base / max(.01, density)))
            light = aquatic & (depths >= 4) & (random % interval(67) == 0)
            kelp = aquatic & ~light & (depths >= 5) & (random % interval(19) == 0)
            grass = aquatic & ~light & ~kelp & (depths >= 3) & (random % interval(5) == 0)
            bed[aquatic & ~light & ~kelp & ~grass & (depths >= 5) & (random % interval(17) == 0)] = MOSS_BLOCK
            bed[light] = SEA_LANTERN
            blocks[wet & (ys > bottom) & (depth >= 0)] = WATER
            np.copyto(blocks, bed, where=wet & (ys == bottom) & (depths > 0))
            stalk = np.minimum(depths - 2, 3 + ((random >> 12) % 7).astype(np.int16))
            blocks[kelp & (ys > bottom) & (ys < bottom + stalk)] = KELP_PLANT
            blocks[kelp & (ys == bottom + stalk)] = KELP
            blocks[grass & (ys == bottom + 1)] = SEAGRASS
            if density > 1:
                # Submerged colonnades and lit lintels leave a swim-through channel.
                spacing = max(9, round(34 / density ** .65))
                rx = (np.arange(16) + cx * 16 + detail.seed) % spacing
                rz = ((np.arange(16) + cz * 16 - detail.seed) % spacing)[:, None]
                ruin = wet & (depths >= 7) & (rz < 2) & (rx <= 4)
                pillar = ruin & ((rx == 0) | (rx == 4))
                blocks[pillar & (ys > bottom) & (ys <= bottom + 3)] = STONE_BRICKS
                blocks[ruin & (ys == bottom + 4)] = CALCITE
                blocks[ruin & (rx == 2) & (ys == bottom + 4)] = SEA_LANTERN

        forest = np.zeros((16, 16), dtype=bool)
        if detail.forest_mask is not None:
            forest[lz, lx] = detail.forest_mask[row, col]
        eligible = np.isin(surface, PLANT_SOILS)
        if detail.exclusion_mask is not None:
            eligible[lz, lx] &= ~detail.exclusion_mask[row, col]
        plants = np.zeros((16, 16), dtype=np.uint8)
        def patch(base):
            density = detail.understory_density
            return (density > 0) & (random % max(2, round(base / max(.01, density))) == 0)
        plants[~forest & patch(7)] = SHORT_GRASS
        plants[~forest & patch(7) & ((random & 32) != 0)] = FERN
        plants[forest & patch(3)] = FERN
        mushrooms = forest & patch(13)
        plants[mushrooms] = BROWN_MUSHROOM
        plants[mushrooms & ((random & 16) != 0)] = RED_MUSHROOM
        shrubs = forest & patch(17)
        plants[shrubs] = FLOWERING_AZALEA
        plants[shrubs & ((random & 128) != 0)] = AZALEA
        if detail.understory_density > 1:
            # Distinct fern glades, mushroom rings and flowering thickets.
            px = (np.arange(16) + cx * 16 + detail.seed) % 17 - 8
            pz = ((np.arange(16) + cz * 16 - detail.seed) % 17 - 8)[:, None]
            ring = px * px + pz * pz
            plants[forest & (ring >= 16) & (ring <= 25)] = RED_MUSHROOM
            plants[forest & (ring < detail.understory_density * 2)] = FLOWERING_AZALEA
        np.copyto(blocks, plants, where=eligible & (plants != AIR) & (depth == -1))

    overlay = extras.chunks.get((cx, cz))
    if overlay:
        keys, values = overlay.arrays()
        y = (keys >> 8) + MIN_Y - section_floor
        inside = (y >= 0) & (y < len(blocks))
        blocks[y[inside], (keys[inside] >> 4) & 15, keys[inside] & 15] = values[inside]
    return blocks


def add_cave_entrance(extras: VoxelExtras, heights, surfaces, exclusion, depth, *, seed=7139, floors=None):
    """A visible walk-down entrance and reachable chamber near the AOI centre.

    This is a sparse overlay, unlike the bulk cave volume generated per chunk.
    It is skipped on tiny, low, protected or completely submerged AOIs.
    """
    import numpy as np

    ny, nx = heights.shape
    steps = min(18, max(0, int(depth) - 6))
    if steps < 7 or nx < steps + 20 or ny < 24:
        return False
    cx, cz = nx // 2, ny // 2
    candidates = sorted(
        ((x, z) for z in range(max(5, cz - 24), min(ny - 5, cz + 25), 4)
         for x in range(max(5, cx - 24), min(nx - steps - 8, cx + 25), 4)
         if surfaces[z, x] != WATER and not exclusion[z, x]
         and int(heights[z, x]) >= MIN_Y + steps + 9),
        key=lambda p: (p[0] - cx) ** 2 + (p[1] - cz) ** 2)
    for ix, iz in candidates:
        ground = int(heights[iz, ix])
        if any(exclusion[iz + dz, ix + n] or surfaces[iz + dz, ix + n] == WATER
               for n in range(steps + 5) for dz in (-1, 0, 1)):
            continue
        # A chamber needs a stone roof, a foundation and dry land over its full footprint.
        room = np.s_[iz-5:iz+6, ix+steps-1:ix+steps+9]
        if (np.any(exclusion[room]) or np.any(surfaces[room] == WATER)
                or heights[room].min() < ground - steps + 6):
            continue
        if floors is not None:
            if floors[room].max() >= ground - steps - 2:
                continue
            corridor = np.s_[iz-1:iz+2, ix:ix+steps]
            steps_y = ground - np.arange(steps)
            if np.any(floors[corridor] >= steps_y - 1) or np.any(heights[corridor] < steps_y - 1):
                continue
        for n in range(steps):
            x, z = extras.x0 + ix + n, extras.z0 + iz
            walk_y = ground - n
            for dz in (-1, 0, 1):
                extras.set(x, walk_y - 1, z + dz, STONE_BRICKS)
                for dy in range(3):
                    extras.set(x, walk_y + dy, z + dz, AIR)
            if n in (0, steps - 1) or n % 7 == 0:
                extras.set(x, walk_y + 3, z, GLOWSTONE)
        chamber_x, chamber_z, cy = extras.x0 + ix + steps, extras.z0 + iz, ground - steps
        # Small elliptical grotto with a lit floor. Air overwrites solid stone.
        for dx in range(-1, 9):
            for dz in range(-5, 6):
                for dy in range(-2, 6):
                    if ((dx - 3) / 6) ** 2 + (dz / 5) ** 2 + ((dy - 1) / 4) ** 2 > 1:
                        continue
                    x, y, z = chamber_x + dx, cy + dy, chamber_z + dz
                    extras.set(x, y, z, AIR)
                    if dy == -2 and (dx + dz) % 5 == 0:
                        extras.set(x, y, z, AMETHYST)
        for dx, dz in ((0, 0), (6, -3), (6, 3)):
            extras.set(chamber_x + dx, cy - 2, chamber_z + dz, SEA_LANTERN)
        return True
    return False
