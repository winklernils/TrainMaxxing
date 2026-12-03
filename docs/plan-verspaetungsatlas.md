# Bahn-Verspätungsatlas (Phase 0) – danach Sparpreis-Optimierer (Phase 1, unten erhalten)

## Context
Bevor wir die Buchungsoptimierung bauen, brauchen wir ein Gefühl dafür, wo und welche Züge notorisch spät
sind. Diese Übersicht dient später auch als Sanity-Check für den Optimierer. Gewünscht ist eine
**Verkehrskarte** des DB-Netzes (gern auch über Deutschland hinaus, soweit es Daten gibt):
Abschnitte grün (pünktlich) bis rot (verspätet). Daneben **Listen**: Top/Flop-Strecken, Züge und
regelmäßige Verbindungen. Der Plan für den Optimierer (Phase 1) bleibt unverändert unten erhalten.
Bei der Umsetzung wird er zusätzlich als `docs/plan-buchungsoptimierung.md` ins Projekt übernommen.

## Datenquellen
- **Verspätungen:** [piebro/deutsche-bahn-data](https://huggingface.co/datasets/piebro/deutsche-bahn-data)
  auf Hugging Face (CC BY 4.0, Quelle DB). Parquet-Dateien, sie werden laufend fortgeschrieben.
  - Inhalt: Halte-Ereignisse aus der DB Timetables API mit Plan- und Ist-Zeit, Verspätung, Ausfall, Zugtyp und Station.
  - Abdeckung: die rund 100 größten Bahnhöfe ab 07/2024, **alle Bahnhöfe ab 11/2025**.
  - Damit entfällt unser eigener Sammler vorerst.
- **Bahnhofskoordinaten:** DB-Stationsdaten (EVA-Nummern) bzw. GTFS `stops.txt` (gtfs.de).
- **Streckengeometrie:**
  - v0: gerade Linien zwischen aufeinanderfolgenden Halten.
  - v1: Verläufe entlang der echten Gleise, entweder über **pfaedle** (bildet GTFS-Fahrten auf
    OpenStreetMap-Gleise ab) oder über die BKG/DB-StreckeDB.
- **Ausland (Phase 0b, nach Deutschland):**
  - Schweiz: SBB-Open-Data „Ist-Daten“, tagesgenau, enthält auch DB-Züge in der Schweiz.
  - Niederlande: rijdendetreinen.nl, Open-Data-Archiv der Störungen und Verspätungen.
  - Österreich: keine offenen Ist-Daten bekannt. Wird ehrlich als „keine Daten“ markiert.

## Kennzahlen (Kern: Schwelle 20 min, weil die Zugbindung daran hängt; zusätzlich DB-Standard 6 min)
- **Abschnitt** (zwischen zwei aufeinanderfolgenden Halten eines Zuges, beide Richtungen getrennt):
  - (a) „Züge hier sind spät“: Anteil der Ankünfte mit ≥ 6 bzw. ≥ 20 min, Ausfallquote.
  - (b) „Verspätung entsteht hier“: mittlerer Verspätungszuwachs Δ = An-Verspätung B − Ab-Verspätung A.
  - In der Karte umschaltbar.
- **Bahnhof:** Anteil der Ankünfte ≥ 6 / ≥ 20 min und Ausfälle.
- **Zug** (z. B. ICE 597, pro Zugnummer):
  - P(≥ 20 min am Endbahnhof oder Ausfall)
  - mittlere Endverspätung
  - Anzahl beobachteter Tage
- **Relation A→B** (regelmäßige Direktverbindungen): P(Ankunft in B ≥ 20 min oder Ausfall), über alle Züge
  der Relation. Das ist der direkte Vorläufer der späteren Optimierer-Metrik.
- **Statistische Absicherung:**
  - Mindestens 30 Beobachtungen pro Eintrag.
  - Rankings nach einer Wilson-Untergrenze bzw. Bayes-Schrumpfung, damit seltene Züge mit
    zufälligen Ausreißern nicht ganz oben landen.
- **Filter:**
  - Fernverkehr / Regio / S-Bahn
  - Zeitraum (Monate)
  - Wochentag
  - Tageszeit

## Architektur (passt zum beschlossenen Stack: Python + DuckDB/Parquet)
- **Datenaufbereitung in Python** (offline, z. B. `make data`): Hugging-Face-Parquet herunterladen, mit DuckDB
  aggregieren und kleine Ausgabedateien erzeugen:
  - `segments.geojson` mit Kennzahlen pro Abschnitt und Filterkombination
  - `stations.json`
  - `trains.json`
  - `relations.json`
- **Web:** eine statische Seite (wie die Wahlkarte, hostbar auf GitHub Pages).
  - Karte mit MapLibre GL JS: Abschnitte farbig von grün nach rot, Linienbreite nach Zugzahl.
  - Seitenleiste mit Tabs für Strecken, Züge, Relationen und Bahnhöfe, jeweils als Top- und Flop-Liste.
    Ein Klick auf einen Eintrag hebt ihn in der Karte hervor.
  - Klick auf einen Abschnitt oder Bahnhof: Detailansicht mit Verspätungsverteilung (Histogramm) und
    Verlauf nach Tageszeit bzw. Monat.

## Projektstruktur (`TrainMaxxing/`)
- `pyproject.toml` (uv) und `Makefile`
- `docs/plan-buchungsoptimierung.md` – der unten erhaltene Phase-1-Plan
- `src/trainmaxxing/data/download.py` – Hugging-Face-Download, zunächst die letzten ~3 Monate, später alles
- `src/trainmaxxing/data/runs.py` – rekonstruiert Zugläufe: Halte-Ereignisse je Zug und Tag nach Planzeit
  ordnen, daraus Paare aufeinanderfolgender Halte bilden
- `src/trainmaxxing/stats/` – Abschnitts-, Zug-, Relations- und Bahnhofsstatistiken (DuckDB-SQL),
  Ranking mit Shrinkage
- `src/trainmaxxing/geo/` – Stationskoordinaten, Abschnittsgeometrien (v0 gerade Linien, v1 pfaedle/OSM)
- `src/trainmaxxing/export.py` – erzeugt die JSON/GeoJSON-Dateien für `web/data/`
- `web/` – `index.html`, Karte, Listen (ohne Build-Schritt oder mit Vite, je nach Umfang)
- `tests/` – Zuglauf-Rekonstruktion und Kennzahlen an kleinen, handgebauten Beispieldaten

## Schritte
1. Projekt aufsetzen, Daten für einen Monat laden, Schema prüfen.
   - Welche Spalten gibt es (Zug-ID, Fahrt-ID, Halt-Reihenfolge)?
   - Lassen sich Zugläufe sauber rekonstruieren?
   - Kurzer Explorations-Report.
2. Zuglauf-Rekonstruktion und Kennzahlen in DuckDB, mit Tests.
3. Stationskoordinaten anbinden, Abschnitte als gerade Linien (v0) exportieren.
4. Webseite: Karte und Listen, Filter Produktklasse und Zeitraum.
5. Iterieren: echte Gleisgeometrie (v1), weitere Filter, Detailansichten, Ausland (SBB, NL).
6. Später: Phase 1, der Buchungsoptimierer (unten), nutzt dieselben Statistiken als `DelayModel`.

## Verifikation
- `uv run pytest` mit handgebauten Mini-Zugläufen (bekannte Δ, Anteile ≥ 20, Ausfall) → Kennzahlen exakt.
- Plausibilität gegen bekannte Werte:
  - DB-Monatspünktlichkeit Fernverkehr (≥ 6 min) sollte grob zum offiziellen Wert passen.
  - Stichproben einzelner Züge mit zugfinder bzw. bahn.expert vergleichen.
- Webseite lokal über die Browser-Vorschau öffnen: Karte rendert, Filter und Listen funktionieren,
  Konsole ohne Fehler, Screenshot als Nachweis.

