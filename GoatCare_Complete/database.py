"""
database.py
-----------
Everything related to the SQLite database lives here:
  * where the database file is stored
  * how routes get a connection (get_db / close_db)
  * the table definitions (SCHEMA)
  * init_db(), which creates the tables automatically

Run "python database.py" to create the database without starting the website.
"""

import os
import sqlite3

from dotenv import load_dotenv
load_dotenv()
from flask import g

# Absolute path of the project folder, so it works no matter where you run it from
BASE_DIR = os.path.abspath(os.path.dirname(__file__))
DATABASE_PATH = os.environ.get("GOATCARE_DATABASE", os.path.join(BASE_DIR, "instance", "goatcare.db"))


# ----------------------------------------------------------------------
# Table definitions
# Every table that stores user data has a user_id column, so each farmer
# can only ever see their own records.
# ----------------------------------------------------------------------
SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    username      TEXT NOT NULL UNIQUE,
    email         TEXT NOT NULL UNIQUE,
    password_hash TEXT NOT NULL,
    full_name     TEXT NOT NULL,
    farm_name     TEXT,
    created_at    TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS goats (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id        INTEGER NOT NULL,
    goat_code      TEXT NOT NULL,              -- e.g. G-0001 (generated automatically)
    name           TEXT NOT NULL,
    breed          TEXT NOT NULL,
    gender         TEXT NOT NULL CHECK (gender IN ('Male', 'Female')),
    date_of_birth  TEXT,
    weight         REAL,
    color          TEXT,
    purchase_date  TEXT,
    purchase_price REAL,
    health_status  TEXT DEFAULT 'Healthy',
    notes          TEXT,
    created_at     TEXT NOT NULL DEFAULT (datetime('now')),
    FOREIGN KEY (user_id) REFERENCES users (id) ON DELETE CASCADE,
    UNIQUE (user_id, goat_code)
);

CREATE TABLE IF NOT EXISTS deworming_records (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id        INTEGER NOT NULL,
    goat_id        INTEGER NOT NULL,
    medicine_name  TEXT NOT NULL,
    treatment_date TEXT NOT NULL,
    dosage         TEXT,
    next_due_date  TEXT,
    veterinarian   TEXT,
    notes          TEXT,
    completed      INTEGER NOT NULL DEFAULT 0,  -- 1 = marked as completed
    created_at     TEXT NOT NULL DEFAULT (datetime('now')),
    FOREIGN KEY (user_id) REFERENCES users (id) ON DELETE CASCADE,
    FOREIGN KEY (goat_id) REFERENCES goats (id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS vaccination_records (
    id               INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id          INTEGER NOT NULL,
    goat_id          INTEGER NOT NULL,
    vaccine_name     TEXT NOT NULL,
    vaccination_date TEXT NOT NULL,
    next_due_date    TEXT,
    batch_number     TEXT,
    veterinarian     TEXT,
    notes            TEXT,
    completed        INTEGER NOT NULL DEFAULT 0,
    created_at       TEXT NOT NULL DEFAULT (datetime('now')),
    FOREIGN KEY (user_id) REFERENCES users (id) ON DELETE CASCADE,
    FOREIGN KEY (goat_id) REFERENCES goats (id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS invoices (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id        INTEGER NOT NULL,
    invoice_number TEXT NOT NULL,              -- e.g. INV-0001 (generated automatically)
    customer_name  TEXT NOT NULL,
    contact_number TEXT,
    invoice_date   TEXT NOT NULL,
    subtotal       REAL NOT NULL DEFAULT 0,
    discount       REAL NOT NULL DEFAULT 0,
    gst_percent    REAL NOT NULL DEFAULT 0,
    gst_amount     REAL NOT NULL DEFAULT 0,
    grand_total    REAL NOT NULL DEFAULT 0,
    payment_status TEXT NOT NULL DEFAULT 'Unpaid'
                   CHECK (payment_status IN ('Paid', 'Unpaid', 'Partially Paid')),
    payment_method TEXT,
    notes          TEXT,
    amount_paid    REAL NOT NULL DEFAULT 0,
    updated_at     TEXT,
    created_at     TEXT NOT NULL DEFAULT (datetime('now')),
    FOREIGN KEY (user_id) REFERENCES users (id) ON DELETE CASCADE,
    UNIQUE (user_id, invoice_number)
);

CREATE TABLE IF NOT EXISTS invoice_items (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    invoice_id  INTEGER NOT NULL,
    description TEXT NOT NULL,
    quantity    REAL NOT NULL,
    unit_price  REAL NOT NULL,
    line_total  REAL NOT NULL,
    FOREIGN KEY (invoice_id) REFERENCES invoices (id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS user_settings (
    user_id       INTEGER PRIMARY KEY,
    farm_name     TEXT,
    owner_name    TEXT,
    contact_number TEXT,
    email         TEXT,
    address       TEXT,
    gst_enabled   INTEGER NOT NULL DEFAULT 0,
    gst_percent   REAL NOT NULL DEFAULT 0,
    currency      TEXT NOT NULL DEFAULT 'INR',
    FOREIGN KEY (user_id) REFERENCES users (id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS notifications (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id    INTEGER NOT NULL,
    goat_id    INTEGER,
    record_type TEXT,                          -- 'deworming' or 'vaccination'
    record_id  INTEGER,
    message    TEXT NOT NULL,
    level      TEXT NOT NULL DEFAULT 'info',   -- 'info', 'warning' or 'danger'
    is_read    INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL DEFAULT (datetime('now')),
    FOREIGN KEY (user_id) REFERENCES users (id) ON DELETE CASCADE,
    FOREIGN KEY (goat_id) REFERENCES goats (id) ON DELETE CASCADE
);

-- Indexes make lookups by user faster
CREATE INDEX IF NOT EXISTS idx_goats_user        ON goats (user_id);
CREATE INDEX IF NOT EXISTS idx_deworming_user    ON deworming_records (user_id);
CREATE INDEX IF NOT EXISTS idx_vaccination_user  ON vaccination_records (user_id);
CREATE INDEX IF NOT EXISTS idx_invoices_user     ON invoices (user_id);
CREATE INDEX IF NOT EXISTS idx_notifications_user ON notifications (user_id);
"""


def get_db():
    """Return the database connection for the current request.

    Flask's "g" object lives for one request, so we open the connection
    once and reuse it until the request ends.
    """
    if "db" not in g:
        g.db = sqlite3.connect(DATABASE_PATH)
        g.db.row_factory = sqlite3.Row          # lets us use row["column_name"]
        g.db.execute("PRAGMA foreign_keys = ON")  # SQLite ignores foreign keys unless enabled
    return g.db


def close_db(error=None):
    """Close the connection at the end of the request (registered in app.py)."""
    db = g.pop("db", None)
    if db is not None:
        db.close()


def init_db():
    """Create the instance folder and all tables if they do not exist yet."""
    db_dir = os.path.dirname(DATABASE_PATH)
    if db_dir:
        os.makedirs(db_dir, exist_ok=True)
    connection = sqlite3.connect(DATABASE_PATH)
    connection.executescript(SCHEMA)
    connection.commit()
    connection.close()


# Allows:  python database.py
if __name__ == "__main__":
    init_db()
    print(f"Database ready at: {DATABASE_PATH}")
