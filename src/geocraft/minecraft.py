"""Small, deterministic Minecraft Java 1.20.4 Anvil writer.

Only the documented NBT/Anvil disk formats are written; no Minecraft installation,
Java process, FME runtime or proprietary world-conversion package is required.
Block palette indices are internal to GeoCraft, not obsolete numerical game IDs.
"""
from __future__ import annotations

import gzip
import math
import os
import struct
import time
import zlib
from pathlib import Path

DATA_VERSION = 3700
GAME_VERSION = "1.20.4"
MIN_Y, MAX_Y = -64, 319

# name, properties, preview RGB. Properties avoid decaying trees/flowing sources.
PALETTE = [
    ("air", {}, (224, 234, 241)),
    ("grass_block", {"snowy": "false"}, (111, 151, 74)),
    ("dirt", {}, (136, 101, 70)),
    ("stone", {}, (135, 140, 141)),
    ("cobblestone", {}, (112, 119, 121)),
    ("water", {"level": "0"}, (65, 136, 174)),
    ("oak_log", {"axis": "y"}, (107, 83, 51)),
    ("oak_leaves", {"distance": "1", "persistent": "true", "waterlogged": "false"}, (67, 112, 56)),
    ("spruce_log", {"axis": "y"}, (77, 58, 37)),
    ("spruce_leaves", {"distance": "1", "persistent": "true", "waterlogged": "false"}, (57, 87, 62)),
    ("dirt_path", {}, (161, 141, 81)),
    ("bedrock", {}, (69, 73, 74)),
    ("stone_bricks", {}, (135, 139, 137)),
    ("coarse_dirt", {}, (125, 100, 69)),
    ("bricks", {}, (155, 88, 67)),
    ("white_stained_glass", {}, (189, 213, 217)),
    ("snow_block", {}, (231, 239, 241)),
    ("ice", {}, (151, 193, 219)),
    ("spruce_planks", {}, (111, 83, 48)),
    ("gray_concrete", {}, (77, 83, 85)),
    ("rail", {"shape": "north_south", "waterlogged": "false"}, (138, 127, 107)),
    ("sand", {}, (215, 202, 145)),
    ("white_concrete", {}, (210, 211, 207)),
    ("red_terracotta", {}, (144, 75, 58)),
    ("granite", {}, (150, 104, 89)),
    ("polished_andesite", {}, (136, 139, 133)),
]
AIR, GRASS, DIRT, STONE, COBBLE, WATER, OAK_LOG, OAK_LEAVES = range(8)
SPRUCE_LOG, SPRUCE_LEAVES, DIRT_PATH, BEDROCK, STONE_BRICKS = range(8, 13)
COARSE_DIRT, BRICKS, GLASS, SNOW, ICE, SPRUCE_PLANKS = range(13, 19)

from .palette import register_photo_palettes

PHOTO_PALETTES = register_photo_palettes(PALETTE)

# Semantic forest/rail-bed materials are not automatic photo candidates.
PODZOL = len(PALETTE)
PALETTE.append(("podzol", {"snowy": "false"}, (109, 78, 44)))
GRAVEL = len(PALETTE)
PALETTE.append(("gravel", {}, (132, 126, 126)))

# Adventure details are deliberately appended after the stable photo palette:
# existing material indices and orthophoto classification stay unchanged.
def _detail_block(name, properties, rgb):
    index = len(PALETTE)
    if index >= 256:
        raise ValueError("Die Minecraft-Palette überschreitet das uint8-Limit.")
    PALETTE.append((name, properties, rgb))
    return index


