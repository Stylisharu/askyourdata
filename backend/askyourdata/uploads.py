from __future__ import annotations

import csv
import datetime as dt
import io
import json
import re
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation

import psycopg
from psycopg import sql

MAX_BYTES = 4 * 1024 * 1024
MAX_ROWS = 200_000
MAX_COLS = 100
MAX_TABLES = 20
SCHEMA = "uploads"
WORKSPACE = "_workspace"

RESERVED = set("""all analyse analyze and any array as asc asymmetric both case cast check collate column
constraint create current_catalog current_date current_role current_time current_timestamp current_user
default deferrable desc distinct do else end except false fetch for foreign from grant group having in
initially intersect into lateral leading limit localtime localtimestamp not null offset on only or order
placing primary references returning select session_user some symmetric table then to trailing true union
unique user using variadic when where window with""".split())

_INT = re.compile(r"^[+-]?\d+$")
_NUM = re.compile(r"^[+-]?(\d+\.?\d*|\.\d+)([eE][+-]?\d+)?$")
_THOUSANDS = re.compile(r"^[+-]?\d{1,3}(,\d{3})+(\.\d+)?$")
_CURRENCY = re.compile(r"^([+-]?)\s*(?:R\$|US\$|\$|€|£|₹|¥)\s*")
_BOOL = {"true": True, "false": False, "yes": True, "no": False, "t": True, "f": False, "y": True, "n": False}
DATE_FORMATS = ["%Y-%m-%d", "%m/%d/%Y", "%d/%m/%Y", "%Y/%m/%d", "%d-%m-%Y", "%m-%d-%Y", "%b %d, %Y",
                "%d %b %Y", "%B %d, %Y", "%m/%d/%y"]
TS_FORMATS = ["%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M", "%m/%d/%Y %H:%M:%S", "%m/%d/%Y %H:%M",
              "%m/%d/%Y %I:%M %p", "%m/%d/%Y %I:%M:%S %p", "%d/%m/%Y %H:%M:%S", "%d/%m/%Y %H:%M",
              "%Y/%m/%d %H:%M:%S"]


class UploadError(ValueError):
    pass


@dataclass
class Column:
    name: str
    original: str
    pg_type: str = "text"
    convert: object = None


@dataclass
class UploadResult:
    table: str
    rows: int
    columns: list[dict]
    replaced: bool
    suggestions: list[str] = field(default_factory=list)
    file: str = ""

    def to_dict(self) -> dict:
        return self.__dict__.copy()


def safe_name(raw: str, fallback: str) -> str:
    s = str(raw or "").strip().lower().replace("#", " number ").replace("%", " pct ").replace("&", " and ")
    s = re.sub(r"[^a-z0-9]+", "_", s).strip("_")
    if not s:
        s = fallback
    if s[0].isdigit():
        s = "c_" + s
    if s in RESERVED:
        s += "_col"
    return s[:60]


def column_names(headers: list) -> list[str]:
    out, seen = [], {}
    for i, h in enumerate(headers):
        base = safe_name(h, f"column_{i + 1}")
        name, k = base, 2
        while name in seen:
            name, k = f"{base[:56]}_{k}", k + 1
        seen[name] = True
        out.append(name)
    return out


def table_name(filename: str, taken: set[str]) -> str:
    stem = re.sub(r"\.(csv|tsv|txt|xlsx|xlsm)$", "", filename or "", flags=re.I)
    name = safe_name(stem, "uploaded_data")
    return name + "_upload" if name in taken else name


def read_rows(filename: str, data: bytes) -> tuple[list, list[list]]:
    if not data:
        raise UploadError("The file is empty.")
    if len(data) > MAX_BYTES:
        raise UploadError(f"The file is {len(data) / 1e6:.1f} MB; the limit is {MAX_BYTES // (1024 * 1024)} MB.")
    lower = (filename or "").lower()
    if lower.endswith((".xlsx", ".xlsm")):
        rows = _read_excel(data)
    elif lower.endswith(".xls"):
        raise UploadError("Old .xls files aren't supported. In Excel, use File > Save As > .xlsx or .csv.")
    else:
        rows = _read_csv(data)
    rows = [r for r in rows if any(v not in (None, "") for v in r)]
    if len(rows) < 2:
        raise UploadError("The file needs a header row and at least one data row.")
    headers, body = rows[0], rows[1:]
    if len(headers) > MAX_COLS:
        raise UploadError(f"The file has {len(headers)} columns; the limit is {MAX_COLS}.")
    if len(body) > MAX_ROWS:
        raise UploadError(f"The file has {len(body):,} rows; the limit is {MAX_ROWS:,}.")
    n = len(headers)
    body = [(list(r) + [None] * n)[:n] for r in body]
    return headers, body


