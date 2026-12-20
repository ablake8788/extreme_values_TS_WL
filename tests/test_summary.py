"""Analytics TS & WL Summary tab: the report generator, its Word / Excel files and the saved summaries."""
import io

import numpy as np
import pandas as pd
import pytest

from app import create_app
from app.config import Config
from app.services import analytics_summary as asum
from app.services import summary_store as st
from tests.test_water_leak import ROWS, incident_file


def ts_file(path, n=96 * 21):
    t = pd.date_range("2025-03-03", periods=n, freq="15min")
    h = t.hour.values
    occ = (h >= 7) & (h < 18) & (t.dayofweek.values < 5)
    v = 70 + np.where(occ, 3.0, -2.0) + np.random.default_rng(1).normal(0, 0.3, n)
    pd.DataFrame({"DateTime": t, "Customer": "Acme", "Site": "Tower", "Network Id": "NET-7", "AHU 1 [F]": v.round(2)}
                 ).to_csv(path, index=False)
    return path


def _uploads(c, tmp_path):
    with open(ts_file(tmp_path / "ahu.csv"), "rb") as f:
        ts = c.post("/api/upload", data={"file": (io.BytesIO(f.read()), "ahu.csv")}).get_json()
    with open(incident_file(tmp_path / "leaks.xlsx", ROWS * 3), "rb") as f:
        wl = c.post("/api/wl/upload", data={"file": (io.BytesIO(f.read()), "leaks.xlsx")}).get_json()
    return (
        {"kind": "ts", "body": {"token": ts["token"], "timestamp_column": "DateTime", "value_column": "AHU 1 [F]",
                                "filters": {"Site": "__all__"}}},
        {"kind": "wl", "body": {"token": wl["token"], "timestamp_column": "DateTime", "value_column": "Leak minutes",
                                "filters": {"Sensor group": "__all__", "Sensor name": "__all__"}}},
    )


def test_generate_summary_word_excel(tmp_path, monkeypatch):
    monkeypatch.setattr(Config, "UPLOAD_DIR", tmp_path)
    c = create_app().test_client()
    ts, wl = _uploads(c, tmp_path)
    r = c.post("/api/summary/generate", json={
        "current": [ts, wl], "description": "Q4 review", "format": "both",
        "client": {"lcp_ms": 600, "cls": 0.05, "inp_ms": 90, "longest_task_ms": 150, "page_kb": 600, "requests": 25}})
    d = r.get_json()
    assert r.status_code == 200, d
    s = d["summary"]
    assert [x["area"] for x in s["scorecard"]] == [
        "Speed of the analyses", "Page loading and responsiveness", "Data volume and memory", "Calculation accuracy",
        "Detection quality", "Cost and savings model", "Security and reliability"]
    assert all(x["rating"] in ("Meets", "Close", "Below", "Not measured") for x in s["scorecard"])
    assert s["customer"] == "Acme" and "Tower" in s["site"] and s["network_id"] == "NET-7"
    assert s["exec"]["verdict"] and len(s["exec"]["kpis"]) == 6 and s["description"] == "Q4 review"
    acc = next(x for x in s["scorecard"] if x["area"] == "Calculation accuracy")
    assert acc["rating"] == "Meets"                                    # independent recalculation matches
    assert {x["kind"] for x in d["reports"]} == {"docx", "xlsx"} and all(x["size"] > 8000 for x in d["reports"])
    word = next(x for x in d["reports"] if x["kind"] == "docx")
    blob = c.get(f"/api/ai-report/file/{word['token']}").data
    from docx import Document
    text = "\n".join(p.text for p in Document(io.BytesIO(blob)).paragraphs)
    for h in ("Executive summary", "1. Scorecard against industry references", "2. What was tested and how",
              "3. Speed of the analyses", "4. Page loading and responsiveness", "5. Scale, memory and data volume",
              "6. Accuracy and detection quality", "7. Cost and savings figures",
              "8. Reliability, security and maintainability", "9. Recommendations", "10. Limits of this review and sources"):
        assert h in text, h
    xl = next(x for x in d["reports"] if x["kind"] == "xlsx")
    from openpyxl import load_workbook
    wb = load_workbook(io.BytesIO(c.get(f"/api/ai-report/file/{xl['token']}").data))
    assert wb.sheetnames[:3] == ["Summary", "Tested", "Speed"] and "Recommendations" in wb.sheetnames
    # print view works like the other reports
    assert c.get(f"/api/ai-report/print/{word['token']}").status_code == 200


