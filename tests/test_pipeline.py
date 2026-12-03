from datetime import datetime, timedelta

import duckdb
import pytest

from trainmaxxing.runs import create_legs, create_stops
from trainmaxxing.stats import build_all, create_train_stats

COLS = ("station_name eva train_number line_number train_type train_line_ride_id train_line_station_num "
        "arrival_planned_time arrival_change_time departure_planned_time departure_change_time "
        "arrival_is_canceled departure_is_canceled").split()
TYPES = ["varchar"] * 6 + ["int"] + ["timestamp"] * 4 + ["boolean"] * 2

# Gesamtzeile über alle Wochentage und Tageszeiten.
ALL = "wd = 'all' and band = 'all'"


def stop(ride, num, eva, t, arr_delay=0, dep_delay=0, typ="ICE", nr="1", first=False, last=False,
         arr_cx=False, dep_cx=False):
    t = datetime.fromisoformat(t)
    ap = None if first else t
    dp = None if last else t + timedelta(minutes=2)
    return (f"St{eva}", f"0{eva}", nr, None, typ, ride, num,
            ap, None if ap is None else ap + timedelta(minutes=arr_delay),
            dp, None if dp is None else dp + timedelta(minutes=dep_delay),
            arr_cx, dep_cx)


def run(ride, day, delays, **kw):
    """Lauf A(1) 08:00 → B(2) 09:00 → C(3) 10:00 mit Ankunftsverspätungen ``delays`` = (B, C)."""
    b, c = delays
    return [
        stop(ride, 1, "1", f"{day} 08:00", first=True, **kw),
        stop(ride, 2, "2", f"{day} 09:00", arr_delay=b, dep_delay=b, **kw),
        stop(ride, 3, "3", f"{day} 10:00", arr_delay=c, last=True, **kw),
    ]


def build(rows):
    c = duckdb.connect()
    c.execute(f"create table raw ({', '.join(f'{x} {t}' for x, t in zip(COLS, TYPES))})")
    c.executemany(f"insert into raw values ({', '.join('?' * len(COLS))})", rows)
    create_stops(c, "raw")
    create_legs(c)
    build_all(c)
    return c


@pytest.fixture
def con():
    return build(
        run("R", "2026-11-01", (0, 0))          # Sonntag
        + run("R", "2026-11-02", (10, 25))      # Montag – B: 10 min (late6), C: 25 min (bind)
        + run("R", "2026-11-03", (5, 5))        # Dienstag
        + run("S1", "2026-11-01", (0, 0), typ="S", nr="9")
    )


def test_runs_split_per_day(con):
    assert con.execute("select count(*) from runs").fetchone()[0] == 4
    assert con.execute("select count(distinct eva) from stops").fetchone()[0] == 3  # führende Null entfernt


def test_categories(con):
    cats = dict(con.execute("select train, cat from runs group by all").fetchall())
    assert cats == {"ICE 1": "FV", "S 9": "S"}


def test_segment_bc(con):
    n, n_bind, n_late6, gain = con.execute(
        f"select n, n_bind, n_late6, mean_gain from seg_dir where cat='FV' and {ALL} and a_eva='2' and b_eva='3'").fetchone()
    assert (n, n_bind, n_late6) == (3, 1, 1)
    assert gain == pytest.approx((0 + 15 + 0) / 3)


def test_undirected_all(con):
    n, = con.execute(f"select n from seg where cat='ALL' and {ALL} and eva1='1' and eva2='2'").fetchone()
    assert n == 4


def test_weekday_and_band_split(con):
    rows = dict(con.execute("""
        select wd || '/' || band, n_bind || ' von ' || n from seg_dir
        where cat = 'FV' and a_eva = '2' and b_eva = '3'
    """).fetchall())
    assert rows["mo-do/all"] == "1 von 2"
    assert rows["so/all"] == "0 von 1"
    assert rows["all/09-15"] == "1 von 3"   # Abfahrt in B um 09:02
    assert rows["mo-do/09-15"] == "1 von 2"
    assert "fr/all" not in rows
    # A→B fährt um 08:02 ab → Band 05-09
    band, = con.execute("select band from seg_dir where cat='FV' and wd='all' and band<>'all' and a_eva='1'").fetchone()
    assert band == "05-09"


def test_train_end(con):
    n, n_bind, mean = con.execute(f"select n, n_bind, mean_delay from train where train='ICE 1' and {ALL}").fetchone()
    assert (n, n_bind) == (3, 1)
    assert mean == pytest.approx(10)


def test_train_has_no_all_category_duplicate(con):
    assert con.execute("select count(*) from train where cat = 'ALL'").fetchone()[0] == 0


def test_relation_ac(con):
    n, n_bind, plan = con.execute(
        f"select n, n_bind, plan_min from relation where a_eva='1' and b_eva='3' and {ALL}").fetchone()
    assert (n, n_bind, plan) == (3, 1, 118)


def test_wilson_bounds(con):
    p, lo, hi = con.execute(f"select p_bind, p_bind_lo, p_bind_hi from train where train='ICE 1' and {ALL}").fetchone()
    assert lo < p < hi


def test_cancellation_counts_as_bind():
    rows = run("X", "2026-11-01", (0, 0))
    rows[2] = stop("X", 3, "3", "2026-11-01 10:00", last=True, arr_cx=True)
    c = build(rows)
    assert c.execute(f"select n_bind, n_cx from train where {ALL}").fetchone() == (1, 1)


def test_delay_rates_exclude_cancellations():
    rows = run("X", "2026-11-01", (0, 30)) + run("X", "2026-11-02", (0, 0))
    rows[5] = stop("X", 3, "3", "2026-11-02 10:00", last=True, arr_cx=True)
    c = build(rows)
    p_bind, p_cx, p_late20 = c.execute(f"select p_bind, p_cx, p_late20 from train where {ALL}").fetchone()
    assert (p_bind, p_cx, p_late20) == (1.0, 0.5, 1.0)


def test_single_stop_runs_ignored_for_trains(con):
    con.execute("insert into runs values ('Z#1', 'FV', 'IC 7', null, now(), 'Singen', 'Singen', 1, false)")
    create_train_stats(con)
    assert con.execute("select count(*) from train where train='IC 7'").fetchone()[0] == 0
