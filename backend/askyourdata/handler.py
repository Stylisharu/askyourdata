from __future__ import annotations

import base64
import json
import traceback
import urllib.parse

import psycopg

from .app import (handle_ask, handle_meta, handle_schema, handle_source_remove, handle_sources, handle_sql,
                  handle_square_callback, handle_square_start, handle_sync, handle_template, handle_upload,
                  handle_upload_confirm, handle_upload_delete, handle_upload_preview, handle_workspace_get,
                  handle_workspace_set, scheduled_sync)

CORS = {"access-control-allow-origin": "*", "access-control-allow-headers": "content-type",
        "access-control-allow-methods": "GET,POST,OPTIONS"}

POST_ROUTES = {
    "/ask": handle_ask, "/sql": handle_sql, "/upload": handle_upload, "/upload/delete": handle_upload_delete,
    "/upload/preview": handle_upload_preview, "/upload/confirm": handle_upload_confirm,
    "/workspace": handle_workspace_set, "/sources/remove": handle_source_remove, "/sync": handle_sync,
}


def _resp(status: int, body: dict) -> dict:
    if "__redirect__" in body:
        return {"statusCode": 302, "headers": {"location": body["__redirect__"], **CORS}, "body": ""}
    if "__raw__" in body:
        headers = {"content-type": body.get("content_type", "text/plain"), **CORS}
        if body.get("filename"):
            headers["content-disposition"] = f'attachment; filename="{body["filename"]}"'
        return {"statusCode": status, "headers": headers, "body": body["__raw__"]}
    return {"statusCode": status, "headers": {"content-type": "application/json", **CORS},
            "body": json.dumps(body, default=str)}


def _route(path: str, suffix: str) -> bool:
    return path == suffix or path.endswith(suffix)


def lambda_handler(event, context):
    http = (event.get("requestContext") or {}).get("http") or {}
    method = http.get("method") or event.get("httpMethod", "GET")
    path = (event.get("rawPath") or event.get("path") or "/").rstrip("/") or "/"
    query = event.get("queryStringParameters") or dict(urllib.parse.parse_qsl(event.get("rawQueryString") or ""))
    try:
        if method == "OPTIONS":
            return _resp(204, {})
        if method == "GET":
            if _route(path, "/health"):
                return _resp(200, {"ok": True})
            if _route(path, "/meta"):
                return _resp(*handle_meta())
            if _route(path, "/schema"):
                return _resp(*handle_schema())
            if _route(path, "/workspace"):
                return _resp(*handle_workspace_get())
            if _route(path, "/sources"):
                return _resp(*handle_sources())
            if _route(path, "/connect/square/callback"):
                return _resp(*handle_square_callback(query))
            if _route(path, "/connect/square"):
                return _resp(*handle_square_start())
            if "/template/" in path:
                return _resp(*handle_template(path.rsplit("/", 1)[-1]))
        if method == "POST":
            for suffix in sorted(POST_ROUTES, key=len, reverse=True):
                if _route(path, suffix):
                    raw = event.get("body") or "{}"
                    if event.get("isBase64Encoded"):
                        raw = base64.b64decode(raw).decode()
                    try:
                        body = json.loads(raw)
                    except json.JSONDecodeError:
                        return _resp(400, {"error": "body must be JSON"})
                    return _resp(*POST_ROUTES[suffix](body))
        return _resp(404, {"error": f"no route for {method} {path}"})
    except psycopg.OperationalError as e:
        print(f"database unavailable: {str(e).splitlines()[0]}")
        return _resp(503, {"error": "Can't reach the database. Start PostgreSQL, then reload this page.",
                           "detail": "database_unavailable"})
    except Exception as e:
        traceback.print_exc()
        return _resp(500, {"error": "internal error", "detail": type(e).__name__})


def scheduled_handler(event, context):
    return {"results": scheduled_sync(trigger="schedule", budget_s=600)}
