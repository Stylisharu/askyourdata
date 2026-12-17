from __future__ import annotations

import base64
import datetime as dt
import json
import time

from .config import CONFIGS, Settings, get_settings
from .executor import Executor
from .llm import make_llm
from . import square, standard, uploads
from .pipeline import Pipeline
from .prompts import load_std_examples
from .schema_context import UPLOADS_FINGERPRINT_SQL, load_app_schema, load_schema_context

_state: dict = {}

OWN_SUGGESTED = [
    "What were our total sales last month?",
    "Which 5 products sold the most this month?",
    "How did sales change by month this year?",
    "Who are our top 10 customers by total spend?",
    "Which day of the week is the busiest?",
    "What share of sales comes from each payment method?",
]

SUGGESTED = [
    "Which 5 product categories brought in the most revenue last quarter?",
    "How many orders did we get each month in 2018?",
    "What is our average review score by customer state?",
    "Which sellers have the most late deliveries?",
    "What share of payments are made by credit card?",
    "How many customers bought from us more than once?",
]


def get_pipeline(settings: Settings | None = None) -> tuple[Pipeline, Settings]:
    if "pipeline" not in _state:
        s = settings or get_settings()
        ex = Executor(s.dsn(), timeout_ms=s.statement_timeout_ms, max_rows=s.max_rows)
        conn = ex.connection()
        schemas = {"public": load_app_schema(conn), "raw": load_schema_context(conn, "raw")}
        _state["pipeline"] = Pipeline(make_llm(s), ex, schemas, today=s.reference_date)
        _state["settings"] = s
        _state["uploads_fp"] = None
        refresh_schema()
    return _state["pipeline"], _state["settings"]


def _uploads_fingerprint(ex: Executor) -> str:
    r = ex.run(UPLOADS_FINGERPRINT_SQL)
    return r.rows[0][0] if r.ok and r.rows else ""


def read_workspace(ex: Executor) -> dict:
    counts = standard.std_counts(ex.connection())
    r = ex.run("SELECT key, value FROM uploads._workspace")
    settings = dict(r.rows) if r.ok else {}
    files = {}
    for k, v in settings.items():
        if k.startswith("table:"):
            try:
                files[k[6:]] = json.loads(v)
            except ValueError:
                files[k[6:]] = {}
    source = settings.get("source", "none")
    return {"source": source if source in ("demo", "own") else "none", "files": files, "std": counts,
            "has_own_data": bool(files) or any(counts.values())}


def refresh_schema(force: bool = False) -> None:
    pipe = _state.get("pipeline")
    if pipe is None:
        return
    ws = read_workspace(pipe.executor)
    _state["workspace"] = ws
    fp = _uploads_fingerprint(pipe.executor) + "|" + ws["source"] + "|" + json.dumps(ws["std"], sort_keys=True)
    if force or fp != _state.get("uploads_fp"):
        own = ws["source"] == "own"
        std_tables = [t for t, n in ws["std"].items() if n] if own else None
        pipe.schemas["public"] = load_app_schema(pipe.executor.connection(), include_store=not own,
                                                 std_tables=std_tables)
        pipe.today = dt.date.today().isoformat() if own else _state["settings"].reference_date
        pipe.example_pool = (load_std_examples() if ws["std"]["orders"] else []) if own else None
        pipe.app_search = "std,uploads" if own else "public,uploads"
        _state["uploads_fp"] = fp


def setup_required() -> tuple[int, dict] | None:
    if _state.get("workspace", {}).get("source", "none") == "none":
        return 409, {"error": "Add your business data (or choose the demo store) before asking questions.",
                     "setup_required": True}
    return None


def handle_ask(body: dict) -> tuple[int, dict]:
    pipe, s = get_pipeline()
    refresh_schema()
    if blocked := setup_required():
        return blocked
    q = str(body.get("question", "")).strip()
    if not q:
        return 400, {"error": "question is required"}
    if len(q) > s.max_question_chars:
        return 400, {"error": f"question is longer than {s.max_question_chars} characters"}
    config = body.get("config") or s.default_config
    if config not in CONFIGS:
        return 400, {"error": f"unknown config {config!r}", "configs": list(CONFIGS)}
    ans = pipe.answer(q, config, explain=s.explain)
    out = ans.to_dict()
    print(json.dumps({"event": "ask", "ts": time.time(), "question": q, "config": config,
                      "status": ans.status, "sql": ans.sql, "rows": len(ans.rows),
                      "attempts": len(ans.attempts), "llm_ms": round(ans.llm_ms), "db_ms": round(ans.db_ms),
                      "total_ms": round(ans.total_ms), "in_tok": ans.input_tokens, "out_tok": ans.output_tokens}))
    return 200, out


def handle_meta() -> tuple[int, dict]:
    get_pipeline()
    refresh_schema()
    ws = _state["workspace"]
    if ws["source"] == "own":
        tips = OWN_SUGGESTED[:] if ws["std"]["orders"] else []
        if ws["std"]["products"] and not ws["std"]["orders"]:
            tips.append("Which product categories have the most products?")
        if ws["std"]["customers"] and not ws["std"]["orders"]:
            tips.append("How many customers do we have in each city?")
        tips += [q for f in ws["files"].values() for q in f.get("suggestions", [])[1:]]
        tips = list(dict.fromkeys(t for t in tips if t))[:6]
    else:
        tips = SUGGESTED
    return 200, {"configs": list(CONFIGS), "suggested_questions": tips, "source": ws["source"]}


