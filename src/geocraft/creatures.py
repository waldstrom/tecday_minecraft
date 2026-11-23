"""Place persistent vanilla creatures in the finished chunk for both editions."""
from dataclasses import dataclass
import math
import random
import struct
from uuid import NAMESPACE_URL, uuid5

import numpy as np

from .minecraft import AIR, WATER, PALETTE
from .worldgen import hash2

PLANTS = {i for i, (name, _, _) in enumerate(PALETTE) if name in
          ("fern", "short_grass", "red_mushroom", "brown_mushroom", "seagrass", "kelp", "kelp_plant")}
LAND_PLANTS = {i for i, (name, _, _) in enumerate(PALETTE) if name in
               ("fern", "short_grass", "red_mushroom", "brown_mushroom")}
WATER_PLANTS = PLANTS - LAND_PLANTS
FOOTING = tuple(i for i, (name, _, _) in enumerate(PALETTE)
                if i not in PLANTS | {AIR, WATER} and not name.endswith(("leaves", "log")) and name != "rail")
PASSIVE = {"land": ("cow", "chicken", "sheep", "pig", "rabbit"),
           "water": ("salmon", "cod"), "cave": ("bat",), "house": ("cat",)}
DANGEROUS = {"land": ("husk", "witch"), "water": ("drowned",),
             "cave": ("zombie", "skeleton"), "house": ("zombie", "witch")}

# Component group names are edition-specific, not uniformly <species>_adult.
# Verified against Mojang/bedrock-samples tag v1.20.50.3 behavior_pack/entities.
BEDROCK_GROUPS = {
    "cow": ("minecraft:cow_adult",),
    "chicken": ("minecraft:chicken_adult",),
    "sheep": ("minecraft:sheep_adult", "minecraft:sheep_dyeable", "minecraft:sheep_white",
              "minecraft:loot_wooly", "minecraft:rideable_wooly"),
    "pig": ("minecraft:pig_adult", "minecraft:pig_unsaddled"),
    "rabbit": ("adult", "coat_brown"),
    "salmon": ("scale_normal",),
    "cod": (),
    "bat": (),
    "cat": ("minecraft:cat_adult", "minecraft:cat_wild", "minecraft:cat_tabby"),
    "husk": ("minecraft:zombie_husk_adult",),
    "witch": (),
    "drowned": ("minecraft:adult_drowned", "minecraft:melee_mode", "minecraft:melee_equipment"),
    "zombie": ("minecraft:zombie_adult", "minecraft:can_have_equipment"),
    "skeleton": ("minecraft:melee_attack",),
}


def validate_settings(mode, density=0.):
    if mode not in ("default", "peaceful", "mixed", "hostile"):
        raise ValueError("Unbekanntes Kreaturenprofil.")
    try:
        density = float(density)
    except (TypeError, ValueError):
        raise ValueError("Kreaturendichte muss zwischen 0 und 64 liegen.") from None
    if not math.isfinite(density) or not 0 <= density <= 64:
        raise ValueError("Kreaturendichte muss zwischen 0 und 64 liegen.")
    return density


@dataclass(frozen=True)
class Creature:
    species: str
    x: float
    y: float
    z: float
    yaw: float
    serial: int


