"""Verspätungskennzahlen für Abschnitte, Bahnhöfe, Züge und Relationen.

Zählgrößen (überall gleich benannt):

- ``n``        alle planmäßigen Ereignisse (Ankünfte, Abschnittsfahrten, Läufe …)
- ``n_cx``     davon ausgefallen
- ``n_valid``  davon gefahren und mit Ist-Zeit
- ``n_late6``  gefahren und ≥ 6 min verspätet (DB-Standard)
- ``n_late20`` gefahren und ≥ 20 min verspätet
- ``n_bind``   ≥ 20 min verspätet *oder* ausgefallen (= n_cx + n_late20) – dann fällt beim
               Super-Sparpreis die Zugbindung

Raten: ``p_bind`` und ``p_cx`` beziehen sich auf ``n``, ``p_late6``/``p_late20`` auf ``n_valid``
(reine Verspätung, Ausfälle herausgerechnet). Zu ``p_bind`` und ``p_late20`` gibt es 95-%-Wilson-
Grenzen: Flop-Listen sortieren nach der Unter-, Top-Listen nach der Obergrenze.

Jede Tabelle ist zusätzlich aufgeteilt nach

- ``cat``  Zugkategorie FV/RV/S bzw. 'ALL'
- ``wd``   Wochentag: 'mo-do', 'fr', 'sa', 'so' bzw. 'all'
- ``band`` Tageszeit (Planzeit): '00-05', '05-09', '09-15', '15-19', '19-24' bzw. 'all'

Bezugszeit: Abschnitte und Relationen = planmäßige Abfahrt in A, Bahnhöfe = planmäßige Ankunft,
Züge = planmäßiger Start des Laufs.
"""

from __future__ import annotations

from itertools import combinations

import duckdb

BIND_MIN = 20
LATE_MIN = 6

WEEKDAYS = ("mo-do", "fr", "sa", "so")
BANDS = ("00-05", "05-09", "09-15", "15-19", "19-24")
COUNT_COLS = ("n", "n_cx", "n_valid", "n_late6", "n_late20", "n_bind")


def create_macros(con: duckdb.DuckDBPyConnection) -> None:
    for name, sign in (("wilson_lo", "-"), ("wilson_hi", "+")):
        con.execute(f"""
            create or replace macro {name}(k, n) as
                case when n = 0 then null else
                ((k / n) + 1.9208 / n {sign} 1.96 * sqrt((k / n) * (1 - k / n) / n + 0.9604 / (n * n)))
                / (1 + 3.8416 / n) end
        """)
    con.execute("""
        create or replace macro wd_of(t) as
            case isodow(t) when 5 then 'fr' when 6 then 'sa' when 7 then 'so' else 'mo-do' end
    """)
    con.execute("""
        create or replace macro band_of(t) as
            case when hour(t) < 5 then '00-05' when hour(t) < 9 then '05-09'
                 when hour(t) < 15 then '09-15' when hour(t) < 19 then '15-19' else '19-24' end
    """)


def _dims(keys: str) -> str:
    """GROUP BY über ``keys`` und alle Teilmengen von (cat, wd, band) – fehlende Dimension = Summe."""
    dims = ("cat", "wd", "band")
    sets = [", ".join([keys, *c]) for r in range(4) for c in combinations(dims, r)]
    return "group by grouping sets (" + ", ".join(f"({s})" for s in sets) + ")"


DIM_COLS = """
    coalesce(cat, 'ALL')  as cat,
    coalesce(wd, 'all')   as wd,
    coalesce(band, 'all') as band
"""


def _counts(cx: str, delay: str) -> str:
    """Aggregat-Spalten für ein Ausfall-Flag ``cx`` und eine Verspätung ``delay`` (Minuten)."""
    ok = f"(not {cx} and {delay} is not null)"
    return f"""
        count(*)                                                    as n,
        count(*) filter (where {cx})                                as n_cx,
        count(*) filter (where {ok})                                as n_valid,
        count(*) filter (where {ok} and {delay} >= {LATE_MIN})      as n_late6,
        count(*) filter (where {ok} and {delay} >= {BIND_MIN})      as n_late20,
        count(*) filter (where {cx} or {delay} >= {BIND_MIN})       as n_bind,
        avg({delay}) filter (where {ok})                            as mean_delay
    """


RATES = """
    n_bind::double / n                                  as p_bind,
    n_cx::double / n                                    as p_cx,
    n_late6::double / nullif(n_valid, 0)                as p_late6,
    n_late20::double / nullif(n_valid, 0)               as p_late20,
    wilson_lo(n_bind::double, n)                        as p_bind_lo,
    wilson_hi(n_bind::double, n)                        as p_bind_hi,
    wilson_lo(n_late20::double, nullif(n_valid, 0))     as p_late20_lo,
    wilson_hi(n_late20::double, nullif(n_valid, 0))     as p_late20_hi
"""


