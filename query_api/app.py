"""Query API: the only service that talks to the dummy database.

The TRiSM tool calls it over HTTPS:
    GET  /health   -> {"status": "ok"}                      (no key needed)
    GET  /schema   -> tables, columns, meanings, allowed values
    POST /query    -> {"sql": "..."}  ->  columns, rows, row_count, truncated, elapsed_ms

Settings (environment variables):
    QUERY_API_KEY        required; callers send it in the X-API-Key header
    DATABASE_URL         required; connection string for the read-only cockpit_reader role
    MAX_ROWS             default 1000
    STATEMENT_TIMEOUT_MS default 10000
    RATE_LIMIT_PER_MIN   default 120 requests per minute per client address
"""

from __future__ import annotations

import datetime as dt
import decimal
import hmac
import json
import logging
import os
import sys
import time
from collections import defaultdict, deque
from contextlib import asynccontextmanager

import psycopg
from fastapi import Depends, FastAPI, Header, HTTPException, Request
from fastapi.responses import JSONResponse
from psycopg_pool import ConnectionPool, PoolTimeout
from pydantic import BaseModel, Field

from sql_guard import Rejected, check

API_KEY = os.environ.get("QUERY_API_KEY", "")
DATABASE_URL = os.environ.get("DATABASE_URL", "")
MAX_ROWS = int(os.environ.get("MAX_ROWS", "1000"))
STATEMENT_TIMEOUT_MS = int(os.environ.get("STATEMENT_TIMEOUT_MS", "10000"))
DB_WAIT_SECONDS = 5  # wait for a free connection before answering "database unavailable"
RATE_LIMIT_PER_MIN = int(os.environ.get("RATE_LIMIT_PER_MIN", "120"))

# Columns whose values the agent should know exactly (it can't guess "own_damage" vs "own damage").
CODED_COLUMNS = [
    ("claims", "claim_type"), ("claims", "status"), ("claims", "rejection_reason"),
    ("customers", "customer_type"), ("customers", "age_band"), ("policies", "lob"),
    ("vehicle_makes", "name"), ("vehicle_makes", "segment"), ("cities", "name"), ("cities", "region"),
]

log = logging.getLogger("query_api")
logging.basicConfig(stream=sys.stdout, level=logging.INFO, format="%(message)s")
pool: ConnectionPool | None = None
_schema_cache: dict | None = None
_hits: dict[str, deque] = defaultdict(deque)


def _configure(conn: psycopg.Connection) -> None:
    conn.read_only = True


@asynccontextmanager
async def lifespan(_: FastAPI):
    global pool
    if not API_KEY or len(API_KEY) < 24:
        raise RuntimeError("Set QUERY_API_KEY to a random value of at least 24 characters.")
    if not DATABASE_URL:
        raise RuntimeError("Set DATABASE_URL to the cockpit_reader connection string.")
    pool = ConnectionPool(DATABASE_URL, min_size=1, max_size=5, configure=_configure, open=True)
    yield
    pool.close()


app = FastAPI(title="Cockpit query API", lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)


