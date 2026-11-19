# Installation unter Windows

## Empfohlener Weg: Conda und Doppelklick

Voraussetzungen: Windows 10/11, 64 Bit, ein aktuelles Conda und Internet
für die Erstinstallation sowie reale Geodatendownloads.
8 GB RAM reichen für kleine Ausschnitte; für größere Gebiete sind 16 GB
oder mehr sinnvoll. Der Platzbedarf hängt vor allem von den Quelldaten ab.

1. Falls nötig [Miniforge](https://conda-forge.org/download/) für Windows
   x86_64 installieren. **Just Me** genügt. Keine Administrationsrechte und
   keine Änderung der systemweiten Python-Zuordnung sind erforderlich.
2. Das Repository vollständig entpacken.
3. **Install_Conda.bat** starten und die Installation abwarten.
4. **Start_Dashboard.bat** starten.

Der Installer erkennt übliche Miniforge-, Miniconda- und Anaconda-Pfade.
Er nutzt ausschließlich die in environment.yml genannten Conda-Kanäle.
Die GIS-Bibliotheken und GDAL kommen aus conda-forge.
Anschließend registriert pip lediglich dieses lokale Projekt ohne erneutes
Installieren der Abhängigkeiten.

Die separate Umgebung liegt standardmäßig unter:

    %LOCALAPPDATA%\GeoCraftStudio\env-<Kennung-des-Projektordners>

Die lokale Datei **.geocraft-install.json** merkt sich den genauen Pfad.
Quelldaten und Ergebnisse liegen dagegen im Unterordner **data** des
Repositorys. Beide gehören nicht ins Git-Repository.

## Bestehendes Conda an einem anderen Ort

In PowerShell im Repository-Verzeichnis:

    powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\install.ps1 -CondaExe "D:\Miniconda3\Scripts\conda.exe"

Eigene Position für die isolierte Umgebung:

    powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\install.ps1 -EnvPrefix "D:\CondaEnvs\geocraft"

Danach funktionieren die normalen Start- und Stopp-Dateien.
Die ExecutionPolicy-Option gilt nur für den gestarteten PowerShell-Prozess;
die systemweite Richtlinie wird nicht verändert. Falls eine Organisation
Skriptausführung untersagt, gelten deren Vorgaben.

## Manuelle Conda-Installation

In einer Miniforge-/Anaconda-Prompt im Repository-Verzeichnis:

    conda env create -f environment.yml
    conda activate geocraft-studio
    python -m pip install --no-deps --no-build-isolation -e .
    python -m geocraft doctor
    python -m geocraft serve --open-browser

Dieser manuelle Weg startet über die Prompt. Die Doppelklick-Dateien verwenden
ihre eigene gespeicherte Installation; für diese einmal **Install_Conda.bat**
ausführen.

## Installation ohne Conda

Für erfahrene Anwender mit passender Python-/GDAL-Umgebung:

    py -3.12 -m venv .venv
    .venv\Scripts\activate
    python -m pip install -e .
    python -m geocraft doctor
    python -m geocraft serve --open-browser

Dieser Weg hängt von den für das System verfügbaren Wheels und GDAL-Treibern
ab. Für Windows ist Conda der verlässlichere Ausgangspunkt, insbesondere
für FileGDB-TIN-Geometrien. Der Conda-Weg installiert GDAL ausdrücklich.

## Aktualisieren und Ordner verschieben

Vor einem Update den Dienst mit **Stop_Dashboard.bat** beenden.
Nach Code- oder Abhängigkeitsänderungen **Update_Environment.bat** ausführen.
Das Datenverzeichnis bleibt erhalten.

Nach Verschieben des Repositorys die Installation erneut ausführen, damit
die editierbare Python-Installation auf den neuen Quellcodepfad zeigt.
Der Launcher prüft den gespeicherten Repository-Pfad.

## Häufige Probleme

| Meldung oder Verhalten | Vorgehen |
| --- | --- |
| Conda nicht gefunden | Miniforge installieren oder den Conda-Pfad ausdrücklich angeben |
| Browser öffnet sich nicht automatisch | Die im Konsolenfenster ausgegebene lokale URL kopieren |
| Port 8765 belegt | Der Start sucht bis zu 20 aufeinanderfolgende Ports; genaue URL im Fenster |
| DLL- oder GDAL-Fehler | Über Start_Dashboard.bat beziehungsweise conda run starten; Diagnose.bat ausführen |
| Umgebung nach Umbenennen nicht auffindbar | Install_Conda.bat im neuen Ordner erneut ausführen |
| Download wegen HTTP-Fehler fehlgeschlagen | Protokoll lesen, später erneut starten; vorhandene geprüfte Dateien werden wiederverwendet |
| Fehlende Geländedeckung | Alle benötigten DEM-Kacheln laden oder den Ausschnitt verkleinern |
| Gebäude überschreiten den Höhenbereich | Höhenfaktor reduzieren, Maßstab vergröbern oder Ausschnitt verkleinern |
| Zu wenig freier Speicher | Kleineren Ausschnitt oder lokale TLM-Teildaten verwenden; ältere Projekt-Ausgaben bewusst archivieren |
| Auftrag nach Neustart unterbrochen | Erneut starten; der Status behauptet keinen weiterlaufenden Worker |

Auftragsprotokolle liegen im jeweiligen Projektordner unter **logs**,
allgemeine Dienstmeldungen in **data/server.log**.
