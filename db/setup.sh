#!/usr/bin/env bash
# Build the dummy database from scratch.
#
# Needs: PostgreSQL 16 client tools, Python 3.11+ with numpy and psycopg (pip install -r requirements.txt).
# Environment:
#   PGHOST, PGPORT, PGUSER, PGPASSWORD   an admin account on the Postgres server
#   COCKPIT_DB                           database name (default: cockpit)
#   COCKPIT_READER_PASSWORD              password for the read-only role the query API uses (required)
#   COCKPIT_SCALE                        share of real-size volumes (default: 0.1)
set -euo pipefail
cd "$(dirname "$0")"

DB="${COCKPIT_DB:-cockpit}"
: "${COCKPIT_READER_PASSWORD:?Set COCKPIT_READER_PASSWORD to a strong password first}"
if [ "${#COCKPIT_READER_PASSWORD}" -lt 16 ]; then
  echo "COCKPIT_READER_PASSWORD must be at least 16 characters" >&2; exit 1
fi

psql -d postgres -tAc "SELECT 1 FROM pg_database WHERE datname = '$DB'" | grep -q 1 \
  || psql -d postgres -qc "CREATE DATABASE \"$DB\""

python3 generate.py --dsn "dbname=$DB" --scale "${COCKPIT_SCALE:-0.1}"
psql -d "$DB" -q -v ON_ERROR_STOP=1 -v reader_password="$COCKPIT_READER_PASSWORD" -f roles.sql
echo "Done. The query API connects as cockpit_reader to database $DB."
