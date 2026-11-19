"""Bedrock binary formats validated with independent NBT and LevelDB readers."""
import io
import json
import math
import shutil
import struct
import zipfile
from pathlib import Path

import nbtlib
import numpy as np
import pytest

from geocraft.bedrock import (
    BLOCK_STATE_VERSION, CHUNK_VERSION, LevelDBJournal, bedrock_block_state,
    crc32c, little_endian_nbt, package_bedrock_world, subchunk_bytes, write_bedrock_world,
)
from geocraft.minecraft import AIR, BRICKS, GRASS, PALETTE, WATER, VoxelExtras, write_world


def decode_subchunk(raw, layer=0):
    """Independent on-disk reader using nbtlib for every persistent palette."""
    stream = io.BytesIO(raw)
    version, layers, section_y = struct.unpack("<BBb", stream.read(3))
    assert version == 9 and layers in (1, 2)
    stores = [decode_storage(stream) for _ in range(layers)]
    assert stream.read() == b""
    grid, palette = stores[layer]
    return section_y, grid, palette


def decode_storage(stream):
    header = stream.read(1)[0]
    assert not header & 1  # A persisted file must never contain runtime IDs.
    bits = header >> 1
    if bits:
        per_word = 32 // bits
        count = math.ceil(4096 / per_word)
        words = struct.unpack("<" + "I" * count, stream.read(count * 4))
        indexes = [(word >> (j * bits)) & ((1 << bits) - 1)
                   for word in words for j in range(per_word)][:4096]
        palette_count = struct.unpack("<i", stream.read(4))[0]
    else:
        indexes, palette_count = [0] * 4096, 1
    palette = [nbtlib.File.parse(stream, byteorder="little") for _ in range(palette_count)]
    assert max(indexes) < len(palette)
    # Return the application's [Y,Z,X] orientation.
    grid = np.asarray(indexes).reshape(16, 16, 16).transpose(2, 1, 0)
    return grid, palette


def read_database_copy(path, temporary):
    # Tests open a COPY: a LevelDB open replays/compacts the writer's WAL.
    plyvel = pytest.importorskip("plyvel", reason="Independent native LevelDB validation (optional QA dependency)")
    shutil.copytree(path, temporary)
    with plyvel.DB(str(temporary), create_if_missing=False, paranoid_checks=True) as database:
        return dict(database.iterator(verify_checksums=True))


def test_crc32c_standard_check_vector():
    assert crc32c(b"123456789") == 0xE3069283


def test_little_endian_nbt_roundtrip_unicode_typed_values():
    root = {"name": (8, "Möhlin 🐗"), "height": (3, -64), "big": (4, 2 ** 40),
            "nested": (10, {"enabled": (1, 1)}), "versions": (9, (3, [1, 20, 50, 0, 0]))}
    parsed = nbtlib.File.parse(io.BytesIO(little_endian_nbt(root)), byteorder="little")
    assert str(parsed["name"]) == "Möhlin 🐗"
    assert int(parsed["height"]) == -64
    assert int(parsed["big"]) == 2 ** 40
    assert isinstance(parsed["nested"]["enabled"], nbtlib.Byte)
    assert list(map(int, parsed["versions"])) == [1, 20, 50, 0, 0]


def test_every_exported_material_matches_official_mojang_schema():
    schema = json.loads((Path(__file__).parent / "fixtures" / "bedrock_1_20_50_schema.json").read_text())
    kind_names = {"string": 8, "int": 3, "bool": 1}
    for index, (java_name, _, _) in enumerate(PALETTE):
        state = bedrock_block_state(index)
        assert state["version"] == (3, BLOCK_STATE_VERSION)
        name = state["name"][1]
        assert name in schema["blocks"], java_name
        official = schema["blocks"][name]
        typed = state["states"][1]
        assert set(typed) == set(official), (java_name, name)
        for key, (kind, value) in typed.items():
            assert kind == kind_names[official[key]["type"]], (java_name, key)
            assert value in official[key]["values"], (java_name, key, value)


@pytest.mark.parametrize("palette_size", [1, 2, 5, 17, 33, 65, 98])
def test_subchunk_all_word_widths_orientation_signed_y_and_palette(palette_size):
    grid = (np.arange(4096).reshape(16, 16, 16) * 17 % palette_size).astype(np.uint8)
    section_y, ids, palette = decode_subchunk(subchunk_bytes(grid, -4))
    assert section_y == -4
    for y, z, x in ((0, 0, 0), (15, 2, 9), (1, 14, 7), (13, 8, 11), (15, 15, 15)):
        expected = bedrock_block_state(int(grid[y, z, x]))
        actual = palette[int(ids[y, z, x])]
        assert str(actual["name"]) == expected["name"][1]
        assert actual["states"].unpack() == {key: value for key, (_, value) in expected["states"][1].items()}


