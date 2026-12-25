"""
user_store.py - the app's sign-ins, kept in the history database (PBI_Projects):
ta.AppUser (one row per person) and ta.AppUserAudit (sign-ins and changes).
Made by database/reports/06_security_users_v1_5.sql (db_upgrade version 1.5).

Roles:  admin   everything, including the Security tab where users are managed
        client  the analytics and all its reports, without the admin and maintenance
                parts (security.py CLIENT_BLOCKED / CLIENT_HIDDEN), and only the tab pages
                the admin chose for them (AllowedTabs, version 1.6): TS, WL or both, and only the
                data of their customers (ta.AppUserCustomer, version 1.7) plus the runs they saved

Only password hashes are stored (werkzeug), never the password. The admin and client
passwords in config.local.ini keep working next to these users, so the app can always
be opened to add the first user, or when the database is down.
"""
from __future__ import annotations

import re
from datetime import datetime

from werkzeug.security import check_password_hash, generate_password_hash

from .history_db import HistoryDbError, connect, load_history_settings

ROLES = ("admin", "client")
# the tab pages a client can be given (keys as in history.js), in tab order
CLIENT_TABS = {
    "analysis": "TS Analysis",
    "history": "TS History",
    "wl_analysis": "WL Analysis",
    "wl_history": "WL History",
    "summary": "Analytics Summary",
}
# rights next to the pages, ticked in the same place on the Security tab and kept in the same column
CLIENT_RIGHTS = {"api": "API load"}               # step 1 "API" on TS / WL Analysis, their customers' sites only
CLIENT_ACCESS = {**CLIENT_TABS, **CLIENT_RIGHTS}
MIN_PASSWORD = 10
_NAME = re.compile(r"^[A-Za-z0-9._@-]{3,80}$")
_EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
_COLS = ("AppUserId", "UserName", "DisplayName", "Email", "RoleName", "IsActive", "AllowedTabs", "MustChangePassword",
         "LastLoginAt", "CreatedAt", "CreatedBy", "UpdatedAt", "UpdatedBy")
_SELECT = "SELECT " + ", ".join(_COLS) + " FROM ta.AppUser"
_DUMMY_HASH = generate_password_hash("not-a-real-password")   # same work for unknown user names


class UserStoreError(ValueError):
    """A message that is safe to show (no passwords)."""


# ------------------------------------------------------------------ connection
def enabled() -> bool:
    try:
        return load_history_settings().enabled
    except Exception:                               # noqa: BLE001 - bad settings = off
        return False


def _connect():
    s = load_history_settings()
    if not s.enabled:
        raise UserStoreError("The history database is off ([history] enabled = true in config.local.ini "
                             "turns it on). The users are kept there.")
    try:
        return connect(s)
    except HistoryDbError as exc:
        raise UserStoreError(str(exc)) from exc


def _ready(cur) -> None:
    if cur.execute("SELECT OBJECT_ID(N'ta.AppUser', N'U')").fetchone()[0] is None:
        raise UserStoreError("The users table ta.AppUser is not in the database yet. Run "
                             ".venv\\Scripts\\python.exe -m app.services.db_upgrade (version 1.6).")
    if cur.execute("SELECT COL_LENGTH(N'ta.AppUser', N'AllowedTabs')").fetchone()[0] is None:
        raise UserStoreError("The database needs version 1.6 (client pages, ta.AppUser.AllowedTabs). Run "
                             ".venv\\Scripts\\python.exe -m app.services.db_upgrade.")
    if cur.execute("SELECT COL_LENGTH(N'ta.AppUser', N'MustChangePassword')").fetchone()[0] is None:
        raise UserStoreError("The database needs version 1.9 (temporary passwords, ta.AppUser.MustChangePassword). Run "
                             ".venv\\Scripts\\python.exe -m app.services.db_upgrade.")
    if cur.execute("SELECT OBJECT_ID(N'ta.AppUserCustomer', N'U')").fetchone()[0] is None:
        raise UserStoreError("The database needs version 1.7 (client customers, ta.AppUserCustomer). Run "
                             ".venv\\Scripts\\python.exe -m app.services.db_upgrade.")


