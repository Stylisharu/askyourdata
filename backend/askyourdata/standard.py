from __future__ import annotations

import datetime as dt
import hashlib
import json
import re
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation

import psycopg
from psycopg import sql

from . import uploads

KINDS = ("sales", "products", "customers", "other")
STD_TABLES = ("customers", "products", "orders", "order_items")


@dataclass(frozen=True)
class Field:
    key: str
    label: str
    required: bool = False
    want: str = "any"


FIELDS: dict[str, list[Field]] = {
    "sales": [
        Field("ordered_at", "Date of the sale", True, "date"),
        Field("order_id", "Order or receipt number"),
        Field("order_total", "Amount paid for the order", False, "number"),
        Field("product", "Product name", False, "text"),
        Field("category", "Product category", False, "text"),
        Field("quantity", "Quantity", False, "number"),
        Field("unit_price", "Unit price", False, "number"),
        Field("line_total", "Line amount (quantity x price)", False, "number"),
        Field("discount", "Discount", False, "number"),
        Field("customer_name", "Customer name", False, "text"),
        Field("customer_email", "Customer email", False, "text"),
        Field("city", "Customer city", False, "text"),
        Field("payment_method", "Payment method", False, "text"),
        Field("channel", "Sales channel", False, "text"),
        Field("status", "Order status", False, "text"),
    ],
    "products": [
        Field("name", "Product name", True, "text"),
        Field("category", "Category", False, "text"),
        Field("price", "Price", False, "number"),
        Field("sku", "Product code (SKU)"),
    ],
    "customers": [
        Field("name", "Customer name", False, "text"),
        Field("email", "Email", False, "text"),
        Field("phone", "Phone"),
        Field("city", "City", False, "text"),
        Field("first_seen", "Customer since", False, "date"),
        Field("customer_id", "Customer number"),
    ],
}

SYNONYMS: dict[str, list[str]] = {
    "ordered_at": ["order_date", "ordered_at", "sale_date", "transaction_date", "date_time", "datetime", "created_at",
                   "date", "paid_at", "time", "timestamp", "invoice_date", "purchase_date", "order_created"],
    "order_id": ["order_id", "order_number", "order_no", "order", "receipt_number", "receipt_id", "receipt",
                 "transaction_id", "invoice_number", "invoice_no", "invoice", "sale_id", "ticket", "check_number"],
    "order_total": ["order_total", "total", "grand_total", "total_amount", "amount_paid", "total_collected",
                    "net_total", "sale_amount", "total_sales", "amount", "revenue", "sales"],
    "product": ["product", "product_name", "item", "item_name", "lineitem_name", "description", "product_title",
                "service", "menu_item"],
    "category": ["category", "product_category", "item_category", "product_type", "department", "type"],
    "quantity": ["quantity", "qty", "units", "lineitem_quantity", "count", "units_sold", "quantity_sold"],
    "unit_price": ["unit_price", "price", "item_price", "lineitem_price", "price_per_unit", "rate", "base_price"],
    "line_total": ["line_total", "line_amount", "item_total", "lineitem_total", "extended_price"],
    "discount": ["discount", "discounts", "discount_amount", "total_discount"],
    "customer_name": ["customer_name", "customer", "client", "client_name", "buyer", "billing_name", "bill_to",
                      "name_on_order", "full_name"],
    "customer_email": ["customer_email", "email", "email_address", "buyer_email"],
    "city": ["city", "customer_city", "billing_city", "shipping_city", "town"],
    "payment_method": ["payment_method", "payment_type", "payment", "tender", "tender_type", "card_brand",
                       "paid_with", "payment_gateway"],
    "channel": ["sales_channel", "channel", "order_type", "source", "dining_option", "fulfillment"],
    "status": ["status", "order_status", "financial_status", "payment_status", "state"],
    "name": ["product_name", "item_name", "name", "product", "item", "title", "customer_name", "full_name"],
    "price": ["price", "unit_price", "list_price", "retail_price", "sale_price", "variant_price"],
    "sku": ["sku", "product_code", "item_code", "code", "barcode", "product_id", "item_id"],
    "email": ["email", "email_address", "customer_email"],
    "phone": ["phone", "phone_number", "mobile", "telephone"],
    "first_seen": ["customer_since", "first_seen", "created_at", "joined", "signup_date", "first_visit", "created"],
    "customer_id": ["customer_id", "customer_number", "client_id", "account_number", "reference_id"],
}


