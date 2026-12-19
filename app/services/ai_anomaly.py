"""AI anomaly score: a machine-learning score (0-1) for every reading of a TS / WL report.

The rules of the engine (Z-score, rate of change, persistence, materiality) flag a reading when it
breaks one fixed rule. The AI anomaly score looks at all of a reading's measurements together and
asks how easy it is to tell the reading apart from the rest of the data. It uses an Isolation Forest
(Liu, Ting & Zhou, 2008), written here in NumPy so the app needs no new package:

  * every reading becomes a row of features (value, distance from its baseline, Z-score, change from
    the reading before, rate-of-change Z-score, time of day and day of week, the gap since the reading
    before, outside temperature when the report has it); each feature is scaled per sensor (median and
    MAD), so one forest serves every sensor of an "All sensors" report;
  * many random trees split the readings at random until each reading stands alone; unusual readings
    are isolated after only a few splits;
  * score = 2 ** (-average path length / c(n)): near 1 = isolated very quickly (anomalous),
    about 0.5 or less = an ordinary reading.

The score is worked out when the report is built (it is not saved in the result table, the CSV
download or the history database), with a fixed seed, so the same data always gives the same scores.
Settings: config.ini / config.local.ini [ai_anomaly].

  scores(table)                 -> DataFrame (AIAnomalyScore, AIAnomalyFlag, AIDriver per row)
  analyze(table, kind)          -> dict for the report section (or {"error": ...})
  for_analysis(data, table)     -> analyze() for a live TS / WL report
  for_run(run_id, start, end)   -> analyze() for a saved run (history reports)
  add_to_docx(blob, res)        -> the Word report with the "AI anomaly score" section at the end
  add_sheet(wb, res)            -> an "AI anomaly score" sheet
"""
from __future__ import annotations

import configparser
import io
from dataclasses import dataclass, fields
from pathlib import Path

import numpy as np
import pandas as pd

TITLE = "AI anomaly score"
EULER = 0.5772156649


@dataclass
class Settings:
    enabled: bool = True
    trees: int = 100           # number of isolation trees
    sample: int = 256          # readings per tree (the standard Isolation Forest sub-sample)
    contamination: float = 0.01  # share of readings flagged at most (the highest scores)
    min_score: float = 0.65    # a reading is flagged only at or above this score (clean data rarely passes 0.65)
    seed: int = 42             # fixed: the same data always gives the same scores
    min_readings: int = 30     # fewer readings than this: no score

    @classmethod
    def load(cls) -> "Settings":
        s = cls()
        try:
            from app.config import INI_PATH
            ini = configparser.ConfigParser()
            ini.read([str(f) for f in (INI_PATH, Path(INI_PATH).with_name("config.local.ini")) if Path(f).exists()])
            for f in fields(cls):
                if ini.has_option("ai_anomaly", f.name):
                    raw = ini.get("ai_anomaly", f.name).split(";")[0].strip()
                    if f.type in ("bool", bool):
                        setattr(s, f.name, raw.lower() in ("1", "true", "yes", "on"))
                    elif f.type in ("int", int):
                        setattr(s, f.name, int(float(raw)))
                    else:
                        setattr(s, f.name, float(raw))
        except Exception:  # noqa: BLE001 - defaults
            pass
        s.trees = max(10, min(int(s.trees), 500))
        s.sample = max(16, min(int(s.sample), 4096))
        s.contamination = max(0.0001, min(float(s.contamination), 0.2))
        return s


# --------------------------------------------------------------------------------------------- features
FEATURES = {
    "value": "Value",
    "residual": "Distance from baseline",
    "abs_z": "Z-score",
    "roc": "Change from previous reading",
    "abs_roc_z": "Rate-of-change Z-score",
    "gap": "Time since previous reading",
    "hour_sin": "Time of day",
    "hour_cos": "Time of day",
    "weekday": "Day of week",
    "outside": "Outside temperature",
}