def test_leveldb_recovers_fragmented_batches_and_preserves_binary_keys(tmp_path):
    destination = tmp_path / "db"
    database = LevelDBJournal(destination)
    expected = {}
    for index, size in enumerate((0, 32740, 3, 32761, 70000, 17, 120000)):
        key = struct.pack("<iiB", -index, 2 * index, 47)
        value = bytes(range(256)) * (size // 256) + bytes(range(size % 256))
        database.put_batch([(key, value)])
        expected[key] = value
    database.close()
    assert read_database_copy(destination, tmp_path / "recovered") == expected
    with pytest.raises(ValueError, match="existiert bereits"):
        LevelDBJournal(destination)


def test_true_bedrock_world_all_chunks_nbt_biomes_and_java_block_equivalence(tmp_path):
    from test_minecraft import region_chunks, block_at

    heights = np.full((20, 32), -12, dtype=np.int16)
    heights[:, 12:] = 22
    surfaces = np.full((20, 32), GRASS, dtype=np.uint8)
    surfaces[:3, 24:] = WATER
    surfaces[4:8, 20:25] = next(i for i, (name, _, _) in enumerate(PALETTE) if name == "blue_concrete")
    extras = VoxelExtras(32, 20)
    extras.set(-13, -4, -7, BRICKS)
    extras.set(4, 38, 3, BRICKS)
    java = tmp_path / "java"
    java_info = write_world(java, "Möhlin 🐗", heights, surfaces, extras)
    destination = tmp_path / "bedrock"
    info = write_bedrock_world(destination, "Möhlin 🐗", heights, surfaces, extras,
                              spawn=java_info["spawn"])
    mcworld = package_bedrock_world(destination, tmp_path / "Moehlin.mcworld")
    with zipfile.ZipFile(mcworld) as archive:
        assert {"level.dat", "levelname.txt", "db/CURRENT", "db/000002.log", "db/MANIFEST-000001"} <= set(archive.namelist())
        assert not any(name.endswith(".mca") for name in archive.namelist())
        assert archive.testzip() is None
    raw_level = (destination / "level.dat").read_bytes()
    storage_version, length = struct.unpack("<II", raw_level[:8])
    assert storage_version == 10 and length == len(raw_level) - 8
    level = nbtlib.File.parse(io.BytesIO(raw_level[8:]), byteorder="little")
    assert str(level["LevelName"]) == "Möhlin 🐗"
    assert [int(level[k]) for k in ("SpawnX", "SpawnY", "SpawnZ")] == java_info["spawn"]
    assert int(level["GameType"]) == 1
    assert int(level["Generator"]) == 2
    assert json.loads(str(level["FlatWorldLayers"]))["block_layers"][0]["block_name"] == "minecraft:air"
    assert "experiments" not in level
    database = read_database_copy(destination / "db", tmp_path / "recovered-world")
    assert len(database) == info["records"] == info["chunks"] * 30
    java_chunks = {(int(c["xPos"]), int(c["zPos"])): c for p in (java / "region").glob("*.mca")
                   for c in region_chunks(p)}
    assert len(java_chunks) == info["chunks"]
    aliases = {"minecraft:" + PALETTE[i][0]: bedrock_block_state(i)["name"][1] for i in range(len(PALETTE))}
    decoded = 0
    for (cx, cz), java_chunk in java_chunks.items():
        prefix = struct.pack("<ii", cx, cz)
        assert database[prefix + b","] == bytes([CHUNK_VERSION])
        assert struct.unpack("<i", database[prefix + b"6"])[0] == 2
        biomes = database[prefix + b"+"]
        assert len(biomes) == 512 + 24 * 5
        assert biomes[512:] == (b"\0\1\0\0\0" * 24)
        for section in range(-4, 20):
            sy, indexes, palette = decode_subchunk(database[prefix + b"/" + struct.pack("<b", section)])
            assert sy == section
            decoded += 1
            for y, z, x in ((0, 0, 0), (15, 15, 15), (4, 3, 4), (12, 3, 3)):
                java_block = block_at(java_chunk, cx * 16 + x, section * 16 + y, cz * 16 + z)
                bedrock_block = str(palette[int(indexes[y, z, x])]["name"])
                assert bedrock_block == aliases[java_block]
    assert decoded == info["subchunks"] == info["chunks"] * 24


def test_bedrock_negative_heightmap_and_ceiling_spawn(tmp_path):
    heights = np.full((16, 16), -40, dtype=np.int16)
    extras = VoxelExtras(16, 16)
    extras.set(0, 319, 0, BRICKS)
    info = write_bedrock_world(tmp_path / "world", "bounds", heights,
                               np.full((16, 16), GRASS), extras)
    assert info["spawn"][1] == -38
    assert (info["spawn"][0], info["spawn"][2]) != (0, 0)
    database = read_database_copy(tmp_path / "world" / "db", tmp_path / "copy")
    for key, data in database.items():
        if key[-1:] == b"+":
            heightmap = np.frombuffer(data[:512], dtype="<i2")
            assert set(map(int, heightmap)) <= {0, -39, 320}


def test_cancelled_bedrock_has_no_success_marker_or_partial_archive(tmp_path):
    with pytest.raises(InterruptedError):
        write_bedrock_world(tmp_path / "world", "cancel", np.full((16, 16), 10),
                            np.full((16, 16), GRASS), VoxelExtras(16, 16), cancelled=lambda: True)
    assert not (tmp_path / "world" / "level.dat").exists()
    with pytest.raises(ValueError, match="vollständige"):
        package_bedrock_world(tmp_path / "world", tmp_path / "bad.mcworld")