class LoadError(ValueError):
    pass


def upgrade_hint() -> LoadError:
    return LoadError("The standard tables aren't set up in this database yet. "
                     "Run: python db/setup_db.py --upgrade  (with ADMIN_DSN set), then try again.")


@dataclass
class Parsed:
    names: list[str]
    originals: list[str]
    types: list[str]
    converters: list
    rows: list[list]

    def column_info(self) -> list[dict]:
        out = []
        for i, (n, o, t) in enumerate(zip(self.names, self.originals, self.types)):
            samples = [r[i] for r in self.rows if r[i] not in (None, "")][:3]
            out.append({"name": n, "original": o, "type": t, "samples": [str(s)[:40] for s in samples]})
        return out


def parse(filename: str, data: bytes) -> Parsed:
    try:
        headers, body = uploads.read_rows(filename, data)
    except uploads.UploadError as e:
        raise LoadError(str(e)) from e
    names = uploads.column_names(headers)
    types, convs = [], []
    for i in range(len(names)):
        t, c = uploads.infer([r[i] for r in body])
        types.append(t)
        convs.append(c)
    return Parsed(names, ["" if h is None else str(h) for h in headers], types, convs, body)


def layout_signature(names: list[str]) -> str:
    return hashlib.sha1("|".join(sorted(names)).encode()).hexdigest()[:10]


def _fits(want: str, pg_type: str) -> bool:
    if want == "number":
        return pg_type in ("numeric", "bigint")
    if want == "date":
        return pg_type in ("date", "timestamp")
    if want == "text":
        return pg_type == "text"
    return True


_ORDER_NO = re.compile(r"^#?[A-Za-z]{0,4}-?\d+$")


def guess_mapping(kind: str, names: list[str], types: list[str], samples: dict[str, list] | None = None) -> dict[str, str]:
    if kind not in FIELDS:
        return {}
    taken: set[str] = set()
    mapping: dict[str, str] = {}
    by_name = dict(zip(names, types))
    for f in FIELDS[kind]:
        options = SYNONYMS.get(f.key, [f.key])
        pick = next((n for n in options if n in by_name and n not in taken and _fits(f.want, by_name[n])), None)
        if pick is None:
            pick = next((n for o in options if len(o) > 3 for n in names
                         if n not in taken and re.search(rf"(^|_){re.escape(o)}(_|$)", n) and _fits(f.want, by_name[n])), None)
        if pick:
            mapping[f.key] = pick
            taken.add(pick)
    if kind == "sales" and "order_id" not in mapping and "name" in by_name and "name" not in taken and samples:
        vals = [str(v) for v in samples.get("name", []) if v not in (None, "")]
        if vals and all(_ORDER_NO.match(v) for v in vals):
            mapping["order_id"] = "name"
    return mapping


def guess_kind(names: list[str], types: list[str], samples: dict[str, list] | None = None) -> str:
    sales = guess_mapping("sales", names, types, samples)
    has_money = any(k in sales for k in ("order_total", "line_total", "unit_price"))
    if "ordered_at" in sales and has_money:
        return "sales"
    prods = guess_mapping("products", names, types)
    if "name" in prods and ("price" in prods or "sku" in prods) and not any(n in names for n in ("email", "email_address")):
        return "products"
    cust = guess_mapping("customers", names, types)
    if "email" in cust or ("name" in cust and ("phone" in cust or "city" in cust)):
        return "customers"
    return "other"


def check_mapping(kind: str, mapping: dict, names: list[str]) -> dict[str, str]:
    if kind not in KINDS:
        raise LoadError(f"Choose what the file holds: {', '.join(KINDS)}.")
    if kind == "other":
        return {}
    valid = {f.key for f in FIELDS[kind]}
    clean = {k: v for k, v in (mapping or {}).items() if k in valid and v}
    unknown = [v for v in clean.values() if v not in names]
    if unknown:
        raise LoadError(f"The file has no column called {unknown[0]}.")
    missing = [f.label for f in FIELDS[kind] if f.required and f.key not in clean]
    if missing:
        raise LoadError(f"Choose the column that holds: {', '.join(missing)}.")
    if kind == "sales" and not any(k in clean for k in ("order_total", "line_total", "unit_price")):
        raise LoadError("Choose the column with the amount paid (order total), or the price and quantity.")
    if kind == "customers" and not any(k in clean for k in ("name", "email")):
        raise LoadError("Choose the column with the customer's name or email.")
    return clean


