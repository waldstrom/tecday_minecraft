# GeoCraft Studio

**Schweizer Geodaten herunterladen, verarbeiten und als Minecraft-Java-Welt erkunden.**

GeoCraft Studio ist eine lokale Python-Anwendung mit deutschem Browser-Dashboard.
Sie überträgt die fachlichen Verarbeitungsschritte der bereitgestellten
FME-Workbench **3DGeodaten2Minecraft.fmw** in eine eigenständige Anwendung:
swissALTI3D, 3D-Gebäude, Bodenbedeckung, Straßen, Bahn, Gewässer und Bäume
werden zu einer blockbasierten Landschaft.

Die Anwendung benötigt keine FME-Installation, keinen OpenAI-API-Schlüssel,
keinen Node-Build und keinen laufenden Minecraft-Server.

![Topografische Ausgabe des realen Möhlin-Testlaufs](docs/images/mohlin-output.png)

Beispielausgabe: 256 × 256 Meter bei Möhlin aus echtem Höhenmodell und
3D-Gebäuden. Dieser Test enthält keine TLM-Bodenbedeckung; die grüne
Grundfarbe ist deshalb das Standardmaterial.

## Schnellstart unter Windows

1. **Miniforge, Miniconda oder Anaconda mit Conda installieren**, falls noch nicht vorhanden.
   Empfohlen: [Miniforge von conda-forge](https://conda-forge.org/download/),
   Windows x86_64, Installation für den eigenen Benutzer.
2. Das Repository-ZIP vollständig in einen Ordner entpacken, beispielsweise
   **C:\GeoCraftStudio**. Nicht direkt aus der ZIP-Vorschau starten.
3. **Install_Conda.bat** doppelklicken. Die Installation richtet eine separate
   Conda-Umgebung ein und prüft die GIS-Abhängigkeiten.
4. **Start_Dashboard.bat** doppelklicken. Der lokale Dienst startet und öffnet
   das Dashboard im Standardbrowser, normalerweise unter **http://127.0.0.1:8765**.
5. Im Dashboard zuerst **Offline-Demo starten** ausprobieren oder einen Ort
   suchen, ein Gebiet auswählen und echte Geodaten laden.

Das Konsolenfenster bleibt während des Betriebs offen. **Stop_Dashboard.bat**
oder Strg+C im Dienstfenster beendet den Dienst. Ein erneuter Start öffnet einen
bereits laufenden Dienst desselben Datenverzeichnisses erneut.

**Diagnose.bat** zeigt Paketversionen und GIS-Treiber.
**Update_Environment.bat** aktualisiert die Installation nach einem Code-Update.
Details und manuelle Alternativen: [Windows-Installation](docs/INSTALL_WINDOWS.md).

## Arbeitsablauf

### 1. Gebiet festlegen

Ort oder Adresse suchen, Treffer übernehmen und Kantenlänge wählen.
Die LV95-Koordinaten des Mittelpunkts können auch direkt eingegeben werden.
Die Gebietsansicht ist ausdrücklich ein Schema, keine Hintergrundkarte.

Für den ersten echten Lauf eignen sich **256 oder 512 Meter Kantenlänge**
bei **2 Metern pro Block**. Mit 1 Meter pro Block wird feiner voxelisiert.
Die Obergrenze beträgt 1024 × 1024 horizontale Blockspalten.

### 2. Daten auswählen und herunterladen

**Verfügbare Daten finden** erstellt einen nachvollziehbaren Downloadplan.
Er enthält konkrete Quelldateien, Formate und bekannte Dateigrößen.

| Datensatz | Automatischer Datenweg | Umfang |
| --- | --- | --- |
| swissALTI3D | GeoTIFF in LV95, 2 m oder 0,5 m Ausgangsauflösung | Benötigte Kacheln, aktuellste verfügbare Version je Kachel |
| swissBUILDINGS3D 3.0 Beta | File-Geodatabase als ZIP | Benötigte Gebäudekacheln mit echten 3D-Flächen |
| swissTLM3D | GeoPackage als ZIP | Landesweiter Datensatz; explizit auswählbar |

Eine räumliche STAC-Suche schneidet die Quelldateien nicht serverseitig zu.
Das Zuschneiden erfolgt bei der Verarbeitung. Insbesondere swissTLM3D kann
mehrere Gigabyte benötigen. Landesweite beziehungsweise große Assets werden
**nicht automatisch vorausgewählt**.

Downloads nutzen eine temporäre Teildatei, Fortschrittsmeldungen, begrenzte
Wiederholungen und Fortsetzung, soweit der Server Range-Anfragen unterstützt.
Vor Übernahme werden Größe und vorhandene SHA256-Prüfsumme geprüft.
ZIP-Archive werden in einem separaten Zwischenordner entpackt.

### 3. Vorhandene Dateien verwenden

Alternativ lassen sich im Bereich für lokale Daten absolute Dateipfade
eintragen. Diese beziehen sich auf den Rechner, auf dem GeoCraft läuft.
Eine Datei pro Zeile; File-Geodatabases als vollständigen Ordner mit Endung
**.gdb** angeben, nicht deren Einzeldateien.

Unterstützte Datenwege:

- Höhenmodell: GeoTIFF mit bekanntem Koordinatensystem.
- Gebäude: FileGDB, DXF mit Flächen/Meshes und georeferenzierte Vektordaten.
- TLM: GeoPackage, FileGDB oder die thematischen Shapefiles der FME-Vorlage.
- Einzellayer: Bodenbedeckung, Straßen, Bahn, Gewässer, Bäume und Bauwerke.

DWG wird nicht direkt gelesen. Der automatische Gebäudedownload verwendet
das ebenfalls offiziell angebotene FileGDB-Format.
Die genauen unterstützten Geometrien und Abweichungen stehen im
[Portierungsbericht](docs/FME_PORTING.md).

### 4. Welt erstellen

**Welt erzeugen** startet die Verarbeitung als Hintergrundauftrag.
Fortschritt, aktuelle Phase, Protokoll und Fehler erscheinen im Dashboard.
Aufträge können abgebrochen werden. Nach einem Neustart wird ein zuvor
laufender Auftrag als unterbrochen markiert.

Erfolgreiche Läufe werden in getrennten Ausgabeordnern abgelegt.
Ein fehlgeschlagener neuer Lauf überschreibt keine zuvor erfolgreiche Welt.

Das Ergebnis umfasst:

- einen Minecraft-Java-Weltordner mit **level.dat** und **region/*.mca**;
- ein ZIP dieses Weltordners;
- eine topografische PNG-Vorschau;
- Metadaten zu Koordinatenabbildung, Eingaben, Einstellungen und Warnungen;
- Downloadnachweise und Auftragsprotokolle.

## In Minecraft öffnen

Exportziel ist **Minecraft Java Edition 1.20.4** (DataVersion 3700).
Bedrock Edition wird nicht unterstützt.

1. Das erzeugte Welt-ZIP herunterladen und entpacken.
2. Den Weltordner, in dem direkt **level.dat** liegt, nach
   **%APPDATA%\.minecraft\saves** kopieren.
3. Minecraft Java 1.20.4 starten und die Welt unter **Einzelspieler** öffnen.

Neuere Java-Versionen können eine Weltkonvertierung anbieten. Für den ersten
Test die angegebene Zielversion und eine Kopie der exportierten Welt verwenden.
Das Programm liefert weder das Minecraft-Spiel noch eine Spiellizenz mit.

## Koordinaten und Maßstab

Die Gebietsauswahl verwendet **CH1903+ / LV95, EPSG:2056**.
Ost wird zu Minecraft **+X**, Nord zu **-Z** und Höhe zu **+Y**.
Die vertikale Abbildung wird in den Ausgabemetadaten festgehalten.
2 Meter pro Block reduzieren die horizontale und vertikale räumliche Auflösung;
der zusätzliche Höhenfaktor verändert das Relief gezielt.

Die ursprüngliche FME-Datei verwendete einen alten Höhenbereich bis 255.
GeoCraft schreibt das moderne Java-Weltformat. Zu hohe Geometrien werden
gemeldet; fehlende Geländedeckung wird nicht als Höhenwert null ausgegeben.

Die synthetische Offline-Demo verwendet keine realen Geodaten.
Sie dient dem Funktionstest und ist in der Oberfläche und den Metadaten
entsprechend gekennzeichnet.

## Repository und Daten

| Pfad | Zweck |
| --- | --- |
| src/geocraft/server.py | Lokaler Webdienst und API |
| src/geocraft/catalog.py | Ortssuche und STAC-Downloadpläne |
| src/geocraft/downloads.py | Downloads, Prüfsummen, Entpacken |
| src/geocraft/processing.py | Geodatenverarbeitung und Voxelisierung |
| src/geocraft/minecraft.py | NBT-/Anvil-Weltexport |
| src/geocraft/web/ | Browseroberfläche ohne Build-Schritt |
| scripts/ | Windows-Installation und Hilfsprogramme |
| reference/workbench_inventory.json | Aus der FME-Datei extrahierte Spezifikation |
| tests/ | Prüfungen für Verarbeitung, Export, Downloads und API |
| data/ | Lokale Projekte, Quelldaten und Ergebnisse; durch Git ausgeschlossen |

Das ZIP enthält keine heruntergeladenen nationalen Geodatensätze und keine
Conda-Umgebung. Die lokale Konfiguration, Protokolle und Ausgabedaten sind
ebenfalls durch **.gitignore** ausgeschlossen.

Das Repository kann direkt in ein neues GitHub-Repository übernommen werden:

    git init
    git add .
    git commit -m "Initial GeoCraft Studio application"
    git branch -M main

Anschließend nach Wunsch ein eigenes Remote setzen und veröffentlichen.
Dieses Paket führt keine GitHub-Veröffentlichung aus.

## Entwicklung und Tests

    conda env create -f environment.yml
    conda activate geocraft-studio
    python -m pip install --no-deps -e .
    python -m pip install pytest httpx nbtlib
    python -m pytest
    python -m geocraft serve --open-browser

Für einen anderen Speicherort:

    python -m geocraft serve --open-browser --data-dir "D:\GeoCraftData"

Für einen anderen Startport:

    python -m geocraft serve --open-browser --port 8787

Der Dienst bindet ausschließlich an die lokale Loopback-Adresse.
Er ist für den eigenen Rechner ausgelegt, nicht als öffentlich gehosteter
Mehrbenutzerdienst. Ein einzelner Worker begrenzt konkurrierende Downloads
und Weltgenerierungen.

## Stand der Prüfung

Die tatsächlich ausgeführten Prüfungen und ihre Grenzen sind in
[VALIDATION.md](docs/VALIDATION.md) dokumentiert.
Die Anwendung ist eine nachvollziehbare Portierung und Weiterentwicklung
der bereitgestellten Workbench. Ohne Referenzausgabe aus FME lässt sich keine
blockgenaue Übereinstimmung mit dessen Geometriekern behaupten.

## Quellen und Lizenzen

- [geo.admin.ch STAC API v1](https://docs.geo.admin.ch/download-data/stac-api/overview.html)
- [geo.admin.ch Ortssuche](https://docs.geo.admin.ch/access-data/search.html)
- [swissALTI3D](https://www.swisstopo.admin.ch/de/hoehenmodell-swissalti3d)
- [swissBUILDINGS3D 3.0 Beta](https://www.swisstopo.admin.ch/de/landschaftmodell-swissbuildings3d-3-0-beta)
- [swissTLM3D](https://www.swisstopo.admin.ch/de/landschaftsmodell-swisstlm3d)
- [Nutzungsbedingungen geo.admin.ch](https://www.geo.admin.ch/en/terms-of-use)
- [Conda-Umgebungen](https://docs.conda.io/projects/conda/en/stable/user-guide/tasks/manage-environments.html)

Quellcode dieses Pakets: MIT, siehe **LICENSE**.
Geodaten bleiben unter den Bedingungen ihrer jeweiligen Anbieter.
Bei Weitergabe einer daraus erzeugten Welt den enthaltenen Quellenhinweis
beibehalten. Minecraft ist eine Marke von Mojang/Microsoft; dieses Projekt
ist kein offizielles Minecraft-Produkt.
