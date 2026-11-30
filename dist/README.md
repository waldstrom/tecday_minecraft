# GeoCraft im Browser

Der Inhalt dieses Ordners ist eine statische Webapp für FTP-Hosting, beispielsweise bei Cyon. Der Browser führt die echte GeoCraft-Python-Engine mit Pyodide/WebAssembly in einem Worker aus. Gelände, Vegetation, Gebäude, Etagen, Höhlen, Kreaturen und die Java-/Bedrock-Exporter stammen aus denselben Quelldateien wie beim Desktop-Dashboard.

## Auf den Webspace übertragen

1. Den vollständigen Inhalt von `dist/` in einen gemeinsamen Ordner des Webspace kopieren. Unterordner und Dateinamen beibehalten.
2. `index.html` über **HTTPS** öffnen. Ein Unterverzeichnis wie `/geocraft/` ist möglich. PHP, Python und Node werden auf dem Webserver nicht benötigt.
3. Im einfachen Assistenten **Ort finden → Welt schmücken → Spielspaß → Losbauen** durchgehen. Neue Welten starten bei **512 × 512 m und 1 m pro Block**. **Geo-Meister** öffnet genaue Daten- und Weltoptionen; das Protokoll erscheint dort ebenfalls.
4. Die fertige Java-ZIP bzw. `.mcworld` herunterladen. **Abbrechen** beendet den Worker; bereits abgeschlossene Downloads bleiben verfügbar.

`file://` ist kein unterstützter Startweg. Zur lokalen Entwicklung genügt `python -m http.server --directory dist 8000` und `http://localhost:8000`. Browser-Worker, WebAssembly und für nationale LFI-Ausschnitte Service Worker müssen zugelassen sein. Der Server sollte JavaScript korrekt ausliefern; `application/wasm` ermöglicht Streaming-Kompilierung einer lokal bereitgestellten Laufzeit.

Beim ersten Auftrag lädt die Standarddistribution die festgelegte **Pyodide-Version 0.29.3** und ihre GIS-Pakete von jsDelivr. Die Geodateien und erzeugten Welten verarbeitet der Worker lokal. Online-Geodaten und das Hintergrundluftbild kommen direkt von den jeweiligen Anbietern. Ein lokaler Export lädt keine zusätzlichen Geodaten nach; Hintergrundkarte und erstmaliger Laufzeitbezug können weiterhin Internet benötigen.

## Landschafts-Rucksack beim Start

Die Seite prüft ihren dauerhaften Browser-Dateispeicher auf ein fertiges SwissTLM-GeoPackage. Fehlt es, erklärt ein Dialog den Nutzen für Wege, Gewässer, Wald und andere Landschaftsdetails. **Im Hintergrund herunterladen** startet sofort oder nach zehn sichtbaren Sekunden automatisch. **Später herunterladen** und **Ohne Download fortfahren** schließen den Dialog ohne Download. Eine fehlende Speicherfunktion löst keinen automatischen Download aus. Der Rucksack oben öffnet Fortschritt, Pause und erneuten Start.

Der zusätzliche `tlm-worker.js` lädt das offizielle nationale ZIP64-Archiv in OPFS und entpackt es dort mit begrenzten Arbeitspuffern. Die Datei wird erst nach Größen-, CRC- und SQLite-Kopfprüfung verwendet. Ein eigener Web Lock verhindert doppelte Downloads in mehreren Tabs. Verfügbare Origin-Quota wird vor dem vollständigen Abruf geprüft; die temporäre Belegung umfasst Archiv und entpacktes GeoPackage. Ein HTTP-Abbruch kann mit gespeicherten Teilbytes fortgesetzt werden. Browser und Gerätespeicher müssen diese Datenmenge zulassen.