def status() -> dict:
    """For the Security tab: is the user database there, and how many users."""
    if not enabled():
        return {"enabled": False, "ready": False,
                "message": "The history database is off ([history] enabled = true turns it on)."}
    try:
        cn = _connect()
        try:
            cur = cn.cursor()
            _ready(cur)
            n = cur.execute("SELECT COUNT(*) FROM ta.AppUser").fetchone()[0]
        finally:
            cn.close()
    except UserStoreError as exc:
        return {"enabled": True, "ready": False, "message": str(exc)}
    except Exception as exc:                        # noqa: BLE001
        return {"enabled": True, "ready": False, "message": f"User database not available: {str(exc)[:200]}"}
    return {"enabled": True, "ready": True, "users": int(n), "message": ""}


# ------------------------------------------------------------------ helpers
def _iso(v):
    return v.isoformat(sep=" ", timespec="minutes") if isinstance(v, datetime) else v


def tabs_list(value) -> list[str]:
    """AllowedTabs from the database -> the client's pages in tab order (NULL / empty = all)."""
    keys = [k.strip() for k in str(value or "").split(",") if k.strip() in CLIENT_ACCESS]
    return [k for k in CLIENT_ACCESS if k in keys] or list(CLIENT_ACCESS)


def _check_tabs(tabs):
    """None = leave as it is; a list of page keys -> the stored text (all pages -> NULL)."""
    if tabs is None:
        return None
    if isinstance(tabs, str):
        tabs = tabs.split(",")
    keys = [k for k in CLIENT_ACCESS if k in {str(t).strip() for t in tabs}]
    if not set(keys) & set(CLIENT_TABS):
        raise UserStoreError("Give the client at least one page (TS Analysis, TS History, WL Analysis, WL History or Summary).")
    return "" if len(keys) == len(CLIENT_ACCESS) else ",".join(keys)     # "" = all (stored as NULL)


def _row(r) -> dict:
    d = {c: _iso(v) for c, v in zip(_COLS, r)}
    d["IsActive"] = bool(d["IsActive"])
    d["MustChangePassword"] = bool(d.get("MustChangePassword"))
    d["AllowedTabs"] = tabs_list(d["AllowedTabs"])
    return d


def _customers_of(cur, user_ids) -> dict:
    """{user id: [customer, ...]} for these users."""
    ids = [int(i) for i in user_ids]
    if not ids:
        return {}
    out = {i: [] for i in ids}
    marks = ", ".join("?" * len(ids))
    for uid, cust in cur.execute(f"SELECT AppUserId, Customer FROM ta.AppUserCustomer WHERE AppUserId IN ({marks}) "
                                 "ORDER BY Customer", *ids).fetchall():
        out.setdefault(uid, []).append(cust)
    return out


def _with_customers(cur, users: list[dict]) -> list[dict]:
    cs = _customers_of(cur, [u["AppUserId"] for u in users])
    for u in users:
        u["Customers"] = cs.get(u["AppUserId"], [])
    return users


def _check_customers(customers):
    """None = leave as it is; a list of customer names -> cleaned, without duplicates."""
    if customers is None:
        return None
    if isinstance(customers, str):
        customers = customers.split("\n")
    seen, out = set(), []
    for c in customers:
        c = str(c or "").strip()[:200]
        if c and c.lower() not in seen:
            seen.add(c.lower())
            out.append(c)
    return out


def _set_customers(cur, user_id: int, customers: list[str], by: str) -> None:
    cur.execute("DELETE FROM ta.AppUserCustomer WHERE AppUserId = ?", int(user_id))
    for c in customers:
        cur.execute("INSERT INTO ta.AppUserCustomer (AppUserId, Customer, AddedBy) VALUES (?, ?, ?)",
                    int(user_id), c, _clean(by, 80))


