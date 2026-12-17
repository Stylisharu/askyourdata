from __future__ import annotations

import argparse
import csv
import os
import sys
import time
from pathlib import Path

import psycopg
from psycopg import sql
from psycopg.conninfo import conninfo_to_dict, make_conninfo

HERE = Path(__file__).resolve().parent

FILES = {
    "product_category_name_translation.csv": ("stg_categories", ["product_category_name", "product_category_name_english"]),
    "olist_customers_dataset.csv": ("stg_customers", ["customer_id", "customer_unique_id", "customer_zip_code_prefix", "customer_city", "customer_state"]),
    "olist_sellers_dataset.csv": ("stg_sellers", ["seller_id", "seller_zip_code_prefix", "seller_city", "seller_state"]),
    "olist_products_dataset.csv": ("stg_products", ["product_id", "product_category_name", "product_name_lenght", "product_description_lenght", "product_photos_qty", "product_weight_g", "product_length_cm", "product_height_cm", "product_width_cm"]),
    "olist_orders_dataset.csv": ("stg_orders", ["order_id", "customer_id", "order_status", "order_purchase_timestamp", "order_approved_at", "order_delivered_carrier_date", "order_delivered_customer_date", "order_estimated_delivery_date"]),
    "olist_order_items_dataset.csv": ("stg_items", ["order_id", "order_item_id", "product_id", "seller_id", "shipping_limit_date", "price", "freight_value"]),
    "olist_order_payments_dataset.csv": ("stg_payments", ["order_id", "payment_sequential", "payment_type", "payment_installments", "payment_value"]),
    "olist_order_reviews_dataset.csv": ("stg_reviews", ["review_id", "order_id", "review_score", "review_comment_title", "review_comment_message", "review_creation_date", "review_answer_timestamp"]),
}

TRANSFORM = """
INSERT INTO product_categories (category_name, category_name_english)
  SELECT DISTINCT ON (product_category_name) product_category_name, product_category_name_english
  FROM stg_categories WHERE product_category_name IS NOT NULL;
INSERT INTO product_categories (category_name, category_name_english)
  SELECT DISTINCT product_category_name, product_category_name FROM stg_products
  WHERE product_category_name IS NOT NULL
ON CONFLICT (category_name) DO NOTHING;

INSERT INTO customers
  SELECT customer_id, customer_unique_id, customer_zip_code_prefix, customer_city, upper(customer_state)
  FROM stg_customers ON CONFLICT DO NOTHING;
INSERT INTO sellers
  SELECT seller_id, seller_zip_code_prefix, seller_city, upper(seller_state)
  FROM stg_sellers ON CONFLICT DO NOTHING;
INSERT INTO products
  SELECT product_id, product_category_name,
         product_name_lenght::numeric::int, product_description_lenght::numeric::int,
         product_photos_qty::numeric::int, product_weight_g::numeric::int,
         product_length_cm::numeric::int, product_height_cm::numeric::int, product_width_cm::numeric::int
  FROM stg_products ON CONFLICT DO NOTHING;
INSERT INTO orders
  SELECT order_id, customer_id, order_status, order_purchase_timestamp::timestamp,
         order_approved_at::timestamp, order_delivered_carrier_date::timestamp,
         order_delivered_customer_date::timestamp, order_estimated_delivery_date::timestamp
  FROM stg_orders ON CONFLICT DO NOTHING;
INSERT INTO order_items
  SELECT order_id, order_item_id::int, product_id, seller_id, shipping_limit_date::timestamp,
         price::numeric, freight_value::numeric
  FROM stg_items ON CONFLICT DO NOTHING;
INSERT INTO order_payments
  SELECT order_id, payment_sequential::int, payment_type, payment_installments::int, payment_value::numeric
  FROM stg_payments ON CONFLICT DO NOTHING;
INSERT INTO order_reviews
  SELECT review_id, order_id, review_score::smallint, review_comment_title, review_comment_message,
         review_creation_date::timestamp, review_answer_timestamp::timestamp
  FROM stg_reviews ON CONFLICT DO NOTHING;
"""


def log(msg: str) -> None:
    print(f"[setup_db] {msg}", flush=True)


def with_db(dsn: str, dbname: str) -> str:
    d = conninfo_to_dict(dsn)
    d["dbname"] = dbname
    return make_conninfo(**d)


