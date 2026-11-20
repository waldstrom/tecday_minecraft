"""Curated Swiss sources with explicit export and reference capabilities.

The registry is deliberately static: opening the dashboard does not issue a
request for every dataset. STAC discovery happens only for selected download
datasets. Map-only themes are never advertised as Minecraft importers.
"""
from __future__ import annotations

from copy import deepcopy

from .catalog import COLLECTIONS, IMAGE_ATTRIBUTION, IMAGERY_NOTE, SOURCES

SWISSTOPO = "Bundesamt für Landestopografie swisstopo"
BAFU = "Bundesamt für Umwelt BAFU"
OGD_BY = "https://opendata.swiss/de/terms-of-use/#terms_by"
SERVICE_TERMS = "https://www.geo.admin.ch/en/terms-of-use"


def _source(identifier, title, category, description, role, *, access="reference",
            dataset=None, collection=None, product_url=None, map_layer=None,
            provider=SWISSTOPO, license_url=None, attribution=None, semantic_source=None):
    return {
        "id": identifier, "title": title, "category": category,
        "description": description, "role": role, "access": access,
        "downloadable": access == "automatic", "dataset": dataset,
        "collection": collection or (COLLECTIONS.get(dataset) if dataset else None),
        "product_url": product_url or (SOURCES.get(dataset) if dataset else None),
        "map_layer": map_layer, "provider": provider,
        "license_url": license_url or (SOURCES["license"] if provider == SWISSTOPO else SERVICE_TERMS),
        "attribution": attribution or f"Quelle: {provider}",
        "semantic_source": semantic_source,
    }