def populate(cx, cz, blocks, floor, heights, extras, spawn, seed, mode, density):
    density = validate_settings(mode, density)
    if mode == "default" or density == 0:
        return []
    rng = random.Random(hash2(cx, cz, seed ^ 0xA73B))
    # Sample unique columns to prevent overlapping herds at extreme density.
    columns = [z * 16 + x for z in range(16) for x in range(16)
               if extras.x0 <= cx * 16 + x < extras.x0 + extras.width
               and extras.z0 <= cz * 16 + z < extras.z0 + extras.height]
    rng.shuffle(columns)
    # Boundary chunks contain only part of the AOI. A 16x16 centered world spans
    # four quarter chunks and must not receive four times the selected density.
    expected = density * len(columns) / 256
    limit = int(expected) + int(rng.random() < expected % 1)
    if not limit:
        return []
    result = []
    solid = np.isin(blocks, FOOTING)
    air = np.isin(blocks, (AIR, *LAND_PLANTS))
    water = np.isin(blocks, (WATER, *WATER_PLANTS))
    for column in columns:
        z, x = divmod(column, 16)
        wx, wz = cx * 16 + x, cz * 16 + z
        ix, iz = wx - extras.x0, wz - extras.z0
        land = int(heights[iz, ix])
        candidates = []
        stand = np.flatnonzero(solid[:-2,z,x] & air[1:-1,z,x] & air[2:,z,x]) + floor + 1
        for y in stand:
            # Exposed roofs need sunlight-tolerant surface mobs. Height above
            # terrain alone does not distinguish a roof from a building room.
            roof = np.any(~air[y - floor + 2:, z, x] & ~water[y - floor + 2:, z, x])
            habitat = "cave" if y < land - 2 else "house" if roof else "land"
            candidates.append((int(y), habitat))
        wet = np.flatnonzero(water[:-1,z,x] & water[1:,z,x])
        if wet.size:
            candidates.append((floor + int(rng.choice(wet)), "water"))
        if not candidates:
            continue
        # Give the surface and water a share even with many cave levels below.
        upper = [p for p in candidates if p[1] != "cave"]
        y, habitat = rng.choice(upper if upper and rng.random() < .65 else candidates)
        hostile = mode == "hostile" or mode == "mixed" and rng.random() < .4
        if hostile and (wx-spawn[0])**2 + (wz-spawn[2])**2 < 8**2 and abs(y-spawn[1]) < 8:
            continue
        species = rng.choice((DANGEROUS if hostile else PASSIVE)[habitat])
        # AOI-relative position gives a unique actor ID independent of traversal.
        serial = 1 + iz * extras.width + ix
        result.append(Creature(species, wx + .5, y + .01,
                               wz + .5, rng.random() * 360, serial))
        if len(result) >= limit:
            break
    return result


def java_entities(cx, cz, creatures, seed):
    from .minecraft import DATA_VERSION, nbt_bytes
    entities = []
    for mob in creatures:
        uid = uuid5(NAMESPACE_URL, f"geocraft/{seed}/{mob.serial}").bytes
        entities.append({"id": (8, "minecraft:" + mob.species), "UUID": (11, struct.unpack(">4i", uid)),
                         "Pos": (9, (6, [mob.x, mob.y, mob.z])), "Motion": (9, (6, [0., 0., 0.])),
                         "Rotation": (9, (5, [mob.yaw, 0.])), "PersistenceRequired": (1, 1)})
    return nbt_bytes({"DataVersion": (3, DATA_VERSION), "Position": (11, [cx, cz]), "Entities": (9, (10, entities))})


def bedrock_records(cx, cz, creatures):
    from .bedrock import little_endian_nbt
    keys = []
    for mob in creatures:
        # Chunker's generateStorageKeyForEntity uses
        # ((UniqueID ^ 0xffffffff00000000) + 0x100000000), big endian.
        # Reserve generation zero for these actors; level.dat starts at two.
        key = struct.pack(">II", 1, mob.serial)
        keys.append(key)
        name = "minecraft:" + mob.species
        actor = {"identifier": (8, name), "UniqueID": (4, mob.serial - (1 << 32)),
                 "Persistent": (1, 1), "Pos": (9, (5, [mob.x, mob.y, mob.z])),
                 "Rotation": (9, (5, [mob.yaw, 0.])), "Motion": (9, (5, [0., 0., 0.])),
                 "definitions": (9, (8, ["+" + name, *("+" + group for group in BEDROCK_GROUPS[mob.species])])),
                 "internalComponents": (10, {"EntityStorageKeyComponent": (10, {"StorageKey": (8, key)})})}
        yield b"actorprefix" + key, little_endian_nbt(actor)
    if keys:
        yield b"digp" + struct.pack("<ii", cx, cz), b"".join(keys)