def test_generate_needs_a_source_and_a_live_upload(tmp_path, monkeypatch):
    monkeypatch.setattr(Config, "UPLOAD_DIR", tmp_path)
    c = create_app().test_client()
    r = c.post("/api/summary/generate", json={"current": [], "runs": []})
    assert r.status_code == 400 and "at least one" in r.get_json()["error"]
    r = c.post("/api/summary/generate", json={"current": [{"kind": "ts", "body": {"token": "gone", "value_column": "x"}}]})
    assert r.status_code == 400 and "expired" in r.get_json()["error"]


def test_detection_finds_schedule_hour_flags():
    n = 96 * 28
    t = pd.date_range("2025-03-03", periods=n, freq="15min")
    flag = np.zeros(n, bool)
    flag[(t.hour == 7) & (t.minute == 0)] = True                       # flags right at the morning switch
    flag[::500] = True
    v = 70 + np.where((t.hour >= 7) & (t.hour < 18), 4.0, -2.0)
    d = asum.detection(pd.DataFrame({"Timestamp": t, "Value": v, "ExtremeFlag": flag, "AbnormalChangeFlag": False}))
    assert d["schedule_share"] > 50 and 7 in d["schedule_hours"]
    assert d["episodes_per_sensor_day"] > 0 and d["alarm_per_hour"] == pytest.approx(d["episodes_per_sensor_day"] / 24, rel=0.01)


def test_saved_runs_are_measured(monkeypatch):
    from app.services import history_reader as hr
    t = pd.date_range("2025-01-01", periods=400, freq="h")
    table = pd.DataFrame({"Timestamp": t, "Value": 70 + np.sin(np.arange(400) / 5), "ExtremeFlag": False,
                          "AbnormalChangeFlag": False, "State": "Normal"})
    info = {"ValueColumn": "AHU 2 [F]", "SiteName": "Tower", "Customer": "Acme", "NetworkId": "N1", "FileName": "a.csv",
            "ChannelName": "AHU 2", "ParametersJson": {"baseline_method": "sametime", "window_size": 24}}
    monkeypatch.setattr(hr, "schema_v12", lambda: True)
    monkeypatch.setattr(hr, "run_info", lambda rid, v12=None: dict(info))
    monkeypatch.setattr(hr, "load_table", lambda rid, a=None, b=None, outside=False: table.copy())
    monkeypatch.setattr(hr, "cost_analysis", lambda rid, a=None, b=None, rates=None: {
        "kind": "ts", "totals": {"total": 10.0, "per_year": 100.0, "savings_per_year": 70.0, "abnormal_hours": 5},
        "period_start": "2025-01-01", "period_end": "2025-01-17"})
    out = asum.measure_runs([3, 4])
    assert len(out) == 1 and out[0]["kind"] == "ts" and out[0]["run_ids"] == [3, 4]
    g = out[0]
    assert g["readings"] == 800 and g["sensors"] == 2 and g["customer"] == "Acme" and g["network_id"] == "N1"
    assert g["recalc"]["series"] == 2 and g["recalc"]["ok"] == g["recalc"]["total"] > 0
    assert g["cost"]["savings_per_year"] == 140.0
    s = asum.build_summary(out)
    assert s["ts_sources"] == 1 and s["wl_sources"] == 0 and s["readings"] == 800


class FakeStore:
    def __init__(self):
        self.rows = {}

    def save(self, summary, name, content, summary_id=None, user=None):
        sid = summary_id or len(self.rows) + 1
        r = self.rows.setdefault(sid, {"SummaryReportId": sid, "Customer": summary["customer"], "SiteName": summary["site"],
                                       "NetworkId": summary["network_id"], "Description": summary["description"],
                                       "SummaryText": summary["summary_text"], "TestedText": summary["tested_text"]})
        r["docx" if name.endswith(".docx") else "xlsx"] = (name, content)
        return sid

    def list_reports(self, *a, **k):
        return [dict(r, WordFileName=(r.get("docx") or (None,))[0], ExcelFileName=(r.get("xlsx") or (None,))[0],
                     docx=None, xlsx=None) for r in self.rows.values()]

    def file(self, sid, kind):
        return self.rows[sid][kind]


