"""
repository.py - the only code that talks to the database.

  Repository            what BudgetService needs from storage
  SupabaseRepository    real storage: Supabase (Postgres + Row Level Security)
  MemoryRepository      in-memory copy for demo mode and tests

Every Supabase request runs as the logged-in user, so the database itself
(Row Level Security, see supabase/schema.sql) keeps users apart.
"""
from __future__ import annotations

import copy
import logging
from datetime import date

from errors import RepositoryError

log = logging.getLogger("budgetbuddy")

TABLES = {"fixed": "fixed_costs", "envelopes": "envelopes", "expenses": "expenses", "history": "history"}


def _num(value, default: float = 0.0) -> float:
    return default if value is None else float(value)


def normalize_state(raw: dict | None) -> dict:
    """Turns the database's column names into the shapes the service works with."""
    raw = raw or {}
    s = raw.get("settings")
    settings = None
    if s:
        settings = {"profile": s["profile"], "period": s["period"], "income": _num(s["income"]),
                    "savings_pct": _num(s["savings_pct"]), "period_start": s["period_start"]}
    return {
        "settings": settings,
        "fixed": [{"id": r["id"], "name": r["name"], "amount": _num(r["amount"])}
                  for r in raw.get("fixed") or []],
        "envelopes": [{"id": r["id"], "name": r["name"], "pct": _num(r["pct"])}
                      for r in raw.get("envelopes") or []],
        "expenses": [{"id": r["id"], "day": r["spent_on"], "category": r["category"],
                      "amount": _num(r["amount"]), "note": r.get("note") or ""}
                     for r in raw.get("expenses") or []],
        "history": [{"id": r["id"], "start": r["period_start"], "end": r["period_end"],
                     "profile": r["profile"], "income_planned": _num(r["income_planned"]),
                     "income_actual": _num(r["income_actual"]), "fixed_total": _num(r["fixed_total"]),
                     "savings_target": _num(r["savings_target"]),
                     "savings_actual": _num(r["savings_actual"]),
                     "snapshot": r.get("snapshot") or {"envelopes": []}}
                    for r in raw.get("history") or []],
    }


class Repository:
    """What the service layer needs from storage."""

    def load_state(self) -> dict:
        raise NotImplementedError

    def choose_profile(self, profile, apply_defaults, period, savings_pct, envelopes, today: date):
        raise NotImplementedError

    def update_settings(self, period, income, savings_pct):
        raise NotImplementedError

    def add_fixed(self, name, amount):
        raise NotImplementedError

    def upsert_envelopes(self, rows):
        raise NotImplementedError

    def delete_rows(self, table, ids):
        raise NotImplementedError

    def add_expense(self, day: date, category, amount, note):
        raise NotImplementedError

    def close_period(self, start: date, end: date, profile, planned, actual, fixed_total,
                     savings_target, savings_actual, snapshot, next_start: date):
        raise NotImplementedError


# ---------------------------------------------------------------- Supabase
def friendly_db_error(exc: Exception) -> str:
    code = str(getattr(exc, "code", "") or "")
    if code == "23514":
        return "That value isn't allowed."
    if code == "23505":
        return "That name already exists."
    if code in ("42501", "28000"):
        return "You don't have permission to do that. Try logging in again."
    if code in ("PGRST301", "PGRST303", "PGRST302"):
        return "Your session expired. Please log in again."
    if code == "P0002":
        return "Choose a budget profile first."
    if exc.__class__.__module__.startswith(("httpx", "httpcore")):
        return "Couldn't reach the server. Check your connection and try again."
    return "Something went wrong saving that. Please try again."


