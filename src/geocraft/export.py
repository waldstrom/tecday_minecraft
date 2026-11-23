"""Stream the same terrain, structures and vegetation to each requested edition."""
from collections import Counter
from contextlib import ExitStack
from pathlib import Path

import numpy as np

from . import bedrock, minecraft, worldgen
from .minecraft import MAX_Y, MIN_Y


def export_worlds(java_dir, bedrock_dir, name, heights, surfaces, extras, terrain_depth,
                  detail, game_mode, progress=None, cancelled=None, spawn=None, *, creature_mode="default", creature_density=2., seed=7139):
    from .creatures import populate, java_entities, bedrock_records, validate_settings
    creature_density = validate_settings(creature_mode, creature_density)
    heights, surfaces = np.asarray(heights), np.asarray(surfaces)
    if heights.ndim != 2 or not heights.size or heights.shape != surfaces.shape:
        raise ValueError("Höhen- und Materialraster müssen dieselbe zweidimensionale Form besitzen.")
    if heights.shape != (extras.height, extras.width):
        raise ValueError("Detailblöcke passen nicht zur Rastergröße.")
    if not np.isfinite(heights).all() or heights.min() < MIN_Y or heights.max() > MAX_Y:
        raise ValueError("Minecraft-Höhen liegen außerhalb -64…319.")
    if surfaces.min() < 0 or surfaces.max() >= len(minecraft.PALETTE):
        raise ValueError("Ungültige Block-ID im Materialraster.")
    bedrock._check(cancelled)
    if bedrock_dir is not None:
        bedrock_dir = Path(bedrock_dir)
        if bedrock_dir.exists() and any(bedrock_dir.iterdir()):
            raise ValueError("Bedrock-Zielordner muss leer sein.")
        bedrock_dir.mkdir(parents=True, exist_ok=True)
    if java_dir is not None:
        java_dir = Path(java_dir)
        java_dir.mkdir(parents=True, exist_ok=True)
    spawn = tuple(spawn) if spawn is not None else bedrock._spawn(heights, surfaces, extras)
    if len(spawn) != 3 or not MIN_Y <= spawn[1] <= MAX_Y:
        raise ValueError("Ungültiger Minecraft-Startpunkt.")
    ny, nx = heights.shape
    floor = worldgen.world_floor(heights, surfaces, terrain_depth, detail)
    x0, z0 = extras.x0, extras.z0
    cxs = range(x0 // 16, (x0 + nx - 1) // 16 + 1)
    czs = range(z0 // 16, (z0 + ny - 1) // 16 + 1)
    total = len(cxs) * len(czs)
    regions, count, ceiling = {}, 0, MIN_Y
    entity_regions, species = {}, Counter()
    with ExitStack() as stack:
        if bedrock_dir:
            db = bedrock.LevelDBJournal(bedrock_dir / "db")
            stack.callback(db.log.close)
        for cz in czs:
            z = cz * 16 - z0
            for cx in cxs:
                bedrock._check(cancelled)
                x = cx * 16 - x0
                window = np.s_[max(0, z):min(ny, z + 16), max(0, x):min(nx, x + 16)]
                bottom = floor if detail is None or detail.floors is None else int(detail.floors[window].min())
                top = int(heights[window].max()) + 1  # space for ground vegetation in both editions
                overlay = extras.chunks.get((cx, cz))
                if overlay:
                    bottom = min(bottom, (overlay.low_key >> 8) + MIN_Y)
                    top = max(top, (overlay.high_key >> 8) + MIN_Y)
                if creature_mode != "default":
                    top += 2  # Include standing room above roofs and section-edge terrain.
                y0, y1 = bottom // 16 * 16, min(MAX_Y + 1, (top // 16 + 1) * 16)
                ceiling = max(ceiling, y1 - 1)
                blocks = worldgen.fill_chunk(cx, cz, heights, surfaces, extras, floor, y0, y1, detail)
                if creature_mode != "default":
                    mobs = populate(cx, cz, blocks, y0, heights, extras, spawn, seed, creature_mode, creature_density)
                    species.update(mob.species for mob in mobs)
                    if mobs and java_dir:
                        region = (cx // 32, cz // 32)
                        if region not in entity_regions:
                            path = java_dir / "entities" / f"r.{region[0]}.{region[1]}.mca"
                            entity_regions[region] = minecraft.RegionWriter(path)
                            stack.callback(entity_regions[region].close)
                        entity_regions[region].add(cx, cz, java_entities(cx, cz, mobs, seed))
                    if mobs and bedrock_dir:
                        db.put_batch(bedrock_records(cx, cz, mobs))
                if java_dir:
                    region = (cx // 32, cz // 32)
                    if region not in regions:
                        path = java_dir / "region" / f"r.{region[0]}.{region[1]}.mca"
                        regions[region] = minecraft.RegionWriter(path)
                        stack.callback(regions[region].close)
                    regions[region].add(cx, cz, minecraft.chunk_bytes(cx, cz, blocks, y0))
                if bedrock_dir:
                    bedrock.write_chunk(db, cx, cz, blocks, y0)
                count += 1
                if progress and (count % max(8, total // 250) == 0 or count == total):
                    progress(count / total, f"Minecraft-Chunks: {count:,} / {total:,}")
        bedrock._check(cancelled)
        if bedrock_dir:
            db.close()
    java = bed = None
    if java_dir:
        minecraft.write_level(java_dir, name, spawn, game_mode, creature_mode)
        java = dict(chunks=count, regions=len(regions), spawn=list(spawn), floor_y=floor,
                    ceiling_y=ceiling, data_version=minecraft.DATA_VERSION,
                    minecraft_version=minecraft.GAME_VERSION, game_mode=game_mode)
    if bedrock_dir:
        bedrock.write_bedrock_level(bedrock_dir, name, spawn, game_mode, creature_mode)
        bed = bedrock.world_metadata(count, db.sequence, spawn, floor, ceiling, game_mode)
    for metadata in (java, bed):
        if metadata is not None:
            metadata["creatures"] = dict(species)
            metadata["creature_mode"] = creature_mode
            metadata["creature_density_per_chunk"] = creature_density
    return java, bed
