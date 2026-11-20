"""Layer-specific material rules for verified Swiss geodata classes.

Numeric domains below follow the official swissTLM3D 2.4 object catalogue
(24 February 2026), chapters 3–8. Materials, widths and symbolic heights are
rendering choices, not additional measurements. A class in one TLM layer never
borrows the numeric domain of another layer.
"""
from __future__ import annotations

from dataclasses import dataclass, replace
import math
import re
import unicodedata

SCHEMA_URL = "https://www.swisstopo.admin.ch/dam/de/sd-web/A3kQ2dAgenqG/2026-02%20swissTLM3D%202.4%20OK-DE.pdf"


@dataclass(frozen=True)
class SemanticRule:
    class_name: str
    material: str
    priority: int
    category: str = "landcover"
    buffer_m: float = 0
    protect_color: bool = True
    tree_kind: str | None = None
    height_m: float | None = None
    skip: bool = False
    preserve_z: bool = False
    photo_family: str | None = None

    @property
    def forest(self):
        return self.class_name in ("forest", "open_forest", "scrub", "woodland")


def _rule(name, material, priority, category="landcover", **kwargs):
    return SemanticRule(name, "minecraft:" + material, priority, category, **kwargs)


DOMAINS = {
    "TLM_BODENBEDECKUNG": {1: "Fels", 2: "Fels locker", 3: "Felsbloecke", 4: "Felsbloecke locker",
        5: "Fliessgewaesser", 6: "Gebueschwald", 7: "Lockergestein", 8: "Lockergestein locker",
        9: "Gletscher", 10: "Stehende Gewaesser", 11: "Feuchtgebiet", 12: "Wald",
        13: "Wald offen", 14: "Gehoelzflaeche", 15: "Schneefeld Toteis"},
    "TLM_NUTZUNGSAREAL": {0: "Abwasserreinigungsareal", 2: "Antennenareal", 3: "Baumschule",
        4: "Deponieareal", 5: "Kraftwerkareal", 6: "Friedhof", 7: "Historisches Areal",
        9: "Kehrichtverbrennungsareal", 10: "Abbauareal", 11: "Klosterareal",
        13: "Massnahmenvollzugsanstaltsareal", 14: "Messeareal", 15: "Obstanlage",
        16: "Oeffentliches Parkareal", 17: "Reben", 18: "Schrebergartenareal",
        19: "Schul- und Hochschulareal", 21: "Spitalareal", 23: "Unterwerkareal",
        24: "Wald nicht bestockt", 25: "Truppenuebungsplatz"},
    "TLM_FREIZEITAREAL": {0: "Campingplatzareal", 1: "Freizeitanlagenareal", 2: "Golfplatzareal",
        3: "Pferderennbahnareal", 4: "Schwimmbadareal", 5: "Sportplatzareal", 6: "Standplatzareal", 7: "Zooareal"},
    "TLM_VERKEHRSAREAL": {0: "Flughafenareal", 1: "Flugplatzareal", 2: "Flugfeldareal",
        3: "Gleisareal", 4: "Heliport", 5: "Oeffentliches Parkplatzareal", 6: "Rastplatzareal",
        7: "Privates Fahrareal", 8: "Verkehrsflaeche", 10: "Privates Parkplatzareal"},
    "TLM_STRASSE": {0: "Ausfahrt", 1: "Einfahrt", 2: "Autobahn", 3: "Raststaette", 4: "Verbindung",
        5: "Zufahrt", 6: "Dienstzufahrt", 8: "10m Strasse", 9: "6m Strasse", 10: "4m Strasse",
        11: "3m Strasse", 12: "Platz", 13: "Autozug", 14: "Faehre", 15: "2m Weg", 16: "1m Weg",
        17: "1m Wegfragment", 18: "2m Wegfragment", 19: "Markierte Spur", 20: "8m Strasse",
        21: "Autostrasse", 22: "Klettersteig", 23: "Provisorium"},
    "TLM_EISENBAHN": {0: "Normalspur", 2: "Schmalspur", 4: "Schmalspur mit Normalspur", 5: "Kleinbahn"},
    "TLM_FLIESSGEWAESSER": {0: "Bisse Suone", 1: "Druckleitung einfach", 2: "Druckleitung mehrfach",
        3: "Druckstollen", 4: "Fliessgewaesser", 6: "Seeachse", 7: "Trockenrinne"},
    "TLM_STEHENDES_GEWAESSER": {0: "Seeinsel", 1: "See (Seeuferlinie)"},
    "TLM_MAUER": {0: "Mauer"},
    "TLM_VERBAUUNG": {0: "Gewaesserverbauung", 1: "Schutzverbauung", 3: "Trockenmauer"},
    "TLM_SPORTBAUTE_LIN": {0: "Bobbahn", 1: "Laufbahn", 2: "Pferderennbahn", 3: "Rodelbahn",
        4: "Scheibenstand", 5: "Skisprungschanze"},
    "TLM_SPORTBAUTE_PLY": {0: "Sportplatz"},
    "TLM_VERKEHRSBAUTE_LIN": {0: "Hafensteg"},
    "TLM_VERKEHRSBAUTE_PLY": {2: "Graspiste", 3: "Hartbelagpiste", 4: "Perron",
        5: "Rollfeld Gras", 6: "Rollfeld Hartbelag", 7: "Schleuse"},
    "TLM_STAUBAUTE": {0: "Staumauer", 1: "Staudamm", 2: "Wasserbecken", 3: "Wehr", 4: "Schutzdamm"},
    "TLM_EINZELBAUM": {1: "Einzelbaum"},
}
TLM_LAYER_NAMES = tuple(DOMAINS)

