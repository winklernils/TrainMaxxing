# TrainMaxxing

Verspätungsatlas der Deutschen Bahn (Phase 0) als Grundlage für einen Sparpreis-Planer (Phase 1,
siehe `docs/plan-buchungsoptimierung.md`).

**Live:** https://winklernils.github.io/TrainMaxxing/

Die Seite wird per GitHub Action (`.github/workflows/deploy.yml`) bei jedem Push, am 5. jedes Monats
und auf Knopfdruck neu gebaut: Sie lädt die letzten 3 Monate, berechnet die Kennzahlen und
veröffentlicht das Ergebnis. Die generierten Daten liegen nicht im Repository.

## Daten bauen

```bash
uv run trainmaxxing-build                      # letzte 3 Monate von piebro/deutsche-bahn-data
uv run trainmaxxing-build --months 2026-10 2026-11
uv run pytest
```

Ergebnis: `web/public/data/base.json` (Namen, Koordinaten) und `web/public/data/stats/<wochentag>_<tageszeit>.json`
(Zählwerte je Filterkombination, 30 Dateien; die Seite lädt sie bei Bedarf nach).

## Webseite

```bash
cd web && npm install && npm run dev      # http://localhost:5173
npm run build                             # statisch nach web/dist (Basis /TrainMaxxing/ für GitHub Pages)
```

## Kennzahlen

- **Zugbindung fällt**: Ankunft ≥ 20 min verspätet oder ausgefallen (Bezug: alle planmäßigen Ereignisse)
- **≥ 20 min / ≥ 6 min**: nur gefahrene Züge
- **Ausfälle**: Anteil ausgefallener Halte/Fahrten
- **Verspätungsaufbau**: Ankunftsverspätung in B minus Abfahrtsverspätung in A

Filter: Wochentag (Mo–Do, Fr, Sa, So) und Tageszeit (0–5, 5–9, 9–15, 15–19, 19–24 Uhr) nach Planzeit –
Abschnitte/Relationen: Abfahrt in A, Bahnhöfe: Ankunft, Züge: Start des Laufs. Feiertage sind nicht gesondert behandelt.

Rankings sortieren nach 95-%-Wilson-Grenzen. Einträge mit > 50 % Ausfällen (Umleitungen) sind in
den Listen ausgeblendet, außer bei der Kennzahl „Ausfälle“.

## Validierung

Abgleich mit den offiziellen DB-Pünktlichkeitswerten: `docs/validierung.md`.

## Quellen

- Verspätungen: [piebro/deutsche-bahn-data](https://huggingface.co/datasets/piebro/deutsche-bahn-data), Deutsche Bahn, CC BY 4.0
- Bahnhofskoordinaten: [db-stations](https://github.com/derhuerst/db-stations)
- Kartengrundlage: OpenFreeMap / OpenStreetMap
