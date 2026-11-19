"""Minecraft Bedrock 1.20.50 world writer, with no native runtime dependency.

The database is a real LevelDB manifest plus checksummed write-ahead log, not
Java Anvil data renamed .mcworld. Uncompressed journals are part of standard
LevelDB and of the Mojang variant; the game can replay/compact them on import.
Only GeoCraft's explicit vanilla block palette is supported. Disk subchunks use
v9, signed section Y and persistent little-endian NBT palettes, never runtime IDs.

Format references (consulted, implementation written independently):
https://github.com/google/leveldb/blob/main/doc/log_format.md
https://github.com/google/leveldb/blob/main/db/version_edit.cc
https://learn.microsoft.com/en-us/minecraft/creator/documents/actorstorage
https://github.com/Mojang/minecraft-creator-tools/blob/main/app/src/minecraft/WorldLevelDat.ts
https://github.com/Mojang/bedrock-samples/blob/v1.20.50.3/metadata/vanilladata_modules/mojang-blocks.json
https://github.com/pmmp/PocketMine-MP/blob/stable/src/world/format/io/leveldb/LevelDB.php
"""
from __future__ import annotations

import json
import math
import os
import struct
import time
import zipfile
from functools import lru_cache
from pathlib import Path

from .minecraft import AIR, BEDROCK, DIRT, MIN_Y, MAX_Y, PALETTE, STONE, WATER, VoxelExtras

BEDROCK_TARGET = "1.20.50"
BLOCK_STATE_VERSION = 18100737  # 1.20.50.1, separate from chunk/storage versions.
CHUNK_VERSION = 40
SUBCHUNK_VERSION = 9
STORAGE_VERSION = 10
LOG_BLOCK_SIZE = 32768


def _check(cancelled):
    if cancelled and cancelled():
        raise InterruptedError("Bedrock-Export abgebrochen.")


def _string(value: str) -> bytes:
    encoded = value.encode("utf-8")
    if len(encoded) > 65535:
        raise ValueError("Bedrock-NBT-Zeichenkette ist zu lang.")
    return struct.pack("<H", len(encoded)) + encoded


def _nbt_payload(kind: int, value) -> bytes:
    if kind in (1, 2, 3, 4, 5, 6):
        return struct.pack({1: "<b", 2: "<h", 3: "<i", 4: "<q", 5: "<f", 6: "<d"}[kind], value)
    if kind == 7:
        return struct.pack("<i", len(value)) + bytes(value)
    if kind == 8:
        return _string(str(value))
    if kind == 9:
        subtype, items = value
        return bytes([subtype]) + struct.pack("<i", len(items)) + b"".join(_nbt_payload(subtype, item) for item in items)
    if kind == 10:
        return b"".join(bytes([typ]) + _string(name) + _nbt_payload(typ, val)
                        for name, (typ, val) in value.items()) + b"\x00"
    if kind in (11, 12):
        fmt = "<i" if kind == 11 else "<q"
        return struct.pack("<i", len(value)) + b"".join(struct.pack(fmt, v) for v in value)
    raise ValueError(f"Unbekannter Bedrock-NBT-Typ {kind}.")


def little_endian_nbt(root: dict) -> bytes:
    return b"\x0a\x00\x00" + _nbt_payload(10, root)