FERN = _detail_block("fern", {}, (64, 116, 53))
SHORT_GRASS = _detail_block("short_grass", {}, (101, 148, 75))
AZALEA = _detail_block("azalea", {}, (82, 136, 63))
FLOWERING_AZALEA = _detail_block("flowering_azalea", {}, (128, 142, 86))
BROWN_MUSHROOM = _detail_block("brown_mushroom", {}, (133, 99, 71))
RED_MUSHROOM = _detail_block("red_mushroom", {}, (175, 49, 47))
SEAGRASS = _detail_block("seagrass", {}, (54, 118, 94))
KELP = _detail_block("kelp", {"age": "20"}, (51, 116, 70))
SEA_LANTERN = _detail_block("sea_lantern", {}, (156, 214, 197))
GLOWSTONE = _detail_block("glowstone", {}, (219, 174, 102))
AMETHYST = _detail_block("amethyst_block", {}, (142, 102, 182))
BOOKSHELF = _detail_block("bookshelf", {}, (143, 102, 62))
JUNGLE_LOG = _detail_block("jungle_log", {"axis": "y"}, (110, 87, 57))
JUNGLE_LEAVES = _detail_block("jungle_leaves",
    {"distance": "1", "persistent": "true", "waterlogged": "false"}, (60, 116, 48))
BIRCH_LOG = _detail_block("birch_log", {"axis": "y"}, (201, 197, 171))
BIRCH_LEAVES = _detail_block("birch_leaves",
    {"distance": "1", "persistent": "true", "waterlogged": "false"}, (105, 147, 67))
RAIL_EW = _detail_block("rail", {"shape": "east_west", "waterlogged": "false"}, (138, 127, 107))
COAL_ORE = _detail_block("coal_ore", {}, (91, 90, 88))
IRON_ORE = _detail_block("iron_ore", {}, (149, 125, 107))
COPPER_ORE = _detail_block("copper_ore", {}, (161, 116, 99))
GOLD_ORE = _detail_block("gold_ore", {}, (170, 151, 91))
DIAMOND_ORE = _detail_block("diamond_ore", {}, (91, 167, 167))
REDSTONE_ORE = _detail_block("redstone_ore", {"lit": "false"}, (154, 89, 86))
LAPIS_ORE = _detail_block("lapis_ore", {}, (78, 105, 147))
DEEPSLATE_IRON_ORE = _detail_block("deepslate_iron_ore", {}, (110, 100, 97))
DEEPSLATE_DIAMOND_ORE = _detail_block("deepslate_diamond_ore", {}, (81, 128, 138))

def _s(value: str) -> bytes:
    # NBT uses modified UTF-8 (Java DataInput.readUTF), including surrogate pairs.
    units = value.encode("utf-16-be", errors="surrogatepass")
    out = bytearray()
    for i in range(0, len(units), 2):
        c = (units[i] << 8) | units[i + 1]
        if 0 < c < 128:
            out.append(c)
        elif c < 2048:
            out.extend((0xC0 | (c >> 6), 0x80 | (c & 63)))
        else:
            out.extend((0xE0 | (c >> 12), 0x80 | ((c >> 6) & 63), 0x80 | (c & 63)))
    if len(out) > 65535:
        raise ValueError("NBT-Zeichenkette ist zu lang.")
    return struct.pack(">H", len(out)) + out


def _payload(kind: int, value) -> bytes:
    if kind == 1:
        return struct.pack(">b", int(value))
    if kind == 2:
        return struct.pack(">h", int(value))
    if kind == 3:
        return struct.pack(">i", int(value))
    if kind == 4:
        return struct.pack(">q", int(value))
    if kind == 5:
        return struct.pack(">f", float(value))
    if kind == 6:
        return struct.pack(">d", float(value))
    if kind == 7:
        return struct.pack(">i", len(value)) + bytes(value)
    if kind == 8:
        return _s(str(value))
    if kind == 9:
        subtype, values = value
        return bytes([subtype]) + struct.pack(">i", len(values)) + b"".join(_payload(subtype, v) for v in values)
    if kind == 10:
        return b"".join(bytes([t]) + _s(k) + _payload(t, v) for k, (t, v) in value.items()) + b"\0"
    if kind == 11:
        return struct.pack(">i", len(value)) + b"".join(struct.pack(">i", int(v)) for v in value)
    if kind == 12:
        return struct.pack(">i", len(value)) + b"".join(struct.pack(">Q", int(v) & ((1 << 64) - 1)) for v in value)
    raise ValueError(f"Unbekannter NBT-Typ: {kind}")


def nbt_bytes(root: dict) -> bytes:
    """Encode an unnamed root compound. Values are (NBT tag type, payload)."""
    return b"\x0a\0\0" + _payload(10, root)


