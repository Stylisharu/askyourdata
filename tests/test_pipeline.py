import json

from askyourdata.executor import Executor
from askyourdata.llm import MockLLM
from askyourdata.pipeline import Pipeline
from askyourdata.schema_context import load_schema_context


def make_pipeline(dsn, replies):
    it = iter(replies)
    calls = []

    def respond(system, messages):
        calls.append((system, messages))
        return next(it)
    ex = Executor(dsn, timeout_ms=2000)
    conn = ex.connection()
    schemas = {n: load_schema_context(conn, n) for n in ("public", "raw")}
    return Pipeline(MockLLM(respond), ex, schemas), calls


def test_happy_path_with_explanation_and_chart(ro_dsn):
    p, calls = make_pipeline(ro_dsn, [
        "```sql\nSELECT state, COUNT(*) AS sellers FROM sellers GROUP BY state ORDER BY 2 DESC\n```",
        "Most sellers are in SP.",
    ])
    a = p.answer("How many sellers per state?", "self_correct")
    assert a.status == "ok" and a.rows and a.columns == ["state", "sellers"]
    assert a.explanation == "Most sellers are in SP."
    assert a.chart["type"] == "bar"
    assert "Examples of good queries" in calls[0][0]
    assert "example rows from orders" in calls[0][0]


def test_schema_only_prompt_has_no_comments_or_samples(ro_dsn):
    p, calls = make_pipeline(ro_dsn, ["```sql\nSELECT COUNT(*) AS n FROM orders\n```"])
    a = p.answer("How many orders?", "schema_only", explain=False)
    assert a.status == "ok" and a.chart["type"] == "kpi"
    assert "--" not in calls[0][0].split("### Database schema")[1]
    assert "example rows" not in calls[0][0]


def test_self_correction_after_db_error(ro_dsn):
    p, calls = make_pipeline(ro_dsn, [
        "```sql\nSELECT COUNT(*) FROM orders WHERE status = 'delivered'\n```",
        "```sql\nSELECT COUNT(*) FROM orders WHERE order_status = 'delivered'\n```",
    ])
    a = p.answer("How many delivered orders?", "self_correct", explain=False)
    assert a.status == "ok" and len(a.attempts) == 2
    assert a.attempts[0].db_error and "status" in a.attempts[0].db_error
    assert "failed" in calls[1][1][-1]["content"]


def test_self_correction_after_guard_block(ro_dsn):
    p, _ = make_pipeline(ro_dsn, [
        "```sql\nSELECT * FROM pg_roles\n```",
        "```sql\nSELECT COUNT(*) FROM sellers\n```",
    ])
    a = p.answer("count sellers", "self_correct", explain=False)
    assert a.status == "ok" and not a.attempts[0].guard_ok


def test_no_retry_without_self_correction(ro_dsn):
    p, _ = make_pipeline(ro_dsn, ["```sql\nSELECT nope FROM orders\n```"])
    a = p.answer("x", "few_shot", explain=False)
    assert a.status == "db_error" and len(a.attempts) == 1


def test_destructive_sql_blocked(ro_dsn):
    p, _ = make_pipeline(ro_dsn, ["```sql\nDELETE FROM order_reviews\n```"])
    a = p.answer("delete reviews", "schema_only", explain=False)
    assert a.status == "blocked"


def test_cannot_answer(ro_dsn):
    p, _ = make_pipeline(ro_dsn, ["```sql\nSELECT 'CANNOT_ANSWER: no employee data' AS message\n```"])
    a = p.answer("What are my employees' salaries?", "self_correct")
    assert a.status == "cannot_answer" and a.message == "no employee data"


def test_raw_schema_config(ro_dsn):
    p, calls = make_pipeline(ro_dsn, ["```sql\nSELECT COUNT(*) FROM olist_orders_dataset\n```"])
    a = p.answer("How many orders?", "raw_schema", explain=False)
    assert a.status == "ok" and "olist_orders_dataset" in calls[0][0]


def test_lambda_handler(ro_dsn, monkeypatch):
    import askyourdata.app as app
    from askyourdata.handler import lambda_handler
    p, _ = make_pipeline(ro_dsn, ["```sql\nSELECT COUNT(*) AS n FROM orders\n```", "You have orders."])
    from askyourdata.config import Settings
    app._state.update(pipeline=p, settings=Settings())
    ev = lambda m, path, body=None: {"rawPath": path, "body": body, "requestContext": {"http": {"method": m}}}
    assert lambda_handler(ev("GET", "/health"), None)["statusCode"] == 200
    assert "self_correct" in json.loads(lambda_handler(ev("GET", "/meta"), None)["body"])["configs"]
    r = lambda_handler(ev("POST", "/ask", json.dumps({"question": "How many orders?"})), None)
    body = json.loads(r["body"])
    assert r["statusCode"] == 200 and body["status"] == "ok" and body["explanation"] == "You have orders."
    assert lambda_handler(ev("POST", "/ask", "{}"), None)["statusCode"] == 400
    assert lambda_handler(ev("POST", "/ask", json.dumps({"question": "x" * 600})), None)["statusCode"] == 400
    assert lambda_handler(ev("POST", "/ask", "not json"), None)["statusCode"] == 400
    app._state.clear()


def test_manual_sql_uses_same_safety_layers(ro_dsn):
    p, _ = make_pipeline(ro_dsn, [])
    ok = p.run_sql("SELECT state, COUNT(*) AS n FROM sellers GROUP BY state")
    assert ok.status == "ok" and ok.rows and ok.chart["type"] in ("bar", "none")
    assert p.run_sql("DELETE FROM order_reviews").status == "blocked"
    assert p.run_sql("SELECT * FROM internal.api_keys").status == "blocked"
    bad = p.run_sql("SELECT nope FROM orders")
    assert bad.status == "db_error" and "nope" in bad.message


def test_sql_and_schema_routes(ro_dsn):
    import askyourdata.app as app
    from askyourdata.config import Settings
    from askyourdata.handler import lambda_handler
    p, _ = make_pipeline(ro_dsn, [])
    app._state.update(pipeline=p, settings=Settings())
    ev = lambda m, path, body=None: {"rawPath": path, "body": body, "requestContext": {"http": {"method": m}}}
    r = json.loads(lambda_handler(ev("POST", "/sql", json.dumps({"sql": "SELECT COUNT(*) AS n FROM orders"})), None)["body"])
    assert r["status"] == "ok" and r["config"] == "manual_sql"
    s = json.loads(lambda_handler(ev("GET", "/schema"), None)["body"])
    assert any(t["name"] == "orders" for t in s["tables"])
    assert lambda_handler(ev("POST", "/sql", "{}"), None)["statusCode"] == 400
    app._state.clear()


def test_executor_layers(ro_dsn):
    ex = Executor(ro_dsn, timeout_ms=500, max_rows=5)
    r = ex.run("SELECT * FROM orders")
    assert r.ok and len(r.rows) == 5 and r.truncated
    assert ex.run("SELECT pg_sleep(2)").error_code == "57014"
    assert ex.run("SELECT * FROM internal.api_keys").error_code == "42501"
    assert ex.run("DELETE FROM order_reviews").error_code == "25006"
    assert ex.run("SELECT 1 AS ok").rows == [[1]]
