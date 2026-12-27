"""water_leak.py - water leak (WL) incident files -> readings the analysis engine understands.

A water leak export lists incidents, not readings:

    FileName | Customer | Address | Location | Incident - Description | Incident - Start |
    Incident - End | Status - Sensor Groups | Status - Sensors

    Status - Sensors = "1503-bathroom1-leaksensor: false, 1501-washing-machine-leaksensor: false"
                       (each sensor of the incident: name: still triggered at export time)

The WL Analysis tab turns it into one time series per sensor, with a reading for every time
step (day by default) from the first to the last incident in the file - steps without a leak
are 0 - and then runs the same analysis, results and reports as the Analysis tab:

    Customer | Address | Site | Sensor group | Sensor name | DateTime |
    Leak minutes | Leak incidents | Longest leak (min) | Open leaks

    Leak minutes       minutes of the step with a leak on that sensor (an incident over several
                       steps is split over them, so a step never has more than its own length)
    Leak incidents     incidents that started in the step
    Longest leak (min) the longest incident that started in the step (whole incident)
    Open leaks         incidents of the step that had no end time in the file (still open at
                       export: they count up to the last time in the file)

Site, Sensor group and Sensor name become the step 2 dropdowns (data_loader.group_columns).
"""
from __future__ import annotations

import re
from pathlib import Path

import numpy as np
import pandas as pd

from app.services.data_loader import DataLoadError, list_sheets, read_sheet, read_table

STEPS = {"hour": ("h", 60.0), "day": ("D", 1440.0), "week": ("W-SUN", 10080.0)}
DEFAULT_STEP = "day"
MAX_ROWS = 600_000          # sensors x steps; more is too slow for the page (choose a longer step)


class TooManyReadings(DataLoadError):
    """Sensors x time steps is over MAX_ROWS with this time step."""


VALUE_COLUMNS = ["Leak minutes", "Leak incidents", "Longest leak (min)", "Open leaks"]
DEFAULT_VALUE = "Leak minutes"
TIME_COLUMN = "DateTime"

# file columns, compared without case, spaces or punctuation
_NAMES = {
    "start": ("incidentstart", "start", "starttime", "leakstart"),
    "end": ("incidentend", "end", "endtime", "leakend"),
    "sensors": ("statussensors", "sensors", "sensor", "sensorname"),
    "groups": ("statussensorgroups", "sensorgroups", "sensorgroup", "group"),
    "site": ("location", "site", "sitename"),
    "customer": ("customer", "customername"),
    "address": ("address",),
    "description": ("incidentdescription", "description"),
}
_SENSOR_RE = re.compile(r"\s*([^,]+?)\s*:\s*(true|false)\s*(?:,|$)", re.I)


def _norm(name) -> str:
    return "".join(ch for ch in str(name).lower() if ch.isalnum())


def _find(df: pd.DataFrame, key: str) -> str | None:
    cols = {_norm(c): c for c in df.columns}
    return next((cols[n] for n in _NAMES[key] if n in cols), None)


def _times(col: pd.Series) -> pd.Series:
    """Date-times from Excel dates or text such as 09/18/2025 23:07:35 (US month first)."""
    if pd.api.types.is_datetime64_any_dtype(col):
        return col
    out = pd.to_datetime(col, errors="coerce")
    bad = out.isna() & col.notna()
    if bad.any():
        out[bad] = pd.to_datetime(col[bad].astype(str), errors="coerce", format="%m/%d/%Y %H:%M:%S")
    return out


def parse_sensors(text, group: str) -> list[tuple[str, bool]]:
    """"a: false, b: true" -> [("a", False), ("b", True)]; no names -> [(group, False)]."""
    s = "" if text is None or (isinstance(text, float) and np.isnan(text)) else str(text).strip()
    found = [(m.group(1).strip(), m.group(2).lower() == "true") for m in _SENSOR_RE.finditer(s)]
    if found:
        return found
    names = [p.strip() for p in s.split(",") if p.strip()]
    return [(n, False) for n in names] or [(group or "Unknown sensor", False)]