def _num(table: pd.DataFrame, col: str) -> np.ndarray:
    if col not in table.columns:
        return np.full(len(table), np.nan)
    c = table[col]
    if isinstance(c, pd.DataFrame):        # duplicated column name (MaterialChangeFlag)
        c = c.iloc[:, 0]
    return pd.to_numeric(c, errors="coerce").to_numpy(float)


def _flag(table: pd.DataFrame, col: str) -> np.ndarray:
    if col not in table.columns:
        return np.zeros(len(table), bool)
    c = table[col]
    if isinstance(c, pd.DataFrame):
        c = c.iloc[:, 0]
    return c.fillna(False).astype(str).str.lower().isin(("true", "1", "1.0", "yes")).to_numpy()


def _blocks(table: pd.DataFrame) -> list:
    from app.services.report_generator import series_blocks
    return series_blocks(table) or [(0, len(table), "", None)]


def features(table: pd.DataFrame) -> tuple[np.ndarray, list[str], np.ndarray]:
    """(scaled feature matrix, feature keys, raw matrix). Scaled per sensor: (x - median) / (1.4826 MAD)."""
    n = len(table)
    ts = pd.to_datetime(table["Timestamp"], errors="coerce") if "Timestamp" in table.columns else pd.Series([pd.NaT] * n)
    v = _num(table, "Value")
    base = _num(table, "MovingAverage")
    cols = {
        "value": v,
        "residual": v - base,
        "abs_z": np.abs(_num(table, "ZScore")),
        "roc": _num(table, "ROC"),
        "abs_roc_z": np.abs(_num(table, "ROC_ZScore")),
        "gap": _num(table, "TimeGap_min"),
    }
    hours = (ts.dt.hour + ts.dt.minute / 60.0).to_numpy(float)
    cols["hour_sin"] = np.sin(2 * np.pi * hours / 24.0)
    cols["hour_cos"] = np.cos(2 * np.pi * hours / 24.0)
    cols["weekday"] = ts.dt.weekday.to_numpy(float)
    ref = (getattr(table, "attrs", {}) or {}).get("reference") or {}
    vals = ref.get("values") if isinstance(ref, dict) else None
    if vals is not None and len(vals) == n:
        cols["outside"] = pd.to_numeric(pd.Series(list(vals)), errors="coerce").to_numpy(float)
    keys = list(cols)
    raw = np.column_stack([cols[k] for k in keys]).astype(float)
    X = np.zeros_like(raw)
    for a, b, _, _ in _blocks(table):
        part = raw[a:b]
        med = np.nanmedian(part, axis=0) if len(part) else np.zeros(raw.shape[1])
        med = np.where(np.isfinite(med), med, 0.0)
        mad = np.nanmedian(np.abs(part - med), axis=0) * 1.4826 if len(part) else np.ones(raw.shape[1])
        sd = np.nanstd(part, axis=0) if len(part) else np.ones(raw.shape[1])
        scale = np.where(np.isfinite(mad) & (mad > 1e-9), mad, np.where(np.isfinite(sd) & (sd > 1e-9), sd, 1.0))
        X[a:b] = (part - med) / scale
    X = np.where(np.isfinite(X), X, 0.0)          # a missing feature counts as typical
    X = np.clip(X, -1e6, 1e6)
    keep = [j for j in range(X.shape[1]) if np.ptp(X[:, j]) > 1e-12]  # drop constant features (daily data: time of day)
    return X[:, keep], [keys[j] for j in keep], raw[:, keep]


# ------------------------------------------------------------------------------------- isolation forest
def _c(n) -> np.ndarray:
    """Average path length of an unsuccessful search in a binary search tree of n points."""
    n = np.asarray(n, float)
    out = np.zeros_like(n)
    big = n > 2
    out[big] = 2.0 * (np.log(n[big] - 1.0) + EULER) - 2.0 * (n[big] - 1.0) / n[big]
    out[n == 2] = 1.0
    return out