def test_save_list_and_open_saved_summaries(tmp_path, monkeypatch):
    monkeypatch.setattr(Config, "UPLOAD_DIR", tmp_path)
    fake = FakeStore()
    for name in ("save", "list_reports", "file"):
        monkeypatch.setattr(st, name, getattr(fake, name))
    c = create_app().test_client()
    ts, _ = _uploads(c, tmp_path)
    d = c.post("/api/summary/generate", json={"current": [ts], "format": "both", "description": "Board pack"}).get_json()
    tok = {x["kind"]: x["token"] for x in d["reports"]}
    a = c.post("/api/summary/save", json={"token": tok["docx"]}).get_json()
    b = c.post("/api/summary/save", json={"token": tok["xlsx"]}).get_json()
    assert a["summary_id"] == b["summary_id"] == 1                     # both files go to the same saved report
    rows = c.get("/api/summary/list?start=2025-01-01&end=2030-01-01").get_json()["reports"]
    assert len(rows) == 1 and rows[0]["Description"] == "Board pack" and rows[0]["NetworkId"] == "NET-7"
    assert rows[0]["WordFileName"].endswith(".docx") and rows[0]["ExcelFileName"].endswith(".xlsx")
    f = c.post("/api/summary/1/file/docx").get_json()
    assert f["kind"] == "docx" and f["size"] > 8000
    assert c.get(f"/api/ai-report/file/{f['token']}").status_code == 200
    assert c.post("/api/summary/save", json={"token": "nope"}).status_code == 404


def test_store_sql_shapes(monkeypatch):
    """The INSERT has as many ? as values; the list filters by dates and text; similar = same customer/site/network."""
    seen = []

    def q(sql, *p):
        seen.append((sql, p))
        if "OBJECT_ID" in sql:
            return [{"T": 1}]
        if "WHERE SummaryReportId = ?" in sql and "Customer, SiteName, NetworkId FROM" in sql:
            return [{"Customer": "Acme", "SiteName": "Tower", "NetworkId": None}]
        return []

    def ex(sql, *p):
        seen.append((sql, p))
        return 9
    monkeypatch.setattr(st, "_query", q)
    monkeypatch.setattr(st, "_execute", ex)
    summ = {"customer": "Acme", "site": "Tower", "network_id": "N", "description": "d", "summary_text": "s",
            "tested_text": "t", "generated_at": "2026-12-13 19:00", "period_start": "2026-01-01", "period_end": "2026-02-01",
            "ratings": {"a": "Meets"}, "exec": {"verdict": "Meets industry standards"}, "cost_rows": [{"savings_per_year": 5}],
            "sources": [{"type": "current", "kind": "ts"}]}
    assert st.save(summ, "x.docx", b"123") == 9
    sql, p = seen[-1]
    assert sql.count("?") == len(p) and "WordContent" in sql
    st.save(summ, "x.xlsx", b"1", summary_id=9)
    assert "UPDATE ta.SummaryReport SET ExcelFileName" in seen[-1][0]
    st.list_reports("2026-01-01", "2026-12-31", "Ac", None, None, "board")
    sql, p = seen[-1]
    assert sql.count("?") == len(p) and p[4] == "%Ac%" and p[-1] == "%board%"
    st.list_reports(similar_to=9)
    assert "Customer = ?" in seen[-1][0] and seen[-1][1][0] == "Acme"


def test_source_without_readings_in_the_period_is_left_out(tmp_path, monkeypatch):
    """The report period misses one analysis: the report is built from the others and says what was left out;
    when nothing is left, the error gives each source's own dates."""
    monkeypatch.setattr(Config, "UPLOAD_DIR", tmp_path)
    c = create_app().test_client()
    ts, wl = _uploads(c, tmp_path)                       # TS: March 2025, WL: January 2025
    d = c.post("/api/summary/generate", json={"current": [ts, wl], "start": "2025-03-01", "end": "2025-12-31",
                                              "format": "docx"}).get_json()
    assert d["summary"]["readings"] > 0 and len(d["summary"]["left_out"]) == 1
    assert "WL analysis (leaks.xlsx)" in d["summary"]["left_out"][0] and "runs from 2025-01-01" in d["summary"]["left_out"][0]
    r = c.post("/api/summary/generate", json={"current": [ts, wl], "start": "2030-01-01", "format": "docx"})
    e = r.get_json()["error"]
    assert r.status_code == 400 and "Nothing to report" in e and "ahu.csv" in e and "leaks.xlsx" in e
