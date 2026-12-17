import base64
import datetime as dt
import io
import os

import psycopg
import pytest

from askyourdata import uploads

UPLOAD_DSN = os.environ.get("TEST_UPLOAD_DSN", "host=localhost dbname=askyourdata user=app_uploader password=uploader_dev_pw")

MESSY = b"""Order #,Order Date,Customer Name,Zip Code,Product Category,Amount ($),Qty,Paid?,Created At
1001,01/15/2024,Ana Souza,07102,Coffee,"$1,250.50",3,yes,2024-01-15T10:22:00Z
1002,01/18/2024,Bruno Lima,10001,Tea,$89.99,1,no,2024-01-18T14:05:00Z
1003,02/02/2024,Carla Dias,07102,Coffee,$420.00,2,yes,2024-02-02T09:30:00Z
1004,02/20/2024,Diego Alves,94105,Pastries,$35.25,5,yes,2024-02-20T16:45:00Z
1005,03/03/2024,Eva Rocha,10001,Tea,$150.00,2,,2024-03-03T11:00:00Z
"""


def test_inference():
    assert uploads.infer(["1", "2", "-3"])[0] == "bigint"
    assert uploads.infer(["07102", "10001"])[0] == "text"
    assert uploads.infer(["$1,250.50", "$9", ""])[0] == "numeric"
    assert uploads.infer(["2024-01-15", "2024-02-01"])[0] == "date"
    assert uploads.infer(["01/15/2024", "12/31/2024"])[0] == "date"
    assert uploads.infer(["2024-01-15T10:22:00Z"])[0] == "timestamp"
    assert uploads.infer(["yes", "no", None])[0] == "boolean"
    assert uploads.infer(["Coffee", "12"])[0] == "text"
    assert uploads.infer([None, ""])[0] == "text"
    assert uploads.infer([1.5, 2])[0] == "numeric"
    assert uploads.infer([dt.datetime(2024, 1, 1), dt.datetime(2024, 2, 1)])[0] == "date"


def test_names():
    assert uploads.column_names(["Order #", "Amount ($)", "Paid?", "select", "", "2024 Sales", "Amount ($)"]) == \
        ["order_number", "amount", "paid", "select_col", "column_5", "c_2024_sales", "amount_2"]
    assert uploads.table_name("Q1 Sales Report.CSV", set()) == "q1_sales_report"
    assert uploads.table_name("orders.csv", {"orders"}) == "orders_upload"