# Names and typed states below are verified against Mojang's pinned 1.20.50
# metadata. Most full blocks are already flattened at this version; leaves,
# dirt, sandstone and stone bricks still need Bedrock-specific states.
_ALIASES = {
    "grass_block": ("grass", {}),
    "dirt_path": ("grass_path", {}),
    "bricks": ("brick_block", {}),
    "snow_block": ("snow", {}),
    "terracotta": ("hardened_clay", {}),
    "rooted_dirt": ("dirt_with_roots", {}),
    "dirt": ("dirt", {"dirt_type": (8, "normal")}),
    "coarse_dirt": ("dirt", {"dirt_type": (8, "coarse")}),
    "stone_bricks": ("stonebrick", {"stone_brick_type": (8, "default")}),
    "mossy_stone_bricks": ("stonebrick", {"stone_brick_type": (8, "mossy")}),
    "sandstone": ("sandstone", {"sand_stone_type": (8, "default")}),
    "smooth_sandstone": ("sandstone", {"sand_stone_type": (8, "smooth")}),
    "red_sandstone": ("red_sandstone", {"sand_stone_type": (8, "default")}),
    "sand": ("sand", {"sand_type": (8, "normal")}),
    "bedrock": ("bedrock", {"infiniburn_bit": (1, 0)}),
    "deepslate": ("deepslate", {"pillar_axis": (8, "y")}),
    "water": ("water", {"liquid_depth": (3, 0)}),
    "rail": ("rail", {"rail_direction": (3, 0)}),
    "oak_log": ("oak_log", {"pillar_axis": (8, "y")}),
    "spruce_log": ("spruce_log", {"pillar_axis": (8, "y")}),
    "birch_log": ("birch_log", {"pillar_axis": (8, "y")}),
    "jungle_log": ("jungle_log", {"pillar_axis": (8, "y")}),
    "oak_leaves": ("leaves", {"old_leaf_type": (8, "oak"), "persistent_bit": (1, 1), "update_bit": (1, 0)}),
    "spruce_leaves": ("leaves", {"old_leaf_type": (8, "spruce"), "persistent_bit": (1, 1), "update_bit": (1, 0)}),
    "birch_leaves": ("leaves", {"old_leaf_type": (8, "birch"), "persistent_bit": (1, 1), "update_bit": (1, 0)}),
    "jungle_leaves": ("leaves", {"old_leaf_type": (8, "jungle"), "persistent_bit": (1, 1), "update_bit": (1, 0)}),
    "fern": ("tallgrass", {"tall_grass_type": (8, "fern")}),
    "short_grass": ("tallgrass", {"tall_grass_type": (8, "default")}),
    "seagrass": ("seagrass", {"sea_grass_type": (8, "default")}),
    "kelp": ("kelp", {"kelp_age": (3, 20)}),
}
_SIMPLE_BLOCKS = {
    "air", "stone", "cobblestone", "white_stained_glass", "ice", "granite", "polished_andesite",
    "mud", "packed_mud", "moss_block", "mossy_cobblestone", "andesite", "diorite", "calcite", "tuff",
    "polished_deepslate", "blackstone", "smooth_basalt", "dripstone_block", "clay", "gravel", "podzol",
    "azalea", "flowering_azalea", "brown_mushroom", "red_mushroom",
    "sea_lantern", "glowstone", "amethyst_block", "bookshelf",
    "coal_ore", "iron_ore", "copper_ore", "gold_ore", "diamond_ore",
    "redstone_ore", "lapis_ore", "deepslate_iron_ore", "deepslate_diamond_ore",
    "oak_planks", "spruce_planks", "birch_planks", "jungle_planks", "acacia_planks", "dark_oak_planks",
    "mangrove_planks", "cherry_planks",
}
_COLORS = ("white", "orange", "magenta", "light_blue", "yellow", "lime", "pink", "gray", "light_gray",
           "cyan", "purple", "blue", "brown", "green", "red", "black")
_SIMPLE_BLOCKS.update(f"{color}_{family}" for color in _COLORS for family in ("concrete", "terracotta", "wool"))


def bedrock_block_state(index: int) -> dict:
    """Convert one explicitly supported GeoCraft material to a persistent state."""
    name, properties, _ = PALETTE[int(index)]
    if name in _ALIASES:
        target, original_states = _ALIASES[name]
        states = dict(original_states)
        if name.endswith("_log"):
            axis = properties.get("axis", "y")
            if axis not in ("x", "y", "z"):
                raise ValueError(f"Ungültige Holzachse: {axis}")
            states["pillar_axis"] = (8, axis)
        if name == "rail":
            shape = properties.get("shape", "north_south")
            directions = {"north_south": 0, "east_west": 1, "ascending_east": 2,
                          "ascending_west": 3, "ascending_north": 4, "ascending_south": 5,
                          "south_east": 6, "south_west": 7, "north_west": 8, "north_east": 9}
            if shape not in directions:
                raise ValueError(f"Unbekannte Gleisform: {shape}")
            states["rail_direction"] = (3, directions[shape])
    elif name in _SIMPLE_BLOCKS:
        target, states = name, {}
    else:
        raise ValueError(f"Block {name} hat keine geprüfte Bedrock-Zuordnung. Export nicht als erfolgreich markiert.")
    return {"name": (8, "minecraft:" + target), "states": (10, states), "version": (3, BLOCK_STATE_VERSION)}


