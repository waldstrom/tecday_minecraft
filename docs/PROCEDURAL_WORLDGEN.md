# Schweizer Landschaften in GeoCraft 1.3

Stand: 19. November 2026. Ziel ist eine reizvolle, wiedererkennbare und
reproduzierbare Schweizer Minecraft-Welt. Ihre Geografie soll aus realen
Daten stammen; Fiktion muss als solche erkennbar bleiben.

## Wie das Relief die Welt begrenzt

Das Höhenmodell wird zuerst bei der gewählten horizontalen Auflösung ausgewertet. Die tiefste Geländeoberfläche kann bei Standardtiefe bis Y=−56 sinken. Der verbleibende Raum über dem Gelände richtet sich nach den eingebundenen Bauwerken und Vegetationsdaten. Der Export dokumentiert den wirksamen Höhenfaktor. Ein außergewöhnlich hohes Einzelobjekt kann eine erneute Anpassung auslösen.

Das Fundament folgt jeder Geländesäule. Eine Ebene benötigt höchstens acht Blöcke Tiefe. Das lokale Minimum in der Umgebung bestimmt, wie viel Gestein am Hang hinzukommt. Klippen erhalten durchgehende Felswände, an Ufern bleibt der Seeboden geschlossen. Unter einem Keller reicht das Fundament mindestens eine Lage unter dessen tiefsten modellierten Block. Höhlen, Erze und der Grotteneingang werden innerhalb dieser Hülle erzeugt. Der Writer berechnet nur die lokal benötigten vertikalen Abschnitte und gibt jeden fertigen Chunk direkt an die gewählten Editionen weiter.

