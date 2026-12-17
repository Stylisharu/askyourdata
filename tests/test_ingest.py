import base64
import datetime as dt
import json
import os

import psycopg
import pytest

from conftest import UPLOAD_DSN, clear_own_data

BAKERY = b"""Order ID,Order Date,Customer Name,City,Product,Category,Quantity,Unit Price,Discount,Order Total,Payment Method,Sales Channel,Rating (1-5)
MSB-1,11/01/2026 09:15,Ava Patel,Newark,Sourdough Loaf,Bread,1,$8.50,$0.00,$8.50,Credit card,In-store,5
MSB-2,11/01/2026 10:40,Ben Ali,Hoboken,Latte,Drinks,2,$5.25,$0.00,$10.50,Cash,In-store,
MSB-3,11/02/2026 12:05,Ava Patel,Newark,Turkey Sandwich,Lunch,1,"$11.50",$1.15,$15.34,Apple Pay,Delivery,4
"""
SHOPIFY = b"""Name,Email,Financial Status,Created at,Subtotal,Total,Discount Amount,Lineitem quantity,Lineitem name,Lineitem price,Billing Name,Billing City
#1001,a@x.com,paid,2026-11-01 10:00:00,30.00,37.00,0,2,Candle,15.00,Ann Lee,Austin
#1001,,,,,,,1,Wick,0.00,,
#1002,b@x.com,paid,2026-11-02 11:00:00,15.00,16.00,0,1,Candle,15.00,Bo Ray,Dallas
"""


@pytest.fixture
def up_dsn(ro_dsn):
    try:
        with psycopg.connect(UPLOAD_DSN) as c:
            c.execute("SELECT 1 FROM ingest.connections LIMIT 1")
    except Exception as e:
        pytest.skip(f"standard tables not set up ({e}); run db/setup_db.py --upgrade")
    clear_own_data(UPLOAD_DSN)
    yield UPLOAD_DSN
    clear_own_data(UPLOAD_DSN)


def q(ro_dsn, sql, *args):
    with psycopg.connect(ro_dsn) as c:
        return c.execute(sql, args).fetchall()


def test_file_is_mapped_into_the_standard_tables_and_reloads_without_duplicates(up_dsn, ro_dsn):
    from askyourdata import standard as st
    pv = st.preview(up_dsn, "bakery_week1.csv", BAKERY)
    assert pv["kind"] == "sales" and not pv["remembered"]
    m = pv["mapping"]
    assert m["ordered_at"] == "order_date" and m["order_total"] == "order_total" and m["product"] == "product"
    assert m["channel"] == "sales_channel" and m["payment_method"] == "payment_method"
    r = st.confirm(up_dsn, pv["batch_id"], "sales", m, set())
    assert (r["inserted"], r["updated"], r["orders"], r["products"], r["customers"]) == (3, 0, 3, 3, 2)

    rows = q(ro_dsn, "SELECT order_number, total, discount, channel, extra->>'rating_1_5' FROM std.orders ORDER BY 1")
    assert [(a, float(b), float(c), d, e) for a, b, c, d, e in rows] == [
        ("MSB-1", 8.5, 0.0, "In-store", "5"), ("MSB-2", 10.5, 0.0, "In-store", None), ("MSB-3", 15.34, 1.15, "Delivery", "4")]
    assert q(ro_dsn, "SELECT count(DISTINCT customer_id) FROM std.orders WHERE customer_id IS NOT NULL")[0][0] == 2
    assert float(q(ro_dsn, "SELECT line_total FROM std.order_items i JOIN std.orders o USING (order_id) "
                           "WHERE o.order_number = 'MSB-2'")[0][0]) == 10.5

    week2 = BAKERY.replace(b"$10.50,Cash", b"$11.00,Cash") + b"MSB-4,11/03/2026 08:00,,,Baguette,Bread,1,$4.25,$0,$4.25,Cash,In-store,\n"
    pv2 = st.preview(up_dsn, "bakery_week2.csv", week2)
    assert pv2["remembered"] and pv2["kind"] == "sales" and pv2["source"] == pv["source"]
    r2 = st.confirm(up_dsn, pv2["batch_id"], pv2["kind"], pv2["mapping"], set())
    assert (r2["inserted"], r2["updated"], r2["skipped"]) == (1, 1, 2)
    assert q(ro_dsn, "SELECT count(*) FROM std.orders")[0][0] == 4

    runs = st.sources(up_dsn)
    assert len(runs) == 1 and runs[0]["orders"] == 4 and runs[0]["last_run"]["status"] == "ok"

    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        q(ro_dsn, "SELECT * FROM ingest.connections")
    with psycopg.connect(ro_dsn) as c, pytest.raises(psycopg.errors.ReadOnlySqlTransaction):
        c.execute("DELETE FROM std.orders")

    st.remove_source(up_dsn, pv["source"])
    assert q(ro_dsn, "SELECT count(*) FROM std.orders")[0][0] == 0


