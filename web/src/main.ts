import * as maplibregl from "maplibre-gl";
import type { ExpressionSpecification, GeoJSONSource } from "maplibre-gl";
import "maplibre-gl/dist/maplibre-gl.css";
// Worker von Vite als eigenständiges Modul bündeln lassen (sonst fehlt er im Produktions-Build).
import workerUrl from "maplibre-gl/dist/maplibre-gl-worker.mjs?worker&url";
import "./styles.css";

// ---------- Typen ----------
type Cat = "FV" | "RV" | "S" | "ALL";
type Metric = "p_bind" | "p_late20" | "p_late6" | "p_cx" | "mean_gain";
type Tab = "seg" | "train" | "rel" | "station";
type Order = "flop" | "top";

type Wd = "all" | "mo-do" | "fr" | "sa" | "so";
type Band = "all" | "00-05" | "05-09" | "09-15" | "15-19" | "19-24";

interface Rates {
  n: number; n_cx: number; n_valid: number; n_bind: number;
  p_bind: number; p_cx: number; p_late6: number | null; p_late20: number | null; mean_delay: number | null;
}
interface SegProps extends Rates { cat: Cat; eva1: string; eva2: string; station1: string; station2: string; mean_gain: number | null; n_trains: number }
interface Station extends Rates { cat: Cat; eva: string; station: string; lon: number; lat: number }
interface Train extends Rates { cat: Cat; train: string; line: string | null; origin: string; destination: string; p90_delay: number | null; p_any_cx: number }
interface Relation extends Rates { cat: Cat; a_eva: string; b_eva: string; a_station: string; b_station: string; plan_min: number; n_trains: number }
interface Meta {
  period: [string, string]; months: string[]; station_coverage: number; min_list: number;
  sources: { name: string; url: string }[];
}
/** base.json: Namen/Koordinaten, einmal geladen; Zeilen werden per Index aus den Filterdateien referenziert. */
interface Base {
  segs: [string, string, string, string, number, number, number, number][];
  stations: [string, string, number, number][];
  trains: [Cat, string, string | null, string, string][];
  relations: [Cat, string, string, string, string, number, number][];
}
/** Zählwerte: [index, n, n_cx, n_valid, n_late6, n_late20, mean_delay, …] */
type Row = number[];
interface StatsFile {
  seg: Partial<Record<Cat, Row[]>>; station: Partial<Record<Cat, Row[]>>;
  train: Row[]; relation: Row[]; totals: Partial<Record<Cat, number[]>>;
}
interface View { segs: GeoJSON.FeatureCollection<GeoJSON.LineString, SegProps>; stations: Station[]; trains: Train[]; relations: Relation[]; totals: Partial<Record<Cat, Rates>> }

// ---------- Konstanten ----------
const CATS: { id: Cat; label: string }[] = [
  { id: "FV", label: "Fernverkehr" }, { id: "RV", label: "Regio" }, { id: "S", label: "S-Bahn" }, { id: "ALL", label: "Alle" },
];
const METRICS: { id: Metric; label: string; long: string }[] = [
  { id: "p_bind", label: "Zugbindung fällt", long: "Anteil ≥ 20 min verspätet oder ausgefallen" },
  { id: "p_late20", label: "≥ 20 min", long: "Anteil gefahrener Züge mit ≥ 20 min Verspätung" },
  { id: "p_late6", label: "≥ 6 min", long: "Anteil gefahrener Züge mit ≥ 6 min (DB-Standard)" },
  { id: "p_cx", label: "Ausfälle", long: "Anteil ausgefallener Halte bzw. Fahrten" },
  { id: "mean_gain", label: "Verspätungsaufbau", long: "Mittlere Verspätung, die auf dem Abschnitt hinzukommt (min)" },
];
const TABS: { id: Tab; label: string }[] = [
  { id: "seg", label: "Strecken" }, { id: "train", label: "Züge" }, { id: "rel", label: "Relationen" }, { id: "station", label: "Bahnhöfe" },
];
const WDS: { id: Wd; label: string }[] = [
  { id: "all", label: "Alle Tage" }, { id: "mo-do", label: "Mo–Do" }, { id: "fr", label: "Fr" }, { id: "sa", label: "Sa" }, { id: "so", label: "So" },
];
const BANDS: { id: Band; label: string; long: string }[] = [
  { id: "all", label: "Ganzer Tag", long: "Alle Tageszeiten" },
  { id: "00-05", label: "0–5", long: "Nachts, 0–5 Uhr" }, { id: "05-09", label: "5–9", long: "Morgens, 5–9 Uhr" },
  { id: "09-15", label: "9–15", long: "Tagsüber, 9–15 Uhr" }, { id: "15-19", label: "15–19", long: "Nachmittag/Feierabend, 15–19 Uhr" },
  { id: "19-24", label: "19–24", long: "Abends, 19–24 Uhr" },
];
const RAMP = ["#1a9850", "#91cf60", "#f2c14e", "#fc8d59", "#d73027"];
const LIST_LIMIT = 150;
const CX_HIDE = 0.5;