def pack_indices(values, bits: int) -> list[int]:
    """Minecraft >=1.16 packed array: entries never straddle a 64-bit word."""
    per_long = 64 // bits
    result = []
    for start in range(0, len(values), per_long):
        word = 0
        for j, value in enumerate(values[start:start + per_long]):
            word |= int(value) << (j * bits)
        result.append(word)
    return result


def _block_state(index: int) -> dict:
    name, properties, _ = PALETTE[index]
    state = {"Name": (8, "minecraft:" + name)}
    if properties:
        state["Properties"] = (10, {k: (8, v) for k, v in properties.items()})
    return state


def chunk_bytes(cx: int, cz: int, blocks, floor_y: int) -> bytes:
    """Encode a chunk from uint8 [Y, Z, X] data at a section-aligned floor."""
    import numpy as np

    if blocks.shape[1:] != (16, 16) or floor_y % 16 or blocks.shape[0] % 16:
        raise ValueError("Chunkabmessungen müssen aus vollständigen 16³-Abschnitten bestehen.")
    sections = []
    bottom_section = floor_y // 16
    highest = np.full((16, 16), MIN_Y, dtype=np.int32)
    for sy in range(-4, 20):
        local = sy - bottom_section
        if 0 <= local < blocks.shape[0] // 16:
            data = blocks[local * 16:(local + 1) * 16]
        else:
            data = np.zeros((16, 16, 16), dtype=np.uint8)
        palette, inverse = np.unique(data.reshape(-1), return_inverse=True)
        block_states = {"palette": (9, (10, [_block_state(int(b)) for b in palette]))}
        if len(palette) > 1:
            bits = max(4, (len(palette) - 1).bit_length())
            block_states["data"] = (12, pack_indices(inverse, bits))
        sections.append({
            "Y": (1, sy),
            "block_states": (10, block_states),
            "biomes": (10, {"palette": (9, (8, ["minecraft:plains"]))}),
        })
        for iy in range(16):
            occupied = data[iy] != AIR
            highest[occupied] = sy * 16 + iy + 1
    heightmap = pack_indices((highest - MIN_Y).reshape(-1), 9)
    return nbt_bytes({
        "DataVersion": (3, DATA_VERSION), "xPos": (3, cx), "zPos": (3, cz),
        "yPos": (3, -4), "Status": (8, "minecraft:full"),
        "LastUpdate": (4, 0), "InhabitedTime": (4, 0), "isLightOn": (1, 0),
        "sections": (9, (10, sections)),
        "Heightmaps": (10, {"WORLD_SURFACE": (12, heightmap), "MOTION_BLOCKING": (12, heightmap)}),
        "block_entities": (9, (10, [])), "block_ticks": (9, (10, [])),
        "fluid_ticks": (9, (10, [])),
        "PostProcessing": (9, (9, [(2, []) for _ in range(24)])),
        "structures": (10, {"starts": (10, {}), "References": (10, {})}),
    })


class RegionWriter:
    """Append compressed chunks and commit the 8 KiB region header on close."""
    def __init__(self, path: Path):
        self.path = path
        path.parent.mkdir(parents=True, exist_ok=True)
        self.file = path.open("w+b")
        self.file.write(bytes(8192))
        self.locations = bytearray(4096)
        self.timestamps = bytearray(4096)
        self.sector = 2

    def add(self, cx: int, cz: int, raw: bytes):
        compressed = zlib.compress(raw, 6)
        record = struct.pack(">I", len(compressed) + 1) + b"\x02" + compressed
        nsectors = math.ceil(len(record) / 4096)
        if nsectors > 255:
            raise ValueError("Chunk ist zu groß für das Anvil-Regionformat.")
        i = ((cx & 31) + (cz & 31) * 32) * 4
        self.locations[i:i + 4] = self.sector.to_bytes(3, "big") + bytes([nsectors])
        self.timestamps[i:i + 4] = struct.pack(">I", int(time.time()))
        self.file.write(record)
        self.file.write(bytes(nsectors * 4096 - len(record)))
        self.sector += nsectors

    def close(self):
        if not self.file.closed:
            self.file.seek(0)
            self.file.write(self.locations + self.timestamps)
            self.file.flush()
            os.fsync(self.file.fileno())
            self.file.close()


