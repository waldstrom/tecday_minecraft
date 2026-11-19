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

Im Dashboard kann **Offline-Demo ausprobieren** sofort den Export prüfen.
Für einen realen Ort zunächst 256 oder 512 Meter bei 2 Metern pro Block wählen:
Ort suchen, auf der Karte **Gebiet zeichnen** benutzen und anschließend
**Daten laden & Welt erzeugen** starten. Neue Projekte erzeugen
standardmäßig eine Bedrock-`.mcworld` und ein Java-Welt-ZIP.

Eine vorhandene swissTLM3D-Datei mit **Datei verknüpfen** referenzieren. Ein
GeoPackage oder vollständiger FileGDB-Ordner kann an seinem bisherigen Ort bleiben
und für viele Ausschnitte wiederverwendet werden. Das nationale TLM-Archiv wird
im automatischen Ablauf nur nach Aktivierung der entsprechenden Downloadoption
geladen; es kann mehrere Gigabyte groß sein.

LFI-Vegetationshöhen, Waldmischungsgrad und Lebensraumkarte sind reale Eingaben
für den Weltexport. LFI-Raster werden als kleine Gebietsausschnitte gelesen.
Die zusätzlichen Vektorabfragen sind begrenzt; Abdeckungslücken werden angezeigt
und nicht durch erfundene Daten ersetzt.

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

Version 1.1 verwendet weiterhin die GIS-Umgebung aus `environment.yml`.
Für den Bedrock-Export ist keine separate LevelDB-Installation erforderlich.
Vorhandene Projekte
behalten ihren semantischen Farbstil. Für Luftbildfarben im Dashboard
**SWISSIMAGE** auswählen, die benötigten Kacheln laden und den Farbstil
auf **Luftbild** umstellen. Die neue Welt wird in einem eigenen Ausgabeordner
angelegt. Für einen schnellen Einstieg eignen sich 256 oder 512 Meter
Kantenlänge und 2 Meter pro Block.

Die neuen Eingaben **LFI-Vegetationshöhen**, **Waldmischungsgrad** und
**Lebensraumkarte** bei einem bestehenden Projekt bewusst auswählen. Für
ein bereits vorhandenes Projekt auch die gewünschten Exportformate prüfen:
Bedrock und Java können separat gewählt werden.

Nach Verschieben des Repositorys die Installation erneut ausführen, damit
die editierbare Python-Installation auf den neuen Quellcodepfad zeigt.
Der Launcher prüft den gespeicherten Repository-Pfad.

## Die Welt auf dem Schulrechner öffnen

### Bedrock / Minecraft Education

Die **`.mcworld`-Datei** herunterladen und mit Minecraft öffnen. In Minecraft
Education kann sie über **Play / Spielen → Import / Importieren** ausgewählt
werden. Die Datei muss dafür nicht als Java-Welt entpackt werden.

Der Export richtet sich an Bedrock ab **1.20.50** und kompatible
Education-Versionen. Die erzeugte Struktur und Datenbank wurden geprüft;
ein tatsächlicher Import in die Schulversion wurde in dieser Entwicklungsumgebung
nicht durchgeführt. Vor dem Unterricht einen kleinen Ausschnitt importieren.
Die offizielle Anleitung steht unter
https://edusupport.minecraft.net/hc/en-us/articles/360047555391-Import-Export-and-Manage-Worlds.

### Minecraft Java

Das zusätzliche **Java-Welt-ZIP** entpacken. Den enthaltenen Weltordner, in dem
direkt `level.dat` liegt, nach `%APPDATA%\.minecraft\saves` kopieren und mit
Minecraft Java **1.20.4** öffnen. Bedrock/Education verwenden stattdessen die
`.mcworld`-Datei.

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
| Kartenvorschau nicht erreichbar | Erneut laden oder andere Ebene wählen; Koordinateneingabe und lokale Verarbeitung bleiben nutzbar |
| Luftbild fehlt oder hat Lücken | SWISSIMAGE-Kacheln des Ausschnitts laden; Abdeckung und Bildjahr prüfen, gegebenenfalls die Jahresgrenze entfernen |
| LFI-Höhenquelle nicht erreichbar | Protokoll prüfen und später erneut laden; es wird kein vollständiges nationales Raster als Ersatz heruntergeladen |
| Waldmischungsgrad zeigt NoData | Außerhalb klassifizierter Gehölzflächen normal; NoData bedeutet nicht „0 Prozent Laubbäume“ |
| Lebensraumkarte / Zusatzvektoren erreichen 200 Objekte | Gebiet verkleinern oder geeignete Originaldaten lokal importieren; die Anwendung zeigt mögliche Unvollständigkeit |
| `.mcworld` öffnet die falsche Anwendung | Mit der gewünschten Bedrock-/Education-Anwendung öffnen oder deren Importfunktion verwenden |
| Farbergebnis weicht vom Foto ab | Minecraft bietet eine endliche Materialpalette; „Ausgewogen“ hat mehr Farbtöne, „Natürlich“ eine begrenzte Auswahl |
| Gebäude überschreiten den Höhenbereich | „Automatisch ans Relief anpassen“ wählen. Meldet auch der automatische Export einen Fehler, Höhenattribute und Höhenbezug der lokalen Gebäude prüfen. |
| Zu wenig freier Speicher | Kleineren Ausschnitt oder lokale TLM-Teildaten verwenden; ältere Projekt-Ausgaben bewusst archivieren |
| Auftrag nach Neustart unterbrochen | Erneut starten; der Status behauptet keinen weiterlaufenden Worker |

Auftragsprotokolle liegen im jeweiligen Projektordner unter **logs**,
allgemeine Dienstmeldungen in **data/server.log**.