ROAD_STRUCTURE = {100: "Keine", 200: "Bruecke", 300: "Bruecke mit Galerie", 400: "Gedeckte Bruecke",
    450: "Bruecke mit Treppe", 500: "Staudamm", 600: "Steg", 700: "Galerie", 800: "Staumauer, Wehr",
    900: "Treppe", 1000: "Tunnel", 1100: "Unterfuehrung", 1200: "Unterfuehrung mit Treppe",
    1300: "Furt", 1400: "in/auf Gebaeude"}
RAIL_STRUCTURE = {100: "Keine", 200: "Bruecke", 300: "Bruecke mit Galerie", 400: "Galerie",
    500: "Gedeckte Bruecke", 600: "Staudamm", 700: "Staumauer / Wehr", 800: "Tunnel",
    900: "Unterfuehrung", 1000: "in/auf Gebaeude"}


def _normal(value):
    value = str(value).casefold().replace("ä", "ae").replace("ö", "oe").replace("ü", "ue").replace("ß", "ss")
    value = "".join(c for c in unicodedata.normalize("NFKD", value) if not unicodedata.combining(c))
    return re.sub(r"[^a-z0-9]+", " ", value).strip()


def _get(properties, *keys):
    values = {str(key).casefold(): value for key, value in properties.items()}
    for key in keys:
        value = values.get(key.casefold())
        if value is not None and str(value) not in ("", "None", "nan", "<NA>"):
            return value
    return None


def layer_name(layer):
    normalized = _normal(layer)
    for known in sorted(DOMAINS, key=len, reverse=True):
        if normalized == _normal(known) or normalized.endswith(" " + _normal(known)):
            return known
    if normalized.endswith("tlm einzelbaum gebuesch"):
        return "TLM_EINZELBAUM"
    return None


def _code(value, domain):
    if value is None:
        return None
    try:
        number = float(value)
        if math.isfinite(number) and number.is_integer():
            return int(number) if int(number) in domain else None
    except (TypeError, ValueError):
        pass
    normalized = _normal(value)
    return next((code for code, label in domain.items() if _normal(label) == normalized), None)