def _tree(X: np.ndarray, rng: np.random.Generator, max_depth: int):
    feat, thr, left, right, size, depth = [], [], [], [], [], []

    def node(idx: np.ndarray, d: int) -> int:
        k = len(feat)
        feat.append(-1); thr.append(0.0); left.append(-1); right.append(-1); size.append(len(idx)); depth.append(d)
        if d >= max_depth or len(idx) <= 1:
            return k
        part = X[idx]
        lo, hi = part.min(axis=0), part.max(axis=0)
        ok = np.flatnonzero(hi - lo > 1e-12)
        if not len(ok):
            return k
        j = int(rng.choice(ok))
        t = float(rng.uniform(lo[j], hi[j]))
        go_left = part[:, j] < t
        feat[k], thr[k] = j, t
        left[k] = node(idx[go_left], d + 1)
        right[k] = node(idx[~go_left], d + 1)
        return k

    node(np.arange(len(X)), 0)
    return (np.array(feat), np.array(thr), np.array(left), np.array(right),
            np.array(size, float), np.array(depth, float))


def isolation_scores(X: np.ndarray, trees: int = 100, sample: int = 256, seed: int = 42) -> np.ndarray:
    """Isolation Forest anomaly score (0-1) of every row of X."""
    n = len(X)
    if n == 0:
        return np.zeros(0)
    rng = np.random.default_rng(seed)
    psi = min(sample, n)
    max_depth = int(np.ceil(np.log2(max(psi, 2))))
    total = np.zeros(n)
    rows = np.arange(n)
    for _ in range(trees):
        sub = X[rng.choice(n, psi, replace=False)]
        feat, thr, left, right, size, depth = _tree(sub, rng, max_depth)
        at = np.zeros(n, int)
        for _d in range(max_depth + 1):
            inner = feat[at] >= 0
            if not inner.any():
                break
            i = at[inner]
            go_left = X[rows[inner], feat[i]] < thr[i]
            at[inner] = np.where(go_left, left[i], right[i])
        total += depth[at] + _c(size[at])
    cn = float(_c(np.array([psi]))[0]) or 1.0
    return np.power(2.0, -(total / trees) / cn)


# ------------------------------------------------------------------------------------------ the scores
def scores(table: pd.DataFrame, settings: Settings | None = None) -> pd.DataFrame:
    """AIAnomalyScore (0-1), AIAnomalyFlag and AIDriver (the most unusual measurement) of every reading."""
    s = settings or Settings.load()
    X, keys, _ = features(table)
    if X.shape[1] == 0:
        sc = np.zeros(len(table))
    else:
        sc = isolation_scores(X, s.trees, s.sample, s.seed)
    cut = max(float(np.quantile(sc, 1.0 - s.contamination)) if len(sc) else 1.0, s.min_score)
    flag = sc >= cut
    if X.shape[1]:
        drv = np.array([FEATURES.get(keys[j], keys[j]) for j in np.abs(X).argmax(axis=1)])
    else:
        drv = np.array([""] * len(table))
    out = pd.DataFrame({"AIAnomalyScore": np.round(sc, 4), "AIAnomalyFlag": flag, "AIDriver": drv}, index=table.index)
    out.attrs["threshold"] = round(cut, 4)
    out.attrs["features"] = sorted({FEATURES.get(k, k) for k in keys}, key=list(FEATURES.values()).index)
    return out


def _sensor_labels(table: pd.DataFrame) -> np.ndarray:
    lab = np.array([""] * len(table), dtype=object)
    for a, b, label, _ in _blocks(table):
        lab[a:b] = label or ""
    return lab