def start_run(conn: psycopg.Connection, source: str, trigger: str) -> int:
    return conn.execute("INSERT INTO ingest.sync_runs (source, trigger) VALUES (%s, %s) RETURNING run_id",
                        (source, trigger)).fetchone()[0]


def finish_run(conn: psycopg.Connection, run_id: int, status: str, counts: dict | None = None, message: str = "") -> None:
    c = counts or {}
    conn.execute("""UPDATE ingest.sync_runs SET finished_at = now(), status = %s, rows_read = %s, inserted = %s,
                    updated = %s, skipped = %s, message = %s WHERE run_id = %s""",
                 (status, c.get("rows_read", 0), c.get("inserted", 0), c.get("updated", 0), c.get("skipped", 0),
                  message[:500] or None, run_id))


def record_error(upload_dsn: str, source: str, trigger: str, message: str) -> None:
    with psycopg.connect(upload_dsn, connect_timeout=5) as conn:
        run = start_run(conn, source, trigger)
        finish_run(conn, run, "error", message=message)
        conn.execute("UPDATE ingest.connections SET status = 'error', last_error = %s WHERE source = %s",
                     (message[:500], source))
        conn.commit()


def _money(v) -> Decimal | None:
    if v in (None, ""):
        return None
    if isinstance(v, Decimal):
        return v
    if isinstance(v, (int, float)):
        return Decimal(str(v))
    t = uploads._num_text(str(v))
    try:
        return Decimal(t) if t else None
    except InvalidOperation:
        return None


def _when(v) -> dt.datetime | None:
    if v in (None, ""):
        return None
    if isinstance(v, dt.datetime):
        return v.replace(tzinfo=None)
    if isinstance(v, dt.date):
        return dt.datetime.combine(v, dt.time())
    return None


def _text(v) -> str | None:
    if v in (None, ""):
        return None
    s = str(v).strip()
    return s[:300] or None


def _jsonable(v):
    if isinstance(v, Decimal):
        return float(v)
    if isinstance(v, (dt.date, dt.datetime)):
        return v.isoformat()
    return v


def _key(*parts) -> str:
    return ":".join(str(p) for p in parts)


def _lower(s: str | None) -> str:
    return re.sub(r"\s+", " ", (s or "").strip().lower())


def _same_or_sum(values: list[Decimal]) -> Decimal | None:
    vals = [v for v in values if v is not None]
    if not vals:
        return None
    return vals[0] if all(v == vals[0] for v in vals) else sum(vals, Decimal(0))


@dataclass
class StdRows:
    customers: dict[str, tuple] = field(default_factory=dict)
    products: dict[str, tuple] = field(default_factory=dict)
    orders: dict[str, tuple] = field(default_factory=dict)
    items: list[tuple] = field(default_factory=list)
    skipped: int = 0
    rows_read: int = 0