@lru_cache(maxsize=256)
def _block_nbt(index):
    return little_endian_nbt(bedrock_block_state(index))


def _varint(value: int) -> bytes:
    if value < 0:
        raise ValueError("LevelDB-Varint muss positiv sein.")
    result = bytearray()
    while value >= 128:
        result.append((value & 127) | 128)
        value >>= 7
    result.append(value)
    return bytes(result)


def _length_prefixed(value: bytes) -> bytes:
    return _varint(len(value)) + value


def _crc_table():
    table = []
    for value in range(256):
        for _ in range(8):
            value = (value >> 1) ^ (0x82F63B78 if value & 1 else 0)
        table.append(value)
    return tuple(table)


_CRC32C_TABLE = _crc_table()


def crc32c(data: bytes) -> int:
    crc = 0xFFFFFFFF
    for value in data:
        crc = _CRC32C_TABLE[(crc ^ value) & 255] ^ (crc >> 8)
    return crc ^ 0xFFFFFFFF


class _LogWriter:
    """LevelDB 32 KiB physical framing, including masked CRC32C and fragments."""
    def __init__(self, path: Path):
        self.stream = path.open("wb")
        self.offset = 0

    def add(self, payload: bytes):
        first, start = True, 0
        while first or start < len(payload):
            available = LOG_BLOCK_SIZE - self.offset
            if available < 7:
                self.stream.write(bytes(available))
                self.offset = 0
            capacity = LOG_BLOCK_SIZE - self.offset - 7
            length = min(capacity, len(payload) - start)
            last = start + length == len(payload)
            kind = 1 if first and last else 2 if first else 4 if last else 3
            fragment = payload[start:start + length]
            crc = crc32c(bytes([kind]) + fragment)
            masked = (((crc >> 15) | (crc << 17)) + 0xA282EAD8) & 0xFFFFFFFF
            self.stream.write(struct.pack("<IHB", masked, length, kind))
            self.stream.write(fragment)
            self.offset = (self.offset + 7 + length) % LOG_BLOCK_SIZE
            first, start = False, start + length

    def close(self):
        if not self.stream.closed:
            self.stream.flush()
            os.fsync(self.stream.fileno())
            self.stream.close()


class LevelDBJournal:
    """Create a new, portable LevelDB database by appending committed batches.

    This class never opens or rewrites an existing world database. LevelDB itself
    consumes this normal journal on first open; no special importer is required.
    """
    def __init__(self, directory: Path):
        self.directory = Path(directory)
        if self.directory.exists() and any(self.directory.iterdir()):
            raise ValueError("Bedrock-Datenbank existiert bereits; keine vorhandene Welt überschreiben.")
        self.directory.mkdir(parents=True, exist_ok=True)
        self.log = _LogWriter(self.directory / "000002.log")
        self.sequence = 0
        self.closed = False

    def put_batch(self, records):
        records = list(records)
        if not records:
            return
        payload = bytearray(struct.pack("<QI", self.sequence + 1, len(records)))
        for key, value in records:
            payload.extend(b"\x01" + _length_prefixed(key) + _length_prefixed(value))
        self.log.add(bytes(payload))
        self.sequence += len(records)

    def close(self):
        if self.closed:
            return
        self.log.close()
        manifest = _LogWriter(self.directory / "MANIFEST-000001")
        # VersionEdit: comparator, current log, next available file, last seq.
        edit = (b"\x01" + _length_prefixed(b"leveldb.BytewiseComparator") +
                b"\x02" + _varint(2) + b"\x03" + _varint(3) + b"\x04" + _varint(self.sequence))
        try:
            manifest.add(edit)
        finally:
            manifest.close()
        (self.directory / "CURRENT").write_bytes(b"MANIFEST-000001\n")
        self.closed = True


