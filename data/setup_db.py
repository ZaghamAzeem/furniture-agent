"""Build and populate the furniture store SQLite database.

Run once before starting the app:

    python data/setup_db.py

The generator is seeded so the dataset is reproducible, and sales are spread
across the last 12 months so time based questions ("last quarter", "this month")
return something meaningful.
"""

from __future__ import annotations

import random
import sqlite3
from datetime import date, timedelta
from pathlib import Path

DB_PATH = Path(__file__).resolve().parent / "furniture_store.db"
SEED = 20260823
TODAY = date(2026, 8, 28)

SCHEMA = """
DROP TABLE IF EXISTS sale_items;
DROP TABLE IF EXISTS sales;
DROP TABLE IF EXISTS customers;
DROP TABLE IF EXISTS inventory;

CREATE TABLE inventory (
    product_id    INTEGER PRIMARY KEY AUTOINCREMENT,
    sku           TEXT    NOT NULL UNIQUE,
    product_name  TEXT    NOT NULL,
    category      TEXT    NOT NULL,
    cost_price    REAL    NOT NULL,
    selling_price REAL    NOT NULL,
    current_stock INTEGER NOT NULL,
    minimum_stock INTEGER NOT NULL
);

CREATE TABLE customers (
    customer_id       INTEGER PRIMARY KEY AUTOINCREMENT,
    name              TEXT NOT NULL,
    phone             TEXT NOT NULL,
    email             TEXT NOT NULL,
    registration_date TEXT NOT NULL
);

CREATE TABLE sales (
    sale_id        INTEGER PRIMARY KEY AUTOINCREMENT,
    invoice_number TEXT    NOT NULL UNIQUE,
    customer_id    INTEGER NOT NULL,
    sale_date      TEXT    NOT NULL,
    total_amount   REAL    NOT NULL,
    payment_status TEXT    NOT NULL,
    FOREIGN KEY (customer_id) REFERENCES customers (customer_id)
);

CREATE TABLE sale_items (
    item_id    INTEGER PRIMARY KEY AUTOINCREMENT,
    sale_id    INTEGER NOT NULL,
    product_id INTEGER NOT NULL,
    quantity   INTEGER NOT NULL,
    unit_price REAL    NOT NULL,
    subtotal   REAL    NOT NULL,
    FOREIGN KEY (sale_id) REFERENCES sales (sale_id),
    FOREIGN KEY (product_id) REFERENCES inventory (product_id)
);

CREATE INDEX idx_sales_date ON sales (sale_date);
CREATE INDEX idx_sale_items_sale ON sale_items (sale_id);
CREATE INDEX idx_sale_items_product ON sale_items (product_id);
"""