const state = { wd: "all" as Wd, band: "all" as Band, cat: "FV" as Cat, metric: "p_bind" as Metric, tab: "seg" as Tab, order: "flop" as Order, q: "", active: "" };

// ---------- Hilfsfunktionen ----------
const $ = <T extends HTMLElement>(id: string) => document.getElementById(id) as T;
const pct = (x: number | null | undefined, d = 0) => (x == null ? "–" : `${(x * 100).toFixed(d)} %`);
const num = (x: number) => x.toLocaleString("de-DE");
const mins = (x: number | null | undefined) => (x == null ? "–" : `${x >= 0 ? "+" : ""}${x.toFixed(1)} min`);
const esc = (s: string) => s.replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" })[c]!);
const dateDe = (s: string) => new Date(s).toLocaleDateString("de-DE", { day: "numeric", month: "short", year: "numeric" });

/** Wilson-Intervall (95 %) für k Treffer aus n. */
function wilson(p: number, n: number, side: 1 | -1): number {
  if (!n) return side > 0 ? 1 : 0;
  const z = 1.96, z2 = z * z;
  const c = p + z2 / (2 * n), r = z * Math.sqrt((p * (1 - p)) / n + z2 / (4 * n * n));
  return (c + side * r) / (1 + z2 / n);
}
/** Nenner zur Kennzahl: Verspätungsanteile beziehen sich nur auf gefahrene Züge. */
const denom = (r: Rates, m: Metric) => (m === "p_late20" || m === "p_late6" ? r.n_valid : r.n);

/** Wert der Kennzahl für Listen; beim Verspätungsaufbau nutzen Nicht-Abschnitte die mittlere Verspätung. */
function value(r: Rates & { mean_gain?: number | null }, m: Metric): number | null {
  if (m === "mean_gain") return r.mean_gain !== undefined ? r.mean_gain : r.mean_delay;
  return r[m];
}

function domain(m: Metric): [number, number] {
  if (m === "mean_gain") return [-1, 4];
  // Feste Skala (Gesamtzeitraum), damit gefilterte Ansichten direkt vergleichbar bleiben.
  const t = overall.totals[state.cat]!;
  const avg = (t[m] as number) || 0.01;
  return [0, Math.min(1, Math.max(0.04, avg * 2))];
}
function colorFor(v: number | null, m: Metric): string {
  if (v == null) return "#999";
  const [a, b] = domain(m);
  const t = Math.max(0, Math.min(1, (v - a) / (b - a))) * (RAMP.length - 1);
  return RAMP[Math.round(t)];
}
function colorExpr(prop: string, m: Metric): ExpressionSpecification {
  const [a, b] = domain(m);
  const stops: (number | string)[] = [];
  RAMP.forEach((c, i) => stops.push(a + ((b - a) * i) / (RAMP.length - 1), c));
  return ["case", ["==", ["get", prop], null], "#9a9ca1",
    ["interpolate", ["linear"], ["get", prop], ...stops]] as unknown as ExpressionSpecification;
}
const fmtVal = (v: number | null, m: Metric) => (m === "mean_gain" ? mins(v) : pct(v, 1));

