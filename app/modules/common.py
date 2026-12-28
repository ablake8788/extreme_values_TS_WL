"""Shared by the add-on modules: read the analyzed file as one table per sensor, store report files.

    load(data)          -> Loaded: the readings of the current analysis (same payload as /api/analyze:
                           token, sheet, value_column, timestamp_column, filters, date_from, date_to),
                           split per sensor, with the outside temperature and Day/Night when the file has them
    store_files(...)    -> report rows for the page (Open / Download / Email), as the other reports
"""
from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
import pandas as pd

from app.services import data_loader as dl
from app.services.data_loader import DataLoadError

WL_COLUMNS = ("Leak minutes", "Leak incidents", "Longest leak (min)", "Open leaks")


@dataclass
class Sensor:
    key: str                     # unique key of the sensor within the file
    label: str                   # "La-Z-Boy Pickerington · AHU1 temperature · 18367E9"
    site: str
    group: str                   # sensor category / sensor group (floor)
    name: str                    # sensor name / location
    sensor_id: str
    value_column: str
    frame: pd.DataFrame          # ts, value, outside (float or NaN), night (bool or NaN); sorted by ts


@dataclass
class Loaded:
    kind: str                    # "ts" | "wl"
    filename: str
    file_sha256: str
    units: str                   # "F" | "C" | ""
    value_columns: list
    sensors: list = field(default_factory=list)
    raw: pd.DataFrame | None = None      # WL: the filtered file (all leak columns), for the water-risk record
    period_start: str = ""
    period_end: str = ""
    customer: str = ""
    address: str = ""


def kind_of(value_column) -> str:
    first = str(value_column[0] if isinstance(value_column, (list, tuple)) and value_column else value_column or "")
    return "wl" if first.split(dl.MULTI_SEP)[0].strip() in WL_COLUMNS else "ts"


def units_of(column: str) -> str:
    c = str(column).lower()
    if "fahrenheit" in c or "°f" in c or "[f]" in c or "(f)" in c:
        return "F"
    if "celsius" in c or "°c" in c or "[c]" in c or "(c)" in c:
        return "C"
    return ""


def _col(df: pd.DataFrame, *names) -> str | None:
    want = {dl._norm(n) for n in names}
    return next((c for c in df.columns if dl._norm(c) in want), None)


def _text(v) -> str:
    if v is None or (isinstance(v, float) and np.isnan(v)):
        return ""
    return str(v).strip()


def _short_id(s: str) -> str:
    return s.split("-")[0][:8] if len(s) > 12 else s


def _file_hash(path) -> str:
    h = hashlib.sha256()
    try:
        with open(path, "rb") as f:
            for chunk in iter(lambda: f.read(1 << 20), b""):
                h.update(chunk)
        return h.hexdigest()
    except OSError:
        return ""


