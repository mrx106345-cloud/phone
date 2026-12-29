#!/usr/bin/env python3
"""
SQLite database models and CRUD operations for the AI Phone Agent.
"""
import os
import sqlite3
import json
import logging
from datetime import datetime
from contextlib import contextmanager

logger = logging.getLogger(__name__)

# Allow overriding DB path via env; frozen builds use %LOCALAPPDATA% via paths.db_path()
import paths
DB_PATH = paths.db_path()
# If DATABASE_URL is postgres, we still use SQLite for now but log warning
# Future: add asyncpg support. Keeping SQLite with WAL for simplicity + persistence.
if os.getenv("DATABASE_URL", "").startswith("postgres"):
    logger.warning("DATABASE_URL postgres detected but app uses SQLite. Set DATABASE_PATH for SQLite or implement Postgres adapter.")


def get_db():
    # Sub-1s: short timeout + busy_timeout, memory temp, mmap for fast reads
    conn = sqlite3.connect(DB_PATH, timeout=5.0, check_same_thread=False, isolation_level=None)
    conn.row_factory = sqlite3.Row
    try:
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA foreign_keys=ON")
        conn.execute("PRAGMA busy_timeout=5000")
        conn.execute("PRAGMA synchronous=NORMAL")
        conn.execute("PRAGMA cache_size=-64000")
        conn.execute("PRAGMA temp_store=MEMORY")
        conn.execute("PRAGMA mmap_size=268435456")  # 256MB mmap for low latency reads
    except Exception:
        pass
    return conn