// ---------- Daten ----------
const baseUrl = import.meta.env.BASE_URL;
const load = <T,>(f: string): Promise<T> => fetch(`${baseUrl}data/${f}`).then((r) => {
  if (!r.ok) throw new Error(`${f}: HTTP ${r.status}`);
  return r.json();
});
const [meta, base] = await Promise.all([load<Meta>("meta.json"), load<Base>("base.json")]);
const coord = new Map<string, [number, number]>();
for (const [eva, , lon, lat] of base.stations) coord.set(eva, [lon, lat]);

function rates(r: Row): Rates {
  const [, n, n_cx, n_valid, n_late6, n_late20, mean_delay] = r;
  return {
    n, n_cx, n_valid, n_bind: n_cx + n_late20,
    p_bind: (n_cx + n_late20) / n, p_cx: n_cx / n,
    p_late6: n_valid ? n_late6 / n_valid : null, p_late20: n_valid ? n_late20 / n_valid : null,
    mean_delay: mean_delay ?? null,
  };
}

const cache = new Map<string, Promise<View>>();
function loadView(wd: Wd, band: Band): Promise<View> {
  const key = `${wd}_${band}`;
  if (!cache.has(key)) cache.set(key, load<StatsFile>(`stats/${key}.json`).then(toView));
  return cache.get(key)!;
}
function toView(f: StatsFile): View {
  const segFeatures: GeoJSON.Feature<GeoJSON.LineString, SegProps>[] = [];
  for (const [cat, rows] of Object.entries(f.seg) as [Cat, Row[]][]) {
    for (const r of rows) {
      const [eva1, eva2, station1, station2, lon1, lat1, lon2, lat2] = base.segs[r[0]];
      segFeatures.push({
        type: "Feature", geometry: { type: "LineString", coordinates: [[lon1, lat1], [lon2, lat2]] },
        properties: { ...rates(r), cat, eva1, eva2, station1, station2, mean_gain: r[7] ?? null, n_trains: r[8] },
      });
    }
  }
  const stations: Station[] = [];
  for (const [cat, rows] of Object.entries(f.station) as [Cat, Row[]][]) {
    for (const r of rows) {
      const [eva, station, lon, lat] = base.stations[r[0]];
      stations.push({ ...rates(r), cat, eva, station, lon, lat });
    }
  }
  const trains: Train[] = f.train.map((r) => {
    const [cat, train, line, origin, destination] = base.trains[r[0]];
    return { ...rates(r), cat, train, line, origin, destination, p90_delay: r[7] ?? null, p_any_cx: r[8] };
  });
  const relations: Relation[] = f.relation.map((r) => {
    const [cat, a_eva, b_eva, a_station, b_station, plan_min, n_trains] = base.relations[r[0]];
    return { ...rates(r), cat, a_eva, b_eva, a_station, b_station, plan_min, n_trains };
  });
  const totals: Partial<Record<Cat, Rates>> = {};
  for (const [cat, t] of Object.entries(f.totals) as [Cat, number[]][]) totals[cat] = rates([-1, ...t, null as unknown as number]);
  return { segs: { type: "FeatureCollection", features: segFeatures }, stations, trains, relations, totals };
}

const overall = await loadView("all", "all");
let view = overall;
const stationFC = (v: View): GeoJSON.FeatureCollection<GeoJSON.Point, Station> => ({
  type: "FeatureCollection",
  features: v.stations.map((s) => ({ type: "Feature", geometry: { type: "Point", coordinates: [s.lon, s.lat] }, properties: s })),
});

// ---------- Karte ----------
maplibregl.setWorkerUrl(workerUrl);
const dark = matchMedia("(prefers-color-scheme: dark)").matches;
const map = new maplibregl.Map({
  container: "map",
  style: `https://tiles.openfreemap.org/styles/${dark ? "dark" : "positron"}`,
  center: [10.4, 51.1],
  zoom: 5.4,
  attributionControl: { compact: true, customAttribution: "Daten: Deutsche Bahn via piebro/deutsche-bahn-data (CC BY 4.0)" },
});
map.addControl(new maplibregl.NavigationControl({ showCompass: false }), "top-left");
const popup = new maplibregl.Popup({ closeButton: false, closeOnClick: false, maxWidth: "300px", offset: 8 });

