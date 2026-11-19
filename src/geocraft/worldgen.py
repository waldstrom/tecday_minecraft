"""Chunk-local, reproducible adventure details for both Minecraft editions.

Only 2-D rasters and sparse man-made structures persist in memory. Underground
volume, aquatic habitats and small plants are recomputed identically by the
Java and Bedrock writers when each 16 x 16 chunk is serialized.
"""
from __future__ import annotations

from dataclasses import dataclass

from .minecraft import (
    AIR, AMETHYST, AZALEA, BEDROCK, BROWN_MUSHROOM, COAL_ORE,
    COPPER_ORE, DEEPSLATE_DIAMOND_ORE, DEEPSLATE_IRON_ORE,
    DIAMOND_ORE, DIRT, FERN, FLOWERING_AZALEA, GLOWSTONE, GOLD_ORE,
    GRASS, GRAVEL, IRON_ORE, KELP, LAPIS_ORE, MIN_Y, PALETTE,
    RED_MUSHROOM, REDSTONE_ORE, SEAGRASS, SEA_LANTERN, SHORT_GRASS,
    STONE, STONE_BRICKS, VoxelExtras, WATER,
)

DEEPSLATE = next(i for i, (name, _, _) in enumerate(PALETTE) if name == "deepslate")
TUFF = next(i for i, (name, _, _) in enumerate(PALETTE) if name == "tuff")
CALCITE = next(i for i, (name, _, _) in enumerate(PALETTE) if name == "calcite")
CLAY = next(i for i, (name, _, _) in enumerate(PALETTE) if name == "clay")
SAND = next(i for i, (name, _, _) in enumerate(PALETTE) if name == "sand")
MOSS_BLOCK = next(i for i, (name, _, _) in enumerate(PALETTE) if name == "moss_block")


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