def test_shopify_export_groups_lines_into_orders(up_dsn, ro_dsn):
    from askyourdata import standard as st
    pv = st.preview(up_dsn, "orders_export.csv", SHOPIFY)
    assert pv["kind"] == "sales" and pv["mapping"]["order_id"] == "name" and "line_total" not in pv["mapping"]
    r = st.confirm(up_dsn, pv["batch_id"], "sales", pv["mapping"], set())
    assert r["orders"] == 2 and r["items"] == 3
    rows = q(ro_dsn, "SELECT o.order_number, o.total, count(i.*) FROM std.orders o JOIN std.order_items i USING (order_id) "
                     "GROUP BY 1, 2 ORDER BY 1")
    assert [(a, float(b), c) for a, b, c in rows] == [("#1001", 37.0, 2), ("#1002", 16.0, 1)]


def test_products_customers_and_other_files(up_dsn, ro_dsn):
    from askyourdata import standard as st
    prods = b"Product Name,Category,Price,SKU\nSourdough Loaf,Bread,8.50,BR-1\nLatte,Drinks,5.25,DR-4\n"
    pv = st.preview(up_dsn, "products.csv", prods)
    assert pv["kind"] == "products" and pv["mapping"] == {"name": "product_name", "category": "category",
                                                          "price": "price", "sku": "sku"}
    assert st.confirm(up_dsn, pv["batch_id"], "products", pv["mapping"], set())["inserted"] == 2

    cust = b"Customer Name,Email,Phone,City,Customer Since\nAva Patel,ava@example.com,555-0101,Newark,2025-03-14\n"
    pv = st.preview(up_dsn, "customers.csv", cust)
    assert pv["kind"] == "customers"
    assert st.confirm(up_dsn, pv["batch_id"], "customers", pv["mapping"], set())["inserted"] == 1
    assert q(ro_dsn, "SELECT name, first_seen FROM std.customers") == [("Ava Patel", dt.date(2025, 3, 14))]

    other = b"Month,Rent,Electricity\n2026-10,2400,310\n2026-11,2400,295\n"
    pv = st.preview(up_dsn, "expenses.csv", other)
    assert pv["kind"] == "other"
    r = st.confirm(up_dsn, pv["batch_id"], "other", {}, set())
    assert r["table"] == "expenses" and r["rows"] == 2

    with pytest.raises(st.LoadError, match="Date of the sale"):
        st.confirm(up_dsn, st.preview(up_dsn, "x.csv", BAKERY)["batch_id"], "sales", {"order_total": "order_total"}, set())