map.on("load", () => {
  map.addSource("segs", { type: "geojson", data: view.segs });
  map.addSource("stations", { type: "geojson", data: stationFC(view) });
  map.addSource("hl", { type: "geojson", data: { type: "FeatureCollection", features: [] } });
  const w: ExpressionSpecification = ["interpolate", ["linear"], ["ln", ["get", "n"]], 3, 1, 10, 3.2];
  map.addLayer({
    id: "segs", type: "line", source: "segs",
    layout: { "line-cap": "round", "line-sort-key": ["coalesce", ["get", "p_bind"], 0] },
    paint: { "line-width": ["interpolate", ["linear"], ["zoom"], 5, ["*", 0.8, w], 9, ["*", 2, w], 12, ["*", 3.5, w]] },
  });
  map.addLayer({
    id: "stations", type: "circle", source: "stations", minzoom: 7,
    paint: {
      "circle-radius": ["interpolate", ["linear"], ["zoom"], 7, 2, 12, 6],
      "circle-stroke-width": 1, "circle-stroke-color": dark ? "#121315" : "#ffffff",
    },
  });
  map.addLayer({
    id: "hl-line", type: "line", source: "hl", filter: ["==", ["geometry-type"], "LineString"],
    paint: { "line-color": dark ? "#ffffff" : "#111111", "line-width": 7, "line-opacity": 0.35 },
  }, "segs");
  map.addLayer({
    id: "hl-pt", type: "circle", source: "hl", filter: ["==", ["geometry-type"], "Point"],
    paint: { "circle-radius": 10, "circle-color": "transparent", "circle-stroke-width": 3, "circle-stroke-color": dark ? "#fff" : "#111" },
  });

  for (const layer of ["segs", "stations"] as const) {
    map.on("mousemove", layer, (e) => {
      map.getCanvas().style.cursor = "pointer";
      const f = e.features![0];
      popup.setLngLat(e.lngLat).setHTML(layer === "segs" ? segPopup(f.properties as SegProps) : stationPopup(f.properties as Station)).addTo(map);
    });
    map.on("mouseleave", layer, () => { map.getCanvas().style.cursor = ""; popup.remove(); });
  }
  applyMap();
  // Kompakte Quellenangabe startet ausgeklappt und verdeckt sonst die Legende.
  map.getContainer().querySelector(".maplibregl-ctrl-attrib")?.classList.remove("maplibregl-compact-show");
});

function rateRows(r: Rates, extra: [string, string][] = []): string {
  const rows: [string, string][] = [
    ["Zugbindung fällt", pct(r.p_bind, 1)], ["≥ 20 min", pct(r.p_late20, 1)], ["≥ 6 min", pct(r.p_late6, 1)],
    ["Ausfälle", pct(r.p_cx, 1)], ["Ø Verspätung", mins(r.mean_delay)], ...extra,
  ];
  return `<table>${rows.map(([a, b]) => `<tr><td>${a}</td><td>${b}</td></tr>`).join("")}</table>`;
}
const segPopup = (p: SegProps) =>
  `<div class="pop"><h3>${esc(p.station1)} – ${esc(p.station2)}</h3>${rateRows(p, [
    ["Verspätungsaufbau", mins(p.mean_gain)], ["Fahrten", num(p.n)], ["Züge (gesamter Zeitraum)", num(p.n_trains)],
  ])}</div>`;
const stationPopup = (p: Station) =>
  `<div class="pop"><h3>${esc(p.station)}</h3>${rateRows(p, [["Ankünfte", num(p.n)]])}</div>`;

function applyMap() {
  if (!map.getLayer("segs")) return;
  const m = state.metric;
  map.setFilter("segs", ["==", ["get", "cat"], state.cat]);
  map.setFilter("stations", ["==", ["get", "cat"], state.cat]);
  map.setPaintProperty("segs", "line-color", colorExpr(m, m));
  map.setLayoutProperty("segs", "line-sort-key", ["coalesce", ["get", m], 0]);
  map.setPaintProperty("stations", "circle-color", colorExpr(m === "mean_gain" ? "mean_delay" : m, m === "mean_gain" ? "mean_gain" : m));
}

