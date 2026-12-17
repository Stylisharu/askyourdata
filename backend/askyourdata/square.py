from __future__ import annotations

import datetime as dt
import hashlib
import hmac
import json
import secrets
import time
import urllib.error
import urllib.parse
import urllib.request
from decimal import Decimal
from zoneinfo import ZoneInfo

import psycopg

from . import standard as st

SCOPES = ["MERCHANT_PROFILE_READ", "ORDERS_READ", "ITEMS_READ", "CUSTOMERS_READ"]
HOSTS = {"sandbox": "https://connect.squareupsandbox.com", "production": "https://connect.squareup.com"}
ORDER_STATES = ["OPEN", "COMPLETED", "CANCELED"]


class SquareError(RuntimeError):
    pass


class SquareConfig:
    def __init__(self, settings):
        self.env = settings.square_env if settings.square_env in HOSTS else "sandbox"
        self.app_id = settings.square_app_id
        self.app_secret = settings.square_app_secret
        self.personal_token = settings.square_access_token
        self.redirect_url = settings.square_redirect_url
        self.version = settings.square_version
        self.token_key = settings.token_key
        self.host = settings.square_base_url or HOSTS[self.env]

    @property
    def oauth_ready(self) -> bool:
        return bool(self.app_id and self.app_secret)

    @property
    def available(self) -> bool:
        return self.oauth_ready or bool(self.personal_token)


