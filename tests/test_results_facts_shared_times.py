"""AI report facts from results where several sensors share the same timestamps (WL daily rows,
multi-sensor TS): the reading interval must not become 0 (OverflowError: float infinity)."""
import numpy as np
import pandas as pd

from app.services.results_facts import compute_facts


def test_shared_timestamps_do_not_overflow():
    days = pd.date_range("2025-01-01", periods=60, freq="D").delete(30)          # one missing day = a gap
    rows = [{"Timestamp": d, "Value": float((i * 7 + k) % 5), "Sensor name": f"s{k}"}
            for i, d in enumerate(days) for k in range(6)]                       # 6 sensors per day
    df = pd.DataFrame(rows)
    df["State"] = "Normal"
    f = compute_facts(df, location="Tower", units="")
    assert f is not None


def test_all_same_timestamp_is_handled():
    df = pd.DataFrame({"Timestamp": [pd.Timestamp("2025-01-01")] * 30, "Value": np.arange(30.0)})
    compute_facts(df, location="x")