def world_floor(heights, surfaces, terrain_depth, detail: DetailSettings | None):
    import numpy as np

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
    local_heights = np.full((16, 16), MIN_Y - 512, dtype=np.int16)
    offsets = (extras.x0, extras.z0)
    mode = detail.mode if detail is not None else "classic"
    for lz in range(16):
        iz = cz * 16 + lz - offsets[1]
        if not 0 <= iz < ny:
            continue
        for lx in range(16):
            ix = cx * 16 + lx - offsets[0]
            if not 0 <= ix < nx:
                continue
            y = int(heights[iz, ix])
            local_heights[lz, lx] = y
            a, b = floor - section_floor, y - section_floor
            blocks[a:b + 1, lz, lx] = STONE
            blocks[max(a, b - 3):b, lz, lx] = DIRT
            blocks[a, lz, lx] = BEDROCK
            blocks[b, lz, lx] = int(surfaces[iz, ix])
            if mode == "classic" and surfaces[iz, ix] == WATER:
                blocks[max(a + 1, b - 2):b + 1, lz, lx] = WATER
            elif mode != "classic" and y - floor > 22:
                # Stratification with spatially changing geology, never one
                # unbroken gray stone column from sea level to bedrock.
                blocks[a + 1:max(a + 1, b - 23), lz, lx] = DEEPSLATE
                vein = hash2(cx * 16 + lx, cz * 16 + lz, detail.seed)
                if vein % 11 < 3 and b - a > 26:
                    vein_y = a + 5 + ((vein >> 9) % max(1, b - a - 24))
                    blocks[vein_y:min(vein_y + 3, b - 4), lz, lx] = (TUFF, CALCITE, GRAVEL)[vein % 3]

    if mode == "adventure" and blocks.shape[0] > 12:
        # The wave field is continuous across chunk edges. The three components
        # vary at different scales, so caverns have passages, bays and pockets.
        xs = (np.arange(16, dtype=np.float32) + cx * 16)[None, None, :]
        zs = (np.arange(16, dtype=np.float32) + cz * 16)[None, :, None]
        ys = np.arange(section_floor, section_ceiling, dtype=np.float32)[:, None, None]
        phase = (np.sin(xs * .085 + ys * .043) + np.cos(zs * .079 - ys * .052) +
                 np.sin(ys * .14 + xs * .023 + zs * .032))
        within_rock = ((ys > floor + 4) & (ys < local_heights[None, :, :] - 4))
        caves = (phase > 1.82) & within_rock & (blocks == STONE)
        caves |= (phase > 1.66) & within_rock & (blocks == DEEPSLATE)
        blocks[caves] = AIR
        # Exposed cave floors gain moss, tuff, occasional amethyst and light.
        under_air = (blocks[:-1] != AIR) & (blocks[1:] == AIR)
        xhash = (np.arange(16, dtype=np.int64) + cx * 16).astype("uint32") * np.uint32(73856093)
        zhash = (np.arange(16, dtype=np.int64) + cz * 16).astype("uint32") * np.uint32(19349663)
        yhash = (np.arange(section_floor, section_ceiling - 1, dtype=np.int64) & 0xFFFFFFFF).astype("uint32") * np.uint32(83492791)
        flecks = ((yhash[:, None, None] ^ zhash[None, :, None] ^
                   xhash[None, None, :] ^ np.uint32(detail.seed)) >> 12) & 255
        blocks[:-1][under_air & (flecks < 13)] = MOSS_BLOCK
        blocks[:-1][under_air & (flecks == 24)] = AMETHYST
        blocks[:-1][under_air & (flecks == 25)] = GLOWSTONE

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
        ore_region = rock & (depth >= 6) & (ys >= floor + 3) & (((ore_hash >> 14) & 1023) < 27)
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
        for lz in range(16):
            iz = cz * 16 + lz - extras.z0
            if not 0 <= iz < ny:
                continue
            for lx in range(16):
                ix = cx * 16 + lx - extras.x0
                if not 0 <= ix < nx:
                    continue
                y = int(local_heights[lz, lx])
                top = y - section_floor
                random = hash2(cx * 16 + lx, cz * 16 + lz, detail.seed)
                surface = int(surfaces[iz, ix])
                if surface == WATER:
                    depth = int(detail.water_depths[iz, ix]) if detail.water_depths is not None else 3
                    bottom = max(1, top - depth)
                    if top > bottom:
                        blocks[bottom + 1:top + 1, lz, lx] = WATER
                        blocks[bottom, lz, lx] = (SAND, GRAVEL, CLAY)[(random >> 8) % 3]
                        if depth >= 4 and random % 67 == 0:
                            blocks[bottom, lz, lx] = SEA_LANTERN
                        elif depth >= 5 and random % 19 == 0:
                            stalk = min(depth - 2, 3 + ((random >> 12) % 7))
                            blocks[bottom + 1:bottom + 1 + stalk, lz, lx] = KELP
                        elif depth >= 3 and random % 5 == 0:
                            blocks[bottom + 1, lz, lx] = SEAGRASS
                        elif depth >= 5 and random % 17 == 0:
                            blocks[bottom, lz, lx] = MOSS_BLOCK
                    continue
                if not section_floor <= y + 1 < section_ceiling:
                    continue
                if detail.exclusion_mask is not None and detail.exclusion_mask[iz, ix]:
                    continue
                if surface not in (GRASS, DIRT, MOSS_BLOCK) and not (
                    PALETTE[surface][0] in ("coarse_dirt", "podzol")):
                    continue
                forest = bool(detail.forest_mask[iz, ix]) if detail.forest_mask is not None else False
                if forest:
                    if random % 17 == 0:
                        plant = AZALEA if random & 128 else FLOWERING_AZALEA
                    elif random % 13 == 0:
                        plant = RED_MUSHROOM if random & 16 else BROWN_MUSHROOM
                    elif random % 3 == 0:
                        plant = FERN
                    else:
                        continue
                else:
                    if random % 7 != 0:
                        continue
                    plant = FERN if random & 32 else SHORT_GRASS
                blocks[top + 1, lz, lx] = plant

    for key, block in extras.chunks.get((cx, cz), {}).items():
        y, lz, lx = (key >> 8) + MIN_Y, (key >> 4) & 15, key & 15
        if section_floor <= y < section_ceiling:
            blocks[y - section_floor, lz, lx] = block
    return blocks


def add_cave_entrance(extras: VoxelExtras, heights, surfaces, exclusion, depth, *, seed=7139):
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
