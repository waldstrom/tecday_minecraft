"""Validate exported binary files with the independent nbtlib reader."""
import io
import math
import struct
import zlib

import numpy as np
import pytest

from geocraft.minecraft import (
    AIR, BRICKS, GRASS, DATA_VERSION, VoxelExtras, pack_indices, write_world,
)

nbtlib = pytest.importorskip("nbtlib")


def region_chunks(path):
    data = path.read_bytes()
    assert len(data) % 4096 == 0
    for index in range(1024):
        location = int.from_bytes(data[index * 4:index * 4 + 4], "big")
        if location == 0:
            continue
        offset, sectors = (location >> 8) * 4096, location & 255
        length = struct.unpack_from(">I", data, offset)[0]
        assert length + 4 <= sectors * 4096
        assert data[offset + 4] == 2
        yield nbtlib.File.parse(io.BytesIO(zlib.decompress(data[offset + 5:offset + 4 + length])))


def block_at(chunk, x, y, z):
    section = next(s for s in chunk["sections"] if int(s["Y"]) == y // 16)
    states = section["block_states"]
    palette = states["palette"]
    if len(palette) == 1:
        return str(palette[0]["Name"])
    bits = max(4, math.ceil(math.log2(len(palette))))
    index = (y % 16) * 256 + (z % 16) * 16 + x % 16
    per_long = 64 // bits
    word = int(states["data"][index // per_long]) & ((1 << 64) - 1)
    state = (word >> ((index % per_long) * bits)) & ((1 << bits) - 1)
    return str(palette[state]["Name"])


@pytest.mark.parametrize("bits,length", [(4,4096),(5,4096),(9,256)])
def test_packed_words_do_not_cross_boundaries(bits, length):
    values = [(i * 7) % (2 ** bits) for i in range(length)]
    packed = pack_indices(values, bits)
    assert len(packed) == math.ceil(length / (64 // bits))
    unpacked = []
    for word in packed:
        unpacked.extend((word >> shift) & ((1 << bits) - 1) for shift in range(0, (64 // bits) * bits, bits))
    assert unpacked[:length] == values


def test_world_roundtrip_negative_chunks_roof_spawn_and_unicode(tmp_path):
    heights = np.full((32, 32), 30, dtype=np.int16)
    surfaces = np.full((32, 32), GRASS, dtype=np.uint8)
    extras = VoxelExtras(32, 32)
    extras.set(-1, 38, -1, BRICKS)
    info = write_world(tmp_path, "Möhlin – Zürich", heights, surfaces, extras)
    level = nbtlib.load(tmp_path / "level.dat")["Data"]
    assert str(level["LevelName"]) == "Möhlin – Zürich"
    assert int(level["DataVersion"]) == DATA_VERSION
    assert int(level["SpawnY"]) > 30
    chunks = {(int(c["xPos"]), int(c["zPos"])): c for p in (tmp_path / "region").glob("*.mca")
              for c in region_chunks(p)}
    assert set(chunks) == {(-1,-1),(-1,0),(0,-1),(0,0)}
    assert info["chunks"] == 4
    assert all(len(c["sections"]) == 24 for c in chunks.values())
    assert block_at(chunks[-1,-1], -1, 38, -1) == "minecraft:bricks"
    assert block_at(chunks[-1,-1], -2, 38, -1) == "minecraft:air"
    assert block_at(chunks[0,0], 0, 30, 0) == "minecraft:grass_block"
    assert block_at(chunks[0,0], 0, 20, 0) == "minecraft:bedrock"
    assert block_at(chunks[0,0], 0, 21, 0) == "minecraft:stone"


def test_voxel_bounds_and_negative_indexing():
    extras = VoxelExtras(10, 12)
    extras.set(-5, -64, -6, BRICKS)
    extras.set(-6, 1, 0, BRICKS)
    extras.set(0, 320, 0, BRICKS)
    assert extras.count == 1
    assert extras.clipped_vertical == 1
    assert (-1,-1) in extras.chunks


def test_spawn_avoids_roof_at_build_limit(tmp_path):
    heights = np.full((16,16),30,dtype=np.int16)
    extras = VoxelExtras(16,16)
    extras.set(0,319,0,BRICKS)
    info = write_world(tmp_path,"Safe spawn",heights,np.full((16,16),GRASS,dtype=np.uint8),extras)
    assert info["spawn"] != [0,319,0]
    assert info["spawn"][1] == 32
    assert (info["spawn"][0],info["spawn"][2]) != (0,0)
