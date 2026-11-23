"""Small, deterministic Minecraft Java 1.20.4 Anvil writer.

Only the documented NBT/Anvil disk formats are written; no Minecraft installation,
Java process, FME runtime or proprietary world-conversion package is required.
Block palette indices are internal to GeoCraft, not obsolete numerical game IDs.
"""
from __future__ import annotations

from collections.abc import Mapping
import gzip
import math
import os
import struct
import time
import zlib
from functools import lru_cache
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
    if index >= 255:
        raise ValueError("Die Block-ID 255 ist für unbelegte Detailzellen reserviert.")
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
RAIL_NS = 20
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

KELP_PLANT = _detail_block("kelp_plant", {}, (51, 116, 70))


@lru_cache(maxsize=1024)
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
        import numpy as np
        return struct.pack(">i", len(value)) + np.asarray(value, dtype=">u8").tobytes()
    raise ValueError(f"Unbekannter NBT-Typ: {kind}")


def nbt_bytes(root: dict) -> bytes:
    """Encode an unnamed root compound. Values are (NBT tag type, payload)."""
    return b"\x0a\0\0" + _payload(10, root)


def pack_indices(values, bits: int) -> list[int]:
    """Minecraft >=1.16 packed array: entries never straddle a 64-bit word."""
    per_long = 64 // bits
    import numpy as np
    array = np.asarray(values, dtype=np.uint64).ravel()
    padded = np.zeros(math.ceil(array.size / per_long) * per_long, dtype=np.uint64)
    padded[:array.size] = array
    shifts = np.arange(per_long, dtype=np.uint64) * bits
    return np.bitwise_or.reduce(padded.reshape(-1, per_long) << shifts, axis=1).tolist()


@lru_cache(maxsize=None)
def _block_state(index: int) -> dict:
    name, properties, _ = PALETTE[index]
    state = {"Name": (8, "minecraft:" + name)}
    if properties:
        state["Properties"] = (10, {k: (8, v) for k, v in properties.items()})
    return state


def column_tops(blocks, floor_y):
    import numpy as np
    occupied = blocks != AIR
    highest = floor_y + len(blocks) - np.argmax(occupied[::-1], axis=0)
    return np.where(occupied.any(axis=0), highest, MIN_Y)


def section_palette(data):
    import numpy as np
    flat = data.ravel()
    palette = np.flatnonzero(np.bincount(flat, minlength=1))
    if len(palette) == 1:
        return palette, None
    lookup = np.empty(256, dtype=np.uint8)
    lookup[palette] = np.arange(len(palette), dtype=np.uint8)
    return palette, lookup[flat]


def chunk_bytes(cx: int, cz: int, blocks, floor_y: int) -> bytes:
    """Encode a chunk from uint8 [Y, Z, X] data at a section-aligned floor."""
    import numpy as np

    if blocks.shape[1:] != (16, 16) or floor_y % 16 or blocks.shape[0] % 16:
        raise ValueError("Chunkabmessungen müssen aus vollständigen 16³-Abschnitten bestehen.")
    sections = []
    bottom_section = floor_y // 16
    for sy in range(-4, 20):
        local = sy - bottom_section
        palette, inverse = (AIR,), None
        if 0 <= local < blocks.shape[0] // 16:
            data = blocks[local * 16:(local + 1) * 16]
            palette, inverse = section_palette(data)
        block_states = {"palette": (9, (10, [_block_state(int(b)) for b in palette]))}
        if len(palette) > 1:
            bits = max(4, (len(palette) - 1).bit_length())
            block_states["data"] = (12, pack_indices(inverse, bits))
        sections.append({
            "Y": (1, sy),
            "block_states": (10, block_states),
            "biomes": (10, {"palette": (9, (8, ["minecraft:plains"]))}),
        })
    highest = column_tops(blocks, floor_y)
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
                game_mode: str = "creative", creature_mode="default"):
    """Use an air-only flat generator outside the explicitly generated AOI."""
    from .creatures import validate_settings
    validate_settings(creature_mode)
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
        "hardcore": (1, 0), "Difficulty": (1, int((survival and creature_mode == "default") or creature_mode in ("mixed", "hostile"))), "DifficultyLocked": (1, 0),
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


