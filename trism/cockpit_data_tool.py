"""
title: Cockpit Data
id: cockpit_data
description: Reads the cockpit's motor-insurance data (claims, payments, policies, renewals, repair centres, makes, cities, customers). Use it to look up the tables and to run read-only SQL for any question about that data.
version: 1.0.0
requirements: requests
"""

# Paste this whole file into TRiSM: Studio > Tools > New tool > Write a tool > Code tab.
# The query API's address and key are credentials (Valves). An admin sets them once; they are not in this code.

import json
from datetime import datetime, timedelta, timezone

import requests
from pydantic import BaseModel, Field

RIYADH = timezone(timedelta(hours=3))
MAX_ROWS_TO_MODEL = 200   # the API returns up to 1,000; the model gets at most this many
CELL_MAX_CHARS = 200


class Tools:
    class Valves(BaseModel):
        QUERY_API_URL: str = Field(default="", description="Base URL of the cockpit query API, e.g. https://cockpit-data.example.com")
        QUERY_API_KEY: str = Field(default="", description="The query API's key (sent as X-API-Key)")
        TIMEOUT_SECONDS: int = Field(default=25, description="How long to wait for the query API")

    def __init__(self):
        self.valves = self.Valves()
        self.citation = False
        self._schema = None

    # ---------- helpers (not exposed to the model: they start with an underscore) ----------

    def _call(self, method: str, path: str, body: dict = None) -> dict:
        if not self.valves.QUERY_API_URL or not self.valves.QUERY_API_KEY:
            return {"error": "not_configured", "detail": "The Cockpit Data tool has no query API address or key set."}
        try:
            r = requests.request(
                method,
                self.valves.QUERY_API_URL.rstrip("/") + path,
                headers={"X-API-Key": self.valves.QUERY_API_KEY},
                json=body,
                timeout=self.valves.TIMEOUT_SECONDS,
            )
        except requests.RequestException as e:
            return {"error": "unreachable", "detail": f"Could not reach the data service: {type(e).__name__}."}
        try:
            data = r.json()
        except ValueError:
            return {"error": "bad_response", "detail": f"The data service answered with HTTP {r.status_code}."}
        if r.status_code == 401:
            return {"error": "unauthorised", "detail": "The data service refused the tool's key."}
        return data

    def _get_schema(self) -> dict:
        if self._schema is None:
            s = self._call("GET", "/schema")
            if "error" in s:
                return s
            self._schema = s
        return self._schema

    # ---------- functions the agent can call ----------

    def get_today(self) -> str:
        """
        Get today's date (Riyadh time) and the last date the data covers (data_as_of).
        Call this before answering any question with a relative period such as "last month",
        "this year" or "the last 6 months". Periods are counted back from data_as_of, and
        "last month" means the last complete calendar month before data_as_of.
        """
        s = self._get_schema()
        as_of = s.get("data_as_of") if "error" not in s else None
        today = datetime.now(RIYADH).date().isoformat()
        result = {"today": today, "data_as_of": as_of}
        if as_of:
            d = datetime.fromisoformat(as_of).date().replace(day=1)
            last_full = (d - timedelta(days=1)).replace(day=1)
            result["last_complete_month"] = last_full.strftime("%Y-%m")
            result["current_partial_month"] = d.strftime("%Y-%m")
        return json.dumps(result)

    def describe_data(self) -> str:
        """
        Describe the database: every table and column with its meaning, the exact values of
        coded columns (claim types, statuses, product codes, cities, makes...) and the limits.
        Call this once at the start of a conversation, before writing any SQL.
        """
        s = self._get_schema()
        if "error" in s:
            return json.dumps(s)
        lines = [f"PostgreSQL schema `{s['schema']}` (data up to {s['data_as_of']}). "
                 f"Limits: {s['limits']['max_rows']} rows, {s['limits']['timeout_seconds']:.0f}s per query.", ""]
        for t in s["tables"]:
            lines.append(f"TABLE {t['name']}: {t['description']}")
            for c in t["columns"]:
                desc = f" -- {c['description']}" if c["description"] else ""
                lines.append(f"  {c['name']} {c['type']}{desc}")
        lines.append("")
        lines.append("EXACT VALUES (use these spellings in WHERE clauses):")
        for col, vals in s["allowed_values"].items():
            lines.append(f"  {col}: {', '.join(map(str, vals))}")
        return "\n".join(lines)

    def run_query(
        self,
        sql: str = Field(..., description="One PostgreSQL SELECT statement over the motor tables"),
        purpose: str = Field("", description="A few words on what this query finds, shown in the transcript"),
    ) -> str:
        """
        Run one read-only SQL SELECT on the motor-insurance data and get the result rows.
        Only SELECT is allowed (WITH, UNION and subqueries are fine). Aggregate in SQL
        (COUNT, SUM, AVG, GROUP BY, ORDER BY ... LIMIT) instead of fetching raw rows.
        If the result has an "error", read its "detail", fix the SQL and try again.
        """
        # Field() defaults appear when the platform calls without an argument; treat them as empty.
        sql = sql if isinstance(sql, str) else ""
        purpose = purpose if isinstance(purpose, str) else ""
        r = self._call("POST", "/query", {"sql": sql})
        if "error" in r:
            return json.dumps({"error": r["error"], "detail": r.get("detail", ""), "purpose": purpose})
        rows = [[(v[:CELL_MAX_CHARS] if isinstance(v, str) else v) for v in row] for row in r["rows"][:MAX_ROWS_TO_MODEL]]
        return json.dumps({
            "purpose": purpose,
            "columns": r["columns"],
            "rows": rows,
            "row_count": r["row_count"],
            "rows_shown": len(rows),
            "truncated": r["truncated"] or r["row_count"] > len(rows),
            "elapsed_ms": r["elapsed_ms"],
            "sql": sql,
        }, default=str)
