# Prüfstand der ausgelieferten Version

## KKL Luzern und Höhenprüfung in 1.3.2

Das gemeldete Gebiet reicht in LV95 von (2665527,8; 1210952,7) bis (2666551,8; 1211976,7). Zwei lokal verknüpfte Olten-FileGDBs ohne Downloadnachweis reproduzierten den Fehler. Die frühere Planung meldete beide als wiederverwendbar. Die korrigierte Planung fordert für dieses Gebiet die offizielle Kachel 1150-41 an.

Die GDAL-Python-Bindings und der GDAL-C-Leser fanden im Ausschnitt jeweils 1011 Baukörper und 2528 Dachobjekte. Das exportierte KKL (EGID 190093984) wurde auf einem 16-m-Raster innerhalb des Grundrisses kontrolliert. An allen 39 Prüfpunkten entspricht die oberste belegte Blockhöhe der aus den vermessenen Dachflächen berechneten Rasterhöhe. Die Dächer liegen dort 21 bis 25 Blöcke über dem Gelände. Java und Bedrock enthalten an den geprüften Positionen das jeweilige Dachmaterial.

Regressionstests prüfen kartierte Obergeschosse einschließlich Treppen und Kopffreiheit für Häuser, Werkstätten und Kapellen. Ein Tal mit tiefem Flussbett und Tunnel löst eine erneute Höhenanpassung aus. In den gespeicherten Chunks bleibt jede geprüfte Tunnelspalte unter dem Fluss durchgängig begehbar.

## Gewässerprüfung in 1.3.1

Olten, derselbe 4096 × 4096 m große Ausschnitt bei 1 m pro Block. Die Schweizer Overpass-Abfrage lieferte 274 Geometrien einschließlich der Aare-Ufer und ihrer Inseln. Die Anzahl der Wasserspalten im Ausschnitt stieg von 52.191 auf 675.077.

Die unabhängige Stichprobe liegt auf einem 48-m-Raster im OSM-Aarepolygon (Relation 407984), mindestens 8 m vom Ufer und 15 m von Brücken entfernt. In 1.3.0 enthielten 0 von 168 Stellen auf Geländehöhe Wasser. In 1.3.1 enthielten 168 von 168 Stellen in den Anvil-Regionen und in der Bedrock-LevelDB den Block `minecraft:water`. An der Bahnhofbrücke lagen bei X=−212, Z=−71 Wasser auf Y=−47, Luft auf Y=−46 und das Deck auf Y=−37.

Der Olten-Export nutzt ein abgeleitetes Tiefenmodell. Der OSM-Datenausschnitt enthielt eine kartierte Innentür und keine Raumgrundrisse. Die Offline-Tests decken kartierte Zimmer mit Ebenenangaben, geteilte Uferpolygone, trockene Inseln, wasserführende Durchlässe und zusammenhängende Tunnel unter einem Flussbett ab.

## GeoCraft Studio 1.3.0

Vergleichsbasis ist der Stand nach PR #3 auf `main` (`8bb04d2`). Die Prüfungen für 1.3 wurden unter Linux mit Python 3.12 durchgeführt.

| Fall | Eingaben und Ergebnis |
| --- | --- |
| Gemeldeter Abbruch bei Olten | Dieselben 25 swissALTI3D-Kacheln im 4096 × 4096 m großen Ausschnitt, 1 m pro Block, Basis 48 und Höhenfaktor 1,2. Version 1.2 bricht bei Y=433 ab. 1.3 passt Basis und Maßstab an. Mit Gebäude- und Vegetationsdaten beträgt der Höhenfaktor 1,042 bei 321,48 m Relief. Die Geländeoberfläche liegt zwischen Y=−56 und Y=279. |
| Großer Dualexport mit Gelände und Orthofotos | 25 DEM- und 25 SWISSIMAGE-Kacheln, 4096 × 4096 Blöcke, angeforderter Höhenfaktor 1. Laufzeit 3 min 48 s mit lokalen Daten. Je 65.536 Chunks in Java und Bedrock, beide Archivprüfsummen fehlerfrei. Nativer LevelDB-Leser mit Prüfsummenprüfung über 1.966.080 Einträge. An 864 Stichproben stimmen Blocktypen beider Editionen überein. |
| Olten mit Gebäuden und Vegetation | 4096 × 4096 Blöcke. 25 DEM-, 25 Luftbild- und vier FileGDB-Kacheln, dazu CHM, Waldmischungsgrad und Lebensraumkarte. 7.466 Baukörper und 12.024 separate Dächer, 10.395 erzeugte Bäume. Mittlere Fundamenttiefe 15,58 Blöcke. Verarbeitung einschließlich beider Archive mit lokalen Eingaben in 10 min 29 s. Beide ZIP-Integritätsprüfungen und native LevelDB-Prüfung bestanden. |
| Hochgebirge | Eigernordwand, 1536 × 1536 m, 3 m pro Block, 1879,26 Höhenmeter. Effektiver Höhenfaktor 0,58587. Oberfläche Y=−56 bis 311, 1024 Chunks je Edition. |
| Ortskern | 192 × 192 Blöcke mit realen FileGDB-Daten, 41 Gebäudekörper mit 60 separaten Dachobjekten, zusammen 3636 Dreiecke, 29 Eingänge und 21 Keller. Auch der experimentelle RTX-Export wurde erzeugt. |
| Unabhängiger Formatleser | Chunker 1.21.0 erkannte die erzeugte Bedrock-Welt des Ortskerns als Bedrock 1.20.50 und konvertierte sie vollständig zu Java 1.20.4. Die Java-Welt der Eigernordwand wurde in die Gegenrichtung konvertiert. In einer separaten Gewässerprobe stimmten nach der Konvertierung alle 141 geprüften Unterwasserpflanzen in Position und Typ überein. |
| Browser | Chromium hat die Offline-Demo verarbeitet, die Höhenauskunft angezeigt und einen zweiten Export nur für Bedrock abgeschlossen. Darstellungen zwischen 360 und 1440 Pixeln Breite geprüft. |
| Automatisierte Regressionen | 224 Python-Tests bestanden, einschließlich nativer LevelDB-Prüfung. JavaScript-Syntax und WebGIS-Interaktionstests bestanden. |

### Laufzeitvergleich

Die Zeit umfasst die Verarbeitung eines lokal gespeicherten Höhenrasters, beide Weltformate, Vorschaubilder und Archive. Angegeben ist der Median aus drei Läufen nach einem Aufwärmlauf, jeweils auf derselben Maschine. Rastergröße 256 × 256, 1 m pro Block, angeforderte Untergrundtiefe 40, Modus Abenteuer.

| Gelände | 1.2 | 1.3 |
| --- | ---: | ---: |
| Ebene | 3,74 s | 0,70 s |
| Hang mit 202 m Höhenunterschied | 6,20 s | 0,95 s |

Auf 2048 × 2048 realen SWISSIMAGE-Farbwerten sank die isolierte Materialzuordnung von 1,70 auf 0,78 Sekunden. Material- und Farbabstands-Raster beider Versionen ergaben dieselbe SHA-256-Prüfsumme. Die Laufzeiten umfassen jeweils nur die genannten Arbeitsschritte. Netzwerkdownloads und Spieleimport werden separat ausgeführt.

Die lokale swissTLM3D-Datei des gemeldeten Windows-Laufs war hier nicht verfügbar. Windows-Installation, Grafikdarstellung in Minecraft Education und RTX auf einem Schulgerät sind für 1.3 offen.

## Frühere Versionsstände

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
