# Abgleich mit der öffentlichen Quellenliste von Manifold Blocks

Stand: **19. November 2026**. Ausgangspunkt ist die öffentlich zugängliche Seite
https://blocks.manifold3d.ch/#von-oben, insbesondere ihr Abschnitt „Datenquellen“.
Diese Übersicht beschreibt die dort genannten Daten und die nachprüfbare
Implementierung in GeoCraft. Sie behauptet keine Kenntnis interner Algorithmen,
Server, privater Dateien oder des vollständigen Manifold-Quellcodes. Weltpakete,
Texturen, Shader und andere Projektdateien wurden nicht übernommen.

## Was in GeoCraft tatsächlich verarbeitet wird

| Quelle | Umsetzung in GeoCraft 1.1 |
| --- | --- |
| swissALTI3D, SWISSIMAGE, swissBUILDINGS3D | Automatische Kachelauswahl; Gelände, georeferenzierte Bildfarben und Gebäudegeometrien |
| swissTLM3D | Lokale Datei wiederverwenden oder nationalen Download ausdrücklich wählen; 114 geprüfte Objektcodes in 16 Ebenen bestimmen Materialien und Funktionen |
| swissSURFACE3D Raster | Optionale Ergänzung; Differenz zum Gelände kann fehlende Vegetationshöhen ersetzen |
| swissBATHY3D | Optionale Seegrundhöhen füllen ausschließlich DEM-Lücken; keine automatische Wasserspiegel-Nivellierung |
| LFI-Vegetationshöhenmodell | Zusätzliche direkte Integration des nationalen Höhenmodells über Grund, bevorzugt vor DSM minus DEM |
| Waldmischungsgrad LFI | Echter Rasterausschnitt mit Laubbaum-Wahrscheinlichkeit; räumliche Mittelung für die Baumartenmischung |
| Lebensraumkarte WSL/BAFU | Echte TypoCH-Polygone bestimmen Boden-/Vegetationsklassen; aktuelle Version v1.2 |
| BAFU Flachmoore und Trockenwiesen, BAV Haltestellen | Zusätzliche begrenzte Gebietsabfragen beeinflussen Moor-/Grasboden und Orientierungselemente |

Die öffentliche Manifold-Seite nennt die **Lebensraumkarte v1.1 (2024)**,
DOI https://doi.org/10.16904/envidat.515. GeoCraft verwendet die öffentlich
verfügbare **v1.2 (2025)**, DOI https://doi.org/10.16904/envidat.723, mit
offizieller TypoCH-Nachschlagetabelle. Diese Versionswahl ist keine Aussage über
den internen oder aktuellen Datenbestand des anderen Projekts.

## Bewusst als Referenz oder lokaler Import ausgewiesen

GeoCover, GLAMOS-Inventare, ETH-Eisdicken, sonnendach-Dachinformationen sowie
kantonale Vermessungs- und Landwirtschaftsdaten haben eigene Datenmodelle und
Zeitstände. Im Quellenkatalog sind sie als Karten, Recherche- oder geeignete lokale
Importquellen erkennbar. GeoCraft enthält dafür keinen vollständigen automatischen
Untergrund-, historischen Gletscher-, Dachanalyse- oder kantonsübergreifenden
Feldkultur-Workflow. Ein kommunaler Baumkataster wird nicht pauschal als schweizweite
Einzelbaumquelle behandelt. Ein Geländeersatz außerhalb der Schweiz durch
Copernicus DEM ist ebenfalls nicht eingebaut.

## Grenzen des praktischen Datenwegs

- LFI-Raster werden als Ausschnitte per überprüften HTTP-Bereichsabrufen gelesen.
  Eine fehlende Range-Unterstützung löst keinen nationalen Voll-Download aus.
- Lebensraumkarte und Zusatzvektoren verwenden je Quelle eine begrenzte Abfrage
  für das gewählte Gebiet: höchstens **200 Objekte**, maximal **4096 m Kantenlänge**.
  Keine Aufteilung in viele Abfragefenster und keine nationale Extraktion.
- Die Lebensraumgeometrien werden als zugeschnittenes GeoJSON und Klassenraster
  gespeichert. Lücken bleiben **NoData**, Limits und Abdeckung werden dokumentiert.
- Waldmischung beschreibt modellierte Wahrscheinlichkeiten auf 10-m-Rastern;
  die Anwendung mittelt räumlich und behauptet keine gemessenen Einzelbaumarten.
- Minecraft-Materialien nähern Bildfarben an. Verifizierte Funktionsgeometrien
  haben Vorrang; Licht, Texturen und Darstellungsentscheidungen beeinflussen das Ergebnis.

## Offizielle Nachweise

Produktdetails, Quellen und Lizenzhinweise sind zusätzlich in
[SWISS_DATA_SOURCES.md](SWISS_DATA_SOURCES.md) dokumentiert.

- LFI-Vegetationshöhen: https://www.envidat.ch/metadata/vegetation-height-model-nfi
- Waldmischungsgrad: https://www.envidat.ch/metadata/forest-type-nfi
- Lebensraumkarte v1.2 und Klassenschlüssel: https://www.envidat.ch/metadata/the-habitat-map-of-switzerland-v1_2-2025
- GeoAdmin-Gebietsabfragen und Nutzungsgrenzen: https://docs.geo.admin.ch/access-data/identify-features.html
- GLAMOS SGI2023, Release 2026: https://doi.glamos.ch/data/inventory/inventory_sgi2023_r2026.html
- ETH Swiss Glacier Thickness: https://doi.org/10.3929/ethz-b-000434697
- Amtliche Vermessung: https://geodienste.ch/services/av?locale=de
- Landwirtschaftliche Bewirtschaftungseinheiten: https://www.geodienste.ch/services/lwb_bewirtschaftungseinheit?locale=de
