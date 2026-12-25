"""
api_source.py - the "API" data source of step 1: JSON over HTTPS.

The API (outside this app) puts together the metadata from ScyllaDB and the readings /
leak incidents from InfluxDB. This client reads its JSON and rebuilds exactly the columns of
the two template files, so everything after step 1 is the same as for an uploaded file:

  TS   7_sensors_La-Z-Boy_4_months_with_Outside_Temperature.xlsx
  WL   Ladd_water_leaks_raw_template.xlsx

The contract (endpoints, fields, examples): upstream/api_contract.md.
A stand-in server made from the template files: tools/mock_api_server.py.

Rules
  - the address and token come only from the settings, never from the browser;
  - https only (plain http just for this computer, or with [api_source] allow_http = true),
    redirects are not followed, so the token never goes to another address;
  - pages, readings and answer sizes are limited; an incomplete answer is an error, never a
    shorter result.
"""
from __future__ import annotations

import json
import time
from dataclasses import dataclass
from urllib.parse import urlsplit

import pandas as pd

from app.server_settings import _read_ini, get_setting

from .errors import SourceError
from .settings import _bool, _int

KINDS = ("ts", "wl")

# template columns, in file order
TS_META = ["Customer", "Site", "Address", "Network Id", "SensorCategory", "Sensor location", "SensorID"]
TS_TIME = ["Date", "Time", "Timezone", "Timestamp (UTC)", "Day/Night"]
TS_UNITS = {"Date": "MM/DD/YYYY", "Time": "hh:mm:ss", "Timestamp (UTC)": "seconds"}
WL_COLUMNS = ["FileName", "Customer", "Address", "Location", "Incident - Description", "Incident - Start",
              "Incident - End", "Status - Sensor Groups", "Status - Sensors"]
WL_REQUIRED = ["Incident - Start", "Incident - End", "Status - Sensors"]

RETRY_STATUS = (429, 502, 503, 504)
_LOCAL = ("localhost", "127.0.0.1", "::1")


# ------------------------------------------------------------------ settings
@dataclass
class ApiSettings:
    url: str = ""
    token: str = ""
    allow_http: bool = False
    verify_ssl: bool = True
    timeout_seconds: int = 60
    page_size: int = 20_000
    max_pages: int = 200
    max_page_mb: int = 64
    retries: int = 2
    max_days: int = 731
    max_rows: int = 500_000

    @property
    def url_problem(self) -> str:
        """Why the address cannot be used ("" = fine)."""
        if not self.url:
            return ""
        try:
            u = urlsplit(self.url)
            host = u.hostname
        except ValueError:
            host, u = None, None
        if not host or u.scheme not in ("http", "https"):
            return "[api_source] url must look like https://api.example.com/v1"
        if u.username or u.password or u.query or u.fragment:
            return "[api_source] url must not contain a user, password, ? or # (the token has its own setting)"
        if u.scheme == "http" and host not in _LOCAL and not self.allow_http:
            return "[api_source] url must start with https:// (or set allow_http = true on a private network)"
        return ""

    @property
    def configured(self) -> bool:
        return bool(self.url and self.token) and not self.url_problem

    def public_status(self) -> dict:
        """What the page may know: no address, no token."""
        missing = [n for n, v in (("[api_source] url", self.url), ("[api_source] token", self.token)) if not v]
        return {"configured": self.configured, "missing": missing, "problem": self.url_problem,
                "max_days": self.max_days}


def load_api_settings() -> ApiSettings:
    ini = _read_ini()

    def get(env, section, key, default=None):
        return get_setting(env, section, key, default, ini)

    def num(section, key, default, low):
        return max(low, _int(get(None, section, key, default), default))

    return ApiSettings(
        url=(get("SOURCE_API_URL", "api_source", "url", "") or "").rstrip("/"),
        token=get("SOURCE_API_TOKEN", "api_source", "token", "") or "",
        allow_http=_bool(get(None, "api_source", "allow_http", None), False),
        verify_ssl=_bool(get(None, "api_source", "verify_ssl", None), True),
        timeout_seconds=num("api_source", "timeout_seconds", 60, 1),
        page_size=num("api_source", "page_size", 20_000, 1),
        max_pages=num("api_source", "max_pages", 200, 1),
        max_page_mb=num("api_source", "max_page_mb", 64, 1),
        max_days=num("source", "max_days", 731, 1),
        max_rows=num("source", "max_rows", 500_000, 1000),
    )