Das Paket bleibt über Neuladen hinweg erhalten, solange der Browser die Website-Daten nicht löscht. Der Tab muss während Download und Entpacken geöffnet bleiben. Eine pausierte oder noch nicht fertige Datei wird niemals an den Welt-Worker übergeben. Wer währenddessen baut, erhält zunächst die verfügbaren Landschaftsdetails und kann später erneut bauen. Lokale ausdrücklich gewählte TLM-Dateien haben Vorrang. Die Grenze für normale ZIP-Importe bleibt bestehen; das vorbereitete nationale GeoPackage wird als bereits entpackte Datei eingebunden.

## Daten und Grenzen

| Einstellung | Verhalten |
| --- | --- |
| Browsergröße | 2 bis **1024 Blöcke je Achse**, auch rechteckige und nicht durch 16 teilbare Ausschnitte |
| Maßstab | Meter pro Block, wie im Desktop-Projekt; 1024 × 1024 bei 1 m ergibt 1,048576 km² |
| Online | Schweizer Höhenmodell, Luftbilder, Gebäude und ausgewählte Landschaftsquellen über den gemeinsamen Datenplan |
| Lokale Dateien | GeoTIFF; GeoPackage; GeoJSON; Shapefile mit Begleitdateien; FileGDB als vollständiger Ordner oder ZIP; unterstützte CityGML-Gebäudedaten |
| Lokales Höhenmodell | Muss den gesamten Ausschnitt abdecken; fehlende Daten werden nicht durch eine Demo ersetzt |
| Dateivorrang | Eine explizit zugewiesene lokale Kategorie wird nicht erneut heruntergeladen |
| Nationale Raster | LFI-COGs werden in begrenzten HTTP-Bereichen gelesen; HTTPS, CORS und Range-Unterstützung des Anbieters sind erforderlich |
| ZIP-Importe | Zusammen höchstens 512 MiB entpackte Daten und 20.000 Archiveinträge pro Auftrag; größere FileGDBs als bereits entpackten Ordner oder zugeschnittene Daten zuweisen |
| Online-Downloads | Höchstens 512 MiB gespeicherte Download-Daten pro Auftrag; bekannte Übergrößen werden vor dem Abruf abgewiesen |
| Komprimierte GeoTIFFs | Deflate-/JPEG-TIFFs werden nur im angeforderten Ausschnitt dekodiert; maximal 256 MiB dekodierte Pixel pro Rasterausschnitt und 64 MiB pro TIFF-Block |
| DXF/DWG | In der Browserlaufzeit nicht unterstützt; vorher in ein unterstütztes Geodatenformat umwandeln oder das Desktop-Dashboard verwenden |

Die gemeinsame Engine erhält Herkunft, Aufnahmejahr und Lizenzangaben, soweit sie in den Datenquellen bzw. Downloadbelegen vorliegen. Bei anonymen lokalen Dateien müssen deren Quellenangaben bei der Weitergabe ergänzt werden. Untergrund, ungemessene Innenräume und Kreaturen sind prozedurale Ergänzungen.

Der Browser arbeitet in einem Worker ohne native Prozessparallelisierung. Rechenzeit und verfügbarer Arbeitsspeicher hängen vom Gerät, den Quelldaten, der Untergrundtiefe und der Kreaturendichte ab. Die Größenprüfung ist keine Zusage, dass jede maximale Kombination auf jedem Mobilgerät verarbeitet werden kann. Der Browsertransport kann einzelne HTTP-Antworten vor der Python-Verarbeitung puffern; die Downloadgrenze begrenzt gespeicherte Daten und ist keine harte Obergrenze des gesamten RAM-Verbrauchs.

## Kreaturen und Weltexporte

**Spielstandard**, **Friedliche Tiere**, **Tiere und Gegner** und **Gefährliche Geschöpfe** stehen auf Desktop und im Browser zur Auswahl. Der zusätzliche Besatz lässt sich von **0 bis 64 je 16 × 16 Blöcke** einstellen. Rand-Chunks erhalten nur den zur tatsächlichen Ausschnittfläche passenden Anteil. Der Generator prüft die fertigen Blöcke auf geeigneten Boden bzw. Wasser und ausreichend Platz; ungeeignete Flächen können den erreichbaren Besatz reduzieren.