def analyze(table: pd.DataFrame | None, kind: str = "ts", settings: Settings | None = None,
            labels: list | None = None) -> dict | None:
    """Everything the report section needs. None when switched off in config.ini.
    labels: [(row count, sensor label)] for a table of several runs joined together (Summary report)."""
    s = settings or Settings.load()
    if labels and table is not None and sum(int(n) for n, _ in labels) == len(table):
        table = table.copy()
        table.attrs["series_groups"] = [{"group": str(lab), "row_count": int(n)} for n, lab in labels]
    if not s.enabled:
        return None
    unit = "sensor-day" if kind == "wl" else "reading"
    if table is None or not len(table):
        return {"error": "the report has no readings to score.", "kind": kind, "unit": unit}
    if len(table) < s.min_readings:
        return {"error": f"the report has {len(table)} {unit}s; the AI anomaly score needs at least {s.min_readings}.",
                "kind": kind, "unit": unit}
    try:
        sc = scores(table, s)
    except Exception as exc:  # noqa: BLE001 - the report is built without the section
        return {"error": str(exc) or exc.__class__.__name__, "kind": kind, "unit": unit}
    t = table.reset_index(drop=True)
    sc = sc.reset_index(drop=True)
    ai = sc["AIAnomalyFlag"].to_numpy(bool)
    state = t["State"].astype(str).to_numpy() if "State" in t.columns else np.array(["Normal"] * len(t))
    rule = _flag(t, "ExtremeFlag") | _flag(t, "ConfirmedShiftFlag") | _flag(t, "AbnormalChangeFlag") | (state != "Normal")
    ts = pd.to_datetime(t["Timestamp"], errors="coerce") if "Timestamp" in t.columns else pd.Series([pd.NaT] * len(t))
    labels = _sensor_labels(t)
    multi = len(set(labels)) > 1 or any(labels)
    v, z = _num(t, "Value"), _num(t, "ZScore")
    order = np.argsort(-sc["AIAnomalyScore"].to_numpy(), kind="stable")

    def row(i):
        return {"time": ts.iloc[i], "sensor": labels[i], "value": v[i], "score": float(sc["AIAnomalyScore"].iat[i]),
                "z": z[i], "state": state[i], "rule": bool(rule[i]), "driver": sc["AIDriver"].iat[i]}

    flagged = [row(i) for i in order if ai[i]]
    by_sensor = []
    if multi:
        for a, b, label, _ in _blocks(t):
            f = ai[a:b]
            if b > a:
                by_sensor.append({"sensor": label, "readings": b - a, "flagged": int(f.sum()),
                                  "max": float(sc["AIAnomalyScore"].iloc[a:b].max()),
                                  "mean": float(sc["AIAnomalyScore"].iloc[a:b].mean())})
        by_sensor.sort(key=lambda r: (-r["flagged"], -r["max"]))
    drivers = pd.Series([r["driver"] for r in flagged]).value_counts() if flagged else pd.Series(dtype=int)
    return {
        "kind": kind, "unit": unit, "n": int(len(t)), "flagged": int(ai.sum()),
        "share": float(ai.mean()) if len(t) else 0.0, "threshold": float(sc.attrs.get("threshold", s.min_score)),
        "both": int((ai & rule).sum()), "ai_only": int((ai & ~rule).sum()), "rules_only": int((~ai & rule).sum()),
        "rules": int(rule.sum()), "mean": float(sc["AIAnomalyScore"].mean()), "max": float(sc["AIAnomalyScore"].max()),
        "features": sc.attrs.get("features", []), "flagged_rows": flagged, "top": [row(i) for i in order[:10]],
        "by_sensor": by_sensor, "drivers": [(k, int(c)) for k, c in drivers.items()],
        "settings": {"trees": s.trees, "sample": s.sample, "contamination": s.contamination,
                     "min_score": s.min_score, "seed": s.seed},
        "_chart": {"time": ts.to_numpy(), "score": sc["AIAnomalyScore"].to_numpy(), "flag": ai},
    }


