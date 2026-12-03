# Phase 1 (später): Bahn-Sparpreis-Planer – Algorithmus-Kern

## Context
Ziel: ein Tool, das für Start/Ziel/Tag empfiehlt, welche Super-Sparpreis-Verbindung man bucht, sodass
(a) der Preis niedrig ist und (b) die Wahrscheinlichkeit hoch ist, dass die Zugbindung fällt
(≥20 min erwartete Ankunftsverspätung am Ziel, verpasster Anschluss oder Ausfall) – und man dann
auf eine schnellere Verbindung ausweichen kann. Später zusätzlich breite Auswertung über viele Relationen.

Entscheidungen bisher: Nutzung = beides (erst Kern, dann breite Auswertung) · Ergebnis = Pareto-Front ·
Daten = Heuristik/externe Daten sofort, eigener Sammler parallel (Ort des Sammlers **später** klären) ·
Stack = Python-Kern + db-rest (Node/Docker) als lokaler Dienst + DuckDB/Parquet.

## Kernidee des Algorithmus
Kein reiner Dijkstra/A* mit addierten Gewichten, weil Preis (gilt pro Verbindung) und Wahrscheinlichkeit
(1−Π(1−p), korreliert) nicht additiv sind. Stattdessen drei Stufen:

1. **Kandidaten** – buchbare Verbindungen *b* inkl. Super-Sparpreis über db-rest (`/journeys`, Bestpreis
   über Tagesverlauf). Jede *b* = Folge von Fahrten (Zug, Ab/An, Umstiegspuffer).
2. **Bewertung per Monte-Carlo-Simulation** (N≈1000 Szenarien pro *b*):
   - Ziehe Verspätungen je Fahrt aus `DelayModel` (Ausfallwahrscheinlichkeit + Verteilung, Korrelation
     über Abschnitte desselben Zugs).
   - Prüfe Ereignis *F*: Anschluss verpasst (An-Verspätung > Puffer + Ab-Verspätung Folgezug), Ausfall,
     oder Zielverspätung ≥20 min – und **ab wann/wo** *F* absehbar ist (Reisender an Station s, Zeit t).
   - Bei *F*: schnellste erlaubte Alternative ab (s, t) per **RAPTOR** auf GTFS → effektive Ankunft
     `A_eff = min(A_gebucht_real, A_alternative)`.
   - Ergebnis je *b*: `P(F)`, `E[A_eff]`, Quantile (P50/P90) der Reisedauer.
3. **Pareto-Filter** über (Preis ↓, E[Reisedauer_eff] ↓, P(F) ↑, Risiko P90 ↓) → Anzeige der
   nicht dominierten Optionen.

Später: eigenes **McRAPTOR** zur Kandidatenerzeugung ohne Preis-API (z. B. gezielt Verbindungen mit
knappem Umstieg + unzuverlässigem Zubringer finden) und für die breite Auswertung.

## Module (im selben Projekt `TrainMaxxing/`)
- `docker-compose.yml` (db-rest auf Basis db-vendo-client)
- `src/trainmaxxing/gtfs.py` – GTFS-Import → DuckDB/Parquet, Datenstrukturen für RAPTOR
- `src/trainmaxxing/raptor.py` – RAPTOR (Earliest Arrival), numba-beschleunigt; später McRAPTOR/Rust-Kern austauschbar
- `src/trainmaxxing/dbclient.py` – db-rest-Client: Verbindungen + Preise, Caching, sparsame Abfragen
- `src/trainmaxxing/delay_model.py` – `DelayModel.sample(leg, n)`; v0 aus den Phase-0-Statistiken
- `src/trainmaxxing/rules.py` – Fahrgastrechte-Logik (wann fällt Bindung, welche Ersatzzüge erlaubt)
- `src/trainmaxxing/simulate.py`, `pareto.py`, `cli.py` (`trainmaxxing plan "Berlin Hbf" "München Hbf" 2026-12-12`)

## Schritte
1. Fahrgastrechte genau verifizieren (DB/EVO/EU-VO 2021/782): erlaubte Ersatzzüge, Zeitpunkt „absehbar“.
2. db-rest per Docker, Smoke-Test einer Preisabfrage.
3. GTFS-Import + RAPTOR inkl. Tests auf Spielnetz.
4. DelayModel aus Phase-0-Daten.
5. Monte-Carlo-Simulation inkl. Alternativen-Suche über RAPTOR.
6. Pareto-Front + CLI-Ausgabe; später FastAPI-Web-UI, McRAPTOR, eigener Sammler (Ort offen).

## Verifikation
- `uv run pytest`: RAPTOR auf handgebautem Netz, Simulation gegen analytisch lösbare Fälle, Pareto-Dominanz.
- End-to-end: CLI-Abfrage liefert plausible Pareto-Liste; Stichproben gegen bahn.de.
