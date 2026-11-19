# Prüfstand der ausgelieferten Version

**GeoCraft Studio 1.1.0 · 19. November 2026**

## PR #3: größere LFI- und Lebensraumraster (19. November 2026)

Der Folgepatch erweitert die Hintergrund-Downloads des Adventure-Lab-Branches
auf große Ausschnitte. Der bisherige Teststand des 1.1.0-Abschnitts unten bleibt
als historischer Nachweis bestehen.

- **LFI-Vegetationshöhen und Waldmischungsgrad:** Bisherige 1024er-Gesamtgrenze
  ersetzt durch höchstens 1024 × 1024 Zellen pro HTTP-Range-Kachel. Getestet:
  pixelgenaue Kachelgrenzen, NoData, Höhenwerte, 5-km-Ausschnitt, Abbruch und
  SHA256-geprüfte Wiederaufnahme einer bereits abgeschlossenen Kachel.
- **Lebensraumkarte v1.2:** AOIs über 4096 m werden in Teilabfragen mit maximal
  4096 m / 1024 Zellen zerlegt. Ein 200er-Treffer wird weiter unterteilt,
  bis eine vollständige Antwort möglich ist. Getestet: 4,2-km-Mosaik,
  Rasterausrichtung, doppelte Quell-ID, Wiederaufnahme, Fehler bei selbst auf
  Zellebene nicht auflösbarer Begrenzung, NoData-Abdeckung.
- **Sicherheit:** Das 64-Millionen-Zellen-Budget verhindert unkontrollierte
  Ausgaben. Bei fehlender HTTP-Range-Unterstützung wird weiter kein nationales
  COG heruntergeladen; `GET`-Antworten mit HTTP 200 werden sofort geschlossen.
  Zusatzvektoren für Moore, Trockenwiesen und Haltestellen behalten bewusst
  ihre bisherige Einzelabfrage-Begrenzung.
- **Prüfung lokal:** 208 Python-Tests bestanden, drei plattformspezifische
  übersprungen; Node-Syntax und WebGIS-Geometrietest erfolgreich. Ein echter
  4096²-Download unter Windows, live Datenabfragen und der Minecraft-Import
  bleiben als nächste manuelle Prüfungen offen. GitHub-CI für diesen Patch
  ist noch getrennt zu beurteilen.

Beide Weltdateien wurden erzeugt und binär unabhängig gelesen. Minecraft
selbst stand in dieser Umgebung nicht zur Verfügung. Dieses Protokoll
unterscheidet ausgeführte Prüfungen von offenen Prüfungen auf dem Schulgerät.

## Automatisierte Prüfungen

    python -m pytest -q
    node --check src/geocraft/web/app.js
    node tests/frontend_geometry.cjs

**GitHub Actions erfolgreich:** Ubuntu mit 193 bestandenen Python-Tests;
Windows mit 190 bestandenen und drei übersprungenen Tests (der unabhängige
native LevelDB-Prüfer wird nur unter Linux installiert). JavaScript-Syntax,
WebGIS-Interaktionen, GIS-Diagnose und Windows-PowerShell-Syntax wurden in
beiden passenden CI-Jobs erfolgreich geprüft. Keine Prüfung schlug fehl.

Die Prüfungen umfassen:

- STAC-Auswahl je Kachel, Bildjahre, RGB/RGBA/RGBN, Alpha/NoData, fehlende
  Bilddeckung und Vorrang funktionaler Geometrien.
- 114 TLM-Objektcodes in 16 Layer-Domänen sowie ihre Textentsprechungen;
  gleiche Zahlen aus unterschiedlichen Layern werden getrennt interpretiert.
- 330 veröffentlichte numerische TypoCH-Codes, aktuelle Quellfelder,
  Rasterorientierung, Prioritäten und Lücken der Lebensraumkarte.
- LFI-Fensterzugriff mit HTTP-Range, Größenlimits, Abbruch und geprüfte
  Wiederverwendung; gemessene Vegetationshöhen und Lichtungen sowie räumlich
  gemittelte Waldmischungswahrscheinlichkeiten.
- Echte GeoTIFF-/GeoPackage-Kartenvorschauen mit transparentem NoData,
  geometrischem Zuschnitt und EPSG:2056.
- Lokale TLM-Referenzen ohne erneuten Download, erneute Planung bei
  verschobenem Rasterausschnitt und Invalidierung veralteter Themenabfragen.
- Den automatisierten Auftrag bis zu beiden Weltformaten; optionale
  Ausfälle bleiben in den Ergebnis-Metadaten erhalten.