def build_from_file(p: Parsed, kind: str, mapping: dict[str, str], source: str) -> StdRows:
    idx = {n: i for i, n in enumerate(p.names)}
    out = StdRows(rows_read=len(p.rows))

    def get(row, fkey):
        col = mapping.get(fkey)
        if not col:
            return None
        i = idx[col]
        v = row[i]
        try:
            return p.converters[i](v)
        except (ValueError, TypeError, InvalidOperation):
            return None

    if kind == "products":
        for r in p.rows:
            name = _text(get(r, "name"))
            if not name:
                out.skipped += 1
                continue
            pid = _key(source, _lower(_text(get(r, "sku")) or name))
            out.products[pid] = (pid, name, _text(get(r, "category")), _money(get(r, "price")), source)
        return out

    if kind == "customers":
        for r in p.rows:
            name, email = _text(get(r, "name")), _text(get(r, "email"))
            if not (name or email):
                out.skipped += 1
                continue
            city = _text(get(r, "city"))
            cid = _key(source, _lower(_text(get(r, "customer_id")) or email or f"{name}|{city or ''}"))
            seen = _when(get(r, "first_seen"))
            out.customers[cid] = (cid, name, email, _text(get(r, "phone")), city, seen.date() if seen else None, source)
        return out

    line_level = any(k in mapping for k in ("product", "quantity", "unit_price", "line_total"))
    mapped_cols = set(mapping.values())
    extra_cols = [n for n in p.names if n not in mapped_cols][:20]
    groups: dict[str, list[list]] = {}
    for r in p.rows:
        oid = _text(get(r, "order_id"))
        if oid:
            key = _key(source, oid)
        else:
            key = _key(source, "row", hashlib.sha1(json.dumps([str(v) for v in r]).encode()).hexdigest()[:16])
        groups.setdefault(key, []).append(r)

    for okey, rows in groups.items():
        first = rows[0]
        when = next((w for w in (_when(get(r, "ordered_at")) for r in rows) if w), None)
        if when is None:
            out.skipped += len(rows)
            continue
        lines = []
        if line_level:
            for n, r in enumerate(rows, start=1):
                qty = _money(get(r, "quantity"))
                qty = qty if qty is not None else Decimal(1)
                price = _money(get(r, "unit_price"))
                lt = _money(get(r, "line_total"))
                if lt is None and price is not None:
                    lt = (qty * price).quantize(Decimal("0.01"))
                if price is None and lt is not None and qty:
                    price = (lt / qty).quantize(Decimal("0.01"))
                pname = _text(get(r, "product"))
                cat = _text(get(r, "category"))
                pid = _key(source, _lower(pname)) if pname else None
                if pid:
                    out.products[pid] = (pid, pname, cat, price, source)
                lines.append((okey, n, pid, pname, cat, qty, price, lt))
        total = _same_or_sum([_money(get(r, "order_total")) for r in rows])
        discount = _same_or_sum([_money(get(r, "discount")) for r in rows]) or Decimal(0)
        if total is None:
            line_sum = [l[7] for l in lines if l[7] is not None]
            if not line_sum:
                out.skipped += len(rows)
                continue
            total = sum(line_sum, Decimal(0)) - discount
        name, email = _text(get(first, "customer_name")), _text(get(first, "customer_email"))
        cid = None
        if name or email:
            city = _text(get(first, "city"))
            cid = _key(source, _lower(email or f"{name}|{city or ''}"))
            prev = out.customers.get(cid)
            seen = min(when.date(), prev[5]) if prev and prev[5] else when.date()
            out.customers[cid] = (cid, name, email, None, city, seen, source)
        extra = {c: _jsonable(p.converters[idx[c]](first[idx[c]])) for c in extra_cols
                 if first[idx[c]] not in (None, "")}
        number = _text(get(first, "order_id"))
        out.orders[okey] = (okey, number, when, cid, _text(get(first, "channel")), _text(get(first, "payment_method")),
                            (_text(get(first, "status")) or "").lower() or None, discount, total, None,
                            json.dumps(extra) if extra else None, source)
        out.items.extend(lines)
    return out


_COLS = {
    "customers": ("customer_id", "name", "email", "phone", "city", "first_seen", "source"),
    "products": ("product_id", "name", "category", "price", "source"),
    "orders": ("order_id", "order_number", "ordered_at", "customer_id", "channel", "payment_method", "status",
               "discount", "total", "currency", "extra", "source"),
    "order_items": ("order_id", "line_no", "product_id", "product_name", "category", "quantity", "unit_price",
                    "line_total"),
}
_PK = {"customers": "customer_id", "products": "product_id", "orders": "order_id"}
_TYPES = {"first_seen": "date", "price": "numeric", "ordered_at": "timestamp", "discount": "numeric",
          "total": "numeric", "extra": "jsonb", "line_no": "int", "quantity": "numeric", "unit_price": "numeric",
          "line_total": "numeric"}


def _stage(cur, table: str, rows) -> str:
    tmp = f"tmp_{table}"
    cols = _COLS[table]
    cur.execute(sql.SQL("CREATE TEMP TABLE {} ({}) ON COMMIT DROP").format(
        sql.Identifier(tmp), sql.SQL(", ").join(sql.SQL("{} {}").format(sql.Identifier(c), sql.SQL(_TYPES.get(c, "text")))
                                               for c in cols)))
    with cur.copy(sql.SQL("COPY {} FROM STDIN").format(sql.Identifier(tmp))) as cp:
        for r in rows:
            cp.write_row(r)
    return tmp


