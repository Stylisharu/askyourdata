from __future__ import annotations

import argparse
import json
import os
import random
import sys
import urllib.error
import urllib.request
import uuid

HOST = os.environ.get("SQUARE_BASE_URL", "https://connect.squareupsandbox.com")
VERSION = os.environ.get("SQUARE_VERSION", "2026-01-22")

MENU = {
    "Bread": [("Sourdough Loaf", 850), ("Baguette", 425), ("Multigrain Loaf", 775)],
    "Pastry": [("Butter Croissant", 395), ("Almond Croissant", 475), ("Cinnamon Roll", 495), ("Blueberry Muffin", 350)],
    "Drinks": [("Latte", 525), ("Cappuccino", 495), ("Drip Coffee", 295), ("Chai Latte", 550)],
    "Lunch": [("Turkey Sandwich", 1150), ("Veggie Panini", 1075), ("Soup of the Day", 725)],
}
PEOPLE = [("Ava", "Patel", "Newark"), ("Liam", "Garcia", "Hoboken"), ("Sofia", "Kim", "Jersey City"),
          ("Noah", "Nguyen", "Montclair"), ("Mia", "Rossi", "Newark"), ("Omar", "Khan", "Harrison"),
          ("Grace", "Lopez", "Hoboken"), ("Leo", "Chen", "Newark")]


def call(method: str, path: str, token: str, body: dict | None = None) -> dict:
    req = urllib.request.Request(HOST + path, method=method, data=json.dumps(body).encode() if body else None,
                                 headers={"Authorization": f"Bearer {token}", "Square-Version": VERSION,
                                          "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            return json.loads(r.read() or b"{}")
    except urllib.error.HTTPError as e:
        sys.exit(f"Square error on {method} {path}: {e.read().decode()[:400]}")


def load_env_token() -> str | None:
    tok = os.environ.get("SQUARE_ACCESS_TOKEN")
    if tok:
        return tok
    env = os.path.join(os.path.dirname(__file__), "..", ".env")
    if os.path.exists(env):
        for line in open(env):
            if line.startswith("SQUARE_ACCESS_TOKEN="):
                return line.split("=", 1)[1].strip().strip('"').strip("'") or None
    return None


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--orders", type=int, default=30)
    a = ap.parse_args()
    token = load_env_token()
    if not token:
        sys.exit("Set SQUARE_ACCESS_TOKEN to your Sandbox access token (Developer Console > Credentials > Sandbox).")
    if "sandbox" not in HOST:
        sys.exit("This script only talks to the Square Sandbox.")
    random.seed()

    loc = next(l for l in call("GET", "/v2/locations", token)["locations"] if l.get("status") == "ACTIVE")
    currency = loc.get("currency", "USD")
    print(f"Location: {loc['name']} ({loc['id']}, {currency})")

    existing = call("GET", "/v2/catalog/list?types=ITEM", token).get("objects", [])
    variations = {}
    for o in existing:
        for v in o.get("item_data", {}).get("variations", []):
            variations[o["item_data"]["name"]] = v["id"]
    if not all(name in variations for items in MENU.values() for name, _ in items):
        objects = []
        for cat, items in MENU.items():
            cid = f"#cat-{cat}"
            objects.append({"type": "CATEGORY", "id": cid, "category_data": {"name": cat}})
            for name, price in items:
                if name in variations:
                    continue
                slug = name.lower().replace(" ", "-")
                objects.append({"type": "ITEM", "id": f"#item-{slug}", "item_data": {
                    "name": name, "categories": [{"id": cid}],
                    "variations": [{"type": "ITEM_VARIATION", "id": f"#var-{slug}", "item_variation_data": {
                        "name": "Regular", "pricing_type": "FIXED_PRICING",
                        "price_money": {"amount": price, "currency": currency}}}]}})
        res = call("POST", "/v2/catalog/batch-upsert", token, {"idempotency_key": str(uuid.uuid4()),
                                                                  "batches": [{"objects": objects}]})
        ids = {m["client_object_id"]: m["object_id"] for m in res.get("id_mappings", [])}
        for cat, items in MENU.items():
            for name, _ in items:
                key = f"#var-{name.lower().replace(' ', '-')}"
                if key in ids:
                    variations[name] = ids[key]
        print(f"Catalog: {sum(len(i) for i in MENU.values())} items in {len(MENU)} categories")

    have = {c.get("email_address") for c in call("GET", "/v2/customers", token).get("customers", [])}
    custs = []
    for given, family, city in PEOPLE:
        email = f"{given.lower()}.{family.lower()}@example.com"
        if email not in have:
            call("POST", "/v2/customers", token, {"idempotency_key": str(uuid.uuid4()), "given_name": given,
                                                  "family_name": family, "email_address": email,
                                                  "address": {"locality": city}})
    custs = [c["id"] for c in call("GET", "/v2/customers", token).get("customers", [])]
    print(f"Customers: {len(custs)}")

    names = [n for items in MENU.values() for n, _ in items]
    total_cents = 0
    for i in range(a.orders):
        picks = random.sample(names, random.choice([1, 1, 2, 2, 3]))
        order = {"location_id": loc["id"], "line_items": [
            {"catalog_object_id": variations[n], "quantity": str(random.choice([1, 1, 1, 2, 3]))} for n in picks]}
        if custs and random.random() < 0.6:
            order["customer_id"] = random.choice(custs)
        o = call("POST", "/v2/orders", token, {"idempotency_key": str(uuid.uuid4()), "order": order})["order"]
        amount = o["total_money"]
        pay = {"idempotency_key": str(uuid.uuid4()), "order_id": o["id"], "location_id": loc["id"],
               "amount_money": amount}
        if random.random() < 0.3:
            pay.update(source_id="CASH", cash_details={"buyer_supplied_money": amount})
        else:
            pay["source_id"] = "cnon:card-nonce-ok"
        call("POST", "/v2/payments", token, pay)
        total_cents += amount["amount"]
    print(f"Orders: {a.orders} paid, {total_cents / 100:,.2f} {currency} in total")
    print("Now click Sync now in AskYourData (Your data sources), or wait for the nightly sync.")


if __name__ == "__main__":
    main()
