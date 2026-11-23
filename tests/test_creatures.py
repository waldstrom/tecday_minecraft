"""Creature placement and dual-edition entity files, decoded independently."""
from collections import Counter
import io
import json
import math
from pathlib import Path
import struct

import nbtlib
import numpy as np
import pytest

from geocraft.creatures import (
    BEDROCK_GROUPS, DANGEROUS, PASSIVE, Creature, bedrock_records, java_entities,
    populate,
)
from geocraft.export import export_worlds
from geocraft.minecraft import (
    AIR, BRICKS, GRASS, OAK_LEAVES, SHORT_GRASS, STONE, WATER, VoxelExtras,
    write_level,
)
from geocraft.bedrock import write_bedrock_level
from geocraft.models import ProjectSettings
from test_bedrock import read_database_copy
from test_minecraft import block_at, region_chunks


def flat_fixture(width=32, depth=32):
    heights = np.full((depth, width), 30, dtype=np.int16)
    surfaces = np.full_like(heights, GRASS, dtype=np.uint8)
    extras = VoxelExtras(width, depth)
    blocks = np.zeros((16, 16, 16), dtype=np.uint8)
    blocks[0] = GRASS
    return heights, surfaces, extras, blocks


def mobs_for_area(width, depth, density=64, mode="peaceful", seed=7139):
    heights, _, extras, blocks = flat_fixture(width, depth)
    mobs = []
    for cz in range(extras.z0 // 16, (extras.z0 + depth - 1) // 16 + 1):
        for cx in range(extras.x0 // 16, (extras.x0 + width - 1) // 16 + 1):
            mobs.extend(populate(cx, cz, blocks, 30, heights, extras, (1000, 32, 1000),
                                 seed, mode, density))
    return mobs


@pytest.mark.parametrize("width,depth", [(16, 16), (20, 28), (32, 32), (48, 32)])
def test_density_is_per_256_aoi_blocks_including_partial_chunks(width, depth):
    mobs = mobs_for_area(width, depth)
    assert len(mobs) == width * depth // 4
    assert len({mob.serial for mob in mobs}) == len(mobs)
    assert len({(mob.x, mob.z) for mob in mobs}) == len(mobs)
    counts = Counter((math.floor(mob.x / 16), math.floor(mob.z / 16)) for mob in mobs)
    assert max(counts.values()) <= 64
    assert all(-width // 2 <= mob.x < -width // 2 + width for mob in mobs)
    assert all(-depth // 2 <= mob.z < -depth // 2 + depth for mob in mobs)


def test_creature_seed_and_fractional_density_are_reproducible():
    first = mobs_for_area(64, 64, 1.5)
    assert first == mobs_for_area(64, 64, 1.5)
    assert first != mobs_for_area(64, 64, 1.5, seed=91)
    assert 16 <= len(first) <= 32
    assert not mobs_for_area(32, 32, 0)
    assert not mobs_for_area(32, 32, 64, mode="default")


@pytest.mark.parametrize("mode", ["peaceful", "hostile", "mixed"])
def test_creature_profiles_choose_only_the_requested_surface_species(mode):
    mobs = mobs_for_area(64, 64, 64, mode)
    actual = {mob.species for mob in mobs}
    expected = set(PASSIVE["land"] if mode == "peaceful" else DANGEROUS["land"])
    if mode == "mixed":
        expected |= set(PASSIVE["land"])
    assert actual == expected


def test_hostile_creatures_keep_distance_from_the_player_spawn():
    heights, _, extras, blocks = flat_fixture()
    spawn = (0, 32, 0)
    mobs = populate(0, 0, blocks, 30, heights, extras, spawn, 7139, "hostile", 64)
    assert mobs
    assert all((math.floor(mob.x) - spawn[0]) ** 2 +
               (math.floor(mob.z) - spawn[2]) ** 2 >= 64 for mob in mobs)


def test_placement_checks_finished_blocks_and_accepts_noncolliding_ground_plants():
    heights, _, extras, blocks = flat_fixture()
    blocks[1] = SHORT_GRASS
    mobs = populate(0, 0, blocks, 30, heights, extras, (1000, 32, 1000), 7139, "peaceful", 64)
    assert len(mobs) == 64
    blocks[2:] = STONE  # Only one block of standing room.
    assert not populate(0, 0, blocks, 30, heights, extras, (1000, 32, 1000), 7139, "peaceful", 64)
    blocks[:] = AIR
    blocks[0] = OAK_LEAVES
    assert not populate(0, 0, blocks, 30, heights, extras, (1000, 32, 1000), 7139, "peaceful", 64)


def test_exposed_roofs_use_surface_mobs_and_rooms_use_house_mobs():
    heights, _, extras, blocks = flat_fixture()
    blocks[5] = BRICKS
    mobs = populate(0, 0, blocks, 30, heights, extras, (1000, 32, 1000), 7139, "hostile", 64)
    room = [mob for mob in mobs if mob.y < 35]
    roof = [mob for mob in mobs if mob.y > 35]
    assert room and roof
    assert {mob.species for mob in room} <= set(DANGEROUS["house"])
    assert {mob.species for mob in roof} <= set(DANGEROUS["land"])
    assert not any(mob.species == "zombie" for mob in roof)


def test_water_mobs_fit_under_a_low_roof_without_suffocation():
    heights, _, extras, blocks = flat_fixture()
    blocks[:] = STONE
    blocks[1:3] = WATER
    mobs = populate(0, 0, blocks, 30, heights, extras, (1000, 32, 1000), 7139, "hostile", 64)
    assert len(mobs) == 64
    assert {mob.species for mob in mobs} == {"drowned"}
    assert all(31 <= mob.y and mob.y + 1.95 < 33 for mob in mobs)


def test_underground_candidates_receive_cave_creatures():
    heights, _, extras, blocks = flat_fixture()
    heights[:] = 60
    mobs = populate(0, 0, blocks, 30, heights, extras, (1000, 32, 1000), 7139, "peaceful", 64)
    assert len(mobs) == 64
    assert {mob.species for mob in mobs} == {"bat"}


@pytest.mark.parametrize("density", [-1, 64.1, float("nan"), float("inf")])
def test_invalid_density_is_rejected_before_export_writes_any_files(tmp_path, density):
    with pytest.raises(ValueError):
        ProjectSettings(creature_density=density)
    heights, surfaces, extras, _ = flat_fixture()
    with pytest.raises(ValueError, match="Kreaturendichte"):
        export_worlds(tmp_path / "java", tmp_path / "bedrock", "bad", heights,
                      surfaces, extras, 10, None, "creative", creature_density=density)
    assert list(tmp_path.iterdir()) == []


def test_zero_density_and_invalid_profiles_are_validated_at_both_entry_points(tmp_path):
    assert ProjectSettings(creature_density=0).creature_density == 0
    with pytest.raises(ValueError):
        ProjectSettings(creature_mode="unknown")
    heights, surfaces, extras, _ = flat_fixture()
    with pytest.raises(ValueError, match="Kreaturenprofil"):
        export_worlds(tmp_path / "java", tmp_path / "bedrock", "bad", heights,
                      surfaces, extras, 10, None, "creative", creature_mode="unknown")
    assert not list(tmp_path.iterdir())


def test_all_bedrock_species_use_official_component_groups_and_consistent_storage_keys():
    fixture = json.loads((Path(__file__).parent / "fixtures" / "bedrock_1_20_50_creatures.json").read_text())
    assert set(BEDROCK_GROUPS) == set(fixture["entities"])
    mobs = [Creature(species, -1.5, 31.01, -3.5, 90., 0x80 + index)
            for index, species in enumerate(sorted(BEDROCK_GROUPS))]
    records = dict(bedrock_records(-1, -1, mobs))
    digest = records[b"digp" + struct.pack("<ii", -1, -1)]
    assert len(digest) == len(mobs) * 8
    for i, mob in enumerate(mobs):
        key = digest[i * 8:(i + 1) * 8]
        raw = records[b"actorprefix" + key]
        actor = nbtlib.File.parse(io.BytesIO(raw), byteorder="little")
        uid = int(actor["UniqueID"])
        storage_id = ((uid & 0xffffffffffffffff) ^ 0xffffffff00000000) + 0x100000000
        assert key == struct.pack(">Q", storage_id & 0xffffffffffffffff)
        # StorageKey is a binary string. A UTF-8 decoder would corrupt byte0x80.
        assert b"\x08\x0a\x00StorageKey\x08\x00" + key in raw
        assert str(actor["identifier"]) == fixture["entities"][mob.species]["identifier"]
        definitions = list(map(str, actor["definitions"]))
        assert definitions[0] == "+minecraft:" + mob.species
        assert len(definitions) == len(set(definitions))
        assert {group[1:] for group in definitions[1:]} <= set(fixture["entities"][mob.species]["component_groups"])
        assert int(actor["Persistent"]) == 1
    # These are required for functioning adult/wild behavior, not just valid names.
    assert "adult" in BEDROCK_GROUPS["rabbit"]
    assert "minecraft:cat_wild" in BEDROCK_GROUPS["cat"]
    assert "minecraft:melee_mode" in BEDROCK_GROUPS["drowned"]
    assert "minecraft:melee_attack" in BEDROCK_GROUPS["skeleton"]


def test_java_entity_uuid_is_stable_and_unique_for_every_column():
    mobs = mobs_for_area(32, 32, 64)
    first = java_entities(0, 0, mobs, 7139)
    assert first == java_entities(0, 0, mobs, 7139)
    root = nbtlib.File.parse(io.BytesIO(first))
    assert list(map(int, root["Position"])) == [0, 0]
    uuids = [tuple(map(int, entity["UUID"])) for entity in root["Entities"]]
    assert len(set(uuids)) == len(mobs)
    assert all(int(entity["PersistenceRequired"]) == 1 for entity in root["Entities"])
    changed = nbtlib.File.parse(io.BytesIO(java_entities(0, 0, mobs, 91)))
    assert all(tuple(map(int, entity["UUID"])) not in uuids for entity in changed["Entities"])


@pytest.mark.parametrize("game_mode", ["creative", "survival"])
@pytest.mark.parametrize("creature_mode", ["default", "peaceful", "mixed", "hostile"])
def test_creature_profiles_survive_both_editions_difficulty_settings(tmp_path, game_mode, creature_mode):
    java, bedrock = tmp_path / "java", tmp_path / "bedrock"
    java.mkdir()
    bedrock.mkdir()
    write_level(java, "profile", (0, 31, 0), game_mode, creature_mode)
    write_bedrock_level(bedrock, "profile", (0, 31, 0), game_mode, creature_mode)
    a = nbtlib.load(java / "level.dat")["Data"]
    b = nbtlib.File.parse(io.BytesIO((bedrock / "level.dat").read_bytes()[8:]), byteorder="little")
    expected = int(creature_mode in {"mixed", "hostile"} or
                   creature_mode == "default" and game_mode == "survival")
    assert int(a["Difficulty"]) == int(b["Difficulty"]) == expected
    assert int(b["WorldStartCount"]) >= 1
    assert str(a["GameRules"]["doMobSpawning"]) == str(game_mode == "survival").lower()
    assert int(b["domobspawning"]) == int(game_mode == "survival")


def test_streamed_java_and_bedrock_have_identical_creatures_and_valid_chunk_digests(tmp_path):
    heights, surfaces, extras, _ = flat_fixture(32, 20)
    surfaces[:, :12] = WATER
    java, bedrock = tmp_path / "java", tmp_path / "bedrock"
    a, b = export_worlds(java, bedrock, "creatures", heights, surfaces, extras, 10,
                         None, "creative", creature_mode="mixed", creature_density=64)
    database = read_database_copy(bedrock / "db", tmp_path / "independent-db")
    java_chunks = {(int(chunk["xPos"]), int(chunk["zPos"])): chunk
                   for path in (java / "region").glob("*.mca") for chunk in region_chunks(path)}
    entity_chunks = {tuple(map(int, chunk["Position"])): chunk["Entities"]
                     for path in (java / "entities").glob("*.mca") for chunk in region_chunks(path)}
    assert set(entity_chunks) == set(java_chunks)
    actual = Counter()
    actor_keys = set()
    for (cx, cz), entities in entity_chunks.items():
        digest = database[b"digp" + struct.pack("<ii", cx, cz)]
        assert len(digest) == len(entities) * 8
        for i, entity in enumerate(entities):
            key = b"actorprefix" + digest[i * 8:(i + 1) * 8]
            assert key not in actor_keys
            actor_keys.add(key)
            actor = nbtlib.File.parse(io.BytesIO(database[key]), byteorder="little")
            species = str(entity["id"])
            actual[species.removeprefix("minecraft:")] += 1
            assert str(actor["identifier"]) == species
            assert list(map(float, actor["Pos"])) == pytest.approx(list(map(float, entity["Pos"])), abs=1e-5)
            assert list(map(float, actor["Rotation"])) == pytest.approx(list(map(float, entity["Rotation"])))
            x, y, z = map(float, entity["Pos"])
            assert (math.floor(x / 16), math.floor(z / 16)) == (cx, cz)
            chunk = java_chunks[cx, cz]
            assert block_at(chunk, math.floor(x), math.floor(y), math.floor(z)) in {"minecraft:air", "minecraft:water"}
    assert actor_keys == {key for key in database if key.startswith(b"actorprefix")}
    assert actual == a["creatures"] == b["creatures"]
    assert b["records"] == 30 * b["chunks"] + len(actor_keys) + len(entity_chunks)
    assert a["creature_mode"] == b["creature_mode"] == "mixed"
    assert a["creature_density_per_chunk"] == b["creature_density_per_chunk"] == 64