def customer_names() -> list[str]:
    """The customers in the history database (ta.Sensor.Customer), to choose from on the Security tab."""
    cn = _connect()
    try:
        cur = cn.cursor()
        if cur.execute("SELECT COL_LENGTH(N'ta.Sensor', N'Customer')").fetchone()[0] is None:
            return []
        return [r[0] for r in cur.execute("SELECT DISTINCT LTRIM(RTRIM(Customer)) FROM ta.Sensor "
                                          "WHERE Customer IS NOT NULL AND LTRIM(RTRIM(Customer)) <> '' "
                                          "ORDER BY 1").fetchall()]
    finally:
        cn.close()


def _audit(cur, user_id, user_name: str, action: str, by: str, detail: str = "") -> None:
    cur.execute("INSERT INTO ta.AppUserAudit (AppUserId, UserName, Action, Detail, DoneBy) VALUES (?, ?, ?, ?, ?)",
                user_id, user_name[:80], action[:30], (detail or None) and detail[:400], (by or "")[:80] or None)


def _check_role(role: str) -> str:
    role = str(role or "").strip().lower()
    if role not in ROLES:
        raise UserStoreError("Role must be admin or client.")
    return role


def _check_password(pw: str) -> str:
    pw = str(pw or "")
    if len(pw) < MIN_PASSWORD:
        raise UserStoreError(f"The password needs at least {MIN_PASSWORD} characters.")
    if len(pw) > 200:
        raise UserStoreError("The password is too long (200 characters at most).")
    return pw


def _clean(value, limit: int):
    value = str(value or "").strip()
    return value[:limit] or None


def _check_email(email):
    email = _clean(email, 254)
    if email and not _EMAIL.match(email):
        raise UserStoreError("That email address does not look right.")
    return email


def _other_active_admins(cur, user_id: int) -> int:
    return cur.execute("SELECT COUNT(*) FROM ta.AppUser WHERE RoleName = 'admin' AND IsActive = 1 AND AppUserId <> ?",
                       user_id).fetchone()[0]


# ------------------------------------------------------------------ reading
def list_users() -> list[dict]:
    cn = _connect()
    try:
        cur = cn.cursor()
        _ready(cur)
        return _with_customers(cur, [_row(r) for r in cur.execute(_SELECT + " ORDER BY UserName").fetchall()])
    finally:
        cn.close()


def get_user(user_id: int) -> dict | None:
    cn = _connect()
    try:
        cur = cn.cursor()
        _ready(cur)
        r = cur.execute(_SELECT + " WHERE AppUserId = ?", int(user_id)).fetchone()
        return _with_customers(cur, [_row(r)])[0] if r else None
    finally:
        cn.close()


def exists(user_name: str) -> bool:
    """Is there a user with this name (active or not)? Then only that user's own password may sign in with it."""
    user_name = str(user_name or "").strip()
    if not user_name or len(user_name) > 80:
        return False
    cn = _connect()
    try:
        cur = cn.cursor()
        if cur.execute("SELECT OBJECT_ID(N'ta.AppUser', N'U')").fetchone()[0] is None:
            return False
        return cur.execute("SELECT 1 FROM ta.AppUser WHERE UserName = ?", user_name).fetchone() is not None
    finally:
        cn.close()


def authenticate(user_name: str, password: str) -> dict | None:
    """The active user with this name and password, or None. Records the sign-in."""
    user_name = str(user_name or "").strip()
    if not user_name or not password or len(user_name) > 80:
        return None
    cn = _connect()
    try:
        cur = cn.cursor()
        _ready(cur)
        r = cur.execute(_SELECT.replace(" FROM", ", PasswordHash FROM") + " WHERE UserName = ?", user_name).fetchone()
        try:
            ok = check_password_hash(r[-1] if r else _DUMMY_HASH, password)
        except (ValueError, TypeError):
            ok = False
        if not r or not ok or not r[_COLS.index("IsActive")]:
            if r:
                _audit(cur, r[0], r[1], "login-failed", r[1], "inactive user" if ok else "wrong password")
                cn.commit()
            return None
        user = _with_customers(cur, [_row(r[:-1])])[0]
        cur.execute("UPDATE ta.AppUser SET LastLoginAt = SYSUTCDATETIME() WHERE AppUserId = ?", user["AppUserId"])
        _audit(cur, user["AppUserId"], user["UserName"], "login", user["UserName"])
        cn.commit()
        return user
    finally:
        cn.close()