@contextmanager
def db_session():
    conn = get_db()
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def init_db():
    with db_session() as conn:
        conn.executescript("""
            CREATE TABLE IF NOT EXISTS calls (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                call_sid TEXT UNIQUE,
                phone TEXT NOT NULL,
                direction TEXT NOT NULL DEFAULT 'inbound',
                status TEXT NOT NULL DEFAULT 'active',
                transcript TEXT DEFAULT '[]',
                escalated INTEGER DEFAULT 0,
                escalation_reason TEXT,
                duration_seconds INTEGER DEFAULT 0,
                started_at DATETIME DEFAULT CURRENT_TIMESTAMP,
                ended_at DATETIME
            );

            CREATE TABLE IF NOT EXISTS jobs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                phone TEXT NOT NULL,
                type TEXT NOT NULL DEFAULT 'call',
                status TEXT NOT NULL DEFAULT 'pending',
                message TEXT,
                purpose TEXT DEFAULT 'outreach',
                scheduled_for DATETIME,
                retry_count INTEGER DEFAULT 0,
                max_retries INTEGER DEFAULT 3,
                last_error TEXT,
                call_sid TEXT,
                sms_sid TEXT,
                ai_transcript TEXT,
                created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
                updated_at DATETIME DEFAULT CURRENT_TIMESTAMP
            );

            CREATE TABLE IF NOT EXISTS contacts (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                phone TEXT NOT NULL,
                name TEXT,
                list_name TEXT,
                metadata TEXT,
                created_at DATETIME DEFAULT CURRENT_TIMESTAMP
            );

            CREATE INDEX IF NOT EXISTS idx_calls_phone ON calls(phone);
            CREATE INDEX IF NOT EXISTS idx_calls_status ON calls(status);
            CREATE INDEX IF NOT EXISTS idx_calls_direction ON calls(direction);
            CREATE INDEX IF NOT EXISTS idx_calls_started ON calls(started_at);
            CREATE INDEX IF NOT EXISTS idx_jobs_status ON jobs(status);
            CREATE INDEX IF NOT EXISTS idx_jobs_type ON jobs(type);
            CREATE INDEX IF NOT EXISTS idx_jobs_call_sid ON jobs(call_sid);
            CREATE INDEX IF NOT EXISTS idx_jobs_created ON jobs(created_at);
            CREATE INDEX IF NOT EXISTS idx_contacts_list ON contacts(list_name);

            CREATE TABLE IF NOT EXISTS kill_switches (
                name TEXT PRIMARY KEY,
                enabled INTEGER NOT NULL DEFAULT 0,
                updated_at DATETIME DEFAULT CURRENT_TIMESTAMP
            );
            -- Seed defaults if not exists
            INSERT OR IGNORE INTO kill_switches (name, enabled) VALUES ('main', 0);
            INSERT OR IGNORE INTO kill_switches (name, enabled) VALUES ('inbound', 0);
            INSERT OR IGNORE INTO kill_switches (name, enabled) VALUES ('outbound', 0);

            CREATE TABLE IF NOT EXISTS customers (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                business_name TEXT NOT NULL,
                business_type TEXT DEFAULT 'general business',
                business_services TEXT DEFAULT 'customer support',
                business_faq TEXT DEFAULT '',
                business_hours_start INTEGER DEFAULT 0,
                business_hours_end INTEGER DEFAULT 23,
                twilio_phone_number TEXT UNIQUE,
                voice TEXT DEFAULT 'en_US-amy-medium',
                active INTEGER DEFAULT 1,
                created_at DATETIME DEFAULT CURRENT_TIMESTAMP
            );
            CREATE INDEX IF NOT EXISTS idx_customers_phone ON customers(twilio_phone_number);
        """)
        # Add customer_id columns for existing DBs (idempotent)
        for ddl in [
            "ALTER TABLE calls ADD COLUMN customer_id INTEGER REFERENCES customers(id)",
            "ALTER TABLE jobs ADD COLUMN customer_id INTEGER REFERENCES customers(id)",
            "ALTER TABLE calls ADD COLUMN disposition TEXT",
            "ALTER TABLE jobs ADD COLUMN disposition TEXT",
        ]:
            try:
                with db_session() as conn:
                    conn.execute(ddl)
            except Exception:
                pass
        for idx in [
            "CREATE INDEX IF NOT EXISTS idx_calls_customer ON calls(customer_id)",
            "CREATE INDEX IF NOT EXISTS idx_jobs_customer ON jobs(customer_id)",
        ]:
            try:
                with db_session() as conn:
                    conn.execute(idx)
            except Exception:
                pass
        # Seed Customer #1 from current .env if no customers exist
        try:
            with db_session() as conn:
                cnt = conn.execute("SELECT COUNT(*) FROM customers").fetchone()[0]
                if cnt == 0:
                    import os as _os
                    conn.execute(
                        "INSERT INTO customers (business_name, business_type, business_services, business_faq, business_hours_start, business_hours_end, twilio_phone_number, voice) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                        (
                            _os.getenv("BUSINESS_NAME", "AI Phone Agent"),
                            _os.getenv("BUSINESS_TYPE", "general business"),
                            _os.getenv("BUSINESS_SERVICES", "customer support"),
                            _os.getenv("BUSINESS_FAQ", ""),
                            int(_os.getenv("BUSINESS_HOURS_START", "0") or 0),
                            int(_os.getenv("BUSINESS_HOURS_END", "23") or 23),
                            _os.getenv("TWILIO_PHONE_NUMBER", ""),
                            "en_US-amy-medium",
                        ),
                    )
        except Exception:
            pass


# ── Call CRUD ──────────────────────────────────────────────

def create_call(call_sid, phone, direction="inbound", customer_id=None):
    with db_session() as conn:
        conn.execute(
            "INSERT OR IGNORE INTO calls (call_sid, phone, direction, customer_id) VALUES (?, ?, ?, ?)",
            (call_sid, phone, direction, customer_id),
        )


def get_or_create_call(call_sid, phone, direction="inbound", customer_id=None):
    with db_session() as conn:
        conn.execute(
            "INSERT OR IGNORE INTO calls (call_sid, phone, direction, customer_id) VALUES (?, ?, ?, ?)",
            (call_sid, phone, direction, customer_id),
        )
        # backfill customer_id if call existed without it
        if customer_id:
            conn.execute("UPDATE calls SET customer_id=? WHERE call_sid=? AND (customer_id IS NULL)", (customer_id, call_sid))
        row = conn.execute("SELECT * FROM calls WHERE call_sid = ?", (call_sid,)).fetchone()
        return dict(row) if row else None


