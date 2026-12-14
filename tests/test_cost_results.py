"""ta.CostResult: the cost and savings of each saved run, and the site's cost history in the reports."""
import io
from types import SimpleNamespace

import numpy as np
import pandas as pd
from docx import Document

from app import create_app
from app.services import cost_results as cr
from app.services import cost_savings as cs
from app.services import cost_section


def _wl_frame():
    days = pd.date_range("2025-01-30", periods=6, freq="D")
    return pd.DataFrame({"Customer": "Acme", "Address": "", "Site": "Tower", "Sensor group": "Floor 1",
                         "Sensor name": "101-bath", "DateTime": days, "Leak minutes": [0, 60, 0, 30, 10, 0],
                         "Leak incidents": [0, 1, 0, 1, 1, 0], "Longest leak (min)": [0, 60, 0, 30, 10, 0],
                         "Open leaks": 0})


def test_rows_run_and_months_add_up():
    res = cs.water_leak_costs(_wl_frame(), cs.CostRates.from_settings({"incident_cost": 10, "leak_flow_gpm": 1,
                                                                       "water_price_per_kgal": 1000}))
    rows = cr.rows(7, res, 52)
    run = [r for r in rows if r[1] == "Run"]
    months = [r for r in rows if r[1] == "Month"]
    assert len(run) == 1 and len(months) == 2                          # January and February
    assert run[0][5] == "WL" and run[0][8] == 3 and run[0][16] == 130.0  # 3 incidents, 100 gal * $1 + 3 * $10
    assert sum(m[16] for m in months) == run[0][16]                     # the months add up to the run
    assert abs(sum(m[18] for m in months) - run[0][18]) < 0.02          # and so do the savings
    assert months[0][2].isoformat() == "2025-01-30" and months[0][4].isoformat() == "2025-01-01"
    assert all(len(r) == 22 for r in rows) and run[0][21] == 52
    assert cr.rows(7, {"error": "x"}) == [] and cr.rows(7, {}) == []


class FakeCur:
    def __init__(self, table=True):
        self.sql, self.table, self.last = [], table, None

    def execute(self, sql, *p):
        self.sql.append((sql, p))
        self.last = sql

    def executemany(self, sql, rows):
        self.sql.append((sql, rows))

    def fetchone(self):
        return (1 if self.table else None,) if "OBJECT_ID" in self.last else None


def test_save_replaces_the_run_rows_and_skips_without_table():
    res = cs.water_leak_costs(_wl_frame(), cs.CostRates.from_settings())
    cur = FakeCur()
    n = cr.save(cur, 7, res, 52)
    assert n == 3 and "DELETE FROM ta.CostResult WHERE AnalysisRunId = ?" in cur.sql[1][0]
    ins = cur.sql[2]
    assert ins[0].count("?") == 22 and len(ins[1]) == 3
    assert cr.save(FakeCur(table=False), 7, res) == 0                  # table not created yet: nothing written


def test_from_job_wl_uses_the_run_sensor_and_dates(tmp_path):
    f = tmp_path / "leaks.csv"
    df = pd.concat([_wl_frame(), _wl_frame().assign(**{"Sensor name": "102-kitchen"})])
    df.to_csv(f, index=False)
    table = pd.DataFrame({"Timestamp": pd.date_range("2025-01-31", periods=3, freq="D"), "Value": [0, 30, 10]})
    job = SimpleNamespace(path=f, filters={"Sensor name": "101-bath"}, table=table, value_column="Leak minutes")
    res = cr.from_job(job)
    assert res["kind"] == "wl" and res["totals"]["incidents"] == 2 and res["totals"]["sensors"] == 1   # 31 Jan - 2 Feb
    t = pd.DataFrame({"Timestamp": pd.date_range("2025-01-01", periods=48, freq="h"), "Value": np.arange(48.0),
                      "ExtremeFlag": [False] * 40 + [True] * 8, "State": ["Normal"] * 40 + ["Persistent"] * 8})
    res = cr.from_job(SimpleNamespace(path=None, filters=None, table=t, value_column="AHU 1"))
    assert res["kind"] == "ts" and res["totals"]["abnormal_hours"] == 8


def test_site_history_in_every_report_section(monkeypatch):
    hist = [{"MonthStart": "2025-01-01", "Sensors": 3, "Runs": 3, "Incidents": 5, "LeakMinutes": 100.0, "Gallons": 50.0,
             "AbnormalHours": None, "Kwh": None, "TotalCost": 300.0, "Savings": 120.0},
            {"MonthStart": "2025-02-01", "Sensors": 3, "Runs": 3, "Incidents": 2, "LeakMinutes": 40.0, "Gallons": 20.0,
             "AbnormalHours": None, "Kwh": None, "TotalCost": 100.0, "Savings": 40.0}]
    monkeypatch.setattr(cr, "site_history", lambda site, kind, months=12: hist if site == "Tower" else [])
    res = cost_section.with_history(cs.water_leak_costs(_wl_frame(), cs.CostRates.from_settings()), "Tower")
    assert res["site"] == "Tower" and len(res["history"]) == 2
    doc = Document()
    buf = io.BytesIO()
    doc.save(buf)
    out = Document(io.BytesIO(cost_section.add_to_docx(buf.getvalue(), res)))
    text = [p.text for p in out.paragraphs]
    assert "Cost history for Tower (saved runs)" in text
    assert any("$400 in costs, $160 of possible savings" in t for t in text)
    cells = [c.text for t in out.tables for c in t.rows[1].cells]
    assert "2025-01" in cells
    from openpyxl import Workbook
    wb = Workbook()
    ws = cost_section.add_sheet(wb, res)
    vals = [c.value for row in ws.iter_rows() for c in row if c.value]
    assert "Cost history for Tower (saved runs)" in vals and "2025-02" in vals


def test_site_history_never_raises_without_a_database(monkeypatch):
    from app.services import history_db
    monkeypatch.setattr(history_db, "load_history_settings", lambda: SimpleNamespace(enabled=False))
    assert cr.site_history("Tower", "wl") == []
    assert cr.site_history("", "wl") == [] and cr.site_history("A, B", "ts") == []


def test_refresh_route(monkeypatch):
    seen = {}

    def fake(missing_only=True, **k):
        seen["missing_only"] = missing_only
        return {"done": 2, "skipped": 0, "failed": 0, "rows": 9, "errors": []}
    monkeypatch.setattr(cr, "refresh", fake)
    c = create_app().test_client()
    assert c.post("/api/history/cost-results/refresh", json={}).get_json()["rows"] == 9 and seen["missing_only"] is True
    c.post("/api/history/cost-results/refresh", json={"all": True})
    assert seen["missing_only"] is False
    monkeypatch.setattr(cr, "refresh", lambda **k: (_ for _ in ()).throw(RuntimeError("table missing")))
    r = c.post("/api/history/cost-results/refresh", json={})
    assert r.status_code == 400 and "table missing" in r.get_json()["error"]