def _read_csv(data: bytes) -> list[list]:
    for enc in ("utf-8-sig", "cp1252"):
        try:
            text = data.decode(enc)
            break
        except UnicodeDecodeError:
            continue
    else:
        raise UploadError("Couldn't read the file's text encoding. Save it as UTF-8 CSV.")
    try:
        dialect = csv.Sniffer().sniff(text[:65536], delimiters=",;\t|")
        delim = dialect.delimiter
    except csv.Error:
        delim = ","
    return [[(v.strip() if v.strip() != "" else None) for v in row] for row in csv.reader(io.StringIO(text), delimiter=delim)]


def _read_excel(data: bytes) -> list[list]:
    try:
        from openpyxl import load_workbook
    except ImportError as e:
        raise UploadError("Excel support isn't installed on the server; upload a CSV instead.") from e
    try:
        wb = load_workbook(io.BytesIO(data), read_only=True, data_only=True)
    except Exception as e:
        raise UploadError("Couldn't open the Excel file. Check it isn't password-protected, or save it as CSV.") from e
    ws = wb.worksheets[0]
    rows = []
    for r in ws.iter_rows(values_only=True):
        rows.append([v.strip() or None if isinstance(v, str) else v for v in r])
    wb.close()
    while rows and rows[-1] and all(v is None for v in rows[-1]):
        rows.pop()
    return rows


def _num_text(s: str) -> str | None:
    t = _CURRENCY.sub(r"\1", s.strip())
    if _THOUSANDS.match(t):
        t = t.replace(",", "")
    return t if _NUM.match(t) else None


def _parse_with(fmts, s: str, kind: str):
    for f in fmts:
        try:
            v = dt.datetime.strptime(s, f)
            return v.date() if kind == "date" else v
        except ValueError:
            continue
    return None


def infer(values: list) -> tuple[str, object]:
    vals = [v for v in values if v not in (None, "")]
    if not vals:
        return "text", lambda v: None if v in (None, "") else str(v)

    if all(isinstance(v, bool) for v in vals):
        return "boolean", lambda v: v
    if all(isinstance(v, (int, float, Decimal)) and not isinstance(v, bool) for v in vals):
        if all(isinstance(v, int) or (isinstance(v, float) and v.is_integer() and abs(v) < 2**53) for v in vals):
            return "bigint", lambda v: None if v is None else int(v)
        return "numeric", lambda v: None if v is None else Decimal(str(v))
    if all(isinstance(v, (dt.datetime, dt.date)) for v in vals):
        if all(not isinstance(v, dt.datetime) or v.time() == dt.time(0) for v in vals):
            return "date", lambda v: None if v is None else (v.date() if isinstance(v, dt.datetime) else v)
        return "timestamp", lambda v: v

    strs = [str(v).strip() for v in vals]
    if all(_INT.match(s) for s in strs) and any(len(s) > 1 and s.lstrip("+-")[0] == "0" for s in strs):
        return "text", lambda v: None if v in (None, "") else str(v).strip()
    if all(_INT.match(s) for s in strs) and all(abs(int(s)) < 2**63 for s in strs):
        return "bigint", lambda v: None if v in (None, "") else int(str(v).strip())
    nums = [_num_text(s) for s in strs]
    if all(nums):
        if all(_INT.match(n) for n in nums):
            return "bigint", lambda v: None if v in (None, "") else int(_num_text(str(v)))
        return "numeric", lambda v: None if v in (None, "") else Decimal(_num_text(str(v)))
    if all(s.lower() in _BOOL for s in strs) and len({s.lower() for s in strs}) <= 2:
        return "boolean", lambda v: None if v in (None, "") else _BOOL[str(v).strip().lower()]
    for f in DATE_FORMATS:
        if all(_parse_with([f], s, "date") for s in strs):
            return "date", lambda v, f=f: None if v in (None, "") else (
                v.date() if isinstance(v, dt.datetime) else v if isinstance(v, dt.date) else _parse_with([f], str(v).strip(), "date"))
    iso = []
    for s in strs:
        try:
            iso.append(dt.datetime.fromisoformat(s.replace("Z", "+00:00")))
        except ValueError:
            break
    if len(iso) == len(strs):
        return "timestamp", lambda v: None if v in (None, "") else dt.datetime.fromisoformat(str(v).strip().replace("Z", "+00:00")).replace(tzinfo=None)
    for f in TS_FORMATS:
        if all(_parse_with([f], s, "ts") for s in strs):
            return "timestamp", lambda v, f=f: None if v in (None, "") else (v if isinstance(v, dt.datetime) else _parse_with([f], str(v).strip(), "ts"))
    return "text", lambda v: None if v in (None, "") else str(v)