- Unabhängiges NBT-/Anvil-Lesen der Java-Welt, negative Koordinaten,
  Gebäudegeometrien, Blockpaletten und sichere Startpositionen.
- Little-Endian-NBT, CRC32C, fragmentierte LevelDB-Journale, sämtliche
  Bedrock-Subchunks und alle 100 Materialien gegen Mojangs Schema 1.20.50.
- Native LevelDB-Wiederherstellung mit `plyvel` auf einer Kopie der Ausgabe.
  Diese Bibliothek wird nur für die unabhängige Prüfung benötigt.
- Downloads, Prüfsummen, sicheres Entpacken, Jobabbruch, Neustartzustände,
  atomare Ausgabe und geschützte Artefaktpfade.

Die Node-Prüfung arbeitet ohne Browser. Sie prüft rechteckiges Zeichnen und
Verschieben des Ausschnitts, unabhängige Kartennavigation, nordgerichtete
LV95-Geometrie, GeometryCollections, GeoJSON-MIME, beide Exportformate und
den Luftbild-/Material-Vergleichsregler.

## Realer automatisierter Unterrichts-Workflow: Möhlin

Gebiet: **256 × 256 Meter**, EPSG:2056
`[2630050, 1268200, 2630306, 1268456]`, **2 Meter pro Block**.

Der Lauf verwendete tatsächliche API-Routen und den Jobmanager, echte
Quelldateien und öffentliche Dienste. Die Verarbeitung war nicht simuliert.

| Eingang | Tatsächlich verwendet | Nachweis |
| --- | --- | --- |
| swissALTI3D | Kachel 2021, 2 m | Vorhandener, zuvor geprüfter Originaldownload |
| SWISSIMAGE | Kachel 2024, 2 m, RGB | Neu bezogen und per SHA256 geprüft |
| swissBUILDINGS3D | FileGDB-Kachel 2024 | Vorhandener, zuvor geprüfter Originaldownload |
| LFI-CHM | Mosaik 2025, Quellaufnahmen 2018–2025 | Echter Range-Ausschnitt: 35.926 Byte |
| LFI-Waldmischung | Öffentliches 10-m-Raster | Echter Range-Ausschnitt: 2.891 Byte |
| Lebensraumkarte | Aktuelle v1.2 | Eine begrenzte offizielle Gebietsanfrage; Klassenraster und GeoJSON-Nachweis |
| Flachmoore, Trockenwiesen, ÖV | Drei echte Gebietsanfragen | In diesem kleinen Ausschnitt keine zusätzlichen Treffer |

Ergebnis:

- **128 × 128 horizontale Blockspalten**.
- **212 Gebäudekomponenten und 13.701 Dreiecke**.
- **39 Vegetationsobjekte** mit CHM-Höhen; bei 29 wirkte zusätzlich der
  geglättete Waldmischungsgrad.
- **100 % Luftbilddeckung und 100 % gültige CHM-Zellen**. 2.829 CHM-Zellen
  lagen mindestens zwei Meter über Grund.
- **9,216 % klassifizierte Waldmischungszellen**. Übrige Werte bleiben NoData
  und werden nicht als Nadelwald interpretiert. Mittelungsfenster: 42 Meter.
- **85,205 % Deckung der Lebensraumkarte**, mit ausdrücklicher Warnung.
  Klassen: Wald, Fluss, Ruderalflächen, Gebäudegrundflächen, Acker-/Gartenflächen,
  versiegelte Flächen, Straße, Weg, Bahn und Wasserflächen.
- **64 Java-Chunks in vier Regiondateien** und **64 Bedrock-Chunks mit
  1.536 Subchunks**.
- Echte `world.mcworld` und `world.zip`, Metadaten, Quellenhinweise,
  Luftbild-, Material-, topografische und isometrische Vorschauen.

Die `.mcworld` enthält `level.dat`, `levelname.txt` und `db/` direkt an der
Archivwurzel. Ein unabhängiger nativer LevelDB-Leser stellte alle **1.920
Datensätze** mit Prüfsummenprüfung wieder her. Ein unabhängiger NBT-Leser
las sämtliche **1.536 Subchunks** und die Weltmetadaten. Beide Archive
bestanden die ZIP-Integritätsprüfung. Downloads und alle Ergebnisartefakte
waren über die tatsächliche API abrufbar.

Lokale WebGIS-Ebenen wurden ebenfalls über die API geprüft: Luftbild, CHM,
Waldmischung und Lebensraumkarte als transparente PNGs; die 212
Gebäudekomponenten und der leere zusätzliche Themenausschnitt als GeoJSON.