def handle_workspace_get() -> tuple[int, dict]:
    pipe, _ = get_pipeline()
    refresh_schema()
    ws = _state["workspace"]
    demo = pipe.executor.run("SELECT count(*) FROM information_schema.tables WHERE table_schema = 'public'")
    files = [{"table": t, **info} for t, info in sorted(ws["files"].items(), key=lambda kv: kv[1].get("uploaded_at", ""))]
    srcs = standard.sources(_state["settings"].upload_dsn())
    synced = [x["last_synced_at"] for x in srcs if x["last_synced_at"]]
    sq = square.SquareConfig(_state["settings"])
    return 200, {"source": ws["source"], "uploads": files, "sources": srcs, "std": ws["std"],
                 "has_own_data": ws["has_own_data"], "data_as_of": max(synced) if synced else None,
                 "square": {"available": sq.available, "oauth": sq.oauth_ready, "env": sq.env},
                 "demo_available": bool(demo.ok and demo.rows and demo.rows[0][0] > 0)}


def handle_workspace_set(body: dict) -> tuple[int, dict]:
    _, s = get_pipeline()
    refresh_schema()
    source = str(body.get("source", ""))
    if source not in ("demo", "own", "none"):
        return 400, {"error": "source must be demo, own or none"}
    if source == "own" and not _state["workspace"]["has_own_data"]:
        return 400, {"error": "Add your data first: connect a tool or upload at least one file."}
    try:
        uploads.set_setting(s.upload_dsn(), "source", source)
    except uploads.UploadError as e:
        return 400, {"error": str(e)}
    refresh_schema(force=True)
    return handle_workspace_get()


def handle_sql(body: dict) -> tuple[int, dict]:
    pipe, _ = get_pipeline()
    refresh_schema()
    if blocked := setup_required():
        return blocked
    sql = str(body.get("sql", "")).strip()
    if not sql:
        return 400, {"error": "sql is required"}
    if len(sql) > 5000:
        return 400, {"error": "query is longer than 5000 characters"}
    ans = pipe.run_sql(sql)
    print(json.dumps({"event": "sql", "ts": time.time(), "sql": sql, "status": ans.status,
                      "rows": len(ans.rows), "db_ms": round(ans.db_ms, 1)}))
    return 200, ans.to_dict()


def handle_schema() -> tuple[int, dict]:
    pipe, _ = get_pipeline()
    refresh_schema()
    tables = [{"name": t.name, "comment": t.comment, "uploaded": t.uploaded,
               "columns": [{"name": c.name, "type": c.type, "comment": c.comment} for c in t.columns]}
              for t in pipe.schemas["public"].tables.values()]
    return 200, {"tables": tables}


def handle_upload(body: dict) -> tuple[int, dict]:
    pipe, s = get_pipeline()
    filename = str(body.get("filename", "")).strip()[:200]
    try:
        data = base64.b64decode(body.get("content_base64") or "", validate=True)
    except (ValueError, TypeError):
        return 400, {"error": "content_base64 must be base64-encoded file bytes"}
    store_tables = {t.name for t in pipe.schemas["public"].tables.values() if not t.uploaded}
    try:
        result = uploads.create_table(s.upload_dsn(), filename, data, store_tables | uploads.RESERVED)
    except uploads.UploadError as e:
        return 400, {"error": str(e)}
    except Exception as e:
        print(json.dumps({"event": "upload_failed", "error": str(e)[:300]}))
        return 500, {"error": "The server couldn't save the file. Check that db/setup_db.py has been run "
                              "and DB_UPLOAD_PASSWORD is set, then try again."}
    refresh_schema(force=True)
    print(json.dumps({"event": "upload", "ts": time.time(), "table": result.table, "rows": result.rows,
                      "columns": len(result.columns), "replaced": result.replaced}))
    return 200, result.to_dict()


def handle_upload_delete(body: dict) -> tuple[int, dict]:
    _, s = get_pipeline()
    name = str(body.get("table", "")).strip()
    try:
        uploads.delete_table(s.upload_dsn(), name)
    except uploads.UploadError as e:
        return 400, {"error": str(e)}
    _back_to_setup_if_empty(s)
    return 200, {"deleted": name, "source": _state["workspace"]["source"]}


def _back_to_setup_if_empty(s: Settings) -> None:
    refresh_schema(force=True)
    ws = _state["workspace"]
    if ws["source"] == "own" and not ws["has_own_data"]:
        uploads.set_setting(s.upload_dsn(), "source", "none")
        refresh_schema(force=True)


def _reserved_names() -> set[str]:
    pipe = _state["pipeline"]
    store = {t.name for t in pipe.schemas["public"].tables.values() if not t.uploaded}
    return store | set(standard.STD_TABLES) | uploads.RESERVED | {"orders", "order_items", "customers", "products"}