def write_level(path: Path, name: str, spawn: tuple[int, int, int],
                game_mode: str = "creative"):
    """Use an air-only flat generator outside the explicitly generated AOI."""
    if game_mode not in ("creative", "survival"):
        raise ValueError("Unbekannter Minecraft-Spielmodus.")
    survival = game_mode == "survival"
    dimensions = {
        "minecraft:overworld": (10, {
            "type": (8, "minecraft:overworld"),
            "generator": (10, {
                "type": (8, "minecraft:flat"),
                "settings": (10, {
                    "biome": (8, "minecraft:plains"), "lakes": (1, 0), "features": (1, 0),
                    "layers": (9, (10, [{"height": (3, 1), "block": (8, "minecraft:air")}])),
                    "structure_overrides": (9, (8, [])),
                }),
            }),
        }),
    }
    for dimension, noise, biome in [
        ("the_nether", "nether", "nether"), ("the_end", "end", "the_end")
    ]:
        biome_source = {"type": (8, "minecraft:the_end")} if biome == "the_end" else {
            "type": (8, "minecraft:multi_noise"), "preset": (8, "minecraft:nether")}
        dimensions["minecraft:" + dimension] = (10, {
            "type": (8, "minecraft:" + dimension),
            "generator": (10, {"type": (8, "minecraft:noise"),
                "settings": (8, "minecraft:" + noise), "biome_source": (10, biome_source)}),
        })
    data = {
        "DataVersion": (3, DATA_VERSION), "version": (3, 19133),
        "Version": (10, {"Id": (3, DATA_VERSION), "Name": (8, GAME_VERSION),
            "Series": (8, "main"), "Snapshot": (1, 0)}),
        "LevelName": (8, name), "LastPlayed": (4, int(time.time() * 1000)),
        "Time": (4, 6000), "DayTime": (4, 6000), "GameType": (3, 0 if survival else 1),
        "hardcore": (1, 0), "Difficulty": (1, 1 if survival else 0), "DifficultyLocked": (1, 0),
        "allowCommands": (1, 0 if survival else 1), "initialized": (1, 1),
        "SpawnX": (3, spawn[0]), "SpawnY": (3, spawn[1]), "SpawnZ": (3, spawn[2]),
        "SpawnAngle": (5, 0), "raining": (1, 0), "thundering": (1, 0),
        "rainTime": (3, 0), "thunderTime": (3, 0), "clearWeatherTime": (3, 1200000),
        "WasModded": (1, 0), "ServerBrands": (9, (8, ["vanilla"])),
        "GameRules": (10, {k: (8, v) for k, v in {
            "doDaylightCycle": "true" if survival else "false",
            "doWeatherCycle": "true" if survival else "false",
            "doMobSpawning": "true" if survival else "false",
            "doFireTick": "false", "randomTickSpeed": "3" if survival else "0",
            "spawnRadius": "0", "keepInventory": "false" if survival else "true",
        }.items()}),
        "WorldGenSettings": (10, {"seed": (4, 0), "generate_features": (1, 0),
            "bonus_chest": (1, 0), "dimensions": (10, dimensions)}),
        "DataPacks": (10, {"Enabled": (9, (8, ["vanilla"])), "Disabled": (9, (8, []))}),
    }
    with gzip.open(path / "level.dat", "wb") as handle:
        handle.write(nbt_bytes({"Data": (10, data)}))