class ChunkOverlay(Mapping):
    """Store isolated edits sparsely, dense geometry in byte-sized 16³ sections."""
    EMPTY = 255

    def __init__(self):
        self.sparse = {}
        self.sections = {}
        self.count = 0
        self.low_key, self.high_key = 1 << 20, -1

    def __len__(self):
        return self.count

    def __iter__(self):
        if self.sparse is not None:
            yield from self.sparse
        else:
            for section, values in self.sections.items():
                for index, block in enumerate(values):
                    if block != self.EMPTY:
                        yield section * 4096 + index

    def __getitem__(self, key):
        if self.sparse is not None:
            return self.sparse[key]
        block = self.sections[key >> 12][key & 4095]
        if block == self.EMPTY:
            raise KeyError(key)
        return block

    def section(self, index):
        section = self.sections.get(index)
        if section is None:
            section = self.sections[index] = bytearray([self.EMPTY]) * 4096
        return section

    def put(self, key, block):
        if self.sparse is not None and self.count == 512:
            for old, value in self.sparse.items():
                self.section(old >> 12)[old & 4095] = value
            self.sparse = None
        if self.sparse is None:
            section = self.section(key >> 12)
            added = section[key & 4095] == self.EMPTY
            section[key & 4095] = block
        else:
            added = key not in self.sparse
            self.sparse[key] = block
        if added:
            self.count += 1
            self.low_key = min(self.low_key, key)
            self.high_key = max(self.high_key, key)
        return added

    def arrays(self):
        import numpy as np
        if self.sparse is not None:
            return (np.fromiter(self.sparse, np.int32, self.count),
                    np.fromiter(self.sparse.values(), np.uint8, self.count))
        keys, blocks = [], []
        for section, data in self.sections.items():
            values = np.frombuffer(data, np.uint8)
            index = np.flatnonzero(values != self.EMPTY)
            keys.append(index + section * 4096)
            blocks.append(values[index])
        return np.concatenate(keys), np.concatenate(blocks)


class VoxelExtras:
    """Sparse above-ground geometry, grouped into chunks with bounded totals."""
    def __init__(self, width: int, height: int, max_blocks: int | None = None):
        self.width, self.height = width, height
        self.x0, self.z0 = -(width // 2), -(height // 2)
        self.chunks: dict[tuple[int, int], ChunkOverlay] = {}
        self.count = 0
        self.max_blocks = max_blocks
        self.clipped_vertical = 0
        self.overflow_low, self.overflow_high = MAX_Y, MIN_Y

    def record_vertical_overflow(self, y):
        self.clipped_vertical += 1
        self.overflow_low = min(self.overflow_low, y)
        self.overflow_high = max(self.overflow_high, y)

    def set(self, x: int, y: int, z: int, block: int):
        x, y, z = int(x), int(y), int(z)
        if not (self.x0 <= x < self.x0 + self.width and self.z0 <= z < self.z0 + self.height):
            return
        if not (MIN_Y <= y <= MAX_Y):
            self.record_vertical_overflow(y)
            return
        key = ((y - MIN_Y) << 8) | ((z & 15) << 4) | (x & 15)
        position = (x // 16, z // 16)
        chunk = self.chunks.get(position)
        if chunk is None:
            chunk = self.chunks[position] = ChunkOverlay()
        block = int(block)
        if not 0 <= block < min(ChunkOverlay.EMPTY, len(PALETTE)):
            raise ValueError(f"Ungültige Block-ID {block}.")
        if self.max_blocks is not None and self.count >= self.max_blocks and key not in chunk:
            raise ValueError("Zu viele Detailblöcke. Bitte Gebiet verkleinern oder Blockgröße erhöhen.")
        self.count += chunk.put(key, block)

    def merge(self, patch):
        """Consume an independently rendered overlay. Later writes include air."""
        if (self.width, self.height) != (patch.width, patch.height):
            raise ValueError("Detailraster haben unterschiedliche Abmessungen.")
        for position, incoming in patch.chunks.items():
            current = self.chunks.get(position)
            if self.max_blocks is not None and self.count + incoming.count > self.max_blocks:
                cx, cz = position
                for key, block in zip(*incoming.arrays()):
                    self.set(cx * 16 + (key & 15), MIN_Y + (key >> 8),
                             cz * 16 + ((key >> 4) & 15), block)
            elif current is None:
                self.chunks[position] = incoming
                self.count += incoming.count
            else:
                before = current.count
                if incoming.sparse is not None:
                    items = incoming.sparse.items()
                else:
                    keys, values = incoming.arrays()
                    items = zip(keys.tolist(), values.tolist())
                for key, block in items:
                    current.put(key, block)
                self.count += current.count - before
        self.clipped_vertical += patch.clipped_vertical
        self.overflow_low = min(self.overflow_low, patch.overflow_low)
        self.overflow_high = max(self.overflow_high, patch.overflow_high)


def write_world(world_dir: Path, name: str, heights, surfaces, extras: VoxelExtras,
                terrain_depth: int = 10, progress=None, cancelled=None, detail=None,
                game_mode: str = "creative") -> dict:
    """Stream one chunk at a time instead of allocating a full 3-D world."""
    from .export import export_worlds
    java, _ = export_worlds(world_dir, None, name, heights, surfaces, extras, terrain_depth,
                            detail, game_mode, progress, cancelled)
    return java
