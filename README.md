# GeoCraft Studio 1.5

**Ein Gebiet der Schweiz auswählen, echte Geodaten verbinden und als Minecraft-Welt erkunden.**

GeoCraft Studio ist eine lokale Python-Anwendung mit deutschem Browser-Dashboard.
Sie überträgt die fachlichen Verarbeitungsschritte der bereitgestellten
FME-Workbench **3DGeodaten2Minecraft.fmw** in eine eigenständige Anwendung:
swissALTI3D, SWISSIMAGE, 3D-Gebäude, Bodenbedeckung, Straßen, Bahn, Gewässer
und Bäume werden zu einer blockbasierten Landschaft. Das Dashboard verbindet
Gebietsauswahl, Datenkatalog, Luftbildfarben und nachvollziehbare Weltexporte.
Neue Projekte erzeugen standardmäßig **Bedrock `.mcworld` und Java-Welt-ZIP**.
Der Bedrock-Export ist auch für den Import in Minecraft Education vorgesehen.

Die Anwendung benötigt keine FME-Installation, keinen OpenAI-API-Schlüssel,
keinen Node-Build und keinen laufenden Minecraft-Server.

## Neu in 1.5: die geführte Weltwerkstatt

Desktop-Dashboard und statische Browser-Version starten im einfachen Modus. Vier kurze Schritte führen vom Lieblingsort zur fertigen Welt: **Ort finden → Welt verzaubern beziehungsweise schmücken → Spielspaß → Losbauen**. Neue Welten beginnen mit **1 m pro Block** und einem **512 × 512 m großen Quadrat** um den gewählten Kartenpunkt. Ortssuche, Kartenklick, große Piktogramme, bunte Regler und Vor/Zurück-Schaltflächen machen die Auswahl ohne Datenkatalog oder Koordinatenkenntnisse möglich.

**„Ich bin ein Geo-Meister – ich weiß, was ich tue“** öffnet die erweiterte Ansicht. Datenquellen, eigene Dateien, Maße, Materialien, Gebäude, Höhlen und Exportoptionen sind in passenden Schritten und aufklappbaren Gruppen erreichbar. Beide Ansichten verwenden dieselben Projektfelder; ein Wechsel verwirft weder Einstellungen noch zugewiesene Dateien. Gespeicherte Desktop-Projekte behalten ihre bisherigen Werte. Die Standardwerte gelten für neue Welten.

Schon beim Seitenstart prüft GeoCraft, ob das **SwissTLM-Landschaftspaket** vorhanden ist. Andernfalls erklärt ein Dialog seinen Nutzen und bietet **im Hintergrund herunterladen**, **später herunterladen** und **ohne Download fortfahren**. Nach zehn sichtbaren Sekunden startet die Vorauswahl automatisch. Die Alternativen stoppen den Countdown; eine nicht mögliche Verfügbarkeitsprüfung startet keinen Download. Auf dem Desktop lässt sich der Countdown ausdrücklich anhalten, im Browser auch über die Tastaturbedienung des Dialogs.

Der Paketdownload läuft unabhängig vom Weltbau. Vorhandene Daten werden wiederverwendet; fehlgeschlagene oder pausierte Downloads lassen sich fortsetzen. Beim Bauen während des Downloads kommen ausschließlich bereits fertige Daten zum Einsatz. Nach Abschluss kann dieselbe Welt mit den zusätzlichen Landschaftsdetails erneut erzeugt werden.

- **Desktop:** Gemeinsamer Datenbestand für alle Projekte, Erkennung vorhandener GeoPackage-/FileGDB-Verweise und separater Downloadauftrag. Der Fortschritt erscheint im Landschafts-Rucksack.
- **Browser/FTP:** Eigenständiger Worker und dauerhafter Dateispeicher des Browsers (OPFS). ZIP64-Download und Entpacken erfolgen auf Browser-Datenträger statt im Arbeitsspeicher der Python-Laufzeit. Das nationale Paket benötigt mehrere GB freien Speicher, beim Entpacken vorübergehend Platz für Archiv und Nutzdaten. Fehlende Browserunterstützung oder zu wenig Speicher führen zu einer verständlichen Meldung und erlauben den Weltbau mit weniger Details. Der Browser-Tab muss während seines Downloads geöffnet bleiben.

Die einfache Ansicht versteckt Fachbegriffe und Verarbeitungsprotokolle. Quellenangaben bleiben in den Exporten und im Geo-Meister-Modus verfügbar. Die FHNW-Kennzeichnung lässt auf schmalen Bildschirmen Platz für die Bedienung.

