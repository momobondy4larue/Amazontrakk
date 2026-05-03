import sqlite3
import logging
from datetime import datetime, timedelta
from typing import Optional, List, Dict
from contextlib import contextmanager
from config import config

logger = logging.getLogger(__name__)


@contextmanager
def get_db():
    conn = sqlite3.connect(config.DB_PATH, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    try:
        yield conn
        conn.commit()
    except Exception as e:
        conn.rollback()
        logger.error(f"DB error: {e}")
        raise
    finally:
        conn.close()


def init_db():
    """Crée toutes les tables si elles n'existent pas."""
    with get_db() as conn:
        conn.executescript("""
            CREATE TABLE IF NOT EXISTS users (
                id            INTEGER PRIMARY KEY,
                telegram_id   INTEGER UNIQUE NOT NULL,
                username      TEXT,
                first_name    TEXT,
                plan          TEXT DEFAULT 'free',      -- free | premium | vip
                plan_expires  TEXT,                      -- ISO datetime ou NULL
                categories    TEXT DEFAULT 'tous',       -- CSV des catégories
                min_discount  INTEGER DEFAULT 50,
                alerts_today  INTEGER DEFAULT 0,
                last_reset    TEXT,                      -- date du dernier reset compteur
                stripe_customer_id TEXT,
                active        INTEGER DEFAULT 1,
                created_at    TEXT DEFAULT (datetime('now')),
                updated_at    TEXT DEFAULT (datetime('now'))
            );

            CREATE TABLE IF NOT EXISTS deals (
                id            INTEGER PRIMARY KEY AUTOINCREMENT,
                deal_id       TEXT UNIQUE NOT NULL,      -- ID unique (hash de l'URL)
                title         TEXT NOT NULL,
                description   TEXT,
                price         REAL,
                original_price REAL,
                discount_pct  INTEGER,
                temperature   INTEGER DEFAULT 0,         -- score Dealabs
                url           TEXT NOT NULL,
                image_url     TEXT,
                merchant      TEXT,
                category      TEXT DEFAULT 'tous',
                source        TEXT,                      -- dealabs | amazon | cdiscount...
                expires_at    TEXT,
                found_at      TEXT DEFAULT (datetime('now')),
                is_active     INTEGER DEFAULT 1
            );

            CREATE TABLE IF NOT EXISTS sent_deals (
                id            INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id       INTEGER NOT NULL,
                deal_id       TEXT NOT NULL,
                sent_at       TEXT DEFAULT (datetime('now')),
                UNIQUE(user_id, deal_id)
            );

            CREATE TABLE IF NOT EXISTS payments (
                id            INTEGER PRIMARY KEY AUTOINCREMENT,
                telegram_id   INTEGER NOT NULL,
                stripe_session_id TEXT,
                plan          TEXT NOT NULL,
                amount_eur    REAL NOT NULL,
                status        TEXT DEFAULT 'pending',   -- pending | paid | failed
                created_at    TEXT DEFAULT (datetime('now'))
            );

            CREATE TABLE IF NOT EXISTS stats (
                id            INTEGER PRIMARY KEY AUTOINCREMENT,
                date          TEXT NOT NULL,
                deals_found   INTEGER DEFAULT 0,
                deals_sent    INTEGER DEFAULT 0,
                new_users     INTEGER DEFAULT 0,
                revenue_eur   REAL DEFAULT 0.0
            );

            CREATE INDEX IF NOT EXISTS idx_deals_found_at ON deals(found_at);
            CREATE INDEX IF NOT EXISTS idx_deals_active ON deals(is_active);
            CREATE INDEX IF NOT EXISTS idx_sent_deals_user ON sent_deals(user_id);
        """)
    logger.info("✅ Base de données initialisée")


# ─── USERS ────────────────────────────────────────────────────────────────────

def get_or_create_user(telegram_id: int, username: str = None, first_name: str = None) -> dict:
    with get_db() as conn:
        row = conn.execute(
            "SELECT * FROM users WHERE telegram_id = ?", (telegram_id,)
        ).fetchone()
        if row:
            return dict(row)
        conn.execute(
            """INSERT INTO users (telegram_id, username, first_name, last_reset)
               VALUES (?, ?, ?, ?)""",
            (telegram_id, username, first_name, datetime.now().date().isoformat())
        )
        return get_or_create_user(telegram_id)


def update_user(telegram_id: int, **kwargs):
    if not kwargs:
        return
    kwargs["updated_at"] = datetime.now().isoformat()
    cols = ", ".join(f"{k} = ?" for k in kwargs)
    values = list(kwargs.values()) + [telegram_id]
    with get_db() as conn:
        conn.execute(f"UPDATE users SET {cols} WHERE telegram_id = ?", values)


def get_all_active_users() -> List[dict]:
    with get_db() as conn:
        rows = conn.execute(
            "SELECT * FROM users WHERE active = 1"
        ).fetchall()
        return [dict(r) for r in rows]


def get_user_plan(telegram_id: int) -> str:
    with get_db() as conn:
        row = conn.execute(
            "SELECT plan, plan_expires FROM users WHERE telegram_id = ?", (telegram_id,)
        ).fetchone()
        if not row:
            return "free"
        # Vérifie expiration
        if row["plan"] != "free" and row["plan_expires"]:
            if datetime.fromisoformat(row["plan_expires"]) < datetime.now():
                update_user(telegram_id, plan="free", plan_expires=None)
                return "free"
        return row["plan"]


def can_user_receive_alert(telegram_id: int) -> bool:
    """Vérifie si l'utilisateur n'a pas atteint sa limite quotidienne."""
    with get_db() as conn:
        row = conn.execute(
            "SELECT plan, alerts_today, last_reset FROM users WHERE telegram_id = ?",
            (telegram_id,)
        ).fetchone()
        if not row:
            return False

        today = datetime.now().date().isoformat()
        # Reset compteur si nouveau jour
        if row["last_reset"] != today:
            conn.execute(
                "UPDATE users SET alerts_today = 0, last_reset = ? WHERE telegram_id = ?",
                (today, telegram_id)
            )
            return True

        plan = row["plan"]
        limits = {
            "free": config.FREE_ALERTS_PER_DAY,
            "premium": config.PREMIUM_ALERTS_PER_DAY,
            "vip": config.VIP_ALERTS_PER_DAY,
        }
        return row["alerts_today"] < limits.get(plan, config.FREE_ALERTS_PER_DAY)


def increment_alert_count(telegram_id: int):
    with get_db() as conn:
        conn.execute(
            "UPDATE users SET alerts_today = alerts_today + 1 WHERE telegram_id = ?",
            (telegram_id,)
        )


# ─── DEALS ────────────────────────────────────────────────────────────────────

def save_deal(deal: dict) -> bool:
    """Sauvegarde un deal. Retourne True si nouveau."""
    try:
        with get_db() as conn:
            conn.execute(
                """INSERT OR IGNORE INTO deals
                   (deal_id, title, description, price, original_price,
                    discount_pct, temperature, url, image_url, merchant,
                    category, source, expires_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    deal["deal_id"], deal["title"], deal.get("description"),
                    deal.get("price"), deal.get("original_price"),
                    deal.get("discount_pct", 0), deal.get("temperature", 0),
                    deal["url"], deal.get("image_url"), deal.get("merchant"),
                    deal.get("category", "tous"), deal.get("source"),
                    deal.get("expires_at"),
                )
            )
            return True
    except Exception as e:
        logger.error(f"Erreur save_deal: {e}")
        return False


def deal_already_sent(user_id: int, deal_id: str) -> bool:
    with get_db() as conn:
        row = conn.execute(
            "SELECT 1 FROM sent_deals WHERE user_id = ? AND deal_id = ?",
            (user_id, deal_id)
        ).fetchone()
        return row is not None


def mark_deal_sent(user_id: int, deal_id: str):
    with get_db() as conn:
        conn.execute(
            "INSERT OR IGNORE INTO sent_deals (user_id, deal_id) VALUES (?, ?)",
            (user_id, deal_id)
        )


def get_recent_deals(hours: int = 24) -> List[dict]:
    since = (datetime.now() - timedelta(hours=hours)).isoformat()
    with get_db() as conn:
        rows = conn.execute(
            "SELECT * FROM deals WHERE found_at > ? AND is_active = 1 ORDER BY temperature DESC",
            (since,)
        ).fetchall()
        return [dict(r) for r in rows]


# ─── STATS ────────────────────────────────────────────────────────────────────

def get_global_stats() -> dict:
    with get_db() as conn:
        users = conn.execute("SELECT COUNT(*) as n FROM users").fetchone()["n"]
        premium = conn.execute(
            "SELECT COUNT(*) as n FROM users WHERE plan IN ('premium','vip')"
        ).fetchone()["n"]
        deals_24h = conn.execute(
            "SELECT COUNT(*) as n FROM deals WHERE found_at > ?",
            ((datetime.now() - timedelta(hours=24)).isoformat(),)
        ).fetchone()["n"]
        sent_24h = conn.execute(
            "SELECT COUNT(*) as n FROM sent_deals WHERE sent_at > ?",
            ((datetime.now() - timedelta(hours=24)).isoformat(),)
        ).fetchone()["n"]
        return {
            "total_users": users,
            "premium_users": premium,
            "deals_last_24h": deals_24h,
            "alerts_sent_24h": sent_24h,
        }
