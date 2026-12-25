"""
json_upload.py - "Upload file" with a .json file: turns it into the same CSV an Excel or CSV
upload becomes, so every step after the upload is unchanged.

Files that can be read
  1. an answer of the API (upstream/api_contract.md): {"metadata": [...], "readings": [...]} for TS,
     {"metadata": [...], "incidents": [...]} for WL - the same reader as step 1 "API";
  2. a plain list of rows, [{"DateTime": "...", "Temperature": 71.2}, ...], or that list inside an
     object ({"data": [...]}): read like a CSV with those columns.
"""
from __future__ import annotations

import json
import os
import re
from pathlib import Path

import pandas as pd

from app.config import Config, _ini
from app.services.data_loader import DataLoadError
from app.services.sources.api_source import WL_COLUMNS, build_frame
from app.services.sources.errors import SourceError

MAX_JSON_MB = _ini.getint("data", "max_json_mb", fallback=100)
_TIME_NAME = re.compile(r"date|time|start|end", re.I)
_ISO_DAY = re.compile(r"^\d{4}-\d\d-\d\d[T ]00:00:00(?:\.0+)?$")
_TS_NEEDS = {"SensorID", "Site", "Timezone", "Timestamp (UTC)"}


def is_json(name) -> bool:
    return str(name or "").lower().endswith(".json")


def json_to_csv(src, dest, kind: str) -> None:
    """Reads the JSON file `src` and writes `dest` (.csv). kind = ts | wl (the tab it was uploaded on).
    Raises DataLoadError with a text for the page."""
    src = Path(src)
    if src.stat().st_size > MAX_JSON_MB * 1024 * 1024:
        raise DataLoadError(f"The JSON file is larger than {MAX_JSON_MB} MB ([data] max_json_mb in config.ini).")
    try:
        data = json.loads(src.read_bytes())                    # UTF-8 (with or without BOM), UTF-16
    except (ValueError, RecursionError) as exc:
        where = f" (line {exc.lineno})" if isinstance(exc, json.JSONDecodeError) else ""
        raise DataLoadError(f"The file is not valid JSON{where}.") from exc
    try:
        frame = _frame(data, kind)
    except SourceError as exc:                                 # the texts say "The API ...": here it is a file
        raise DataLoadError(str(exc).replace("The API", "The file")) from exc
    Path(dest).parent.mkdir(parents=True, exist_ok=True)
    frame.to_csv(dest, index=False, encoding="utf-8")


def _rows(value) -> bool:
    return isinstance(value, list) and bool(value) and all(isinstance(r, dict) for r in value)


def _frame(data, kind: str) -> pd.DataFrame:
    if isinstance(data, dict):
        for key, k in (("readings", "ts"), ("incidents", "wl")):
            if key not in data:
                continue
            if k != kind:
                raise DataLoadError("This JSON file holds water leak incidents. Upload it on the WL Analysis tab." if k == "wl" else
                                    "This JSON file holds sensor readings. Upload it on the TS Analysis tab.")
            if data.get("next_cursor"):
                raise DataLoadError("This JSON file is one page of a longer API answer (next_cursor is set), so it does not "
                                    "hold all the data. Use the API choice, or a file with every page.")
            meta = data.get("metadata") or []
            if not _rows(data[key]) or (meta and not _rows(meta)):
                raise DataLoadError(f"'{key}' in the JSON file must be a list of rows, with at least one row.")
            units = data.get("units")
            return build_frame(kind, {"metadata": meta, "rows": data[key], "units": units if isinstance(units, dict) else {}})
        lists = [v for v in data.values() if _rows(v)]
        data = lists[0] if len(lists) == 1 else None
    if not _rows(data):
        raise DataLoadError("The JSON file needs a list of rows, e.g. [{\"DateTime\": \"2026-05-25 10:00\", \"Temperature\": 71.2}, ...], "
                            "or an API answer with 'readings' or 'incidents' (upstream/api_contract.md).")
    return _flat(data, kind)


def _flat(rows: list, kind: str) -> pd.DataFrame:
    df = pd.DataFrame(rows)
    df.columns = [str(c).strip() for c in df.columns]
    if df.columns.duplicated().any():
        raise DataLoadError("The JSON file has the same column twice.")
    nested = [c for c in df.columns if df[c].map(lambda v: isinstance(v, (dict, list))).any()]
    if nested:
        raise DataLoadError(f"'{nested[0]}' in the JSON file holds a list or an object. Each row needs plain values.")
    if kind == "ts" and _TS_NEEDS <= set(df.columns) and "Date" not in df.columns and "DateTime" not in df.columns:
        return build_frame("ts", {"metadata": [], "rows": rows, "units": {}})
    for c in df.columns:
        if _TIME_NAME.search(c):
            df[c] = _readable_times(df[c], c)
    if kind == "wl":
        df = df[[c for c in WL_COLUMNS if c in df.columns] + [c for c in df.columns if c not in WL_COLUMNS]]
    return df


def _readable_times(col: pd.Series, name: str) -> pd.Series:
    """Date columns as other programs write them to JSON: milliseconds since 1970, or a day as
    2026-05-25T00:00:00.000. Everything else is left as it is."""
    num = pd.to_numeric(col, errors="coerce")
    is_num = col.map(lambda v: isinstance(v, (int, float)) and not isinstance(v, bool)) & num.between(1e11, 1e14)
    out = col.astype(object)
    if is_num.any():
        t = pd.to_datetime(num[is_num], unit="ms")
        out[is_num] = t.dt.strftime("%m/%d/%Y" if name.lower() == "date" else "%Y-%m-%d %H:%M:%S")
    if name.lower() == "date":
        out = out.map(lambda v: f"{v[5:7]}/{v[8:10]}/{v[:4]}" if isinstance(v, str) and _ISO_DAY.match(v) else v)
    return out


def save_upload(file, kind: str) -> Path:
    """Saves an uploaded .json (werkzeug file) as <token>.csv in the upload folder; returns the path."""
    import uuid

    Config.UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
    token = uuid.uuid4().hex
    src, dest = Config.UPLOAD_DIR / f"{token}_src.json", Config.UPLOAD_DIR / f"{token}.csv"
    file.save(str(src))
    try:
        json_to_csv(src, dest, kind)
    finally:
        try:
            os.remove(src)
        except OSError:
            pass
    return dest
