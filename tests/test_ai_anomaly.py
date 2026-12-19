"""AI anomaly score (services/ai_anomaly.py): the NumPy Isolation Forest, the report section and sheet."""
import io

import numpy as np
import pandas as pd
from docx import Document
from openpyxl import Workbook

from app.services import ai_anomaly as A


def _table(n=3000, spikes=(500, 1500, 2500), seed=1, sensors=1):
    rng = np.random.default_rng(seed)
    parts, groups = [], []
    for k in range(sensors):
        ts = pd.date_range("2025-01-01", periods=n, freq="15min")
        v = 70 + 10 * k + 2 * np.sin(np.arange(n) / 96 * 2 * np.pi) + rng.normal(0, 0.3, n)
        for i, s in zip(spikes, (6, -5, 7)):
            v[i] += s
        t = pd.DataFrame({"Timestamp": ts, "Value": v})
        t["MovingAverage"] = t.Value.rolling(20, 1).mean()
        t["ZScore"] = (t.Value - t.MovingAverage) / t.Value.rolling(20, 2).std()
        t["ROC"] = t.Value.diff()
        t["ROC_ZScore"] = (t.ROC - t.ROC.rolling(20).mean()) / t.ROC.rolling(20).std()
        t["TimeGap_min"] = 15.0
        t["ExtremeFlag"] = t.ZScore.abs() > 3
        t["State"] = np.where(t.ExtremeFlag, "Extreme", "Normal")
        parts.append(t)
        groups.append({"group": f"Sensor {k + 1}", "row_count": n})
    out = pd.concat(parts, ignore_index=True)
    if sensors > 1:
        out.attrs["series_groups"] = groups
    return out


def test_planted_spikes_score_highest():
    t = _table()
    sc = A.scores(t)
    top = set(sc["AIAnomalyScore"].nlargest(3).index)
    assert top == {500, 1500, 2500}
    assert sc.loc[[500, 1500, 2500], "AIAnomalyFlag"].all()
    assert sc["AIAnomalyScore"].between(0, 1).all()
    assert sc["AIAnomalyScore"].median() < 0.55               # ordinary readings score about 0.5


def test_same_data_same_scores():
    t = _table(n=800, spikes=(100, 400, 700))
    a, b = A.scores(t)["AIAnomalyScore"], A.scores(t)["AIAnomalyScore"]
    assert a.equals(b)


def test_clean_data_flags_few():
    t = _table(spikes=())
    assert A.scores(t)["AIAnomalyFlag"].sum() <= 30           # at most the 1 % contamination, usually far fewer


def test_per_sensor_scaling_and_summary():
    t = _table(n=1000, spikes=(200, 500, 800), sensors=3)
    res = A.analyze(t, "ts")
    assert res["n"] == 3000 and res["flagged"] >= 9
    assert {r["sensor"] for r in res["flagged_rows"][:9]} == {"Sensor 1", "Sensor 2", "Sensor 3"}
    assert res["both"] + res["ai_only"] == res["flagged"]
    assert len(res["by_sensor"]) == 3
    head, rows = A.top_table(res)
    assert head[1] == "Sensor" and len(rows) == 10


def test_too_few_readings_and_switched_off():
    res = A.analyze(_table(n=10, spikes=()), "wl")
    assert "error" in res and "sensor-day" in res["error"]
    assert A.analyze(_table(n=100, spikes=()), "ts", A.Settings(enabled=False)) is None


def test_docx_section_and_sheet():
    doc = Document()
    doc.add_heading("Report", 1)
    doc.add_paragraph("Body")
    doc.add_paragraph("Generated 2026-12-17 09:00 by Titanium Analytics")
    buf = io.BytesIO()
    doc.save(buf)
    res = A.analyze(_table(), "ts")
    out = Document(io.BytesIO(A.add_to_docx(buf.getvalue(), res)))
    texts = [p.text for p in out.paragraphs]
    assert "AI anomaly score" in texts and "How the AI anomaly score works" in texts
    assert texts[-1].startswith("Generated ")                  # the closing line stays last
    assert len(out.inline_shapes) == 1                         # the score chart
    wb = Workbook()
    ws = A.add_sheet(wb, res, 1)
    assert wb.sheetnames[1] == "AI anomaly score" and ws.max_row > 20
    assert A.add_to_docx(b"x", None) == b"x"


def test_summary_row_is_json_safe():
    import json
    row = A.summary_row(A.analyze(_table(n=600, spikes=(100, 300, 500)), "ts"))
    json.dumps(row)
    assert row["top"] and row["lead"].startswith("The AI model scored all 600 readings")


# ---------------------------------------------------------------- the page, the switch, the TS-tab guard
def _app(tmp_path, monkeypatch):
    from app import create_app
    from app.config import Config
    monkeypatch.setattr(Config, "UPLOAD_DIR", tmp_path)
    return create_app().test_client()


def test_page_rows_carry_the_score_and_switch_turns_it_off(tmp_path, monkeypatch):
    from tests.test_summary import _uploads
    c = _app(tmp_path, monkeypatch)
    ts, _ = _uploads(c, tmp_path)
    d = c.post("/api/analyze", json=ts["body"]).get_json()
    assert "AIAnomalyScore" in d["rows"][0] and "AIAnomalyFlag" in d["rows"][0]
    assert d["ai"]["n"] == len(d["rows"]) and d["ai"]["flagged"] == sum(r["AIAnomalyFlag"] for r in d["rows"])
    off = c.post("/api/analyze", json=dict(ts["body"], ai_score="0")).get_json()
    assert "AIAnomalyScore" not in off["rows"][0] and "ai" not in off
    assert A.for_analysis({"ai_score": "0"}, _table(n=100, spikes=())) is None


def test_large_result_views_carry_the_score(tmp_path, monkeypatch):
    from app.config import Config
    from tests.test_summary import _uploads
    monkeypatch.setattr(Config, "LARGE_RESULT_ROWS", 5)
    c = _app(tmp_path, monkeypatch)
    _, wl = _uploads(c, tmp_path)
    d = c.post("/api/analyze", json=wl["body"]).get_json()
    assert d.get("large") and "ai" in d                          # 18 sensor-days: too few to score
    assert "error" in d["ai"] and "AIAnomalyScore" not in d["rows"][0]


def test_ts_tab_refuses_a_raw_leak_file(tmp_path, monkeypatch):
    from tests.test_water_leak import ROWS, incident_file
    c = _app(tmp_path, monkeypatch)
    with open(incident_file(tmp_path / "leaks.xlsx", ROWS), "rb") as f:
        r = c.post("/api/upload", data={"file": (io.BytesIO(f.read()), "leaks.xlsx")})
    assert r.status_code == 400 and "WL Analysis tab" in r.get_json()["error"]
    assert not list(tmp_path.glob("*.xlsx"))[1:]                 # only the test's own file: the upload was removed
    with open(incident_file(tmp_path / "leaks2.xlsx", ROWS), "rb") as f:
        assert c.post("/api/wl/upload", data={"file": (io.BytesIO(f.read()), "leaks.xlsx")}).status_code == 200