# ------------------------------------------------------------------ changes (Security tab)
def create_user(user_name: str, password: str, role: str, display_name: str = "", email: str = "",
                by: str = "", tabs=None, customers=None) -> dict:
    user_name = str(user_name or "").strip()
    if not _NAME.match(user_name):
        raise UserStoreError("User name: 3 to 80 letters, digits or . _ @ - (no spaces).")
    role = _check_role(role)
    pw = _check_password(password)
    display, mail = _clean(display_name, 120), _check_email(email)
    allowed = _check_tabs(tabs) or None                       # None / "" = all pages
    custs = _check_customers(customers) or []
    cn = _connect()
    try:
        cur = cn.cursor()
        _ready(cur)
        if cur.execute("SELECT 1 FROM ta.AppUser WHERE UserName = ?", user_name).fetchone():
            raise UserStoreError(f"There is already a user called {user_name}.")
        new_id = cur.execute(
            "INSERT INTO ta.AppUser (UserName, DisplayName, Email, RoleName, PasswordHash, CreatedBy, AllowedTabs, MustChangePassword) "
            "OUTPUT INSERTED.AppUserId VALUES (?, ?, ?, ?, ?, ?, ?, 1)",          # set by an admin: temporary
            user_name, display, mail, role, generate_password_hash(pw), _clean(by, 80), allowed).fetchone()[0]
        if role == "client" and custs:
            _set_customers(cur, new_id, custs, by)
        _audit(cur, new_id, user_name, "create", by, f"role {role}, pages {allowed or 'all'}"
               + (f", customers {', '.join(custs)}" if role == "client" else ""))
        cn.commit()
        return _with_customers(cur, [_row(cur.execute(_SELECT + " WHERE AppUserId = ?", new_id).fetchone())])[0]
    except Exception:
        cn.rollback()
        raise
    finally:
        cn.close()