def get_call(call_sid):
    with db_session() as conn:
        row = conn.execute("SELECT * FROM calls WHERE call_sid = ?", (call_sid,)).fetchone()
        return dict(row) if row else None


def update_call(call_sid, **kwargs):
    if not kwargs:
        return
    allowed = {"status", "transcript", "escalated", "escalation_reason", "duration_seconds", "ended_at", "started_at", "phone", "direction", "customer_id", "disposition"}
    for k in kwargs:
        if k not in allowed:
            raise ValueError(f"Invalid call field: {k}")
    sets = ", ".join(f"{k} = ?" for k in kwargs)
    vals = list(kwargs.values()) + [call_sid]
    with db_session() as conn:
        conn.execute(f"UPDATE calls SET {sets} WHERE call_sid = ?", vals)


def append_transcript(call_sid, role, content, extra=None):
    """Append to transcript using OpenAI-compatible format: role + content.
    extra: optional dict (e.g. latency breakdown) merged into the entry."""
    if not call_sid or not role or content is None:
        return
    # Cap content length to prevent DB bloat
    if len(str(content)) > 2000:
        content = str(content)[:2000]
    with db_session() as conn:
        try:
            conn.execute("BEGIN IMMEDIATE")
        except Exception:
            pass
        row = conn.execute("SELECT transcript FROM calls WHERE call_sid = ?", (call_sid,)).fetchone()
        if not row:
            try:
                conn.execute("ROLLBACK")
            except Exception:
                pass
            return
        try:
            transcript = json.loads(row["transcript"] or "[]")
        except Exception:
            transcript = []
        # Cap transcript length to 100 messages to keep latency low
        if len(transcript) >= 100:
            transcript = transcript[-90:]
        transcript.append({
            "role": role,
            "content": str(content),
            "time": datetime.now().isoformat(),
            **(extra or {}),
        })
        try:
            conn.execute("UPDATE calls SET transcript = ? WHERE call_sid = ?", (json.dumps(transcript), call_sid))
        except Exception as e:
            logger.warning(f"append_transcript failed for {call_sid}: {e}")
            try:
                conn.execute("ROLLBACK")
            except Exception:
                pass


def get_active_calls():
    with db_session() as conn:
        rows = conn.execute(
            "SELECT * FROM calls WHERE status = 'active' ORDER BY started_at DESC"
        ).fetchall()
        return [dict(r) for r in rows]


def get_call_history(limit=50, offset=0, direction=None, status=None):
    try:
        limit = int(limit)
    except Exception:
        limit = 50
    try:
        offset = int(offset)
    except Exception:
        offset = 0
    limit = max(1, min(limit, 200))
    offset = max(0, offset)
    query = "SELECT * FROM calls WHERE 1=1"
    params = []
    if direction:
        query += " AND direction = ?"
        params.append(direction)
    if status:
        query += " AND status = ?"
        params.append(status)
    query += " ORDER BY started_at DESC LIMIT ? OFFSET ?"
    params.extend([limit, offset])
    with db_session() as conn:
        rows = conn.execute(query, params).fetchall()
        return [dict(r) for r in rows]


def get_call_stats():
    with db_session() as conn:
        total = conn.execute("SELECT COUNT(*) FROM calls").fetchone()[0]
        active = conn.execute("SELECT COUNT(*) FROM calls WHERE status = 'active'").fetchone()[0]
        completed = conn.execute("SELECT COUNT(*) FROM calls WHERE status = 'completed'").fetchone()[0]
        failed = conn.execute("SELECT COUNT(*) FROM calls WHERE status = 'failed'").fetchone()[0]
        escalated = conn.execute("SELECT COUNT(*) FROM calls WHERE escalated = 1").fetchone()[0]
        inbound = conn.execute("SELECT COUNT(*) FROM calls WHERE direction = 'inbound'").fetchone()[0]
        outbound = conn.execute("SELECT COUNT(*) FROM calls WHERE direction = 'outbound'").fetchone()[0]
        return {
            "total": total,
            "active": active,
            "completed": completed,
            "failed": failed,
            "escalated": escalated,
            "inbound": inbound,
            "outbound": outbound,
        }