def _pack_indices(indices, bits):
    import numpy as np
    per_word = 32 // bits
    values = np.asarray(indices, dtype=np.uint32).ravel()
    words = np.zeros(math.ceil(len(values) / per_word), dtype=np.uint32)
    for shift in range(per_word):
        part = values[shift::per_word]
        words[:len(part)] |= part << (shift * bits)
    return words.astype("<u4", copy=False).tobytes()


def subchunk_bytes(blocks, section_y: int) -> bytes:
    """Input [Y,Z,X]; Bedrock stores indices in [X,Z,Y] order."""
    import numpy as np
    if np.shape(blocks) != (16, 16, 16) or not -4 <= section_y <= 19:
        raise ValueError("Bedrock-Unterabschnitt benötigt 16³ Blöcke und Y=-4…19.")
    palette, inverse = np.unique(np.asarray(blocks).transpose(2, 1, 0).reshape(-1), return_inverse=True)
    if not len(palette) or int(palette.max()) >= len(PALETTE) or int(palette.min()) < 0:
        raise ValueError("Unbekannte Block-ID im Bedrock-Unterabschnitt.")
    header = struct.pack("<BBb", SUBCHUNK_VERSION, 1, section_y)
    if len(palette) == 1:
        # Zero-bit storage has no words AND no palette-count field.
        return header + b"\x00" + _block_nbt(int(palette[0]))
    bits = next(b for b in (1, 2, 3, 4, 5, 6, 8, 16) if len(palette) <= (1 << b))
    return (header + bytes([bits << 1]) + _pack_indices(inverse, bits) +
            struct.pack("<i", len(palette)) + b"".join(_block_nbt(int(p)) for p in palette))


def _chunk_blocks(cx, cz, heights, surfaces, extras, floor, section_floor, section_ceiling, detail=None):
    from .worldgen import fill_chunk
    return fill_chunk(cx, cz, heights, surfaces, extras, floor,
                      section_floor, section_ceiling, detail)


