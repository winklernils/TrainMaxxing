"""Datenpipeline: Download → Zugläufe → Kennzahlen → JSON/GeoJSON für die Webseite.

    uv run trainmaxxing-build                       # die letzten 3 verfügbaren Monate
    uv run trainmaxxing-build --months 2026-10 2026-11
"""

from __future__ import annotations

import argparse
import json
import time
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

import duckdb
from huggingface_hub import HfApi, hf_hub_download

from trainmaxxing.runs import create_legs, create_stops
from trainmaxxing.stats import BANDS, WEEKDAYS, build_all

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "data"
OUT = ROOT / "web" / "public" / "data"
REPO = "piebro/deutsche-bahn-data"
STATIONS_URL = "https://unpkg.com/db-stations@5.0.2/full.ndjson"

# Mindestbeobachtungen: Export/Karte (auch in gefilterten Ansichten) bzw. Ranglisten.
MIN_SEG = 10
MIN_LIST = 30
TRAIN_EDGE = 400  # Regio/S-Bahn: so viele pünktlichste und unpünktlichste Züge exportieren


def available_months() -> list[str]:
    files = HfApi().list_repo_files(REPO, repo_type="dataset")
    return sorted(f[len("monthly_processed_data/data-"):-len(".parquet")]
                  for f in files if f.startswith("monthly_processed_data/data-"))


def download(months: list[str]) -> list[Path]:
    paths = []
    for m in months:
        p = hf_hub_download(REPO, f"monthly_processed_data/data-{m}.parquet", repo_type="dataset",
                            local_dir=DATA / "hf")
        paths.append(Path(p))
    return paths


def load_station_coords(con: duckdb.DuckDBPyConnection) -> None:
    path = DATA / "geo" / "db-stations.ndjson"
    if not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        urllib.request.urlretrieve(STATIONS_URL, path)
    rows = []
    for line in path.open():
        s = json.loads(line)
        loc = s.get("location") or {}
        if loc.get("latitude") is None:
            continue
        for eva in [s["id"], *s.get("additionalIds", [])]:
            rows.append((eva.lstrip("0"), s["name"], loc["latitude"], loc["longitude"]))
    con.execute("create or replace table coords (eva varchar, name varchar, lat double, lon double)")
    con.executemany("insert into coords values (?, ?, ?, ?)", rows)
    con.execute("create or replace table coords as select distinct on (eva) * from coords")


def _r(x, nd=3):
    return None if x is None else round(x, nd)


def _rows(con: duckdb.DuckDBPyConnection, sql: str) -> list[dict]:
    cur = con.execute(sql)
    cols = [d[0] for d in cur.description]
    out = []
    for row in cur.fetchall():
        out.append({c: (_r(v) if isinstance(v, float) else v) for c, v in zip(cols, row)})
    return out


COUNTS = "n, n_cx, n_valid, n_late6, n_late20"


def _grouped(con: duckdb.DuckDBPyConnection, sql: str, by_cat: bool) -> dict:
    """Führt ``sql`` aus (erste Spalten: wd, band[, cat], Rest = Zeile) und gruppiert nach Filter."""
    out: dict = {}
    for row in con.execute(sql).fetchall():
        wd, band, *rest = row
        if by_cat:
            cat, *rest = rest
        vals = [_r(v, 2) if isinstance(v, float) else v for v in rest]
        combo = out.setdefault(f"{wd}_{band}", {})
        if by_cat:
            combo.setdefault(cat, []).append(vals)
        else:
            combo.setdefault("rows", []).append(vals)
    return out