# ── Job CRUD ───────────────────────────────────────────────

def create_job(phone, job_type="call", message=None, purpose="outreach", scheduled_for=None, customer_id=None):
    with db_session() as conn:
        cur = conn.execute(
            """INSERT INTO jobs (phone, type, message, purpose, scheduled_for, customer_id)
               VALUES (?, ?, ?, ?, ?, ?)""",
            (phone, job_type, message, purpose, scheduled_for, customer_id),
        )
        job_id = cur.lastrowid
    # Optional Redis wake-up (source of truth is still SQLite; failures are harmless)
    try:
        from services.queue_backend import push
        push(job_id)
    except Exception:
        pass
    return job_id


def create_jobs_bulk(jobs_list, chunk_size: int = 1000):
    # Chunked insert for 1M safety: avoid huge transaction + memory spike + lock
    if not jobs_list:
        return 0
    total = 0
    for i in range(0, len(jobs_list), chunk_size):
        chunk = jobs_list[i:i + chunk_size]
        with db_session() as conn:
            cur = conn.executemany(
                """INSERT INTO jobs (phone, type, message, purpose, scheduled_for)
                   VALUES (?, ?, ?, ?, ?)""",
                [(j["phone"], j.get("type", "call"), j.get("message"), j.get("purpose", "outreach"), j.get("scheduled_for")) for j in chunk],
            )
            total += cur.rowcount
    return total


def get_job(job_id):
    with db_session() as conn:
        row = conn.execute("SELECT * FROM jobs WHERE id = ?", (job_id,)).fetchone()
        return dict(row) if row else None


def get_job_by_call_sid(call_sid):
    with db_session() as conn:
        row = conn.execute("SELECT * FROM jobs WHERE call_sid = ?", (call_sid,)).fetchone()
        return dict(row) if row else None


def get_pending_jobs(limit: int = 20):
    # Batched fetch for 1M scale: never load all at once; low latency per tick
    limit = min(max(1, limit), 500)
    with db_session() as conn:
        rows = conn.execute(
            """SELECT * FROM jobs
               WHERE status = 'pending'
               AND (scheduled_for IS NULL OR scheduled_for <= ?)
               ORDER BY created_at ASC LIMIT ?""",
            (datetime.now().isoformat(), limit),
        ).fetchall()
        return [dict(r) for r in rows]


def get_pending_jobs_count():
    with db_session() as conn:
        return conn.execute(
            "SELECT COUNT(*) FROM jobs WHERE status='pending' AND (scheduled_for IS NULL OR scheduled_for <= ?)",
            (datetime.now().isoformat(),),
        ).fetchone()[0]


def claim_job(job_id: int) -> bool:
    # Atomic claim for multi-worker: only claim if still pending (prevents duplicate outbound calls across 4 workers)
    with db_session() as conn:
        cur = conn.execute(
            "UPDATE jobs SET status='in_progress', updated_at=? WHERE id=? AND status='pending'",
            (datetime.now().isoformat(), job_id),
        )
        return cur.rowcount == 1


def recover_stuck_jobs(stale_minutes=10):
    """Reset jobs stuck as in_progress for too long back to pending."""
    cutoff = (datetime.now().timestamp() - stale_minutes * 60)
    cutoff_iso = datetime.fromtimestamp(cutoff).isoformat()
    with db_session() as conn:
        conn.execute(
            """UPDATE jobs SET status = 'pending', updated_at = ?
               WHERE status = 'in_progress' AND updated_at < ?""",
            (datetime.now().isoformat(), cutoff_iso),
        )


