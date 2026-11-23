# Browser- und Exportprüfung für PR #10

Stand: 23. November 2026.

Die ursprünglichen Arbeitsdateien wurden wiedergefunden und gegen den aktuellen Stand von `main` geprüft. Die eigenständige synthetische JavaScript-Engine wurde durch die gemeinsame Python-Engine ersetzt. `scripts/build_browser.py` packt dieselben Module und die mitgelieferte Unicode-Schrift in eine reproduzierbare Distribution. Änderungen erfolgen auf dem bestehenden PR-Branch.

## Behobene Fehler

- Der alte Browser-Smoketest brach bereits an einer unvollständigen Assertion ab. Die Windows-CI konnte diesen Fehler durch den Exitcode eines späteren Befehls überdecken. Die gemeinsamen JavaScript-Prüfungen laufen jetzt auf beiden Betriebssystemen in einer Shell, die bei einem Fehler abbricht.
- Rasterio muss im festgelegten Pyodide zuerst geladen und importiert werden. Die umgekehrte Initialisierung mit Fiona verursachte einen tatsächlichen WASM-Funktionszeigerfehler. Der FileGDB-Adapter erhält außerdem den passenden PROJ-Datenpfad.
- Dem Browser-GDAL fehlen Deflate- und JPEG-TIFF-Codecs. Ein begrenzter Decoder liest nur die benötigten Pixel und Masken; die bestehende GDAL-Georeferenzierung und Reprojektion bleiben erhalten. Vergleiche mit nativen GDAL-Codecs decken Predictor 2/3, Byte-Reihenfolgen, RGB/YCbCr, BigTIFF, Alpha, Masken, Skalierung und beschnittene Reprojektionen ab.
- Teilweise belegte Rand-Chunks erhielten zuvor zu viele Kreaturen. Der Besatz richtet sich jetzt nach der tatsächlich enthaltenen Fläche. Platzierung, Wasserhöhe, kollisionsfreie Räume, Artenauswahl und native Java-/Bedrock-Entitäten werden geprüft.
- Fehler beim Workerstart, ungültige Dateinamen, doppelte Eingaben, verspätete Nachrichten nach einem Abbruch und fehlgeschlagene Downloadpakete werden abgefangen. Raster-Begleitdateien bleiben verfügbar, ohne als zusätzliche Höhenmodelle verarbeitet zu werden.
- ZIP-Importe, normale Online-Downloads, COG-Bereiche und TIFF-Dekodierung haben überprüfte Grenzen. Lokale Exporte laden keine Geodaten nach. Die Betriebsgrenzen stehen in [der FTP-Anleitung](../dist/README.md).
- Die offizielle FHNW-SVG wird lokal mitgeliefert. Eine lizenzierte Unicode-Schrift behebt fehlende Umlaute in WASM-Vorschaubildern. Die Engine-ZIP setzt Zeitstempel, Hostkennung und Dateirechte ausdrücklich, damit Linux und Windows denselben Build erzeugen.

## Durchgeführte Prüfungen

Die Offline-Suite prüft die gemeinsame Engine, GIS-Adapter, Dateibudgets, Kreaturen und beide Exportformate. Ein deterministischer Vergleich zwischen Desktop und Browseradaptern liest echte Raster- und Gebäudedaten und vergleicht Java-Chunk-NBT, Entity-NBT sowie den Bedrock-Write-Ahead-Log.

Die ausgelieferte Engine wurde zusätzlich im tatsächlichen **Pyodide 0.29.3 / WebAssembly** ausgeführt. Ein **48 × 32** großes lokales Beispiel verwendet ein Deflate-komprimiertes Float32-Höhenmodell mit Predictor 3, ein JPEG/YCbCr-Luftbild und eine gezippte 3D-FileGDB. Beide Weltexporte enthalten **8 Chunks und 384 Kreaturen**. Die fertigen Dateien wurden unabhängig mit `nbtlib` und `plyvel` gelesen. Dieser Lauf dauerte rund 3,5 Sekunden nach dem Laden der Laufzeit; dies ist eine Messung auf dem Prüfrechner.

Die CI führt denselben kleinen Datenfall durch die tatsächliche Chromium-Oberfläche und den ausgelieferten Worker aus. Sie überprüft Downloads, Terminal, Fortschritt, Bedienelemente und horizontales Überlaufen bei 1280 und 390 Pixeln. Screenshots, Protokoll und Exportdateien werden als Workflow-Artefakt gespeichert. Der Status des konkreten Commits ist in den GitHub-Prüfungen des PR maßgeblich.

### Größenprüfung mit realem swissALTI3D

| Eigenschaft | Ergebnis |
| --- | --- |
| Raster / Maßstab | 1024 × 1024 Blöcke bei 1 m pro Block |
| LV95-Ausschnitt | 2630000, 1268000 bis 2631024, 1269024 |
| Quelle | Vier originale swissALTI3D-GeoTIFFs, 0,5 m Quellauflösung |
| Ausführung | Gemeinsame Pipeline in tatsächlichem WASM unter Node.js |
| Java / Bedrock | Je 4096 Chunks und 8192 Kreaturen |
| Bedrock | 98.304 Subchunks, 135.168 Datenbankeinträge |
| Exportzeit nach Laufzeitinitialisierung | 18,40 Sekunden auf dem Prüfrechner |
| Integrität | ZIP-CRC, vollständige Chunk-Koordinaten, NBT, LevelDB-Prüfsummen und Actor-Verweise bestanden |
| Editionsvergleich | Arten, Positionen und Rotation je Chunk stimmen unter Berücksichtigung der Bedrock-Float32-Darstellung überein |

Quellen-URLs, SHA-256-Werte, Ausgabengrößen und der unabhängige Prüfbericht stehen in [browser-1024.json](validation/browser-1024.json). Dieser große Lauf umfasst reale Höhenkacheln sowie den prozeduralen Untergrund und Besatz. Luftbild und 3D-Gebäude sind im separaten vollständigen kleinen Datenfall enthalten.

## Wiederholen

```bash
python scripts/build_browser.py
python scripts/build_browser.py --check
node tests/browser_runtime.cjs
node tests/frontend_geometry.cjs
python -m pytest -q
python -m playwright install chromium
python tests/browser_e2e.py --output browser-test-results
```

Die Entwicklungs-/GIS-Abhängigkeiten und `playwright` müssen installiert sein. Die Linux-CI installiert auch `plyvel` für die unabhängige Bedrock-Prüfung. Die Offline-Suite läuft zusätzlich auf Windows; der reale Chromium-Export läuft auf Linux.

## Verbleibende praktische Grenzen

Ein Import und Spieltest in den konkret eingesetzten Java-, Bedrock- und Education-Clients wurde nicht durchgeführt. Binär- und Paritätsprüfungen können dieses Verhalten nicht vollständig bestätigen. RAM und Laufzeit hängen von Gerät, Eingabedaten, Untergrundtiefe und Kreaturendichte ab; die erfolgreiche 1024-Prüfung ist keine Zusage für jede maximale Einstellung auf Mobilgeräten. Online-Geodaten benötigen weiterhin die Erreichbarkeit, CORS- und gegebenenfalls HTTP-Range-Unterstützung des jeweiligen Anbieters.