def classify_feature(layer, properties, geometry_type=None):
    """Return a verified semantic rule; unknown numeric schemas return None."""
    source = _get(properties, "_semantic_source")
    if source == "osm_waterways":
        kind = properties.get("_osm_kind")
        if kind == "surface_water":
            return _rule(kind, "water", 80, "water")
        if kind in ("road_bridge", "rail_bridge", "road_tunnel", "rail_tunnel", "culvert"):
            rail = kind.startswith("rail")
            minor = properties.get("highway") in ("steps", "footway", "path", "cycleway", "pedestrian")
            try:
                width = float(str(properties.get("width")).removesuffix(" m"))
                if not math.isfinite(width):
                    raise ValueError
            except (TypeError, ValueError):
                width = 2 if minor or kind == "culvert" else 3 if rail else 6
            return _rule(kind, "gravel" if rail else "cobblestone", 100, "railways" if rail else "structures",
                         buffer_m=max(.6, min(12., width / 2)), preserve_z=True)
        return None
    if source in ("wetlands", "dry_grasslands", "public_transport"):
        from .semantic_sources import SEMANTIC_SOURCES
        spec = SEMANTIC_SOURCES[source]
        return SemanticRule(spec["class_name"], spec["material"], spec["priority"], spec["category"],
            buffer_m=1 if source == "public_transport" else 0,
            height_m=2 if source == "public_transport" else None,
            photo_family="vegetation" if source == "dry_grasslands" else None)
    known = layer_name(layer)
    if known is None:
        return None
    code = _code(_get(properties, "OBJEKTART_TXT", "OBJEKTART_T", "OBJECTTYPE_TXT", "OBJEKTART", "OBJECTART"), DOMAINS[known])
    if code is None:
        return None
    if known == "TLM_BODENBEDECKUNG":
        return {
            1: _rule("rock", "stone", 55), 2: _rule("open_rock", "andesite", 52),
            3: _rule("boulders", "cobblestone", 56), 4: _rule("open_boulders", "cobblestone", 53),
            5: _rule("river", "water", 80, "water"),
            6: _rule("scrub", "coarse_dirt", 40, tree_kind="shrub", photo_family="vegetation"),
            7: _rule("scree", "gravel", 54), 8: _rule("open_scree", "gravel", 51),
            9: _rule("glacier", "ice", 75), 10: _rule("lake", "water", 80, "water"),
            11: _rule("wetland", "mud", 45),
            12: _rule("forest", "podzol", 40, tree_kind="mixed", photo_family="vegetation"),
            13: _rule("open_forest", "grass_block", 38, tree_kind="mixed", photo_family="vegetation"),
            14: _rule("woodland", "coarse_dirt", 39, tree_kind="mixed", photo_family="vegetation"),
            15: _rule("snowfield", "snow_block", 76),
        }[code]
    if known == "TLM_NUTZUNGSAREAL":
        if code in (0, 2, 5, 9, 14, 23):
            return _rule("industrial_area", "light_gray_concrete", 18, photo_family="built")
        if code == 3:
            return _rule("tree_nursery", "coarse_dirt", 32, tree_kind="orchard", photo_family="vegetation")
        if code == 4:
            return _rule("landfill", "coarse_dirt", 28)
        if code == 10:
            return _rule("quarry", "gravel", 50)
        if code == 15:
            return _rule("orchard", "grass_block", 33, tree_kind="orchard", photo_family="vegetation")
        if code == 17:
            return _rule("vineyard", "coarse_dirt", 34, tree_kind="vineyard", photo_family="vegetation")
        if code == 18:
            return _rule("allotments", "dirt", 30, photo_family="vegetation")
        if code == 24:
            return _rule("forest_clearing", "grass_block", 36, photo_family="vegetation")
        if code in (6, 16):
            return _rule("cemetery" if code == 6 else "park", "grass_block", 22, photo_family="vegetation")
        return _rule("institutional_area", "grass_block", 15, photo_family="vegetation")
    if known == "TLM_FREIZEITAREAL":
        names = {0: "camping", 1: "leisure", 2: "golf", 3: "horse_racing_area", 4: "pool_area",
                 5: "sports_area", 6: "permanent_camping", 7: "zoo"}
        # A swimming-pool *area* contains lawns and buildings. Only the actual
        # Wasserbecken geometry is water; likewise airports are not all tarmac.
        return _rule(names[code], "grass_block", 20, photo_family="vegetation")
    if known == "TLM_VERKEHRSAREAL":
        if code == 3:
            return _rule("railway_yard", "gravel", 86, "railways")
        if code in (5, 10):
            return _rule("parking", "gray_concrete", 82, "roads")
        if code in (4, 7, 8):
            return _rule("traffic_area", "gray_concrete", 81, "roads")
        return _rule("airport_area" if code in (0, 1, 2) else "rest_area", "grass_block", 16,
                     photo_family="vegetation")
    if known in ("TLM_STRASSE", "TLM_EISENBAHN"):
        railway = known == "TLM_EISENBAHN"
        domain = RAIL_STRUCTURE if railway else ROAD_STRUCTURE
        structure = _code(_get(properties, "KUNSTBAUTE_TXT", "KUNSTBAUTE"), domain)
        tunnels = (800, 900) if railway else (1000, 1100, 1200)
        bridges = (200, 300, 500) if railway else (200, 300, 400, 450, 600)
        if structure == (1000 if railway else 1400) or (not railway and code in (4, 13, 14, 19, 23)):
            return _rule("underground_or_virtual", "stone", 0, skip=True)
        if railway:
            base = _rule("railway", "gravel", 95, "railways", buffer_m=1.25)
        else:
            widths = {0: 4, 1: 4, 2: 8, 3: 4, 5: 4, 6: 3, 8: 10, 9: 6, 10: 4, 11: 3,
                      12: 4, 15: 2, 16: 1, 17: 1, 18: 2, 20: 8, 21: 8, 22: 1}
            natural = _code(_get(properties, "BELAGSART_TXT", "BELAGSART"), {100: "Hart", 200: "Natur"})
            path = code in (15, 16, 17, 18, 22)
            material = "dirt_path" if path and natural != 100 else "gravel" if natural == 200 else "gray_concrete"
            base = _rule("path" if path else "road", material, 90, "roads", buffer_m=widths.get(code, 3) / 2)
        if structure in tunnels:
            return replace(base, class_name="rail_tunnel" if railway else "road_tunnel", preserve_z=True)
        if structure in bridges:
            return replace(base, class_name="rail_bridge" if railway else "road_bridge", priority=100, preserve_z=True)
        if not railway and structure == 1300:
            return replace(base, class_name="ford", material="minecraft:gravel", priority=79)
        return base
    if known == "TLM_FLIESSGEWAESSER":
        if code in (3, 6):
            return _rule("underground_or_virtual_water", "stone", 0, skip=True)
        if code in (1, 2):
            return _rule("pressure_pipe", "light_gray_concrete", 97, "structures", buffer_m=.5, preserve_z=True)
        if code == 7:
            return _rule("dry_channel", "gravel", 65, buffer_m=1)
        return _rule("irrigation_channel" if code == 0 else "river", "water", 80, "water", buffer_m=1)
    if known == "TLM_STEHENDES_GEWAESSER":
        # These are shoreline and island outlines, not lake polygons.
        return _rule("shoreline_reference", "water", 0, skip=True)
    if known == "TLM_STAUBAUTE":
        return {0: _rule("dam_wall", "stone_bricks", 105, "structures", preserve_z=True),
                1: _rule("embankment_dam", "coarse_dirt", 103, "structures", preserve_z=True),
                2: _rule("water_basin", "water", 81, "water"),
                3: _rule("weir", "stone_bricks", 105, "structures", preserve_z=True),
                4: _rule("protective_dam", "coarse_dirt", 103, "structures", preserve_z=True)}[code]
    if known == "TLM_VERKEHRSBAUTE_PLY":
        if code in (2, 5):
            return _rule("grass_runway", "grass_block", 88, "roads")
        if code in (3, 6):
            return _rule("paved_runway", "gray_concrete", 92, "roads")
        if code == 4:
            return _rule("platform", "light_gray_concrete", 98, "structures", preserve_z=True)
        return _rule("lock", "stone_bricks", 102, "structures", preserve_z=True)
    if known == "TLM_VERKEHRSBAUTE_LIN":
        return _rule("pier", "spruce_planks", 102, "structures", buffer_m=1, preserve_z=True)
    if known == "TLM_MAUER" or known == "TLM_VERBAUUNG":
        return _rule("dry_stone_wall" if known == "TLM_VERBAUUNG" and code == 3 else "wall",
                     "cobblestone" if code == 3 else "stone_bricks", 104, "structures", buffer_m=.5, height_m=2)
    if known == "TLM_SPORTBAUTE_PLY":
        return _rule("sports_pitch", "grass_block", 70, "structures")
    if known == "TLM_SPORTBAUTE_LIN":
        return _rule({0: "bobsleigh_track", 1: "running_track", 2: "horse_racing_track", 3: "toboggan_track",
                      4: "target_range", 5: "ski_jump"}[code],
                     "terracotta" if code == 1 else "dirt_path" if code == 2 else "light_gray_concrete",
                     72, "structures", buffer_m=1, preserve_z=True)
    if known == "TLM_EINZELBAUM":
        return _rule("individual_tree", "grass_block", 41, "trees", tree_kind="mixed", photo_family="vegetation")
    return None