SOURCE_REGISTRY = (
    _source("dem", "swissALTI3D", "Grundlagen",
        "Geländehöhen ohne Gebäude und Vegetation, als LV95-Höhenraster.",
        "Grundlage der realen Minecraft-Topografie", access="automatic", dataset="dem",
        map_layer="ch.swisstopo.swissalti3d-reliefschattierung"),
    _source("orthophoto", "SWISSIMAGE", "Grundlagen",
        "RGB-Luftbildmosaik: Pro Kachel das jüngste verfügbare Bildjahr, auf Wunsch mit Jahresgrenze. "
        "Kein flächendeckend einheitliches Sommerdatum; die Blockpalette nähert die Bildfarben an.",
        "Luftbildfarben für die sichtbare Oberfläche", access="automatic", dataset="orthophoto",
        map_layer="ch.swisstopo.swissimage", attribution=IMAGE_ATTRIBUTION),
    _source("buildings", "swissBUILDINGS3D 3.0 Beta", "Siedlung",
        "Dreidimensionale Gebäudekörper mit Dachgeometrien aus gekachelten File-Geodatabases.",
        "Gebäudevolumen und Dächer", access="automatic", dataset="buildings"),
    _source("tlm", "swissTLM3D", "Landschaft",
        "Gemeinsame Vektorquelle für Straßen, Bahnen, Gewässer, Wälder und weitere Bauwerke. "
        "Einmaliger nationaler Archivdownload, anschließend lokaler Zuschnitt.",
        "Funktionsflächen und Landschaftsobjekte", access="automatic", dataset="tlm",
        map_layer="ch.swisstopo.swisstlm3d-karte-farbe"),
    _source("surface", "swissSURFACE3D Raster", "Erweiterungen",
        "Oberflächenhöhen einschließlich Vegetation und Gebäuden. Optionales Expertenraster; "
        "die Differenz zu swissALTI3D kann Waldhöhen ergänzen.",
        "Optionale Ergänzung der Vegetationshöhen", access="automatic", dataset="surface",
        map_layer="ch.swisstopo.swisssurface3d-reliefschattierung-multidirektional"),
    _source("bathymetry", "swissBATHY3D", "Erweiterungen",
        "Seegrundhöhen für ausgewählte Seen, teilweise als ESRI-ASCII-Grid. "
        "Optionales Expertenraster mit regionaler Abdeckung; keine Messung des Wasserspiegels.",
        "Optionale Seegrundhöhen", access="automatic", dataset="bathymetry",
        map_layer="ch.swisstopo.swissbathy3d-reliefschattierung"),
    _source("tlm_water", "Seen und Fließgewässer", "Landschaft",
        "Wasserflächen und Gewässerachsen aus swissTLM3D erhalten Wasser- bzw. Gewässermaterialien.",
        "Funktionsmaterial hat Vorrang vor Luftbildfarbe", access="automatic", dataset="tlm",
        map_layer="ch.swisstopo.swisstlm3d-gewaessernetz"),
    _source("tlm_roads", "Straßen und Wege", "Siedlung",
        "Straßengeometrien und Verkehrsinformationen aus demselben swissTLM3D-Archiv.",
        "Erkennbare Verkehrsflächen", access="automatic", dataset="tlm",
        map_layer="ch.swisstopo.swisstlm3d-strassen"),
    _source("tlm_railways", "Eisenbahnen und Bahnflächen", "Siedlung",
        "Bahngleise und Verkehrsareale aus swissTLM3D behalten ihre funktionalen Materialien.",
        "Bahngeometrie und Schotterflächen", access="automatic", dataset="tlm",
        map_layer="ch.swisstopo.swisstlm3d-eisenbahnnetz"),
    _source("tlm_vegetation", "Wald und Einzelbäume", "Landschaft",
        "Wald, offener Wald, Gehölze, Obstgärten, Baumschulen und Reben aus den jeweiligen TLM-Objektklassen.",
        "Vegetationsklassen und Objekte; echte Höhen aus LFI", access="automatic", dataset="tlm",
        map_layer="ch.swisstopo.swisstlm3d-wald"),
    _source("tlm_structures", "Weitere Bauwerke", "Siedlung",
        "Unterstützte Bauwerksebenen aus swissTLM3D, etwa Stau-, Sport- und Verkehrsbauten. "
        "Es wird keine vollständige Abbildung jedes TLM-Objekttyps versprochen.",
        "Zusätzliche Bauwerksgeometrien", access="automatic", dataset="tlm"),
    _source("boundaries", "swissBOUNDARIES3D", "Orientierung",
        "Gemeindegrenzen als Orientierung für den Gebietsausschnitt.",
        "Kartenvergleich; keine Grenzblöcke im Export", access="map",
        collection="ch.swisstopo.swissboundaries3d",
        product_url="https://www.swisstopo.admin.ch/en/landscape-model-swissboundaries3d",
        map_layer="ch.swisstopo.swissboundaries3d-gemeinde-flaeche.fill"),
    _source("names", "swissNAMES3D", "Orientierung",
        "Geografische Namen von Orten, Bergen und Landschaftselementen.",
        "Kartenorientierung; keine automatisch gesetzten Schilder", access="map",
        collection="ch.swisstopo.swissnames3d",
        product_url="https://www.swisstopo.admin.ch/en/landscape-model-swissnames3d",
        map_layer="ch.swisstopo.swissnames3d"),
    _source("hiking", "Schweizer Wanderwege", "Orientierung",
        "Offizielles Wanderwegenetz zum Erkunden und Vergleichen des gewählten Ausschnitts.",
        "Kartenvergleich; Wegeimport erfolgt über swissTLM3D", access="map",
        collection="ch.swisstopo.swisstlm3d-wanderwege",
        product_url="https://data.geo.admin.ch/api/stac/v1/collections/ch.swisstopo.swisstlm3d-wanderwege",
        map_layer="ch.swisstopo.swisstlm3d-wanderwege"),
    _source("vegetation_height", "Vegetationshöhenmodell LFI", "Natur und Umwelt",
        "Echte Vegetationshöhen über Grund aus dem aktuellen nationalen 1-m-Mosaik. "
        "Nur der gewählte Ausschnitt wird aus dem COG geladen; verschiedene Aufnahmejahre.",
        "Bevorzugte Höhenquelle für Bäume und Sträucher", access="automatic", dataset="vegetation", provider=BAFU + " / WSL",
        collection="ch.bafu.landesforstinventar-vegetationshoehenmodell",
        product_url="https://www.envidat.ch/metadata/vegetation-height-model-nfi",
        license_url="https://opendefinition.org/licenses/odc-odbl/",
        attribution="Ginzler, C. (2021). Vegetation Height Model NFI. National Forest Inventory (NFI). https://doi.org/10.16904/1000001.1. WSL / BAFU.",
        map_layer="ch.bafu.landesforstinventar-vegetationshoehenmodell"),
    _source("forest_mix", "Waldmischungsgrad LFI", "Natur und Umwelt",
        "10-m-Raster mit modellierter Wahrscheinlichkeit der Laubbaumklasse. "
        "Dient als über mindestens 30 m gemittelte Orientierung für die Baumartenmischung; keine Einzelbaumvermessung.",
        "Laub- und Nadelbaummischung aus echtem Klassifikationsraster", access="automatic", dataset="forest_mix",
        provider=BAFU + " / WSL", product_url="https://www.envidat.ch/metadata/forest-type-nfi",
        license_url="https://www.envidat.ch/metadata/forest-type-nfi",
        attribution="Waser, L., Ginzler, C., Psomas, A., Rüetschi, M., Rehush, N. (2025). Forest Type NFI. https://doi.org/10.16904/1000001.7. WSL / BAFU.",
        map_layer="ch.bafu.landesforstinventar-waldmischungsgrad"),
    _source("habitat", "Lebensraumkarte Schweiz", "Natur und Umwelt",
        "TypoCH-Lebensraumklassen aus der offiziellen Karte v1.2 (2025). "
        "Eine begrenzte Gebietsabfrage liefert konkrete Polygone für Wiesen, Äcker, Reben, Wälder und weitere Lebensräume; Abfragelimits werden angezeigt.",
        "Semantische Boden- und Vegetationsklassen im Ausschnitt", access="automatic", dataset="habitat",
        provider=BAFU + " / WSL", product_url="https://www.envidat.ch/metadata/the-habitat-map-of-switzerland-v1_2-2025",
        license_url="https://creativecommons.org/licenses/by/4.0/",
        attribution="WSL / BAFU, The Habitat Map of Switzerland v1.2 2025. https://doi.org/10.16904/envidat.723. CC BY 4.0.",
        map_layer="ch.bafu.lebensraumkarte-schweiz"),
    _source("landscapes", "Landschaften und Naturdenkmäler (BLN)", "Natur und Umwelt",
        "Inventar national bedeutender Landschaften für Unterricht und Gebietsvergleich.",
        "Thematische Referenzkarte; verändert keine Blöcke", access="map", provider=BAFU,
        collection="ch.bafu.bundesinventare-bln", license_url=OGD_BY,
        product_url="https://data.geo.admin.ch/api/stac/v1/collections/ch.bafu.bundesinventare-bln",
        map_layer="ch.bafu.bundesinventare-bln"),
    _source("osm_waterways", "Gewässerflächen und Querungen", "Natur und Umwelt",
        "OSM-Flussufer und Seen mit Inseln, Brücken über Wasser, Tunnel, Durchlässe und kartierte Innenräume.",
        "Wasserblöcke und passierbare Bauwerke", access="aoi", semantic_source="osm_waterways",
        provider="OpenStreetMap contributors", attribution="© OpenStreetMap contributors, ODbL",
        license_url="https://www.openstreetmap.org/copyright", product_url="https://www.openstreetmap.org"),
    _source("wetlands", "Flachmoore von nationaler Bedeutung", "Natur und Umwelt",
        "Räumlich begrenzte Vektorabfrage der echten Inventarflächen. Moorboden ergänzt die Landschaft; "
        "keine Umwandlung des ganzen Schutzgebiets in Wasser.",
        "Feuchte Bodenmaterialien im gewählten Gebiet", access="aoi", semantic_source="wetlands", provider=BAFU,
        collection="ch.bafu.bundesinventare-flachmoore",
        product_url="https://data.geo.admin.ch/api/stac/v1/collections/ch.bafu.bundesinventare-flachmoore",
        map_layer="ch.bafu.bundesinventare-flachmoore"),
    _source("dry_grassland", "Trockenwiesen und -weiden", "Natur und Umwelt",
        "Inventarpolygone national bedeutender trockener Graslandlebensräume werden für den Ausschnitt eingelesen.",
        "Gras- und Bodenmaterialien für inventarisierte Trockenwiesen", access="aoi", semantic_source="dry_grasslands", provider=BAFU,
        collection="ch.bafu.bundesinventare-trockenwiesen_trockenweiden",
        product_url="https://data.geo.admin.ch/api/stac/v1/collections/ch.bafu.bundesinventare-trockenwiesen_trockenweiden",
        map_layer="ch.bafu.bundesinventare-trockenwiesen_trockenweiden"),
    _source("land_use", "Arealstatistik Schweiz", "Natur und Umwelt",
        "Statistische Landnutzung und Bodenbedeckung für den regionalen Vergleich. "
        "Die räumliche Auflösung eignet sich nicht für einzelne Minecraft-Blöcke.",
        "Thematische Referenzkarte; kein flächenscharfer Blockimport", access="map",
        provider="Bundesamt für Statistik BFS", collection="ch.bfs.arealstatistik",
        license_url="https://opendata.swiss/de/terms-of-use/#terms_by_ask",
        product_url="https://data.geo.admin.ch/api/stac/v1/collections/ch.bfs.arealstatistik",
        map_layer="ch.bfs.arealstatistik"),
    _source("transport_stops", "Haltestellen des öffentlichen Verkehrs", "Orientierung",
        "Offizielle BAV-Haltestellenpunkte werden im Gebiet eingelesen. Reine Betriebsstellen bleiben ausgeschlossen.",
        "Kleine Orientierungselemente an echten Haltepunkten; keine erfundenen Stationsgebäude", access="aoi", semantic_source="public_transport",
        provider="Bundesamt für Verkehr BAV", collection="ch.bav.haltestellen-oev", license_url=OGD_BY,
        product_url="https://data.geo.admin.ch/api/stac/v1/collections/ch.bav.haltestellen-oev",
        map_layer="ch.bav.haltestellen-oev"),
    _source("satellite", "swissEO Sentinel-2", "Weitere Daten",
        "Satellitendaten für saisonale Vergleiche auf 10–60 m Rasterweite. "
        "Sie ersetzen kein hochauflösendes SWISSIMAGE-Orthofoto.",
        "Datenrecherche; kein automatischer Import", collection="ch.swisstopo.swisseo_s2-sr_v200",
        product_url="https://www.swisstopo.admin.ch/en/satelliteimage-swisseo-s2-sr",
        license_url="https://www.swisstopo.admin.ch/en/satelliteimage-swisseo-s2-sr",
        attribution="© swisstopo, Contains modified Copernicus Sentinel data [Year]"),
    _source("geology", "swissGEOCOVER2D / GeoCover", "Weitere Daten",
        "Geologische Vektordaten als Grundlage eigener Unterrichtsideen zu Gesteinen und Untergrund.",
        "Kartenvergleich; keine geologische Untergrundsimulation", access="map",
        collection="ch.swisstopo.geologie-geocover",
        product_url="https://data.geo.admin.ch/api/stac/v1/collections/ch.swisstopo.geologie-geocover",
        map_layer="ch.swisstopo.geologie-geocover"),
    _source("glacier_inventory", "GLAMOS Gletscherinventar SGI2023", "Weitere Daten",
        "Gletscherumrisse, Schuttbedeckung und Eisscheiden mit Bildständen 2021–2024; Release 2026.",
        "Datenrecherche und geeigneter lokaler Import; kein automatischer historischer Gletscherumbau",
        provider="GLAMOS / ETH Zürich / Universitäten Zürich und Freiburg",
        product_url="https://doi.glamos.ch/data/inventory/inventory_sgi2023_r2026.html",
        license_url="https://creativecommons.org/licenses/by/4.0/",
        attribution="GLAMOS (2026). Swiss Glacier Inventory 2023, release 2026. Glacier Monitoring Switzerland."),
    _source("glacier_thickness", "Swiss Glacier Thickness", "Weitere Daten",
        "ETH-Forschungsdaten zu gemessenen und modellierten Eisdicken; eigenständige Zeitstände und Unsicherheiten.",
        "Datenrecherche; kein automatischer Eisdicken- oder Gletscherbettimport", provider="ETH Zürich / VAW",
        product_url="https://doi.org/10.3929/ethz-b-000434697",
        license_url="https://www.research-collection.ethz.ch/items/cafaa32a-0a93-4909-b4ac-4feb2b5215fb",
        attribution="Grab, M. (2020). Swiss Glacier Thickness – Release 2020. ETH Zürich."),
    _source("solar_roofs", "sonnendach.ch – Dachflächen", "Weitere Daten",
        "Offizielle Dachflächen und Solar-Eignungsinformationen als zusätzliche Recherchequelle.",
        "Referenz; Gebäudegeometrie im Export stammt aus swissBUILDINGS3D", provider="Bundesamt für Energie BFE",
        product_url="https://api3.geo.admin.ch/rest/services/ech/MapServer/ch.bfe.solarenergie-eignung-daecher",
        license_url="https://www.geo.admin.ch/en/terms-of-use"),
    _source("cadastral_survey", "Amtliche Vermessung – Kantone", "Weitere Daten",
        "Kantonale Bodenbedeckung, Gebäude und weitere Vermessungsebenen über geodienste.ch. "
        "Verfügbarkeit und Nutzungsbedingungen sind kantonsabhängig.",
        "Datenrecherche und geeigneter lokaler Import; kein pauschaler WFS-Vollimport", provider="Kantone / KGK",
        product_url="https://geodienste.ch/services/av?locale=de",
        license_url="https://geodienste.ch/services/av?locale=de"),
    _source("agricultural_units", "Landwirtschaftliche Bewirtschaftungseinheiten", "Weitere Daten",
        "Kantonale Bewirtschaftungsflächen mit eigenen Datenständen; eine Betriebsgrenze allein beweist keine aktuelle Kultur.",
        "Datenrecherche; Acker- und Rebenklassen nutzt der Export aus TLM und Lebensraumkarte", provider="Kantone / KGK",
        product_url="https://www.geodienste.ch/services/lwb_bewirtschaftungseinheit?locale=de",
        license_url="https://www.geodienste.ch/services/lwb_bewirtschaftungseinheit?locale=de"),
    _source("geocat", "geocat.ch – Bund und Kantone", "Weitere Daten",
        "Schweizer Geodatenkatalog für zusätzliche kantonale und kommunale Daten. "
        "Format, Abdeckung und Nutzungsbedingungen sind je Datensatz zu prüfen.",
        "Offizieller Recherchezugang für weitere Quellen",
        product_url="https://www.geocat.ch/", license_url=SERVICE_TERMS),
    _source("opendata", "opendata.swiss", "Weitere Daten",
        "Offenes Datenportal der Schweiz mit Metadaten und datensatzspezifischen Nutzungsbedingungen.",
        "Recherche nach weiteren offenen Daten",
        provider="Geschäftsstelle Open Government Data / BFS", product_url="https://opendata.swiss/de/",
        license_url="https://opendata.swiss/de/terms-of-use/"),
    _source("local", "Eigene und kantonale Geodaten", "Weitere Daten",
        "Vorhandene GeoTIFF-, GeoPackage-, Shapefile-, GeoJSON- oder FileGDB-Dateien lassen sich "
        "passenden vorhandenen Importkategorien zuordnen. Attributschema und CRS müssen geeignet sein.",
        "Lokaler Import in vorhandene Datenkategorien", access="local",
        provider="Jeweilige Datenherausgeber", license_url="https://opendata.swiss/de/terms-of-use/",
        attribution="Quellen und Nutzungsrechte der lokalen Daten ergänzen"),
)

