"""Decide whether a piece of SQL is a single, read-only query over the allowed tables.

This is the query API's first line of defence. The database role is the second: it can only SELECT,
its sessions are read-only, and they time out after 10 seconds. Both have to fail before data could change.
"""

from __future__ import annotations

from dataclasses import dataclass

import sqlglot
from sqlglot import exp

ALLOWED_SCHEMA = "motor"
ALLOWED_TABLES = frozenset({
    "lines_of_business", "cities", "customers", "vehicle_makes", "policies",
    "repair_centres", "claims", "payments", "repair_jobs", "data_info",
})
# Set-returning functions that may appear in FROM.
ALLOWED_TABLE_FUNCTIONS = frozenset({"generate_series", "exploding_generate_series", "unnest", "explode"})
# Functions that read files, reach other servers, change settings, sleep, or touch sequences or large objects.
BLOCKED_FUNCTIONS = frozenset({
    "dblink", "dblink_exec", "dblink_connect", "set_config", "current_setting",
    "query_to_xml", "query_to_xml_and_xmlschema", "table_to_xml", "cursor_to_xml",
    "nextval", "setval", "currval", "lastval", "txid_current", "lo_import", "lo_export",
})
BLOCKED_PREFIXES = ("pg_", "lo_", "dblink")
# Statement kinds that write, change structure, lock rows or change session state.
_FORBIDDEN_NODES = tuple(
    getattr(exp, name) for name in (
        "Insert", "Update", "Delete", "Merge", "Create", "Drop", "Alter", "AlterTable", "TruncateTable",
        "Command", "Into", "Lock", "Copy", "Set", "Transaction", "Commit", "Rollback", "Grant", "Use",
    ) if hasattr(exp, name)
)
MAX_SQL_LENGTH = 10_000


class Rejected(ValueError):
    """The SQL is not allowed. The message is safe to show to the caller."""


@dataclass(frozen=True)
class CheckedQuery:
    sql: str
    tables: tuple[str, ...]


def _function_name(node: exp.Expression) -> str:
    if isinstance(node, exp.Anonymous):
        return str(node.this).lower()
    return node.sql_name().lower()


def check(sql: str) -> CheckedQuery:
    """Return the query if it is allowed; raise Rejected with a plain reason if not."""
    if not sql or not sql.strip():
        raise Rejected("The query is empty.")
    if len(sql) > MAX_SQL_LENGTH:
        raise Rejected(f"The query is longer than {MAX_SQL_LENGTH:,} characters.")

    try:
        statements = [s for s in sqlglot.parse(sql, read="postgres") if s is not None]
    except sqlglot.errors.ParseError as e:
        raise Rejected(f"The query could not be read as SQL: {str(e).splitlines()[0]}") from None
    if len(statements) != 1:
        raise Rejected("Send exactly one statement.")
    root = statements[0]

    if not isinstance(root, exp.Query):
        raise Rejected("Only SELECT queries are allowed.")
    for node in root.walk():
        if isinstance(node, _FORBIDDEN_NODES):
            raise Rejected(f"{type(node).__name__.upper()} is not allowed; only reading data is.")

    cte_names = {cte.alias_or_name.lower() for cte in root.find_all(exp.CTE)}
    used: set[str] = set()
    for table in root.find_all(exp.Table):
        if isinstance(table.this, exp.Func):
            fname = _function_name(table.this)
            if fname not in ALLOWED_TABLE_FUNCTIONS:
                raise Rejected(f"Function {fname}() is not allowed in FROM.")
            continue
        name, schema = table.name.lower(), (table.db or "").lower()
        if table.catalog:
            raise Rejected("Database-qualified table names are not allowed.")
        if not schema and name in cte_names:
            continue
        if schema not in ("", ALLOWED_SCHEMA) or name not in ALLOWED_TABLES:
            shown = f"{schema}.{name}" if schema else name
            raise Rejected(f"Table {shown} is not available. Available tables: {', '.join(sorted(ALLOWED_TABLES))}.")
        used.add(name)

    for func in root.find_all(exp.Func):
        fname = _function_name(func)
        if fname in BLOCKED_FUNCTIONS or fname.startswith(BLOCKED_PREFIXES):
            raise Rejected(f"Function {fname}() is not allowed.")

    return CheckedQuery(sql=sql.strip().rstrip(";").strip(), tables=tuple(sorted(used)))