class SupabaseRepository(Repository):
    """`client` is a supabase-py Client that is already signed in as `user_id`."""

    def __init__(self, client, user_id: str):
        self.client, self.user_id = client, user_id
        self._cache: dict | None = None

    def _call(self, fn):
        try:
            return fn()
        except RepositoryError:
            raise
        except Exception as exc:  # postgrest APIError, network errors, ...
            log.exception("Supabase request failed")
            raise RepositoryError(friendly_db_error(exc)) from exc

    def _write(self, fn):
        self._cache = None          # anything we cached is now stale
        return self._call(fn)

    def load_state(self) -> dict:
        if self._cache is None:
            res = self._call(lambda: self.client.rpc("budget_state").execute())
            self._cache = normalize_state(res.data)
        return copy.deepcopy(self._cache)

    def choose_profile(self, profile, apply_defaults, period, savings_pct, envelopes, today):
        params = {"p_profile": profile, "p_apply_defaults": bool(apply_defaults), "p_period": period,
                  "p_savings": savings_pct, "p_today": today.isoformat(),
                  "p_envelopes": [{"name": n, "pct": p} for n, p in envelopes]}
        self._write(lambda: self.client.rpc("choose_profile", params).execute())

    def update_settings(self, period, income, savings_pct):
        res = self._write(lambda: self.client.table("profiles")
                          .update({"period": period, "income": round(income, 2),
                                   "savings_pct": round(savings_pct, 2)})
                          .eq("user_id", self.user_id).execute())
        if not res.data:
            raise RepositoryError("Choose a budget profile first.")

    def add_fixed(self, name, amount):
        self._write(lambda: self.client.table("fixed_costs")
                    .insert({"name": name, "amount": round(amount, 2)}).execute())

    def upsert_envelopes(self, rows):
        payload = [{"user_id": self.user_id, "name": n, "pct": round(p, 2)} for n, p in rows]
        if payload:
            self._write(lambda: self.client.table("envelopes")
                        .upsert(payload, on_conflict="user_id,name").execute())

    def delete_rows(self, table, ids):
        ids = [int(i) for i in ids]
        self._write(lambda: self.client.table(TABLES[table]).delete().in_("id", ids).execute())

    def add_expense(self, day, category, amount, note):
        self._write(lambda: self.client.table("expenses")
                    .insert({"spent_on": day.isoformat(), "category": category,
                             "amount": round(amount, 2), "note": note}).execute())

    def close_period(self, start, end, profile, planned, actual, fixed_total,
                     savings_target, savings_actual, snapshot, next_start):
        params = {"p_start": start.isoformat(), "p_end": end.isoformat(), "p_profile": profile,
                  "p_planned": round(planned, 2), "p_actual": round(actual, 2),
                  "p_fixed": round(fixed_total, 2), "p_target": round(savings_target, 2),
                  "p_saved": round(savings_actual, 2), "p_snapshot": snapshot,
                  "p_next_start": next_start.isoformat()}
        self._write(lambda: self.client.rpc("close_period", params).execute())


# ---------------------------------------------------------------- in memory
class MemoryRepository(Repository):
    """Same behaviour as the database, kept in memory. For demo mode and tests."""

    def __init__(self):
        self._settings = None
        self._fixed, self._envelopes, self._expenses, self._history = [], [], [], []
        self._next_id = 1

    def _id(self) -> int:
        self._next_id += 1
        return self._next_id

    def load_state(self) -> dict:
        start = self._settings["period_start"] if self._settings else date.today().isoformat()
        return copy.deepcopy({
            "settings": self._settings,
            "fixed": self._fixed,
            "envelopes": self._envelopes,
            "expenses": sorted((e for e in self._expenses if e["day"] >= start),
                               key=lambda e: (e["day"], e["id"]), reverse=True),
            "history": sorted(self._history, key=lambda h: (h["start"], h["id"])),
        })

    def choose_profile(self, profile, apply_defaults, period, savings_pct, envelopes, today):
        if self._settings is None:
            self._settings = {"profile": profile, "period": period, "income": 0.0,
                              "savings_pct": float(savings_pct), "period_start": today.isoformat()}
        else:
            self._settings["profile"] = profile
            if apply_defaults:
                self._settings["period"], self._settings["savings_pct"] = period, float(savings_pct)
        if apply_defaults:
            self._envelopes = [{"id": self._id(), "name": n, "pct": float(p)} for n, p in envelopes]

    def update_settings(self, period, income, savings_pct):
        if self._settings is None:
            raise RepositoryError("Choose a budget profile first.")
        self._settings.update(period=period, income=round(income, 2), savings_pct=round(savings_pct, 2))

    def add_fixed(self, name, amount):
        self._fixed.append({"id": self._id(), "name": name, "amount": round(amount, 2)})

    def upsert_envelopes(self, rows):
        for name, pct in rows:
            row = next((e for e in self._envelopes if e["name"] == name), None)
            if row:
                row["pct"] = round(pct, 2)
            else:
                self._envelopes.append({"id": self._id(), "name": name, "pct": round(pct, 2)})

    def delete_rows(self, table, ids):
        wanted = {int(i) for i in ids}
        attr = {"fixed": "_fixed", "envelopes": "_envelopes", "expenses": "_expenses",
                "history": "_history"}[table]
        setattr(self, attr, [r for r in getattr(self, attr) if r["id"] not in wanted])

    def add_expense(self, day, category, amount, note):
        self._expenses.append({"id": self._id(), "day": day.isoformat(), "category": category,
                               "amount": round(amount, 2), "note": note})

    def close_period(self, start, end, profile, planned, actual, fixed_total,
                     savings_target, savings_actual, snapshot, next_start):
        if self._settings is None:
            raise RepositoryError("Choose a budget profile first.")
        self._settings["period_start"] = next_start.isoformat()
        self._history.append({"id": self._id(), "start": start.isoformat(), "end": end.isoformat(),
                              "profile": profile, "income_planned": planned, "income_actual": actual,
                              "fixed_total": fixed_total, "savings_target": savings_target,
                              "savings_actual": savings_actual, "snapshot": snapshot})