def wanted(data: dict | None) -> bool:
    """The page's "AI anomaly score" checkbox (ai_score in the analyze payload; missing = on) and config.ini."""
    v = str((data or {}).get("ai_score", "1")).strip().lower()
    return v not in ("0", "false", "no", "off") and Settings.load().enabled


PAGE_MAX_ROWS = 1_000_000      # larger results are not scored on the page (the reports still are)


def page_scores(data: dict | None, table: pd.DataFrame) -> tuple[pd.DataFrame | None, dict | None]:
    """(scores, info) for the results page: AIAnomalyScore / AIAnomalyFlag per row, and the counts
    for the summary. (None, None) when switched off; (None, {"error"}) when it cannot be worked out."""
    if not wanted(data):
        return None, None
    s = Settings.load()
    if table is None or len(table) < s.min_readings:
        return None, {"error": f"needs at least {s.min_readings} readings"}
    if len(table) > PAGE_MAX_ROWS:
        return None, {"error": f"more than {PAGE_MAX_ROWS:,} readings: see the reports"}
    try:
        sc = scores(table, s)
    except Exception as exc:  # noqa: BLE001 - the page works without it
        return None, {"error": str(exc) or exc.__class__.__name__}
    return sc, {"n": int(len(sc)), "flagged": int(sc["AIAnomalyFlag"].sum()), "threshold": sc.attrs.get("threshold")}


def add_to_rows(rows: list, sc: pd.DataFrame | None, a: int = 0) -> list:
    """Adds AIAnomalyScore / AIAnomalyFlag to the page's rows (rows[i] = table row a + i)."""
    if sc is None:
        return rows
    v = sc["AIAnomalyScore"].to_numpy()
    f = sc["AIAnomalyFlag"].to_numpy()
    for i, r in enumerate(rows):
        r["AIAnomalyScore"] = float(v[a + i])
        r["AIAnomalyFlag"] = bool(f[a + i])
    return rows


def _kind(data: dict) -> str:
    from app.services import cost_savings as cs
    return cs.kind_of(str(data.get("value_column") or ""))


def for_analysis(data: dict, table=None) -> dict | None:
    if not wanted(data):
        return None
    return analyze(table, _kind(data or {}))


def for_results(raw, value_column: str = "Value", data: dict | None = None) -> dict | None:
    from app.services import cost_savings as cs
    if not wanted(data):
        return None
    return analyze(raw, cs.kind_of(value_column or ""))


def for_run(run_id: int, start=None, end=None, table=None, value_column: str | None = None) -> dict | None:
    try:
        from app.services import cost_savings as cs
        from app.services import history_reader as hr
        if table is None:
            table = hr.load_table(run_id, start, end)
        vc = value_column if value_column is not None else (hr.run_info(run_id).get("ValueColumn") or "")
        kind = cs.kind_of(str(vc))
    except Exception as exc:  # noqa: BLE001
        return {"error": str(exc) or exc.__class__.__name__, "kind": "ts", "unit": "reading"}
    return analyze(table, kind)


# ----------------------------------------------------------------------------------------- report text
def _fmt(x, d=2) -> str:
    try:
        x = float(x)
    except (TypeError, ValueError):
        return "-"
    return "-" if not np.isfinite(x) else f"{x:,.{d}f}"


def _time(t) -> str:
    try:
        return "" if pd.isna(t) else pd.Timestamp(t).strftime("%Y-%m-%d %H:%M")
    except Exception:  # noqa: BLE001
        return str(t)