def handle_upload_preview(body: dict) -> tuple[int, dict]:
    _, s = get_pipeline()
    filename = str(body.get("filename", "")).strip()[:200]
    try:
        data = base64.b64decode(body.get("content_base64") or "", validate=True)
    except (ValueError, TypeError):
        return 400, {"error": "content_base64 must be base64-encoded file bytes"}
    try:
        return 200, standard.preview(s.upload_dsn(), filename, data)
    except standard.LoadError as e:
        return 400, {"error": str(e)}


def handle_upload_confirm(body: dict) -> tuple[int, dict]:
    _, s = get_pipeline()
    try:
        batch = int(body.get("batch_id"))
    except (TypeError, ValueError):
        return 400, {"error": "batch_id is required"}
    t0 = time.perf_counter()
    try:
        result = standard.confirm(s.upload_dsn(), batch, str(body.get("kind", "")), body.get("mapping") or {},
                                  _reserved_names())
    except standard.LoadError as e:
        return 400, {"error": str(e)}
    refresh_schema(force=True)
    print(json.dumps({"event": "load", "ts": time.time(), "kind": result.get("kind"), "source": result.get("source"),
                      "inserted": result.get("inserted"), "updated": result.get("updated"),
                      "ms": round((time.perf_counter() - t0) * 1000)}))
    return 200, result


def handle_sources() -> tuple[int, dict]:
    return handle_workspace_get()


def handle_source_remove(body: dict) -> tuple[int, dict]:
    _, s = get_pipeline()
    source = str(body.get("source", ""))
    try:
        if source.startswith("square:"):
            square.disconnect(s.upload_dsn(), square.SquareConfig(s), source)
        else:
            standard.remove_source(s.upload_dsn(), source)
    except standard.LoadError as e:
        return 400, {"error": str(e)}
    _back_to_setup_if_empty(s)
    return handle_workspace_get()


def handle_sync(body: dict) -> tuple[int, dict]:
    _, s = get_pipeline()
    source = str(body.get("source", ""))
    if not source.startswith("square:"):
        return 400, {"error": "Only connected tools can be synced. Upload a new export to update a file."}
    try:
        result = square.sync(s.upload_dsn(), square.SquareConfig(s), source, trigger="manual")
    except square.SquareError as e:
        return 502, {"error": str(e)}
    refresh_schema(force=True)
    return 200, result


def handle_template(kind: str) -> tuple[int, dict]:
    try:
        text = standard.template_csv(kind)
    except standard.LoadError as e:
        return 404, {"error": str(e)}
    return 200, {"__raw__": text, "content_type": "text/csv; charset=utf-8",
                 "filename": f"askyourdata_{kind}_template.csv"}


def handle_square_start() -> tuple[int, dict]:
    _, s = get_pipeline()
    cfg = square.SquareConfig(s)
    if cfg.oauth_ready:
        return 302, {"__redirect__": square.authorize_url(cfg)}
    if cfg.personal_token:
        try:
            src = square.connect_personal_token(s.upload_dsn(), cfg)
            square.sync(s.upload_dsn(), cfg, src, trigger="connect")
        except square.SquareError as e:
            return 302, {"__redirect__": _app_url(s, connect_error=str(e))}
        refresh_schema(force=True)
        return 302, {"__redirect__": _app_url(s, connected="square")}
    return 400, {"error": "Square isn't set up on this server. Add SQUARE_APP_ID and SQUARE_APP_SECRET "
                          "(or a Sandbox SQUARE_ACCESS_TOKEN) to .env and restart."}


def handle_square_callback(query: dict) -> tuple[int, dict]:
    _, s = get_pipeline()
    cfg = square.SquareConfig(s)
    if query.get("error"):
        return 302, {"__redirect__": _app_url(s, connect_error=query.get("error_description") or "Square access was not granted.")}
    if not square.check_state(cfg, query.get("state", "")):
        return 302, {"__redirect__": _app_url(s, connect_error="The Square sign-in expired. Try Connect again.")}
    try:
        token = square.exchange_code(cfg, query.get("code", ""))
        src = square.save_connection(s.upload_dsn(), cfg, token)
        square.sync(s.upload_dsn(), cfg, src, trigger="connect")
    except square.SquareError as e:
        return 302, {"__redirect__": _app_url(s, connect_error=str(e))}
    refresh_schema(force=True)
    return 302, {"__redirect__": _app_url(s, connected="square")}


def _app_url(s: Settings, **params) -> str:
    import urllib.parse
    return s.app_url + ("?" + urllib.parse.urlencode(params) if params else "")


def scheduled_sync(trigger: str = "schedule", budget_s: float = 600) -> list[dict]:
    s = get_settings()
    cfg = square.SquareConfig(s)
    out = []
    for src in square.active_sources(s.upload_dsn()):
        try:
            out.append(square.sync(s.upload_dsn(), cfg, src, trigger=trigger, budget_s=budget_s))
        except square.SquareError as e:
            out.append({"source": src, "error": str(e)})
    print(json.dumps({"event": "scheduled_sync", "ts": time.time(), "results": out}, default=str))
    return out