[Aufbau, Downloadzustände und gezielte Prüfungen](docs/WORLD_WIZARD.md)

![Der einfache GeoCraft-Assistent mit farbigen Landschaftsreglern](docs/images/world-wizard-1-5.png)

Die Weltwerkstatt im einfachen Modus. Aufnahme der tatsächlichen Oberfläche aus dem automatisierten Bedienungstest; der gezeigte Datenstatus verwendet eine Testvorgabe.

## Browser-Version und Kreaturen

Der Ordner [`dist/`](dist/README.md) enthält eine vollständig statische Webapp für FTP-Hosting auf Cyon oder einem anderen HTTPS-Webspace. Die gemeinsame Python-Engine läuft mit Pyodide/WebAssembly in einem Browser-Worker. Dadurch verwenden Desktop und Browser dieselben Geodaten-, Gelände-, Gebäude-, Höhlen- und Exportregeln. Der Browser ist auf **1024 × 1024 Blöcke** begrenzt; das Desktop-Dashboard unterstützt weiterhin bis zu 4096 × 4096.

Der Besatz ist unabhängig von den Landschaftsreglern wählbar: Spielstandard, friedliche Tiere, Tiere und Gegner oder gefährliche Geschöpfe, mit **0–64 zusätzlichen Kreaturen je 16 × 16 Blöcke**. Geeignete Positionen werden anhand der fertigen Blöcke geprüft und in **Java und Bedrock** gespeichert. Teilweise gefüllte Rand-Chunks erhalten einen anteiligen Besatz.

[FTP-Installation, unterstützte Dateien und Browserprüfungen](dist/README.md)

[Prüfbericht mit realem 1024 × 1024-WASM-Export](docs/BROWSER_REVIEW.md)

## Relief und Weltexport in 1.3

![Die Eigernordwand als Minecraft-Blockmodell aus GeoCraft 1.3](docs/images/eigernordwand-1-3.png)

Eigernordwand, 1536 × 1536 m, 1879 m Höhenunterschied und 3 m pro Block. Die räumliche Vorschau zeigt die exportierten Oberflächenmaterialien. Höhenmodell und Luftbild stammen vom Bundesamt für Landestopografie swisstopo.

Mit **Höhenmodell vor dem Export prüfen** zeigt das Dashboard den gemessenen Höhenunterschied und die geplante Minecraft-Höhe. Die Standardeinstellung verschiebt zuerst die Geländebasis. Erst wenn der verfügbare Bauraum nicht reicht, reduziert sie den Höhenfaktor für Gelände und Bauwerke gemeinsam. Die horizontale Auflösung bleibt erhalten. Für maßstabsgebundene Unterrichtsvergleiche lässt sich **Basis und Höhenfaktor exakt einhalten** wählen.

In der Ebene liegen bei Standardtiefe acht Blöcke zwischen Oberfläche und Fundament. Unter Hängen, Felswänden, Kellern und Gewässern folgt das Fundament der lokalen Geometrie. Höhlen brauchen eine tragfähige Decke. Gebäude mit vermessenen Dachflächen erhalten je zusammenhängendem Grundriss einen gemeinsamen Ausbau. Unterwasserpflanzen haben in Bedrock eine zusätzliche Wasserschicht.

Bedrock und Java verwenden denselben berechneten Chunk. Wer nur die Unterrichtswelt benötigt, kann **Bedrock / Education** als einziges Zielformat wählen.

**Vorhandene Windows-Installation aktualisieren**

Dashboard schließen, die Programmdateien der neuen Version in den bisherigen Projektordner übernehmen, dann **Update_Environment.bat** und **Start_Dashboard.bat** ausführen. Im bisherigen Projekt **Gewässer, Brücken und Tunnel** aktivieren und einmal **Daten laden & Welt erzeugen** wählen. Vorhandene Raster bleiben wiederverwendbar. Weitere Exporte desselben Ausschnitts können **Nur vorhandene Daten verarbeiten** verwenden.

### Gebäudedaten nach einem Ortswechsel in 1.3.2

**Daten laden & Welt erzeugen** prüft, ob die verknüpften Gebäudedateien im neuen Ausschnitt tatsächlich Gebäude enthalten. Alte Downloadpläne mit ungeprüften lokalen Gebäuden werden beim Start verworfen. Für den Ausschnitt am KKL Luzern wird die swissBUILDINGS3D-Kachel **1150-41** angeboten. Die bisherigen lokalen Dateien bleiben für ihre ursprünglichen Projekte erhalten. Meldungen zur Lebensraumkarte betreffen die Bodenbedeckung. Bleiben im Export die 3D-Gebäude aus, weist GeoCraft separat darauf hin.

