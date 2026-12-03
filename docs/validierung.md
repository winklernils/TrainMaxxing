# Validierung gegen die offiziellen DB-Pünktlichkeitswerte

Stand: 2026-12-03, Daten Sep–Nov 2026 (piebro/deutsche-bahn-data).
Offizielle Werte: [DB, „Erläuterung Pünktlichkeitswerte für den Oktober 2026“](https://www.deutschebahn.com/de/konzern/konzernprofil/zahlen_fakten/puenktlichkeitswerte-6878476).
November 2026 ist dort noch nicht veröffentlicht.

## DB-Definition (betriebliche Pünktlichkeit)

- Anteil pünktlicher Halte an allen Unterwegs- und Endhalten
- pünktlich = Ankunft höchstens 5:59 min nach Plan (sekundengenau gemessen)
- nur DB-Züge; Nahverkehr inkl. S-Bahn
- Umgang mit Ausfällen wird auf der Seite nicht ausdrücklich genannt

## Nachrechnung (Ankünfte, Ausfälle herausgerechnet)

Unsere Gruppen: **DB-Fernverkehr** = ICE, IC, EC, ECE (ohne FLX, NJ, RJ, TGV, WB …);
**DB-Nahverkehr (Näherung)** = RE, RB, S (Zugart erlaubt keine saubere Trennung DB Regio / Wettbewerber).

| | Monat | offiziell | unsere < 6 min (≤ 5) | unsere ≤ 6 min | Mitte* |
|---|---|---|---|---|---|
| Fernverkehr | Sep | **52,4** | 48,3 | 51,8 | ≈ 50,1 |
| Fernverkehr | Okt | **56,2** | 53,6 | 57,2 | ≈ 55,4 |
| Fernverkehr | Nov | – | 52,8 | 56,4 | ≈ 54,6 |
| Nahverkehr | Sep | **88,2** | 86,1 | 88,6 | ≈ 87,4 |
| Nahverkehr | Okt | **87,1** | 85,6 | 88,3 | ≈ 87,0 |
| Nahverkehr | Nov | – | 85,6 | 88,1 | ≈ 86,9 |

\* Mittelwert beider Varianten, entspricht der Annahme, dass die API auf volle Minuten rundet.

Zum Vergleich der bisher im Atlas gezeigte Wert „Fernverkehr, < 6 min, Sep–Nov, alle Anbieter“: 51 %.

## Befund

1. **Die Größenordnung passt.** Der Abstand zu den offiziellen Werten beträgt 1–4 Prozentpunkte.
   Die Entwicklung von Monat zu Monat stimmt in der Richtung: Fernverkehr Sep → Okt bei uns
   +5,3 Punkte, offiziell +3,8; Nahverkehr bei uns −0,5, offiziell −1,1.
2. **Die Hauptursache ist sehr wahrscheinlich die Minutenrundung.** Die DB-Schnittstelle liefert
   Plan- und Ist-Zeiten nur minutengenau (0 % der Zeitstempel haben Sekunden). 3,5 % aller
   Fernverkehrsankünfte liegen bei „genau 6 min“, also in der Grauzone um 5:59. Die offiziellen
   Werte liegen in 3 von 4 Fällen zwischen unserer strengen (≤ 5) und unserer großzügigen
   (≤ 6) Variante, im vierten (Fernverkehr Sep) knapp darüber.
3. **Weitere, kleinere Ursachen (nicht quantifiziert):**
   - „Ist“ ist die letzte Prognose der API, keine Messung.
   - Halte im Ausland fehlen bei uns; die DB zählt sie mit.
   - Nahverkehr: RE/RB/S schließt einige Wettbewerber ein, DB Regio ist nicht sauber abgrenzbar.
   - Ausfälle: Die DB nennt ihren Umgang damit nicht. Zählt man Ausfälle als unpünktlich,
     liegen unsere Werte 2–3 Punkte niedriger und damit weiter weg, also schließt die DB sie
     vermutlich aus. Das deckt sich mit unserer Variante.
4. **Folge für den Atlas:** Die ≥ 6-min-Quote überschätzt die Verspätung systematisch um etwa
   1–2 Punkte. Für die Kernkennzahl „≥ 20 min / Zugbindung fällt“ ist die Minutenrundung
   relativ unbedeutend: Bei 20 min sind deutlich weniger Fälle betroffen, und die Fahrgastrechte
   arbeiten ebenfalls mit Minuten.
