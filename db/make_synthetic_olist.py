from __future__ import annotations

import argparse
import csv
import hashlib
import random
from datetime import datetime, timedelta
from pathlib import Path

CATEGORIES = [
    ("cama_mesa_banho", "bed_bath_table"), ("beleza_saude", "health_beauty"),
    ("esporte_lazer", "sports_leisure"), ("moveis_decoracao", "furniture_decor"),
    ("informatica_acessorios", "computers_accessories"), ("utilidades_domesticas", "housewares"),
    ("relogios_presentes", "watches_gifts"), ("telefonia", "telephony"),
    ("ferramentas_jardim", "garden_tools"), ("automotivo", "auto"), ("brinquedos", "toys"),
    ("cool_stuff", "cool_stuff"), ("perfumaria", "perfumery"), ("bebes", "baby"),
    ("eletronicos", "electronics"), ("papelaria", "stationery"), ("fashion_bolsas_e_acessorios",
    "fashion_bags_accessories"), ("pet_shop", "pet_shop"), ("livros_interesse_geral", "books_general_interest"),
    ("alimentos", "food"),
]
UNTRANSLATED = "pc_gamer"
STATES = [("SP", "sao paulo", 40), ("RJ", "rio de janeiro", 13), ("MG", "belo horizonte", 12),
          ("RS", "porto alegre", 6), ("PR", "curitiba", 5), ("SC", "florianopolis", 4),
          ("BA", "salvador", 3), ("DF", "brasilia", 2), ("GO", "goiania", 2), ("ES", "vitoria", 2),
          ("PE", "recife", 2), ("CE", "fortaleza", 1)]
PAYMENT_TYPES = [("credit_card", 74), ("boleto", 19), ("voucher", 5), ("debit_card", 2)]
STATUS = [("delivered", 93), ("shipped", 2), ("canceled", 2), ("unavailable", 1), ("invoiced", 1), ("processing", 1)]


def hid(*parts) -> str:
    return hashlib.md5("|".join(map(str, parts)).encode()).hexdigest()


def wchoice(rng: random.Random, items):
    return rng.choices([i[0] for i in items], weights=[i[-1] for i in items])[0]