function highlight(geom: GeoJSON.Geometry | null) {
  const src = map.getSource("hl") as GeoJSONSource | undefined;
  src?.setData({ type: "FeatureCollection", features: geom ? [{ type: "Feature", geometry: geom, properties: {} }] : [] });
  if (!geom) return;
  if (geom.type === "Point") map.flyTo({ center: geom.coordinates as [number, number], zoom: Math.max(map.getZoom(), 9) });
  else if (geom.type === "LineString") {
    const b = new maplibregl.LngLatBounds();
    for (const c of geom.coordinates) b.extend(c as [number, number]);
    map.fitBounds(b, { padding: 120, maxZoom: 10 });
  }
}

// ---------- Steuerung ----------
function segControl<T extends string>(el: HTMLElement, opts: { id: T; label: string; long?: string }[], get: () => T, set: (v: T) => void) {
  el.innerHTML = opts.map((o) => `<button role="radio" data-v="${o.id}" title="${esc(o.long ?? o.label)}">${o.label}</button>`).join("");
  const sync = () => el.querySelectorAll("button").forEach((b) => b.setAttribute("aria-checked", String(b.dataset.v === get())));
  el.addEventListener("click", (e) => {
    const b = (e.target as HTMLElement).closest("button");
    if (b) { set(b.dataset.v as T); sync(); }
  });
  sync();
}

function render() { applyMap(); renderLegend(); renderKpis(); renderList(); }

/** Filter (Wochentag/Tageszeit) gewechselt: Zahlendatei laden, Kartenquellen tauschen, neu zeichnen. */
async function changeFilter() {
  document.body.classList.add("loading");
  try {
    const want = `${state.wd}_${state.band}`;
    const v = await loadView(state.wd, state.band);
    if (want !== `${state.wd}_${state.band}`) return; // inzwischen anderer Filter gewählt
    view = v;
    (map.getSource("segs") as GeoJSONSource | undefined)?.setData(v.segs);
    (map.getSource("stations") as GeoJSONSource | undefined)?.setData(stationFC(v));
    render();
  } finally {
    document.body.classList.remove("loading");
  }
}

segControl($("wd-control"), WDS, () => state.wd, (v) => { state.wd = v; changeFilter(); });
segControl($("band-control"), BANDS, () => state.band, (v) => { state.band = v; changeFilter(); });
segControl($("cat-control"), CATS, () => state.cat, (v) => { state.cat = v; render(); });
segControl($("metric-control"), METRICS, () => state.metric, (v) => { state.metric = v; render(); });
segControl($("order-control"), [{ id: "flop", label: "Unpünktlichste" }, { id: "top", label: "Pünktlichste" }] as { id: Order; label: string }[],
  () => state.order, (v) => { state.order = v; renderList(); });

const tabsEl = $("tabs");
tabsEl.innerHTML = TABS.map((t) => `<button role="tab" data-v="${t.id}">${t.label}</button>`).join("");
const syncTabs = () => tabsEl.querySelectorAll("button").forEach((b) => b.setAttribute("aria-selected", String(b.dataset.v === state.tab)));
tabsEl.addEventListener("click", (e) => {
  const b = (e.target as HTMLElement).closest("button");
  if (b) { state.tab = b.dataset.v as Tab; syncTabs(); renderList(); }
});
syncTabs();
$<HTMLInputElement>("search").addEventListener("input", (e) => { state.q = (e.target as HTMLInputElement).value.toLowerCase(); renderList(); });

// ---------- Legende, Kennzahlen ----------
function renderLegend() {
  const m = state.metric, [a, b] = domain(m);
  const info = METRICS.find((x) => x.id === m)!;
  const ticks = [a, (a + b) / 2, b].map((v) => fmtVal(v, m)).map((s, i) => (i === 2 ? `≥ ${s}` : s));
  $("legend").innerHTML = `<strong>${info.label}</strong><div class="ramp" style="background:linear-gradient(90deg,${RAMP.join(",")})"></div>
    <div class="ticks">${ticks.map((t) => `<span>${t}</span>`).join("")}</div>
    <div class="hint">${info.long}. Linienbreite = Zahl der Fahrten. Skala gilt für alle Zeitfilter.</div>`;
}