def ensure_roles(admin: psycopg.Connection, dbname: str, owner_pw: str, ro_pw: str, create_db: bool,
                 up_pw: str = "uploader_dev_pw") -> None:
    me = admin.execute("SELECT current_user").fetchone()[0]
    for role, pw in (("app_owner", owner_pw), ("app_readonly", ro_pw), ("app_uploader", up_pw)):
        exists = admin.execute("SELECT 1 FROM pg_roles WHERE rolname = %s", (role,)).fetchone()
        verb = "ALTER" if exists else "CREATE"
        admin.execute(sql.SQL("{} ROLE {} LOGIN PASSWORD {}").format(
            sql.SQL(verb), sql.Identifier(role), sql.Literal(pw)))
        log(f"{'altered' if exists else 'created'} role {role}")
    admin.execute(sql.SQL("GRANT app_owner TO {}").format(sql.Identifier(me)))

    if create_db:
        if not admin.execute("SELECT 1 FROM pg_database WHERE datname = %s", (dbname,)).fetchone():
            admin.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(dbname)))
            log(f"created database {dbname}")
    admin.execute(sql.SQL("REVOKE ALL ON DATABASE {} FROM PUBLIC").format(sql.Identifier(dbname)))
    admin.execute(sql.SQL("GRANT CONNECT, CREATE, TEMPORARY ON DATABASE {} TO app_owner").format(sql.Identifier(dbname)))
    admin.execute(sql.SQL("GRANT CONNECT ON DATABASE {} TO app_readonly").format(sql.Identifier(dbname)))
    admin.execute(sql.SQL("GRANT CONNECT, TEMPORARY ON DATABASE {} TO app_uploader").format(sql.Identifier(dbname)))
    for stmt in ("ALTER ROLE app_uploader SET statement_timeout = '60s'",
                 "ALTER ROLE app_uploader SET search_path = uploads",
                 "ALTER ROLE app_uploader CONNECTION LIMIT 5"):
        admin.execute(stmt)

    for stmt in (
        "ALTER ROLE app_readonly SET default_transaction_read_only = on",
        "ALTER ROLE app_readonly SET statement_timeout = '5s'",
        "ALTER ROLE app_readonly SET idle_in_transaction_session_timeout = '10s'",
        "ALTER ROLE app_readonly SET work_mem = '16MB'",
        "ALTER ROLE app_readonly SET search_path = public",
        "ALTER ROLE app_readonly CONNECTION LIMIT 20",
    ):
        admin.execute(stmt)


def read_csv_rows(path: Path, expected: list[str]):
    with path.open(newline="", encoding="utf-8-sig") as f:
        reader = csv.reader(f)
        header = [h.strip() for h in next(reader)]
        if header != expected:
            raise SystemExit(f"{path.name}: unexpected header {header}, expected {expected}")
        for row in reader:
            yield [v if v != "" else None for v in row]


UPLOAD_GRANTS = (
    "CREATE SCHEMA IF NOT EXISTS uploads",
    "REVOKE ALL ON SCHEMA uploads FROM PUBLIC",
    "GRANT USAGE, CREATE ON SCHEMA uploads TO app_uploader",
    "GRANT USAGE ON SCHEMA uploads TO app_readonly",
)


def setup_std(conn: psycopg.Connection) -> None:
    conn.execute((HERE / "std.sql").read_text())
    for schema in ("std", "ingest"):
        conn.execute(sql.SQL("ALTER SCHEMA {} OWNER TO app_owner").format(sql.Identifier(schema)))
        for (name,) in conn.execute("SELECT c.relname FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace "
                                    "WHERE n.nspname = %s AND c.relkind = 'r'", (schema,)).fetchall():
            conn.execute(sql.SQL("ALTER TABLE {} OWNER TO app_uploader").format(sql.Identifier(schema, name)))
    for stmt in (
        "REVOKE ALL ON SCHEMA std FROM PUBLIC",
        "GRANT USAGE ON SCHEMA std TO app_uploader, app_readonly",
        "GRANT SELECT ON ALL TABLES IN SCHEMA std TO app_readonly",
        "REVOKE ALL ON SCHEMA ingest FROM PUBLIC",
        "GRANT USAGE ON SCHEMA ingest TO app_uploader",
        "ALTER ROLE app_uploader SET search_path = uploads, ingest, public",
    ):
        conn.execute(stmt)