def read_incidents(path) -> tuple[pd.DataFrame, dict]:
    """One row per incident and sensor: Customer, Address, Site, Sensor group, Sensor name,
    start, end, minutes, open. Rows without a valid start (e.g. the template's format row) are
    skipped. Raises DataLoadError when the file is not a water leak incident file."""
    path = str(path)
    sheets = list_sheets(path)
    df = read_sheet(path, sheets[0]) if sheets else read_table(path)
    start_c, end_c, sens_c = _find(df, "start"), _find(df, "end"), _find(df, "sensors")
    if not start_c or not sens_c:
        raise DataLoadError(
            "This is not a water leak incident file: it needs 'Incident - Start', 'Incident - End' and "
            "'Status - Sensors' columns (like Ladd_water_leaks_raw_template.xlsx).")
    grp_c, site_c = _find(df, "groups"), _find(df, "site")
    cust_c, addr_c = _find(df, "customer"), _find(df, "address")

    start = _times(df[start_c])
    end = _times(df[end_c]) if end_c else pd.Series(pd.NaT, index=df.index)
    ok = start.notna()
    skipped = int((~ok).sum())
    if not ok.any():
        raise DataLoadError("No incident in the file has a valid 'Incident - Start' date and time.")
    last_time = pd.concat([start[ok], end[ok].dropna()]).max()

    def text(col, i, default=""):
        if not col:
            return default
        v = df.at[i, col]
        return default if v is None or (isinstance(v, float) and np.isnan(v)) else str(v).strip()

    rows = []
    for i in df.index[ok]:
        s, e = start[i], end[i]
        is_open = pd.isna(e)
        if is_open or e < s:
            e = max(last_time, s) if is_open else s
        group = text(grp_c, i)
        for name, triggered in parse_sensors(df.at[i, sens_c], group):
            rows.append({"Customer": text(cust_c, i), "Address": text(addr_c, i),
                         "Site": text(site_c, i, "Site"), "Sensor group": group or "No group",
                         "Sensor name": name, "start": s, "end": e,
                         "minutes": (e - s).total_seconds() / 60.0,
                         "open": bool(is_open or triggered)})
    inc = pd.DataFrame(rows)
    info = {"incidents": int(ok.sum()), "skipped_rows": skipped, "sensor_incidents": len(inc),
            "sensors": len(inc.drop_duplicates(["Customer", "Site", "Sensor name"])), "sensor_groups": int(inc["Sensor group"].nunique()),
            "sites": int(inc["Site"].nunique()), "open_incidents": int(inc["open"].sum()),
            "first": str(inc["start"].min()), "last": str(last_time)}
    return inc, info


