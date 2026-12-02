"""
Local SQLite data store used as an automatic fallback when Supabase
credentials are missing or unreachable.

It exposes the small subset of the supabase-py table API the routers use
(.table().select().eq().ilike().insert().update().delete().execute()),
so the same router code runs unchanged against Supabase or SQLite.

The SQLite file lives at backend/cotton_bombs.db.
"""

import os
import sqlite3
import threading
from datetime import datetime

DB_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "cotton_bombs.db")

_LOCK = threading.Lock()

_SCHEMA = """
CREATE TABLE IF NOT EXISTS products (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    slug TEXT NOT NULL UNIQUE,
    description TEXT NOT NULL,
    price REAL NOT NULL,
    image_url TEXT NOT NULL,
    badge TEXT,
    is_sold_out INTEGER NOT NULL DEFAULT 0,
    flavor TEXT,
    pack_size TEXT,
    ingredients TEXT,
    calories INTEGER,
    total_sugars TEXT
);

CREATE TABLE IF NOT EXISTS deals (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    title TEXT NOT NULL,
    description TEXT NOT NULL,
    discount_pct INTEGER,
    image_url TEXT NOT NULL,
    price REAL NOT NULL,
    is_sold_out INTEGER NOT NULL DEFAULT 0,
    ends_at TEXT
);

CREATE TABLE IF NOT EXISTS cart_items (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id TEXT NOT NULL,
    product_id INTEGER NOT NULL,
    quantity INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL DEFAULT (datetime('now')),
    UNIQUE (session_id, product_id)
);

CREATE TABLE IF NOT EXISTS orders (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id TEXT NOT NULL,
    customer_name TEXT NOT NULL,
    email TEXT NOT NULL,
    shipping_address TEXT NOT NULL,
    total REAL NOT NULL DEFAULT 0,
    status TEXT NOT NULL DEFAULT 'processing',
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS order_items (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    order_id INTEGER NOT NULL REFERENCES orders(id) ON DELETE CASCADE,
    product_id INTEGER NOT NULL REFERENCES products(id),
    quantity INTEGER NOT NULL DEFAULT 1,
    unit_price REAL NOT NULL DEFAULT 0
);
"""

# Columns stored as SQLite INTEGER that must come back as Python bools
# so JSON responses match the Supabase API.
_BOOL_COLUMNS = {"is_sold_out"}


def _conn():
    conn = sqlite3.connect(DB_PATH, timeout=30)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def init_db():
    """Create tables if they do not exist yet."""
    with _LOCK:
        conn = _conn()
        try:
            conn.executescript(_SCHEMA)
            conn.commit()
        finally:
            conn.close()


def _to_db_value(value):
    if isinstance(value, bool):
        return 1 if value else 0
    if isinstance(value, datetime):
        return value.isoformat()
    return value


def _row_to_dict(row):
    d = dict(row)
    for key, value in d.items():
        if key in _BOOL_COLUMNS and value is not None:
            d[key] = bool(value)
    return d


class _TableQuery:
    """Mimics the supabase-py fluent query builder for a single table."""

    def __init__(self, table_name):
        self._table = table_name
        self._filters = []          # list of (sql_fragment, params)
        self._columns = "*"
        self._values = None        # dict for insert / update
        self._order = None
        self._limit = None
        self._mode = "select"

    # ── select / insert / update / delete entry points ──────────────
    def select(self, columns="*"):
        self._columns = columns
        self._mode = "select"
        return self

    def insert(self, values):
        self._values = values
        self._mode = "insert"
        return self

    def update(self, values):
        self._values = values
        self._mode = "update"
        return self

    def delete(self):
        self._mode = "delete"
        return self

    # ── filters ─────────────────────────────────────────────────────
    def eq(self, column, value):
        self._filters.append((f'"{column}" = ?', (_to_db_value(value),)))
        return self

    def neq(self, column, value):
        self._filters.append((f'"{column}" != ?', (_to_db_value(value),)))
        return self

    def gt(self, column, value):
        self._filters.append((f'"{column}" > ?', (_to_db_value(value),)))
        return self

    def lt(self, column, value):
        self._filters.append((f'"{column}" < ?', (_to_db_value(value),)))
        return self

    def ilike(self, column, pattern):
        self._filters.append((f'LOWER("{column}") LIKE LOWER(?)', (pattern,)))
        return self

    def order(self, column, desc=False):
        self._order = f'"{column}" ' + ("DESC" if desc else "ASC")
        return self

    def limit(self, count):
        self._limit = count
        return self

    # ── execution ───────────────────────────────────────────────────
    def execute(self):
        with _LOCK:
            conn = _conn()
            try:
                where, params = self._where_clause()

                if self._mode == "select":
                    sql = f'SELECT {self._columns} FROM "{self._table}"'
                    if where:
                        sql += f" WHERE {where}"
                    if self._order:
                        sql += f" ORDER BY {self._order}"
                    if self._limit is not None:
                        sql += f" LIMIT {int(self._limit)}"
                    rows = conn.execute(sql, params).fetchall()
                    return _Response([_row_to_dict(r) for r in rows])

                if self._mode == "insert":
                    cols = list(self._values.keys())
                    col_sql = ", ".join(f'"{c}"' for c in cols)
                    placeholders = ", ".join("?" for _ in cols)
                    sql = (
                        f'INSERT INTO "{self._table}" ({col_sql}) '
                        f"VALUES ({placeholders})"
                    )
                    values = [_to_db_value(self._values[c]) for c in cols]
                    cur = conn.execute(sql, values)
                    new_id = cur.lastrowid
                    conn.commit()
                    rows = conn.execute(
                        f'SELECT * FROM "{self._table}" WHERE id = ?', (new_id,)
                    ).fetchall()
                    return _Response([_row_to_dict(r) for r in rows])

                if self._mode == "update":
                    if not where:
                        raise ValueError("Refusing to UPDATE without a WHERE clause")
                    sets = ", ".join(f'"{c}" = ?' for c in self._values.keys())
                    sql = f'UPDATE "{self._table}" SET {sets} WHERE {where}'
                    values = [
                        _to_db_value(v) for v in self._values.values()
                    ] + list(params)
                    conn.execute(sql, values)
                    conn.commit()
                    rows = self._reselect(conn)
                    return _Response([_row_to_dict(r) for r in rows])

                if self._mode == "delete":
                    if not where:
                        raise ValueError("Refusing to DELETE without a WHERE clause")
                    sql = f'DELETE FROM "{self._table}" WHERE {where}'
                    conn.execute(sql, params)
                    conn.commit()
                    return _Response([])

                raise ValueError(f"Unknown mode {self._mode!r}")
            finally:
                conn.close()

    def _where_clause(self):
        if not self._filters:
            return "", []
        where = " AND ".join(fragment for fragment, _ in self._filters)
        params = [p for _, pair in self._filters for p in pair]
        return where, params

    def _reselect(self, conn):
        """After an UPDATE, return the rows that matched the filters."""
        where, params = self._where_clause()
        if not where:
            return []
        return conn.execute(
            f'SELECT * FROM "{self._table}" WHERE {where}', params
        ).fetchall()


class _Response:
    """Mimics supabase-py's APIResponse (.data attribute)."""

    def __init__(self, data):
        self.data = data


class LocalClient:
    """Drop-in replacement for the supabase Client used by this app."""

    def table(self, name):
        return _TableQuery(name)
