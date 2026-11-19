# Schweizer Datenquellen und Luftbildfarben

Stand der geprüften Produktseiten, STAC-Collections und WMS-Layer: **19. November 2026**.

GeoCraft verbindet **neun automatische Raster-/Vektordatenwege und drei zusätzliche
räumliche Vektorabfragen** mit weiteren Schweizer Karten und Recherchezugängen.
Der Quellenkatalog umfasst **32 Einträge**:
Einige zeigen unterschiedliche Themen desselben swissTLM3D-Archivs, andere sind
Vergleichskarten oder Recherchelinks. Die Kennzeichnung in der Oberfläche zeigt,
welche Quelle tatsächlich den Weltexport verändert.

## Direkt verwendbare Daten

| Datensatz | STAC-Collection | Verwendung | Umfang / Format |
| --- | --- | --- | --- |
| [swissALTI3D](https://www.swisstopo.admin.ch/de/hoehenmodell-swissalti3d) | `ch.swisstopo.swissalti3d` | Gelände ohne Gebäude und Bäume | Gekachelte GeoTIFF/COG, 0,5 oder 2 m |
| [SWISSIMAGE](https://www.swisstopo.admin.ch/en/orthoimage-swissimage-10) | `ch.swisstopo.swissimage-dop10` | Bildfarben für sichtbare Oberflächen | Gekachelte GeoTIFF/COG; Wahl der Auflösung passend zum Blockraster |
| [swissBUILDINGS3D 3.0 Beta](https://www.swisstopo.admin.ch/de/landschaftmodell-swissbuildings3d-3-0-beta) | `ch.swisstopo.swissbuildings3d_3_0` | Gebäudevolumen und Dachgeometrie | Gekachelte FileGDB-Archive; nationale Vollabdeckung wird nicht automatisch ausgewählt |
| [swissTLM3D](https://www.swisstopo.admin.ch/de/landschaftsmodell-swisstlm3d) | `ch.swisstopo.swisstlm3d` | Wasser, Verkehrsflächen, Vegetation und unterstützte Bauwerke | Nationales GeoPackage-ZIP; Zuschnitt nach dem Download |
| [swissSURFACE3D Raster](https://www.swisstopo.admin.ch/en/height-model-swisssurface3d-raster) | `ch.swisstopo.swisssurface3d-raster` | Optionale Oberflächenhöhen, etwa für Vegetation | Gekacheltes GeoTIFF, 0,5 m; enthält auch Gebäude |
| [swissBATHY3D](https://www.swisstopo.admin.ch/en/height-model-swissbathy3d) | `ch.swisstopo.swissbathy3d` | Optionale Seegrundhöhen | Nur ausgewählte Seen; GeoTIFF oder ESRI-ASCII-Grid-ZIP, teilweise ganzer See |
| [Vegetationshöhenmodell LFI](https://www.envidat.ch/metadata/vegetation-height-model-nfi) | EnviDat DOI `10.16904/1000001.1` / zugehörige Collection `ch.bafu.landesforstinventar-vegetationshoehenmodell` | Bevorzugte reale Höhen über Grund für Vegetation | Aktuelles nationales 1-m-COG-Mosaik, nur AOI per HTTP-Range |
| [Waldmischungsgrad LFI](https://www.envidat.ch/metadata/forest-type-nfi) | `ch.bafu.landesforstinventar-waldmischungsgrad` | Räumlich gemittelte Orientierung für Laub-/Nadelbaummischung | 10-m-Raster mit Laubbaum-Wahrscheinlichkeit, nur AOI per HTTP-Range |
| [Lebensraumkarte Schweiz v1.2](https://www.envidat.ch/metadata/the-habitat-map-of-switzerland-v1_2-2025) | `ch.bafu.lebensraumkarte-schweiz` | TypoCH-Klassen für Wiesen, Äcker, Reben, Wälder und weitere Lebensräume | Gekachelte GeoAdmin-Vektorabfragen, lokal auf Blockraster abgebildet |

Alle Geometrien und Raster werden für die Verarbeitung auf **LV95 / EPSG:2056**
und ein gemeinsames Blockraster bezogen. Ein STAC-Bounding-Box-Filter sucht passende
Dateien; er schneidet ihren Inhalt nicht auf das Projektgebiet zu. Das gilt besonders
für das nationale TLM-Archiv und für ganze Seen.

Die beiden zusätzlichen Höhenprodukte sind Expertenoptionen. Ein Oberflächenmodell
ersetzt kein Geländemodell: Gebäude und Vegetation sind darin ausdrücklich enthalten.
Ebenso beschreibt eine Bathymetrie den Seegrund und keinen aktuellen Wasserspiegel.
Raster verschiedener Jahre können voneinander abweichen. Fehlende Bathymetriedaten
außerhalb der erfassten Seen sind normal.

### Vegetationshöhe und Waldmischung tatsächlich verwenden

`vegetation` ist ein **Höhenmodell über Grund**, kein Oberflächenmodell mit
Meereshöhen. Es wird deshalb nicht nochmals vom DEM abgezogen. Der aktuell
veröffentlichte vollständige LFI-Datensatz ist das Mosaik **2025 mit Bildständen
2018–2025**. Die Quelle normalisiert Stereoluftbilder mit swissALTI3D und maskiert
Gebäude sowie andere künstliche Objekte. Die jährlichen GeoAdmin-STAC-Raster sind
Erfassungsteilgebiete; die Anwendung ermittelt daher über den offiziellen
EnviDat-Datensatz das vollständige nationale Mosaik.

Das nationale COG ist etwa 62 GB groß. GeoCraft lädt es **nicht vollständig**:
Ein überprüfter HTTP-206-Bereichsabruf liefert nur die benötigten Blöcke. Jedes
Teilfenster enthält höchstens **1024 × 1024 Zellen**. Der Hintergrundauftrag
fügt die geprüften Fenster pixelgenau zu einem gemeinsamen LV95-Raster zusammen,
auch bei **4 km und größeren Gebieten**. Bereits geladene Fenster liegen bis
zum erfolgreichen Abschluss in einem SHA256-geprüften lokalen Zwischenspeicher;
bei Abbruch oder Netzstörung werden sie erneut verwendet. Ohne Range-Unterstützung bricht
dieser optionale Datenweg ab. Gültige Nullhöhen bleiben Null; NoData bleibt fehlend.
Beim Verkleinern erhält die Maximum-Resampling-Methode Kronenspitzen innerhalb
einer Ausgabezelle. Downloadnachweise enthalten den tatsächlichen Ausschnitt,
Quelle, Rasterauflösung, Lizenz und die Prüfsumme der lokalen Datei.

Der LFI-Waldmischungsgrad enthält **modellierte Laubbaum-Wahrscheinlichkeiten
von 0 bis 100 Prozent**. Die aktuelle COG-Version bezieht sich auf die
Klassifikation 2023 aus Sentinel-Daten 2021–2023. Der Anbieter warnt ausdrücklich
vor einer Interpretation einzelner Pixel als gemessene Baumarten einzelner Kronen.
Die Verarbeitung verwendet eine räumliche Mittelung auf Bestandesebene (mindestens
etwa 30 m). Fehlende Werte sind keine Nadelbaumwahrscheinlichkeit von null Prozent.

### Zusätzliche nationale Vektordaten im Ausschnitt

`wetlands`, `dry_grasslands` und `public_transport` werden mit jeweils **einer**
GeoAdmin-Feature-Abfrage für das genaue Projektgebiet eingelesen und als
nachvollziehbarer GeoJSON-Snapshot gespeichert. Das sind echte Exportdaten:

| Datenquelle | Konkrete Wirkung | Bewusste Begrenzung |
| --- | --- | --- |
| BAFU Flachmoore | Feuchte Bodenmaterialien innerhalb echter Inventarpolygone | Moorfläche ist nicht automatisch offene Wasserfläche |
| BAFU Trockenwiesen/-weiden | Gras-/Bodenklassen innerhalb inventarisierter Lebensräume | Keine Aussage über die aktuelle Mahd oder einzelne Pflanzen |
| BAV ÖV-Haltestellen | Kleine Orientierungselemente an echten Haltepunkten | Gleisenden und andere reine Betriebspunkte sind keine Haltestellen; keine erfundenen Stationsgebäude |

Diese Abfragen sind auf 4096 m Kantenlänge und 200 Objekte je Quelle begrenzt.
Eine erreichte Objektgrenze wird als mögliche Unvollständigkeit ausgewiesen.
Es gibt für diese drei Zusatzquellen keine automatische Aufteilung und keine versteckte
Vollabfrage. **Anders die Lebensraumkarte:** Sie wird bei größeren AOIs in
höchstens 1024 Zellen / 4096 m große Teilfenster zerlegt. Die 200er-Objektgrenze
gilt für jede Teilabfrage; bei Erreichen dieser Grenze wird das Fenster
pixelgenau weiter unterteilt. Ist selbst in einer Zelle keine vollständige
Antwort möglich oder wären über 4096 Abfragen nötig, bleibt der Auftrag
transparent unvollständig und wird nicht als belastbares Raster übernommen.
Bereits abgeschlossene Abfragekacheln werden beim nächsten Versuch wiederverwendet.
Die Lebensraumkarte nutzt weiterhin nur den gewählten Gebietszugriff;
ein Habitat-Code beschreibt eine kartierte oder modellierte Klasse, keine
garantierte aktuelle Feldbeobachtung. Das zugeschnittene GeoJSON wird neben dem
Klassenraster erhalten; nicht abgedeckte Zellen bleiben NoData. Verwendet wird
die aktuelle Version v1.2, nicht die ältere v1.1. Karten mit statistischen Informationen,
beispielsweise die Arealstatistik, werden weiterhin nicht in physische Geometrie
umgedeutet.

Das Sicherheitsbudget für optionale Ausschnittraster beträgt maximal 16 384
Zellen pro Seite und 64 Millionen Rasterzellen insgesamt. Der Minecraft-Export
ist separat auf 4096 × 4096 Blockspalten begrenzt. Mehrere Teilfenster sind
keine zusätzlichen ausgewählten Dateien im Downloadplan. Fortschritt, Kachelzahl,
Wiederaufnahme und Herkunft erscheinen im Auftragsprotokoll und Quellennachweis.

## SWISSIMAGE: Bildjahr, Sommer und Blockfarbe

### Auswahl des jüngsten vorhandenen Bildjahrs

Der Downloadplan folgt allen relevanten STAC-Folgeseiten und wählt **für jede
räumliche Kachel einzeln** die jüngste unterstützte Aufnahmeversion. Damit gehen
ältere Nachbarkacheln nicht verloren, wenn ein Teil des Projektgebiets bereits
aktualisiert wurde.

Mit `orthophoto_year` lässt sich eine obere Grenze setzen. `2024` bedeutet
beispielsweise: pro Kachel das jüngste verfügbare Bildjahr **bis einschließlich
2024**. Es ist keine Garantie, dass jede Kachel genau aus diesem Jahr stammt.
Kacheln ohne bestimmbares Bildjahr werden bei einer solchen Grenze nicht gewählt.

Die [Produktbeschreibung](https://www.swisstopo.admin.ch/en/orthoimage-swissimage-10)
beschreibt einen regionalen Aktualisierungszyklus. Das ausgewiesene Jahr entspricht
der Aufnahme, die mindestens 70 % der betreffenden Kachel liefert. Es gilt daher
nicht zwingend für jeden Bildpunkt. Die
[Produktinformation](https://www.swisstopo.admin.ch/dam/de/sd-web/WchyQCcLkyd9/Produktinfo_SWISSIMAGE10cm_DE.pdf)
unterscheidet Frühjahrserfassungen ohne Laub und Sommererfassungen mit Laub. Ein
schweizweit einheitliches „Mosaik vom letzten Sommer“ kann dieser Dienst nicht
versprechen.

Die STAC-Zeitangabe `YYYY-01-01T00:00:00Z` ist für diese Bildkacheln ein Jahreslabel,
kein nachgewiesener Flugtermin am 1. Januar. Der Downloadplan führt deshalb getrennt:

- `acquisition_year`: Bildjahr der Orthofotokachel;
- `acquisition_datetime`: unbekannt, solange kein exakter Flugtermin vorliegt;
- `acquisition_date_precision`: `year` oder `unknown`;
- `publication_datetime`: Zeitpunkt der Bereitstellung laut STAC-Metadaten;
- `metadata_updated_at`: Änderungszeitpunkt der Katalog-/Asset-Metadaten;
- `season_verified`: `false`, da das Bildjahr allein die Saison nicht belegt.

Ab der [Produktumstellung 2026](https://www.swisstopo.admin.ch/en/new-aerial-imaging-sensor)
erscheinen auch True-Orthofotos mit **RGBN, vier 8-Bit-Kanälen**. Der Farbworkflow
nutzt Rot, Grün und Blau; der vierte Kanal ist Nahinfrarot, keine Transparenz.
Die [erste veröffentlichte Region](https://www.swisstopo.admin.ch/en/orthoimage-swissimage-update-20261118)
dieser Umstellung zeigt den Kanton Genf mit Aufnahmen aus dem Frühjahr 2026.

### Farben und funktionsbezogene Ausnahmen

Ein Minecraft-Block besitzt eine vorgegebene Textur. Standard-Minecraft kann einen
solchen Block nicht beliebig mit einem RGB-Wert einfärben. GeoCraft wählt deshalb
aus einer Palette vorhandener Blöcke den zur Luftbildfarbe passenden Eintrag.
Das Ergebnis ist eine Annäherung; Beleuchtung, Texturmuster und Perspektive im
Spiel beeinflussen den sichtbaren Eindruck zusätzlich.

Funktionale Vektorobjekte behalten passende Materialien, beispielsweise Wasser,
Bahnflächen und Straßen. Die Luftbildfarbgebung wird dort nicht unbesehen über die
Geometrie gelegt. Das verhindert insbesondere, dass dunkle Wasserflächen als
schwarze Landblöcke oder Schienen als beliebige bunte Flächen erscheinen.

## Gemeinsam verwendete TLM-Themen

Die Quellenkarten für Gewässer, Straßen, Eisenbahnen, Vegetation und Bauwerke
verweisen auf **denselben** Datensatz `tlm`. Ihr Archiv wird nicht für jede
Themenkarte erneut heruntergeladen.

Die maßgebliche aktuelle Schemaquelle ist der
[Objektkatalog swissTLM3D 2.4](https://www.swisstopo.admin.ch/dam/de/sd-web/A3kQ2dAgenqG/2026-02%20swissTLM3D%202.4%20OK-DE.pdf).
Wasserpolygone befinden sich in `TLM_BODENBEDECKUNG`; die stehenden Gewässer des
Gewässernetzes sind dagegen Linien. Der Verarbeiter muss Ebenenname, Geometrietyp
und Objektart gemeinsam berücksichtigen. Der Katalogeintrag „Weitere Bauwerke“
bedeutet nicht, dass jeder TLM-Objekttyp vollständig in Minecraft nachgebildet wird.

Die Regeln stehen in `src/geocraft/semantics.py` mit eigenen Code-Domänen pro
Ebene. Ein gleicher Zahlenwert in zwei Ebenen bedeutet nicht dieselbe Objektart.
Materialwahl, symbolische Objektformen und nominale Wegbreiten sind transparente
Darstellungsentscheidungen; sie sind keine zusätzlichen Vermessungen.

| Offizielle Objektklassen | Umsetzung |
| --- | --- |
| Wald, offener Wald, Gebüschwald, Gehölzflächen | Unterschiedliche Vegetationstypen mit echten LFI-Höhen; TLM allein behauptet keine Laub-/Nadelbaumart |
| Baumschule, Obstanlage, Reben, Schrebergarten, unbestockter Wald | Eigene Vegetations-/Bodenregeln; Kulturen nicht aus einer beliebigen grünen Bildfarbe geraten |
| Fels, Felsblöcke, Lockergestein, Gletscher, Schneefelder, Feuchtgebiet | Stein, Geröll, Eis, Schnee und feuchte Bodenmaterialien entsprechend der Klasse |
| Abbauareal, Deponie, Park, Friedhof, Gewerbe-/Infrastrukturareal | Klassenspezifische Bodenregeln mit niedrigerer Priorität als konkrete Wasser- und Verkehrsgeometrien |
| Gleisareal und Parkplätze | Schotter-/Verkehrsmaterial; Flughafenumriss ist nicht pauschal eine Startbahn |
| Straßen mit `BELAGSART` Hart/Natur | Befestigte Straßen beziehungsweise natürliche Wege; nominale Breite nach Objektklasse |
| Brücken, Stege, Perrons | Eigene Bauwerksregeln; vorhandene Z-Geometrie kann die Höhe liefern |
| Tunnel, virtuelle Verbindungsstücke, Fährachsen | Keine erfundenen oberirdischen Straßenflächen |
| Staumauer, Staudamm, Wehr, Wasserbecken | Baukörper bleiben Baukörper; nur Wasserbecken erhält Wasser |
| Trockenrinne, Druckleitung, Seeachse und Seeuferlinie | Trockene Rinnen bleiben trocken; Leitungen und Referenzachsen werden nicht zu offenen Flüssen |

Garten-/Sport-/Flughafenareale sind Nutzungsumrisse und können Gebäude, Wege,
Rasen und Bäume zugleich enthalten. Präzisere Bodenbedeckungs-, Verkehrs- und
Wassergeometrien haben Vorrang. Unbekannte numerische Objektklassen werden nicht
durch fremde Code-Domänen ersetzt.

## Weitere Karten und Recherchezugänge

Die folgenden Themen bieten Kontext im Dashboard. Sie beeinflussen den Weltexport
nur dann, wenn ausdrücklich eine passende vorhandene Importkategorie mit lokalen
Daten befüllt wird.

| Quelle | Zugriff in GeoCraft | Zweck |
| --- | --- | --- |
| swissBOUNDARIES3D | WMS-Vergleichskarte | Gemeinden und Gebietsorientierung |
| swissNAMES3D | WMS-Vergleichskarte | Orts-, Berg- und Landschaftsnamen |
| Schweizer Wanderwege | WMS-Vergleichskarte | Wege und Erkundung |
| BLN, BAFU | WMS-Vergleichskarte | Landschaften und Naturdenkmäler |
| Arealstatistik, BFS | WMS-Vergleichskarte | Statistischer Landnutzungsvergleich; keine blockgenaue Flächenquelle |
| swissGEOCOVER2D / GeoCover | WMS-Vergleichskarte | Geologische Unterrichtsthemen |
| swissEO Sentinel-2 | Produkt-/Metadatenlink | Saisonale Satellitenbilder in gröberer Auflösung |
| geocat.ch | Offizieller Recherchezugang | Zusätzliche Bundes-, Kantons- und Gemeindedaten |
| opendata.swiss | Offizieller Recherchezugang | Weitere offene Daten und deren Bedingungen |
| Lokale bzw. kantonale Dateien | Lokaler Import | Geeignete Dateien vorhandenen Importkategorien zuordnen |
| GLAMOS SGI2023, Release 2026 | Offizieller Recherchezugang | Gletscherumrisse und Schuttbedeckung, Bildstände 2021–2024 |
| Swiss Glacier Thickness, ETH Zürich | Offizieller Recherchezugang | Eisdicken und Gletscherbett; kein automatischer Modellumbau |
| sonnendach.ch, BFE | Offizieller Recherchezugang | Dachflächen und Solareignung; Gebäudekörper weiterhin aus swissBUILDINGS3D |
| Amtliche Vermessung, geodienste.ch | Kantonale Recherche-/Importquelle | Detaillierte Bodenbedeckung; kantonale Bedingungen beachten |
| Landwirtschaftliche Bewirtschaftungseinheiten | Kantonale Recherchequelle | Betriebsflächen allein belegen keine aktuelle Feldkultur |

Produktlinks, Layer-IDs, Anbieter und Hinweise stehen maschinenlesbar in
`src/geocraft/sources.py` und werden über `/api/sources` ausgegeben. Die dort
eingetragenen WMS-Layer wurden gegen die offiziellen
[GetCapabilities](https://wms.geo.admin.ch/?SERVICE=WMS&VERSION=1.3.0&REQUEST=GetCapabilities)
geprüft. Ein WMS liefert eine Kartenabbildung, keine semantisch auswertbaren
Vektorobjekte. Ein eingeblendetes Thema wird deshalb nicht automatisch importiert.

## Zugriff, Ausfälle und Quellenangaben

Downloads verwenden die
[STAC-v1-Schnittstelle](https://docs.geo.admin.ch/download-data/stac-api/overview.html)
unter `https://data.geo.admin.ch/api/stac/v1`. `sortby=-properties.datetime` ist
der vom Dienst angebotene Sortierschlüssel. Die lokale Auswahl bleibt unabhängig
von der Reihenfolge der Ergebnisse und berücksichtigt alle gefundenen Kachelversionen.

Die [Nutzungsregeln der Geodienste](https://docs.geo.admin.ch/get-started/overview.html)
sehen STAC-Dateidownloads für große Datenmengen vor. GeoCraft exportiert keine
Vektorlayer über ein Raster vieler `identify`-Anfragen. Anfragen enthalten einen
Anwendungsnamen im `User-Agent`. Temporäre Fehler und HTTP 429
werden mit begrenzten Wartezeiten erneut versucht; HTTP 403 führt zum Abbruch der
betreffenden Anfrage.

Fällt eine optionale Quelle bei der Planung aus, bleiben verfügbare andere Daten
im Plan erhalten; `dataset_status` und Warnungen machen den Ausfall sichtbar.
Ein fehlgeschlagener DEM-Katalogzugriff meldet ausdrücklich den fehlenden
Geländezugang. Ein leerer DEM-Treffer weist darauf hin, dass ein realer Export ein
lokales DEM oder ein anderes Gebiet benötigt.

Die [swisstopo-OGD-Bedingungen](https://www.swisstopo.admin.ch/en/terms-of-use-free-geodata-and-geoservices)
erlauben die Bearbeitung und Weitergabe mit Quellenangabe. Die Plan- und
Downloadmetadaten enthalten Anbieter, Quelle und Nutzungsbedingungen. Dass manche
STAC-Collections den allgemeinen Lizenzwert `proprietary` führen, ersetzt nicht
die verlinkten produktspezifischen OGD-Bedingungen.

SWISSIMAGE kann in den Zentren großer Seen ältere RapidEye-Daten enthalten.
Dafür wird zusätzlich die auf der Produktseite geforderte Angabe mitgeführt:

> Includes material © (2016-2018) Planet. All rights reserved

Für weitere Anbieter und selbst hinzugefügte Daten gelten deren jeweilige
Bedingungen. Insbesondere swissEO besitzt eine zusätzliche Copernicus-Quellenangabe;
die Arealstatistik verweist auf ihre eigenen Bedingungen. Der Quellenkatalog
behandelt diese Produkte deshalb nicht pauschal als identisch lizenziert.

Für das LFI-Vegetationshöhenmodell gilt **ODbL mit Database Contents License
(DbCL)** gemäß EnviDat; die DOI-Zitation wird mitgeführt. Der Waldmischungsgrad
verweist auf seine eigene EnviDat-Dokumentation. Die Lebensraumkarte v1.2 ist unter
**CC BY 4.0** mit eigener DOI-Zitation veröffentlicht. Diese Datensätze werden
nicht mit einer pauschalen swisstopo-Lizenz versehen.
