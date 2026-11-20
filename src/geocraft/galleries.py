"""Chunk-continuous mine levels and walkable spiral stairs in the full-depth world."""
from .minecraft import AIR, AMETHYST, MIN_Y, SEA_LANTERN, STONE_BRICKS

FIRST_LEVEL = MIN_Y + 8
LEVEL_HEIGHT = 16
# A 5 × 5 square helix gains exactly one gallery level per revolution.
RING = ([(x, -2) for x in range(-2, 2)] + [(2, z) for z in range(-2, 2)] +
        [(x, 2) for x in range(2, -2, -1)] + [(-2, z) for z in range(2, -2, -1)])


def layout(seed, density):
    spacing = max(12, round(36 / max(1., density) ** .55))
    return spacing, seed % spacing, (seed // 31) % spacing


def carve_galleries(blocks, xs, ys, zs, safe, seed, density):
    """Supported corridors cross at stair halls. All phases use world coordinates."""
    import numpy as np

    spacing, ox, oz = layout(seed, density)
    dx = (xs.astype(int) - ox + spacing // 2) % spacing - spacing // 2
    dz = (zs.astype(int) - oz + spacing // 2) % spacing - spacing // 2
    phase = (ys.astype(int) - FIRST_LEVEL) % LEVEL_HEIGHT
    hall = (abs(dx) <= 4) & (abs(dz) <= 4)
    corridor = (abs(dx) <= 1) | (abs(dz) <= 1) | hall
    active = safe & (ys >= FIRST_LEVEL)
    blocks[active & corridor & (phase == 0)] = STONE_BRICKS
    blocks[active & corridor & (phase > 0) & (phase <= 3)] = AIR
    blocks[active & hall & (phase == 4)] = AMETHYST
    blocks[active & hall & (abs(dx) == 3) & (abs(dz) == 3) & (phase == 0)] = SEA_LANTERN
    # Open the stairwell across slabs, then give each step a solid tread.
    index = np.full((1, 16, 16), -1, dtype=np.int8)
    for step, (x, z) in enumerate(RING):
        np.copyto(index, step, where=(dx == x) & (dz == z))
    blocks[active & (index >= 0)] = AIR
    blocks[active & (phase == index)] = STONE_BRICKS


def connect_stair(extras, x, z, top, heights, water, seed, density):
    """Descend inside a dry 5 × 5 shaft, then meet an in-bounds mine passage."""
    import numpy as np

    spacing, ox, oz = layout(seed, density)
    ix, iz = x - extras.x0, z - extras.z0
    ny, nx = heights.shape
    if not (2 <= ix < nx - 2 and 2 <= iz < ny - 2):
        return False
    # Step zero on the arrival level is the NW corner. Leave it outwards.
    sx, sz = x - 3, z - 3
    routes = []
    for axis, start, offset in ((0, sx, ox), (1, sz, oz)):
        left = start - (start - offset) % spacing
        for line in (left, left + spacing):
            dist = line - start
            direction = 1 if dist >= 0 else -1
            path = [(sx + (n if axis == 0 else 0), sz + (n if axis == 1 else 0))
                    for n in range(0, dist + direction, direction)]
            routes.append([(x - 2, z - 2), (x - 3, z - 2), *path])
    shaft = np.s_[iz-2:iz+3, ix-2:ix+3]
    if water[shaft].any():
        return False
    for path in sorted(routes, key=len):
        cols, rows = zip(*((px - extras.x0, pz - extras.z0) for px, pz in path))
        if min(cols) < 0 or min(rows) < 0 or max(cols) >= nx or max(rows) >= ny:
            continue
        if water[rows, cols].any():
            continue
        # Leave an intact ceiling, including beneath lower ground on a slope.
        limit = min(top - 8, int(heights[rows, cols].min()) - 10)
        landing = FIRST_LEVEL + ((limit - FIRST_LEVEL) // LEVEL_HEIGHT) * LEVEL_HEIGHT
        if landing < FIRST_LEVEL:
            continue
        for px, pz in path:
            extras.set(px, landing, pz, STONE_BRICKS)
            for dy in (1, 2, 3):
                extras.set(px, landing + dy, pz, AIR)
        for y in range(landing, top + 1):
            dx, dz = RING[(y - landing) % LEVEL_HEIGHT]
            extras.set(x + dx, y, z + dz, SEA_LANTERN if y % 8 == 0 else STONE_BRICKS)
            for dy in (1, 2, 3):
                extras.set(x + dx, y + dy, z + dz, AIR)
        return True
    return False


def surface_entrance(extras, heights, blocked, water, seed, density):
    """Find a dry, gently sloping 7 × 7 clearing for the public stairhead."""
    import numpy as np
    from scipy.ndimage import maximum_filter, minimum_filter

    if min(heights.shape) < 7:
        return False
    safe = ~maximum_filter(blocked | water, size=7, mode="constant", cval=True)
    safe &= maximum_filter(heights, size=7) - minimum_filter(heights, size=7) <= 1
    safe &= heights >= FIRST_LEVEL + 10
    # Search sampled candidates in the centre first, keeping large AOIs bounded.
    rows, cols = np.nonzero(safe[3:-3:3, 3:-3:3])
    rows, cols = rows * 3 + 3, cols * 3 + 3
    dist = (rows - extras.height // 2) ** 2 + (cols - extras.width // 2) ** 2
    for idx in np.argsort(dist)[:256]:
        r, c = rows[idx], cols[idx]
        x, z = extras.x0 + int(c), extras.z0 + int(r)
        top = int(heights[r, c])
        if connect_stair(extras, x, z, top, heights, water, seed, density):
            extras.set(x, top, z, SEA_LANTERN)
            return True
    return False
