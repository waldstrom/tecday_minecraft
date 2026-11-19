# Prüfstand der ausgelieferten Version

**GeoCraft Studio 1.0.0 · 19. November 2026**

Diese Datei unterscheidet ausgeführte Prüfungen von vorgesehenen Prüfwegen.
Eine erfolgreiche Prüfung des Python-Codes ersetzt keine Ausführung auf
jedem Zielbetriebssystem.

## Ausgeführt: 66 automatisierte Tests

Aufruf:

    python -m pytest tests -q

Ergebnis: **66 passed**.
Es traten zwei Deprecation-Warnungen aus der Testumgebung auf, keine
fehlgeschlagenen Prüfungen.

Die Tests decken ab:

- Auswahl aktueller STAC-Kacheln, richtige Auflösung, Größenangaben und
  Behandlung unbekannter Dateigrößen.
- Offizielle HTTPS-Downloadziele, Prüfsummen, Fortsetzung, Abbruch,
  Wiederverwendung geprüfter Dateien und sicheres ZIP-Entpacken.
- Projektparameter, lokale Dateien, SQLite-Persistenz und explizite
  Auswahl der zu ladenden Assets.
- Hintergrundaufträge, Einzelworker, Fehler- und Abbruchstatus sowie
  Kennzeichnung unterbrochener Aufträge nach Neustart.
- Lokale Origin-/Host-Prüfung, Zugriff auf Ausgabe-Artefakte,
  Verzeichnistraversal und geschütztes Beenden des Dienstes.
- Tatsächliches Starten des HTTP-Dienstes als eigener Prozess, Abruf
  seiner Webseite und API, erneuter Start ohne zweite Instanz und Beenden.
- Unabhängiges Lesen erzeugter NBT- und Anvil-Daten mit nbtlib,
  negative Chunkkoordinaten, Blockpaletten und sichere Spawnposition.
- Triangulierung konkaver Polygone und Polygone mit Löchern,
  Erhalt echter 3D-Flächen trotz zusätzlicher Höhenattribute,
  Höhenbereichsprüfung und TLM-Klassifizierung.
- Atomare Ausgaben und Erhalt vorheriger erfolgreicher Läufe bei Fehlern.

## Ausgeführt: realer Download und Verarbeitung über die API

Testgebiet bei Möhlin:

    EPSG:2056
    xmin = 2630050
    ymin = 1268200
    xmax = 2630306
    ymax = 1268456
    Auflösung = 2 Meter pro Block

Der vollständige Lauf verwendete die tatsächlichen API-Routen für
Projektanlage, Downloadplanung, Download, Verarbeitung, PNG-Vorschau,
Zusatzartefakte und Welt-ZIP.

| Quelle | Tatsächlich bezogene Datei | Größe |
| --- | --- | --- |
| swissALTI3D | swissalti3d_2021_2630-1268_2_2056_5728.tif | 1.004.062 Bytes |
| swissBUILDINGS3D | swissbuildings3d_3_0_2024_1048-43_2056_5728.gdb.zip | 17.272.607 Bytes |

Beide Downloads wurden anhand der vom Anbieter bereitgestellten SHA256
geprüft. Zusätzlich wurde eine echte HTTP-Range-Fortsetzung ab Byte 65.536
für die DEM-Datei geprüft.

Verarbeitungsergebnis des abschließenden Gesamtlaufs:

- 128 × 128 horizontale Blockspalten auf 256 × 256 Metern.
- 212 Gebäudekomponenten und 13.701 verarbeitete Dreiecke.
- 64 Minecraft-Chunks in vier Regiondateien.
- Vollständiger Weltordner mit eindeutigem Namen, Quellenhinweisen,
  Metadaten, level.dat und Regiondateien.
- Java-Datenversion 3700 in unabhängig gelesenem level.dat.
- Welt-ZIP auf ZIP-Integrität geprüft.
- PNG-Vorschau und alle aufgeführten Zusatzartefakte über die API abrufbar.
- Keine Verarbeitungswarnungen in diesem Lauf.

Die reine Verarbeitung benötigte in dieser Testumgebung ungefähr zehn
Sekunden. Das ist keine Laufzeitgarantie für andere Rechner oder Gebiete.

Die tatsächliche Ausgabe dieses Tests wurde als topografische Vorschau
visuell kontrolliert. Es handelt sich um eine Ausgabeprüfung, nicht um
einen Screenshot des Browser-Dashboards.

## Ausgeführt: ergänzende Eingabe- und Installationsprüfungen

- Die Offline-Demo wurde über den realen Jobmanager erzeugt und ihre
  Welt-ZIP- und Vorschau-Endpunkte wurden abgerufen.
- Der aktuelle SwissBuildings-TIN-Z-Datensatz wurde über den GDAL-C-API-Pfad
  gelesen. GDAL 3.10.3 des Systems konnte denselben Datensatz mit
  ogr.Open öffnen und TIN in MultiPolygon-Z-Flächen überführen.
- Ein offizieller kleiner swissTLM3D-2.4-Beispieldatensatz wurde geladen.
  Seine FileGDB-Layer, zusammengesetztes CRS und numerischen Objektarten
  wurden für Bodenbedeckung, Straßen, Wasser und Bäume geprüft.
- Die editierbare Paketinstallation über pip und der Doctor-Befehl wurden
  ausgeführt.
- JavaScript-Syntax und DOM-Referenzen der Oberfläche wurden statisch geprüft.
- Windows-PowerShell-Aufrufe, Pfadquotierung, Conda-Erkennung und
  Behandlung verschobener Repositorys wurden im Code geprüft.

## Nicht als erfolgreich geprüft ausgeben

**Windows-Ausführung:** Es stand keine Windows-Laufzeit zur Verfügung.
Die Batch-/PowerShell-Dateien wurden deshalb nicht auf Windows ausgeführt.

**Windows-Conda-Solve:** Ein win-64-Probelauf wurde versucht. Der
Ausführungsproxy blockierte Teile der conda-forge-Metadaten mit HTTP 403.
Der Vorgang lieferte weder eine bestätigte Lösung noch einen
Abhängigkeitskonflikt. environment.yml ist eine Versionsspezifikation,
kein getestetes plattformspezifisches Lockfile.

**Browserdarstellung:** Die Umgebung blockierte den Start des
Shell-Chromium; der separate Cloud-Browser erreichte den lokalen
Ausführungsdienst nicht. Es wurde daher keine erfolgreiche visuelle
Desktop-/Mobilprüfung des Dashboards behauptet.

**Minecraft-Spiel:** Die Weltdateien wurden binär unabhängig geprüft.
Minecraft selbst wurde nicht gestartet. Das Öffnen im Spiel bleibt
eine zusätzliche Prüfung auf dem Zielrechner.

**FME-Gleichheit:** Eine Referenzausgabe der alten FME-Workbench lag
nicht vor. Blockgenaue Gleichheit ist nicht bestätigt.

## Mitgelieferter weiterer Prüfweg

Der GitHub-Actions-Workflow prüft das Repository nach einem Push auf
Windows und Ubuntu mit einer Conda-Umgebung und führt unter Windows
zusätzlich die PowerShell-Syntaxprüfung aus.
Dieser Workflow wurde vorbereitet, aber nicht bereits in einem
GitHub-Repository des Nutzers ausgeführt.