Beide Exportformate enthalten dieselben erzeugten Kreaturen. Java nutzt Entity-Regionen, Bedrock native Actor-Datensätze und Chunk-Verweise. Die gewählte Kreaturenart beeinflusst außerdem die Schwierigkeit, damit Gegner auch in einer kreativen Welt erhalten bleiben können. Eine Dichte von 0 entfernt den zusätzlichen Besatz; das natürliche Spawning richtet sich weiterhin nach dem Profil und Spielmodus.

Die Zielformate sind **Java 1.20.4** sowie **Bedrock 1.20.50 / kompatible Education-Versionen**. Ein Minecraft-Client ist für die Erzeugung nicht erforderlich. Automatisierte NBT-, Region- und LevelDB-Prüfungen ersetzen keinen Import-/Spieltest mit der tatsächlich verwendeten Minecraft-Version.

## Distribution neu bauen

```bash
python scripts/build_browser.py
python scripts/build_browser.py --check
```

`browser/` enthält Oberfläche und Worker. Das Buildskript übernimmt die Weltregler aus dem Desktop-HTML und packt die gemeinsamen Module aus `src/geocraft/` nach `dist/geocraft.zip`. Die ZIP-Einträge sind ohne zeitabhängige Metadaten und ohne plattformabhängige Deflate-Ausgabe reproduzierbar. `--check` erkennt veraltete oder fehlende generierte Dateien; generierte Dateien deshalb über die Quellen aktualisieren.

Für ein Deployment mit lokaler Laufzeit:

```bash
python scripts/build_browser.py --vendor --output deploy
python scripts/build_browser.py --vendor --check --output deploy
```

Anschließend den gesamten Inhalt von `deploy/`, einschließlich `runtime/`, per FTP übertragen. Pakete werden anhand ihrer SHA-256-Werte aus dem festgelegten Pyodide-Lockfile geprüft. Die Standarddateien in `dist/` bleiben bei diesem Ablauf erhalten. Ein lokaler Laufzeitordner ersetzt nicht die Internetverbindung für Online-Geodaten oder Hintergrundkarten.

## Entwicklerprüfungen

```bash
node tests/browser_runtime.cjs
node tests/browser_tlm_cache.cjs
node tests/frontend_geometry.cjs
python -m pytest -q
python scripts/build_browser.py --check
```

Die Linux-CI führt außerdem einen echten Chromium-Export mit der bereitgestellten Worker-Datei, Deflate-Höhenmodell, JPEG-Luftbild, gezippter 3D-FileGDB und beiden Editionen aus. Die heruntergeladenen Ergebnisse werden unabhängig mit `nbtlib` und `plyvel` gelesen. Zum manuellen Wiederholen mit installierten GIS-Testabhängigkeiten:

```bash
python -m pip install playwright fiona nbtlib plyvel tifffile==2025.6.11
python -m playwright install chromium
python tests/wizard_e2e.py --output browser-test-results/wizard
python tests/browser_e2e.py --output browser-test-results
```

Für den Test kann `--runtime /pfad/zur/lokalen/pyodide-laufzeit` die vorher geladenen Laufzeitdateien verwenden. `CHROMIUM_PATH` wählt bei Bedarf eine vorhandene Chromium-Installation. Screenshots, Terminal und Exportprüfungen werden im Ausgabeordner gespeichert.

Das FHNW-Logo ist die unveränderte offizielle SVG-Datei von https://www.fhnw.ch/logo/fhnw-logo-de.svg und wird lokal ausgeliefert.

Die zusätzliche TIFF-Verzeichnisbibliothek `tifffile` 2025.6.11 wird mit geprüftem SHA-256 und ihrer BSD-3-Clause-Lizenz im Ordner `vendor/` ausgeliefert. Sie ergänzt die im WASM-GDAL fehlenden Deflate-/JPEG-TIFF-Codecs; die Geodatenaufbereitung und Welterzeugung bleiben in der gemeinsamen Engine.