def _app(monkeypatch, ro_dsn, up_dsn, fake=None, reply=None):
    from askyourdata import app
    from askyourdata.config import Settings
    from askyourdata.executor import Executor
    from askyourdata.llm import MockLLM
    from askyourdata.pipeline import Pipeline
    from askyourdata.schema_context import load_app_schema, load_schema_context
    monkeypatch.setenv("UPLOAD_DATABASE_URL", up_dsn)
    if fake:
        monkeypatch.setenv("SQUARE_BASE_URL", fake.url)
        monkeypatch.setenv("SQUARE_APP_ID", "sandbox-app")
        monkeypatch.setenv("SQUARE_APP_SECRET", "sandbox-secret")
        monkeypatch.setenv("TOKEN_KEY", "test-key")
        monkeypatch.setenv("SQUARE_REDIRECT_URL", "http://localhost:8000/connect/square/callback")
    ex = Executor(ro_dsn)
    c = ex.connection()
    seen = {}

    def default_reply(system, msgs):
        if "PostgreSQL" in system:
            seen["system"] = system
        return "```sql\nSELECT COUNT(*) AS n FROM orders\n```"
    pipe = Pipeline(MockLLM(reply or default_reply), ex, {"public": load_app_schema(c), "raw": load_schema_context(c, "raw")})
    app._state.clear()
    app._state.update(pipeline=pipe, settings=Settings(), uploads_fp=None)
    return app, pipe, seen


def _call(method, path, body=None, query=""):
    from askyourdata.handler import lambda_handler
    r = lambda_handler({"rawPath": path, "rawQueryString": query, "body": None if body is None else json.dumps(body),
                        "requestContext": {"http": {"method": method}}}, None)
    if r["statusCode"] == 302:
        return 302, r["headers"]["location"]
    ctype = r["headers"].get("content-type", "")
    return r["statusCode"], json.loads(r["body"]) if ctype.startswith("application/json") else r["body"]


def test_square_connect_sync_refresh_and_disconnect(monkeypatch, up_dsn, ro_dsn):
    from fake_square import FakeSquare, line, order
    from askyourdata import square
    fake = FakeSquare()
    try:
        app, pipe, _ = _app(monkeypatch, ro_dsn, up_dsn, fake)
        code, ws = _call("GET", "/workspace")
        assert ws["square"] == {"available": True, "oauth": True, "env": "sandbox"}

        code, loc = _call("GET", "/connect/square")
        assert code == 302 and loc.startswith(fake.url + "/oauth2/authorize?")
        assert "ORDERS_READ" in loc and "WRITE" not in loc
        state = dict(p.split("=", 1) for p in loc.split("?", 1)[1].split("&"))["state"]

        code, loc = _call("GET", "/connect/square/callback", query="code=good-code&state=forged.1.x")
        assert code == 302 and "connect_error" in loc
        code, loc = _call("GET", "/connect/square/callback", query=f"code=good-code&state={state}")
        assert code == 302 and loc == "/?connected=square", loc

        with psycopg.connect(up_dsn) as c:
            raw = c.execute("SELECT access_token FROM ingest.connections WHERE source = 'square:M1'").fetchone()[0]
            assert b"tok-1" not in bytes(raw)
        rows = q(ro_dsn, "SELECT order_number, ordered_at, total, payment_method, channel, customer_id IS NOT NULL "
                         "FROM std.orders WHERE source = 'square:M1' ORDER BY ordered_at")
        assert [(a, b, float(c), d, e, f) for a, b, c, d, e, f in rows] == [
            ("O1", dt.datetime(2026, 11, 19, 9, 0), 17.0, "Visa", "In-store", True),
            ("O2", dt.datetime(2026, 11, 19, 10, 0), 7.5, "Cash", "Pickup", False),
            ("O3", dt.datetime(2026, 11, 19, 11, 0), 10.5, "Visa", "In-store", False)]
        assert [(n, c, float(p)) for n, c, p in q(ro_dsn, "SELECT name, category, price FROM std.products "
                                                         "WHERE product_id = 'square:M1:V1'")] == [("Sourdough Loaf", "Bread", 8.5)]
        names = {r[0] for r in q(ro_dsn, "SELECT name FROM std.products")}
        assert names == {"Sourdough Loaf", "Latte (Small)", "Latte (Large)"}
        assert q(ro_dsn, "SELECT count(*) FROM std.order_items WHERE order_id = 'square:M1:O2'")[0][0] == 2

        fake.orders.append(order("O4", "2026-11-20T13:00:05Z", "2026-11-20T13:00:00Z", [line("V1", "Sourdough Loaf", 1, 850)], 850))
        fake.orders[0] = order("O1", "2026-11-20T14:00:00Z", "2026-11-19T14:00:00Z", [line("V1", "Sourdough Loaf", 3, 850)], 2550,
                               customer="K1")
        code, r = _call("POST", "/sync", {"source": "square:M1"})
        assert code == 200 and (r["inserted"], r["updated"]) == (1, 1), r
        last_search = [b for m, p, b in fake.calls if p == "/v2/orders/search"][-1]
        assert last_search["query"]["filter"]["date_time_filter"]["updated_at"]["start_at"] == "2026-11-19T16:00:05Z"
        assert last_search["query"]["sort"]["sort_field"] == "UPDATED_AT"
        assert float(q(ro_dsn, "SELECT total FROM std.orders WHERE order_id = 'square:M1:O1'")[0][0]) == 25.5

        with psycopg.connect(up_dsn) as c:
            c.execute("UPDATE ingest.connections SET token_expires_at = now() + interval '2 days'")
        out = app.scheduled_sync()
        assert out[0]["source"] == "square:M1" and "error" not in out[0]
        assert any(b.get("grant_type") == "refresh_token" for m, p, b in fake.calls if p == "/oauth2/token")

        code, ws = _call("POST", "/workspace", {"source": "own"})
        assert code == 200 and ws["data_as_of"] and ws["sources"][0]["label"] == "Square: Maple Street Bakery"
        assert pipe.app_search == "std,uploads"
        assert pipe.schemas["public"].table_names == {"orders", "order_items", "products", "customers"}
        code, ans = _call("POST", "/sql", {"sql": "SELECT count(*) AS n FROM orders"})
        assert ans["status"] == "ok" and ans["rows"] == [[4]]

        code, ws = _call("POST", "/sources/remove", {"source": "square:M1"})
        assert code == 200 and ws["source"] == "none" and ws["sources"] == []
        assert any(p == "/oauth2/revoke" for m, p, b in fake.calls)
        assert q(ro_dsn, "SELECT count(*) FROM std.orders")[0][0] == 0
    finally:
        fake.close()
        from askyourdata import uploads
        uploads.set_setting(up_dsn, "source", "demo")
        from askyourdata import app as a
        a._state.clear()