def update_user(user_id: int, by: str = "", self_id: int | None = None, **changes) -> dict:
    """changes: role, active, display_name, email, tabs, customers (only the ones given are changed)."""
    cn = _connect()
    try:
        cur = cn.cursor()
        _ready(cur)
        r = cur.execute(_SELECT + " WHERE AppUserId = ?", int(user_id)).fetchone()
        if not r:
            raise UserStoreError("That user does not exist (any more).")
        old = _with_customers(cur, [_row(r)])[0]
        sets, args, notes = [], [], []
        new_custs = _check_customers(changes.get("customers"))
        if new_custs is not None and sorted(c.lower() for c in new_custs) != sorted(c.lower() for c in old["Customers"]):
            _set_customers(cur, old["AppUserId"], new_custs, by)
            notes.append("customers " + (", ".join(new_custs) or "none (own runs only)"))
        if "role" in changes and changes["role"] is not None:
            role = _check_role(changes["role"])
            if role != old["RoleName"]:
                sets.append("RoleName = ?"); args.append(role); notes.append(f"role {old['RoleName']} -> {role}")
        if "active" in changes and changes["active"] is not None:
            active = bool(changes["active"])
            if active != old["IsActive"]:
                if not active and self_id is not None and int(self_id) == old["AppUserId"]:
                    raise UserStoreError("You cannot disable your own account.")
                sets.append("IsActive = ?"); args.append(1 if active else 0); notes.append("enabled" if active else "disabled")
        if "display_name" in changes and changes["display_name"] is not None:
            sets.append("DisplayName = ?"); args.append(_clean(changes["display_name"], 120)); notes.append("name")
        if "email" in changes and changes["email"] is not None:
            sets.append("Email = ?"); args.append(_check_email(changes["email"])); notes.append("email")
        if changes.get("tabs") is not None:
            allowed = _check_tabs(changes["tabs"])
            if tabs_list(allowed) != old["AllowedTabs"]:
                sets.append("AllowedTabs = ?"); args.append(allowed or None); notes.append(f"pages {allowed or 'all'}")
        if not sets:
            if notes:                                   # only the customers changed
                cur.execute("UPDATE ta.AppUser SET UpdatedAt = SYSUTCDATETIME(), UpdatedBy = ? WHERE AppUserId = ?",
                            _clean(by, 80), old["AppUserId"])
                _audit(cur, old["AppUserId"], old["UserName"], "update", by, ", ".join(notes))
                cn.commit()
                return _with_customers(cur, [_row(cur.execute(_SELECT + " WHERE AppUserId = ?", old["AppUserId"]).fetchone())])[0]
            return old
        losing_admin = old["RoleName"] == "admin" and old["IsActive"] and (
            any(n.startswith("role admin ->") for n in notes) or "disabled" in notes)
        if losing_admin and _other_active_admins(cur, old["AppUserId"]) == 0:
            raise UserStoreError("This is the last active admin in the database. Add or enable another admin first.")
        sets += ["UpdatedAt = SYSUTCDATETIME()", "UpdatedBy = ?"]
        args += [_clean(by, 80), old["AppUserId"]]
        cur.execute("UPDATE ta.AppUser SET " + ", ".join(sets) + " WHERE AppUserId = ?", *args)
        _audit(cur, old["AppUserId"], old["UserName"], "update", by, ", ".join(notes))
        cn.commit()
        return _with_customers(cur, [_row(cur.execute(_SELECT + " WHERE AppUserId = ?", old["AppUserId"]).fetchone())])[0]
    except Exception:
        cn.rollback()
        raise
    finally:
        cn.close()


def password_matches(user_id: int, password: str) -> bool:
    """Is this the user's current password? (No sign-in is recorded.)"""
    cn = _connect()
    try:
        cur = cn.cursor()
        _ready(cur)
        r = cur.execute("SELECT PasswordHash FROM ta.AppUser WHERE AppUserId = ? AND IsActive = 1", int(user_id)).fetchone()
        try:
            return bool(r) and check_password_hash(r[0], str(password or ""))
        except (ValueError, TypeError):
            return False
    finally:
        cn.close()


def change_own_password(user_id: int, current: str, new: str, by: str = "") -> None:
    """A signed-in user changes their own password (the current one is checked first)."""
    if not password_matches(user_id, current):
        raise UserStoreError("The current password is not correct.")
    if str(new or "") == str(current or ""):
        raise UserStoreError("The new password must be different from the current one.")
    set_password(user_id, new, by=by, temporary=False)


def set_password(user_id: int, password: str, by: str = "", temporary: bool = True) -> None:
    """temporary=True (an admin sets it): the user must choose their own at the next sign-in.
    temporary=False: the user chose it themselves."""
    pw = _check_password(password)
    cn = _connect()
    try:
        cur = cn.cursor()
        _ready(cur)
        r = cur.execute("SELECT UserName FROM ta.AppUser WHERE AppUserId = ?", int(user_id)).fetchone()
        if not r:
            raise UserStoreError("That user does not exist (any more).")
        cur.execute("UPDATE ta.AppUser SET PasswordHash = ?, MustChangePassword = ?, UpdatedAt = SYSUTCDATETIME(), "
                    "UpdatedBy = ? WHERE AppUserId = ?", generate_password_hash(pw), 1 if temporary else 0,
                    _clean(by, 80), int(user_id))
        _audit(cur, int(user_id), r[0], "password", by,
               "temporary password set by an admin" if temporary else "own password chosen")
        cn.commit()
    except Exception:
        cn.rollback()
        raise
    finally:
        cn.close()
