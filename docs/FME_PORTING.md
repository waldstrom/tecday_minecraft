# Portierung der FME-Workbench

## Ausgangspunkt

Bereitgestellt wurde **3DGeodaten2Minecraft.fmw** mit 125 Transformern.
Die Datei wurde zuletzt am 25. Januar 2023 mit FME 2022.1.1.0 gespeichert.
Die extrahierte Spezifikation enthält Reader, Writer, Transformer-Versionen,
Parameter, Ports und Verbindungen:
[workbench_inventory.json](../reference/workbench_inventory.json).

Die Referenzdatei ersetzt private Rechnerpfade durch Platzhalter.
Die ursprüngliche Datei ist für die Ausführung von GeoCraft nicht nötig.
Ihr SHA256-Hash ist im Inventar hinterlegt.

Eine neue Bestandsaufnahme ist möglich mit:

    python scripts/inspect_fmw.py "C:\Pfad\3DGeodaten2Minecraft.fmw" reference/new_inventory.json

Das Hilfsprogramm liest eine FMW; es ist kein universeller Compiler für
beliebige FME-Workspaces.

## Eingaben der ursprünglichen Workbench

- swissALTI3D als GeoTIFF in EPSG:2056.
- swissBUILDINGS3D als CAD-Datei, im gespeicherten Beispiel ein DWG.
- Acht Shapefile-Reader für Bodenbedeckung, Straßen, Staubauten,
  Sportbauten, Eisenbahn, Verkehrsbauten, Einzelbäume/Gebüsch und Fließgewässer.
- Minecraft-Writer für blockbasierte Punktwolken.

Die Shapefiles wurden aus einem externen, kantonal aufgeteilten
**TLM.zip** erwartet. Dieses Archiv war nicht beigefügt. Die neue Anwendung
kann solche lokalen Daten verwenden und bietet zusätzlich den offiziellen
swisstopo-Downloadweg.

## Zuordnung der Verarbeitung

| FME-Schritte | Python-Umsetzung |
| --- | --- |
| RasterExtentsCoercer, Clipper | Ausdrückliches LV95-Gebiet, Ausschnitt und gemeinsame Zielauflösung |
| PointCloudCombiner mit 1-m-Abtastung | Rasterspalten und voxelisierte 3D-Flächen; Blockgröße einstellbar |
| 2DForcer | Thematische Bodenlayer werden für Lageoperationen auf 2D reduziert |
| AttributeFilter, TestFilter | Thematische Klassenregeln und Dekodierung numerischer TLM-Domänen |
| Bufferer für Straßen und Punktobjekte | Meterbasierte Shapely-Puffer im projizierten System |
| PointCloudComponentAdder/blockID | Benannte moderne Minecraft-Blockzustände |
| Offsetter für Untergrund und Wasser | Erd-/Steinschichten und Gewässertiefe |
| 2DGridAccumulator für Wald | Deterministische Baumverteilung auf einem räumlichen Raster |
| Gebäudeflächen und Materialzweige | Triangulierung und Voxelisierung von Fassaden und Dachflächen |
| Finale Höhennormalisierung | Dokumentierte Transformation von Landeskoordinaten zu Minecraft |
| Minecraft-Writer | Eigenständiger NBT-/Anvil-Export für Java 1.20.4 |

Die Quell-Workbench enthält für Straßen unter anderem folgende
Pufferradien: 0,75, 1, 1,5, 2, 3, 4, 5 und 10 Meter.
Diese sind als halbe Darstellungsbreiten für die entsprechenden
Straßenklassen hinterlegt.

## Aktuelle Datenmodelle

### Gebäude und TIN Z

Die automatisch bezogenen File-Geodatabases enthalten dreidimensionale
Gebäudeflächen, teilweise als **TIN Z**. Pyogrio kann dieses Format nicht
in allen Versionen unmittelbar als GeoDataFrame lesen.

Die Anwendung liest solche Daten mit GDAL/OGR, überführt TIN- beziehungsweise
Polyhedral-Surface-Geometrien in 3D-Polygonflächen und voxelisiert diese.
Die Conda-Umgebung enthält GDAL einschließlich Python-Bindings.
Für passende pip-Installationen gibt es zusätzlich einen C-API-Lesepfad
über die mitgelieferte GDAL-Bibliothek.

