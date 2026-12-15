# Query API

A small web service that sits in front of the dummy database. It is the only thing allowed to talk to the database. The TRiSM tool calls it to read the schema and run SQL. It contains no AI.

## Endpoints

| Endpoint | Key needed | Returns |
| --- | --- | --- |
| GET /health | no | `{"status": "ok"}` |
| GET /schema | yes | Every table and column with its plain-English meaning, the exact values of coded columns (claim types, statuses, cities, makes...), the data's as-of date and the limits |
| POST /query `{"sql": "..."}` | yes | `columns`, `rows`, `row_count`, `truncated`, `elapsed_ms`, `tables` |

Send the key in the `X-API-Key` header. Errors come back as HTTP 400 with `{"error": "rejected" | "timeout" | "database_error", "detail": "..."}`. The detail is written so the agent can read it and fix its SQL.

## What it checks

Every query goes through `sql_guard.py` before it reaches the database:

1. It must be exactly one statement, and that statement must be a SELECT (WITH, UNION and subqueries are fine). A SQL parser decides this, not word matching.
2. Anything that writes, changes structure, locks rows or changes settings is refused, even when hidden inside a WITH.
3. Only the ten tables of the `motor` schema can be read. System tables (`pg_catalog`, `information_schema`) cannot.
4. Functions that sleep, read files, reach other servers or change settings are refused (`pg_*`, `dblink`, `set_config`, ...).

Then it runs the query in a read-only transaction, as the read-only `cockpit_reader` account, with a 10-second limit. A server-side cursor means at most 1,000 rows ever leave the database; `truncated` says when there were more.

Every call is logged to standard output as one JSON line: time, caller address, SQL, outcome, rows and time taken. The API key is never logged.

## Run it

```bash
pip install -r requirements.txt
export QUERY_API_KEY="$(python3 -c 'import secrets; print(secrets.token_urlsafe(32))')"
export DATABASE_URL="postgresql://cockpit_reader:<password>@<db-host>/cockpit"
uvicorn app:app --host 0.0.0.0 --port 8000
```

Or with Docker:

```bash
docker build -t cockpit-query-api .
docker run -p 8000:8000 -e QUERY_API_KEY -e DATABASE_URL cockpit-query-api
```

Put it behind HTTPS (for example a reverse proxy or the cloud provider's load balancer). TRiSM's sandbox only reaches the domains on the tool's allowlist, so this service needs a public HTTPS address. Give the same `QUERY_API_KEY` to the TRiSM tool as a credential.

Optional settings: `MAX_ROWS` (1000), `STATEMENT_TIMEOUT_MS` (10000), `RATE_LIMIT_PER_MIN` (120 per caller address).

## Test it

```bash
export TEST_READER_URL="postgresql://cockpit_reader:<password>@<db-host>/cockpit"
export TEST_ADMIN_URL="postgresql://<admin>@<db-host>/cockpit"
pytest -q
```

The 19 tests check the key, the schema, that the 10 reference questions return exactly what the database returns, the 1,000-row cut-off, that 18 harmful queries are refused with every table's contents unchanged, and that a runaway query is stopped.