def update_job(job_id, **kwargs):
    allowed = {"status", "phone", "type", "message", "purpose", "scheduled_for", "retry_count", "max_retries", "last_error", "call_sid", "sms_sid", "ai_transcript", "updated_at"}
    for k in kwargs:
        if k not in allowed:
            raise ValueError(f"Invalid job field: {k}")
    kwargs["updated_at"] = datetime.now().isoformat()
    sets = ", ".join(f"{k} = ?" for k in kwargs)
    vals = list(kwargs.values()) + [job_id]
    with db_session() as conn:
        conn.execute(f"UPDATE jobs SET {sets} WHERE id = ?", vals)


def delete_job(job_id):
    with db_session() as conn:
        conn.execute("DELETE FROM jobs WHERE id = ? AND status = 'pending'", (job_id,))


def get_jobs(limit=50, offset=0, status=None, job_type=None):
    try:
        limit = int(limit)
    except Exception:
        limit = 50
    try:
        offset = int(offset)
    except Exception:
        offset = 0
    limit = max(1, min(limit, 200))
    offset = max(0, offset)
    query = "SELECT * FROM jobs WHERE 1=1"
    params = []
    if status:
        query += " AND status = ?"
        params.append(status)
    if job_type:
        query += " AND type = ?"
        params.append(job_type)
    query += " ORDER BY created_at DESC LIMIT ? OFFSET ?"
    params.extend([limit, offset])
    with db_session() as conn:
        rows = conn.execute(query, params).fetchall()
        return [dict(r) for r in rows]


def get_job_stats():
    with db_session() as conn:
        total = conn.execute("SELECT COUNT(*) FROM jobs").fetchone()[0]
        pending = conn.execute("SELECT COUNT(*) FROM jobs WHERE status = 'pending'").fetchone()[0]
        in_progress = conn.execute("SELECT COUNT(*) FROM jobs WHERE status = 'in_progress'").fetchone()[0]
        completed = conn.execute("SELECT COUNT(*) FROM jobs WHERE status = 'completed'").fetchone()[0]
        failed = conn.execute("SELECT COUNT(*) FROM jobs WHERE status = 'failed'").fetchone()[0]
        return {
            "total": total,
            "pending": pending,
            "in_progress": in_progress,
            "completed": completed,
            "failed": failed,
        }


# ── Contact CRUD ───────────────────────────────────────────

def create_contacts_bulk(contacts_list, chunk_size: int = 1000):
    if not contacts_list:
        return 0
    total = 0
    for i in range(0, len(contacts_list), chunk_size):
        chunk = contacts_list[i:i + chunk_size]
        with db_session() as conn:
            cur = conn.executemany(
                """INSERT INTO contacts (phone, name, list_name, metadata)
                   VALUES (?, ?, ?, ?)""",
                [(c["phone"], c.get("name"), c.get("list_name"), json.dumps(c.get("metadata", {}))) for c in chunk],
            )
            total += cur.rowcount
    return total


def get_contacts(limit=100, offset=0, list_name=None):
    try:
        limit = int(limit)
    except Exception:
        limit = 100
    try:
        offset = int(offset)
    except Exception:
        offset = 0
    limit = max(1, min(limit, 200))
    offset = max(0, offset)
    query = "SELECT * FROM contacts WHERE 1=1"
    params = []
    if list_name:
        query += " AND list_name = ?"
        params.append(list_name)
    query += " ORDER BY created_at DESC LIMIT ? OFFSET ?"
    params.extend([limit, offset])
    with db_session() as conn:
        rows = conn.execute(query, params).fetchall()
        return [dict(r) for r in rows]


def delete_contact(contact_id):
    with db_session() as conn:
        conn.execute("DELETE FROM contacts WHERE id = ?", (contact_id,))


# ── Kill Switch Persistence ───────────────────────────────

def get_kill_switches():
    with db_session() as conn:
        rows = conn.execute("SELECT name, enabled FROM kill_switches").fetchall()
        return {r["name"]: bool(r["enabled"]) for r in rows}


