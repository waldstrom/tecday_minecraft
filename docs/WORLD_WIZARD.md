# Die GeoCraft-Weltwerkstatt

GeoCraft 1.5 führt neue Welten durch kurze Schritte. Der einfache Modus richtet sich an Kinder und erste Versuche; der Geo-Meister-Modus macht die fachlichen Einstellungen zugänglich. Beide Oberflächen verwenden die vorhandene gemeinsame Python-Engine.

## Bedienung und Standardwerte

Neue Welten beginnen mit **1 m pro Block** und einem **512 × 512 m großen Quadrat**. Ortssuche und Kartenklick verschieben dessen Mittelpunkt. Vorhandene Projekte behalten ihre gespeicherten Maße, Dateien und Weltoptionen.

| Schritt | Einfacher Modus | Geo-Meister-Modus |
| --- | --- | --- |
| Ort finden | Ort suchen, Karte bewegen, Lieblingspunkt anklicken | Zusätzlich Koordinaten, genaue Maße, Auflösung und Kartenwerkzeuge |
| Daten vorbereiten | Automatische Auswahl im Hintergrund | Desktop: eigener Schritt für Katalog, Quellen, lokale Dateien und Downloadplan. Browser: aufklappbare Datenküche im ersten Schritt |
| Welt verzaubern | Piktogramme und Regler für Wald, Unterwasserleben, Höhlen, Häuser und Brücken | Detaillierte Material-, Gelände-, Vegetations-, Gebäude- und Untergrundoptionen |
| Spielspaß | Kreativ oder Abenteuer, Tiere oder Gegner, Minecraft-Ausgabe | Ausführliche Spiel-, Kreaturen- und Exportoptionen |
| Losbauen | Welt benennen, kurze Zusammenfassung, starten und Ergebnis herunterladen | Zusätzlich technische Zusammenfassungen und Verarbeitungsprotokolle |

Im einfachen Modus gibt es vier Schritte, im erweiterten Desktop-Modus fünf. Zurückgehen und Moduswechsel erhalten die ausgewählten Werte. Technische Felder bleiben die Quelle für die Projektkonfiguration; die einfachen Regler sind verständliche Bedienelemente für dieselben Werte. Ein Moduswechsel setzt keine vorhandenen Projekte zurück.

Schritte zeigen den aktuellen Ort im Ablauf. Überschriften erhalten beim Wechsel den Tastaturfokus, der Zurück-Knopf bleibt erreichbar und der letzte Schritt startet den Auftrag ausdrücklich. Die Ortssuche verarbeitet Enter selbst. Bei ungültigen erweiterten Eingaben öffnet die Oberfläche den passenden Schritt, statt ein unsichtbares Feld zu beanstanden.

Die Karte lässt sich auch mit der Tastatur bedienen. Kleine Bildschirme erhalten einspaltige Karten und Bedienelemente. Bewegungsreduktion des Betriebssystems wird berücksichtigt. Die schmale FHNW-Kennzeichnung wechselt auf Mobilgeräten an den unteren Rand.

## SwissTLM beim Seitenstart

SwissTLM beschreibt die Schweizer Landschaft mit vermessenen Wegen, Gewässern, Wäldern und weiteren Objekten. Die Oberfläche erklärt diesen Nutzen als **Landschafts-Rucksack**. Ohne das Paket ist der Weltbau möglich, bestimmte Landschaftsdetails werden dann einfacher oder stammen aus anderen verfügbaren Quellen.

Die Verfügbarkeitsprüfung läuft sofort beim Aufbau der Seite. Sie prüft tatsächlich vorhandene, fertige Daten. Ein gespeicherter Hinweis allein gilt nicht als vorhandenes Paket.

Wenn Daten fehlen und ein Download möglich ist, erscheint der Einrichtungsdialog:

1. **Im Hintergrund herunterladen:** startet direkt. Ohne Auswahl schließt sich der Dialog nach zehn sichtbaren Sekunden und startet den Download.
2. **Später herunterladen:** schließt den Dialog. Der Rucksack bietet den späteren Start an.
3. **Ohne Download fortfahren:** schließt den Dialog und erlaubt den Weltbau mit weniger Landschaftsdetails.

Der Countdown läuft in einem verdeckten Tab nicht weiter. Escape entspricht „später“. Auf dem Desktop gibt es einen ausdrücklichen Pauseknopf für die Entscheidung; im Browser stoppt das Navigieren mit Tab die Automatik. Ein fehlgeschlagener Statuscheck oder nicht unterstützter Browserspeicher löst keinen automatischen Download aus.

