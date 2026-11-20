import pytest

from geocraft.semantics import DOMAINS, TLM_LAYER_NAMES, classify_feature, layer_name


def classify(layer, code, **properties):
    return classify_feature(layer, {"OBJEKTART": code, **properties})


@pytest.mark.parametrize("layer", TLM_LAYER_NAMES)
def test_every_verified_numeric_domain_has_same_rule_as_decoded_label(layer):
    for code, label in DOMAINS[layer].items():
        assert classify(layer, code) == classify(layer, label)
        assert classify(layer, code) is not None


def test_numeric_values_do_not_cross_layer_domains_or_guess_local_schema():
    assert classify("TLM_BODENBEDECKUNG", 5).material == "minecraft:water"
    assert classify("TLM_NUTZUNGSAREAL", 5).class_name == "industrial_area"
    assert classify("TLM_NUTZUNGSAREAL", 10).class_name == "quarry"
    assert classify("TLM_BODENBEDECKUNG", 10).class_name == "lake"
    assert classify("custom_landcover", 5) is None
    assert classify("TLM_BODENBEDECKUNG", 999997) is None


def test_real_traffic_geometry_is_distinguished_from_large_site_boundaries():
    assert classify("TLM_VERKEHRSAREAL", 0).material == "minecraft:grass_block"
    assert classify("TLM_VERKEHRSBAUTE_PLY", 3).class_name == "paved_runway"
    assert classify("TLM_VERKEHRSAREAL", 3).class_name == "railway_yard"
    assert classify("TLM_VERKEHRSAREAL", 5).class_name == "parking"
    assert classify("TLM_FREIZEITAREAL", 4).material != "minecraft:water"
    assert classify("TLM_STAUBAUTE", 2).material == "minecraft:water"


def test_dams_pipes_dry_channels_and_reference_lines_are_not_painted_as_water():
    assert classify("TLM_STAUBAUTE", 0).material == "minecraft:stone_bricks"
    assert classify("TLM_STAUBAUTE", 3).class_name == "weir"
    assert classify("TLM_FLIESSGEWAESSER", 7).material == "minecraft:gravel"
    assert classify("TLM_FLIESSGEWAESSER", 1).class_name == "pressure_pipe"
    assert classify("TLM_FLIESSGEWAESSER", 3).skip
    assert classify("TLM_FLIESSGEWAESSER", 6).skip
    assert classify("TLM_STEHENDES_GEWAESSER", 0).skip


def test_road_surface_width_and_layer_specific_tunnel_codes():
    assert classify("TLM_STRASSE", 9, BELAGSART=100).material == "minecraft:gray_concrete"
    assert classify("TLM_STRASSE", 9, BELAGSART=200).material == "minecraft:gravel"
    assert classify("TLM_STRASSE", 16, BELAGSART=200).material == "minecraft:dirt_path"
    assert classify("TLM_STRASSE", 9).buffer_m > classify("TLM_STRASSE", 16).buffer_m
    assert classify("TLM_STRASSE", 9, KUNSTBAUTE=200).preserve_z
    assert classify("TLM_STRASSE", 9, KUNSTBAUTE=1000).class_name == "road_tunnel"
    assert not classify("TLM_STRASSE", 9, KUNSTBAUTE=800).skip
    assert classify("TLM_EISENBAHN", 0, KUNSTBAUTE=800).class_name == "rail_tunnel"
    assert classify("TLM_EISENBAHN", 0, KUNSTBAUTE=500).preserve_z


def test_vegetation_rules_do_not_invent_species_from_forest_class():
    assert classify("TLM_BODENBEDECKUNG", 12).forest
    assert classify("TLM_BODENBEDECKUNG", 12).tree_kind == "mixed"
    assert classify("TLM_NUTZUNGSAREAL", 15).tree_kind == "orchard"
    assert classify("TLM_NUTZUNGSAREAL", 17).tree_kind == "vineyard"
    assert classify("TLM_NUTZUNGSAREAL", 24).tree_kind is None
    assert layer_name("swisstlm3d.TLM_NUTZUNGSAREAL") == "TLM_NUTZUNGSAREAL"


def test_imported_inventories_have_effects_but_do_not_become_lakes():
    wetland = classify_feature("arbitrary", {"_semantic_source": "wetlands"})
    stop = classify_feature("arbitrary", {"_semantic_source": "public_transport"})
    assert wetland.material == "minecraft:mud"
    assert wetland.priority < classify("TLM_BODENBEDECKUNG", 10).priority
    assert stop.category == "points" and stop.height_m == 2


def test_qualified_tlm_road_layer_reaches_semantic_vector_reader(tmp_path):
    import geopandas as gpd
    from shapely.geometry import LineString
    from geocraft.processing import _matches_layer, _vector_features

    layer = "swisstlm3d.TLM_STRASSE"
    bounds = [2630000, 1267000, 2630064, 1267064]
    path = tmp_path / "qualified_tlm.gpkg"
    gpd.GeoDataFrame({"OBJEKTART": [9], "KUNSTBAUTE": [1000]},
                     geometry=[LineString([(2630004, 1267004), (2630056, 1267056)])],
                     crs=2056).to_file(path, layer=layer, driver="GPKG")
    assert _matches_layer(layer, "semantics")
    features = list(_vector_features([path], "semantics", bounds, [], lambda: False, [path]))
    assert len(features) == 1
    assert features[0]["layer"] == layer
    # The route must go to the underground writer.
    assert classify_feature(features[0]["layer"], features[0]["properties"]).class_name == "road_tunnel"


def test_symbolic_wall_height_creates_blocks_above_ground_only():
    import numpy as np
    from geocraft.minecraft import MIN_Y, STONE_BRICKS, VoxelExtras
    from geocraft.processing import _extrude_symbolic_wall

    rule = classify("TLM_MAUER", 0)
    assert rule.class_name == "wall" and rule.height_m == 2
    extras = VoxelExtras(8, 8)
    heights = np.full((8, 8), 48, dtype="int16")
    selected = np.array([[True, False]], dtype=bool)
    _extrude_symbolic_wall(extras, heights, slice(2, 3), slice(4, 6),
                           selected, rule, 1, 1, STONE_BRICKS, lambda: False)
    assert extras.count == 2
    assert {block for chunk in extras.chunks.values() for block in chunk.values()} == {STONE_BRICKS}
    assert {((key >> 8) + MIN_Y) for chunk in extras.chunks.values() for key in chunk} == {49, 50}
