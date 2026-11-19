import pytest
from shapely.geometry import box, mapping, shape

from geocraft import semantic_sources as module

BOUNDS = [2630000, 1268000, 2630256, 1268256]


def item(identifier, geometry, properties=None, layer=None):
    return {"type": "Feature", "featureId": identifier, "layerBodId": layer or module.SEMANTIC_SOURCES["wetlands"]["layer"],
            "geometry": mapping(geometry), "properties": properties or {"name": "Moor"}}


def test_exact_aoi_clipping_provenance_and_optional_source_failure(monkeypatch):
    def fetch(layer, bounds, cancelled):
        assert list(bounds) == BOUNDS
        if layer == module.SEMANTIC_SOURCES["dry_grasslands"]["layer"]:
            raise ValueError("offline")
        return [item(1, box(2629900, 1267900, 2630100, 1268100))]
    monkeypatch.setattr(module, "_fetch_layer", fetch)
    result = module.fetch_semantic_features(BOUNDS, ["wetlands", "dry_grasslands"])
    assert len(result["features"]["features"]) == 1
    feature = result["features"]["features"][0]
    assert shape(feature["geometry"]).bounds == (2630000, 1268000, 2630100, 1268100)
    assert feature["properties"]["_semantic_material"] == "minecraft:mud"
    assert result["sources"][0]["license_url"] and result["sources"][1]["status"] == "unavailable"
    assert "offline" in result["warnings"][0]


def test_limit_is_reported_without_national_pagination(monkeypatch):
    calls = []
    def fetch(*args):
        calls.append(args)
        return [item(i, box(*BOUNDS)) for i in range(200)]
    monkeypatch.setattr(module, "_fetch_layer", fetch)
    result = module.fetch_semantic_features(BOUNDS, ["wetlands", "wetlands"])
    assert len(calls) == 1 and len(result["features"]["features"]) == 200
    assert result["sources"][0]["status"] == "possibly_truncated"
    assert result["warnings"]


def test_bav_operational_points_are_not_invented_as_passenger_stops(monkeypatch):
    from shapely.geometry import Point
    layer = module.SEMANTIC_SOURCES["public_transport"]["layer"]
    records = [item(1, Point(2630100, 1268100), {"betriebspunkttyp_de": "Haltestelle"}, layer),
               item(2, Point(2630100, 1268100), {"betriebspunkttyp_de": "Gleisende"}, layer)]
    monkeypatch.setattr(module, "_fetch_layer", lambda *args: records)
    result = module.fetch_semantic_features(BOUNDS, ["public_transport"])
    assert len(result["features"]["features"]) == 1
    assert result["features"]["features"][0]["id"] == "public_transport:1"


def test_unknown_sources_oversize_aoi_and_cancellation_are_not_silently_accepted():
    with pytest.raises(ValueError, match="Unbekannte"):
        module.fetch_semantic_features(BOUNDS, ["anything"])
    with pytest.raises(ValueError, match="4096"):
        module.fetch_semantic_features([2630000, 1268000, 2640000, 1278000], ["wetlands"])
    with pytest.raises(InterruptedError):
        module.fetch_semantic_features(BOUNDS, ["wetlands"], cancelled=lambda: True)
