#!/usr/bin/env python3
"""Tiny SQLite migration runner for PhoneBot (Step 0-16).

Reads call_agent/migrations/*.sql in filename order, applies each once,
records it in schema_migrations. Tolerates 'duplicate column name' on ALTER.
Read-only safe: only touches the target DB. `python migrate.py [db_path]`.
"""
import os
import sys
import sqlite3

HERE = os.path.dirname(os.path.abspath(__file__))
MIGRATIONS_DIR = os.path.join(HERE, "migrations")
DEFAULT_DB = os.getenv("DATABASE_PATH", os.getenv("DB_PATH", os.path.join(HERE, "phone_agent.db")))


def apply(db_path: str = DEFAULT_DB) -> list:
    con = sqlite3.connect(db_path, timeout=5.0)
    con.execute("PRAGMA journal_mode=WAL")
    con.execute("PRAGMA foreign_keys=ON")
    con.execute("CREATE TABLE IF NOT EXISTS schema_migrations (filename TEXT PRIMARY KEY, executed_at TEXT DEFAULT CURRENT_TIMESTAMP)")
    applied = {r[0] for r in con.execute("SELECT filename FROM schema_migrations").fetchall()}
    # ensure canonical PhoneBot base schema exists first (models.init_db)
    try:
        con.close()
        import models  # noqa
        models.DB_PATH = db_path
        models.init_db()
        con = sqlite3.connect(db_path, timeout=5.0)
        con.execute("PRAGMA journal_mode=WAL")
        con.execute("PRAGMA foreign_keys=ON")
    except Exception:
        con = sqlite3.connect(db_path, timeout=5.0)
    done = []
    if os.path.isdir(MIGRATIONS_DIR):
        for fn in sorted(os.listdir(MIGRATIONS_DIR)):
            if not fn.endswith(".sql") or fn in applied:
                continue
            with open(os.path.join(MIGRATIONS_DIR, fn), "r", encoding="utf-8") as f:
                sql = f.read()
            try:
                con.executescript(sql)
            except sqlite3.OperationalError as e:
                if "duplicate column name" in str(e).lower():
                    # re-run statement-by-statement ignoring duplicate columns
                    for stmt in [s.strip() for s in sql.split(";") if s.strip()]:
                        try:
                            con.execute(stmt)
                        except sqlite3.OperationalError as e2:
                            if "duplicate column name" not in str(e2).lower():
                                raise
                else:
                    raise
            con.execute("INSERT OR IGNORE INTO schema_migrations(filename) VALUES (?)", (fn,))
            done.append(fn)
    con.commit()
    con.close()
    return done


if __name__ == "__main__":
    target = sys.argv[1] if len(sys.argv) > 1 else DEFAULT_DB
    applied = apply(target)
    print("applied:", applied)