function renderKpis() {
  const t = view.totals[state.cat], all = overall.totals[state.cat]!;
  const filtered = view !== overall;
  const cmp = (v: number | null | undefined, ref: number | null | undefined, d = 1) =>
    filtered && v != null && ref != null ? `<span class="cmp">gesamt ${pct(ref, d)}</span>` : "";
  const k: [string, string, string][] = t ? [
    [pct(1 - (t.p_late6 ?? 0)), "pünktlich (< 6 min)", cmp(1 - (t.p_late6 ?? 0), 1 - (all.p_late6 ?? 0), 0)],
    [pct(t.p_bind, 1), "Zugbindung fällt", cmp(t.p_bind, all.p_bind)],
    [pct(t.p_cx, 1), "Ausfälle", cmp(t.p_cx, all.p_cx)],
    [num(t.n), "Ankünfte", ""],
  ] : [["–", "keine Daten", ""], ["–", "", ""], ["–", "", ""], ["–", "", ""]];
  $("kpis").innerHTML = k.map(([v, l, c]) => `<div class="kpi"><div class="v">${v}</div><div class="l">${l}</div>${c}</div>`).join("");
}

// ---------- Listen ----------
interface Item { key: string; name: string; sub: string; r: Rates & { mean_gain?: number | null }; geom: GeoJSON.Geometry | null }

function items(): { list: Item[]; note: string } {
  const c = state.cat;
  if (state.tab === "seg") {
    return {
      note: "Abschnitte zwischen zwei aufeinanderfolgenden Halten, beide Richtungen.",
      list: view.segs.features.filter((f) => f.properties.cat === c && f.properties.n >= meta.min_list).map((f) => ({
        key: `s${f.properties.eva1}-${f.properties.eva2}`, name: `${f.properties.station1} – ${f.properties.station2}`,
        sub: `${num(f.properties.n)} Fahrten` + (view === overall ? ` · ${num(f.properties.n_trains)} Züge` : ""), r: f.properties, geom: f.geometry,
      })),
    };
  }
  if (state.tab === "train") {
    const note = c === "FV" ? "Ankunft am letzten erfassten Halt in Deutschland, je Zugnummer."
      : "Regio/S-Bahn: nur die Ränder der Rangliste exportiert. Ankunft am letzten Halt.";
    return {
      note,
      list: view.trains.filter((t) => c === "ALL" || t.cat === c).map((t) => ({
        key: `t${t.train}`, name: t.train + (t.line && !t.train.includes(t.line) ? ` (${t.line})` : ""),
        sub: `${t.origin} → ${t.destination} · ${num(t.n)} Fahrten`, r: t, geom: null,
      })),
    };
  }
  if (state.tab === "rel") {
    return {
      note: c === "FV" || c === "ALL" ? "A → B über alle Fernzüge, die beide Halte bedienen. Basis für den späteren Sparpreis-Planer."
        : "Relationen sind bisher nur für den Fernverkehr berechnet.",
      list: (c === "FV" || c === "ALL" ? view.relations : []).map((r) => {
        const a = coord.get(r.a_eva), b = coord.get(r.b_eva);
        return {
          key: `r${r.a_eva}-${r.b_eva}`, name: `${r.a_station} → ${r.b_station}`,
          sub: `${num(r.n)} Fahrten` + (view === overall ? ` · ${num(r.n_trains)} Züge` : "") + ` · ${Math.round(r.plan_min)} min Fahrzeit`, r,
          geom: a && b ? { type: "LineString", coordinates: [a, b] } : null,
        };
      }),
    };
  }
  return {
    note: "Ankünfte je Bahnhof.",
    list: view.stations.filter((s) => s.cat === c && s.n >= meta.min_list).map((s) => ({
      key: `b${s.eva}`, name: s.station, sub: `${num(s.n)} Ankünfte`, r: s,
      geom: { type: "Point", coordinates: [s.lon, s.lat] },
    })),
  };
}