def test_upload_flow_through_the_api_and_questions_on_standard_tables(monkeypatch, up_dsn, ro_dsn):
    app, pipe, seen = _app(monkeypatch, ro_dsn, up_dsn)
    try:
        code, csv_text = _call("GET", "/template/sales")
        assert code == 200 and csv_text.startswith("Order ID,Order Date")
        b64 = base64.b64encode(BAKERY).decode()
        code, pv = _call("POST", "/upload/preview", {"filename": "bakery.csv", "content_base64": b64})
        assert code == 200 and pv["kind"] == "sales" and pv["fields"]["sales"][0]["key"] == "ordered_at"
        code, r = _call("POST", "/upload/confirm", {"batch_id": pv["batch_id"], "kind": "sales", "mapping": pv["mapping"]})
        assert code == 200 and r["inserted"] == 3
        code, err = _call("POST", "/upload/confirm", {"batch_id": pv["batch_id"], "kind": "sales", "mapping": pv["mapping"]})
        assert code == 400 and "already" in err["error"]

        code, ws = _call("POST", "/workspace", {"source": "own"})
        assert code == 200 and ws["std"]["orders"] == 3
        code, ans = _call("POST", "/ask", {"question": "What were our total sales last month?"})
        assert ans["status"] == "ok" and ans["rows"] == [[3]]
        assert "Examples of good queries" in seen["system"] and "CREATE TABLE orders" in seen["system"]
        assert "rating_1_5" in seen["system"]
        meta = _call("GET", "/meta")[1]
        assert meta["suggested_questions"][0] == "What were our total sales last month?"
    finally:
        from askyourdata import uploads
        uploads.set_setting(up_dsn, "source", "demo")
        app._state.clear()
