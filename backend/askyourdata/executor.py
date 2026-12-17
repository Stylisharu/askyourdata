from __future__ import annotations

import datetime as dt
import decimal
import time
import uuid
from dataclasses import dataclass, field

import psycopg
from psycopg import sql


@dataclass
class QueryResult:
    columns: list[str] = field(default_factory=list)
    rows: list[list] = field(default_factory=list)
    truncated: bool = False
    db_ms: float = 0.0
    error: str | None = None
    error_code: str | None = None

    @property
    def ok(self) -> bool:
        return self.error is None


def to_jsonable(v):
    if isinstance(v, decimal.Decimal):
        return float(v)
    if isinstance(v, (dt.datetime, dt.date, dt.time)):
        return v.isoformat()
    if isinstance(v, dt.timedelta):
        return v.total_seconds()
    if isinstance(v, (bytes, memoryview)):
        return "<binary>"
    if isinstance(v, uuid.UUID):
        return str(v)
    return v


class Executor:
    def __init__(self, dsn: str, *, read_only_txn: bool = True, timeout_ms: int | None = 5000,
                 max_rows: int = 1000, search_path: str | None = None):
        self.dsn, self.read_only_txn, self.timeout_ms = dsn, read_only_txn, timeout_ms
        self.max_rows, self.search_path = max_rows, search_path
        self._conn: psycopg.Connection | None = None

    def connection(self) -> psycopg.Connection:
        if self._conn is None or self._conn.closed or self._conn.broken:
            self._conn = psycopg.connect(self.dsn, autocommit=False)
            self._conn.read_only = self.read_only_txn
        return self._conn

    def close(self) -> None:
        if self._conn is not None and not self._conn.closed:
            self._conn.close()

    def run(self, query: str, *, search_path: str | None = None, keep_raw: bool = False) -> QueryResult:
        for attempt in (1, 2):
            try:
                return self._run(query, search_path or self.search_path, keep_raw)
            except psycopg.OperationalError as e:
                self._conn = None
                if attempt == 2:
                    return QueryResult(error=f"database connection error: {e}", error_code="08000")
        raise AssertionError("unreachable")

    def _run(self, query: str, search_path: str | None, keep_raw: bool) -> QueryResult:
        conn = self.connection()
        res = QueryResult()
        try:
            with conn.cursor() as cur:
                if self.timeout_ms:
                    cur.execute("SELECT set_config('statement_timeout', %s, true)", (str(self.timeout_ms),))
                if search_path:
                    cur.execute(sql.SQL("SET LOCAL search_path TO {}").format(
                        sql.SQL(", ").join(sql.Identifier(s) for s in search_path.split(","))))
                t0 = time.perf_counter()
                cur.execute(query, prepare=False)
                if cur.description is not None:
                    res.columns = [d.name for d in cur.description]
                    rows = cur.fetchmany(self.max_rows + 1)
                    res.truncated = len(rows) > self.max_rows
                    rows = rows[: self.max_rows]
                    res.rows = [list(r) if keep_raw else [to_jsonable(v) for v in r] for r in rows]
                res.db_ms = (time.perf_counter() - t0) * 1000
        except psycopg.Error as e:
            if conn.closed or conn.broken:
                raise psycopg.OperationalError(str(e)) from e
            res.error = (getattr(e.diag, "message_primary", None) or str(e)).strip()
            res.error_code = getattr(e, "sqlstate", None)
        finally:
            if not conn.closed:
                try:
                    conn.rollback()
                except psycopg.Error:
                    self._conn = None
        return res

    def explain(self, query: str, analyze: bool = True) -> dict:
        opts = "ANALYZE, BUFFERS, FORMAT JSON" if analyze else "FORMAT JSON"
        r = self.run(f"EXPLAIN ({opts}) {query}", keep_raw=True)
        if not r.ok:
            return {"error": r.error}
        return r.rows[0][0][0]