### Aare, Brücken und Tunnel in 1.3.1

OSM-Uferpolygone legen die Wasserfläche auch dort fest, wo die Lebensraumkarte keine Daten enthält. Luftbildfarben, Straßen und Bahn können die Wasserfläche nicht übermalen. Inseln bleiben ausgespart. Brückendecks liegen über dem Wasser. swissTLM3D hat bei deckungsgleichen Trassen Vorrang.

Kartierte Straßen- und Bahntunnel erhalten einen begehbaren Querschnitt, Durchlässe führen Wasser. Ohne vermessene Höhe wird die Lage unter dem Gelände und unter Flussbetten abgeleitet. Im Abenteuermodus ergänzen kartierte Räume, Gänge, Wände und Türen den Innenausbau innerhalb der passenden Gebäudehülle und Etage. Wo Innenraumdaten fehlen, greift der prozedurale Ausbau. Die exportierte Quellenliste enthält die Herkunft und Lizenz der verwendeten Geometrien.

## Schweizer Adventure-Welten

- **Desktop: bis 4096 × 4096 Blöcke**; High-End-Modus mit Warnung
  zu Rechenzeit, Arbeits- und Festplattenspeicher. Für den Einstieg kleine Ausschnitte wählen.
- **Drei Detailstufen:** klassisch, lebendig (Wald und Wasser) und Abenteuer
  (zusätzlich unterirdische Höhlen und Rohstoffadern).
- **Unterwasserwelten** mit uferabhängiger Tiefe, Sand-, Kies- und Lehmboden,
  Seegras, Kelp und Unterwasserlicht. swissBATHY3D wird bei passender Abdeckung
  verwendet, sonst ein ausdrücklich synthetisches Tiefenmodell.
- **Wilde Wälder** mit versetzten Baumpositionen, unterschiedlichen Kronen,
  Baumarten, Farnen, Sträuchern und Pilzen. CHM-Höhen und Waldmischungsgrad
  geben die Leitplanken vor, der Welt-Seed die Details.
- **Gebäude** erhalten nach Größe, Höhe und Klasse Chalet-, Haus-, Werkhallen-,
  Hochhaus- oder Sakral-Stil mit Fenstern, Türen, Gesimsen, Etagen, Möbeln,
  Treppen und bei geeigneten Gebäuden einem begehbaren Keller.
  Ab 64 Gebäude- und Dachgeometrien verteilt GeoCraft die Berechnung automatisch
  auf bis zu acht CPU-Prozesse. Im Auftragsprotokoll stehen die Zahl der
  verarbeiteten Geometrien, der Durchsatz pro Sekunde und die Prozesszahl.
  Für eine andere Obergrenze vor dem Dashboard-Start in PowerShell beispielsweise
  `$env:GEOCRAFT_BUILDING_WORKERS = "4"` setzen. Gültig sind 1 bis 32,
  begrenzt durch die verfügbaren CPUs. Mit 1 läuft die Verarbeitung seriell.
- **Passierbare Brücken** mit Deck, Geländer und Pfeilern über erhaltenem Wasser.
- **Kreativ oder Survival:** Letzteres aktiviert Tag-Nacht-Zyklus, Mob-Spawning
  und abbaubare synthetische Rohstoffe. Ausserhalb des Gebietes liegt Leere.
- **RTX (experimentell):** ein zweiter Bedrock-Export mit eingebettetem
  PBR-Resource-Pack (Farben, Normalen, MER-Karten) und separates Resource-Pack
  zum Importieren. Der normale Export bleibt unverändert nutzbar.

Forschungsstand, Vorbilder, Generierungsverfahren und ehrliche Grenzen:
[Prozedurale Welten](docs/PROCEDURAL_WORLDGEN.md).

## Neu in 1.1

- Lokale WebGIS-Oberfläche mit Schweizer Hintergrundkarten, verschiebbarer Karte,
  Zoom, zeichnbarem Rechteck, verschiebbarem Gebiet und überlagerten Quelldaten.
- Ein automatischer Ablauf von der Gebietsauswahl über Datenprüfung und Download
  bis zu beiden Weltexporten. Vorhandene lokale Dateien werden wiederverwendet.