# (product_name, category, cost_price) - selling price is derived from a margin.
PRODUCTS: list[tuple[str, str, float]] = [
    ("Aspen 3-Seater Fabric Sofa", "Sofas", 48000),
    ("Aspen 2-Seater Fabric Sofa", "Sofas", 36000),
    ("Milano L-Shaped Sectional", "Sofas", 82000),
    ("Verona Leather Recliner Sofa", "Sofas", 96000),
    ("Kyoto Low-Back Loveseat", "Sofas", 41000),
    ("Nordic Corner Sofa Bed", "Sofas", 68000),
    ("Chesterfield Velvet Sofa", "Sofas", 74000),
    ("Harbour Modular 4-Seater", "Sofas", 88000),
    ("Sierra King Bed with Storage", "Beds", 62000),
    ("Sierra Queen Bed with Storage", "Beds", 54000),
    ("Oakwood Platform King Bed", "Beds", 47000),
    ("Rustic Sheesham Double Bed", "Beds", 58000),
    ("Nova Upholstered Queen Bed", "Beds", 51000),
    ("Bunk Bed with Ladder", "Beds", 39000),
    ("Single Divan Bed", "Beds", 21000),
    ("Canopy Four Poster Bed", "Beds", 92000),
    ("Rivera 6-Seater Dining Table", "Tables", 56000),
    ("Rivera 4-Seater Dining Table", "Tables", 38000),
    ("Marble Top 8-Seater Dining Table", "Tables", 118000),
    ("Glass Top Coffee Table", "Tables", 14500),
    ("Solid Oak Console Table", "Tables", 23000),
    ("Nested Side Table Set", "Tables", 11800),
    ("Compact Study Desk", "Tables", 17500),
    ("Executive Office Table", "Tables", 64000),
    ("Foldable Laptop Table", "Tables", 4200),
    ("Ergonomic Mesh Office Chair", "Chairs", 16800),
    ("Executive Leather Chair", "Chairs", 27500),
    ("Windsor Dining Chair", "Chairs", 6400),
    ("Velvet Accent Armchair", "Chairs", 21000),
    ("Rattan Lounge Chair", "Chairs", 15200),
    ("Wooden Rocking Chair", "Chairs", 18400),
    ("Bar Stool with Footrest", "Chairs", 7800),
    ("Kids Study Chair", "Chairs", 4900),
    ("Aurora 3-Door Wardrobe", "Wardrobes", 71000),
    ("Aurora 2-Door Wardrobe", "Wardrobes", 52000),
    ("Sliding Mirror Wardrobe", "Wardrobes", 89000),
    ("Walk-In Modular Wardrobe", "Wardrobes", 135000),
    ("Single Door Steel Almirah", "Wardrobes", 28000),
    ("Kids Wardrobe with Drawers", "Wardrobes", 34000),
    ("Corner Wardrobe Unit", "Wardrobes", 46000),
    ("TV Media Cabinet 60 inch", "Cabinets", 32000),
    ("Kitchen Crockery Cabinet", "Cabinets", 41000),
    ("Shoe Rack Cabinet 4-Tier", "Cabinets", 12600),
    ("Bathroom Vanity Cabinet", "Cabinets", 19500),
    ("Bedside Drawer Cabinet", "Cabinets", 8900),
    ("Office Filing Cabinet", "Cabinets", 24500),
    ("Display Showcase Cabinet", "Cabinets", 37000),
    ("Sideboard Buffet Cabinet", "Cabinets", 44000),
    ("Wall Mounted Storage Cabinet", "Cabinets", 15800),
    ("Bar Cabinet with Wine Rack", "Cabinets", 39500),
]

CATEGORY_PREFIX = {
    "Sofas": "SOF",
    "Beds": "BED",
    "Tables": "TBL",
    "Chairs": "CHR",
    "Wardrobes": "WRD",
    "Cabinets": "CAB",
}

FIRST_NAMES = [
    "Ahmed", "Bilal", "Fatima", "Hina", "Imran", "Sara", "Usman", "Ayesha",
    "Kamran", "Nida", "Omar", "Rabia", "Salman", "Zainab", "Faisal", "Maryam",
    "Tariq", "Sana", "Adnan", "Komal", "Hassan", "Iqra", "Junaid", "Mehwish",
    "Noman", "Sadia", "Waqar", "Amna", "Danish", "Laiba",
]

LAST_NAMES = [
    "Khan", "Ali", "Sheikh", "Malik", "Qureshi", "Raza", "Iqbal", "Butt",
    "Chaudhry", "Farooq", "Hussain", "Javed", "Mirza", "Nawaz", "Siddiqui",
]

PAYMENT_STATUSES = ["Paid", "Paid", "Paid", "Paid", "Partial", "Pending"]


def build_inventory(rng: random.Random) -> list[tuple]:
    rows = []
    counters: dict[str, int] = {}
    for name, category, cost in PRODUCTS:
        prefix = CATEGORY_PREFIX[category]
        counters[prefix] = counters.get(prefix, 0) + 1
        sku = f"{prefix}-{counters[prefix]:03d}"

        # Retail margin sits between 28% and 62% depending on the item.
        margin = rng.uniform(0.28, 0.62)
        selling = round(cost * (1 + margin), -2)

        # Bulky, expensive pieces are stocked more thinly than accessories,
        # and a few items are deliberately left below their reorder point.
        if cost > 70000:
            stock = rng.randint(0, 9)
            minimum = rng.randint(2, 4)
        elif cost > 30000:
            stock = rng.randint(2, 22)
            minimum = rng.randint(4, 8)
        else:
            stock = rng.randint(5, 60)
            minimum = rng.randint(8, 15)

        rows.append((sku, name, category, float(cost), float(selling), stock, minimum))
    return rows


