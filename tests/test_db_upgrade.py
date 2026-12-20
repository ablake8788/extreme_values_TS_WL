"""db_upgrade: splitting scripts on GO, and running only the upgrades whose objects are missing."""
import re

from app.services import db_upgrade as du


class Cur:
    def __init__(self, present, cols=True):
        self.present = set(present)
        self.cols = cols
        self.ran = []
        self.messages = []
        self._row = None

    def execute(self, sql, *params):
        if sql.startswith("SELECT OBJECT_ID"):
            self._row = (1 if params[0] in self.present else None,)
        elif sql.startswith("SELECT COL_LENGTH"):
            if params[0] == "ta.AppUser":                       # version 1.6 / 1.9 columns
                self._row = (4 if f"ta.AppUser.{params[1]}" in self.present else None,)
            else:
                self._row = (4 if self.cols else None,)
        else:
            self.ran.append(sql)
            for name in re.findall(r"CREATE (?:TABLE|OR ALTER VIEW) (ta\.\w+)", sql):
                self.present.add(name)
            if "ADD AllowedTabs" in sql:
                self.present.add("ta.AppUser.AllowedTabs")
            if "ADD MustChangePassword" in sql:
                self.present.add("ta.AppUser.MustChangePassword")
        return self

    def fetchone(self):
        return self._row

    def nextset(self):
        return False


BASE = [n for n, k in du.OBJECTS if n not in
        ("ta.SummaryReport", "ta.vw_SummaryReport", "ta.CostResult", "ta.vw_CostResult", "ta.vw_CostBySiteMonth",
         "ta.AppUser", "ta.AppUserAudit", "ta.vw_AppUser", "ta.AppUser.AllowedTabs",
         "ta.AppUserCustomer", "ta.vw_AppUserCustomer", "ta.ActivityLog", "ta.vw_ActivityLog",
         "ta.AppUser.MustChangePassword")]


def test_batches_split_on_go_and_use_the_configured_database():
    sql = "USE PBI_Projects;\nGO\n-- only a comment\nGO\n/* note */\nGO\nPRINT 'a';\ngo\nSELECT 1\n"
    assert du.batches(sql, "OtherDb") == ["USE [OtherDb];", "PRINT 'a';", "SELECT 1"]


def test_upgrade_runs_1_3_to_1_5_on_a_1_2_database():
    cur = Cur(BASE)
    out = []
    assert du.upgrade(cur, "PBI_Projects", out.append)
    assert any(l.startswith("OK   version 1.3") for l in out)
    assert any(l.startswith("OK   version 1.4") for l in out)
    assert any(l.startswith("OK   version 1.5") for l in out)
    assert any(l.startswith("OK   version 1.6") for l in out)
    assert any(l.startswith("OK   version 1.7") for l in out)
    assert any(l.startswith("OK   version 1.8") for l in out)
    assert any(l.startswith("OK   version 1.9") for l in out)
    assert any("CREATE TABLE ta.CostResult" in s for s in cur.ran)
    assert any("CREATE TABLE ta.AppUser (" in s for s in cur.ran)
    assert du.check(cur, out.append) == []


def test_upgrade_skips_what_is_there():
    cur = Cur([n for n, _ in du.OBJECTS])
    out = []
    assert du.upgrade(cur, "PBI_Projects", out.append)
    assert cur.ran == []
    assert [l[:4] for l in out] == ["SKIP"] * 7


def test_only_1_4_when_1_3_is_there():
    cur = Cur(BASE + ["ta.SummaryReport", "ta.vw_SummaryReport"])
    out = []
    assert du.upgrade(cur, "PBI_Projects", out.append)
    assert out[0].startswith("SKIP version 1.3") and out[1].startswith("RUN  version 1.4")
    assert not any("ta.SummaryReport (" in s and "CREATE TABLE" in s for s in cur.ran)


def test_old_database_is_not_touched():
    cur = Cur(BASE, cols=False)
    out = []
    assert not du.upgrade(cur, "PBI_Projects", out.append)
    assert cur.ran == [] and out[0].startswith("BAD  the database is older than 1.2")


def test_no_history_tables():
    cur = Cur([])
    out = []
    assert not du.upgrade(cur, "PBI_Projects", out.append)
    assert "00_full_database_build.sql" in out[0]


def test_check_lists_missing_objects():
    cur = Cur(BASE)
    out = []
    missing = du.check(cur, out.append)
    assert "ta.CostResult (U)" in missing and out[0].startswith("BAD  database objects: 18 of 32")


def test_only_1_5_on_a_1_4_database():
    cur = Cur([n for n, _ in du.OBJECTS if n not in ("ta.AppUser", "ta.AppUserAudit", "ta.vw_AppUser", "ta.AppUser.AllowedTabs",
         "ta.AppUserCustomer", "ta.vw_AppUserCustomer", "ta.ActivityLog", "ta.vw_ActivityLog",
         "ta.AppUser.MustChangePassword")])
    out = []
    assert du.upgrade(cur, "PBI_Projects", out.append)
    assert out[2].startswith("RUN  version 1.5") and out[-1].startswith("OK   version 1.9")


def test_only_1_6_on_a_1_5_database():
    cur = Cur([n for n, _ in du.OBJECTS if n not in ("ta.AppUser.AllowedTabs", "ta.AppUserCustomer", "ta.vw_AppUserCustomer",
                                                    "ta.ActivityLog", "ta.vw_ActivityLog", "ta.AppUser.MustChangePassword")])
    out = []
    assert du.upgrade(cur, "PBI_Projects", out.append)
    assert out[3].startswith("RUN  version 1.6") and out[-1].startswith("OK   version 1.9")