class VoxelExtras:
    """Sparse above-ground geometry, grouped into chunks with bounded totals."""
    def __init__(self, width: int, height: int, max_blocks: int = 12_000_000):
        self.width, self.height = width, height
        self.x0, self.z0 = -(width // 2), -(height // 2)
        self.chunks: dict[tuple[int, int], dict[int, int]] = {}
        self.count = 0
        self.max_blocks = max_blocks
        self.clipped_vertical = 0

    def set(self, x: int, y: int, z: int, block: int):
        x, y, z = int(x), int(y), int(z)
        if not (self.x0 <= x < self.x0 + self.width and self.z0 <= z < self.z0 + self.height):
            return
        if not (MIN_Y <= y <= MAX_Y):
            self.clipped_vertical += 1
            return
        key = ((y - MIN_Y) << 8) | ((z & 15) << 4) | (x & 15)
        chunk = self.chunks.setdefault((x // 16, z // 16), {})
        if key not in chunk:
            self.count += 1
            if self.count > self.max_blocks:
                raise ValueError("Zu viele Detailblöcke. Bitte Gebiet verkleinern oder Blockgröße erhöhen.")
        chunk[key] = int(block)


def write_world(world_dir: Path, name: str, heights, surfaces, extras: VoxelExtras,
                terrain_depth: int = 10, progress=None, cancelled=None, detail=None,
                game_mode: str = "creative") -> dict:
    """Stream one chunk at a time instead of allocating a full 3-D world."""
    import numpy as np

    world_dir.mkdir(parents=True, exist_ok=True)
    ny, nx = heights.shape
    x0, z0 = extras.x0, extras.z0
    from .worldgen import fill_chunk, world_floor
    floor = world_floor(heights, surfaces, terrain_depth, detail)
    section_floor = (floor // 16) * 16
    ymax = min(MAX_Y, max(int(heights.max()) + 8, max(
        ((k >> 8) + MIN_Y for chunk in extras.chunks.values() for k in chunk), default=floor)))
    section_ceil = min(320, ((ymax // 16) + 1) * 16)
    regions = {}
    cx_values = range(x0 // 16, (x0 + nx - 1) // 16 + 1)
    cz_values = range(z0 // 16, (z0 + ny - 1) // 16 + 1)
    count, total = 0, len(cx_values) * len(cz_values)
    try:
        for cz in cz_values:
            for cx in cx_values:
                if cancelled and cancelled():
                    raise InterruptedError("Verarbeitung abgebrochen.")
                blocks = fill_chunk(cx, cz, heights, surfaces, extras, floor,
                                    section_floor, section_ceil, detail)
                region_key = (cx // 32, cz // 32)
                if region_key not in regions:
                    regions[region_key] = RegionWriter(world_dir / "region" / f"r.{region_key[0]}.{region_key[1]}.mca")
                regions[region_key].add(cx, cz, chunk_bytes(cx, cz, blocks, section_floor))
                count += 1
                if progress and (count % 8 == 0 or count == total):
                    progress(count / total, f"Minecraft-Chunks: {count:,} / {total:,}")
    finally:
        for region in regions.values():
            region.close()
    # Check the actual top block, including roofs, before selecting a safe spawn.
    # Two clear air blocks must remain within the world; never clamp into a roof.
    tops = heights.copy()
    for (cx, cz), chunk in extras.chunks.items():
        for key, block in chunk.items():
            if block == AIR:
                continue
            ix = cx * 16 + (key & 15) - x0
            iz = cz * 16 + ((key >> 4) & 15) - z0
            if 0 <= ix < nx and 0 <= iz < ny:
                tops[iz, ix] = max(int(tops[iz, ix]), (key >> 8) + MIN_Y)
    # Prefer an unobstructed terrain column over a tree crown or rooftop.
    safe = np.argwhere((surfaces != WATER) & (tops == heights) & (tops <= MAX_Y - 3))
    if not len(safe):
        safe = np.argwhere((surfaces != WATER) & (tops <= MAX_Y - 3))
    if not len(safe):
        safe = np.argwhere(tops <= MAX_Y - 3)
    if not len(safe):
        raise ValueError("Kein sicherer Startpunkt mit zwei freien Luftblöcken. Bitte Höhenfaktor verringern.")
    distances = (safe[:, 0] - ny // 2) ** 2 + (safe[:, 1] - nx // 2) ** 2
    sz, sx = map(int, safe[int(distances.argmin())])
    wx, wz = x0 + sx, z0 + sz
    spawn = (wx, int(tops[sz, sx]) + 2, wz)
    write_level(world_dir, name, spawn, game_mode=game_mode)
    return {"chunks": count, "regions": len(regions), "spawn": list(spawn),
            "data_version": DATA_VERSION, "minecraft_version": GAME_VERSION, "game_mode": game_mode,
            "floor_y": floor, "ceiling_y": section_ceil - 1}