def _human(name: str) -> str:
    return name.replace("_", " ")


def suggestions(table: str, cols: list[Column], rows: list[list]) -> list[str]:
    sample = rows[:5000]
    n = len(sample)

    def distinct(i):
        return len({r[i] for r in sample if r[i] not in (None, "")})

    def id_like(i, c):
        return (re.search(r"(^|_)(id|code|zip|year|number|no|num)$", c.name) is not None
                or (c.pg_type == "bigint" and n > 2 and distinct(i) == n))

    measures = [c for i, c in enumerate(cols) if c.pg_type in ("numeric", "bigint") and not id_like(i, c)]
    money = re.compile(r"(total|amount|revenue|sales|sale|price|value|cost|spend|profit|income|paid)")
    measures.sort(key=lambda c: (money.search(c.name) is None, c.pg_type != "numeric", "unit" in c.name))
    num = measures[0] if measures else None
    when = next((c for c in cols if c.pg_type in ("date", "timestamp")), None)
    cat = next((c for i, c in enumerate(cols) if c.pg_type == "text" and 1 < distinct(i) <= 60
                and (n < 5 or distinct(i) <= 0.6 * n)
                and not re.search(r"(^|_)(id|code|zip|zipcode|postal|email|phone|name)$", c.name)), None)
    def total_of(c):
        h = _human(c.name)
        return h if re.search(r"\b(total|sum)\b", h) else f"total {h}"

    out = [f"How many records are in the {_human(table)} data?"]
    if num and cat:
        out.append(f"What is the {total_of(num)} by {_human(cat.name)}?")
    if num and when:
        out.append(f"How did the {total_of(num)} change by month?")
    elif cat:
        out.append(f"Which {_human(cat.name)} appears most often?")
    if num and len(out) < 3:
        out.append(f"What is the average {_human(num.name)}?")
    return out[:3]


def _ensure_workspace(conn: psycopg.Connection, readonly_role: str) -> sql.Composed:
    ident = sql.Identifier(SCHEMA, WORKSPACE)
    if not conn.execute("SELECT 1 FROM pg_namespace WHERE nspname = %s", (SCHEMA,)).fetchone():
        raise UploadError("Uploads aren't set up in this database yet. Run python db/setup_db.py again, then retry.")
    conn.execute(sql.SQL("CREATE TABLE IF NOT EXISTS {} (key text PRIMARY KEY, value text NOT NULL)").format(ident))
    conn.execute(sql.SQL("GRANT SELECT ON {} TO {}").format(ident, sql.Identifier(readonly_role)))
    return ident


def _put(conn, ident, key: str, value: str) -> None:
    conn.execute(sql.SQL("INSERT INTO {} (key, value) VALUES (%s, %s) "
                         "ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value").format(ident), (key, value))


def set_setting(upload_dsn: str, key: str, value: str, readonly_role: str = "app_readonly") -> None:
    with psycopg.connect(upload_dsn, connect_timeout=5) as conn:
        _put(conn, _ensure_workspace(conn, readonly_role), key, value)
        conn.commit()