Auswahl und Fortschritt sind voneinander getrennt. Der Desktop merkt die Auswahl lokal, bis sie über den Rucksack geändert wird. Im Browser gelten „später“ und „herunterladen“ für die aktuelle Sitzung; „ohne Download“ wird dauerhaft gemerkt und kann ebenfalls über den Rucksack geändert werden. Das Löschen von Website-Daten entfernt diese Einstellungen.

Während des Downloads können beide Assistenten weiter bedient werden. Ein bereits laufender Weltauftrag erhält keine halbfertigen Dateien nachträglich. Nach Abschluss kann eine neue Erzeugung die fertigen Landschaftsdaten verwenden.

Im einfachen Modus startet der nationale Download ausschließlich über den Rucksack. Ein zuvor im Geo-Meister-Modus gesetzter Downloadschalter oder ausgewähltes Nationalarchiv kann deshalb beim anschließenden einfachen Weltbau keinen unsichtbaren Download auslösen. Die erweiterten Einstellungen bleiben für einen späteren Moduswechsel erhalten.

## Desktop-Implementierung

`src/geocraft/web/wizard.js` organisiert die vorhandenen Projektfelder in Schritten und synchronisiert die einfachen Regler. `wizard.css` enthält das zusätzliche Layout. Die ursprünglichen Feld-IDs, Projektverarbeitung und Kartenfunktionen bleiben verwendbar.

`TlmBootstrap` in `src/geocraft/tlm_bootstrap.py` verwaltet den gemeinsamen Bestand unter `<Datenverzeichnis>/shared/swisstlm3d`. Vorhandene GeoPackage- und FileGDB-Verweise aus Projekten und Downloadbelegen werden an ihrem bisherigen Speicherort wiederverwendet. Ein GeoPackage braucht eine lesbare Vektortabelle, eine FileGDB einen lesbaren Vektor-Layer. `.part`- und `.extracting`-Pfade gelten nicht als bereit.

| API | Zweck |
| --- | --- |
| `GET /api/tlm/status` | Lokaler Verfügbarkeitscheck und aktueller Fortschritt, ohne Netzabruf |
| `POST /api/tlm/download` | Den gemeinsamen Download anfordern oder seinen laufenden Zustand zurückgeben |
| `POST /api/tlm/cancel` | Einen laufenden Download pausieren; fertige Teilbytes bleiben erhalten |

Statuswerte sind `missing`, `queued`, `downloading`, `cancelling`, `ready`, `failed` und `interrupted`. Antworten enthalten außerdem `available`, `progress`, `message`, `error`, `paths`, `can_download`, `size_bytes` und `updated_at`.

Der Download verwendet einen eigenen Worker, getrennt von der Warteschlange für Welterzeugung. Gegenseitige Prüfungen verhindern einen doppelten nationalen Download über den Rucksack und den erweiterten Projekt-Datenplan. Die gemeinsame Sperre umfasst Prüfung und Veröffentlichung des Auftrags. Fertige Daten werden beim Anlegen, Planen und Starten geeigneter Projekte angeschlossen; ausdrückliche vorhandene Referenzen haben Vorrang. Offline-Demos bleiben unabhängig.

## Statische Browser-Implementierung

`browser/wizard.js` führt durch die Schritte und bindet den Rucksack an. `tlm-worker.js` führt den Download außerhalb des Welt-Workers aus. `tlm-cache.js` speichert Archiv und GeoPackage im Origin Private File System (OPFS).

Der Ablauf prüft die benötigten Speicher- und Entpackfunktionen vor dem Netzabruf, liest das offizielle STAC-Angebot und die ZIP64-Verzeichnisdaten in begrenzten HTTP-Bereichen und prüft die gemeldete Speicherquote. Der vollständige Download und das Entpacken schreiben mit begrenzten Puffern in Dateien. Die temporäre Belegung umfasst das Archiv und das entpackte GeoPackage; bereits vorhandene, passende Teilbytes werden bei der Quotenprüfung berücksichtigt.