PRESETS = (
    {"id": "quick", "title": "Luftbild und Gelände",
     "description": "Kompakter Einstieg mit realer Topografie und Luftbildfarben.",
     "datasets": ["dem", "orthophoto", "vegetation", "forest_mix", "habitat"], "optional_datasets": ["buildings", "tlm"]},
    {"id": "settlement", "title": "Ort mit Gebäuden",
     "description": "Gelände, Luftbildfarben und dreidimensionale Gebäude.",
     "datasets": ["dem", "orthophoto", "buildings", "vegetation", "forest_mix", "habitat"], "optional_datasets": ["tlm", "surface"]},
    {"id": "landscape", "title": "Landschaft mit Funktionen",
     "description": "Zusätzlich Wasser, Wege, Bahnen und Vegetation aus dem nationalen TLM-Archiv.",
     "datasets": ["dem", "orthophoto", "buildings", "tlm", "vegetation", "forest_mix", "habitat"],
     "optional_datasets": ["surface", "bathymetry"]},
)


def get_source_catalog() -> dict:
    """Return JSON-ready data without sharing mutable state with callers."""
    return deepcopy({"sources": list(SOURCE_REGISTRY), "presets": list(PRESETS),
                     "checked_on": "2026-11-19", "imagery_note": IMAGERY_NOTE,
                     "access_labels": {"automatic": "Im Weltexport", "map": "Kartenvergleich",
                                       "aoi": "Gebietsdaten im Weltexport", "reference": "Datenrecherche", "local": "Lokaler Import"}})


def map_layer_ids() -> set[str]:
    """Verified WMS layer IDs for the local map proxy allowlist."""
    return {source["map_layer"] for source in SOURCE_REGISTRY if source["map_layer"]}