def create_table(upload_dsn: str, filename: str, data: bytes, reserved_names: set[str],
                 readonly_role: str = "app_readonly") -> UploadResult:
    headers, body = read_rows(filename, data)
    names = column_names(headers)
    cols = []
    for i, (n, h) in enumerate(zip(names, headers)):
        pg_type, conv = infer([r[i] for r in body])
        cols.append(Column(n, "" if h is None else str(h), pg_type, conv))

    with psycopg.connect(upload_dsn, connect_timeout=5) as conn:
        cur = conn.cursor()
        if not cur.execute("SELECT 1 FROM pg_namespace WHERE nspname = %s", (SCHEMA,)).fetchone():
            raise UploadError("Uploads aren't set up in this database yet. Run python db/setup_db.py again, then retry.")
        existing = {r[0] for r in cur.execute(
            "SELECT tablename FROM pg_tables WHERE schemaname = %s AND tablename NOT LIKE '\\_%%'", (SCHEMA,)).fetchall()}
        name = table_name(filename, reserved_names)
        replaced = name in existing
        if not replaced and len(existing) >= MAX_TABLES:
            raise UploadError(f"You already have {MAX_TABLES} uploaded tables. Remove one first.")
        cur.execute("SELECT set_config('statement_timeout', '60000', true)")
        ident = sql.Identifier(SCHEMA, name)
        if replaced:
            cur.execute(sql.SQL("DROP TABLE {}").format(ident))
        cur.execute(sql.SQL("CREATE TABLE {} ({})").format(ident, sql.SQL(", ").join(
            sql.SQL("{} {}").format(sql.Identifier(c.name), sql.SQL(c.pg_type)) for c in cols)))
        try:
            with cur.copy(sql.SQL("COPY {} FROM STDIN").format(ident)) as cp:
                for r in body:
                    cp.write_row([c.convert(v) for c, v in zip(cols, r)])
        except (ValueError, TypeError, InvalidOperation, psycopg.Error) as e:
            raise UploadError(f"Some values didn't match their column type ({str(e).splitlines()[0][:160]}).") from e
        cur.execute(sql.SQL("COMMENT ON TABLE {} IS {}").format(ident, sql.Literal(
            f"Uploaded by the owner from the file {filename} on {dt.date.today().isoformat()}; {len(body):,} rows.")))
        for c in cols:
            if c.original and c.original != c.name:
                cur.execute(sql.SQL("COMMENT ON COLUMN {}.{} IS {}").format(ident, sql.Identifier(c.name),
                                                                         sql.Literal(f"Original header: {c.original}")))
        cur.execute(sql.SQL("GRANT SELECT ON {} TO {}").format(ident, sql.Identifier(readonly_role)))
        tips = suggestions(name, cols, body)
        _put(conn, _ensure_workspace(conn, readonly_role), f"table:{name}", json.dumps({
            "file": filename, "rows": len(body), "columns": len(cols), "suggestions": tips,
            "uploaded_at": dt.datetime.now().isoformat(timespec="seconds")}))
        conn.commit()
        conn.autocommit = True
        conn.execute(sql.SQL("ANALYZE {}").format(ident))

    return UploadResult(table=name, rows=len(body), replaced=replaced, file=filename,
                        columns=[{"name": c.name, "type": c.pg_type, "original": c.original} for c in cols],
                        suggestions=tips)


def delete_table(upload_dsn: str, name: str) -> None:
    with psycopg.connect(upload_dsn, connect_timeout=5) as conn:
        cur = conn.cursor()
        found = cur.execute("SELECT 1 FROM pg_tables WHERE schemaname = %s AND tablename = %s", (SCHEMA, name)).fetchone()
        if not found or name.startswith("_"):
            raise UploadError(f"There is no uploaded table called {name}.")
        cur.execute(sql.SQL("DROP TABLE {}").format(sql.Identifier(SCHEMA, name)))
        if cur.execute("SELECT 1 FROM pg_tables WHERE schemaname = %s AND tablename = %s", (SCHEMA, WORKSPACE)).fetchone():
            cur.execute(sql.SQL("DELETE FROM {} WHERE key = %s").format(sql.Identifier(SCHEMA, WORKSPACE)), (f"table:{name}",))
        conn.commit()
