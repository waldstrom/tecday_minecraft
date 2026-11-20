"""Ordered composition, cancellation and recovery of spawned building workers."""
from collections import Counter
from concurrent.futures import Future
from concurrent.futures.process import BrokenProcessPool

import numpy as np
import pytest
from shapely.geometry import Polygon, box

from geocraft import buildings
from geocraft.minecraft import AIR, GLASS, STONE, VoxelExtras
from geocraft.passages import IndoorPlans


def scene():
    size = 48
    elevation = np.full((size, size), 430, dtype=np.float32)
    water = np.zeros_like(elevation, dtype=bool)
    water[:, :10] = True
    colors = np.full(water.shape, STONE, dtype=np.uint8)
    grids = buildings.BuildingGrids(elevation, water, colors, ~water)
    settings = buildings.BuildingSettings((0, 0, size, size), 1, 430, 40, 1, True, True, 7139, 10)
    features = []
    for i in range(72):
        x, z = (i % 5) * 7 - 2, (i % 3) * 8
        if i % 3:
            feature = dict(geometry=box(x, z, x + 13, z + 12), layer="Building",
                           properties={"height": 13 + i % 5})
        else:
            # Intersect previously rendered solids, also record out-of-world roofs.
            h = 760 if i == 48 else 445
            face = Polygon([(x, z, h), (x + 14, z, h + 3), (x, z + 12, h)])
            feature = dict(geometry=face, layer="Roof", properties={})
        features.append(feature)
    plans = IndoorPlans([dict(geometry=box(12, 12, 16, 16),
                              properties={"_osm_kind": "indoor_room", "level": "1"})])
    return features, settings, grids, plans


def render(data, cancelled=None):
    features, settings, grids, plans = data
    extra = VoxelExtras(*grids.water.shape)
    extra.set(-12, 40, 12, GLASS)
    counts, warnings, reports = Counter(), [], []
    exclude = np.zeros(grids.water.shape, bool)
    protected, forest = exclude.copy(), ~exclude
    buildings.build_features(iter(features), settings, grids, plans, extra, counts, warnings,
                             exclude, protected, forest, cancelled, lambda p, m: reports.append((p, m)))
    snapshot = {k: dict(c.items()) for k, c in extra.chunks.items()}
    return (snapshot, extra.count, extra.clipped_vertical, extra.overflow_low, extra.overflow_high,
            counts, warnings, [a.tobytes() for a in (exclude, protected, forest)]), reports


def test_spawned_buildings_match_serial(monkeypatch):
    data = scene()
    monkeypatch.setattr(buildings, "_worker_limit", lambda: 1)
    expected, _ = render(data)
    assert expected[2] > 0 and expected[5]["rooms"] > 0
    assert any(AIR in c.values() for c in expected[0].values())
    monkeypatch.setattr(buildings, "_worker_limit", lambda: 2)
    actual, reports = render(data)
    assert actual == expected
    assert reports[-1][0] == 1 and "2 Prozesse" in reports[-1][1]


def test_broken_worker_replays_only_unmerged_batches(monkeypatch):
    data = scene()
    monkeypatch.setattr(buildings, "_worker_limit", lambda: 1)
    expected, _ = render(data)

    class FailingPool:
        submitted = 0

        def submit(self, fn, batch):
            self.submitted += 1
            if self.submitted == 5:  # the first eight features have already been merged
                raise BrokenProcessPool("Worker beendet")
            future = Future()
            patch = VoxelExtras(48, 48)
            result = buildings._render(batch, patch, *data[1:], None)
            future.set_result((patch, result))
            return future

    monkeypatch.setattr(buildings, "_worker_limit", lambda: 2)
    monkeypatch.setattr(buildings, "_start_pool", lambda *args: FailingPool())
    actual, reports = render(data)
    assert actual[:6] == expected[:6] and actual[7] == expected[7]
    assert set(actual[6]) >= set(expected[6])
    assert any("Worker beendet" in msg for msg in actual[6])
    assert reports[-1][0] == 1 and "1 Prozess" in reports[-1][1]


def test_buildings_cancel_before_spawning(monkeypatch):
    monkeypatch.setattr(buildings, "_worker_limit", lambda: 2)
    monkeypatch.setattr(buildings, "_start_pool", lambda *args: pytest.fail("Pool gestartet"))
    with pytest.raises(InterruptedError):
        render(scene(), cancelled=lambda: True)


def test_cancel_while_waiting_for_worker_releases_pool(monkeypatch):
    submitted = []
    released = []

    class WaitingPool:
        def submit(self, fn, batch):
            submitted.append(batch)
            return Future()

    def start(stack, *args):
        stack.callback(released.append, True)
        return WaitingPool()

    monkeypatch.setattr(buildings, "_worker_limit", lambda: 2)
    monkeypatch.setattr(buildings, "_start_pool", start)
    with pytest.raises(InterruptedError):
        render(scene(), cancelled=lambda: bool(submitted))
    assert released == [True]