def ts(d: datetime | None) -> str:
    return d.strftime("%Y-%m-%d %H:%M:%S") if d else ""


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="data/synthetic")
    ap.add_argument("--orders", type=int, default=5000)
    ap.add_argument("--seed", type=int, default=42)
    a = ap.parse_args()
    rng = random.Random(a.seed)
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)

    def w(name, header, rows):
        with (out / name).open("w", newline="", encoding="utf-8") as f:
            cw = csv.writer(f)
            cw.writerow(header)
            cw.writerows(rows)

    w("product_category_name_translation.csv", ["product_category_name", "product_category_name_english"], CATEGORIES)

    sellers = []
    for i in range(max(20, a.orders // 60)):
        st, city, _ = STATES[min(int(rng.expovariate(0.6)), len(STATES) - 1)]
        sellers.append((hid("s", i), f"{rng.randint(1000, 99999):05d}", city, st))
    w("olist_sellers_dataset.csv", ["seller_id", "seller_zip_code_prefix", "seller_city", "seller_state"], sellers)

    cat_names = [c[0] for c in CATEGORIES] + [UNTRANSLATED]
    cat_weights = [30 - i for i in range(len(CATEGORIES))] + [1]
    products, base_price = [], {}
    for i in range(max(50, a.orders // 12)):
        pid = hid("p", i)
        cat = None if rng.random() < 0.015 else rng.choices(cat_names, weights=cat_weights)[0]
        base_price[pid] = round(min(rng.lognormvariate(4.3, 0.7), 1500), 2)
        products.append((pid, cat or "", rng.randint(20, 70), rng.randint(100, 3000), rng.randint(1, 6),
                         rng.randint(50, 20000), rng.randint(10, 100), rng.randint(2, 60), rng.randint(10, 80)))
    w("olist_products_dataset.csv", ["product_id", "product_category_name", "product_name_lenght",
      "product_description_lenght", "product_photos_qty", "product_weight_g", "product_length_cm",
      "product_height_cm", "product_width_cm"], products)
    product_seller = {p[0]: rng.choice(sellers)[0] for p in products}
    pids = [p[0] for p in products]
    pweights = [rng.paretovariate(2.5) for _ in pids]

    start, end = datetime(2016, 10, 3), datetime(2018, 8, 31)
    span = (end - start).total_seconds()
    customers, orders, items, payments, reviews = [], [], [], [], []
    people: list[tuple[str, str, str, str]] = []
    for i in range(a.orders):
        purchased = start + timedelta(seconds=span * (rng.random() ** 0.6))
        if people and rng.random() < 0.08:
            uid, zipc, city, st = rng.choice(people)
        else:
            st = wchoice(rng, STATES)
            city = next(c for s, c, _ in STATES if s == st)
            uid, zipc = hid("u", i), f"{rng.randint(1000, 99999):05d}"
            people.append((uid, zipc, city, st))
        cid, oid = hid("c", i), hid("o", i)
        customers.append((cid, uid, zipc, city, st))
        status = wchoice(rng, STATUS)
        approved = purchased + timedelta(hours=rng.uniform(0.2, 30))
        carrier = approved + timedelta(days=rng.uniform(0.5, 5)) if status in ("delivered", "shipped") else None
        estimated = (purchased + timedelta(days=rng.randint(10, 35))).replace(hour=0, minute=0, second=0)
        delivered = carrier + timedelta(days=rng.lognormvariate(2.0, 0.6)) if status == "delivered" else None
        orders.append((oid, cid, status, ts(purchased), ts(approved if status != "canceled" or rng.random() < .5 else None),
                       ts(carrier), ts(delivered), ts(estimated)))

        n_items = rng.choices([1, 2, 3, 4], weights=[85, 10, 4, 1])[0]
        pid = rng.choices(pids, weights=pweights)[0]
        total = 0.0
        for k in range(1, n_items + 1):
            if k > 1 and rng.random() < 0.4:
                pid = rng.choices(pids, weights=pweights)[0]
            price = round(base_price[pid] * rng.uniform(0.9, 1.1), 2)
            freight = round(rng.uniform(7, 40), 2)
            total += price + freight
            items.append((oid, k, pid, product_seller[pid], ts(approved + timedelta(days=6)), f"{price:.2f}", f"{freight:.2f}"))

        ptype = wchoice(rng, PAYMENT_TYPES)
        if ptype == "voucher" and rng.random() < 0.5:
            v = round(total * rng.uniform(0.1, 0.5), 2)
            payments.append((oid, 1, "voucher", 1, f"{v:.2f}"))
            payments.append((oid, 2, "credit_card", rng.randint(1, 6), f"{total - v:.2f}"))
        else:
            inst = rng.choice([1, 1, 1, 2, 3, 4, 5, 6, 8, 10]) if ptype == "credit_card" else 1
            payments.append((oid, 1, ptype, inst, f"{total:.2f}"))

        if rng.random() < 0.97 and status not in ("processing",):
            late = delivered is not None and delivered > estimated
            score = rng.choices([1, 2, 3, 4, 5], weights=[40, 12, 15, 15, 18] if late else [8, 3, 8, 20, 61])[0]
            created = (delivered or purchased + timedelta(days=20)).replace(hour=0, minute=0, second=0) + timedelta(days=1)
            msg = rng.choice(["", "", "Produto chegou antes do prazo, recomendo.", "Ainda nao recebi o produto.",
                              "Otimo produto, muito bom!", "Veio com defeito, quero trocar."])
            reviews.append((hid("r", i), oid, score, "", msg, ts(created), ts(created + timedelta(days=rng.uniform(0.5, 4)))))

    for j in range(5):
        r = list(reviews[j])
        r[1] = orders[-(j + 1)][0]
        reviews.append(tuple(r))

    w("olist_customers_dataset.csv", ["customer_id", "customer_unique_id", "customer_zip_code_prefix",
      "customer_city", "customer_state"], customers)
    w("olist_orders_dataset.csv", ["order_id", "customer_id", "order_status", "order_purchase_timestamp",
      "order_approved_at", "order_delivered_carrier_date", "order_delivered_customer_date",
      "order_estimated_delivery_date"], orders)
    w("olist_order_items_dataset.csv", ["order_id", "order_item_id", "product_id", "seller_id",
      "shipping_limit_date", "price", "freight_value"], items)
    w("olist_order_payments_dataset.csv", ["order_id", "payment_sequential", "payment_type",
      "payment_installments", "payment_value"], payments)
    w("olist_order_reviews_dataset.csv", ["review_id", "order_id", "review_score", "review_comment_title",
      "review_comment_message", "review_creation_date", "review_answer_timestamp"], reviews)
    print(f"wrote synthetic Olist CSVs to {out}: {len(orders)} orders, {len(items)} items, "
          f"{len(products)} products, {len(sellers)} sellers")


if __name__ == "__main__":
    main()