/** Beschreibt den aktiven Zeitfilter und worauf er sich bezieht. */
function filterNote(): string {
  if (state.wd === "all" && state.band === "all") return "";
  const parts = [
    state.wd !== "all" ? WDS.find((x) => x.id === state.wd)!.label : "",
    state.band !== "all" ? BANDS.find((x) => x.id === state.band)!.long : "",
  ].filter(Boolean).join(", ");
  const ref = { seg: "planmäßige Abfahrt in A", train: "planmäßiger Start des Zuglaufs", rel: "planmäßige Abfahrt in A", station: "planmäßige Ankunft" }[state.tab];
  return `Filter: ${parts} (Bezug: ${ref}). `;
}

let current: Item[] = [];
function renderList() {
  const m = state.metric, flop = state.order === "flop";
  const { list, note } = items();
  // Raten: nach Wilson-Grenze sortieren (Flop: Untergrenze, Top: Obergrenze), Minuten: nach Wert.
  const score = (it: Item) => {
    const v = value(it.r, m);
    if (v == null) return NaN;
    if (m === "mean_gain") return v;
    return wilson(v, denom(it.r, m), flop ? -1 : 1);
  };
  // Überwiegend ausgefallene Einträge sind fast immer Baustellen/Umleitungen, keine notorischen Verspätungen.
  const diverted = (it: Item) => m !== "p_cx" && it.r.p_cx > CX_HIDE;
  const searched = list.filter((it) => !state.q || it.name.toLowerCase().includes(state.q) || it.sub.toLowerCase().includes(state.q));
  const hidden = searched.filter(diverted).length;
  current = searched
    .filter((it) => !diverted(it))
    .map((it) => ({ it, s: score(it) }))
    .filter((x) => !Number.isNaN(x.s))
    .sort((a, b) => (flop ? b.s - a.s : a.s - b.s))
    .slice(0, LIST_LIMIT)
    .map((x) => x.it);
  const sortNote = m === "mean_gain" ? "" : " Sortiert nach 95-%-Konfidenzgrenze, damit seltene Ausreißer nicht oben landen.";
  const hideNote = hidden ? ` ${num(hidden)} Einträge mit über ${pct(CX_HIDE)} Ausfällen (meist Baustellen/Umleitungen) ausgeblendet – siehe Kennzahl „Ausfälle“.` : "";
  $("list-note").textContent = filterNote() + note + sortNote + hideNote;
  const [, hi] = domain(m);
  $("list").innerHTML = current.length ? current.map((it, i) => {
    const v = value(it.r, m);
    const w = v == null ? 0 : Math.max(2, Math.min(100, (v / (m === "mean_gain" ? 6 : hi)) * 100));
    return `<li class="row${it.key === state.active ? " active" : ""}" data-i="${i}">
      <span class="rk">${i + 1}</span>
      <div><div class="name" title="${esc(it.name)}">${esc(it.name)}</div><div class="sub">${esc(it.sub)}</div></div>
      <div><div class="val">${fmtVal(v, m)}</div><div class="bar"><i style="width:${w}%;background:${colorFor(v, m)}"></i></div></div>
    </li>`;
  }).join("") : `<li class="empty">Keine Einträge.</li>`;
}
$("list").addEventListener("click", (e) => {
  const li = (e.target as HTMLElement).closest<HTMLElement>("li.row");
  if (!li) return;
  const it = current[Number(li.dataset.i)];
  state.active = it.key;
  document.querySelectorAll(".row.active").forEach((x) => x.classList.remove("active"));
  li.classList.add("active");
  highlight(it.geom);
});

// ---------- Kopf, Quellen ----------
$("period").textContent = `${dateDe(meta.period[0])} – ${dateDe(meta.period[1])}`;
$("sources").innerHTML = `Quellen: ${meta.sources.map((s) => `<a href="${s.url}" target="_blank" rel="noopener">${esc(s.name)}</a>`).join(" · ")}.
  Ist-Zeiten = letzte Prognose der DB-Schnittstelle, minutengenau. Abgleich mit den offiziellen DB-Werten: unsere ≥ 6-min-Quote liegt etwa 1–2 Prozentpunkte zu hoch (Minutenrundung, DB misst bis 5:59). Nur Bahnhöfe in Deutschland; ${pct(meta.station_coverage, 1)} der Bahnhöfe mit Koordinaten.`;

render();
