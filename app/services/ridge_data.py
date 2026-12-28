"""Data for the interactive 3D ridge chart of the Generated report (static/js/ridge3d.js).

    build(table, extras, keep, value_label) -> {"units", "value_label", "bucket", "days": [...],
        "lanes": [{"label", "site", "sensor", "color", "avg", "min", "max", "ext", "readings", "extremes"}],
        "outside": [...] | None, "note"}

One ridge (lane) per sensor: by SensorID when the file has one (the info columns the loader keeps
next to the readings), else by the analysis' own series (site / sensor group), else one lane.
Readings are put in buckets - hours for up to 7 days, days up to 400 days, else weeks - with the
average, lowest and highest value and the number of extreme readings of each bucket. At most
MAX_LANES lanes: the ones with the most extreme readings (the note says so).
"""
from __future__ import annotations

import math

import numpy as np
import pandas as pd

MAX_LANES = 12
COLORS = ["#2f6fed", "#e8590c", "#7048e8", "#0ca678", "#d6336c", "#1098ad", "#f59f00", "#5c7cfa",
          "#c2255c", "#37b24d", "#845ef7", "#fd7e14"]
ID_COLS = ("SensorID", "Sensor ID", "Sensor name", "SensorName")
NAME_COLS = ("Site", "SensorCategory", "Sensor group", "Sensor location", "Sensor name")


def _r(x, n=3):
    try:
        x = float(x)
    except (TypeError, ValueError):
        return None
    return None if not math.isfinite(x) else round(x, n)


def _units(label: str) -> str:
    s = str(label).lower()
    return "°F" if "fahrenheit" in s else "°C" if "celsius" in s else ""


def _short(s: str, n: int = 8) -> str:
    s = str(s or "")
    return s.split("-")[0][:n] if len(s) > 12 else s


def from_loaded(loaded) -> dict | None:
    """The same chart from readings only (modules/common.load: no extreme flags), for reports made
    without the analysis table (Diagnostic modules, cost report)."""
    if not loaded or not loaded.sensors:
        return None
    parts, ids, sites, cats = [], [], [], []
    for s in loaded.sensors:
        f = s.frame
        parts.append(pd.DataFrame({"Timestamp": f["ts"].values, "Value": f["value"].values, "ExtremeFlag": False}))
        ids += [s.sensor_id or s.label] * len(f)
        sites += [s.site] * len(f)
        cats += [s.group] * len(f)
    t = pd.concat(parts, ignore_index=True)
    out = [x for x in loaded.sensors if x.frame["outside"].notna().any()]
    if out:
        t.attrs["reference"] = {"label": "Outside temperature",
                                "values": list(pd.concat([x.frame["outside"] for x in loaded.sensors], ignore_index=True))}
    return build(t, {"SensorID": ids, "Site": sites, "SensorCategory": cats}, None,
                 loaded.value_columns[0] if loaded.value_columns else "Value")


