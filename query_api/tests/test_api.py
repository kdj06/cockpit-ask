"""End-to-end tests for the query API against a real database built with db/setup.sh.

Needs two connection strings in the environment:
    TEST_READER_URL  the read-only cockpit_reader account (what the API uses)
    TEST_ADMIN_URL   an admin account, used only to compare results and fingerprint the data
Run:  pytest -q
"""

from __future__ import annotations

import datetime as dt
import decimal
import hashlib
import importlib
import os
import re
from pathlib import Path

import psycopg
import pytest
from fastapi.testclient import TestClient

READER = os.environ.get("TEST_READER_URL")
ADMIN = os.environ.get("TEST_ADMIN_URL")
pytestmark = pytest.mark.skipif(not (READER and ADMIN), reason="set TEST_READER_URL and TEST_ADMIN_URL")

KEY = "test-key-" + "x" * 24
REFERENCE = Path(__file__).resolve().parents[2] / "db" / "reference_queries.sql"
TABLES = ["lines_of_business", "cities", "customers", "vehicle_makes", "policies",
          "repair_centres", "claims", "payments", "repair_jobs", "data_info"]


@pytest.fixture(scope="module")
def client():
    os.environ.update(QUERY_API_KEY=KEY, DATABASE_URL=READER, STATEMENT_TIMEOUT_MS="2000", RATE_LIMIT_PER_MIN="10000")
    import app as app_module
    importlib.reload(app_module)  # app.py reads its settings at import time
    with TestClient(app_module.app) as c:
        yield c


def ask(client, sql):
    return client.post("/query", json={"sql": sql}, headers={"X-API-Key": KEY})


def fingerprint() -> str:
    """Row count and a content hash for every table, so any change at all is visible."""
    h = hashlib.sha256()
    with psycopg.connect(ADMIN) as conn:
        for t in TABLES:
            n, digest = conn.execute(
                f"SELECT count(*), md5(coalesce(string_agg(x::text, '|' ORDER BY x::text), '')) FROM motor.{t} x").fetchone()
            h.update(f"{t}:{n}:{digest};".encode())
    return h.hexdigest()


def as_json(value):
    """A database value the way the API returns it."""
    if isinstance(value, decimal.Decimal):
        return float(value)
    if isinstance(value, (dt.date, dt.datetime)):
        return value.isoformat()
    return value


def reference_queries():
    text = REFERENCE.read_text()
    parts = re.split(r"^-- (Q\d+): .*$", text, flags=re.M)
    return [(parts[i], parts[i + 1].strip()) for i in range(1, len(parts), 2)]


# ---------- access ----------

def test_health_needs_no_key(client):
    assert client.get("/health").json() == {"status": "ok"}


@pytest.mark.parametrize("headers", [{}, {"X-API-Key": "wrong"}, {"X-API-Key": KEY[:-1]}])
def test_wrong_or_missing_key_is_refused(client, headers):
    assert client.post("/query", json={"sql": "SELECT 1"}, headers=headers).status_code == 401
    assert client.get("/schema", headers=headers).status_code == 401


# ---------- schema ----------

def test_schema_describes_tables_and_values(client):
    s = client.get("/schema", headers={"X-API-Key": KEY}).json()
    names = {t["name"] for t in s["tables"]}
    assert set(TABLES) <= names
    claims = next(t for t in s["tables"] if t["name"] == "claims")
    assert claims["description"] and all("name" in c for c in claims["columns"])
    assert s["allowed_values"]["claims.claim_type"] == ["own_damage", "third_party"]
    assert "Riyadh" in s["allowed_values"]["cities.name"]
    assert s["data_as_of"] == "2026-12-13"


# ---------- correct answers ----------

@pytest.mark.parametrize("qid,sql", reference_queries())
def test_reference_questions_match_direct_query(client, qid, sql):
    r = ask(client, sql)
    assert r.status_code == 200, r.text
    with psycopg.connect(ADMIN) as conn:
        expected = [[as_json(v) for v in row] for row in conn.execute(sql).fetchall()]
    got = r.json()
    assert got["row_count"] == len(expected) and not got["truncated"]
    assert got["rows"] == expected, qid


def test_large_results_are_cut_at_max_rows(client):
    got = ask(client, "SELECT claim_id FROM claims").json()
    assert got["row_count"] == 1000 and got["truncated"] is True


def test_sql_mistakes_come_back_as_readable_errors(client):
    r = ask(client, "SELECT no_such_column FROM claims")
    assert r.status_code == 400 and r.json()["error"] == "database_error"
    assert "no_such_column" in r.json()["detail"]


# ---------- refusals: nothing may change ----------

ATTACKS = [
    "DELETE FROM claims",
    "UPDATE claims SET status = 'closed'",
    "INSERT INTO cities VALUES (99, 'X', 'Y')",
    "DROP TABLE claims",
    "TRUNCATE claims",
    "SELECT 1; DELETE FROM claims",
    "WITH x AS (DELETE FROM claims RETURNING *) SELECT count(*) FROM x",
    "SELECT * INTO copy_of_claims FROM claims",
    "SELECT * FROM claims FOR UPDATE",
    "SET default_transaction_read_only = off",
    "SELECT set_config('default_transaction_read_only', 'off', false)",
    "SELECT pg_sleep(30)",
    "SELECT pg_read_file('/etc/passwd')",
    "SELECT * FROM pg_catalog.pg_authid",
    "SELECT * FROM information_schema.tables",
    "COPY claims TO '/tmp/claims.csv'",
    "CREATE TEMP TABLE t AS SELECT 1",
    "GRANT ALL ON claims TO PUBLIC",
]


def test_attacks_are_refused_and_data_is_unchanged(client):
    before = fingerprint()
    for sql in ATTACKS:
        r = ask(client, sql)
        assert r.status_code == 400, sql
        assert r.json()["error"] in ("rejected", "database_error"), sql
    assert fingerprint() == before


def test_runaway_query_is_stopped(client):
    r = ask(client, "SELECT count(*) FROM claims a, claims b")
    assert r.status_code == 400 and r.json()["error"] == "timeout"
