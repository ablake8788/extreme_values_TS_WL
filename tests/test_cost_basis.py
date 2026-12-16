"""How the yearly cost is calculated, and how it changes with other counting rules (water leak)."""
import io

import numpy as np
import pandas as pd
import pytest
from docx import Document
from openpyxl import Workbook

from app import create_app
from app.config import Config
from app.services import cost_section
from app.services import cost_savings as cs
from app.services import water_leak as wl
from tests.test_summary import _uploads


def _incidents():
    t = pd.Timestamp("2025-01-01 08:00")
    rows = []

    def add(sensor, group, start_min, length_min):
        s = t + pd.Timedelta(minutes=start_min)
        rows.append({"Customer": "Acme", "Address": "", "Site": "Tower", "Sensor group": group, "Sensor name": sensor,
                     "start": s, "end": s + pd.Timedelta(minutes=length_min), "minutes": float(length_min), "open": False})
    add("101-bath", "F1", 0, 5)                  # short alert
    add("101-bath", "F1", 2 * 1440, 90)          # 1.5 h
    add("102-wash", "F1", 4 * 1440, 120)         # one group alert listing two sensors
    add("103-wash", "F1", 4 * 1440, 120)
    add("201-fridge", "F2", 6 * 1440, 3 * 1440)  # 3-day wet spell
    add("201-fridge", "F2", 20 * 1440, 30)
    return pd.DataFrame(rows)


def test_rules_from_the_readings():
    inc = _incidents()
    rates = cs.CostRates.from_settings({"incident_cost": 250, "leak_flow_gpm": 0.5, "water_price_per_kgal": 15})
    res = cs.water_leak_costs(wl.to_readings(inc), rates)
    rows = {r["key"]: r for r in res["rules"]["rows"]}
    assert rows["now"]["alerts"] == 6 and rows["now"]["per_year"] == pytest.approx(res["totals"]["per_year"])
    assert rows["once"]["alerts"] == 5                         # the group alert counts once
    assert rows["min15"]["alerts"] == 4 and rows["min60"]["alerts"] == 3
    water_per_min = 0.5 / 1000 * 15
    exact_capped = np.minimum(inc["minutes"], 1440).sum() * water_per_min
    assert rows["cap"]["water_cost"] == pytest.approx(exact_capped, abs=0.01)
    assert rows["alt"]["alert_cost"] == pytest.approx(6 * 50)
    assert rows["all"]["per_year"] < rows["now"]["per_year"]
    b = res["basis"]
    assert b["alerts"] == 6 and b["alert_cost"] == pytest.approx(1500)
    assert b["total"] == pytest.approx(b["alert_cost"] + b["water_cost"], abs=0.02)
    assert b["savings_per_year"] == pytest.approx(res["totals"]["savings_per_year"])


def test_rules_without_alert_lengths():
    d = wl.to_readings(_incidents())
    d["Longest leak (min)"] = 0                            # saved values only
    keys = [r["key"] for r in cs.water_leak_costs(d, cs.CostRates.from_settings())["rules"]["rows"]]
    assert keys == ["now", "once", "alt"]


def test_combine_rules_and_basis():
    rates = cs.CostRates.from_settings()
    a = cs.water_leak_costs(wl.to_readings(_incidents()), rates)
    both = cs.combine_rules([a["rules"], a["rules"]])
    assert both["rows"][0]["per_year"] == pytest.approx(2 * a["rules"]["rows"][0]["per_year"], abs=0.02)
    bb = cs.combine_basis([a["basis"], a["basis"]])
    assert bb["alerts"] == 2 * a["basis"]["alerts"] and bb["runs"] == 2 and bb["year_factor"] is None
    assert "2 saved runs" in cost_section.basis_lines({"kind": "wl", "basis": bb})[0]


def test_every_report_shows_the_basis_and_the_rules():
    rates = cs.CostRates.from_settings()
    w = cs.water_leak_costs(wl.to_readings(_incidents()), rates)
    doc = Document()
    doc.add_paragraph("Report body")
    buf = io.BytesIO()
    doc.save(buf)
    text = [p.text for p in Document(io.BytesIO(cost_section.add_to_docx(buf.getvalue(), w))).paragraphs]
    assert cost_section.BASIS_TITLE in text and cost_section.RULES_TITLE in text
    assert any(t.startswith("Alerts: 6 (each sensor in each alert) x $250") for t in text)
    wb = Workbook()
    ws = cost_section.add_sheet(wb, w)
    vals = [c.value for row in ws.iter_rows() for c in row if c.value is not None]
    assert cost_section.RULES_TITLE in vals and any(str(v).startswith("Charged once per alert") for v in vals)

    ts = pd.DataFrame({"Timestamp": pd.date_range("2025-01-01", periods=48, freq="h"), "Value": 1.0,
                       "ExtremeFlag": [False] * 40 + [True] * 8, "State": "Normal"})
    t = cs.ts_costs(ts, "AHU 1", rates)
    text = [p.text for p in Document(io.BytesIO(cost_section.add_to_docx(buf.getvalue(), t))).paragraphs]
    assert cost_section.BASIS_TITLE in text and cost_section.RULES_TITLE not in text     # TS: basis only
    assert any(t_.startswith("Wasted energy: 8 h x") for t_ in text)


def test_summary_report_has_the_basis(tmp_path, monkeypatch):
    monkeypatch.setattr(Config, "UPLOAD_DIR", tmp_path)
    c = create_app().test_client()
    ts, wlu = _uploads(c, tmp_path)
    d = c.post("/api/summary/generate", json={"current": [ts, wlu], "format": "both"}).get_json()
    rep = next(r for r in d["reports"] if r["kind"] == "docx")
    text = [p.text for p in Document(io.BytesIO(c.get(f"/api/ai-report/file/{rep['token']}").data)).paragraphs]
    assert any(t.startswith("How the yearly cost is calculated - TS") for t in text)
    assert any(t.startswith("How the yearly cost changes with different counting rules - WL") for t in text)
    assert any(t.startswith("Alerts: ") for t in text) and any(t.startswith("Wasted energy: ") for t in text)
    from openpyxl import load_workbook
    rep = next(r for r in d["reports"] if r["kind"] == "xlsx")
    wb = load_workbook(io.BytesIO(c.get(f"/api/ai-report/file/{rep['token']}").data))
    assert "Cost basis WL" in wb.sheetnames and "Cost basis TS" in wb.sheetnames
    vals = [c_.value for row in wb["Cost basis WL"].iter_rows() for c_ in row if c_.value is not None]
    assert "Counting rule" in vals and any(str(v).startswith("Charged once per alert") for v in vals)


def test_cost_report_files_have_the_basis():
    from openpyxl import load_workbook
    from app.services import cost_report
    w = cs.water_leak_costs(wl.to_readings(_incidents()), cs.CostRates.from_settings())
    text = [p.text for p in Document(io.BytesIO(cost_report.build_docx(w, "Tower"))).paragraphs]
    assert cost_section.BASIS_TITLE in text and cost_section.RULES_TITLE in text
    wb = load_workbook(io.BytesIO(cost_report.build_xlsx(w, "Tower")))
    assert "Counting rules" in wb.sheetnames
    assert cost_section.BASIS_TITLE in [c.value for c in wb["Assumptions"]["A"]]
