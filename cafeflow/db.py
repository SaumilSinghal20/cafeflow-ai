"""One SQLite connection per request, stored on flask.g.

Raw sqlite3 (not an ORM) by design — see FLASK_BACKEND.md for the defence.
WAL + busy_timeout make concurrent kitchen/order writes safe at cafe scale.
"""
import os
import sqlite3

from flask import current_app, g


def get_db():
    if "db" not in g:
        path = current_app.config["DB_PATH"]
        os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
        conn = sqlite3.connect(path)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        conn.execute("PRAGMA journal_mode = WAL")
        conn.execute("PRAGMA busy_timeout = 5000")
        g.db = conn
    return g.db


def close_db(exc=None):
    conn = g.pop("db", None)
    if conn is not None:
        conn.close()