def test_read_errors():
    with pytest.raises(uploads.UploadError):
        uploads.read_rows("x.csv", b"")
    with pytest.raises(uploads.UploadError):
        uploads.read_rows("x.csv", b"only,a,header\n")
    with pytest.raises(uploads.UploadError):
        uploads.read_rows("x.xls", b"abc")
    with pytest.raises(uploads.UploadError):
        uploads.read_rows("x.csv", b"a\n" + b"1\n" * (uploads.MAX_BYTES // 2 + 1))


def test_semicolon_csv_and_excel():
    h, rows = uploads.read_rows("eu.csv", "name;price\nCafé;1,5\nChá;2\n".encode("utf-8"))
    assert h == ["name", "price"] and rows[0][0] == "Café"
    from openpyxl import Workbook
    wb = Workbook()
    ws = wb.active
    ws.append(["Day", "Revenue", "Store"])
    ws.append([dt.datetime(2024, 1, 1), 120.5, "North"])
    ws.append([dt.datetime(2024, 1, 2), 99, "South"])
    buf = io.BytesIO()
    wb.save(buf)
    h, rows = uploads.read_rows("sheet.xlsx", buf.getvalue())
    assert h == ["Day", "Revenue", "Store"] and len(rows) == 2
    assert uploads.infer([r[0] for r in rows])[0] == "date"


@pytest.fixture()
def up_dsn(ro_dsn):
    try:
        psycopg.connect(UPLOAD_DSN, connect_timeout=2).close()
    except Exception as e:
        pytest.skip(f"app_uploader not available ({e}); rerun db/setup_db.py")
    return UPLOAD_DSN


def test_upload_query_and_delete(ro_dsn, up_dsn):
    r = uploads.create_table(up_dsn, "Test Sales.csv", MESSY, {"orders"})
    assert r.table == "test_sales" and r.rows == 5
    types = {c["name"]: c["type"] for c in r.columns}
    assert types["order_date"] == "date" and types["amount"] == "numeric" and types["zip_code"] == "text"
    assert "What is the total amount by product category?" in r.suggestions
    with psycopg.connect(ro_dsn) as c:
        total = c.execute("SELECT SUM(amount) FROM uploads.test_sales WHERE product_category = 'Coffee'").fetchone()[0]
        assert float(total) == 1670.5
    uploads.delete_table(up_dsn, "test_sales")
    with pytest.raises(uploads.UploadError):
        uploads.delete_table(up_dsn, "test_sales")


def test_uploader_cannot_touch_store_or_secrets(up_dsn):
    with psycopg.connect(up_dsn) as c:
        for q in ("SELECT COUNT(*) FROM public.orders", "DELETE FROM public.order_reviews",
                  "SELECT * FROM internal.api_keys", "CREATE TABLE public.evil (x int)"):
            with pytest.raises(psycopg.errors.InsufficientPrivilege):
                c.execute(q)
            c.rollback()


def test_readonly_cannot_change_uploaded_tables(ro_dsn, up_dsn):
    uploads.create_table(up_dsn, "ro_check.csv", MESSY, set())
    try:
        with psycopg.connect(ro_dsn) as c:
            for q in ("DELETE FROM uploads.ro_check", "CREATE TABLE uploads.evil (x int)"):
                c.execute("SET TRANSACTION READ WRITE")
                with pytest.raises(psycopg.errors.InsufficientPrivilege):
                    c.execute(q)
                c.rollback()
    finally:
        uploads.delete_table(up_dsn, "ro_check")


def test_upload_route_feeds_the_question_path(ro_dsn, up_dsn):
    import json
    import askyourdata.app as app
    from askyourdata.config import Settings
    from askyourdata.executor import Executor
    from askyourdata.llm import MockLLM
    from askyourdata.pipeline import Pipeline
    from askyourdata.schema_context import load_app_schema, load_schema_context
    from askyourdata.handler import lambda_handler

    ex = Executor(ro_dsn)
    c = ex.connection()
    reply = "```sql\nSELECT product_category, SUM(amount) AS total FROM route_sales GROUP BY 1 ORDER BY 2 DESC\n```"
    pipe = Pipeline(MockLLM(lambda s, m: reply), ex, {"public": load_app_schema(c), "raw": load_schema_context(c, "raw")})
    os.environ["UPLOAD_DATABASE_URL"] = up_dsn
    app._state.update(pipeline=pipe, settings=Settings(), uploads_fp="")
    ev = lambda m, path, body=None: {"rawPath": path, "body": body, "requestContext": {"http": {"method": m}}}
    try:
        r = lambda_handler(ev("POST", "/upload", json.dumps({"filename": "route_sales.csv",
                                                              "content_base64": base64.b64encode(MESSY).decode()})), None)
        assert r["statusCode"] == 200, r["body"]
        schema = json.loads(lambda_handler(ev("GET", "/schema"), None)["body"])
        assert any(t["name"] == "route_sales" and t["uploaded"] for t in schema["tables"])
        a = pipe.answer("Which category earned the most?", "self_correct", explain=False)
        assert a.status == "ok" and a.rows[0][0] == "Coffee"
        bad = lambda_handler(ev("POST", "/upload", json.dumps({"filename": "a.csv", "content_base64": "%%%"})), None)
        assert bad["statusCode"] == 400
        d = lambda_handler(ev("POST", "/upload/delete", json.dumps({"table": "route_sales"})), None)
        assert d["statusCode"] == 200
        assert "route_sales" not in pipe.schemas["public"].table_names
    finally:
        os.environ.pop("UPLOAD_DATABASE_URL", None)
        app._state.clear()


def test_data_source_is_mandatory_and_own_mode_hides_the_demo(ro_dsn, up_dsn):
    import json
    import askyourdata.app as app
    from askyourdata.config import Settings
    from askyourdata.executor import Executor
    from askyourdata.handler import lambda_handler
    from askyourdata.llm import MockLLM
    from askyourdata.pipeline import Pipeline
    from askyourdata.schema_context import load_app_schema, load_schema_context

    from askyourdata import uploads
    from conftest import clear_own_data
    clear_own_data(up_dsn)

    ex = Executor(ro_dsn)
    c = ex.connection()
    seen = {}

    def reply(system, msgs):
        seen["system"] = system
        return "```sql\nSELECT COUNT(*) AS n FROM shop_sales\n```"
    pipe = Pipeline(MockLLM(reply), ex, {"public": load_app_schema(c), "raw": load_schema_context(c, "raw")})
    os.environ["UPLOAD_DATABASE_URL"] = up_dsn
    app._state.clear()
    app._state.update(pipeline=pipe, settings=Settings(), uploads_fp=None)
    ev = lambda m, path, body=None: {"rawPath": path, "body": None if body is None else json.dumps(body),
                                     "requestContext": {"http": {"method": m}}}
    call = lambda *a: (lambda r: (r["statusCode"], json.loads(r["body"])))(lambda_handler(ev(*a), None))
    try:
        uploads.set_setting(up_dsn, "source", "none")
        code, ws = call("GET", "/workspace")
        assert code == 200 and ws["source"] == "none" and ws["demo_available"]
        code, body = call("POST", "/ask", {"question": "How many orders?"})
        assert code == 409 and body["setup_required"]
        assert call("POST", "/sql", {"sql": "SELECT 1"})[0] == 409
        assert call("POST", "/workspace", {"source": "own"})[0] == 400

        code, up = call("POST", "/upload", {"filename": "shop_sales.csv", "content_base64": base64.b64encode(MESSY).decode()})
        assert code == 200
        code, ws = call("POST", "/workspace", {"source": "own"})
        assert code == 200 and ws["source"] == "own" and ws["uploads"][0]["table"] == "shop_sales"
        names = pipe.schemas["public"].table_names
        assert names == {"shop_sales"}
        assert pipe.today == dt.date.today().isoformat()
        code, ans = call("POST", "/ask", {"question": "How many sales?"})
        assert code == 200 and ans["status"] == "ok" and ans["rows"] == [[5]]
        assert "orders" not in seen["system"] and "Examples of good queries" not in seen["system"]
        assert call("POST", "/sql", {"sql": "SELECT COUNT(*) FROM orders"})[1]["status"] == "blocked"
        meta = call("GET", "/meta")[1]
        assert meta["source"] == "own" and any("product category" in q for q in meta["suggested_questions"])

        code, d = call("POST", "/upload/delete", {"table": "shop_sales"})
        assert code == 200 and d["source"] == "none"
        code, ws = call("POST", "/workspace", {"source": "demo"})
        assert ws["source"] == "demo" and "orders" in pipe.schemas["public"].table_names
        assert pipe.today == "2018-09-01"
    finally:
        os.environ.pop("UPLOAD_DATABASE_URL", None)
        uploads.set_setting(up_dsn, "source", "demo")
        try:
            uploads.delete_table(up_dsn, "shop_sales")
        except uploads.UploadError:
            pass
        app._state.clear()
