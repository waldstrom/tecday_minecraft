"""Check the exported voxel geometry, including walkability across chunk boundaries."""
from collections import deque
from tempfile import TemporaryDirectory
from pathlib import Path
import unittest

import numpy as np

from geocraft.architecture import decorate_footprint, infer_building
from geocraft.export import export_worlds
from geocraft.galleries import FIRST_LEVEL
from geocraft.minecraft import AIR, BEDROCK, GRASS, MIN_Y, WATER, VoxelExtras
from geocraft.models import ProceduralOptions
from geocraft.orthophoto import large_uniform_areas
from geocraft.worldgen import DetailSettings, fill_chunk, terrain_floors


def walkable_from(blocks, start):
    """Cardinal Survival moves with two blocks of headroom and a one-block step."""
    stand = (blocks[:-3] != AIR) & (blocks[1:-2] == AIR) & (blocks[2:-1] == AIR)
    visited = np.zeros_like(stand)
    queue = deque([start])
    visited[start] = True
    while queue:
        y, z, x = queue.popleft()
        for dz, dx in ((1, 0), (-1, 0), (0, 1), (0, -1)):
            nz, nx = z + dz, x + dx
            if not (0 <= nz < stand.shape[1] and 0 <= nx < stand.shape[2]):
                continue
            for ny in (y, y - 1, y + 1):
                if not 0 <= ny < len(stand) or not stand[ny, nz, nx] or visited[ny, nz, nx]:
                    continue
                if ny > y and blocks[y + 3, z, x] != AIR:
                    continue
                if ny < y and blocks[y + 2, nz, nx] != AIR:
                    continue
                visited[ny, nz, nx] = True
                queue.append((ny, nz, nx))
    return visited


class DomainControlsTest(unittest.TestCase):
    def test_defaults_and_four_connected_color_areas(self):
        cfg = ProceduralOptions()
        self.assertFalse(cfg.full_depth or cfg.building_cave_links or cfg.photo_large_areas)
        self.assertTrue(cfg.photo_sports)
        with self.assertRaises(ValueError):
            ProceduralOptions(cave_density=7)
        with self.assertRaises(ValueError):
            ProceduralOptions(floor_height=2)
        material = np.ones((7, 8), np.uint8)
        eligible = np.zeros_like(material, bool)
        eligible[:3, :3] = True
        eligible[3:5, 3:5] = True  # only touches the first patch diagonally
        eligible[:, 6:] = True
        material[3, 6:] = 2  # divides the strip into two components of six
        result = large_uniform_areas(material, eligible, 8)
        self.assertEqual(int(result.sum()), 9)
        self.assertTrue(result[:3, :3].all())

    def test_full_depth_house_reaches_lowest_gallery_and_all_storeys(self):
        size = 64
        height = np.full((size, size), 48, np.int16)
        surfaces = np.full(height.shape, GRASS, np.uint8)
        water = np.zeros_like(height, bool)
        extras = VoxelExtras(size, size)
        options = ProceduralOptions(building_detail=4, floor_height=4, max_storeys=4,
                                    full_depth=True, building_cave_links=True, cave_density=3)
        stats = decorate_footprint(extras, (slice(24, 40), slice(23, 40), np.ones((16, 17), bool)),
                                   48, 70, infer_building(200, 20), options=options,
                                   link_grids=(height, water), terrain_depth=40)
        self.assertEqual((stats["building_cave_links"], stats["storeys"]), (1, 4))
        self.assertTrue((terrain_floors(height, 40) == 40).all())
        detail = DetailSettings(full_depth=True, cave_density=3,
                                floors=terrain_floors(height, 40, full_depth=True))
        grid = np.empty((144, size, size), np.uint8)
        for cz in range(-2, 2):
            for cx in range(-2, 2):
                z, x = (cz + 2) * 16, (cx + 2) * 16
                grid[:, z:z+16, x:x+16] = fill_chunk(cx, cz, height, surfaces, extras, MIN_Y, MIN_Y, 80, detail)
        self.assertTrue((grid[0] == BEDROCK).all())
        reached = walkable_from(grid, (48 - MIN_Y, 39, 31))
        self.assertGreater(reached[FIRST_LEVEL - MIN_Y].sum(), 100)
        for floor in (48, 52, 56, 60):
            self.assertGreater(reached[floor - MIN_Y, 25:39, 24:39].sum(), 20)
        with TemporaryDirectory() as tmp:
            java, bedrock = export_worlds(Path(tmp) / "java", Path(tmp) / "bedrock", "Galerien",
                                          height, surfaces, extras, 40, detail, "survival")
        self.assertEqual((java["floor_y"], bedrock["floor_y"]), (MIN_Y, MIN_Y))
        self.assertEqual((java["chunks"], bedrock["chunks"]), (16, 16))

    def test_roof_step_and_floor_cap(self):
        extras = VoxelExtras(24, 24)
        ceilings = np.full((16, 16), 65, np.int16)
        ceilings[:, :7] = 48
        stats = decorate_footprint(extras, (slice(4, 20), slice(4, 20), np.ones((16, 16), bool)),
                                   40, 48, infer_building(200, 25), ceilings=ceilings,
                                   options=ProceduralOptions(building_detail=4, floor_height=4, max_storeys=5))
        self.assertEqual(stats["storeys"], 5)
        for (cx, cz), chunk in extras.chunks.items():
            keys, blocks = chunk.arrays()
            x = cx * 16 + (keys & 15) - extras.x0 - 4
            z = cz * 16 + ((keys >> 4) & 15) - extras.z0 - 4
            self.assertTrue(np.all((keys >> 8) + MIN_Y < ceilings[z, x]))

    def test_underwater_density_preserves_water_and_random_seed(self):
        height = np.full((32, 32), 48, np.int16)
        surface = np.full_like(height, WATER, dtype=np.uint8)
        extra = VoxelExtras(32, 32)
        depths = np.full_like(surface, 12)
        def chunk(density):
            detail = DetailSettings(water_density=density, water_depths=depths)
            return fill_chunk(0, 0, height, surface, extra, 12, 0, 64, detail)
        bare, dense = chunk(0), chunk(6)
        self.assertTrue((bare[37:49] == WATER).all())
        self.assertTrue((dense[48] == WATER).all())
        self.assertGreater(np.count_nonzero(dense[37:47] != WATER), 50)
        np.testing.assert_array_equal(dense, chunk(6))
