# TrainMaxxing

## Ziel

Möglichst günstig Bahn fahren: Super-Sparpreise so buchen, dass die **Zugbindung wahrscheinlich
fällt**. Das passiert, wenn die Ankunft am Ziel voraussichtlich ≥ 20 min verspätet ist, ein
Anschluss verpasst wird oder ein Zug ausfällt. Dann darf man auf eine schnellere Verbindung
ausweichen.

- **Phase 0 (fertig, live):** Verspätungsatlas. Karte des DB-Netzes (grün bis rot) plus Ranglisten
  für Strecken, Züge, Relationen und Bahnhöfe. Er dient auch als Sanity-Check für Phase 1.
  Live: https://winklernils.github.io/TrainMaxxing/
- **Phase 1 (geplant):** Buchungsoptimierer. Plan in `docs/plan-buchungsoptimierung.md`.
  **Diesen Plan nicht löschen**, der User will ihn ausdrücklich behalten.

## Arbeitsweise mit dem User

- Kommunikation auf Deutsch.
- Iterativ arbeiten: einen konkreten Vorschlag machen, dann gemeinsam verfeinern.
- Ergebnisse gegen offizielle Zahlen plausibilisieren und offen sagen, wo Abweichungen bleiben.

## Befehle

```bash
uv run pytest                          # Tests der Pipeline
uv run trainmaxxing-build              # Daten: letzte 3 Monate laden, rechnen, exportieren (~35 s)
uv run trainmaxxing-build --months 2026-10 2026-11
cd web && npm run dev                  # Webseite lokal (Basis /)
cd web && npm run build                # statisch nach web/dist (Basis /TrainMaxxing/)
```

Vorschau in Claude: `.claude/launch.json` hat `dev` (Port 5174) und `build-preview` (Port 4174,
Seite unter `/TrainMaxxing/`; vorher `npm run build`).

## Aufbau

- `src/trainmaxxing/runs.py`: Halte → Zugläufe (`stops`, `runs`) → Abschnitte (`legs`)
- `src/trainmaxxing/stats.py`: Kennzahlen je Kategorie × Wochentag × Tageszeit (DuckDB-SQL)
- `src/trainmaxxing/build.py`: Download, Koordinaten, Export nach `web/public/data/`
  - `base.json`: Namen und Koordinaten
  - `stats/<wd>_<band>.json`: Zählwerte je Filterkombination (30 Dateien), Verweis per Index
- `web/src/main.ts`: Vite + TypeScript + MapLibre. Rechnet die Raten aus den Zählwerten und lädt
  die Filterdateien bei Bedarf nach.
- `data/` (gitignored): Hugging-Face-Parquet, `work.duckdb` (~1 GB, alle Zwischentabellen)
- `docs/`: Pläne (Phase 0/1), `validierung.md` (Abgleich mit den DB-Werten)

## Daten: piebro/deutsche-bahn-data (Hugging Face, CC BY 4.0)

Quelle sind die `monthly_processed_data/data-YYYY-MM.parquet`, Halte-Ereignisse aus der DB
Timetables API. Seit 11/2025 sind alle Bahnhöfe in Deutschland enthalten, keine im Ausland.

Eigenheiten, die man kennen muss:

- `train_line_ride_id` ist die Zuglinie **über alle Tage**. Ein Lauf beginnt neu, sobald
  `train_line_station_num` (nach Planzeit sortiert) nicht mehr steigt.
- `delay_in_min` ist meist die **Abfahrts**verspätung. Deshalb rechnen wir An- und
  Abfahrtsverspätung selbst aus Plan- und Ist-Zeit.
- „Ist“-Zeiten sind die letzte Prognose der API und **nur minutengenau** (keine Sekunden).
- Abschnitte nur zwischen direkt aufeinanderfolgenden Halten (Haltnummer +1, gilt für 99,4 %),
  sonst entstehen Scheinstrecken.
- `eva` hat eine führende Null; normalisiert mit `ltrim(eva, '0')`.
- Koordinaten kommen aus `db-stations` (unpkg). Damit sind 99,5 % der Bahnhöfe abgedeckt.

## Kennzahlen

- `n_bind`: ≥ 20 min **oder** Ausfall (= `n_cx + n_late20`). Das ist die Leitkennzahl „Zugbindung fällt“.
- `p_late6` / `p_late20`: nur gefahrene Züge (Nenner `n_valid`).
- `p_bind` / `p_cx`: alle planmäßigen Ereignisse (Nenner `n`).
- Ranglisten sortieren nach 95-%-Wilson-Grenzen (Flop: Untergrenze, Top: Obergrenze).
- In den Listen sind Einträge mit > 50 % Ausfällen ausgeblendet, das sind meist Umleitungen und
  Baustellen. Ausnahme: die Kennzahl „Ausfälle“.
- Bezugszeit der Filter:
  - Abschnitte und Relationen: Abfahrt in A
  - Bahnhöfe: Ankunft
  - Züge: Start des Laufs
- Relationen gibt es bisher nur für den Fernverkehr. Bei Regio und S-Bahn werden nur die
  Ränder der Zug-Rangliste exportiert.
- Performance: Kein `count(distinct)` innerhalb der 8 Grouping Sets. Das war einmal 350 s statt 2 s.

## Validierung (docs/validierung.md)

- Unsere < 6-min-Quote liegt 1–4 Prozentpunkte unter den offiziellen DB-Werten.
  - Fernverkehr Sep/Okt 2026: offiziell 52,4 / 56,2 %
  - Nahverkehr Sep/Okt 2026: offiziell 88,2 / 87,1 %
- Ursache ist sehr wahrscheinlich die Minutenrundung: Die DB misst bis 5:59.
- Entwicklung und Größenordnung stimmen.
- Den Abgleich wiederholen, sobald die DB weitere Monate veröffentlicht.

## Deployment

- `.github/workflows/deploy.yml`: Daten bauen, Tests, Seite bauen, GitHub Pages.
- Läuft bei Push auf `main`, am 5. jedes Monats und manuell. Ein Lauf dauert etwa 2,5 min.
- Generierte Daten (`web/public/data/`) sind **nicht** im Repository.
- Das Repository ist öffentlich: keine persönlichen Daten oder Pfade committen.

## Offene Punkte / nächste Schritte

- Echte Gleisverläufe statt gerader Linien zwischen den Halten (pfaedle/OSM oder BKG-StreckeDB).
- Zwischenspeichern der Zugläufe in `work.duckdb`, damit Neuberechnungen ~8 s statt ~35 s dauern.
- Ausland ergänzen: SBB-Ist-Daten, rijdendetreinen.nl (NL). Für AT sind keine offenen Daten bekannt.
- Relationen auch für Regio.
- Geparkt: eigener Datensammler (Ort noch offen, „für später merken“).
- Danach Phase 1, siehe Plan.