Die wiederholte reine Verarbeitung benötigte rund 12–16 Sekunden; externe
Datenabrufe kommen hinzu. Das ist keine allgemeine Laufzeitgarantie.

Die [isometrische Vorschau](images/mohlin-swissimage-isometric.png) wurde
visuell geprüft. Sie zeigt die exportierten oberen Blockmaterialien als
vereinfachte Säulenansicht und ist kein Minecraft- oder Browser-Screenshot.

## Weitere reale Datenprüfungen

**SWISSIMAGE-RGBN:** Zwei echte Genfer Kacheln mit Bildjahr 2026 wurden
bezogen und verarbeitet. Vollständige AOI-Deckung; RGB-Bänder für Farben,
Nahinfrarotband 4 ausdrücklich nicht als Transparenz verwendet. Daraus wurde
keine zweite Beispielwelt erzeugt.

**Themenquellen:** Separate kleine reale Anfragen lieferten vier
Flachmoorpolygone, ein Trockenwiesenpolygon und 15 Personenverkehrshaltestellen
aus 142 BAV-Rohobjekten. Diese liegen in anderen Testausschnitten und werden
nicht als Treffer der Möhlin-Welt ausgegeben.

**Karten:** Alle **21** angegebenen WMS-Layer sind im tatsächlichen
GetCapabilities-Dokument des Bundes vorhanden. Ein echter WMS-Luftbildabruf
lieferte ein gültiges 512 × 512-PNG.

**TLM:** Ein offizieller kleiner swissTLM3D-2.4-Beispieldatensatz als FileGDB
wurde gelesen; Layer, Domänen und Ausdehnung wurden geprüft. Materialprioritäten
und Brücken-/Tunnelregeln werden zusätzlich mit kontrollierten Geometrien
getestet. Der nationale TLM-Download wurde nicht ausgeführt. Die Möhlin-Welt
nutzte die Lebensraumkarte; der TLM-Beispieldatensatz liegt an einem anderen Ort.

## Verbleibende Prüfungen auf dem Zielsystem

**Minecraft Education / Bedrock:** Formatziele sind Bedrock 1.20.50 und
kompatible neuere Clients. Keine Mods, Behavior Packs oder experimentellen
Blöcke sind erforderlich. Minecraft/Education wurden hier nicht gestartet.
Vor dem Unterricht muss die `.mcworld` auf einem Schulgerät mit der wirklich
eingesetzten Version importiert werden. Ältere Education-Versionen sind
nicht automatisch kompatibel.

**Java:** Ziel Java 1.20.4, DataVersion 3700. Die Weltdateien wurden unabhängig
gelesen; das Spiel wurde nicht gestartet.

**Windows:** Die Conda-Umgebung wurde auf einem Windows-GitHub-Runner
eingerichtet und die Anwendung, Python-Tests, WebGIS-Checks sowie
PowerShell-Syntaxprüfung erfolgreich ausgeführt. Der Doppelklick-Start
auf einem konkreten Schulgerät wurde noch nicht getestet.

**Browserdarstellung:** Shell-Chromium konnte hier nicht starten; der
separate Cloud-Browser erreichte den lokalen Dienst nicht. Eine erfolgreiche
visuelle Desktop-/Mobilprüfung wird daher nicht behauptet. API, Syntax und
geometrische Interaktionen sind geprüft.

**FME:** Ohne passende Referenzausgabe ist blockgenaue Gleichheit mit der
ursprünglichen Workbench nicht bestätigt.

## GitHub-CI

Die [Prüfung für PR #1](https://github.com/waldstrom/tecday_minecraft/actions/workflows/tests.yml)
ist unter Ubuntu und Windows erfolgreich gelaufen. Sie kontrolliert GIS,
Python-Tests, WebGIS-Geometrie und PowerShell-Syntax unter Windows; Ubuntu
installiert zusätzlich den unabhängigen nativen LevelDB-Prüfer.

Nach dem Review wurden acht Regressionen aufgenommen: Aufnahmejahrprüfung
beim Wiederverwenden von SWISSIMAGE, kategorisches Resampling der
TypoCH-Lebensraumkarte, Welt-Export trotz übersprungener thematischer
Vektorabfragen außerhalb des 4096-m-Limits, erneute Gebäudekachel-Suche bei
unvollständiger Abdeckung und erneute AOI-Rasterabfragen bei höherer
Zielauflösung, korrekt erkannte schemaqualifizierte TLM-Layer für
Tunnel- und Brückenregeln, explizit leere Downloadauswahlen sowie
vertikale symbolische TLM-Mauern.