def lead(res: dict) -> str:
    u = res["unit"]
    if not res["flagged"]:
        return (f"The AI model scored all {res['n']:,} {u}s of this report and found none that stands out from the rest "
                f"(highest score {res['max']:.2f}; a {u} is flagged at {res['threshold']:.2f} or more).")
    return (f"The AI model scored all {res['n']:,} {u}s of this report from 0 (ordinary) to 1 (very unusual) and flagged "
            f"{res['flagged']:,} ({res['share']:.1%}) with a score of {res['threshold']:.2f} or more. "
            f"{res['both']:,} of them {'was' if res['both'] == 1 else 'were'} also flagged by the rules of this report, and "
            f"{res['ai_only']:,} {'was' if res['ai_only'] == 1 else 'were'} found by the AI model only"
            + (": unusual combinations of measurements that no single rule catches." if res["ai_only"] else "."))


def key_figures(res: dict) -> list[tuple[str, str]]:
    u = res["unit"]
    return [
        (f"{u.capitalize()}s scored", f"{res['n']:,}"),
        (f"{u.capitalize()}s flagged by the AI model", f"{res['flagged']:,} ({res['share']:.1%})"),
        ("Flag threshold (score)", f"{res['threshold']:.2f}"),
        ("Average score / highest score", f"{res['mean']:.2f} / {res['max']:.2f}"),
        (f"{u.capitalize()}s flagged by the rules (not Normal)", f"{res['rules']:,}"),
        ("Flagged by both", f"{res['both']:,}"),
        ("Flagged by the AI model only", f"{res['ai_only']:,}"),
        ("Flagged by the rules only", f"{res['rules_only']:,}"),
    ]


def top_table(res: dict, n: int = 10) -> tuple[list, list]:
    rows = res["flagged_rows"][:n] or res["top"][:n]
    multi = any(r["sensor"] for r in rows)
    head = (["Time"] + (["Sensor"] if multi else []) + ["Value", "AI score", "Z-score", "Rule state", "Main driver"])
    out = []
    for r in rows:
        out.append([_time(r["time"])] + ([r["sensor"]] if multi else [])
                   + [_fmt(r["value"]), f"{r['score']:.2f}", _fmt(r["z"]), r["state"], r["driver"]])
    return head, out


def method_lines(res: dict) -> list[str]:
    s = res["settings"]
    feats = ", ".join(res.get("features") or []) or "the reading's value"
    return [
        "Model: Isolation Forest, an unsupervised machine-learning method. It needs no labelled examples; it learns what "
        "is ordinary from this report's own data.",
        f"What it looks at, together for each {res['unit']}: {feats}. Each measurement is compared with the same sensor's "
        "usual level (median), so one model serves every sensor.",
        f"How it scores: {s['trees']} random trees each split a sample of {s['sample']} {res['unit']}s at random until every "
        f"{res['unit']} stands alone. Unusual {res['unit']}s are isolated after a few splits; ordinary ones take many. "
        "The score is 2 to the power of minus the average number of splits divided by its expected value: near 1 = very "
        "unusual, 0.5 or less = ordinary.",
        f"Flag: the highest {s['contamination']:.1%} of scores, and only at a score of {s['min_score']:.2f} or more. "
        "Main driver = the measurement furthest from the sensor's usual level.",
        f"The same data always gives the same scores (fixed seed {s['seed']}). Settings: config.ini [ai_anomaly].",
    ]


NOTE = ("The AI anomaly score adds a second opinion to the rules of this report; it does not replace them. A high score "
        "means \"unlike the rest of this data\", not necessarily a fault: check the flagged readings, especially those "
        "found by the AI model only. The score is relative to the data of this report, so the same reading can score "
        "differently in a report over another period or other sensors.")


