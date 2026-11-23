"""Rasterize independent buildings concurrently and composite them in source order."""
from collections import Counter, deque
import sys
if sys.platform != "emscripten":
    from concurrent.futures import ProcessPoolExecutor, wait
    from concurrent.futures.process import BrokenProcessPool
    import multiprocessing
from contextlib import ExitStack
from dataclasses import dataclass, field
from itertools import chain, islice
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic
from typing import NamedTuple

import numpy as np

from .models import ProceduralOptions
from .minecraft import VoxelExtras
from .passages import IndoorPlans
from .processing import _add_building, _check, _mask, _roof_layer, _warn, building_footprint


@dataclass(frozen=True)
class BuildingSettings:
    bounds: tuple
    resolution: float
    zref: float
    base_y: int
    scale: float
    facades: bool
    interiors: bool
    seed: int
    depth: int
    options: ProceduralOptions = field(default_factory=ProceduralOptions)


class BuildingGrids(NamedTuple):
    elevation: np.ndarray
    water: np.ndarray
    colors: np.ndarray | None
    valid: np.ndarray | None
    heights: np.ndarray | None = None


def _worker_limit():
    if sys.platform == "emscripten":
        return 1
    try:
        available = len(os.sched_getaffinity(0))
    except (AttributeError, OSError):
        available = getattr(os, "process_cpu_count", os.cpu_count)() or 1
    value = os.environ.get("GEOCRAFT_BUILDING_WORKERS")
    if not value:
        return min(8, available)
    try:
        limit = int(value)
    except ValueError:
        limit = 0
    if not 1 <= limit <= 32:
        raise ValueError("GEOCRAFT_BUILDING_WORKERS muss zwischen 1 und 32 liegen.")
    return min(available, limit)


def _render(batch, extras, settings, grids, layouts, cancelled):
    counts, warnings, footprints = Counter(), [], []
    for feature in batch:
        _check(cancelled)
        geometry = feature["geometry"]
        roof = geometry.has_z and _roof_layer(feature["layer"])
        counts["building_roofs" if roof else "buildings"] += 1
        geom = building_footprint(geometry)
        window = _mask(geom, settings.bounds, settings.resolution, grids.elevation.shape)
        over_water = False
        if window:
            rows, cols, mask = window
            footprints.append(window)
            if settings.interiors and not roof:
                over_water = np.mean(grids.water[rows, cols][mask]) > .5
        counts["building_triangles"] += _add_building(
            feature, extras, grids.elevation, settings.bounds, settings.resolution,
            settings.zref, settings.base_y, settings.scale, warnings, cancelled,
            grids.colors, grids.valid, facade_details=settings.facades,
            interior_details=settings.interiors and not over_water, seed=settings.seed,
            decorations=counts, terrain_depth=settings.depth, footprint_geom=geom,
            footprint_window=window, options=settings.options,
            link_grids=(grids.heights, grids.water) if grids.heights is not None else None,
            mapped_layout=layouts.for_building(geom) if layouts.features and not roof else (),
        )
    return counts, warnings, footprints


def _init_worker(settings, paths, plans, stop):
    global _worker_state
    grids = BuildingGrids(*(np.load(p, mmap_mode="r") if p else None for p in paths))
    _worker_state = settings, grids, IndoorPlans(plans), stop


def _worker_batch(batch):
    settings, grids, layouts, stop = _worker_state
    height, width = grids.elevation.shape
    patch = VoxelExtras(width, height)
    result = _render(batch, patch, settings, grids, layouts, stop.is_set)
    return patch, result


def _start_pool(stack, workers, settings, grids, layouts):
    # On Windows spawned workers cannot inherit arrays. Map one read-only copy
    # of each raster from local temp storage regardless of the worker count.
    directory = Path(stack.enter_context(TemporaryDirectory(prefix="geocraft-buildings-")))
    paths = []
    for name, grid in zip(grids._fields, grids):
        path = directory / (name + ".npy") if grid is not None else None
        if path:
            np.save(path, grid, allow_pickle=False)
        paths.append(path)
    ctx = multiprocessing.get_context("spawn")
    stop = ctx.Event()
    pool = ProcessPoolExecutor(workers, mp_context=ctx, initializer=_init_worker,
                               initargs=(settings, paths, layouts.features, stop))
    stack.callback(pool.shutdown, wait=True, cancel_futures=True)
    stack.callback(stop.set)
    return pool


def _ordered_results(pool, batches, pending, workers, cancelled):
    while True:
        _check(cancelled)
        while len(pending) < workers * 2:
            batch = next(batches, None)
            if batch is None:
                break
            try:
                future = pool.submit(_worker_batch, batch)
            except (OSError, BrokenProcessPool) as exc:
                pending.append((batch, None))
                raise BrokenProcessPool(str(exc)) from exc
            pending.append((batch, future))
        if not pending:
            return
        batch, future = pending[0]
        while not future.done():
            _check(cancelled)
            wait((future,), timeout=.2)
        patch, result = future.result()
        _check(cancelled)
        pending.popleft()
        yield len(batch), patch, result


def build_features(features, settings, grids, layouts, extras, counts, warnings,
                   tree_exclusion, protected, forest_mask, cancelled, report, photo_areas=None):
    source = iter(features)
    limit = _worker_limit()
    batch_size = 8
    first = list(islice(source, max(64, limit * batch_size))) if limit > 1 else []
    workers = min(limit, (len(first) + batch_size - 1) // batch_size) if len(first) >= 64 else 1
    source = chain(first, source)
    batches = iter(lambda: list(islice(source, batch_size)), [])
    total = len(features) if hasattr(features, "__len__") else None
    processed = 0
    started = last_report = monotonic()

    def status(finished=False):
        rate = processed / max(.001, monotonic() - started)
        fraction = processed / total if total else 0
        if finished:
            fraction = 1
        label = "Prozess" if workers == 1 else "Prozesse"
        report(fraction, f"Gebäude: {processed:,} Geometrien verarbeitet · {rate:.1f}/s · {workers} {label}")

    def apply(size, result):
        nonlocal processed, last_report
        stats, messages, footprints = result
        counts.update(stats)
        for msg in messages:
            _warn(warnings, msg)
        for rows, cols, mask in footprints:
            tree_exclusion[rows, cols] |= mask
            protected[rows, cols] |= mask
            forest_mask[rows, cols] &= ~mask
            if photo_areas is not None:
                photo_areas[rows, cols][mask] = 0
        processed += size
        if monotonic() - last_report >= 3:
            status()
            last_report = monotonic()

    # Keep only a small queue. Applying in submission order preserves overlap
    # priority even when the roof of the next building finishes first.
    pending = deque()
    if workers > 1:
        _check(cancelled)
        report(0, f"Gebäude mit {workers} Prozessen verarbeiten")
        try:
            with ExitStack() as stack:
                try:
                    pool = _start_pool(stack, workers, settings, grids, layouts)
                except OSError as exc:
                    raise BrokenProcessPool(str(exc)) from exc
                for size, patch, result in _ordered_results(pool, batches, pending, workers, cancelled):
                    extras.merge(patch)
                    apply(size, result)
        except BrokenProcessPool as exc:
            message = f"Gebäude werden mit einem Prozess fortgesetzt: {exc}"
        else:
            status(finished=True)
            return
        workers = 1
        _warn(warnings, message)
        report(processed / total if total else 0, message)

    for batch in chain((batch for batch, _ in pending), batches):
        apply(len(batch), _render(batch, extras, settings, grids, layouts, cancelled))
    if processed:
        status(finished=True)