# ------------------------------------------------------------------ client
class ApiClient:
    def __init__(self, settings: ApiSettings):
        self.s = settings

    def _get(self, path: str, params: dict) -> dict:
        import requests

        if self.s.url_problem:
            raise SourceError(self.s.url_problem)
        if not self.s.configured:
            raise SourceError("The API is not configured: add [api_source] url and token to config.local.ini.")
        params = {k: v for k, v in params.items() if v not in (None, "")}
        headers = {"Authorization": f"Bearer {self.s.token}", "Accept": "application/json"}
        for attempt in range(self.s.retries + 1):
            last = attempt == self.s.retries
            try:
                with requests.get(self.s.url + path, params=params, headers=headers, stream=True,
                                  timeout=(10, self.s.timeout_seconds), verify=self.s.verify_ssl,
                                  allow_redirects=False) as r:
                    if r.status_code in RETRY_STATUS and not last:
                        time.sleep(0.5 * 2 ** attempt)
                        continue
                    if r.status_code != 200:
                        raise SourceError(self._status_text(r.status_code, path))
                    body = self._body(r)
            except requests.exceptions.SSLError as exc:
                raise SourceError("The API's security certificate could not be checked. Ask for a valid certificate.") from exc
            except requests.exceptions.RequestException as exc:
                if not last:
                    time.sleep(0.5 * 2 ** attempt)
                    continue
                raise SourceError(f"Could not reach the API ({exc.__class__.__name__}). Check the address and the network.") from exc
            try:
                data = json.loads(body)
            except ValueError as exc:
                raise SourceError("The API's answer is not JSON.") from exc
            if not isinstance(data, dict):
                raise SourceError("The API's answer must be a JSON object (see upstream/api_contract.md).")
            return data
        raise SourceError("The API did not answer.")            # pragma: no cover - the loop always ends above

    def _body(self, r) -> bytes:
        limit = self.s.max_page_mb * 1024 * 1024
        parts, size = [], 0
        for part in r.iter_content(1 << 16):
            size += len(part)
            if size > limit:
                raise SourceError(f"One API answer is larger than {self.s.max_page_mb} MB - lower [api_source] page_size.")
            parts.append(part)
        return b"".join(parts)

    @staticmethod
    def _status_text(code: int, path: str) -> str:
        if code in (401, 403):
            return f"The API refused the token ({code}). Check [api_source] token in config.local.ini."
        if 300 <= code < 400:
            return f"The API answered with a redirect ({code}). Put the final address in [api_source] url."
        if code == 404:
            return f"The API has nothing at {path} (404). Check [api_source] url, or the site."
        return f"The API answered with an error ({code})."

    # -------------------------------------------------------------- calls
    def sites(self, kind: str) -> list[dict]:
        rows = self._get("/sites", {"kind": kind}).get("sites")
        if not isinstance(rows, list):
            raise SourceError("The API's /sites answer has no 'sites' list.")
        out = [{"site_id": str(r["site_id"]), "site_name": str(r.get("site_name") or r["site_id"]),
                "customer": str(r.get("customer") or ""),
                "data_from": _day(r.get("data_from")), "data_to": _day(r.get("data_to"))}
               for r in rows if isinstance(r, dict) and r.get("site_id") not in (None, "")]
        return sorted(out, key=lambda r: r["site_name"].lower())

    def load(self, kind: str, site_id: str, date_from: str, date_to: str) -> dict:
        """Every page of /readings (ts) or /incidents (wl): {"metadata", "rows", "units"}."""
        path, key = ("/readings", "readings") if kind == "ts" else ("/incidents", "incidents")
        meta, rows, units, cursor, seen = [], [], {}, None, set()
        for _ in range(self.s.max_pages):
            d = self._get(path, {"site_id": site_id, "from": date_from, "to": date_to,
                                 "limit": self.s.page_size, "cursor": cursor})
            if d.get("kind") not in (None, kind):
                raise SourceError(f"The API sent '{d['kind']}' data, not '{kind}'.")
            page, m, u = d.get(key), d.get("metadata") or [], d.get("units") or {}
            if not _is_rows(page) or not _is_rows(m) or not isinstance(u, dict):
                raise SourceError(f"The API's {path} answer needs a '{key}' list of objects "
                                  "(and 'metadata' as a list, 'units' as an object).")
            rows += page
            meta += m
            units.update(u)
            if len(rows) > self.s.max_rows:
                raise SourceError(f"More than {self.s.max_rows:,} rows in this range - choose a shorter date range or one site.")
            cursor = d.get("next_cursor")
            if not cursor:
                return {"metadata": meta, "rows": rows, "units": units}
            if str(cursor) in seen:
                raise SourceError("The API repeats the same page (next_cursor does not move on).")
            seen.add(str(cursor))
        raise SourceError(f"The API needs more than {self.s.max_pages} pages for this range - choose a shorter one.")