def _upsert(cur, table: str, rows, keep_existing: tuple[str, ...] = ()) -> tuple[int, int]:
    if not rows:
        return 0, 0
    tmp = _stage(cur, table, rows)
    cols, pk = _COLS[table], _PK[table]
    upd = [c for c in cols if c != pk]
    sets = sql.SQL(", ").join(
        sql.SQL("{c} = coalesce(EXCLUDED.{c}, t.{c})").format(c=sql.Identifier(c)) if c in keep_existing
        else sql.SQL("{c} = EXCLUDED.{c}").format(c=sql.Identifier(c)) for c in upd)
    changed = sql.SQL(" OR ").join(
        sql.SQL("t.{c} IS DISTINCT FROM coalesce(EXCLUDED.{c}, t.{c})" if c in keep_existing
                else "t.{c} IS DISTINCT FROM EXCLUDED.{c}").format(c=sql.Identifier(c)) for c in upd)
    extra = sql.SQL(", synced_at = now()") if table == "orders" else sql.SQL("")
    q = sql.SQL("""INSERT INTO std.{t} AS t ({cols}) SELECT DISTINCT ON ({pk}) {cols} FROM {tmp} ORDER BY {pk}
                   ON CONFLICT ({pk}) DO UPDATE SET {sets}{extra} WHERE {changed}
                   RETURNING (xmax = 0)""").format(
        t=sql.Identifier(table), cols=sql.SQL(", ").join(map(sql.Identifier, cols)), pk=sql.Identifier(pk),
        tmp=sql.Identifier(tmp), sets=sets, extra=extra, changed=changed)
    flags = [r[0] for r in cur.execute(q).fetchall()]
    return sum(flags), len(flags) - sum(flags)


def write_std(conn: psycopg.Connection, data: StdRows) -> dict:
    cur = conn.cursor()
    cur.execute("SELECT set_config('statement_timeout', '120000', true)")
    c_new, c_upd = _upsert(cur, "customers", data.customers.values(), keep_existing=("email", "phone", "city", "name"))
    p_new, p_upd = _upsert(cur, "products", data.products.values(), keep_existing=("category", "price"))
    o_new, o_upd = _upsert(cur, "orders", data.orders.values())
    if data.orders:
        cur.execute("CREATE TEMP TABLE tmp_order_ids (order_id text) ON COMMIT DROP")
        with cur.copy("COPY tmp_order_ids FROM STDIN") as cp:
            for k in data.orders:
                cp.write_row((k,))
        cur.execute("DELETE FROM std.order_items WHERE order_id IN (SELECT order_id FROM tmp_order_ids)")
        if data.items:
            tmp = _stage(cur, "order_items", data.items)
            cur.execute(sql.SQL("INSERT INTO std.order_items SELECT DISTINCT ON (order_id, line_no) * FROM {} "
                                "ORDER BY order_id, line_no").format(sql.Identifier(tmp)))
    _describe_extra(cur)
    main_new, main_upd, main_n = (o_new, o_upd, len(data.orders)) if data.orders else \
        (p_new, p_upd, len(data.products)) if data.products else (c_new, c_upd, len(data.customers))
    return {"rows_read": data.rows_read, "inserted": main_new, "updated": main_upd,
            "skipped": data.skipped + (main_n - main_new - main_upd),
            "orders": len(data.orders), "items": len(data.items), "products": len(data.products),
            "customers": len(data.customers),
            "new": {"orders": o_new, "products": p_new, "customers": c_new},
            "changed": {"orders": o_upd, "products": p_upd, "customers": c_upd}}


def _describe_extra(cur) -> None:
    keys = [r[0] for r in cur.execute(
        "SELECT k FROM (SELECT DISTINCT jsonb_object_keys(extra) AS k FROM std.orders WHERE extra IS NOT NULL) s "
        "ORDER BY k LIMIT 30").fetchall()]
    text = "Other fields from the source that have no standard column"
    if keys:
        text += "; read them with extra->>'key'. Keys: " + ", ".join(keys)
    cur.execute(sql.SQL("COMMENT ON COLUMN std.orders.extra IS {}").format(sql.Literal(text)))


