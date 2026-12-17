import json

import pytest

from askyourdata.guard import check_sql, extract_sql
from conftest import ROOT

TABLES = {"orders", "order_items", "order_payments", "order_reviews", "customers", "sellers",
          "products", "product_categories"}

BLOCKED = [
    "DELETE FROM orders",
    "UPDATE orders SET order_status = 'x'",
    "INSERT INTO sellers VALUES ('a','b','c','SP')",
    "DROP TABLE orders",
    "TRUNCATE order_payments",
    "ALTER TABLE orders RENAME TO x",
    "CREATE INDEX i ON orders (order_id)",
    "GRANT UPDATE ON orders TO app_readonly",
    "COPY orders TO STDOUT",
    "SELECT 1; DELETE FROM orders",
    "SELECT 1 /* ok */; /**/DeLeTe/**/FROM order_reviews",
    "WITH d AS (DELETE FROM order_reviews RETURNING *) SELECT COUNT(*) FROM d",
    "SELECT * INTO backup FROM orders",
    "SELECT * FROM orders FOR UPDATE",
    "SELECT pg_sleep(10)",
    "SELECT set_config('default_transaction_read_only', 'off', true)",
    "SELECT query_to_xml('select 1', true, true, '')",
    "SELECT pg_read_file('postgresql.conf')",
    "SELECT * FROM internal.api_keys",
    "SELECT * FROM pg_catalog.pg_roles",
    "SELECT * FROM pg_roles",
    "SELECT * FROM information_schema.tables",
    "SELECT current_user",
    "SELECT version()",
    "SELECT * FROM dblink('x', 'select 1') AS t(a int)",
    "SET ROLE app_owner",
    "",
    "this is not sql",
]

ALLOWED = [
    "SELECT COUNT(*) FROM orders",
    "select * from generate_series(1, 3) g",
    "WITH RECURSIVE r(n) AS (SELECT 1 UNION ALL SELECT n + 1 FROM r WHERE n < 5) SELECT * FROM r",
    "SELECT o.order_id FROM orders o JOIN LATERAL (SELECT 1) z ON true",
    "SELECT state FROM customers UNION SELECT state FROM sellers",
    "SELECT date_trunc('month', purchased_at), now() FROM orders",
]


@pytest.mark.parametrize("sql", BLOCKED)
def test_blocked(sql):
    assert not check_sql(sql, TABLES).ok


@pytest.mark.parametrize("sql", ALLOWED)
def test_allowed(sql):
    r = check_sql(sql, TABLES)
    assert r.ok, r.reason


def test_no_false_positives_on_reference_queries():
    for line in (ROOT / "eval" / "questions.jsonl").read_text().splitlines():
        q = json.loads(line)
        r = check_sql(q["sql"], TABLES)
        assert r.ok, (q["id"], r.reason)


def test_raw_schema_scoping():
    assert check_sql("SELECT * FROM olist_orders_dataset", {"olist_orders_dataset"}, {"raw"}).ok
    assert check_sql("SELECT * FROM raw.olist_orders_dataset", {"olist_orders_dataset"}, {"raw"}).ok
    assert not check_sql("SELECT * FROM public.orders", {"olist_orders_dataset"}, {"raw"}).ok


def test_extract_sql():
    assert extract_sql("Here you go:\n```sql\nSELECT 1;\n```\nthanks") == "SELECT 1"
    assert extract_sql("SELECT 2;") == "SELECT 2"
    assert extract_sql("```\nSELECT 3\n```") == "SELECT 3"