def _day(v) -> str:
    """YYYY-MM-DD, or "" when the API does not say (the field is optional)."""
    try:
        return pd.Timestamp(str(v)[:10]).strftime("%Y-%m-%d") if v else ""
    except ValueError:
        return ""


def _is_rows(v) -> bool:
    return isinstance(v, list) and all(isinstance(r, dict) for r in v)


# ------------------------------------------------------------------ JSON -> template columns
def _table(rows: list) -> pd.DataFrame:
    df = pd.DataFrame(rows)
    df.columns = [str(c).strip() for c in df.columns]
    if df.columns.duplicated().any():
        raise SourceError("The API sent the same column twice.")
    return df


def _join(rows: pd.DataFrame, metadata: list, key: str) -> pd.DataFrame:
    """Adds the metadata (ScyllaDB) to the rows (InfluxDB) by `key`. Without metadata the rows must
    carry the template's descriptive columns themselves."""
    if not metadata:
        return rows
    meta = _table(metadata)
    if key not in meta.columns or key not in rows.columns:
        raise SourceError(f"'{key}' is needed in both the metadata and the rows, to put them together.")
    meta[key] = meta[key].astype("string").str.strip()
    rows = rows.assign(**{key: rows[key].astype("string").str.strip()})
    meta = meta.drop_duplicates()                              # every page may repeat the metadata
    if meta[key].isna().any() or meta[key].duplicated().any():
        raise SourceError(f"The metadata has an empty '{key}', or two different entries for the same one.")
    unknown = rows.loc[~rows[key].isin(meta[key]), key].fillna("(empty)").unique()
    if len(unknown):
        raise SourceError(f"{len(unknown)} {key} value(s) have readings but no metadata, e.g. {unknown[0]}.")
    extra = [c for c in meta.columns if c != key and c in rows.columns]
    return rows.drop(columns=extra).merge(meta, on=key, how="left", validate="many_to_one")


def _utc(col: pd.Series) -> pd.Series:
    """UTC times from seconds since 1970, or ISO text with an offset (2026-05-25T15:14:29Z)."""
    num = pd.to_numeric(col, errors="coerce")
    if num.notna().all():
        if num.abs().gt(1e11).any():
            raise SourceError("'Timestamp (UTC)' must be in seconds, not milliseconds.")
        return pd.to_datetime(num, unit="s", utc=True)
    text = col.astype("string").str.strip()
    if not text.str.contains(r"(?:Z|[+-]\d\d:?\d\d)$", regex=True).fillna(False).all():
        raise SourceError("'Timestamp (UTC)' must be seconds since 1970, or ISO text ending in Z or an offset.")
    out = pd.to_datetime(text, utc=True, errors="coerce", format="ISO8601")
    if out.isna().any():
        raise SourceError(f"{int(out.isna().sum())} 'Timestamp (UTC)' value(s) are not a time.")
    return out