- Durchsuchbarer Katalog mit **32 Quellen und Themen**: **neun automatische
  Datenprodukte**, **drei zusätzliche Vektorabfragen** sowie Karten und Recherchelinks.
- SWISSIMAGE-Farben für Geländeoberflächen und optional Dächer, mit einer
  wahrnehmungsbasierten Auswahl geeigneter Minecraft-Materialien.
- Echte Vegetationshöhen aus dem **LFI-Vegetationshöhenmodell**, ergänzt durch den
  **LFI-Waldmischungsgrad** und **WSL-Lebensraumklassen v1.2**.
- **114 geprüfte TLM-Objektcodes in 16 Ebenen** mit unterschiedlichen Regeln für
  Wälder, Reben, Obstgärten, Stein, Geröll, Moorboden, Parkplätze, Straßen,
  Bahnareale, Brücken, Dämme und weitere Bauwerke.
- Funktionsflächen wie Wasser, Eis, Straßen, Bahn und Bauwerke behalten
  ihre Materialien. Das Luftbild übermalt diese Funktionen nicht.
- Anzeige der verfügbaren Aufnahmejahre und wählbare Obergrenze für das Bildjahr.
  Der neueste verfügbare Stand kann von Kachel zu Kachel unterschiedlich sein.
- Luftbild-, Material- und räumliche Ergebnisvorschauen sowie erweiterte
  Metadaten zu Abdeckung, Farbzuordnung und Quellen.

Bestehende Projekte behalten beim Update zunächst ihren bisherigen
semantischen Farbstil. Neue Projekte sind auf Luftbildfarben voreingestellt.
Die Quellenrollen bleiben sichtbar: Ein Recherchelink allein verändert keine Welt.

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
5. Im Dashboard **Offline-Demo ausprobieren** wählen oder einen Ort suchen,
   ein Gebiet zeichnen und **Daten laden & Welt erzeugen** starten.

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
Die Hintergrundkarte verwendet den offiziellen WMS-Dienst von geo.admin.ch.
Mit **Karte** navigieren, mit **Gebiet zeichnen** ein Rechteck aufziehen und mit
**Gebiet verschieben** den Ausschnitt versetzen. Luftbild, Landeskarte, Relief
und Themenkarten helfen bei der Auswahl. Vorhandene lokale Raster und Vektoren
lassen sich als Kartenebenen prüfen; die Datenauskunft beschreibt die Quelle.
Bei nicht erreichbarem Kartendienst bleiben Koordinateneingabe und Offline-Demo
verfügbar; die Oberfläche zeigt den Ausfall ausdrücklich an.

Für den ersten echten Lauf eignen sich **256 oder 512 Meter Kantenlänge**
bei **2 Metern pro Block**. Mit 1 Meter pro Block wird feiner voxelisiert.
Die Obergrenze beträgt **4096 × 4096 horizontale Blockspalten**. Ein 4096er
Projekt umfasst bis zu 65 536 Chunks und benötigt einen leistungsfähigen
Computer, große Datenvolumen und viel freien Speicherplatz.

### 2. Daten verbinden und automatisch verarbeiten

Das empfohlene Vorgehen ist **Daten laden & Welt erzeugen**. Der Auftrag
prüft vorhandene Eingaben, sucht fehlende ausgewählte Daten, lädt passende
Ausschnitte, speichert Zusatzvektoren und erzeugt die gewählten Welten.
**Verfügbare Daten finden** und **Auswahl laden** stehen zusätzlich für einen
manuell prüfbaren Downloadplan zur Verfügung.

Eine bereits vorhandene TLM-Datei unter **swissTLM3D schon vorhanden?** mit
**Datei verknüpfen** referenzieren. GeoPackage und vollständiger FileGDB-Ordner
bleiben an ihrem Speicherort und können für mehrere Ausschnitte verwendet werden.