Bei swissBUILDINGS3D verwendet der Export den geschlossenen Gebäudekörper für Fassaden und Innenausbau. Die separat gemessene Dachfläche ergänzt den Dachüberstand. Fehlt diese Fläche, kann der Dachkörper den Überstand liefern.

### TLM-Klassen

Die ältere Shapefile-Verarbeitung verwendete lesbare Klassenbezeichnungen.
Aktuelle TLM-Daten können stattdessen numerische OBJEKTART-Werte speichern.
GeoCraft liest vorhandene Datenbankdomänen und berücksichtigt veröffentlichte
TLM-2.4-Zuordnungen für Bodenbedeckung, Straßen und Bäume.
Unbekannte Klassen werden mit Warnung und dokumentiertem Standardmaterial
behandelt, soweit die Verarbeitung fortgesetzt werden kann.

Grundlage:
[swisstopo swissTLM3D](https://www.swisstopo.admin.ch/de/landschaftsmodell-swisstlm3d)
und der dort veröffentlichte Objektkatalog.

## Bewusste Änderungen und Grenzen

1. **Modernes Weltformat.** Java 1.20.4 verwendet andere Blockzustände und
   einen anderen Höhenbereich als der alte FME-Minecraft-Writer.
   Es werden benannte Blockpaletten statt historischer numerischer IDs geschrieben.
2. **Gebäudematerialien.** Die fachlichen Materialgruppen werden übernommen,
   einzelne alte beziehungsweise uneindeutige Blockzuordnungen werden durch
   passende moderne Materialien ersetzt. Die Zuordnungen stehen im Quellcode.
3. **Keine direkte DWG-/ACIS-Konvertierung.** Automatischer FileGDB-Download
   ist der vorgesehene Gebäudepfad. DXF funktioniert für tatsächliche
   Flächen-/Mesh-Geometrien; proprietäre ACIS-Solids sind kein zugesicherter
   Eingabeweg.
4. **2D-Gebäude.** Wenn nur Grundrisse vorliegen, werden vorhandene
   Höhenattribute zur Extrusion genutzt. Fehlt eine Höhe, verwendet die
   Anwendung ausdrücklich gemeldete 8 Meter. Das ist keine rekonstruierte
   reale Dachform.
5. **Wasser.** Die Darstellung folgt dem Gelände. Es erfolgt keine zusätzliche
   hydrologische Nivellierung ganzer Seen oder Gewässersysteme.
6. **Verkehr.** Straßen und Eisenbahn werden auf das DTM gelegt.
   Tunnel und Brücken erhalten keine eigenständige höhenaufgelöste
   Verkehrsmodellierung.
7. **Vegetation.** Waldbäume werden synthetisch anhand der Waldflächen verteilt.
   Baumhöhen und Kronen sind Darstellungsregeln, keine Einzelbaumvermessung.
8. **Geländedeckung.** Größere fehlende DEM-Bereiche führen zum Abbruch.
   Sehr kleine Lücken können mit Warnung geschlossen werden.
9. **Begrenzter Ausschnitt.** Außerhalb des gewählten Gebiets liegt eine leere
   Minecraft-Welt. Es wird keine schweizweite Minecraft-Welt im Hintergrund generiert.
10. **Vergleich mit FME.** Es lag keine mit denselben Eingaben erzeugte
    FME-Referenzwelt vor. Die Portierung ist an realen Daten und am Dateiformat
    geprüft, jedoch nicht als bit- oder blockidentisch zur FME-Ausgabe bestätigt.

## Reproduzierbarkeit

Jeder Lauf erhält einen eigenen Ausgabeordner. Seine Metadaten dokumentieren
Gebiet, Rasterauflösung, Höhenfaktor, Höhenreferenz, verwendete Dateien,
Objektzahlen und Warnungen.
Der Downloadnachweis enthält die tatsächlichen URLs, Versionen, Dateigrößen
und Prüfsummen. Damit lassen sich fachliche Abweichungen gezielt untersuchen.
