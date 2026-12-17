from __future__ import annotations

from dataclasses import dataclass, field

import psycopg
from psycopg import sql

TABLE_ORDER = ["orders", "order_items", "order_payments", "order_reviews", "customers", "sellers",
               "products", "product_categories"]

COLUMNS_SQL = """
SELECT c.table_name, c.column_name,
       CASE WHEN c.data_type = 'character' THEN 'char(' || c.character_maximum_length || ')'
            WHEN c.data_type = 'numeric' AND c.numeric_precision IS NOT NULL
                 THEN 'numeric(' || c.numeric_precision || ',' || c.numeric_scale || ')'
            WHEN c.data_type LIKE 'timestamp%%' THEN 'timestamp'
            ELSE c.data_type END AS type,
       c.is_nullable = 'NO' AS not_null,
       col_description(format('%%I.%%I', c.table_schema, c.table_name)::regclass, c.ordinal_position) AS col_comment,
       obj_description(format('%%I.%%I', c.table_schema, c.table_name)::regclass, 'pg_class') AS tbl_comment
FROM information_schema.columns c
WHERE c.table_schema = %s
ORDER BY c.table_name, c.ordinal_position
"""

KEYS_SQL = """
SELECT cl.relname AS table_name, con.contype, pg_get_constraintdef(con.oid) AS def
FROM pg_constraint con
JOIN pg_class cl ON cl.oid = con.conrelid
JOIN pg_namespace n ON n.oid = cl.relnamespace
WHERE n.nspname = %s AND con.contype IN ('p', 'f')
ORDER BY cl.relname, con.contype DESC
"""


@dataclass
class Column:
    name: str
    type: str
    not_null: bool
    comment: str | None


@dataclass
class Table:
    name: str
    columns: list[Column] = field(default_factory=list)
    comment: str | None = None
    constraints: list[str] = field(default_factory=list)
    samples: list[tuple] = field(default_factory=list)
    schema: str = "public"

    @property
    def uploaded(self) -> bool:
        return self.schema == "uploads"


@dataclass
class SchemaContext:
    schema: str
    tables: dict[str, Table]

    @property
    def table_names(self) -> set[str]:
        return set(self.tables)

    def render(self, descriptions: bool, sample_rows: int) -> str:
        out = []
        for t in self.tables.values():
            if descriptions and t.comment:
                out.append(f"-- {t.comment}")
            entries: list[tuple[str, str | None]] = [
                (f"{c.name} {c.type}" + (" NOT NULL" if c.not_null and t.constraints else ""),
                 c.comment if descriptions else None) for c in t.columns]
            entries += [(k, None) for k in t.constraints]
            lines = []
            for i, (text, comment) in enumerate(entries):
                line = "  " + text + ("," if i < len(entries) - 1 else "")
                lines.append(line + (f"  -- {comment}" if comment else ""))
            out.append(f"CREATE TABLE {t.name} (\n" + "\n".join(lines) + "\n);")
            if sample_rows and t.samples:
                hdr = " | ".join(c.name for c in t.columns)
                rows = "\n".join(" | ".join(_short(v) for v in r) for r in t.samples[:sample_rows])
                out.append(f"/* {min(sample_rows, len(t.samples))} example rows from {t.name}:\n{hdr}\n{rows}\n*/")
            out.append("")
        return "\n".join(out).strip()


def _short(v, n: int = 24) -> str:
    if v is None:
        return "NULL"
    s = str(v).replace("\n", " ")
    return s if len(s) <= n else s[: n - 3] + "..."


def load_schema_context(conn: psycopg.Connection, schema: str = "public", n_samples: int = 3) -> SchemaContext:
    tables: dict[str, Table] = {}
    for tname, cname, ctype, not_null, ccomment, tcomment in conn.execute(COLUMNS_SQL, (schema,)):
        if tname.startswith("_"):
            continue
        t = tables.setdefault(tname, Table(tname, comment=tcomment, schema=schema))
        t.columns.append(Column(cname, ctype, not_null, ccomment))
    for tname, contype, cdef in conn.execute(KEYS_SQL, (schema,)):
        if tname in tables:
            tables[tname].constraints.append(cdef)
    for t in tables.values():
        if n_samples:
            q = sql.SQL("SELECT * FROM {}.{} ORDER BY 1 OFFSET 7 LIMIT {}").format(
                sql.Identifier(schema), sql.Identifier(t.name), sql.Literal(n_samples))
            t.samples = conn.execute(q).fetchall()
            if not t.samples:
                t.samples = conn.execute(sql.SQL("SELECT * FROM {}.{} ORDER BY 1 LIMIT {}").format(
                    sql.Identifier(schema), sql.Identifier(t.name), sql.Literal(n_samples))).fetchall()
    conn.rollback()

    def order_key(name: str) -> tuple[int, str]:
        base = name.removeprefix("olist_").removesuffix("_dataset")
        base = {"product_category_name_translation": "product_categories"}.get(base, base)
        return (TABLE_ORDER.index(base) if base in TABLE_ORDER else len(TABLE_ORDER), name)

    return SchemaContext(schema, {k: tables[k] for k in sorted(tables, key=order_key)})


UPLOADS_FINGERPRINT_SQL = ("SELECT coalesce(string_agg(table_name, ',' ORDER BY table_name), '') "
                           "FROM information_schema.tables WHERE table_schema = 'uploads' AND table_name NOT LIKE '\\_%'")


def load_app_schema(conn: psycopg.Connection, n_samples: int = 3, include_store: bool = True,
                    std_tables: list[str] | None = None) -> SchemaContext:
    if include_store:
        ctx = load_schema_context(conn, "public", n_samples)
    else:
        ctx = SchemaContext("public", {})
        if std_tables:
            std = load_schema_context(conn, "std", n_samples)
            for name in std.tables:
                if name in std_tables:
                    ctx.tables[name] = std.tables[name]
    up = load_schema_context(conn, "uploads", n_samples)
    for name, t in up.tables.items():
        if name not in ctx.tables:
            ctx.tables[name] = t
    return ctx
