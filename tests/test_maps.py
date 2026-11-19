"""Map preview contract: safe selection and real image validation, no network."""
import io
from unittest.mock import patch

import pytest
from PIL import Image

from geocraft import maps
from geocraft.catalog import CatalogError


class Response:
    def __init__(self, content, media_type="image/png"):
        self.content = content
        self.headers = {"Content-Type": media_type}

    def __enter__(self):
        return self

    def __exit__(self, *_):
        return None

    def iter_content(self, chunk_size):
        yield self.content


@pytest.fixture(autouse=True)
def empty_cache():
    maps._cache.clear()
    yield
    maps._cache.clear()


def test_map_preserves_lv95_axis_order_and_caches_validated_image():
    image = io.BytesIO()
    Image.new("RGB", (256, 256), (35, 80, 120)).save(image, "PNG")
    with patch("geocraft.maps._request", return_value=Response(image.getvalue())) as request:
        content = maps.map_preview("2630000,1267000,2630256,1267256", size=256)
        again = maps.map_preview("2630000,1267000,2630256,1267256", size=256)
    assert content == again
    assert request.call_count == 1
    assert request.call_args.args[1] == "https://wms.geo.admin.ch/"
    params = request.call_args.kwargs["params"]
    assert params["CRS"] == "EPSG:2056"
    assert params["BBOX"] == "2630000.0,1267000.0,2630256.0,1267256.0"
    assert params["LAYERS"] == "ch.swisstopo.swissimage"
    assert Image.open(io.BytesIO(content)).getpixel((0, 0)) == (35, 80, 120)


@pytest.mark.parametrize("bbox,layer,size", [
    ("nan,1267000,2630256,1267256", "map", 256),
    ("7,47,8,48", "map", 256),
    ("2630000,1267000,2630256,1267256", "https://example.com/", 256),
    ("2630000,1267000,2630256,1267256", "orthophoto", 9000),
])
def test_invalid_preview_requests_do_not_contact_network(bbox, layer, size):
    with patch("geocraft.maps._request") as request:
        with pytest.raises(ValueError):
            maps.map_preview(bbox, layer, size)
    request.assert_not_called()


def test_wms_service_exception_does_not_become_fake_image():
    with patch("geocraft.maps._request", return_value=Response(b"<ServiceException/>", "text/xml")):
        with pytest.raises(CatalogError, match="kein Kartenbild"):
            maps.map_preview("2630000,1267000,2630256,1267256", size=256)
    assert not maps._cache


def test_image_size_and_payload_are_checked():
    image = io.BytesIO()
    Image.new("RGB", (512, 512)).save(image, "PNG")
    with patch("geocraft.maps._request", return_value=Response(image.getvalue())):
        with pytest.raises(CatalogError, match="Bildgröße"):
            maps.map_preview("2630000,1267000,2630256,1267256", size=256)
    with patch("geocraft.maps._request", return_value=Response(b"not a real image")):
        with pytest.raises(CatalogError, match="nicht gelesen"):
            maps.map_preview("2630000,1267000,2630256,1267256", size=256)