def chart_png(res: dict) -> bytes | None:
    ch = res.get("_chart") or {}
    t, s, f = ch.get("time"), ch.get("score"), ch.get("flag")
    if t is None or s is None or not len(s):
        return None
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.dates as mdates
    import matplotlib.pyplot as plt
    tt = pd.to_datetime(pd.Series(t), errors="coerce")
    ok = tt.notna().to_numpy()
    if not ok.any():
        return None
    fig, ax = plt.subplots(figsize=(8.6, 3.2), dpi=150)
    x, y, fl = tt[ok].to_numpy(), np.asarray(s)[ok], np.asarray(f)[ok]
    ax.scatter(x[~fl], y[~fl], s=4 if len(y) > 2000 else 9, color="#94a3b8", alpha=0.55, linewidths=0,
               label=f"{res['unit'].capitalize()}s")
    if fl.any():
        ax.scatter(x[fl], y[fl], s=16, color="#b91c1c", linewidths=0, label="Flagged by the AI model", zorder=3)
    ax.axhline(res["threshold"], color="#1d4ed8", lw=1, ls="--", label=f"Flag threshold {res['threshold']:.2f}")
    ax.set_ylim(0.3, 1.0)
    ax.set_ylabel("AI anomaly score")
    ax.set_title("AI anomaly score of every " + res["unit"], fontsize=10, color="#1F3B57", loc="left")
    ax.grid(axis="y", color="#e5e7eb", lw=0.6)
    for sp in ("top", "right"):
        ax.spines[sp].set_visible(False)
    ax.xaxis.set_major_formatter(mdates.ConciseDateFormatter(mdates.AutoDateLocator()))
    ax.legend(loc="lower right", bbox_to_anchor=(1.0, 1.0), fontsize=7, frameon=False, ncol=3, borderaxespad=0.2)
    fig.tight_layout()
    buf = io.BytesIO()
    fig.savefig(buf, format="png")
    plt.close(fig)
    return buf.getvalue()


# ------------------------------------------------------------------------------------------ Word, Excel
def add_to_docx(blob: bytes, res: dict | None) -> bytes:
    """The Word report with the AI anomaly score section at the end (after the last section, no new page)."""
    if not res:
        return blob
    from docx import Document
    from docx.shared import Inches

    from app.services.cost_report import MUTED, _h, _p, _table
    from app.services.cost_section import _take_closing, _trim_end
    doc = Document(io.BytesIO(blob))
    _trim_end(doc)
    closing = _take_closing(doc)
    _h(doc, TITLE, 1)
    if res.get("error"):
        _p(doc, f"The AI anomaly score could not be calculated for this report: {res['error']}", 10, MUTED, italic=True)
    else:
        _p(doc, lead(res))
        _table(doc, ["Key figure", "Value"], key_figures(res), [3.4, 2.2], align_right=(1,))
        try:
            png = chart_png(res)
            if png:
                doc.add_picture(io.BytesIO(png), width=Inches(6.4))
        except Exception:  # noqa: BLE001 - the tables carry the same facts
            pass
        head, rows = top_table(res)
        if rows:
            _h(doc, ("Most unusual " + res["unit"] + "s") if res["flagged"] else ("Highest scores (none flagged)"), 2)
            multi = "Sensor" in head
            widths = [1.15, 1.45, 0.7, 0.6, 0.6, 1.0, 1.2] if multi else [1.3, 0.8, 0.7, 0.7, 1.4, 1.6]
            _table(doc, head, rows, widths, align_right=tuple(range(2 if multi else 1, 5 if multi else 4)))
        if res["by_sensor"] and res["flagged"]:
            _h(doc, "Sensors with the most AI flags", 2)
            _table(doc, ["Sensor", res["unit"].capitalize() + "s", "Flagged", "Highest score", "Average score"],
                   [[r["sensor"], f"{r['readings']:,}", f"{r['flagged']:,}", f"{r['max']:.2f}", f"{r['mean']:.2f}"]
                    for r in res["by_sensor"][:10]], [2.6, 0.9, 0.8, 0.9, 0.9], align_right=(1, 2, 3, 4))
        _h(doc, "How the AI anomaly score works", 2)
        for ln in method_lines(res):
            try:
                doc.add_paragraph(ln, style="List Bullet")
            except KeyError:
                _p(doc, "- " + ln, 10)
        _p(doc, NOTE, 9, MUTED, italic=True)
    if closing is not None:                 # "Generated ... by ..." stays the report's last line
        from docx.oxml.ns import qn
        body = doc.element.body
        sect = body.find(qn("w:sectPr"))
        if sect is not None:
            sect.addprevious(closing)
        else:
            body.append(closing)
    out = io.BytesIO()
    doc.save(out)
    return out.getvalue()


