from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse


def order(oid, updated, closed, lines, total, tender="CARD", brand="VISA", customer=None, state="COMPLETED",
          fulfillment=None, discount=0, tax=0):
    o = {"id": oid, "location_id": "L1", "state": state, "created_at": closed, "closed_at": closed,
         "updated_at": updated, "total_money": {"amount": total, "currency": "USD"},
         "total_discount_money": {"amount": discount, "currency": "USD"},
         "total_tax_money": {"amount": tax, "currency": "USD"},
         "line_items": lines, "source": {"name": "Square Point of Sale"},
         "tenders": [{"type": tender, **({"card_details": {"card": {"card_brand": brand}}} if tender == "CARD" else {})}]}
    if customer:
        o["customer_id"] = customer
    if fulfillment:
        o["fulfillments"] = [{"type": fulfillment}]
    return o


def line(var, name, qty, price, variation="Regular"):
    li = {"name": name, "quantity": str(qty), "variation_name": variation,
          "base_price_money": {"amount": price, "currency": "USD"},
          "gross_sales_money": {"amount": price * qty, "currency": "USD"}}
    if var:
        li["catalog_object_id"] = var
    return li


class FakeSquare:
    def __init__(self):
        self.calls: list[tuple[str, str, dict]] = []
        self.token = "tok-1"
        self.expires_at = "2099-01-01T00:00:00Z"
        self.locations = [{"id": "L1", "name": "Maple Street", "timezone": "America/New_York", "status": "ACTIVE"}]
        self.catalog = [
            {"type": "CATEGORY", "id": "C1", "category_data": {"name": "Bread"}},
            {"type": "ITEM", "id": "I1", "item_data": {"name": "Sourdough Loaf", "categories": [{"id": "C1"}],
             "variations": [{"id": "V1", "item_variation_data": {"name": "Regular", "price_money": {"amount": 850, "currency": "USD"}}}]}},
            {"type": "ITEM", "id": "I2", "item_data": {"name": "Latte", "variations": [
                {"id": "V2", "item_variation_data": {"name": "Small", "price_money": {"amount": 450, "currency": "USD"}}},
                {"id": "V3", "item_variation_data": {"name": "Large", "price_money": {"amount": 525, "currency": "USD"}}}]}},
        ]
        self.customers = [{"id": "K1", "given_name": "Ava", "family_name": "Patel", "email_address": "ava@example.com",
                           "address": {"locality": "Newark"}, "created_at": "2026-01-05T10:00:00Z"}]
        self.orders = [
            order("O1", "2026-11-19T14:00:05Z", "2026-11-19T14:00:00Z", [line("V1", "Sourdough Loaf", 2, 850)], 1700, customer="K1"),
            order("O2", "2026-11-19T15:00:05Z", "2026-11-19T15:00:00Z",
                  [line("V2", "Latte", 1, 450, "Small"), line(None, "Custom amount", 1, 300)], 750, tender="CASH",
                  fulfillment="PICKUP"),
            order("O3", "2026-11-19T16:00:05Z", "2026-11-19T16:00:00Z", [line("V3", "Latte", 2, 525, "Large")], 1050,
                  customer="K9"),
        ]
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), self._handler())
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def close(self):
        self.server.shutdown()

    def _handler(self):
        fake = self

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def _send(self, code, body):
                data = json.dumps(body).encode()
                self.send_response(code)
                self.send_header("content-type", "application/json")
                self.send_header("content-length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def _authed(self):
                return self.headers.get("Authorization") == f"Bearer {fake.token}"

            def do_GET(self):
                u = urlparse(self.path)
                q = {k: v[0] for k, v in parse_qs(u.query).items()}
                fake.calls.append(("GET", u.path, q))
                if u.path == "/oauth2/authorize":
                    back = f"{q.get('redirect_uri', '')}?code=good-code&state={q.get('state', '')}"
                    perms = "".join(f"<li>{p}</li>" for p in q.get("scope", "").split())
                    html = (f"<html><body style='font-family:sans-serif;max-width:420px;margin:60px auto'>"
                            f"<h2>Square Sandbox</h2><p><b>AskYourData</b> would like to:</p><ul>{perms}</ul>"
                            f"<a id='allow' href='{back}' style='display:inline-block;padding:10px 18px;background:#006aff;"
                            f"color:#fff;border-radius:6px;text-decoration:none'>Allow</a></body></html>").encode()
                    self.send_response(200)
                    self.send_header("content-type", "text/html")
                    self.send_header("content-length", str(len(html)))
                    self.end_headers()
                    return self.wfile.write(html)
                if not self._authed():
                    return self._send(401, {"errors": [{"code": "UNAUTHORIZED", "detail": "bad token"}]})
                if u.path == "/v2/locations":
                    return self._send(200, {"locations": fake.locations})
                if u.path in ("/v2/merchants/me", "/v2/merchants/M1"):
                    return self._send(200, {"merchant": {"id": "M1", "business_name": "Maple Street Bakery"}})
                if u.path == "/v2/catalog/list":
                    return self._send(200, {"objects": fake.catalog})
                if u.path == "/v2/customers":
                    return self._send(200, {"customers": fake.customers})
                return self._send(404, {"errors": [{"detail": "not found"}]})

            def do_POST(self):
                u = urlparse(self.path)
                body = json.loads(self.rfile.read(int(self.headers.get("content-length") or 0)) or b"{}")
                fake.calls.append(("POST", u.path, body))
                if u.path == "/oauth2/token":
                    if body.get("grant_type") == "authorization_code" and body.get("code") == "good-code":
                        return self._send(200, {"access_token": fake.token, "refresh_token": "ref-1", "merchant_id": "M1",
                                                "expires_at": fake.expires_at, "token_type": "bearer"})
                    if body.get("grant_type") == "refresh_token" and body.get("refresh_token") == "ref-1":
                        fake.token = "tok-2"
                        return self._send(200, {"access_token": "tok-2", "refresh_token": "ref-1", "merchant_id": "M1",
                                                "expires_at": "2099-01-01T00:00:00Z"})
                    return self._send(400, {"errors": [{"code": "BAD_REQUEST", "detail": "invalid code"}]})
                if u.path == "/oauth2/revoke":
                    return self._send(200, {"success": True})
                if not self._authed():
                    return self._send(401, {"errors": [{"code": "UNAUTHORIZED", "detail": "bad token"}]})
                if u.path == "/v2/orders/search":
                    start = (((body.get("query") or {}).get("filter") or {}).get("date_time_filter") or {}).get(
                        "updated_at", {}).get("start_at")
                    rows = sorted((o for o in fake.orders if not start or o["updated_at"] >= start),
                                  key=lambda o: o["updated_at"])
                    pos = int(body.get("cursor") or 0)
                    page = rows[pos:pos + 2]
                    out = {"orders": page}
                    if pos + 2 < len(rows):
                        out["cursor"] = str(pos + 2)
                    return self._send(200, out)
                return self._send(404, {"errors": [{"detail": "not found"}]})

        return H