def build_customers(rng: random.Random, count: int = 60) -> list[tuple]:
    rows = []
    used_emails: set[str] = set()
    for _ in range(count):
        first = rng.choice(FIRST_NAMES)
        last = rng.choice(LAST_NAMES)
        name = f"{first} {last}"

        base_email = f"{first.lower()}.{last.lower()}"
        email = f"{base_email}@example.com"
        suffix = 1
        while email in used_emails:
            suffix += 1
            email = f"{base_email}{suffix}@example.com"
        used_emails.add(email)

        phone = f"03{rng.randint(0, 4)}{rng.randint(0, 9)}-{rng.randint(1000000, 9999999)}"
        registered = TODAY - timedelta(days=rng.randint(20, 900))
        rows.append((name, phone, email, registered.isoformat()))
    return rows


def build_sales(
    rng: random.Random,
    inventory: list[tuple],
    customer_count: int,
    sale_count: int = 180,
) -> tuple[list[tuple], list[tuple]]:
    """Generate invoices and their line items, keeping invoice totals consistent."""
    sales: list[tuple] = []
    items: list[tuple] = []

    # Smaller pieces move more often than sofas, beds and wardrobes.
    weights = [
        4 if row[2] in ("Chairs", "Cabinets", "Tables") else 2 for row in inventory
    ]
    indices = list(range(len(inventory)))

    for sale_id in range(1, sale_count + 1):
        sale_date = TODAY - timedelta(days=rng.randint(0, 364))
        customer_id = rng.randint(1, customer_count)
        invoice_number = f"INV-{sale_date.year}-{sale_id:04d}"

        line_count = rng.choices([1, 2, 3, 4], weights=[45, 32, 16, 7])[0]
        chosen: list[int] = []
        while len(chosen) < line_count:
            pick = rng.choices(indices, weights=weights)[0]
            if pick not in chosen:
                chosen.append(pick)

        total = 0.0
        for product_index in chosen:
            product = inventory[product_index]
            unit_price = product[4]

            # Occasional walk-in discount, capped at 10%.
            if rng.random() < 0.25:
                unit_price = round(unit_price * (1 - rng.uniform(0.02, 0.10)), 2)

            quantity = rng.choices([1, 2, 4, 6], weights=[70, 18, 8, 4])[0]
            subtotal = round(unit_price * quantity, 2)
            total += subtotal
            items.append((sale_id, product_index + 1, quantity, unit_price, subtotal))

        status = rng.choice(PAYMENT_STATUSES)
        sales.append(
            (invoice_number, customer_id, sale_date.isoformat(), round(total, 2), status)
        )

    return sales, items


def main() -> None:
    rng = random.Random(SEED)
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)

    inventory = build_inventory(rng)
    customers = build_customers(rng)
    sales, sale_items = build_sales(rng, inventory, customer_count=len(customers))

    connection = sqlite3.connect(DB_PATH)
    try:
        connection.executescript(SCHEMA)
        connection.executemany(
            "INSERT INTO inventory (sku, product_name, category, cost_price, "
            "selling_price, current_stock, minimum_stock) VALUES (?, ?, ?, ?, ?, ?, ?)",
            inventory,
        )
        connection.executemany(
            "INSERT INTO customers (name, phone, email, registration_date) "
            "VALUES (?, ?, ?, ?)",
            customers,
        )
        connection.executemany(
            "INSERT INTO sales (invoice_number, customer_id, sale_date, total_amount, "
            "payment_status) VALUES (?, ?, ?, ?, ?)",
            sales,
        )
        connection.executemany(
            "INSERT INTO sale_items (sale_id, product_id, quantity, unit_price, subtotal) "
            "VALUES (?, ?, ?, ?, ?)",
            sale_items,
        )
        connection.commit()
    finally:
        connection.close()

    print(f"Database written to {DB_PATH}")
    print(f"  inventory:  {len(inventory)} rows")
    print(f"  customers:  {len(customers)} rows")
    print(f"  sales:      {len(sales)} rows")
    print(f"  sale_items: {len(sale_items)} rows")


if __name__ == "__main__":
    main()
