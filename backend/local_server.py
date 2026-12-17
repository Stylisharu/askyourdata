from __future__ import annotations

import argparse
import datetime as dt
import os
import threading
import time
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from askyourdata.handler import lambda_handler

FRONTEND = Path(__file__).resolve().parent.parent / "frontend"
API_PREFIXES = ("/ask", "/sql", "/meta", "/schema", "/workspace", "/health", "/sources", "/connect/", "/template/",
                "/upload", "/sync")


class Handler(SimpleHTTPRequestHandler):
    def __init__(self, *a, **kw):
        super().__init__(*a, directory=str(FRONTEND), **kw)

    def _lambda(self, method: str):
        n = int(self.headers.get("content-length") or 0)
        body = self.rfile.read(n).decode() if n else None
        path, _, query = self.path.partition("?")
        out = lambda_handler({"rawPath": path, "rawQueryString": query, "body": body,
                              "requestContext": {"http": {"method": method}}}, None)
        payload = (out.get("body") or "").encode()
        self.send_response(out["statusCode"])
        for k, v in out["headers"].items():
            self.send_header(k, v)
        self.send_header("content-length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    def do_POST(self):
        self._lambda("POST")

    def do_GET(self):
        if self.path.startswith(API_PREFIXES):
            return self._lambda("GET")
        if self.path.split("?")[0] == "/config.js":
            js = b'window.ASKYOURDATA_API = "";\n'
            self.send_response(200)
            self.send_header("content-type", "application/javascript")
            self.send_header("content-length", str(len(js)))
            self.end_headers()
            self.wfile.write(js)
            return
        return super().do_GET()


def nightly(hour: int) -> None:
    from askyourdata.app import scheduled_sync
    last = None
    while True:
        now = dt.datetime.now()
        if now.hour == hour and last != now.date():
            last = now.date()
            try:
                scheduled_sync(trigger="schedule")
            except Exception as e:
                print(f"nightly sync failed: {e}")
        time.sleep(60)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=8000)
    a = ap.parse_args()
    hour = int(os.environ.get("SYNC_HOUR", "2"))
    threading.Thread(target=nightly, args=(hour,), daemon=True).start()
    print(f"AskYourData on http://localhost:{a.port}  (connected tools sync every night at {hour:02d}:00)")
    ThreadingHTTPServer(("0.0.0.0", a.port), Handler).serve_forever()