Eine Datei wird erst nach Prüfung von Größe, CRC und SQLite-Kopf als fertig veröffentlicht. Ein Web Lock verhindert gleichzeitige Downloads in mehreren Tabs. Ein HTTP-Abbruch kann fortgesetzt werden, sofern die gespeicherte Datei zum aktuellen Angebot passt. Range-Antworten werden auch dann sicher verarbeitet, wenn der Anbieter `Content-Range` nicht über CORS freigibt: Status 206, erwartete Bereichslänge und die vollständigen Archivprüfungen bleiben erforderlich.

Ein fertiges GeoPackage wird als Datei über WORKERFS in die Python-Laufzeit eingebunden. Damit muss das nationale Archiv nicht durch den normalen ZIP-Import mit dessen 512-MiB-Grenze. Ausdrücklich gewählte lokale TLM-Dateien haben Vorrang. Nur vollständig veröffentlichte Dateien werden beim nächsten Weltbau übernommen.

### Praktische Grenzen

Das nationale Landschaftspaket ist groß. Seine tatsächliche Größe wird beim Start aus dem offiziellen Angebot gelesen. Browser brauchen ausreichend freien Speicher und eine passende Origin-Quota. Bei nicht unterstützten Funktionen oder zu wenig Speicher bleibt der Weltbau mit weniger Details verfügbar.

Der Tab muss während Download und Entpacken geöffnet bleiben. Ein neuer Aufruf kann vorhandene Teilbytes wiederfinden und einen Download fortsetzen, aber ein geschlossener Tab lädt nicht weiter. Website-Daten können vom Nutzer oder vom Browser gelöscht werden. HTTPS beziehungsweise localhost ist erforderlich.

Ein fertiges nationales GeoPackage spart erneute Downloads. Es ist keine Zusage, dass jedes Gerät große Ausschnitte und jede Kombination von Weltoptionen verarbeiten kann. Die bestehende Browsergrenze von 1024 Blöcken je Achse bleibt erhalten.

## Build und gezielte Prüfungen

Änderungen erfolgen in `browser/` und `src/geocraft/`. Die statische Distribution wird anschließend neu gebaut:

```bash
python scripts/build_browser.py
python scripts/build_browser.py --check
node tests/frontend_geometry.cjs
node tests/browser_runtime.cjs
node tests/browser_tlm_cache.cjs
python -m pytest -q
```

Die Python-Tests prüfen unter anderem den lokalen TLM-Check, die Wiederverwendung, Fehlerzustände, Abbruch/Fortsetzung, parallele Aufrufe und die gegenseitige Absicherung der Downloadwege. Die Node-Prüfungen verifizieren ZIP64, Deflate, CRC, OPFS-Wiederverwendung, Speicherfehler, Fortsetzung, CORS-Header und den Worker-Lebenszyklus mit kleinen kontrollierten Dateien.

Für die echte Oberfläche und den echten WASM-Export:

```bash
python tests/wizard_e2e.py --output browser-test-results/wizard
python tests/browser_e2e.py --output browser-test-results
```

`wizard_e2e.py` verwendet Chromium und die ausgelieferten Oberflächen. Geprüft werden beide Modi, Ortssuche und Kartenklick, Standards, Rücknavigation, Werterhalt, alle TLM-Entscheidungen, Countdown, Fokus, Auftragsübergabe, Wiederanlauf und schmale Bildschirme. Kartendienste, nationaler Download und Weltaufträge werden in diesem Bedienungstest kontrolliert ersetzt. Ein zusätzlicher Fall schreibt tatsächlich in OPFS, lädt die Seite neu und prüft die Wiederverwendung.

`browser_e2e.py` führt die echte Python-Engine im Browser mit komprimiertem Höhenmodell, JPEG-Luftbild und einer gezippten 3D-FileGDB aus. Java- und Bedrock-Dateien werden anschließend unabhängig mit `nbtlib` und `plyvel` geprüft. `CHROMIUM_PATH` erlaubt eine vorhandene Chromium-Datei; `--runtime` einen lokal bereitgestellten, festgelegten Pyodide-Laufzeitordner. Die GitHub-CI führt beide Browserprüfungen auf Linux aus und speichert die Ergebnisse als Workflow-Artefakt.

Zur Entwicklung von 1.5 wurden außerdem die echten nationalen ZIP64-Metadaten von swisstopo mit einem kleinen Bereichsabruf gelesen. Der komplette nationale Download und die Verarbeitung seines mehrgigabytegroßen GeoPackages wurden dabei nicht ausgeführt. Die automatisierte Prüfung der Exportdateien ersetzt keinen Import- und Spieltest im jeweiligen Minecraft-Client.