def set_kill_switch(name, enabled: bool):
    if name not in ("main", "inbound", "outbound"):
        raise ValueError("Invalid kill switch name")
    with db_session() as conn:
        conn.execute(
            "INSERT INTO kill_switches (name, enabled, updated_at) VALUES (?, ?, ?) "
            "ON CONFLICT(name) DO UPDATE SET enabled=excluded.enabled, updated_at=excluded.updated_at",
            (name, 1 if enabled else 0, datetime.now().isoformat()),
        )


def get_kill_switch(name):
    with db_session() as conn:
        row = conn.execute("SELECT enabled FROM kill_switches WHERE name = ?", (name,)).fetchone()
        return bool(row["enabled"]) if row else False


# ── Customer / Multi-tenant ──────────────────────────────────
def create_customer(business_name, twilio_phone_number, business_type="general business", business_services="customer support", business_faq="", business_hours_start=0, business_hours_end=23, voice="en_US-amy-medium"):
    with db_session() as conn:
        cur = conn.execute(
            "INSERT INTO customers (business_name, business_type, business_services, business_faq, business_hours_start, business_hours_end, twilio_phone_number, voice) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (business_name, business_type, business_services, business_faq, business_hours_start, business_hours_end, twilio_phone_number, voice),
        )
        return cur.lastrowid


def get_customer(customer_id):
    with db_session() as conn:
        row = conn.execute("SELECT * FROM customers WHERE id = ?", (customer_id,)).fetchone()
        return dict(row) if row else None


def get_customer_by_phone(phone):
    if not phone:
        return None
    normalized = phone.replace(" ", "").replace("-", "").replace("(", "").replace(")", "")
    with db_session() as conn:
        row = conn.execute("SELECT * FROM customers WHERE twilio_phone_number = ? AND active=1", (phone,)).fetchone()
        if row:
            return dict(row)
        row = conn.execute("SELECT * FROM customers WHERE twilio_phone_number = ? AND active=1", (normalized,)).fetchone()
        return dict(row) if row else None


def list_customers(active_only=False):
    with db_session() as conn:
        q = "SELECT * FROM customers WHERE active=1 ORDER BY id" if active_only else "SELECT * FROM customers ORDER BY id"
        rows = conn.execute(q).fetchall()
        return [dict(r) for r in rows]


def update_customer(customer_id, **kwargs):
    allowed = {"business_name", "business_type", "business_services", "business_faq", "business_hours_start", "business_hours_end", "twilio_phone_number", "voice", "active"}
    kwargs = {k: v for k, v in kwargs.items() if k in allowed}
    if not kwargs:
        return
    sets = ", ".join(f"{k} = ?" for k in kwargs)
    vals = list(kwargs.values()) + [customer_id]
    with db_session() as conn:
        conn.execute(f"UPDATE customers SET {sets} WHERE id = ?", vals)


def get_call_stats_by_customer(customer_id=None):
    with db_session() as conn:
        if customer_id:
            total = conn.execute("SELECT COUNT(*) FROM calls WHERE customer_id=?", (customer_id,)).fetchone()[0]
            active = conn.execute("SELECT COUNT(*) FROM calls WHERE customer_id=? AND status='active'", (customer_id,)).fetchone()[0]
            completed = conn.execute("SELECT COUNT(*) FROM calls WHERE customer_id=? AND status='completed'", (customer_id,)).fetchone()[0]
            failed = conn.execute("SELECT COUNT(*) FROM calls WHERE customer_id=? AND status='failed'", (customer_id,)).fetchone()[0]
        else:
            total = conn.execute("SELECT COUNT(*) FROM calls").fetchone()[0]
            active = conn.execute("SELECT COUNT(*) FROM calls WHERE status='active'").fetchone()[0]
            completed = conn.execute("SELECT COUNT(*) FROM calls WHERE status='completed'").fetchone()[0]
            failed = conn.execute("SELECT COUNT(*) FROM calls WHERE status='failed'").fetchone()[0]
        return {"total": total, "active": active, "completed": completed, "failed": failed}