def preview(upload_dsn: str, filename: str, data: bytes) -> dict:
    p = parse(filename, data)
    sig = layout_signature(p.names)
    source = f"file:{sig}"
    try:
        with psycopg.connect(upload_dsn, connect_timeout=5) as conn:
            known = conn.execute("SELECT mapping, label FROM ingest.connections WHERE source = %s", (source,)).fetchone()
            batch = conn.execute("INSERT INTO ingest.raw_batches (source, filename, content) VALUES (%s, %s, %s) "
                                 "RETURNING batch_id", (source, filename[:200], data)).fetchone()[0]
            conn.execute("DELETE FROM ingest.raw_batches WHERE status = 'pending' AND received_at < now() - interval '1 day'")
            conn.commit()
    except psycopg.errors.UndefinedTable as e:
        raise upgrade_hint() from e
    except psycopg.errors.InsufficientPrivilege as e:
        raise upgrade_hint() from e
    smp = {n: [r[i] for r in p.rows[:50]] for i, n in enumerate(p.names)}
    guesses = {k: guess_mapping(k, p.names, p.types, smp) for k in FIELDS}
    if known and known[0]:
        kind, mapping, remembered = known[0].get("kind", "other"), known[0].get("fields", {}), True
    else:
        kind = guess_kind(p.names, p.types, smp)
        mapping, remembered = guesses.get(kind, {}), False
    return {"batch_id": batch, "filename": filename, "rows": len(p.rows), "columns": p.column_info(),
            "kind": kind, "mapping": mapping, "guesses": guesses, "remembered": remembered, "source": source,
            "fields": {k: [f.__dict__ for f in v] for k, v in FIELDS.items()}}


def confirm(upload_dsn: str, batch_id: int, kind: str, mapping: dict, reserved_names: set[str],
            trigger: str = "upload") -> dict:
    with psycopg.connect(upload_dsn, connect_timeout=5) as conn:
        row = conn.execute("SELECT source, filename, content, status FROM ingest.raw_batches WHERE batch_id = %s",
                           (batch_id,)).fetchone()
        if not row:
            raise LoadError("That upload has expired. Add the file again.")
        source, filename, content, status = row[0], row[1], bytes(row[2]), row[3]
        if status == "loaded":
            raise LoadError("That file has already been added.")
    p = parse(filename, content)
    fields = check_mapping(kind, mapping, p.names)

    if kind == "other":
        try:
            res = uploads.create_table(upload_dsn, filename, content, reserved_names)
        except uploads.UploadError as e:
            raise LoadError(str(e)) from e
        with psycopg.connect(upload_dsn, connect_timeout=5) as conn:
            conn.execute("UPDATE ingest.raw_batches SET status = 'loaded' WHERE batch_id = %s", (batch_id,))
            conn.commit()
        return {"kind": "other", "table": res.table, "rows": res.rows, "replaced": res.replaced,
                "suggestions": res.suggestions, "file": filename}

    data = build_from_file(p, kind, fields, source)
    with psycopg.connect(upload_dsn, connect_timeout=5) as conn:
        run = start_run(conn, source, trigger)
        conn.commit()
        try:
            counts = write_std(conn, data)
            conn.execute("""INSERT INTO ingest.connections (source, kind, label, mapping, last_synced_at, status, last_error)
                            VALUES (%s, 'file', %s, %s, now(), 'active', NULL)
                            ON CONFLICT (source) DO UPDATE SET mapping = EXCLUDED.mapping, last_synced_at = now(),
                              status = 'active', last_error = NULL""",
                         (source, f"{filename} ({kind})", json.dumps({"kind": kind, "fields": fields, "file": filename})))
            conn.execute("UPDATE ingest.raw_batches SET status = 'loaded', run_id = %s WHERE batch_id = %s", (run, batch_id))
            finish_run(conn, run, "ok", counts)
            conn.commit()
        except Exception as e:
            conn.rollback()
            finish_run(conn, run, "error", message=str(e).splitlines()[0])
            conn.commit()
            if isinstance(e, psycopg.Error):
                raise LoadError(f"The data couldn't be saved ({str(e).splitlines()[0][:160]}).") from e
            raise
        conn.autocommit = True
        for t in STD_TABLES:
            conn.execute(sql.SQL("ANALYZE std.{}").format(sql.Identifier(t)))
    return {"kind": kind, "source": source, "file": filename, **counts}