Für swissBUILDINGS3D 3.0 liefert `Building_solid` den geschlossenen Baukörper. GeoCraft berechnet den Innenausbau einmal für dessen zusammenhängende Grundfläche. Die separat vermessene Oberfläche `Roof` ergänzt den Dachüberstand. Bei Dateien ohne diese Oberfläche kann `Roof_solid` den Überstand liefern. Die Gebäudekarte zählt ausschließlich die Baukörper, wenn beide Darstellungen verfügbar sind. [Datenmodell von swisstopo](https://www.swisstopo.admin.ch/de/landschaftmodell-swissbuildings3d-3-0-beta)

## Stand der Technik und Designentscheidungen

| Ansatz | Quelle / Stärke | Umsetzung in GeoCraft |
| --- | --- | --- |
| Seed, Rauschfunktionen, getrennte Terrain- und Feature-Pässe | [Cybrancee: How Minecraft Terrain Generation Works](https://cybrancee.com/blog/how-minecraft-terrain-generation-works/) | Seed und räumlich kontinuierliche Felder, Oberflächen aus GIS, zusätzliche Objekte aus eigenen deterministischen Generatoren |
| 3D-Höhlentypen, Aquifere, geologische Verteilung | [Minecraft: Caves & Cliffs Part II](https://www.minecraft.net/en-us/article/minecraft-snapshot-21w37a) | 3D-Höhlenfeld, geologische Schichten, Erz-Cluster und ein Grotteneingang an geeigneten Hängen; keine vollständigen Aquifere |
| Über 85 abwechslungsreiche Biome und Landschaftsstrukturen | [Terralith, Projektseite](https://www.stardustlabs.net/terralith) | Inspiration für dichte, unterschiedliche Landschaften; keine Terralith-Biome oder Datapacks in dieser Ausgabe |
| Größere Ozeane, Flüsse, Gipfel und Klüfte | [Tectonic, Projektseite](https://modrinth.com/datapack/tectonic) | Tiefengestaffelte Gewässer und CHM-Wälder, jedoch Vorrang für gemessene Schweizer Topografie statt freier Reliefverformung |
| Gezieltes Bemalen und Schichten von Gelände und Vegetation | [WorldPainter](https://www.worldpainter.net/) | GIS-Raster und semantische Vektorobjekte steuern Geologie, Bäume und begehbare Brücken automatisiert |
| Physikalische Materialien und Raytracing in Bedrock | [Microsoft: Physically Based Rendering](https://learn.microsoft.com/en-us/minecraft/creator/documents/physicallybasedrendering) | Experimentelles eigenes PBR-Paket mit Farbkarten, Normalen, MER und Weltbindung; Hardware und reale Spielkompatibilität zusätzlich prüfen |

Der entscheidende Unterschied zu frei erfundenen Minecraft-Biomen ist die
**hybride Generierung**: Höhenmodell, Gewässer, Siedlungsgrenzen,
Gebäudeoberflächen und Waldhöhen bleiben geodatengetrieben. Die Engine
fügt nur dort glaubwürdige Einzelheiten hinzu, wo der Datensatz keine
Spielobjekte oder keine Untergrundinformationen enthält.

## Generatoren im Adventure Lab

### Unterwasser

- Die Gewässergeometrie wird aus TLM-/Landbedeckungsdaten ermittelt.
- Sofern echte Seebodenkoten aus swissBATHY3D vorhanden sind, leiten sie
  die Wassertiefe im Zielmaßstab ab.
- Sonst erzeugt eine Distanztransformation von der Uferlinie eine
  allmählich zunehmende Ersatz-Bathymetrie. Maximal 32 Blöcke.
- Der Boden variiert aus Sand, Kies, Lehm und Moos; vereinzelt stehen
  Seegras, Kelp und Meereslaternen. Das sind **prozedurale Habitate**,
  keine kartierten Artenvorkommen.

### Unterwelt und Survival

- Unter Erde und Oberboden liegen räumlich wechselnde Gesteinsschichten
  aus Stein, Tiefenschiefer, Tuff, Calcit und Kies.
- In der Abenteuerstufe schneiden kontinuierliche 3D-Sinusfelder
  Kavernen in die Schichten. Eine separat erzeugte absteigende Rampe
  kann eine künstliche beleuchtete Grotte an die Oberfläche anbinden.
- Kohle, Eisen, Kupfer, Gold, Redstone, Lapislazuli und selten Diamanten
  erscheinen als hash-seed-basierte abbaubare Erzgruppen im Gestein.
- Der Survival-Spielmodus setzt Schwierigkeit Leicht, Tag-Nacht-Wechsel,
  Wetter, Mobs und normale Zufallsticks. Kreativ ist aus Rücksicht auf
  Schulklassen der Default.
- Es werden keine Dungeon-Truhen, Spawner, Quests, automatische
  Farmen oder garantierte Survival-Ressourcen-Verteilungen behauptet.
  Die Welt endet an der Ausschnittkante im leeren Flachgenerator.

### Wald und Vegetation

- LFI-/CHM-Höhen steuern die Höhe des einzelnen Baums; der
  Waldmischungsgrad die geglättete Laub-/Nadel-Verteilung.
- Ein ortsfester Seed streut Stämme innerhalb größenadaptiver Zellen,
  variiert Kronenumriss, Äste, Baumart und Dichte. Dadurch entfällt das
  gleichmäßige Raster mit identischen Baumkronen.
- Farne, kurze Gräser, Azaleen und Pilze füllen den Unterwuchs.
- Die Engine hält Gebäude, Wasser, Gleise und andere geschützte
  Flächen frei. Ein CHM-Wert ist eine Höhe, nicht der Nachweis einer
  individuellen Baumart oder exakten Stammposition.

### Gebäude und Fassaden

Die Regelgrammatik kombiniert Grundrissfläche, geschätzte Höhe und
semantischen Gebäudenamen. Kleine und niedrige Bauten werden als
Chalets/Hütten interpretiert, mittlere als Wohnhäuser, größere
flache Bauten als Werkhallen, hohe als Hochhäuser und passend
klassifizierte als Sakralbauten.

Aus diesen Typen folgen Material, Fensterraster, Geschosshöhe und
Gesimse. Türen durchbrechen die Außenwand; Geschossböden, Durchgänge,
Möbel, Lampen, Treppen und bei geeigneter Größe/Untergrundtiefe
begehbare Keller werden generiert. Für echte 3D-Wandflächen werden
Fenster gegen die ursprünglichen Fassadenpolygone geprüft, um keine
Gläser durch Giebel und Dachschrägen zu setzen. Überdimensionierte
Innenräume sind aus Speichergründen begrenzt.

Klassifikationen und Fensterstellungen sind **Vermutungen**, keine
erhobene Hausfunktion oder ein amtlicher Grundriss des Innern.

### Brücken

Mit den TLM-Brückenregeln entsteht über Wasser und Terrain eine
begehbare, möglichst an die Anfahrten angeschlossene Fahrbahn oder
ein Gleisdeck; Geländer und Stützen gehören dazu. Verfügbare
3D-Höhen werden vorgezogen, andernfalls wird die Brückenhöhe aus
dem umgebenden Gelände und ausreichender Durchfahrt geschätzt.
Ein fehlender 3D-Verlauf kann nicht millimetergenau rekonstruiert werden.

## Editionen, RTX und Leistung

Beide Exporte verwenden denselben Chunk-Layer. Java schreibt Anvil-
Regionen für Java 1.20.4, Bedrock echte persistente Bedrock-LevelDB-
Chunks für Zielversion 1.20.50. Ein realer Import in Minecraft oder
Minecraft Education wurde nicht durchgeführt; dieser Schritt gehört
zum Kompatibilitätstest auf dem Zielgerät.

RTX ist eine **zusätzliche, experimentelle Bedrock-Ausgabe**. Die
separat erzeugte .mcworld enthält das eigene GeoCraft-PBR-Resource-Pack,
Manifest- und Weltzuordnung. Eine .mcpack ist für den manuellen Import
beigelegt. Das Paket enthält derzeit 13 selbst erzeugte Vanilla-
Materialgruppen in 16-Pixel-Texturen; es ist weder eine vollständige
High-Resolution-Bibliothek noch ein Ersatz für RTX-fähige Hardware.
Ray Tracing ist im Spiel manuell einzuschalten und wird nicht im
Weltfile hardwareseitig aktiviert. Java/Education behalten die
normalen Exporte. Die normale Bedrock-.mcworld wird **vor** der
PBR-Erweiterung verpackt und dadurch nicht verändert.

Eine zentrierte 4096 × 4096-Karte enthält **16 777 216 Säulen** und **65 536 Chunks je Edition**. Ein vollständiger Probelauf mit realen Daten ist in [VALIDATION.md](VALIDATION.md) dokumentiert. Große Karten
brauchen reichlich RAM, CPU-Zeit und temporären Plattenplatz.
Wichtig: Je feiner die Auflösung, desto mehr Rasterdaten und
dreidimensionale Details sind zu verarbeiten. Der Writer hält
Untergrundvolumen nur chunkweise im Speicher; 2D-Höhen,
Waldmasken und die sparse Gebäudestruktur bleiben resident.
Waldplatzierung und Innenräume haben Schutzgrenzen.

## Prüfung und offene Arbeiten

- Tests vergleichen Java- und Bedrock-Chunkgeneratoren, sicher
  serialisierbare Blockzustände anhand der Mojang-Metadaten,
  Seed-Reproduzierbarkeit und die Bedrock/RTX-ZIP-Inhalte.
- Bestehende Offline-Demo, Geodatenszenarien, API und die
  JavaScript-Geometrieprüfung laufen weiter.
- Offene Arbeiten: echtes Spiel-/RTX-Rendering testen,
  größere Welten auf Hardware benchmarken, zusätzliche
  Biome, Tiere, Unterwasser- und Höhlenstrukturen sowie
  Inventare, Quests und fortgeschrittene Gebäudetreppen.
- Die echte Bathymetrieabdeckung, prozeduralen Annahmen und
  Quelllizenzen werden weiterhin in den Exportmetadaten dokumentiert.

## Detailtiefe pro Domäne

Ein bestehendes Projekt beginnt mit Faktor 1 und der bisherigen Gebäude- und Brückenausstattung. Im Abschnitt **Spielwelt gestalten** lassen sich die fünf Domänen unabhängig anpassen. Der Welt-Charakter legt fest, welche Generatoren mitlaufen.

| Domäne | Einstellungen | Wirkung |
| --- | --- | --- |
| Wildnis | Baumdichte 0,25–6 und Unterwuchs 0–6 | Dichte Baumgruppen, Farnlichtungen, Pilzringe und Azaleen auf geeignetem Boden. Ab „Lebendig“. |
| Unterwasserwelt | Bewuchs und Ruinen 0–6 | Bei 0 bleibt der Seeboden frei. Höhere Werte verdichten Kelp und Seegras. Über 1 kommen in ausreichend tiefem Wasser beleuchtete Kolonnaden hinzu. Ab „Lebendig“. |
| Unterwelt | Höhlendichte 0–6 und Tiefenfüllung | „Abenteuer“ schneidet bei höherer Dichte größere Kavernen aus. Mit Tiefenfüllung entstehen über dem Fundament bei Y=−64 begehbare, beleuchtete Galerien im Abstand von 16 Höhenblöcken mit Wendeltreppen. Die Dichte bestimmt auch den horizontalen Gangabstand. |
| Gebäude | Einrichtung 0–4, Geschosshöhe automatisch oder 3–8 Blöcke, Geschosslimit einschließlich Erdgeschoss | Der Innenausbau im Abenteuer-Modus reicht von der leeren Hülle bis zu Lesebuchten, Wintergärten, Mineralienvitrinen und Werkbänken. Geschosslimit 0 nutzt die verfügbare Höhe. Bei individuellen Einstellungen können höhere Gebäudeflügel über einem niedrigen Anbau weitere Etagen erhalten. |
| Brücken | Ausstattung 0–4 | Vom einfachen Deck bis zur durchgehenden Brüstung mit Ziegelbändern und dichter Beleuchtung. Die Ausstattung folgt vorhandenen Querungen. |

**Ein Labyrinth erzeugen.** „Abenteuer“ wählen, **Untergrund bis zur Weltgrenze Y=−64 füllen** aktivieren und die Höhlendichte beispielsweise auf 4 setzen. Mit **Häuser mit den Minengalerien verbinden** erhalten geeignete trockene Gebäude einen eigenen Abstieg. Unter einem vorhandenen Keller beginnt die Treppe im Kellerboden. Für dichte Innenräume eignen sich Ausbaustufe 4 und eine Geschosshöhe von 3 oder 4 Blöcken. Die Dachhöhe, Platz für den Treppenlauf und der verfügbare Untergrund begrenzen den Ausbau. Der öffentliche Einstieg benötigt eine trockene, freie Stelle. Im Exportprotokoll unter `procedural.cave_entrance`, `features.storeys` und `features.building_cave_links` steht das tatsächliche Ergebnis. Beide Tiefenoptionen sind anfangs ausgeschaltet.

**Sportplätze und einfarbige Areale.** Im Luftbildmodus verwenden Sportplätze standardmäßig die örtlichen RGB-Farben aus swissIMAGE. Das zweite, anfangs ausgeschaltete Häkchen ersetzt große zusammenhängende Flächen desselben Oberflächenmaterials. Gezählt werden über eine gemeinsame Kante verbundene Rasterzellen. Der Schwellwert in Quadratmetern gilt bei jeder Blockauflösung. Ein Gleisareal kann so seine Bildtextur bekommen, während die kartierte Gleislinie erkennbar bleibt. Wo das Bild keine gültigen Pixel liefert, gilt das vorhandene Material. Die Anzahl der tatsächlich per Luftbild belegten Spalten steht unter `coloring`.