| Datensatz | Automatischer Datenweg | Umfang |
| --- | --- | --- |
| swissALTI3D | GeoTIFF in LV95, 2 m oder 0,5 m Ausgangsauflösung | Benötigte Kacheln, aktuellste verfügbare Version je Kachel |
| SWISSIMAGE | RGB-/RGBN-GeoTIFF, passend zur Blockgröße | Jüngstes verfügbares Aufnahmejahr je Kachel, optional bis zum gewählten Jahr |
| swissBUILDINGS3D 3.0 Beta | File-Geodatabase als ZIP | Benötigte Gebäudekacheln mit echten 3D-Flächen |
| swissTLM3D | GeoPackage als ZIP | Landesweiter Datensatz; explizit auswählbar |
| swissSURFACE3D Raster | Oberflächenmodell als GeoTIFF | Optional: plausible Waldhöhen aus der Differenz zum Geländemodell |
| swissBATHY3D | GeoTIFF oder ESRI-ASCII-Grid-ZIP | Optional: Seegrundhöhen in Lücken des DEM, nur in abgedeckten Seen |
| Vegetationshöhenmodell LFI | Gekachelte HTTP-Range-Ausschnitte des nationalen 1-m-COG-Mosaiks | Reale Vegetationshöhe über Grund; ein gemeinsames Raster auch bei Gebieten über 4 km |
| Waldmischungsgrad LFI | Gekachelte Ausschnitte eines 10-m-Klassifikationsrasters | Über mindestens etwa 30 m gemittelte Laub-/Nadelbaumwahrscheinlichkeit |
| Lebensraumkarte Schweiz v1.2 | Automatisch unterteilte Vektorabfragen, lokales Klassenraster und GeoJSON | TypoCH-Klassen auch für große Ausschnitte; jede Teilabfrage begrenzt und geprüft |

Eine räumliche STAC-Suche schneidet die Quelldateien nicht serverseitig zu.
Das Zuschneiden erfolgt bei der Verarbeitung. Insbesondere swissTLM3D kann
mehrere Gigabyte benötigen. Das nationale swissTLM3D-Archiv wird im manuellen Plan
**nicht automatisch vorausgewählt**. Der automatische Ablauf lädt es nur, wenn die
Option für den nationalen TLM-Download ausdrücklich aktiviert wurde.

Bei LFI-Höhen und Waldmischungsgrad werden nur Rasterfenster per HTTP-Bereichsabruf
geladen. Die Größe dieser Ausschnitte steht nach dem Zuschnitt fest; die Anwendung
lädt dafür keine vollständigen nationalen Rasterdateien. Bis zu 1024 × 1024
Ausgabezellen werden pro Teilfenster verarbeitet und nach der Prüfung nahtlos
zu einem LV95-GeoTIFF verbunden. Unterbrochene Downloads setzen bei bereits
abgeschlossenen Kacheln fort.

Zusätzlich werden **BAFU-Flachmoore**, **BAFU-Trockenwiesen/-weiden** und
**BAV-ÖV-Haltestellen** für das Gebiet abgefragt. Sie beeinflussen tatsächlich die
Bodenmaterialien beziehungsweise setzen kleine Orientierungselemente. Die drei
Zusatzabfragen behalten die Grenze von **200 Objekten je Quelle** und höchstens
**4096 m Kantenlänge**. Die Lebensraumkarte dagegen wird automatisch gekachelt:
maximal 1024 Ausgabezellen und 4096 m pro Abfrage, bei 200 Treffern rekursiv
kleinere Fenster. Kann ein Trefferlimit selbst auf Zellebene nicht sicher
aufgelöst werden, wird der Datensatz als fehlgeschlagen gemeldet und nicht
fälschlich als vollständig gespeichert. Lücken bleiben NoData.

Downloads nutzen eine temporäre Teildatei, Fortschrittsmeldungen, begrenzte
Wiederholungen und Fortsetzung, soweit der Server Range-Anfragen unterstützt.
Vor Übernahme werden Größe und vorhandene SHA256-Prüfsumme geprüft.
ZIP-Archive werden in einem separaten Zwischenordner entpackt.

Der Katalog enthält außerdem Kartenvergleiche mit Gemeindegrenzen,
geografischen Namen, Wanderwegen, Schutzinventaren, Arealstatistik und Geologie.
Weitere offizielle Datenportale
sind verlinkt. Jede Karte zeigt ihre Rolle: **Weltexport**, **Kartenvergleich**,
**Datenrecherche** oder **lokaler Import**. Eine Referenzkarte wird nicht
automatisch in Blöcke umgewandelt. Mehrere TLM-Themen nutzen dasselbe Archiv
und lösen keinen mehrfachen Landesdownload aus.

Quellen, Verknüpfungen und Einschränkungen: [Schweizer Datenkatalog](docs/SWISS_DATA_SOURCES.md).
Der Abgleich mit der öffentlich genannten Quellenliste von Manifold Blocks steht
in [MANIFOLD_SOURCES.md](docs/MANIFOLD_SOURCES.md).

### Luftbildfarben richtig verstehen