def create_segment_stats(con: duckdb.DuckDBPyConnection) -> None:
    """``seg_dir``: gerichtete Abschnitte; Verspätung = Ankunft in B.
    ``mean_gain`` = mittlerer Verspätungszuwachs auf dem Abschnitt (Ankunft B − Abfahrt A).
    ``seg``: beide Richtungen zusammengefasst (für die Karte)."""
    # Zahl der verschiedenen Züge nur über den Gesamtzeitraum: count(distinct) über alle
    # Wochentag/Tageszeit-Kombinationen wäre in DuckDB um Größenordnungen langsamer.
    con.execute("""
        create or replace temp table seg_trains as
        select coalesce(cat, 'ALL') as cat, a_eva, b_eva,
               count(distinct train_type || ' ' || train_number) as n_trains
        from legs
        group by grouping sets ((cat, a_eva, b_eva), (a_eva, b_eva))
    """)
    con.execute(f"""
        create or replace table seg_dir as
        with l as (
            select *, wd_of(a_dep_plan) as wd, band_of(a_dep_plan) as band from legs
        ),
        s as (
            select
                {DIM_COLS}, a_eva, b_eva,
                any_value(a_station)                                    as a_station,
                any_value(b_station)                                    as b_station,
                {_counts("cx", "b_arr_delay")},
                avg(b_arr_delay - a_dep_delay) filter (where not cx)    as mean_gain
            from l
            {_dims("a_eva, b_eva")}
        )
        select s.*, t.n_trains, {RATES}
        from s join seg_trains t using (cat, a_eva, b_eva)
    """)
    sums = ",\n".join(f"sum({c})::bigint as {c}" for c in COUNT_COLS)
    con.execute(f"""
        create or replace table seg as
        with u as (
            select
                least(a_eva, b_eva)    as eva1,
                greatest(a_eva, b_eva) as eva2,
                case when a_eva < b_eva then a_station else b_station end as station1,
                case when a_eva < b_eva then b_station else a_station end as station2,
                *
            from seg_dir
        ),
        s as (
            select
                cat, wd, band, eva1, eva2,
                any_value(station1) as station1, any_value(station2) as station2,
                {sums},
                sum(mean_delay * n_valid) / nullif(sum(n_valid), 0) as mean_delay,
                sum(mean_gain * n_valid) / nullif(sum(n_valid), 0)  as mean_gain,
                max(n_trains) as n_trains
            from u
            group by cat, wd, band, eva1, eva2
        )
        select *, {RATES} from s
    """)


def create_station_stats(con: duckdb.DuckDBPyConnection) -> None:
    """``station``: Ankünfte je Bahnhof."""
    con.execute(f"""
        create or replace table station as
        with a as (
            select *, wd_of(arr_plan) as wd, band_of(arr_plan) as band from stops where arr_plan is not null
        ),
        s as (
            select {DIM_COLS}, eva, any_value(station) as station, {_counts("arr_cx", "arr_delay")}
            from a
            {_dims("eva")}
        )
        select *, {RATES} from s
    """)


def create_train_stats(con: duckdb.DuckDBPyConnection) -> None:
    """``train``: je Zugnummer (z. B. „ICE 597“) die Ankunft am letzten erfassten Halt.

    Erfasst sind nur Bahnhöfe in Deutschland: Bei Zügen ins Ausland ist das der letzte deutsche
    Halt. Läufe mit weniger als zwei erfassten Halten werden ignoriert.
    Teilausfälle irgendwo im Lauf separat als ``p_any_cx``.
    """
    con.execute(f"""
        create or replace table train as
        with last_stop as (
            select run_id, arr_delay, arr_cx
            from stops
            qualify row_number() over (partition by run_id order by num desc) = 1
        ),
        j as (
            select r.*, l.arr_delay, l.arr_cx, wd_of(r.t_start) as wd, band_of(r.t_start) as band
            from runs r join last_stop l using (run_id)
            where r.n_stops >= 2
        ),
        s as (
            select
                {DIM_COLS}, train,
                mode(line)                                                as line,
                mode(origin)                                              as origin,
                mode(destination)                                         as destination,
                {_counts("arr_cx", "arr_delay")},
                count(*) filter (where any_cx)::double / count(*)         as p_any_cx,
                quantile_cont(arr_delay, 0.9) filter (where not arr_cx)   as p90_delay
            from j
            {_dims("train")}
        )
        -- Eine Zugnummer gehört zu genau einer Kategorie: die 'ALL'-Zeilen sind Duplikate.
        select *, {RATES} from s where cat <> 'ALL'
    """)


def create_relation_stats(con: duckdb.DuckDBPyConnection, cats: tuple[str, ...] = ("FV",)) -> None:
    """``relation``: A→B über alle Züge, die beide Halte planmäßig in dieser Reihenfolge bedienen.

    Ausfall = Abfahrt in A oder Ankunft in B ausgefallen; Verspätung = Ankunft in B.
    Standardmäßig nur Fernverkehr (sonst explodiert die Zahl der Paare).
    """
    cat_list = ", ".join(f"'{c}'" for c in cats)
    con.execute(f"""
        create or replace table relation as
        with fv as (
            select run_id, cat, num, eva, station, train_type || ' ' || train_number as train,
                   dep_plan, dep_cx, arr_plan, arr_delay, arr_cx
            from stops where cat in ({cat_list})
        ),
        pairs as (
            select a.cat, a.eva as a_eva, b.eva as b_eva, a.station as a_station, b.station as b_station,
                   a.train, (a.dep_cx or b.arr_cx) as cx, b.arr_delay,
                   date_diff('minute', a.dep_plan, b.arr_plan) as plan_min,
                   wd_of(a.dep_plan) as wd, band_of(a.dep_plan) as band
            from fv a join fv b on a.run_id = b.run_id and a.num < b.num
            where a.dep_plan is not null and b.arr_plan is not null and a.eva <> b.eva
        ),
        s as (
            select
                {DIM_COLS}, a_eva, b_eva,
                any_value(a_station)   as a_station,
                any_value(b_station)   as b_station,
                {_counts("cx", "arr_delay")},
                median(plan_min)       as plan_min,
                count(distinct train)  as n_trains
            from pairs
            {_dims("a_eva, b_eva")}
        )
        -- Relationen gibt es nur für eine Kategorie: 'ALL'-Zeilen wären Duplikate.
        select *, {RATES} from s where cat <> 'ALL'
    """)


def build_all(con: duckdb.DuckDBPyConnection) -> None:
    create_macros(con)
    create_segment_stats(con)
    create_station_stats(con)
    create_train_stats(con)
    create_relation_stats(con)