def export(con: duckdb.DuckDBPyConnection, months: list[str]) -> None:
    """Schreibt ``base.json`` (Namen, Koordinaten; einmal) und ``stats/<wd>_<band>.json``
    (nur Zählwerte je Filterkombination, Verweis per Index in base.json). Raten rechnet die Webseite."""
    OUT.mkdir(parents=True, exist_ok=True)
    for old in [*OUT.glob("*.json"), *OUT.glob("*.geojson")]:
        old.unlink()
    (OUT / "stats").mkdir(exist_ok=True)
    for old in (OUT / "stats").glob("*.json"):
        old.unlink()

    # --- Index-Tabellen: welche Einträge überhaupt exportiert werden (bezogen auf alle Tage/Zeiten) ---
    con.execute(f"""
        create or replace temp table seg_idx as
        select row_number() over (order by s.eva1, s.eva2) - 1 as i, s.eva1, s.eva2, s.station1, s.station2,
               c1.lon as lon1, c1.lat as lat1, c2.lon as lon2, c2.lat as lat2
        from seg s join coords c1 on c1.eva = s.eva1 join coords c2 on c2.eva = s.eva2
        where s.cat = 'ALL' and s.wd = 'all' and s.band = 'all' and s.n >= {MIN_SEG}
    """)
    con.execute(f"""
        create or replace temp table station_idx as
        select row_number() over (order by s.eva) - 1 as i, s.eva, s.station, c.lon, c.lat
        from station s join coords c using (eva)
        where s.cat = 'ALL' and s.wd = 'all' and s.band = 'all' and s.n >= {MIN_SEG}
    """)
    # Fernverkehr komplett; bei Regio/S-Bahn (zehntausende Zugnummern) nur die Ränder der Rangliste.
    con.execute(f"""
        create or replace temp table train_idx as
        with t as (
            select *,
                row_number() over (partition by cat order by p_bind_lo desc) as rk_flop,
                row_number() over (partition by cat order by p_bind_hi asc)  as rk_top
            from train where wd = 'all' and band = 'all' and n >= {MIN_LIST}
        )
        select row_number() over (order by cat, train) - 1 as i, cat, train, line, origin, destination
        from t where cat = 'FV' or rk_flop <= {TRAIN_EDGE} or rk_top <= {TRAIN_EDGE}
    """)
    con.execute(f"""
        create or replace temp table relation_idx as
        select row_number() over (order by a_eva, b_eva) - 1 as i, cat, a_eva, b_eva, a_station, b_station,
               plan_min, n_trains
        from relation where wd = 'all' and band = 'all' and n >= {MIN_LIST} and plan_min > 0
    """)

    base = {
        "segs": con.execute("select eva1, eva2, station1, station2, round(lon1, 4), round(lat1, 4), "
                            "round(lon2, 4), round(lat2, 4) from seg_idx order by i").fetchall(),
        "stations": con.execute("select eva, station, round(lon, 4), round(lat, 4) from station_idx order by i").fetchall(),
        "trains": con.execute("select cat, train, line, origin, destination from train_idx order by i").fetchall(),
        "relations": con.execute("select cat, a_eva, b_eva, a_station, b_station, plan_min, n_trains "
                                 "from relation_idx order by i").fetchall(),
    }
    _write("base.json", base)

    # --- Zählwerte je Filterkombination ---
    seg = _grouped(con, f"""
        select s.wd, s.band, s.cat, x.i, {COUNTS}, s.mean_delay, s.mean_gain, s.n_trains
        from seg s join seg_idx x using (eva1, eva2) where s.n >= {MIN_SEG}
    """, by_cat=True)
    station = _grouped(con, f"""
        select s.wd, s.band, s.cat, x.i, {COUNTS}, s.mean_delay
        from station s join station_idx x using (eva) where s.n >= {MIN_SEG}
    """, by_cat=True)
    train = _grouped(con, f"""
        select t.wd, t.band, x.i, {COUNTS}, t.mean_delay, t.p90_delay, t.p_any_cx
        from train t join train_idx x using (cat, train) where t.n >= {MIN_SEG}
    """, by_cat=False)
    relation = _grouped(con, f"""
        select r.wd, r.band, x.i, {COUNTS}, r.mean_delay
        from relation r join relation_idx x using (cat, a_eva, b_eva) where r.n >= {MIN_SEG}
    """, by_cat=False)
    totals = _grouped(con, f"""
        select wd, band, cat, sum(n)::bigint, sum(n_cx)::bigint, sum(n_valid)::bigint,
               sum(n_late6)::bigint, sum(n_late20)::bigint
        from station group by all
    """, by_cat=True)

    combos = [f"{wd}_{band}" for wd in ("all", *WEEKDAYS) for band in ("all", *BANDS)]
    sizes = []
    for c in combos:
        obj = {
            "seg": seg.get(c, {}),
            "station": station.get(c, {}),
            "train": train.get(c, {}).get("rows", []),
            "relation": relation.get(c, {}).get("rows", []),
            "totals": {cat: v[0] for cat, v in totals.get(c, {}).items()},
        }
        sizes.append(_write(f"stats/{c}.json", obj, quiet=True))
    print(f"  stats/*.json: {len(combos)} Dateien, zusammen {sum(sizes) / 1e6:.1f} MB "
          f"(größte {max(sizes) / 1e6:.1f} MB)")

    period = con.execute("select min(t_start)::date, max(t_start)::date from runs").fetchone()
    coverage = con.execute("""
        select count(*) filter (where c.eva is not null)::double / count(*)
        from (select distinct eva from stops) s left join coords c using (eva)
    """).fetchone()[0]
    _write("meta.json", {
        "generated": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "months": months,
        "period": [str(period[0]), str(period[1])],
        "station_coverage": _r(coverage),
        "min_seg": MIN_SEG,
        "min_list": MIN_LIST,
        "weekdays": list(WEEKDAYS),
        "bands": list(BANDS),
        "sources": [
            {"name": "piebro/deutsche-bahn-data (Deutsche Bahn, CC BY 4.0)",
             "url": "https://huggingface.co/datasets/piebro/deutsche-bahn-data"},
            {"name": "db-stations (Stationsdaten der DB, CC BY 4.0)",
             "url": "https://github.com/derhuerst/db-stations"},
        ],
    })


def _write(name: str, obj, quiet: bool = False) -> int:
    path = OUT / name
    path.write_text(json.dumps(obj, ensure_ascii=False, separators=(",", ":")))
    size = path.stat().st_size
    if not quiet:
        print(f"  {name}: {size / 1e6:.1f} MB")
    return size


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--months", nargs="*", help="YYYY-MM; Standard: die letzten 3 verfügbaren")
    args = ap.parse_args()
    months = args.months or available_months()[-3:]
    t = time.time()
    print("Monate:", ", ".join(months))
    paths = download(months)
    con = duckdb.connect(str(DATA / "work.duckdb"))
    load_station_coords(con)
    src = "read_parquet([" + ", ".join(f"'{p}'" for p in paths) + "])"
    create_stops(con, src)
    create_legs(con)
    build_all(con)
    print(f"Berechnet in {time.time() - t:.0f} s, exportiere …")
    export(con, months)


if __name__ == "__main__":
    main()