def build(table: pd.DataFrame, extras: dict | None = None, keep=None, value_label: str = "Value") -> dict | None:
    if table is None or table.empty or "Timestamp" not in table.columns:
        return None
    t = pd.DataFrame({"ts": pd.to_datetime(table["Timestamp"], errors="coerce"),
                      "v": pd.to_numeric(table["Value"], errors="coerce")})
    flag = table["ExtremeFlag"] if "ExtremeFlag" in table.columns else pd.Series(False, index=table.index)
    if isinstance(flag, pd.DataFrame):
        flag = flag.iloc[:, 0]
    t["x"] = flag.fillna(False).astype(bool).to_numpy()
    ref = (getattr(table, "attrs", {}) or {}).get("reference") or {}
    if ref and len(ref.get("values") or []) == len(t):
        t["o"] = pd.to_numeric(pd.Series(ref["values"], dtype="object"), errors="coerce").to_numpy()
    else:
        t["o"] = np.nan

    # ---- lanes: SensorID (+ site) from the info columns, else the analysis series, else one
    lane_key = None
    ex = {}
    if extras:
        n_all = len(next(iter(extras.values()))) if extras else 0
        if keep is not None and n_all == len(keep) and int(np.sum(keep)) == len(t):
            kp = np.asarray(keep, bool)
            ex = {c: [x for x, k in zip(v, kp) if k] for c, v in extras.items() if len(v) == len(kp)}
        else:
            ex = {c: v for c, v in extras.items() if len(v) == len(t)}
    if not ex:                                   # a saved results file keeps its info columns in the table
        ex = {c: list(table[c].astype(str)) for c in (*ID_COLS, "Site", "SensorCategory") if c in table.columns}
    idc = next((c for c in ID_COLS if c in ex), None)
    sitec = "Site" if "Site" in ex else None
    if idc:
        t["lane"] = [str(a) for a in ex[idc]]
        if sitec:
            t["site"] = [str(a) for a in ex[sitec]]
        if "SensorCategory" in ex:
            t["cat"] = [str(a) for a in ex["SensorCategory"]]
        lane_key = idc
    else:
        from app.services.report_generator import series_blocks
        blocks = series_blocks(table)
        if len(blocks) > 1:
            lab = np.empty(len(t), dtype=object)
            for a, b, label, _ in blocks:
                lab[a:b] = label
            t["lane"] = lab
        else:
            t["lane"] = str(value_label)
    if "site" not in t.columns:
        t["site"] = ""
    if "cat" not in t.columns:
        t["cat"] = ""
    t = t[t["ts"].notna() & t["v"].notna()]
    if t.empty:
        return None

    span_days = (t["ts"].max() - t["ts"].min()).total_seconds() / 86400
    freq, bucket = ("h", "hour") if span_days <= 7 else ("D", "day") if span_days <= 400 else ("W-MON", "week")
    t["b"] = t["ts"].dt.floor("h") if freq == "h" else t["ts"].dt.normalize() if freq == "D" \
        else t["ts"].dt.to_period("W-MON").dt.start_time
    days = pd.date_range(t["b"].min(), t["b"].max(), freq="h" if freq == "h" else "D" if freq == "D" else "7D")

    lanes = []
    for key, g in t.groupby("lane", sort=False):
        agg = g.groupby("b").agg(avg=("v", "mean"), mn=("v", "min"), mx=("v", "max"), ext=("x", "sum")).reindex(days)
        site = next((s for s in g["site"].unique() if s and s != "nan"), "")
        cat = next((c for c in g["cat"].unique() if c and c != "nan"), "")
        label = (f"{site} · {_short(key)}" if site else _short(key, 40)) if lane_key else key
        lanes.append({"label": label, "site": site, "sensor": key if lane_key else "", "category": cat,
                      "avg": [_r(v) for v in agg["avg"]], "min": [_r(v) for v in agg["mn"]],
                      "max": [_r(v) for v in agg["mx"]],
                      "ext": [int(v) if pd.notna(v) else 0 for v in agg["ext"]],
                      "readings": int(len(g)), "extremes": int(g["x"].sum()),
                      "mean": _r(g["v"].mean()), "low": _r(g["v"].min()), "high": _r(g["v"].max())})
    note = ""
    if len(lanes) > MAX_LANES:
        order = sorted(range(len(lanes)), key=lambda k: (lanes[k]["extremes"], lanes[k]["high"] or 0), reverse=True)
        keep_k = sorted(order[:MAX_LANES])
        note = (f"The {MAX_LANES} of {len(lanes):,} sensors with the most extreme readings are drawn; "
                "choose one sensor or group to see the others.")
        lanes = [lanes[k] for k in keep_k]
    for k, ln in enumerate(lanes):
        ln["color"] = COLORS[k % len(COLORS)]
    outside = None
    if t["o"].notna().sum() > 0:
        o = t.groupby("b")["o"].mean().reindex(days)
        outside = [_r(v, 2) for v in o]
    fmt = "%Y-%m-%d %H:00" if freq == "h" else "%Y-%m-%d"
    return {"units": _units(value_label), "value_label": str(value_label), "bucket": bucket,
            "days": [d.strftime(fmt) for d in days], "lanes": lanes, "outside": outside,
            "outside_label": str(ref.get("label") or "Outside temperature") if outside else "", "note": note,
            "readings": int(len(t)), "extremes": int(t["x"].sum())}
