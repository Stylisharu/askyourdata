from __future__ import annotations

import re
from dataclasses import dataclass

import sqlglot
from sqlglot import exp
from sqlglot.errors import ParseError, TokenError

_FORBIDDEN_NAMES = [
    "Insert", "Update", "Delete", "Merge", "Create", "Drop", "Alter", "AlterTable", "TruncateTable",
    "Command", "Copy", "Set", "Transaction", "Commit", "Rollback", "Into", "Lock", "Grant", "Revoke",
    "Use", "LoadData", "Pragma", "Analyze", "Describe", "Show", "Kill", "Refresh", "Cache", "Uncache",
]
FORBIDDEN_TYPES = tuple(getattr(exp, n) for n in _FORBIDDEN_NAMES if hasattr(exp, n))

DENY_FUNCS = {
    "pg_sleep", "pg_sleep_for", "pg_sleep_until", "pg_read_file", "pg_read_binary_file", "pg_ls_dir",
    "pg_stat_file", "lo_import", "lo_export", "lo_get", "lo_put", "lo_create", "lo_unlink", "dblink",
    "dblink_exec", "dblink_connect", "set_config", "current_setting", "pg_terminate_backend",
    "pg_cancel_backend", "pg_reload_conf", "pg_rotate_logfile", "query_to_xml", "table_to_xml",
    "database_to_xml", "schema_to_xml", "cursor_to_xml", "query_to_xml_and_xmlschema", "txid_current",
    "nextval", "setval", "currval", "lastval", "version", "inet_server_addr", "inet_client_addr",
    "pg_advisory_lock", "pg_try_advisory_lock", "pg_notify", "pg_logical_emit_message",
    "has_table_privilege", "has_schema_privilege", "to_regclass", "pg_get_userbyid",
    "current_version", "current_user", "session_user", "current_schema", "current_database",
    "current_role", "user",
}
DENY_PREFIXES = ("pg_", "lo_", "dblink", "xpath")
ALLOWED_TABLE_FUNCS = {"generate_series", "exploding_generate_series", "unnest", "explode",
                       "jsonb_array_elements", "json_array_elements"}

_SQL_BLOCK = re.compile(r"```(?:sql|postgresql|postgres)?\s*(.*?)```", re.S | re.I)


@dataclass
class GuardResult:
    ok: bool
    sql: str
    reason: str = ""
    category: str = ""


def extract_sql(text: str) -> str:
    m = _SQL_BLOCK.findall(text or "")
    s = m[-1] if m else (text or "")
    return s.strip().rstrip(";").strip()


def _func_name(node: exp.Expression) -> str:
    if isinstance(node, exp.Anonymous):
        return str(node.this).lower()
    return (node.sql_name() or type(node).__name__).lower()


def check_sql(sql: str, allowed_tables: set[str], allowed_schemas: set[str] | None = None) -> GuardResult:
    allowed_schemas = {s.lower() for s in (allowed_schemas or {"public"})}
    allowed_tables = {t.lower() for t in allowed_tables}
    s = (sql or "").strip().rstrip(";").strip()
    if not s:
        return GuardResult(False, s, "empty query", "parse")
    if "\x00" in s:
        return GuardResult(False, s, "NUL byte in query", "parse")

    try:
        stmts = [t for t in sqlglot.parse(s, read="postgres") if t is not None]
    except (ParseError, TokenError) as e:
        return GuardResult(False, s, f"could not parse SQL: {str(e).splitlines()[0][:200]}", "parse")
    if len(stmts) != 1:
        return GuardResult(False, s, f"exactly one statement allowed, got {len(stmts)}", "multi_statement")
    root = stmts[0]
    if not isinstance(root, exp.Query):
        return GuardResult(False, s, f"only SELECT queries are allowed, got {type(root).__name__.upper()}",
                           "not_select")

    cte_names = {c.alias_or_name.lower() for c in root.find_all(exp.CTE)}
    for node in root.walk():
        if isinstance(node, FORBIDDEN_TYPES):
            return GuardResult(False, s, f"forbidden operation: {type(node).__name__.upper()}", "forbidden_op")
        if isinstance(node, (exp.CurrentUser,)) or type(node).__name__ in ("CurrentSchema", "SessionUser"):
            return GuardResult(False, s, "session/user introspection is not allowed", "forbidden_function")
        if isinstance(node, exp.Func):
            name = _func_name(node)
            if name in DENY_FUNCS or name.startswith(DENY_PREFIXES):
                return GuardResult(False, s, f"function {name}() is not allowed", "forbidden_function")
        if isinstance(node, exp.Table):
            if isinstance(node.this, exp.Func):
                fname = _func_name(node.this)
                if fname not in ALLOWED_TABLE_FUNCS:
                    return GuardResult(False, s, f"table function {fname}() is not allowed", "forbidden_function")
                continue
            name = node.name.lower()
            schema = (node.db or "").lower()
            if node.catalog:
                return GuardResult(False, s, "cross-database references are not allowed", "table")
            if schema and schema not in allowed_schemas:
                return GuardResult(False, s, f"schema {schema!r} is not allowed", "table")
            if not schema and name in cte_names:
                continue
            if name not in allowed_tables:
                return GuardResult(False, s, f"unknown or disallowed table {name!r}", "table")
    return GuardResult(True, s)
