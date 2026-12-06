"""Хранение каталога пилота, отзывов и переходов с ценников."""

from contextlib import contextmanager
from datetime import datetime
import json
import os
from pathlib import Path
import sqlite3

from catalog_data import FARM, SHOP, PRODUCTS, PROFILES

DEFAULT_DB = Path(__file__).resolve().parent / "data" / "yasno.sqlite3"

SCHEMA = """
CREATE TABLE IF NOT EXISTS profiles (
    mode TEXT PRIMARY KEY, name TEXT NOT NULL, location TEXT NOT NULL, about TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS products (
    id TEXT PRIMARY KEY, mode TEXT NOT NULL REFERENCES profiles(mode),
    name TEXT NOT NULL, ingredients TEXT NOT NULL DEFAULT '',
    allergens TEXT NOT NULL DEFAULT '', nutrition TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS reviews (
    id INTEGER PRIMARY KEY, product_id TEXT NOT NULL REFERENCES products(id),
    author TEXT NOT NULL, rating INTEGER NOT NULL CHECK(rating BETWEEN 1 AND 5),
    body TEXT NOT NULL, created_at TEXT NOT NULL, demo INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS reviews_product ON reviews(product_id, id);
CREATE TABLE IF NOT EXISTS pilot_catalog (
    product_id TEXT PRIMARY KEY REFERENCES products(id), position INTEGER NOT NULL UNIQUE
);
CREATE TABLE IF NOT EXISTS product_batches (
    id TEXT PRIMARY KEY, product_id TEXT NOT NULL REFERENCES pilot_catalog(product_id),
    made TEXT NOT NULL, expires TEXT CHECK(expires IS NULL OR expires >= made)
);
CREATE INDEX IF NOT EXISTS product_batches_sort ON product_batches(product_id, made);
CREATE TABLE IF NOT EXISTS price_tag_visits (
    session_id TEXT NOT NULL, product_id TEXT NOT NULL REFERENCES pilot_catalog(product_id),
    visit_day TEXT NOT NULL, source TEXT NOT NULL REFERENCES profiles(mode),
    PRIMARY KEY (session_id, product_id, visit_day, source)
);
CREATE INDEX IF NOT EXISTS price_tag_visits_day ON price_tag_visits(visit_day, product_id);
CREATE TABLE IF NOT EXISTS pilot_requests (
    id INTEGER PRIMARY KEY, team TEXT NOT NULL, contact TEXT NOT NULL,
    mode TEXT NOT NULL REFERENCES profiles(mode), volume TEXT NOT NULL, created_at TEXT NOT NULL
);
"""


@contextmanager
def database():
    path = Path(os.environ.get("YASNO_DATABASE", DEFAULT_DB)).expanduser()
    path.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(path, timeout=10)
    connection.row_factory = sqlite3.Row
    try:
        connection.execute("PRAGMA foreign_keys = ON")
        with connection:
            yield connection
    finally:
        connection.close()


def initialize():
    with database() as connection:
        if connection.execute("PRAGMA user_version").fetchone()[0] >= 1:
            return

        connection.executescript(SCHEMA)
        connection.execute("BEGIN IMMEDIATE")
        if connection.execute("PRAGMA user_version").fetchone()[0] >= 1:
            return

        connection.executemany(
            "INSERT OR IGNORE INTO profiles VALUES (?, ?, ?, ?)",
            [(mode, *profile) for mode, profile in PROFILES.items()],
        )
        connection.execute("UPDATE profiles SET location=? WHERE mode=? AND location='Пермский край'", (PROFILES[FARM][1], FARM))
        connection.execute(
            "UPDATE profiles SET name=?, about=? WHERE mode=? AND name='Лавка №1'",
            (PROFILES[SHOP][0], PROFILES[SHOP][2], SHOP),
        )
        for position, product in enumerate(PRODUCTS):
            connection.execute(
                """INSERT INTO products(id, mode, name, ingredients, allergens, nutrition) VALUES (?, ?, ?, ?, ?, ?)
                ON CONFLICT(id) DO UPDATE SET name=excluded.name, ingredients=excluded.ingredients,
                allergens=excluded.allergens, nutrition=excluded.nutrition""",
                (product.id, FARM, product.name, json.dumps(product.ingredients, ensure_ascii=False), product.allergens, product.nutrition),
            )
            connection.execute("INSERT INTO pilot_catalog VALUES (?, ?)", (product.id, position))
            connection.execute(
                "INSERT INTO product_batches VALUES (?, ?, ?, ?)",
                (product.batch, product.id, "2026-10-16", product.expires),
            )
        legacy = {
            row["name"] for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type='table' AND name IN ('batches', 'qr_visits')"
            )
        }
        if "batches" in legacy:
            connection.execute(
                """INSERT OR IGNORE INTO product_batches
                SELECT b.id, b.product_id, b.made, b.expires
                FROM batches b JOIN pilot_catalog c ON c.product_id=b.product_id
                WHERE b.id NOT IN ('261016-01', '261018-01', '261012-01', '261015-01', '261017-01')"""
            )
        if "qr_visits" in legacy:
            connection.execute(
                """INSERT OR IGNORE INTO price_tag_visits
                SELECT q.session_id, q.product_id, q.visit_day, p.mode
                FROM qr_visits q JOIN pilot_catalog c ON c.product_id=q.product_id
                JOIN products p ON p.id=q.product_id"""
            )
        connection.execute("PRAGMA user_version = 1")


def rows(sql, parameters=()):
    with database() as connection:
        return connection.execute(sql, parameters).fetchall()


def write(sql, parameters):
    with database() as connection:
        return connection.execute(sql, parameters).lastrowid


def profile(mode):
    return rows("SELECT * FROM profiles WHERE mode = ?", (mode,))[0]


def products():
    return rows(
        """SELECT p.* FROM products p JOIN pilot_catalog c ON p.id=c.product_id ORDER BY c.position"""
    )


def batches_for(product_id=None):
    scoped = " WHERE p.id = ?" if product_id else ""
    return rows(
        """SELECT b.*, p.name FROM product_batches b JOIN products p ON p.id=b.product_id"""
        + scoped + " ORDER BY b.made DESC, b.rowid DESC",
        (product_id,) if product_id else (),
    )


def reviews_for(product_id=None):
    scoped = " AND p.id = ?" if product_id else ""
    return rows(
        """SELECT r.*, p.name FROM reviews r JOIN products p ON p.id=r.product_id
        JOIN pilot_catalog c ON c.product_id=p.id WHERE r.demo=0"""
        + scoped + " ORDER BY r.id DESC",
        (product_id,) if product_id else (),
    )


def qr_activity(mode, first_day, last_day):
    scope = " AND source = ?" if mode == SHOP else ""
    parameters = (first_day.isoformat(), last_day.isoformat())
    return rows(
        """SELECT product_id, visit_day, COUNT(DISTINCT session_id) AS visits
        FROM price_tag_visits WHERE visit_day BETWEEN ? AND ?"""
        + scope + " GROUP BY product_id, visit_day",
        (*parameters, SHOP) if mode == SHOP else parameters,
    )


def record_qr_visit(session_id, product_id, visit_day, mode):
    write(
        "INSERT OR IGNORE INTO price_tag_visits VALUES (?, ?, ?, ?)",
        (session_id, product_id, visit_day.isoformat(), mode),
    )


def now():
    return datetime.now().astimezone().isoformat(timespec="seconds")