def load(data: dict, max_sensors: int = 400) -> Loaded:
    """The readings of the current analysis, one Sensor per sensor (or site + category when the
    file has no sensor ID). Raises DataLoadError with a message for the page."""
    from app.routes import api
    path = api._resolve_path(str(data.get("token") or ""))
    if not path:
        raise DataLoadError("Unknown or expired upload. Please upload the file again.")
    sheet = data.get("sheet") or ""
    df = dl.read_sheet(str(path), sheet) if sheet else dl.read_table(str(path))
    m = dl._filter_mask(df, data.get("filters") or None)
    if m is not None:
        df = df[m]
    ts = pd.to_datetime(dl._resolve_timestamps(df, data.get("timestamp_column") or None), errors="coerce")
    df = df.assign(__ts=ts.values)
    df = df[df["__ts"].notna()]
    if data.get("date_from"):
        df = df[df["__ts"] >= pd.Timestamp(data["date_from"])]
    if data.get("date_to"):
        df = df[df["__ts"] < pd.Timestamp(data["date_to"]) + pd.Timedelta(days=1)]
    if df.empty:
        raise DataLoadError("No readings for the chosen filters and dates.")

    cols = dl.value_columns(df, data.get("value_column"))
    missing = [c for c in cols if c not in df.columns]
    if not cols or missing:
        raise DataLoadError(f"Value column '{(missing or [data.get('value_column')])[0]}' not found.")
    kind = kind_of(cols)
    outside = dl.reference_column(df, cols[0])
    dn = _col(df, "Day/Night", "DayNight")
    site_c = _col(df, "Site", "SiteName")
    group_c = _col(df, "SensorCategory", "Sensor group", "SensorGroup")
    name_c = _col(df, "Sensor location", "SensorLocation", "Sensor name", "SensorName", "Location")
    id_c = next((c for c in df.columns if dl._norm(c) == "sensorid"), None)
    keys = [c for c in (site_c, group_c, name_c, id_c) if c]

    out = Loaded(kind=kind, filename=api._original_name(data, Path(str(path)).name), file_sha256=_file_hash(path),
                 units=units_of(cols[0]), value_columns=cols,
                 period_start=str(df["__ts"].min())[:19], period_end=str(df["__ts"].max())[:19])
    cust_c, addr_c = _col(df, "Customer", "CustomerName"), _col(df, "Address")
    if cust_c:
        out.customer = ", ".join(sorted({_text(v) for v in df[cust_c].dropna().unique()} - {""}))[:200]
    if addr_c:
        out.address = "; ".join(sorted({_text(v) for v in df[addr_c].dropna().unique()} - {""}))[:300]
    if kind == "wl":
        out.raw = df

    grouped = df.groupby(keys, dropna=False, sort=False) if keys else [((), df)]
    for gk, part in grouped:
        gk = gk if isinstance(gk, tuple) else (gk,)
        vals = dict(zip(keys, gk))
        site = _text(vals.get(site_c)) if site_c else ""
        group = _text(vals.get(group_c)) if group_c else ""
        name = _text(vals.get(name_c)) if name_c else ""
        sid = _text(vals.get(id_c)) if id_c else ""
        for col in cols:
            f = pd.DataFrame({"ts": part["__ts"].values,
                              "value": pd.to_numeric(part[col], errors="coerce").values})
            f["outside"] = pd.to_numeric(part[outside], errors="coerce").values if outside else np.nan
            if dn:
                f["night"] = part[dn].astype(str).str.strip().str.lower().str.startswith("n").values
            else:
                f["night"] = np.nan
            f = f[f["value"].notna()].sort_values("ts").reset_index(drop=True)
            if f.empty:
                continue
            short_name = re.sub(r"\s*\(channel \d+\)\s*$", "", name)
            bits = [b for b in (site, group, short_name) if b]
            if sid and kind == "ts":
                bits.append(_short_id(sid))
            if len(cols) > 1:
                bits.append(col)
            label = " · ".join(dict.fromkeys(bits)) or col
            out.sensors.append(Sensor(key=f"{site}|{group}|{name}|{sid}|{col}", label=label, site=site, group=group,
                                      name=name, sensor_id=sid, value_column=col, frame=f))
            if len(out.sensors) >= max_sensors:
                break
        if len(out.sensors) >= max_sensors:
            break
    if not out.sensors:
        raise DataLoadError("No numeric readings in the chosen value column.")
    return out


# ------------------------------------------------------------------------------------ report files
def store_files(files: list, facts: dict, note: str, charts: list | None = None) -> dict:
    """files: [(name, bytes)] -> {"reports": [{token, filename, size, saved_to, kind}], ...} as the
    cost report answers, so the page can Open / Download / Email them (served by /api/ai-report/...)."""
    from app.ai_settings import load_ai_settings
    from app.routes import ai_report as ar
    s = load_ai_settings()
    reports = []
    for name, blob in files:
        saved = ar._save_copy(s.output_folder, name, blob) if ar._mode() == "local" else ""
        token = ar._store(blob, name)
        try:
            ar._keep_snapshot(token, facts, {"content": None, "source": "built-in", "model": "",
                                             "removed_sentences": [], "note": note}, "", "", "all")
        except Exception:  # noqa: BLE001 - only needed for Save to history
            pass
        reports.append({"token": token, "filename": name, "size": len(blob), "saved_to": saved,
                        "kind": Path(name).suffix.lstrip(".")})
    if charts:                                            # the interactive view of the Word report
        from app.services import interactive_view as iv
        iv.attach_reports(reports, charts)
    return {"reports": reports, "can_open": ar._can_open(),
            "folder": str(s.output_folder) if (ar._mode() == "local" and s.output_folder) else ""}


