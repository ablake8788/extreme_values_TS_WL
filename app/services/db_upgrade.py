"""
db_upgrade.py - brings the history database (PBI_Projects) up to the version this build needs,
so a deploy does not need the database tool.

  check()            every object of the full image (database/reports/00_full_database_build.sql):
                     present or missing, and the database version
  upgrade()          runs the upgrade scripts whose objects are missing, in order:
                       1.3  database/reports/04_summary_reports_v1_3.sql  (ta.SummaryReport)
                       1.4  database/reports/05_cost_results_v1_4.sql     (ta.CostResult + views)
                       1.5  database/reports/06_security_users_v1_5.sql   (ta.AppUser: sign-ins and roles)
                       1.6  database/reports/07_client_pages_v1_6.sql     (ta.AppUser.AllowedTabs: client pages)
                       1.7  database/reports/08_client_customers_v1_7.sql (ta.AppUserCustomer: client customers)
                       1.8  database/reports/09_activity_log_v1_8.sql     (ta.ActivityLog: who did what)
                       1.9  database/reports/10_must_change_password_v1_9.sql (temporary passwords)
                     The scripts only add objects and are safe to run again.
  backfill()         fills ta.CostResult for runs saved before it existed (missing only)

Command line (from the app folder):
  .venv\\Scripts\\python.exe -m app.services.db_upgrade            upgrade, then check
  .venv\\Scripts\\python.exe -m app.services.db_upgrade --check    check only, changes nothing
  .venv\\Scripts\\python.exe -m app.services.db_upgrade --backfill upgrade, check, fill cost rows

Output lines start with OK, SKIP, RUN, BAD or OFF so scripts can read them. Exit code 0 = fine,
1 = something is missing or failed, 2 = history is switched off in config.local.ini.
The login needs the right to create tables and views (the server deploy runs it as the
Administrator window's Windows user, not as the app's SYSTEM account).

Versions 1.0 -> 1.2 are not upgraded here: their scripts change existing tables and
procedures - run database\\tables\\02_upgrade_history_v1_1.sql / 03_upgrade_history_v1_2.sql
and database\\tables\\titanium_analytics_history.sql in the database tool for such an old database.
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]

# every object of the full 1.4 image (same list as step 29 of 00_full_database_build.sql), plus 1.5
OBJECTS = [
    ("ta.Site", "U"), ("ta.Sensor", "U"), ("ta.SourceFile", "U"), ("stg.RawReading", "U"),
    ("ta.RawReading", "U"), ("ta.ReferenceDocument", "U"), ("ta.AnalysisRun", "U"),
    ("ta.ResultFile", "U"), ("stg.AnalysisResult", "U"), ("ta.AnalysisResult", "U"),
    ("ta.TimeGap", "U"), ("ta.Report", "U"), ("ta.SummaryReport", "U"), ("ta.CostResult", "U"),
    ("ta.vw_RawReading_SourceLayout", "V"), ("ta.vw_Reading", "V"), ("ta.vw_AnalysisResult_CsvLayout", "V"),
    ("ta.vw_RunHistory", "V"), ("ta.vw_SummaryReport", "V"), ("ta.vw_CostResult", "V"),
    ("ta.vw_CostBySiteMonth", "V"),
    ("ta.usp_LoadRawReadings", "P"), ("ta.usp_LoadAnalysisResults", "P"),
    ("ta.AppUser", "U"), ("ta.AppUserAudit", "U"), ("ta.vw_AppUser", "V"),
    ("ta.AppUser.AllowedTabs", "C"),          # kind C = a column (table.column)
    ("ta.AppUserCustomer", "U"), ("ta.vw_AppUserCustomer", "V"),
    ("ta.ActivityLog", "U"), ("ta.vw_ActivityLog", "V"),
    ("ta.AppUser.MustChangePassword", "C"),
]

# columns that mark versions 1.1 and 1.2 (not upgraded automatically)
BASE_COLUMNS = [("ta.SourceFile", "SourceType", "1.1"), ("ta.AnalysisRun", "MaxGapMinutes", "1.1"),
                ("ta.Sensor", "NetworkId", "1.2"), ("ta.AnalysisResult", "OutsideTemperature", "1.2")]

UPGRADES = [
    ("1.3", "database/reports/04_summary_reports_v1_3.sql",
     [("ta.SummaryReport", "U"), ("ta.vw_SummaryReport", "V")]),
    ("1.4", "database/reports/05_cost_results_v1_4.sql",
     [("ta.CostResult", "U"), ("ta.vw_CostResult", "V"), ("ta.vw_CostBySiteMonth", "V")]),
    ("1.5", "database/reports/06_security_users_v1_5.sql",
     [("ta.AppUser", "U"), ("ta.AppUserAudit", "U"), ("ta.vw_AppUser", "V")]),
    ("1.6", "database/reports/07_client_pages_v1_6.sql",
     [("ta.AppUser.AllowedTabs", "C")]),
    ("1.7", "database/reports/08_client_customers_v1_7.sql",
     [("ta.AppUserCustomer", "U"), ("ta.vw_AppUserCustomer", "V")]),
    ("1.8", "database/reports/09_activity_log_v1_8.sql",
     [("ta.ActivityLog", "U"), ("ta.vw_ActivityLog", "V")]),
    ("1.9", "database/reports/10_must_change_password_v1_9.sql",
     [("ta.AppUser.MustChangePassword", "C")]),
]

_GO = re.compile(r"^\s*GO\s*;?\s*(?:--.*)?$", re.I | re.M)
_USE = re.compile(r"^\s*USE\s+\[?PBI_Projects\]?\s*;?\s*$", re.I | re.M)


def batches(sql: str, database: str) -> list[str]:
    """Split a script on GO lines; USE PBI_Projects becomes USE <the configured database>."""
    sql = _USE.sub(f"USE [{database}];", sql)
    out = []
    for b in _GO.split(sql):
        b = (b or "").strip()
        code = re.sub(r"/\*.*?\*/", "", b, flags=re.S)
        if any(ln.strip() and not ln.strip().startswith("--") for ln in code.splitlines()):
            out.append(b)                         # skip pieces that are only comments
    return out


def _present(cur, name: str, kind: str) -> bool:
    if kind == "C":                               # a column: "schema.table.column"
        table, col = name.rsplit(".", 1)
        return _col(cur, table, col)
    return cur.execute("SELECT OBJECT_ID(?, ?)", name, kind).fetchone()[0] is not None


def _col(cur, table: str, col: str) -> bool:
    return cur.execute("SELECT COL_LENGTH(?, ?)", table, col).fetchone()[0] is not None


def _connect():
    from app.services.history_db import connect, load_history_settings
    s = load_history_settings()
    if not s.enabled:
        return s, None
    cn = connect(s)
    cn.autocommit = True
    return s, cn


def _run_batch(cur, sql: str, say) -> None:
    cur.execute(sql)
    while True:                                   # every result / message of the batch, so errors surface
        for m in (getattr(cur, "messages", None) or []):
            text = str(m[1]) if isinstance(m, tuple) and len(m) > 1 else str(m)
            text = re.sub(r"^\[[^\]]*\]+", "", text).strip()
            if text:
                say(f"       {text}")
        try:
            more = cur.nextset()
        except Exception:                         # noqa: BLE001 - re-raised: an error inside the batch
            raise
        if not more:
            break


def check(cur, say=print) -> list[str]:
    objs = [f"{n} ({k})" for n, k in OBJECTS if not _present(cur, n, k)]
    cols = [f"column {t}.{c} (version {v})" for t, c, v in BASE_COLUMNS
            if _present(cur, t, "U") and not _col(cur, t, c)]
    missing = objs + cols
    if missing:
        say(f"BAD  database objects: {len(OBJECTS) - len(objs)} of {len(OBJECTS)} present; missing: {', '.join(missing)}")
    else:
        say(f"OK   database objects: all {len(OBJECTS)} present (version 1.9)")
    return missing


def upgrade(cur, database: str, say=print) -> bool:
    if not _present(cur, "ta.AnalysisRun", "U"):
        say("BAD  no history tables - build the database with database\\reports\\00_full_database_build.sql in the database tool")
        return False
    old = [f"{t}.{c} ({v})" for t, c, v in BASE_COLUMNS if not _col(cur, t, c)]
    if old:
        say("BAD  the database is older than 1.2 (missing " + ", ".join(old) + ") - run "
            "database\\tables\\02_upgrade_history_v1_1.sql, 03_upgrade_history_v1_2.sql and "
            "titanium_analytics_history.sql in the database tool first")
        return False
    ok = True
    for version, rel, objs in UPGRADES:
        if all(_present(cur, n, k) for n, k in objs):
            say(f"SKIP version {version} already there ({', '.join(n for n, _ in objs)})")
            continue
        path = ROOT / rel
        if not path.exists():
            say(f"BAD  {rel} not found in {ROOT}")
            ok = False
            break
        say(f"RUN  version {version}: {rel}")
        try:
            for b in batches(path.read_text(encoding="utf-8-sig"), database):
                _run_batch(cur, b, say)
        except Exception as exc:                  # noqa: BLE001
            say(f"BAD  version {version} failed: {str(exc)[:300]}")
            ok = False
            break
        if all(_present(cur, n, k) for n, k in objs):
            say(f"OK   version {version} installed")
        else:
            say(f"BAD  version {version}: objects still missing after the script")
            ok = False
            break
    return ok


def backfill(say=print) -> bool:
    from app import create_app
    from app.services import cost_results
    with create_app().app_context():
        out = cost_results.refresh(missing_only=True)
    say(f"OK   cost results: runs updated {out['done']}, rows {out['rows']}, "
        f"without cost figures {out['skipped']}, failed {out['failed']}")
    for e in out["errors"][:10]:
        say(f"       {e}")
    return not out["failed"]


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    sys.path.insert(0, str(ROOT))
    try:
        s, cn = _connect()
    except Exception as exc:                      # noqa: BLE001
        print(f"BAD  cannot connect to the history database: {str(exc)[:300]}")
        return 1
    if cn is None:
        print("OFF  history is switched off ([history] enabled = false) - nothing to do")
        return 2
    print(f"OK   connected: {s.server} / {s.database}")
    cur = cn.cursor()
    ok = True
    if "--check" not in argv:
        ok = upgrade(cur, s.database)
    missing = check(cur)
    cn.close()
    if ok and not missing and "--backfill" in argv:
        try:
            ok = backfill()
        except Exception as exc:                  # noqa: BLE001
            print(f"BAD  cost results backfill: {str(exc)[:300]}")
            ok = False
    return 0 if ok and not missing else 1


if __name__ == "__main__":
    sys.exit(main())