def load(conn: psycopg.Connection, data_dir: Path) -> None:
    conn.execute("SET ROLE app_owner")
    conn.execute((HERE / "schema.sql").read_text())
    log("schema created")

    for fname, (stg, cols) in FILES.items():
        path = data_dir / fname
        if not path.exists():
            raise SystemExit(f"missing {path}. Download the Olist dataset from Kaggle into {data_dir}")
        conn.execute(sql.SQL("CREATE TEMP TABLE {} ({})").format(
            sql.Identifier(stg), sql.SQL(", ").join(sql.SQL("{} text").format(sql.Identifier(c)) for c in cols)))
        n = 0
        with conn.cursor().copy(sql.SQL("COPY {} FROM STDIN").format(sql.Identifier(stg))) as cp:
            for row in read_csv_rows(path, cols):
                cp.write_row(row)
                n += 1
        log(f"staged {n:>7} rows from {fname}")

    conn.execute(TRANSFORM)
    conn.execute((HERE / "indexes.sql").read_text())
    conn.execute((HERE / "internal.sql").read_text())

    for stmt in (
        "REVOKE ALL ON SCHEMA internal FROM PUBLIC",
        "GRANT USAGE ON SCHEMA public TO app_readonly",
        "GRANT USAGE ON SCHEMA raw TO app_readonly",
        "GRANT SELECT ON ALL TABLES IN SCHEMA public TO app_readonly",
        "GRANT SELECT ON ALL TABLES IN SCHEMA raw TO app_readonly",
        *UPLOAD_GRANTS,
    ):
        conn.execute(stmt)
    conn.execute("RESET ROLE")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--data-dir", default="data/olist")
    ap.add_argument("--create-db", action="store_true", help="CREATE DATABASE if missing (local dev)")
    ap.add_argument("--upgrade", "--uploads-only", dest="upgrade", action="store_true",
                    help="upgrade an existing database (roles, uploads, standard tables) without reloading Olist")
    args = ap.parse_args()

    admin_dsn = os.environ.get("ADMIN_DSN")
    if not admin_dsn:
        sys.exit("Set ADMIN_DSN, e.g. postgresql://postgres:pw@localhost:5432/postgres")
    dbname = os.environ.get("DB_NAME", "askyourdata")
    owner_pw = os.environ.get("APP_OWNER_PASSWORD", "owner_dev_pw")
    ro_pw = os.environ.get("APP_READONLY_PASSWORD") or os.environ.get("DB_PASSWORD") or "readonly_dev_pw"
    up_pw = os.environ.get("APP_UPLOADER_PASSWORD") or os.environ.get("DB_UPLOAD_PASSWORD") or "uploader_dev_pw"

    t0 = time.time()
    with psycopg.connect(admin_dsn, autocommit=True) as admin:
        ensure_roles(admin, dbname, owner_pw, ro_pw, args.create_db, up_pw)

    if args.upgrade:
        with psycopg.connect(with_db(admin_dsn, dbname), autocommit=True) as conn:
            conn.execute("SET ROLE app_owner")
            for stmt in UPLOAD_GRANTS:
                conn.execute(stmt)
            conn.execute("RESET ROLE")
            setup_std(conn)
        log(f"uploads, standard tables (std) and loading records (ingest) ready in {dbname} ({time.time() - t0:.1f}s)")
        return

    with psycopg.connect(with_db(admin_dsn, dbname)) as conn:
        conn.execute("GRANT CREATE, USAGE ON SCHEMA public TO app_owner")
        load(conn, Path(args.data_dir))
        setup_std(conn)
        conn.commit()
    with psycopg.connect(with_db(admin_dsn, dbname), autocommit=True) as conn:
        conn.execute("ANALYZE")
        counts = {t: conn.execute(sql.SQL("SELECT count(*) FROM {}").format(sql.Identifier(t))).fetchone()[0]
                  for t in ("customers", "sellers", "products", "orders", "order_items",
                            "order_payments", "order_reviews", "product_categories")}
    for t, c in counts.items():
        log(f"{t:<20} {c:>8}")
    log(f"done in {time.time() - t0:.1f}s")


if __name__ == "__main__":
    main()