def base_name(data: dict, loaded: Loaded, tag: str) -> str:
    from app.routes import ai_report as ar
    return f"{ar.file_base(data.get('file_base') or loaded.filename)}_{tag}_{ar.period_tag(loaded.period_start, loaded.period_end)}"


def safe(fn):
    """Route wrapper: DataLoadError / bad input -> 400, anything else -> 500 with a short message;
    a module never breaks the page."""
    from functools import wraps
    from flask import jsonify

    @wraps(fn)
    def run(*a, **kw):
        try:
            return fn(*a, **kw)
        except (DataLoadError, ValueError, KeyError, TypeError) as exc:
            return jsonify({"error": str(exc)}), 400
        except Exception as exc:  # noqa: BLE001
            return jsonify({"error": f"The module could not finish: {exc}"}), 500
    return run


def json_safe(obj):
    if isinstance(obj, dict):
        return {str(k): json_safe(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [json_safe(v) for v in obj]
    if isinstance(obj, (np.floating, float)):
        f = float(obj)
        return None if (np.isnan(f) or np.isinf(f)) else f
    if isinstance(obj, np.integer):
        return int(obj)
    if isinstance(obj, (np.bool_,)):
        return bool(obj)
    if isinstance(obj, (pd.Timestamp,)):
        return str(obj)[:19]
    return obj


# ------------------------------------------------------------------------------------ Word helpers
def new_docx(title: str, subtitle: str):
    from docx import Document
    from docx.shared import Pt, RGBColor
    doc = Document()
    st = doc.styles["Normal"]
    st.font.name = "Calibri"
    st.font.size = Pt(11)
    h = doc.add_heading(title, level=0)
    for r in h.runs:
        r.font.color.rgb = RGBColor(0x1F, 0x2A, 0x33)
    p = doc.add_paragraph(subtitle)
    p.runs[0].italic = True
    return doc


def add_table(doc, header: list, rows: list, widths: list | None = None):
    from docx.shared import Pt, Inches
    t = doc.add_table(rows=1, cols=len(header))
    t.style = "Light Grid Accent 1"
    for i, h in enumerate(header):
        c = t.rows[0].cells[i]
        c.text = str(h)
        for r in c.paragraphs[0].runs:
            r.bold = True
            r.font.size = Pt(9.5)
    for row in rows:
        cells = t.add_row().cells
        for i, v in enumerate(row):
            cells[i].text = "" if v is None else str(v)
            for r in cells[i].paragraphs[0].runs:
                r.font.size = Pt(9.5)
    if widths:
        t.autofit = False
        for row in t.rows:
            for i, w in enumerate(widths):
                row.cells[i].width = Inches(w)
    return t


def docx_bytes(doc) -> bytes:
    import io
    b = io.BytesIO()
    doc.save(b)
    return b.getvalue()


def money(v) -> str:
    v = float(v or 0)
    return f"${v:,.0f}" if abs(v) >= 100 else f"${v:,.2f}"


def xlsx_bytes(sheets: list) -> bytes:
    """sheets: [(name, header, rows)] -> a workbook with a bold, frozen header and sensible widths."""
    import io
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill
    wb = Workbook()
    wb.remove(wb.active)
    for name, header, rows in sheets:
        ws = wb.create_sheet(name[:31])
        ws.append(list(header))
        for c in ws[1]:
            c.font = Font(bold=True, color="FFFFFF")
            c.fill = PatternFill("solid", fgColor="1F4E79")
        for r in rows:
            ws.append([json_safe(v) for v in r])
        ws.freeze_panes = "A2"
        for i, h in enumerate(header, start=1):
            longest = max([len(str(h))] + [len(str(r[i - 1])) for r in rows[:300] if i - 1 < len(r)])
            ws.column_dimensions[ws.cell(1, i).column_letter].width = min(60, max(10, longest + 2))
    b = io.BytesIO()
    wb.save(b)
    return b.getvalue()