def _spawn(heights, surfaces, extras):
    import numpy as np
    tops = heights.copy()
    ny, nx = heights.shape
    for (cx, cz), chunk in extras.chunks.items():
        for key, block in chunk.items():
            if block != AIR:
                ix, iz = cx * 16 + (key & 15) - extras.x0, cz * 16 + ((key >> 4) & 15) - extras.z0
                if 0 <= ix < nx and 0 <= iz < ny:
                    tops[iz, ix] = max(int(tops[iz, ix]), (key >> 8) + MIN_Y)
    safe = np.argwhere((surfaces != WATER) & (tops == heights) & (tops <= MAX_Y - 3))
    if not len(safe):
        safe = np.argwhere((surfaces != WATER) & (tops <= MAX_Y - 3))
    if not len(safe):
        safe = np.argwhere(tops <= MAX_Y - 3)
    if not len(safe):
        raise ValueError("Kein sicherer Bedrock-Startpunkt mit freien Luftblöcken.")
    distance = (safe[:, 0] - ny // 2) ** 2 + (safe[:, 1] - nx // 2) ** 2
    iz, ix = map(int, safe[int(distance.argmin())])
    return extras.x0 + ix, int(tops[iz, ix]) + 2, extras.z0 + iz


def write_bedrock_level(directory: Path, name: str, spawn, game_mode="creative"):
    if game_mode not in ("creative", "survival"):
        raise ValueError("Unbekannter Minecraft-Spielmodus.")
    survival = game_mode == "survival"
    flat = {"biome_id": 1, "block_layers": [{"block_name": "minecraft:air", "count": 1}],
            "encoding_version": 6, "structure_options": None, "world_version": "version.post_1_18"}
    level = {
        "LevelName": (8, name), "StorageVersion": (3, STORAGE_VERSION),
        "lastOpenedWithVersion": (9, (3, [1, 20, 50, 0, 0])),
        "MinimumCompatibleClientVersion": (9, (3, [1, 20, 50, 0, 0])),
        "baseGameVersion": (8, BEDROCK_TARGET), "InventoryVersion": (8, BEDROCK_TARGET),
        "LastPlayed": (4, int(time.time())), "RandomSeed": (4, 0),
        "Generator": (3, 2), "FlatWorldLayers": (8, json.dumps(flat, separators=(",", ":"))),
        "GameType": (3, 0 if survival else 1), "ForceGameType": (1, 1),
        "Difficulty": (3, 1 if survival else 0),
        "SpawnX": (3, int(spawn[0])), "SpawnY": (3, int(spawn[1])), "SpawnZ": (3, int(spawn[2])),
        "Time": (4, 6000), "currentTick": (4, 0), "WorldStartCount": (4, 1),
        "commandsEnabled": (1, 0 if survival else 1),
        "hasBeenLoadedInCreative": (1, 0 if survival else 1),
        "immutableWorld": (1, 0), "isFromLockedTemplate": (1, 0), "isWorldTemplateOptionLocked": (1, 0),
        "educationFeaturesEnabled": (1, 0), "eduOffer": (3, 0),
        "dodaylightcycle": (1, int(survival)), "doweathercycle": (1, int(survival)),
        "domobspawning": (1, int(survival)),
        "dofiretick": (1, 0), "randomtickspeed": (3, 3 if survival else 0),
        "keepinventory": (1, 0 if survival else 1),
        "spawnradius": (3, 0), "rainLevel": (5, 0.), "lightningLevel": (5, 0.),
        "spawnMobs": (1, int(survival)), "MultiplayerGame": (1, 1), "MultiplayerGameIntent": (1, 1),
        "isSingleUseWorld": (1, 0), "isCreatedInEditor": (1, 0),
        "NetherScale": (3, 8), "prid": (8, ""), "worldPolicies": (10, {}),
    }
    payload = little_endian_nbt(level)
    (directory / "level.dat").write_bytes(struct.pack("<II", STORAGE_VERSION, len(payload)) + payload)
    (directory / "levelname.txt").write_text(name, encoding="utf-8")


def write_bedrock_world(world_dir: Path, name: str, heights, surfaces, extras: VoxelExtras,
                        terrain_depth: int = 10, spawn=None, progress=None, cancelled=None,
                        detail=None, game_mode="creative") -> dict:
    """Write a true Bedrock world from the same blocks used by the Java writer."""
    import numpy as np
    world_dir = Path(world_dir)
    if world_dir.exists() and any(world_dir.iterdir()):
        raise ValueError("Bedrock-Zielordner muss leer sein.")
    world_dir.mkdir(parents=True, exist_ok=True)
    heights, surfaces = np.asarray(heights), np.asarray(surfaces)
    if heights.shape != surfaces.shape or heights.ndim != 2 or not heights.size:
        raise ValueError("Höhen- und Materialraster müssen dieselbe zweidimensionale Form besitzen.")
    if heights.shape != (extras.height, extras.width):
        raise ValueError("Detailblöcke passen nicht zur Rastergröße.")
    if not np.isfinite(heights).all() or heights.min() < MIN_Y or heights.max() > MAX_Y:
        raise ValueError("Bedrock-Höhen liegen außerhalb -64…319.")
    # Validate every used palette entry before any final world metadata is saved.
    used = set(map(int, np.unique(surfaces))) | {AIR, STONE, DIRT, BEDROCK, WATER}
    used.update(int(b) for chunk in extras.chunks.values() for b in chunk.values())
    for block in used:
        if not 0 <= block < len(PALETTE):
            raise ValueError(f"Ungültige Block-ID {block}.")
        _block_nbt(block)
    ny, nx = heights.shape
    from .worldgen import world_floor
    floor = world_floor(heights, surfaces, terrain_depth, detail)
    section_floor = (floor // 16) * 16
    highest = max(int(heights.max()), max(((key >> 8) + MIN_Y
                  for chunk in extras.chunks.values() for key in chunk), default=floor))
    section_ceiling = min(MAX_Y + 1, ((highest // 16) + 1) * 16)
    cx_values = range(extras.x0 // 16, (extras.x0 + nx - 1) // 16 + 1)
    cz_values = range(extras.z0 // 16, (extras.z0 + ny - 1) // 16 + 1)
    count, subchunks, total = 0, 0, len(cx_values) * len(cz_values)
    db = LevelDBJournal(world_dir / "db")
    try:
        for cz in cz_values:
            for cx in cx_values:
                _check(cancelled)
                blocks = _chunk_blocks(cx, cz, heights, surfaces, extras, floor, section_floor, section_ceiling, detail)
                key = struct.pack("<ii", cx, cz)  # Overworld dimension is omitted.
                occupied = blocks != AIR
                levels = np.arange(section_floor, section_ceiling, dtype=np.int16)[:, None, None]
                tops = np.max(np.where(occupied, levels + 1, MIN_Y), axis=0)
                # Absolute top+1 heights in [Z,X] order, signed little-endian
                # shorts (Chunker's BedrockColumnWriter uses the same layout).
                tops[~occupied.any(axis=0)] = 0
                heightmap = tops.astype("<i2").tobytes()
                # Twenty-four single-value plains biome palettes, y=-4..19.
                biome_data = (b"\x00" + struct.pack("<i", 1)) * 24
                records = [(key + b",", bytes([CHUNK_VERSION])),
                           (key + b"v", b"\x07"),
                           (key + b"+", heightmap + biome_data),
                           (key + b"6", struct.pack("<i", 2)),
                           (key + b"=", b"\x00"), (key + b"@", b"\x00\x00")]
                for section in range(-4, 20):
                    offset = section * 16 - section_floor
                    if 0 <= offset < blocks.shape[0]:
                        data = blocks[offset:offset + 16]
                        # Authoritative empty sections are written too; the flat
                        # generator must not replace gaps in a generated column.
                        encoded = subchunk_bytes(data, section)
                    else:
                        encoded = struct.pack("<BBbB", SUBCHUNK_VERSION, 1, section, 0) + _block_nbt(AIR)
                    records.append((key + b"/" + struct.pack("<b", section), encoded))
                    subchunks += 1
                db.put_batch(records)
                count += 1
                if progress and (count % 8 == 0 or count == total):
                    progress(count / total, f"Bedrock-Chunks: {count:,} / {total:,}")
        _check(cancelled)
        db.close()
        chosen_spawn = tuple(spawn) if spawn is not None else _spawn(heights, surfaces, extras)
        if len(chosen_spawn) != 3 or not MIN_Y <= int(chosen_spawn[1]) <= MAX_Y:
            raise ValueError("Ungültiger Bedrock-Startpunkt.")
        write_bedrock_level(world_dir, name, chosen_spawn, game_mode=game_mode)
        return {"edition": "Bedrock", "target_version": BEDROCK_TARGET,
                "storage_version": STORAGE_VERSION, "chunk_version": CHUNK_VERSION,
                "subchunk_version": SUBCHUNK_VERSION, "block_state_version": BLOCK_STATE_VERSION,
                "chunks": count, "subchunks": subchunks, "records": db.sequence,
                "spawn": list(chosen_spawn), "floor_y": floor, "ceiling_y": section_ceiling - 1,
                "game_mode": game_mode,
                "database": "LevelDB manifest and CRC32C-checked uncompressed write-ahead log",
                "education_import": "Intended for compatible Education versions; game import not verified here",
                "runtime_dependencies": [], "outside_aoi": "void flat generator",
                "limitations": ["Vanilla GeoCraft palette only; no entities, inventories, custom packs or behavior packs.",
                                "Minecraft/Education import must be checked on the classroom version."]}
    except BaseException:
        db.log.close()
        raise


def package_bedrock_world(world_dir: Path, mcworld_path: Path, cancelled=None) -> Path:
    """Package the Bedrock root without an extra enclosing directory."""
    world_dir, mcworld_path = Path(world_dir), Path(mcworld_path)
    if mcworld_path.suffix.lower() != ".mcworld":
        raise ValueError("Bedrock-Archiv muss die Endung .mcworld haben.")
    if not (world_dir / "level.dat").is_file() or not (world_dir / "db" / "CURRENT").is_file():
        raise ValueError("Keine vollständige Bedrock-Welt zum Verpacken vorhanden.")
    temporary = mcworld_path.with_name(mcworld_path.name + ".part")
    try:
        with zipfile.ZipFile(temporary, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=4) as archive:
            for file in sorted(world_dir.rglob("*")):
                _check(cancelled)
                if file.is_file() and file.name != "LOCK":
                    archive.write(file, file.relative_to(world_dir).as_posix())
        _check(cancelled)
        os.replace(temporary, mcworld_path)
    except BaseException:
        temporary.unlink(missing_ok=True)
        raise
    return mcworld_path