def _call(cfg: SquareConfig, method: str, path: str, token: str | None = None, body: dict | None = None,
          query: dict | None = None, auth: str | None = None) -> dict:
    url = cfg.host + path + ("?" + urllib.parse.urlencode({k: v for k, v in query.items() if v}) if query else "")
    headers = {"Square-Version": cfg.version, "Content-Type": "application/json", "Accept": "application/json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    if auth:
        headers["Authorization"] = auth
    data = json.dumps(body).encode() if body is not None else None
    for attempt in range(3):
        req = urllib.request.Request(url, data=data, method=method, headers=headers)
        try:
            with urllib.request.urlopen(req, timeout=20) as r:
                return json.loads(r.read() or b"{}")
        except urllib.error.HTTPError as e:
            if e.code == 429 or e.code >= 500:
                time.sleep(1.5 * (attempt + 1))
                continue
            try:
                detail = json.loads(e.read()).get("errors", [{}])[0]
                msg = detail.get("detail") or detail.get("code") or str(e)
            except Exception:
                msg = str(e)
            if e.code == 401:
                raise SquareError(f"Square refused the connection ({msg}). Reconnect Square.") from e
            raise SquareError(f"Square returned an error: {msg}") from e
        except urllib.error.URLError as e:
            raise SquareError(f"Couldn't reach Square ({e.reason}).") from e
    raise SquareError("Square is busy right now; the next sync will try again.")


def _sign(cfg: SquareConfig, payload: str) -> str:
    return hmac.new((cfg.token_key or "").encode(), payload.encode(), hashlib.sha256).hexdigest()[:32]


def authorize_url(cfg: SquareConfig) -> str:
    payload = f"{int(time.time())}.{secrets.token_urlsafe(12)}"
    state = f"{payload}.{_sign(cfg, payload)}"
    q = {"client_id": cfg.app_id, "scope": " ".join(SCOPES), "session": "false", "state": state}
    if cfg.redirect_url:
        q["redirect_uri"] = cfg.redirect_url
    return f"{cfg.host}/oauth2/authorize?" + urllib.parse.urlencode(q)


def check_state(cfg: SquareConfig, state: str) -> bool:
    try:
        ts, nonce, sig = state.split(".")
    except (ValueError, AttributeError):
        return False
    return hmac.compare_digest(sig, _sign(cfg, f"{ts}.{nonce}")) and time.time() - int(ts) < 900


def exchange_code(cfg: SquareConfig, code: str) -> dict:
    body = {"client_id": cfg.app_id, "client_secret": cfg.app_secret, "code": code, "grant_type": "authorization_code"}
    if cfg.redirect_url:
        body["redirect_uri"] = cfg.redirect_url
    return _call(cfg, "POST", "/oauth2/token", body=body)


def refresh(cfg: SquareConfig, refresh_token: str) -> dict:
    return _call(cfg, "POST", "/oauth2/token", body={"client_id": cfg.app_id, "client_secret": cfg.app_secret,
                                                     "grant_type": "refresh_token", "refresh_token": refresh_token})


def revoke(cfg: SquareConfig, access_token: str) -> None:
    if not cfg.oauth_ready:
        return
    try:
        _call(cfg, "POST", "/oauth2/revoke", body={"client_id": cfg.app_id, "access_token": access_token},
              auth=f"Client {cfg.app_secret}")
    except SquareError:
        pass


def save_connection(upload_dsn: str, cfg: SquareConfig, token: dict, label: str | None = None) -> str:
    merchant = token.get("merchant_id")
    access = token["access_token"]
    if not merchant:
        merchant = _call(cfg, "GET", "/v2/merchants/me", token=access).get("merchant", {}).get("id", "me")
    if not label:
        try:
            m = _call(cfg, "GET", f"/v2/merchants/{merchant}", token=access).get("merchant", {})
            label = f"Square: {m.get('business_name') or merchant}"
        except SquareError:
            label = f"Square: {merchant}"
    source = f"square:{merchant}"
    expires = token.get("expires_at")
    with psycopg.connect(upload_dsn, connect_timeout=5) as conn:
        conn.execute("""INSERT INTO ingest.connections (source, kind, label, status, access_token, refresh_token,
                                                        token_expires_at, last_error)
                        VALUES (%s, 'square', %s, 'active', pgp_sym_encrypt(%s, %s), pgp_sym_encrypt(%s, %s), %s, NULL)
                        ON CONFLICT (source) DO UPDATE SET status = 'active', label = EXCLUDED.label,
                          access_token = EXCLUDED.access_token, refresh_token = EXCLUDED.refresh_token,
                          token_expires_at = EXCLUDED.token_expires_at, last_error = NULL""",
                     (source, label, access, cfg.token_key, token.get("refresh_token") or "", cfg.token_key, expires))
        conn.commit()
    return source


def _tokens(conn, cfg: SquareConfig, source: str) -> tuple[str, str, dt.datetime | None, str | None]:
    row = conn.execute("""SELECT pgp_sym_decrypt(access_token, %s), pgp_sym_decrypt(refresh_token, %s),
                                 token_expires_at, sync_cursor
                          FROM ingest.connections WHERE source = %s AND kind = 'square'""",
                       (cfg.token_key, cfg.token_key, source)).fetchone()
    if not row:
        raise SquareError("This Square connection no longer exists.")
    return row


def _money(m: dict | None) -> Decimal | None:
    if not m or m.get("amount") is None:
        return None
    return (Decimal(int(m["amount"])) / 100).quantize(Decimal("0.01"))


def _local(ts: str | None, tz: str | None) -> dt.datetime | None:
    if not ts:
        return None
    t = dt.datetime.fromisoformat(ts.replace("Z", "+00:00"))
    try:
        t = t.astimezone(ZoneInfo(tz)) if tz else t
    except Exception:
        pass
    return t.replace(tzinfo=None)


def _title(s: str | None) -> str | None:
    return s.replace("_", " ").title() if s else None


def map_catalog(source: str, objects: list[dict]) -> dict[str, tuple]:
    cats = {o["id"]: (o.get("category_data") or {}).get("name") for o in objects if o.get("type") == "CATEGORY"}
    out = {}
    for o in objects:
        if o.get("type") != "ITEM" or o.get("is_deleted"):
            continue
        d = o.get("item_data") or {}
        cid = ((d.get("categories") or [{}])[0].get("id") or d.get("category_id")
               or (d.get("reporting_category") or {}).get("id"))
        for v in d.get("variations") or []:
            vd = v.get("item_variation_data") or {}
            vname = vd.get("name") or ""
            name = d.get("name") or vname or "Item"
            if vname and vname.lower() not in ("regular", name.lower()):
                name = f"{name} ({vname})"
            pid = st._key(source, v["id"])
            out[pid] = (pid, name[:300], cats.get(cid), _money(vd.get("price_money")), source)
    return out


def map_customers(source: str, customers: list[dict]) -> dict[str, tuple]:
    out = {}
    for c in customers:
        name = " ".join(x for x in (c.get("given_name"), c.get("family_name")) if x) or c.get("company_name")
        created = _local(c.get("created_at"), None)
        cid = st._key(source, c["id"])
        out[cid] = (cid, name, c.get("email_address"), c.get("phone_number"),
                    (c.get("address") or {}).get("locality"), created.date() if created else None, source)
    return out


def _channel(o: dict) -> str:
    kinds = {f.get("type") for f in o.get("fulfillments") or []}
    for k, label in (("DELIVERY", "Delivery"), ("SHIPMENT", "Shipping"), ("PICKUP", "Pickup")):
        if k in kinds:
            return label
    src = ((o.get("source") or {}).get("name") or "").lower()
    if not src or "point of sale" in src or src == "square":
        return "In-store"
    return "Online" if "online" in src or "website" in src else (o.get("source") or {}).get("name")


def _payment(o: dict) -> str | None:
    tenders = o.get("tenders") or []
    if not tenders:
        return None
    t = tenders[0]
    if t.get("type") == "CARD":
        brand = (((t.get("card_details") or {}).get("card") or {}).get("card_brand"))
        return _title(brand) if brand else "Card"
    if len({x.get("type") for x in tenders}) > 1:
        return "Split"
    return _title(t.get("type"))


def map_orders(source: str, orders: list[dict], tz_by_location: dict[str, str], names_by_location: dict[str, str],
               known_products: set[str], known_customers: set[str]) -> tuple[dict, list]:
    out_orders, items = {}, []
    for o in orders:
        okey = st._key(source, o["id"])
        when = _local(o.get("closed_at") or o.get("created_at"), tz_by_location.get(o.get("location_id")))
        if not when:
            continue
        total = _money(o.get("total_money")) or Decimal(0)
        cid = st._key(source, o["customer_id"]) if o.get("customer_id") else None
        extra = {k: float(v) for k, v in (("tax", _money(o.get("total_tax_money"))),
                                          ("tip", _money(o.get("total_tip_money")))) if v}
        if len(names_by_location) > 1 and o.get("location_id") in names_by_location:
            extra["location"] = names_by_location[o["location_id"]]
        refunded = _money((o.get("return_amounts") or {}).get("total_money"))
        if refunded:
            extra["refunded"] = float(refunded)
        out_orders[okey] = (okey, o.get("ticket_name") or o.get("reference_id") or o["id"][:12], when,
                            cid if cid in known_customers else None, _channel(o), _payment(o),
                            (o.get("state") or "").lower() or None, _money(o.get("total_discount_money")) or Decimal(0),
                            total, (o.get("total_money") or {}).get("currency"),
                            json.dumps(extra) if extra else None, source)
        for n, li in enumerate(o.get("line_items") or [], start=1):
            pid = st._key(source, li["catalog_object_id"]) if li.get("catalog_object_id") else None
            name = li.get("name") or "Custom amount"
            if li.get("variation_name") and li["variation_name"].lower() not in ("regular", name.lower()):
                name = f"{name} ({li['variation_name']})"
            try:
                qty = Decimal(str(li.get("quantity") or "1"))
            except Exception:
                qty = Decimal(1)
            items.append((okey, n, pid if pid in known_products else None, name[:300], None, qty,
                          _money(li.get("base_price_money")),
                          _money(li.get("gross_sales_money")) or _money(li.get("total_money"))))
    return out_orders, items


def _pages(cfg, method, path, token, body=None, query=None, key="objects", budget_end=None):
    cursor = None
    while True:
        if method == "GET":
            q = dict(query or {})
            q["cursor"] = cursor
            page = _call(cfg, "GET", path, token=token, query=q)
        else:
            b = dict(body or {})
            if cursor:
                b["cursor"] = cursor
            page = _call(cfg, "POST", path, token=token, body=b)
        yield page, page.get(key) or []
        cursor = page.get("cursor")
        if not cursor or (budget_end and time.time() > budget_end):
            return


def sync(upload_dsn: str, cfg: SquareConfig, source: str, trigger: str = "manual", budget_s: float = 20.0) -> dict:
    end = time.time() + budget_s
    with psycopg.connect(upload_dsn, connect_timeout=5) as conn:
        run = st.start_run(conn, source, trigger)
        conn.commit()
        try:
            access, refresh_tok, expires, cursor = _tokens(conn, cfg, source)
            if refresh_tok and cfg.oauth_ready and expires and expires < dt.datetime.now(dt.timezone.utc) + dt.timedelta(days=7):
                t = refresh(cfg, refresh_tok)
                access = t["access_token"]
                conn.execute("""UPDATE ingest.connections SET access_token = pgp_sym_encrypt(%s, %s),
                                  refresh_token = pgp_sym_encrypt(%s, %s), token_expires_at = %s WHERE source = %s""",
                             (access, cfg.token_key, t.get("refresh_token") or refresh_tok, cfg.token_key,
                              t.get("expires_at"), source))
                conn.commit()

            raw: list[bytes] = []
            locs = [l for l in _call(cfg, "GET", "/v2/locations", token=access).get("locations", [])
                    if l.get("status", "ACTIVE") == "ACTIVE"]
            tz = {l["id"]: l.get("timezone") for l in locs}
            names = {l["id"]: l.get("name") for l in locs}

            catalog = []
            for page, objs in _pages(cfg, "GET", "/v2/catalog/list", access, query={"types": "ITEM,CATEGORY"}):
                catalog += objs
                raw.append(json.dumps(page).encode())
            customers = []
            for page, objs in _pages(cfg, "GET", "/v2/customers", access, query={"limit": "100"}, key="customers"):
                customers += objs
                raw.append(json.dumps(page).encode())

            data = st.StdRows()
            data.products = map_catalog(source, catalog)
            data.customers = map_customers(source, customers)
            known_p = set(data.products) | {r[0] for r in conn.execute(
                "SELECT product_id FROM std.products WHERE source = %s", (source,))}
            known_c = set(data.customers) | {r[0] for r in conn.execute(
                "SELECT customer_id FROM std.customers WHERE source = %s", (source,))}

            new_cursor, fetched = cursor, 0
            for i in range(0, len(locs), 10):
                filt: dict = {"state_filter": {"states": ORDER_STATES}}
                if cursor:
                    filt["date_time_filter"] = {"updated_at": {"start_at": cursor}}
                body = {"location_ids": [l["id"] for l in locs[i:i + 10]], "limit": 500, "return_entries": False,
                        "query": {"filter": filt, "sort": {"sort_field": "UPDATED_AT", "sort_order": "ASC"}}}
                for page, orders in _pages(cfg, "POST", "/v2/orders/search", access, body=body, key="orders",
                                           budget_end=end):
                    raw.append(json.dumps(page).encode())
                    o, it = map_orders(source, orders, tz, names, known_p, known_c)
                    data.orders.update(o)
                    data.items.extend(it)
                    fetched += len(orders)
                    stamps = [x.get("updated_at") for x in orders if x.get("updated_at")]
                    if stamps:
                        new_cursor = max([s for s in (new_cursor, *stamps) if s])
            data.rows_read = fetched

            counts = st.write_std(conn, data)
            for blob in raw[-50:]:
                conn.execute("INSERT INTO ingest.raw_batches (source, run_id, filename, content, status) "
                             "VALUES (%s, %s, 'square-api-page.json', %s, 'loaded')", (source, run, blob))
            conn.execute("""UPDATE ingest.connections SET sync_cursor = %s, last_synced_at = now(), status = 'active',
                              last_error = NULL WHERE source = %s""", (new_cursor, source))
            st.finish_run(conn, run, "ok", counts)
            conn.commit()
            return {"source": source, **counts}
        except Exception as e:
            conn.rollback()
            msg = str(e).splitlines()[0][:300]
            st.finish_run(conn, run, "error", message=msg)
            conn.execute("UPDATE ingest.connections SET status = 'error', last_error = %s WHERE source = %s", (msg, source))
            conn.commit()
            if isinstance(e, SquareError):
                raise
            raise SquareError(f"The Square sync failed: {msg}") from e


def connect_personal_token(upload_dsn: str, cfg: SquareConfig) -> str:
    return save_connection(upload_dsn, cfg, {"access_token": cfg.personal_token})


def active_sources(upload_dsn: str) -> list[str]:
    try:
        with psycopg.connect(upload_dsn, connect_timeout=5) as conn:
            return [r[0] for r in conn.execute(
                "SELECT source FROM ingest.connections WHERE kind = 'square' AND status <> 'disconnected'")]
    except psycopg.Error:
        return []


def disconnect(upload_dsn: str, cfg: SquareConfig, source: str) -> None:
    with psycopg.connect(upload_dsn, connect_timeout=5) as conn:
        try:
            access = _tokens(conn, cfg, source)[0]
        except (SquareError, psycopg.Error):
            access = None
    if access:
        revoke(cfg, access)
    st.remove_source(upload_dsn, source)
