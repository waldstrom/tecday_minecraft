from geocraft.catalog import COLLECTIONS
from geocraft.sources import get_source_catalog, map_layer_ids


def test_sources_distinguish_functional_imports_from_map_context():
    catalog = get_source_catalog()
    sources = catalog["sources"]
    assert len({source["id"] for source in sources}) == len(sources)
    automatic = [source for source in sources if source["access"] == "automatic"]
    assert {source["dataset"] for source in automatic} == set(COLLECTIONS)
    for source in sources:
        assert source["downloadable"] is (source["access"] == "automatic")
        if source["downloadable"]:
            assert source["collection"] == COLLECTIONS[source["dataset"]]
        else:
            assert source["dataset"] is None
        assert source["attribution"] and source["license_url"].startswith("https://")
    themes = [source for source in automatic if source["id"].startswith("tlm_")]
    assert len(themes) >= 4
    assert {source["dataset"] for source in themes} == {"tlm"}


def test_presets_only_enable_implemented_datasets_and_have_terrain():
    for preset in get_source_catalog()["presets"]:
        assert "dem" in preset["datasets"]
        assert set(preset["datasets"] + preset["optional_datasets"]) <= set(COLLECTIONS)
        assert not set(preset["datasets"]) & set(preset["optional_datasets"])
    assert "tlm" not in get_source_catalog()["presets"][0]["datasets"]


def test_catalog_is_detached_and_map_allowlist_contains_only_known_layers():
    first = get_source_catalog()
    first["sources"][0]["title"] = "mutated"
    first["presets"][0]["datasets"].clear()
    second = get_source_catalog()
    assert second["sources"][0]["title"] != "mutated"
    assert second["presets"][0]["datasets"]
    assert "ch.swisstopo.swissimage" in map_layer_ids()
    assert all(layer.startswith("ch.") for layer in map_layer_ids())
    assert "70 %" in second["imagery_note"]