Im Farbstil **Luftbild** wird jede Ausgabezelle auf dem gleichen LV95-Raster
wie das Gelände aus den RGB-Bändern belegt. Die passende Vollblockfarbe wird
im CIELAB-Farbraum gesucht. **Ausgewogen** bietet eine größere Auswahl aus
Naturmaterialien, Beton, Terrakotta und Wolle; **Natürlich** begrenzt die Auswahl
auf eine natürliche Materialwirkung. Es wird kein Resource-Pack benötigt.

Vanilla-Minecraft erlaubt keine frei einstellbare RGB-Farbe für jeden Block.
Die Materialwahl ist daher eine nachvollziehbare Annäherung. Texturen,
Beleuchtung und Spielversion beeinflussen den Eindruck im Spiel zusätzlich.
Wasser, Eis, Wege, Bahn und andere Funktionsflächen behalten Vorrang vor dem
Farbabgleich. Dachfarben sind separat ein- und ausschaltbar.

SWISSIMAGE ist ein räumliches Mosaik. **Neuester verfügbarer Stand** bedeutet
nicht überall dasselbe Jahr und garantiert keine Sommeraufnahme. Eine
Jahresgrenze von etwa 2024 wählt je Kachel das jüngste verfügbare Bild bis 2024.
Das offiziell angegebene Bildjahr deckt mindestens 70 % einer Kachel ab.
Publikationsdatum und Aufnahmejahr werden getrennt dokumentiert. Die
RGBN-Produkte ab Aufnahmejahr 2026 werden mit ihren drei RGB-Bändern gelesen;
der zusätzliche Nahinfrarotkanal wird nicht als Transparenz interpretiert.
Fehlende Bilddeckung wird als Warnung und Abdeckungswert ausgegeben; dort
bleiben semantische Materialien erhalten.

Vegetationsflächen verwenden fachlich passende Boden- und Blattmaterialien.
LFI-Höhen steuern die Baumhöhe; fehlende Werte können durch ein vorhandenes
Oberflächenmodell minus DEM oder dokumentierte Standardhöhen ergänzt werden.
Der Waldmischungsgrad steuert eine räumliche Baumartenmischung und behauptet
keine Vermessung einzelner Baumarten. Die Lebensraumkarte liefert zusätzliche
Klassen, etwa Wiesen, Äcker und Reben. Wasser, Bahnareale und andere präzisere
Funktionsgeometrien bleiben darüber priorisiert.

### 3. Vorhandene Dateien verwenden

Alternativ lassen sich im Bereich für lokale Daten absolute Dateipfade
eintragen. Diese beziehen sich auf den Rechner, auf dem GeoCraft läuft.
Eine Datei pro Zeile; File-Geodatabases als vollständigen Ordner mit Endung
**.gdb** angeben, nicht deren Einzeldateien.

Unterstützte Datenwege:

- Höhenmodell: GeoTIFF mit bekanntem Koordinatensystem.
- Luftbild: georeferenziertes RGB-/RGBA-/RGBN-GeoTIFF; bei lokalen Dateien
  ohne Aufnahmedatum wird das unbekannte Bildjahr ausdrücklich ausgewiesen.
- Oberflächenmodell: georeferenziertes Höhenraster für optionale Waldhöhen.
- Vegetation: LFI-/CHM-Raster mit Höhen **über Grund**, nicht absoluten Meereshöhen.
- Waldmischung: LFI-Raster mit Laubbaum-Wahrscheinlichkeit von 0 bis 100 Prozent.
- Lebensräume: Klassenraster mit den unterstützten TypoCH-Codes und bekanntem CRS.
- Bathymetrie: Höhenraster einschließlich ESRI ASCII Grid mit bekanntem CRS.
- Gebäude: FileGDB, DXF mit Flächen/Meshes und georeferenzierte Vektordaten.
- TLM: GeoPackage, FileGDB oder die thematischen Shapefiles der FME-Vorlage.
- Einzellayer: Bodenbedeckung, Straßen, Bahn, Gewässer, Bäume und Bauwerke.

DWG wird nicht direkt gelesen. Der automatische Gebäudedownload verwendet
das ebenfalls offiziell angebotene FileGDB-Format.
Die genauen unterstützten Geometrien und Abweichungen stehen im
[Portierungsbericht](docs/FME_PORTING.md).

### 4. Welt erstellen

