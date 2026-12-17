import csv
import datetime as dt
import pathlib
import random

random.seed(2026)
OUT = pathlib.Path(__file__).with_name("maple_street_bakery_orders.csv")

PRODUCTS = [
    ("Sourdough Loaf", "Bread", 8.50, 9), ("Baguette", "Bread", 4.25, 6), ("Multigrain Loaf", "Bread", 7.75, 4),
    ("Rye Loaf", "Bread", 8.00, 3), ("Butter Croissant", "Pastry", 3.95, 10), ("Almond Croissant", "Pastry", 4.75, 6),
    ("Pain au Chocolat", "Pastry", 4.50, 7), ("Cinnamon Roll", "Pastry", 4.95, 7), ("Blueberry Muffin", "Pastry", 3.50, 6),
    ("Chocolate Chip Cookie", "Cookies", 2.75, 8), ("Oatmeal Raisin Cookie", "Cookies", 2.75, 4),
    ("Macaron Box (6)", "Cookies", 14.00, 3), ("Carrot Cake Slice", "Cakes", 6.25, 3), ("Cheesecake Slice", "Cakes", 6.75, 3),
    ("Birthday Cake (8 in)", "Cakes", 42.00, 1.2), ("Latte", "Drinks", 5.25, 10), ("Cappuccino", "Drinks", 4.95, 7),
    ("Drip Coffee", "Drinks", 2.95, 8), ("Chai Latte", "Drinks", 5.50, 4), ("Fresh Orange Juice", "Drinks", 4.50, 3),
    ("Turkey Sandwich", "Lunch", 11.50, 5), ("Veggie Panini", "Lunch", 10.75, 4), ("Soup of the Day", "Lunch", 7.25, 4),
    ("Catering Pastry Platter", "Catering", 95.00, 0.35), ("Catering Coffee Box", "Catering", 38.00, 0.35),
]
CITIES, CITY_W = ["Newark", "Hoboken", "Jersey City", "Montclair", "Bloomfield", "Harrison"], [5, 3, 3, 2, 1, 1]
FIRST = ("Ava Liam Noah Emma Olivia Mason Sofia Lucas Mia Ethan Priya Arjun Aisha Diego Grace Leo Chloe Omar Hana Ryan "
         "Zoe Kai Maya Owen Lena Sam Ivy Jonah Nora Eli Ana Ben Tara Raj Lily Max Rosa Ian Yuki Dev").split()
LAST = "Patel Garcia Smith Kim Nguyen Brown Rossi Khan Lopez Chen Murphy Shah Silva Rivera Cohen Park Ali Reyes Moore Singh".split()

customers = [(f"{random.choice(FIRST)} {random.choice(LAST)}", random.choices(CITIES, CITY_W)[0]) for _ in range(900)]
regulars = set(range(150))
start, end = dt.date(2025, 1, 1), dt.date(2026, 10, 31)

rows, day = [], start
while day <= end:
    if day.weekday() != 0:
        season = 1 + (0.35 if day.month in (11, 12) else 0) + (0.15 if day.month in (2, 5) else 0) - (0.15 if day.month in (1, 8) else 0)
        growth = 1 + 0.35 * (day - start).days / (end - start).days
        weekend = 1.45 if day.weekday() >= 5 else 1.0
        for _ in range(max(0, int(random.gauss(20, 4) * season * growth * weekend))):
            ci = random.randrange(150) if random.random() < 0.45 else random.randrange(len(customers))
            name, city = customers[ci]
            channel = random.choices(["In-store", "Online pickup", "Delivery"], [6, 3, 1.5])[0]
            prod, cat, price, _ = random.choices(PRODUCTS, [p[3] for p in PRODUCTS])[0]
            if cat == "Catering":
                channel = random.choice(["Online pickup", "Delivery"])
            qty = 1 if price > 40 else random.choices([1, 2, 3, 4, 6, 12], [50, 25, 10, 7, 5, 3])[0]
            subtotal = qty * price
            discount = round(subtotal * random.choice([0.10, 0.15]), 2) if random.random() < 0.12 else 0.0
            total = round(subtotal - discount + (4.99 if channel == "Delivery" else 0), 2)
            pay = random.choices(["Credit card", "Debit card", "Apple Pay", "Cash", "Gift card"], [40, 20, 20, 15, 5])[0]
            if channel != "In-store" and pay == "Cash":
                pay = "Credit card"
            when = dt.datetime.combine(day, dt.time(random.choices(range(7, 19), [8, 10, 9, 7, 9, 10, 7, 5, 4, 4, 3, 2])[0], random.randrange(60)))
            rating = random.choice(["", "", "", 5, 5, 5, 4, 4, 3, 2]) if channel != "In-store" else ""
            rows.append([when, name, city, prod, cat, qty, price, discount, total, pay, channel,
                         "Yes" if ci in regulars else "No", rating])
    day += dt.timedelta(days=1)

rows.sort(key=lambda r: r[0])
with OUT.open("w", newline="") as f:
    w = csv.writer(f)
    w.writerow(["Order ID", "Order Date", "Customer Name", "City", "Product", "Category", "Quantity", "Unit Price",
                "Discount", "Order Total", "Payment Method", "Sales Channel", "Repeat Customer", "Rating (1-5)"])
    for i, (when, name, city, prod, cat, qty, price, disc, total, pay, chan, rep, rating) in enumerate(rows):
        w.writerow([f"MSB-{10001 + i}", when.strftime("%m/%d/%Y %H:%M"), name, city, prod, cat, qty,
                    f"${price:,.2f}", f"${disc:,.2f}", f"${total:,.2f}", pay, chan, rep, rating])
print(f"{OUT.name}: {len(rows):,} orders, {OUT.stat().st_size / 1e6:.1f} MB")