def _audit(**fields) -> None:
    """One JSON log line per event. SQL is cut to 2,000 characters; the API key is never logged."""
    if "sql" in fields:
        fields["sql"] = fields["sql"][:2000]
    log.info(json.dumps({"ts": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"), **fields}, default=str))


def _client(request: Request) -> str | None:
    return request.client.host if request.client else None


def _ms_since(start: float) -> int:
    return round((time.perf_counter() - start) * 1000)


def _database_unavailable() -> JSONResponse:
    return JSONResponse(status_code=503, content={
        "error": "database_unavailable", "detail": "The database is not reachable right now. Try again shortly."})


def require_key(request: Request, x_api_key: str = Header(default="")) -> None:
    if not hmac.compare_digest(x_api_key.encode(), API_KEY.encode()):
        _audit(event="auth_failed", client=_client(request))
        raise HTTPException(status_code=401, detail="Missing or wrong API key.")


def rate_limit(request: Request) -> None:
    """At most RATE_LIMIT_PER_MIN requests per caller address in any 60 seconds."""
    now, window = time.monotonic(), _hits[_client(request) or "unknown"]
    while window and now - window[0] > 60:
        window.popleft()
    if len(window) >= RATE_LIMIT_PER_MIN:
        raise HTTPException(status_code=429, detail="Too many requests; try again in a minute.")
    window.append(now)


PROTECTED = [Depends(require_key), Depends(rate_limit)]


def _plain(value):
    if isinstance(value, decimal.Decimal):
        return float(value)
    if isinstance(value, (dt.date, dt.datetime)):
        return value.isoformat()
    if isinstance(value, dt.timedelta):
        return value.total_seconds() / 86400  # days
    return value


class QueryIn(BaseModel):
    sql: str = Field(..., description="One read-only SELECT statement")


@app.get("/health")
def health():
    return {"status": "ok"}


@app.get("/schema", dependencies=PROTECTED)
def schema():
    global _schema_cache
    if _schema_cache is None:
        try:
            _schema_cache = _load_schema()
        except PoolTimeout:
            return _database_unavailable()
    return _schema_cache


def _load_schema() -> dict:
    with pool.connection(timeout=DB_WAIT_SECONDS) as conn, conn.transaction():
        rows = conn.execute("""
            SELECT c.relname, obj_description(c.oid, 'pg_class'),
                   a.attname, format_type(a.atttypid, a.atttypmod), col_description(c.oid, a.attnum)
            FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
            JOIN pg_attribute a ON a.attrelid = c.oid AND a.attnum > 0 AND NOT a.attisdropped
            WHERE n.nspname = 'motor' AND c.relkind = 'r'
            ORDER BY c.relname, a.attnum""").fetchall()
        tables: dict[str, dict] = {}
        for tname, tdesc, col, ctype, cdesc in rows:
            t = tables.setdefault(tname, {"name": tname, "description": tdesc or "", "columns": []})
            t["columns"].append({"name": col, "type": ctype, "description": cdesc or ""})
        values = {}
        for tname, col in CODED_COLUMNS:
            found = conn.execute(f'SELECT DISTINCT "{col}" FROM motor."{tname}" WHERE "{col}" IS NOT NULL ORDER BY 1').fetchall()
            values[f"{tname}.{col}"] = [r[0] for r in found]
        as_of = conn.execute("SELECT data_as_of FROM motor.data_info").fetchone()[0]
    return {
        "schema": "motor",
        "data_as_of": as_of.isoformat(),
        "dialect": "PostgreSQL 16",
        "limits": {"max_rows": MAX_ROWS, "timeout_seconds": STATEMENT_TIMEOUT_MS / 1000},
        "tables": list(tables.values()),
        "allowed_values": values,
    }


@app.post("/query", dependencies=PROTECTED)
def query(body: QueryIn, request: Request):
    client = _client(request)
    try:
        checked = check(body.sql)
    except Rejected as e:
        _audit(event="rejected", client=client, sql=body.sql, reason=str(e))
        return JSONResponse(status_code=400, content={"error": "rejected", "detail": str(e)})

    start = time.perf_counter()
    try:
        with pool.connection(timeout=DB_WAIT_SECONDS) as conn, conn.transaction():
            conn.execute("SET TRANSACTION READ ONLY")
            conn.execute(f"SET LOCAL statement_timeout = {int(STATEMENT_TIMEOUT_MS)}")
            conn.execute("SET LOCAL search_path = motor")
            # A named (server-side) cursor, so at most MAX_ROWS + 1 rows ever leave the database.
            with conn.cursor(name="q") as cur:
                cur.execute(checked.sql)
                rows = cur.fetchmany(MAX_ROWS + 1)
                columns = [d.name for d in cur.description]
    except PoolTimeout:
        _audit(event="db_unavailable", client=client, sql=checked.sql)
        return _database_unavailable()
    except psycopg.errors.QueryCanceled:
        _audit(event="timeout", client=client, sql=checked.sql, elapsed_ms=_ms_since(start))
        return JSONResponse(status_code=400, content={
            "error": "timeout", "detail": f"The query took longer than {STATEMENT_TIMEOUT_MS / 1000:.0f} seconds and was stopped."})
    except psycopg.Error as e:
        message = (e.diag.message_primary or str(e)).strip()
        _audit(event="db_error", client=client, sql=checked.sql, elapsed_ms=_ms_since(start), error=message)
        return JSONResponse(status_code=400, content={"error": "database_error", "detail": message})

    truncated = len(rows) > MAX_ROWS
    rows = rows[:MAX_ROWS]
    ms = _ms_since(start)
    _audit(event="query", client=client, sql=checked.sql, tables=checked.tables, rows=len(rows),
           truncated=truncated, elapsed_ms=ms)
    return {
        "columns": columns,
        "rows": [[_plain(v) for v in r] for r in rows],
        "row_count": len(rows),
        "truncated": truncated,
        "elapsed_ms": ms,
        "tables": list(checked.tables),
    }