def to_readings(inc: pd.DataFrame, step: str = DEFAULT_STEP) -> pd.DataFrame:
    """The incidents as one reading per sensor and time step (see the module docstring)."""
    if step not in STEPS:
        raise DataLoadError(f"Unknown time step '{step}' (hour, day or week).")
    freq, step_min = STEPS[step]
    keys = ["Customer", "Address", "Site", "Sensor group", "Sensor name"]
    # one series per sensor of a site: the same sensor name in two buildings is two sensors
    ident = ["Customer", "Site", "Sensor name"]
    sensors = inc[keys].drop_duplicates(ident).reset_index(drop=True)

    def floor(t):
        return t.to_period(freq).start_time if step == "week" else t.floor(freq)

    first = floor(inc["start"].min())
    last = floor(inc["end"].max())
    grid = pd.date_range(first, last, freq=("7D" if step == "week" else freq))
    n_steps, n_sens = len(grid), len(sensors)
    if n_steps * n_sens > MAX_ROWS:
        longer = list(STEPS)[list(STEPS).index(step) + 1:]
        raise TooManyReadings(
            f"{n_sens:,} sensors x {n_steps:,} time steps = {n_steps * n_sens:,} readings: too many "
            f"(at most {MAX_ROWS:,}). " + (f"Choose a longer time step ({' or '.join(longer)})." if longer
                                           else "Use a file with fewer sensors or a shorter period."))
    pos = {n: k for k, n in enumerate(sensors[ident].itertuples(index=False, name=None))}
    minutes = np.zeros((n_sens, n_steps))
    count = np.zeros((n_sens, n_steps), dtype=int)
    longest = np.zeros((n_sens, n_steps))
    opened = np.zeros((n_sens, n_steps), dtype=int)
    t0 = grid[0]
    for r in inc.itertuples(index=False):
        k = pos[(r[0], r[2], r[4])]                         # Customer, Site, Sensor name
        a = (r.start - t0).total_seconds() / 60.0
        b = (r.end - t0).total_seconds() / 60.0
        j0 = int(a // step_min)
        j1 = min(int(b // step_min), n_steps - 1)
        count[k, j0] += 1
        longest[k, j0] = max(longest[k, j0], r.minutes)
        if r.open:
            opened[k, j0] += 1
        for j in range(j0, j1 + 1):                         # split the leak over the steps it covers
            lo, hi = max(a, j * step_min), min(b, (j + 1) * step_min)
            if hi > lo:
                minutes[k, j] += hi - lo
    minutes = np.minimum(minutes, step_min)                 # overlapping incidents of one sensor

    out = sensors.loc[np.repeat(np.arange(n_sens), n_steps)].reset_index(drop=True)
    out[TIME_COLUMN] = np.tile(grid.values, n_sens)
    out["Leak minutes"] = np.round(minutes.ravel(), 2)
    out["Leak incidents"] = count.ravel()
    out["Longest leak (min)"] = np.round(longest.ravel(), 2)
    out["Open leaks"] = opened.ravel()
    return out


def convert_file(src, dest, step: str = DEFAULT_STEP) -> dict:
    """Reads the incident file `src`, writes the readings to `dest` (.csv) and returns
    what the page shows about it. A time step that gives too many readings is changed to the next
    longer one that fits (info["step_asked"] = the one asked for)."""
    inc, info = read_incidents(src)
    asked = step
    while True:
        try:
            readings = to_readings(inc, step)
            break
        except TooManyReadings:
            longer = list(STEPS)[list(STEPS).index(step) + 1:]
            if not longer:
                raise
            step = longer[0]
    if step != asked:
        info["step_asked"] = asked
    Path(dest).parent.mkdir(parents=True, exist_ok=True)
    readings.to_csv(dest, index=False, date_format="%Y-%m-%d %H:%M:%S")
    info.update({"step": step, "readings": int(len(readings)),
                 "steps": int(readings[TIME_COLUMN].nunique()),
                 "value_columns": VALUE_COLUMNS, "default_value": DEFAULT_VALUE,
                 "time_column": TIME_COLUMN,
                 "leak_minutes": round(float(readings["Leak minutes"].sum()), 1)})
    return info


# ======================================================================== WL Utility
def inspect_file(path) -> dict:
    """What the WL Utility page shows about an incident file: the columns found, the checks
    (rows skipped and why, end before start, open incidents, duplicates) and one row per sensor."""
    path = str(path)
    sheets = list_sheets(path)
    raw = read_sheet(path, sheets[0]) if sheets else read_table(path)
    found = {k: _find(raw, k) for k in _NAMES}
    inc, info = read_incidents(path)
    issues = []
    start = _times(raw[found["start"]])
    end = _times(raw[found["end"]]) if found["end"] else pd.Series(pd.NaT, index=raw.index)
    bad = int((start.isna()).sum())
    if bad:
        issues.append({"level": "info", "text": f"{bad} row(s) without a valid Incident - Start were skipped "
                                                f"(e.g. the template's format row)."})
    no_end = int((start.notna() & end.isna()).sum())
    if no_end:
        issues.append({"level": "warn", "text": f"{no_end} incident(s) have no Incident - End: counted as still open "
                                                f"up to the last time in the file ({info['last'][:16]})."})
    back = int((start.notna() & end.notna() & (end < start)).sum())
    if back:
        issues.append({"level": "warn", "text": f"{back} incident(s) end before they start: counted as 0 minutes."})
    keys = [c for c in (found["start"], found["end"], found["sensors"]) if c]
    dup = int(raw.loc[start.notna(), keys].astype(str).duplicated().sum())
    if dup:
        issues.append({"level": "warn", "text": f"{dup} incident row(s) are exact duplicates (same start, end and sensors): "
                                                f"they are counted twice - remove them from the export if they are not real."})
    long = inc[inc["minutes"] >= 7 * 1440]
    if len(long):
        issues.append({"level": "warn", "text": f"{len(long)} sensor incident(s) last a week or more (longest "
                                                f"{inc['minutes'].max() / 1440:,.0f} days): check that they were really wet that long."})
    multi = int((inc.groupby(["start", "end"])["Sensor name"].transform("count") > 1).sum())
    if multi:
        issues.append({"level": "info", "text": f"{multi} sensor incident(s) belong to incidents on several sensors: "
                                                f"each sensor gets the incident's full time."})
    for k in ("site", "groups"):
        if not found[k]:
            issues.append({"level": "info", "text": f"No {'Location' if k == 'site' else 'Status - Sensor Groups'} column: "
                                                    f"'{'Site' if k == 'site' else 'No group'}' is used."})
    if not issues:
        issues.append({"level": "ok", "text": "No problems found."})
    g = inc.groupby(["Sensor group", "Sensor name"], sort=False).agg(
        incidents=("start", "count"), leak_minutes=("minutes", "sum"), longest_min=("minutes", "max"),
        first=("start", "min"), last=("start", "max"), open=("open", "sum")).reset_index()
    g = g.sort_values(["incidents", "leak_minutes"], ascending=False)
    sensors = [{"group": r["Sensor group"], "sensor": r["Sensor name"], "incidents": int(r["incidents"]),
                "leak_hours": round(float(r["leak_minutes"]) / 60, 1), "longest_hours": round(float(r["longest_min"]) / 60, 1),
                "first": str(r["first"])[:16], "last": str(r["last"])[:16], "open": int(r["open"])} for _, r in g.iterrows()]
    columns = {"Incident - Start": found["start"], "Incident - End": found["end"], "Status - Sensors": found["sensors"],
               "Status - Sensor Groups": found["groups"], "Location (site)": found["site"],
               "Customer": found["customer"], "Address": found["address"]}
    return {"info": info, "issues": issues, "sensors": sensors, "columns": columns, "rows": int(len(raw))}


def incidents_table(path) -> pd.DataFrame:
    """One row per sensor and incident (the WL Utility page's incident list download)."""
    inc, _ = read_incidents(path)
    out = inc.rename(columns={"start": "Incident start", "end": "Incident end", "open": "Open at export"})
    out["Leak minutes"] = out.pop("minutes").round(2)
    return out[["Customer", "Address", "Site", "Sensor group", "Sensor name", "Incident start", "Incident end",
                "Leak minutes", "Open at export"]]