def add_sheet(wb, res: dict | None, index: int | None = None):
    """An "AI anomaly score" sheet: the summary, then every flagged reading (call before the workbook is saved)."""
    if not res:
        return None
    from openpyxl.styles import Alignment, Font, PatternFill
    ws = wb.create_sheet(TITLE, index if index is not None and index <= len(wb.sheetnames) else None)
    head_fill = PatternFill("solid", fgColor="1F3B57")
    white = Font(bold=True, color="FFFFFF")
    wrap = Alignment(wrap_text=True, vertical="top")
    for col, w in zip("ABCDEFGH", (22, 30, 12, 11, 11, 22, 28, 12)):
        ws.column_dimensions[col].width = w
    ws["A1"] = TITLE
    ws["A1"].font = Font(bold=True, size=14, color="1F3B57")
    r = 3
    if res.get("error"):
        ws.cell(r, 1, f"The AI anomaly score could not be calculated for this report: {res['error']}").alignment = wrap
        return ws
    ws.cell(r, 1, lead(res)).alignment = wrap
    ws.merge_cells(start_row=r, start_column=1, end_row=r, end_column=7)
    ws.row_dimensions[r].height = 48
    r += 2

    def table(header, rows):
        nonlocal r
        for j, h in enumerate(header, 1):
            c = ws.cell(r, j, h)
            c.fill, c.font = head_fill, white
        for row in rows:
            r += 1
            for j, v in enumerate(row, 1):
                ws.cell(r, j, v).alignment = wrap
        r += 2

    table(["Key figure", "Value"], key_figures(res))
    if res["by_sensor"]:
        ws.cell(r, 1, "By sensor").font = Font(bold=True, color="1F3B57")
        r += 1
        table(["Sensor", res["unit"].capitalize() + "s", "Flagged", "Highest score", "Average score"],
              [[x["sensor"], x["readings"], x["flagged"], round(x["max"], 4), round(x["mean"], 4)] for x in res["by_sensor"]])
    rows = res["flagged_rows"][:5000] or res["top"]
    ws.cell(r, 1, ("Flagged " + res["unit"] + "s, highest score first") if res["flagged_rows"]
            else "Highest scores (none flagged)").font = Font(bold=True, color="1F3B57")
    r += 1
    table(["Time", "Sensor", "Value", "AI score", "Z-score", "Rule state", "Main driver", "Also a rule flag"],
          [[_time(x["time"]), x["sensor"], None if not np.isfinite(x["value"]) else float(x["value"]), round(x["score"], 4),
            None if not np.isfinite(x["z"]) else round(float(x["z"]), 3), x["state"], x["driver"],
            "Yes" if x["rule"] else "No"] for x in rows])
    ws.cell(r, 1, "How the AI anomaly score works").font = Font(bold=True, color="1F3B57")
    for ln in method_lines(res) + [NOTE]:
        r += 1
        ws.cell(r, 1, ln).alignment = wrap
        ws.merge_cells(start_row=r, start_column=1, end_row=r, end_column=7)
        ws.row_dimensions[r].height = 32
    return ws


def summary_row(res: dict | None) -> dict:
    """Short form for the Analytics TS & WL Summary report (JSON-safe)."""
    if not res:
        return {}
    if res.get("error"):
        return {"error": res["error"], "unit": res.get("unit", "reading")}
    head, rows = top_table(res, 5)
    return {k: res[k] for k in ("unit", "n", "flagged", "share", "threshold", "both", "ai_only", "rules_only", "max")} | {
        "lead": lead(res), "top_head": head, "top": rows}