def ts_frame(data: dict) -> pd.DataFrame:
    """The TS template's columns (with its units row) from the API's answer."""
    rows = _table(data["rows"])
    if "Timestamp (UTC)" not in rows.columns:
        raise SourceError("The readings have no 'Timestamp (UTC)'.")
    df = _join(rows, data["metadata"], "SensorID")
    for need in ("Site", "SensorID", "Timezone"):
        if need not in df.columns or df[need].isna().any() or (df[need].astype(str).str.strip() == "").any():
            raise SourceError(f"'{need}' is missing for some readings (it comes from the metadata).")
    utc = _utc(df["Timestamp (UTC)"])
    known = TS_META + TS_TIME
    values = [c for c in df.columns if c not in known]
    for c in values:
        num = pd.to_numeric(df[c], errors="coerce")
        if (num.isna() & df[c].notna()).any():
            raise SourceError(f"'{c}' holds text where a number is expected.")
        df[c] = num
    values = [c for c in values if df[c].notna().any()]
    if not values:
        raise SourceError("The readings have no column of numbers.")

    # local date and time per time zone (each site has its own)
    df["Date"] = df["Time"] = ""
    for tz, idx in df.groupby("Timezone").groups.items():
        try:
            local = utc.loc[idx].dt.tz_convert(str(tz))
        except Exception as exc:
            raise SourceError(f"Unknown time zone '{tz}' in the metadata.") from exc
        df.loc[idx, "Date"] = local.dt.strftime("%m/%d/%Y")
        df.loc[idx, "Time"] = local.dt.strftime("%H:%M:%S")
    epoch = (utc - pd.Timestamp("1970-01-01", tz="UTC")) // pd.Timedelta(seconds=1)
    df["Timestamp (UTC)"] = epoch.astype("int64")
    df = df.loc[df["Timestamp (UTC)"].sort_values(kind="stable").index]
    # the same reading twice (e.g. on two pages) counts once
    df = df.drop_duplicates(subset=["SensorID", "Timestamp (UTC)"], keep="last")
    df = df[[c for c in known if c in df.columns] + values]
    units = {str(k).strip(): str(v) for k, v in data["units"].items() if v not in (None, "")}
    units_row = pd.DataFrame([{c: TS_UNITS.get(c) or units.get(c, "") for c in df.columns}])
    return pd.concat([units_row, df.astype(object)], ignore_index=True)


def _wall_clock(col: pd.Series, zones: pd.Series | None, name: str) -> pd.Series:
    """Site-local times, as in the template. Text with an offset is changed to the site's Timezone."""
    out = []
    for i, v in col.items():
        if v is None or v != v or str(v).strip() == "":
            out.append(None)
            continue
        text = str(v).strip()
        try:
            t = pd.Timestamp(text)                             # ISO, or MM/DD/YYYY hh:mm:ss
            if isinstance(v, (int, float)) or pd.isna(t):
                raise ValueError
            if t.tzinfo is not None:
                zone = zones[i] if zones is not None else None
                if not zone or zone != zone:
                    raise SourceError(f"'{name}' has an offset ({text}), so the metadata needs a Timezone.")
                t = t.tz_convert(str(zone)).tz_localize(None)
        except SourceError:
            raise
        except Exception as exc:
            raise SourceError(f"'{name}' value '{text[:40]}' is not a time.") from exc
        out.append(t.strftime("%Y-%m-%d %H:%M:%S"))
    return pd.Series(out, index=col.index, dtype=object)


def wl_frame(data: dict) -> pd.DataFrame:
    """The WL template's columns from the API's answer (one row per incident)."""
    df = _join(_table(data["rows"]), data["metadata"], "Location")
    missing = [c for c in WL_REQUIRED if c not in df.columns]
    if missing:
        raise SourceError("The incidents have no " + ", ".join(f"'{c}'" for c in missing) + ".")
    zones = df["Timezone"] if "Timezone" in df.columns else None
    for c in ("Incident - Start", "Incident - End"):
        df[c] = _wall_clock(df[c], zones, c)
    if df["Incident - Start"].isna().any():
        raise SourceError(f"{int(df['Incident - Start'].isna().sum())} incident(s) have no 'Incident - Start'.")
    return df.reindex(columns=WL_COLUMNS)


def build_frame(kind: str, data: dict) -> pd.DataFrame:
    return ts_frame(data) if kind == "ts" else wl_frame(data)
