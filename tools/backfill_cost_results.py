"""
backfill_cost_results.py - fills ta.CostResult (cost and savings of each saved run, for SQL / Power BI)
for runs saved before the table existed, or recalculates all runs after the [costs] rates changed.

  .venv\\Scripts\\python.exe tools\\backfill_cost_results.py          runs without cost rows
  .venv\\Scripts\\python.exe tools\\backfill_cost_results.py --all    every run (new rates)

Needs database\\reports\\05_cost_results_v1_4.sql run once. The same is on the app's
Analytics TS & WL Summary tab: "Update cost results (Power BI)".
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))


def main() -> int:
    from app import create_app
    from app.services import cost_results
    every = "--all" in sys.argv
    with create_app().app_context():
        print("Recalculating the cost results of every saved run..." if every
              else "Filling the cost results of saved runs that have none yet...")
        try:
            out = cost_results.refresh(missing_only=not every)
        except Exception as exc:  # noqa: BLE001
            print(f"STOPPED: {exc}")
            return 1
    print(f"  runs updated: {out['done']}   rows written: {out['rows']}   "
          f"without cost figures: {out['skipped']}   failed: {out['failed']}")
    for e in out["errors"]:
        print(f"  - {e}")
    print("SQL / Power BI: SELECT * FROM ta.vw_CostBySiteMonth ORDER BY MonthStart DESC;")
    return 1 if out["failed"] else 0


if __name__ == "__main__":
    sys.exit(main())