**Daten laden & Welt erzeugen** führt Datenbeschaffung und Verarbeitung
als Hintergrundauftrag aus. **Nur vorhandene Daten verarbeiten** verwendet die
bereits verknüpften und geladenen Eingaben ohne neue Datenbeschaffung.
Fortschritt, aktuelle Phase, Protokoll und Fehler erscheinen im Dashboard.
Aufträge können abgebrochen werden. Nach einem Neustart wird ein zuvor
laufender Auftrag als unterbrochen markiert.

Erfolgreiche Läufe werden in getrennten Ausgabeordnern abgelegt.
Ein fehlgeschlagener neuer Lauf überschreibt keine zuvor erfolgreiche Welt.

Das Ergebnis umfasst:

- eine Bedrock-Welt mit eigener **level.dat**, **db/** und **.mcworld**-Datei,
  wenn Bedrock ausgewählt ist;
- einen Minecraft-Java-Weltordner mit **level.dat** und **region/*.mca**,
  wenn Java ausgewählt ist;
- ein ZIP dieses Java-Weltordners, wenn Java ausgewählt ist;
- optional eine zusätzliche experimentelle RTX-Welt als .mcworld und ein
  separates PBR-Resource-Pack als .mcpack;
- eine topografische PNG-Vorschau;
- eine räumliche Modellvorschau und eine unbeschattete Materialansicht;
- bei verwendeten Luftbildern die auf das Blockraster resampelte RGB-Ansicht;
- Metadaten zu Koordinatenabbildung, Eingaben, Einstellungen und Warnungen;
- Downloadnachweise und Auftragsprotokolle.

## In Minecraft öffnen

### Bedrock und Minecraft Education

Standardmäßig steht eine **`.mcworld`-Datei** bereit. Sie enthält eine echte
Bedrock-Welt mit LevelDB-Daten und richtet sich an **Bedrock ab 1.20.50** sowie
kompatible Minecraft-Education-Versionen.

1. Die `.mcworld`-Datei im Ergebnisbereich herunterladen.
2. Unter Windows mit der gewünschten Minecraft-Anwendung öffnen. Für Minecraft
   Education alternativ **Spielen / Play → Importieren / Import** wählen und
   diese Datei auswählen.
3. Die importierte Welt öffnen. Für einen Unterrichtseinsatz zunächst einen
   kleinen Ausschnitt mit der tatsächlich eingesetzten Schulversion prüfen.

Die [offizielle Education-Anleitung](https://edusupport.minecraft.net/hc/en-us/articles/360047555391-Import-Export-and-Manage-Worlds)
beschreibt diesen Importweg. Die Exportstruktur wurde automatisiert geprüft und
die Datenbank unabhängig gelesen; ein Import in eine laufende Minecraft- oder
Education-Anwendung wurde hier **nicht ausgeführt**.

### Java Edition

Der zusätzliche Java-Export richtet sich an **Minecraft Java Edition 1.20.4**
(DataVersion 3700).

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
GeoCraft schreibt die angegebenen Java- und Bedrock-Weltformate. Zu hohe Geometrien werden
gemeldet; fehlende Geländedeckung wird nicht als Höhenwert null ausgegeben.

Die synthetische Offline-Demo verwendet keine realen Geodaten.
Sie dient dem Funktionstest und ist in der Oberfläche und den Metadaten
entsprechend gekennzeichnet.

## Repository und Daten

| Pfad | Zweck |
| --- | --- |
| src/geocraft/server.py | Lokaler Webdienst und API |
| src/geocraft/catalog.py | Ortssuche und STAC-Downloadpläne |
| src/geocraft/sources.py | Schweizer Datenkatalog und Datenpakete |
| src/geocraft/maps.py | Begrenzte und zwischengespeicherte WMS-Kartenvorschauen |
| src/geocraft/downloads.py | Downloads, Prüfsummen, Entpacken |
| src/geocraft/processing.py | Geodatenverarbeitung und Voxelisierung |
| src/geocraft/worldgen.py | Seed-basierte Höhlen, Rohstoffe, Unterwasserhabitate und Unterholz |
| src/geocraft/architecture.py | Gebäudeklassen, Fassaden, Fenster, Innenräume und Keller |
| src/geocraft/rtx.py | Experimentelles Bedrock-PBR-Resource-Pack |
| src/geocraft/orthophoto.py | Georeferenzierte Luftbilder und Abdeckungsprüfung |
| src/geocraft/vegetation.py | LFI-Höhen und Waldmischung als begrenzte Rasterfenster |
| src/geocraft/semantics.py | Geprüfte TLM-Klassen, Materialien und Prioritäten |
| src/geocraft/semantic_sources.py | Zusätzliche Vektordaten für den Gebietsausschnitt |
| src/geocraft/habitat.py | Lebensraumkarte v1.2 und TypoCH-Regeln |
| src/geocraft/workflow.py | Wiederverwendung lokaler Daten und automatischer Ablauf |
| src/geocraft/palette.py | Materialien und wahrnehmungsbasierte Farbzuordnung |
| src/geocraft/minecraft.py | NBT-/Anvil-Weltexport |
| src/geocraft/bedrock.py | Bedrock-Datenbank und .mcworld-Export |
| src/geocraft/web/ | Browseroberfläche ohne Build-Schritt |
| scripts/ | Windows-Installation und Hilfsprogramme |
| reference/workbench_inventory.json | Aus der FME-Datei extrahierte Spezifikation |
| tests/ | Prüfungen für Verarbeitung, Export, Downloads und API |
| data/ | Lokale Projekte, Quelldaten und Ergebnisse; durch Git ausgeschlossen |

Das ZIP enthält keine heruntergeladenen nationalen Geodatensätze und keine
Conda-Umgebung. Die lokale Konfiguration, Protokolle und Ausgabedaten sind
ebenfalls durch **.gitignore** ausgeschlossen.

Ein bestehender Git-Checkout kann regulär aktualisiert werden. Datenordner und
Ausgaben bleiben lokal; das Programm veröffentlicht sie nicht auf GitHub.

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
Der reale Möhlin-Lauf prüfte unter anderem eine Bedrock-Welt mit 64 Chunks,
1.536 Subchunks und 39 Vegetationsobjekten. LFI-Höhen deckten den Ausschnitt
vollständig ab; die Lebensraumkarte etwa 85,2 % und der Waldmischungsgrad etwa
9,2 %. Letzterer enthält nur klassifizierte Gehölzflächen, weshalb NoData außerhalb
dieser Flächen erwartbar ist. Diese Stichprobe belegt keine schweizweite Vollständigkeit.
Die Anwendung ist eine nachvollziehbare Portierung und Weiterentwicklung
der bereitgestellten Workbench. Ohne Referenzausgabe aus FME lässt sich keine
blockgenaue Übereinstimmung mit dessen Geometriekern behaupten.

## Quellen und Lizenzen

- [geo.admin.ch STAC API v1](https://docs.geo.admin.ch/download-data/stac-api/overview.html)
- [geo.admin.ch Ortssuche](https://docs.geo.admin.ch/access-data/search.html)
- [swissALTI3D](https://www.swisstopo.admin.ch/de/hoehenmodell-swissalti3d)
- [SWISSIMAGE](https://www.swisstopo.admin.ch/de/orthobilder-swissimage-10-cm)
- [swissBUILDINGS3D 3.0 Beta](https://www.swisstopo.admin.ch/de/landschaftmodell-swissbuildings3d-3-0-beta)
- [swissTLM3D](https://www.swisstopo.admin.ch/de/landschaftsmodell-swisstlm3d)
- [Vegetationshöhenmodell LFI](https://www.envidat.ch/metadata/vegetation-height-model-nfi)
- [Waldmischungsgrad LFI](https://www.envidat.ch/metadata/forest-type-nfi)
- [Lebensraumkarte Schweiz v1.2](https://www.envidat.ch/metadata/the-habitat-map-of-switzerland-v1_2-2025)
- [Nutzungsbedingungen geo.admin.ch](https://www.geo.admin.ch/en/terms-of-use)
- [Conda-Umgebungen](https://docs.conda.io/projects/conda/en/stable/user-guide/tasks/manage-environments.html)

Quellcode dieses Pakets: MIT, siehe **LICENSE**.
Geodaten bleiben unter den Bedingungen ihrer jeweiligen Anbieter.
Bei Weitergabe einer daraus erzeugten Welt den enthaltenen Quellenhinweis
beibehalten. SWISSIMAGE enthält bei großen Seen teilweise Planet-Bildmaterial;
der entsprechende ergänzende Quellenhinweis wird mitgeführt.
LFI-Höhen führen ihre ODbL-/DbCL-Bedingungen und DOI-Zitation mit; die
Lebensraumkarte v1.2 führt CC BY 4.0 und ihre eigene DOI-Zitation. Lokale Eingaben
benötigen die Quellenangaben ihrer jeweiligen Herausgeber.
Minecraft ist eine Marke von Mojang/Microsoft; dieses Projekt
ist kein offizielles Minecraft-Produkt.