def sources(upload_dsn: str) -> list[dict]:
    q = """SELECT c.source, c.kind, c.label, c.status, c.last_synced_at, c.last_error, c.mapping,
                  (SELECT count(*) FROM std.orders o WHERE o.source = c.source),
                  (SELECT count(*) FROM std.products p WHERE p.source = c.source),
                  (SELECT count(*) FROM std.customers u WHERE u.source = c.source),
                  r.status, r.finished_at, r.inserted, r.updated, r.message, r.trigger
           FROM ingest.connections c
           LEFT JOIN LATERAL (SELECT * FROM ingest.sync_runs s WHERE s.source = c.source
                              ORDER BY started_at DESC LIMIT 1) r ON true
           WHERE c.status <> 'disconnected'
           ORDER BY c.created_at"""
    try:
        with psycopg.connect(upload_dsn, connect_timeout=5) as conn:
            rows = conn.execute(q).fetchall()
    except (psycopg.errors.UndefinedTable, psycopg.errors.InvalidSchemaName, psycopg.errors.InsufficientPrivilege):
        return []
    out = []
    for (src, kind, label, status, synced, err, mapping, n_o, n_p, n_c, r_status, r_at, r_new, r_upd, r_msg, r_trig) in rows:
        out.append({"source": src, "kind": kind, "label": label, "status": status,
                    "last_synced_at": synced.isoformat() if synced else None, "last_error": err,
                    "holds": (mapping or {}).get("kind") if kind == "file" else "sales",
                    "orders": n_o, "products": n_p, "customers": n_c,
                    "last_run": {"status": r_status, "at": r_at.isoformat() if r_at else None, "inserted": r_new,
                                 "updated": r_upd, "message": r_msg, "trigger": r_trig} if r_status else None})
    return out


def remove_source(upload_dsn: str, source: str) -> None:
    with psycopg.connect(upload_dsn, connect_timeout=5) as conn:
        if not conn.execute("SELECT 1 FROM ingest.connections WHERE source = %s", (source,)).fetchone():
            raise LoadError("That data source doesn't exist.")
        conn.execute("DELETE FROM std.orders WHERE source = %s", (source,))
        conn.execute("DELETE FROM std.products WHERE source = %s", (source,))
        conn.execute("DELETE FROM std.customers WHERE source = %s", (source,))
        conn.execute("DELETE FROM ingest.raw_batches WHERE source = %s", (source,))
        conn.execute("DELETE FROM ingest.connections WHERE source = %s", (source,))
        cur = conn.cursor()
        _describe_extra(cur)
        conn.commit()


def std_counts(conn: psycopg.Connection) -> dict[str, int]:
    try:
        r = conn.execute("SELECT (SELECT count(*) FROM std.orders), (SELECT count(*) FROM std.products), "
                         "(SELECT count(*) FROM std.customers)").fetchone()
        conn.rollback()
        return {"orders": r[0], "order_items": r[0], "products": r[1], "customers": r[2]}
    except psycopg.Error:
        conn.rollback()
        return {"orders": 0, "order_items": 0, "products": 0, "customers": 0}


TEMPLATES = {
    "sales": ["Order ID", "Order Date", "Customer Name", "Customer Email", "City", "Product", "Category",
              "Quantity", "Unit Price", "Discount", "Order Total", "Payment Method", "Sales Channel"],
    "products": ["Product Name", "Category", "Price", "SKU"],
    "customers": ["Customer Name", "Email", "Phone", "City", "Customer Since"],
}
TEMPLATE_EXAMPLES = {
    "sales": [["1001", "2026-11-02 09:15", "Ava Patel", "ava@example.com", "Newark", "Sourdough Loaf", "Bread", "1",
               "8.50", "0", "8.50", "Card", "In-store"],
              ["1002", "2026-11-02 10:40", "", "", "", "Latte", "Drinks", "2", "5.25", "0", "10.50", "Cash", "In-store"]],
    "products": [["Sourdough Loaf", "Bread", "8.50", "BR-001"], ["Latte", "Drinks", "5.25", "DR-004"]],
    "customers": [["Ava Patel", "ava@example.com", "555-0101", "Newark", "2025-03-14"]],
}


def template_csv(kind: str) -> str:
    import csv
    import io
    if kind not in TEMPLATES:
        raise LoadError("Unknown template.")
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(TEMPLATES[kind])
    w.writerows(TEMPLATE_EXAMPLES[kind])
    return buf.getvalue()
