"""Zugläufe aus den Halte-Ereignissen von piebro/deutsche-bahn-data rekonstruieren.

Ein Datensatz = ein Halt eines Zuges an einem Bahnhof. ``train_line_ride_id`` identifiziert die
Zuglinie über alle Tage hinweg; ein einzelner Lauf (ein Zug an einem Tag) beginnt immer dann neu,
wenn die Halt-Nummer ``train_line_station_num`` (nach Planzeit sortiert) nicht mehr steigt.

``delay_in_min`` im Datensatz ist überwiegend die *Abfahrts*verspätung; wir rechnen Ankunfts- und
Abfahrtsverspätung daher selbst aus Plan- und Ist-Zeit (Ist = letzte Prognose der DB-API).
"""

from __future__ import annotations

import duckdb

# Produktklassen. Alles, was nicht Fernverkehr, S-Bahn oder Bus ist, gilt als Regionalverkehr.
FERNVERKEHR = ("ICE", "IC", "EC", "ECE", "EN", "NJ", "RJ", "RJX", "FLX", "TGV", "EST", "WB", "EUR", "D", "ES")
SBAHN = ("S",)
BUS_ODER_UNBEKANNT = ("Bus", "bus", "BUS", "Bsv", "bsv", "BSv", "SEV", "BuS", "BuSWE", "SWEBu", "Taxi", "---")


def _in(values: tuple[str, ...]) -> str:
    return "(" + ", ".join(f"'{v}'" for v in values) + ")"


def create_stops(con: duckdb.DuckDBPyConnection, source: str) -> None:
    """Tabelle ``stops``: ein Halt je Zeile, mit Lauf-ID, Kategorie und Verspätungen in Minuten.

    ``source`` ist ein SQL-Ausdruck für die Rohdaten, z. B. ``read_parquet([...])`` oder ein Tabellenname.
    """
    con.execute(f"""
        create or replace table stops as
        with raw as (
            select
                train_line_ride_id                         as ride,
                train_line_station_num                     as num,
                ltrim(eva, '0')                            as eva,
                station_name                               as station,
                train_type,
                train_number,
                line_number,
                arrival_planned_time                       as arr_plan,
                arrival_change_time                        as arr_act,
                departure_planned_time                     as dep_plan,
                departure_change_time                      as dep_act,
                coalesce(arrival_is_canceled, false)       as arr_cx,
                coalesce(departure_is_canceled, false)     as dep_cx,
                coalesce(departure_planned_time, arrival_planned_time) as t_plan
            from {source}
            where train_line_ride_id is not null
              and train_line_station_num is not null
              and train_type is not null
              and train_type not in {_in(BUS_ODER_UNBEKANNT)}
        ),
        ordered as (
            select *, lag(num) over (partition by ride order by t_plan, num) as prev_num
            from raw
        ),
        numbered as (
            select *,
                sum(case when prev_num is null or num <= prev_num then 1 else 0 end)
                    over (partition by ride order by t_plan, num rows unbounded preceding) as run_no
            from ordered
        )
        select
            ride || '#' || run_no::varchar                              as run_id,
            ride, num, eva, station, train_type, train_number, line_number,
            case when train_type in {_in(FERNVERKEHR)} then 'FV'
                 when train_type in {_in(SBAHN)} then 'S'
                 else 'RV' end                                           as cat,
            arr_plan, arr_act, dep_plan, dep_act, arr_cx, dep_cx, t_plan,
            date_diff('minute', arr_plan, arr_act)                        as arr_delay,
            date_diff('minute', dep_plan, dep_act)                        as dep_delay
        from numbered
    """)
    # Tag des Laufs = Planzeit des ersten Halts; Zug-Label und Endhalt je Lauf.
    con.execute("""
        create or replace table runs as
        select
            run_id,
            any_value(cat)                                              as cat,
            any_value(train_type) || ' ' || any_value(train_number)       as train,
            any_value(line_number)                                      as line,
            min(t_plan)                                                 as t_start,
            arg_min(station, num)                                       as origin,
            arg_max(station, num)                                       as destination,
            count(*)                                                    as n_stops,
            bool_or(arr_cx or dep_cx)                                   as any_cx
        from stops
        group by run_id
    """)


def create_legs(con: duckdb.DuckDBPyConnection) -> None:
    """Tabelle ``legs``: Fahrt zwischen zwei *direkt aufeinanderfolgenden* Halten eines Laufs.

    Fehlt ein Zwischenhalt in den Daten (Halt-Nummer springt), wird kein Abschnitt gebildet –
    sonst entstünden Scheinstrecken quer übers Netz.
    """
    con.execute("""
        create or replace table legs as
        with p as (
            select
                s.*,
                lead(num)       over w as b_num,
                lead(eva)       over w as b_eva,
                lead(station)   over w as b_station,
                lead(arr_delay) over w as b_arr_delay,
                lead(arr_cx)    over w as b_arr_cx,
                lead(arr_plan)  over w as b_arr_plan
            from stops s
            window w as (partition by run_id order by num)
        )
        select
            run_id, cat, train_type, train_number,
            eva as a_eva, station as a_station, b_eva, b_station,
            dep_plan as a_dep_plan, b_arr_plan,
            dep_delay  as a_dep_delay,
            b_arr_delay,
            (dep_cx or b_arr_cx)                                         as cx
        from p
        where b_num = num + 1 and eva <> b_eva
    """)
