import sqlite3
import json
import random
from datetime import datetime
from pathlib import Path
from typing import Optional

DB_PATH = Path(__file__).parent.parent / "data" / "ea_dashboard.db"


def get_db() -> sqlite3.Connection:
    conn = sqlite3.connect(str(DB_PATH))
    conn.row_factory = sqlite3.Row
    return conn


def init_db():
    DB_PATH.parent.mkdir(exist_ok=True)
    conn = get_db()
    conn.executescript("""
    CREATE TABLE IF NOT EXISTS strategies (
        id            INTEGER PRIMARY KEY AUTOINCREMENT,
        name          TEXT    NOT NULL,
        symbol        TEXT    NOT NULL,
        timeframe     TEXT    NOT NULL DEFAULT 'M15',
        direction     TEXT    NOT NULL DEFAULT 'Both',
        indicators    TEXT    NOT NULL DEFAULT '[]',
        params        TEXT    NOT NULL DEFAULT '{}',
        enabled       INTEGER NOT NULL DEFAULT 0,
        status        TEXT    NOT NULL DEFAULT 'stopped',
        signal        TEXT    NOT NULL DEFAULT 'NEUTRAL',
        pnl           REAL    NOT NULL DEFAULT 0,
        win_rate      REAL    NOT NULL DEFAULT 0,
        total_trades  INTEGER NOT NULL DEFAULT 0,
        win_count     INTEGER NOT NULL DEFAULT 0,
        loss_count    INTEGER NOT NULL DEFAULT 0,
        max_dd        REAL    NOT NULL DEFAULT 0,
        magic_number  INTEGER UNIQUE,
        created_at    TEXT    NOT NULL,
        updated_at    TEXT    NOT NULL
    );

    CREATE TABLE IF NOT EXISTS trade_log (
        id           INTEGER PRIMARY KEY AUTOINCREMENT,
        strategy_id  INTEGER NOT NULL,
        ticket       INTEGER,
        symbol       TEXT    NOT NULL,
        type         TEXT    NOT NULL,
        lots         REAL    NOT NULL,
        open_price   REAL    NOT NULL,
        close_price  REAL,
        sl           REAL,
        tp           REAL,
        profit       REAL    DEFAULT 0,
        status       TEXT    NOT NULL DEFAULT 'open',
        opened_at    TEXT    NOT NULL,
        closed_at    TEXT
    );

    CREATE TABLE IF NOT EXISTS accounts (
        id         INTEGER PRIMARY KEY AUTOINCREMENT,
        nickname   TEXT    NOT NULL DEFAULT '',
        account    INTEGER NOT NULL,
        password   TEXT    NOT NULL,
        server     TEXT    NOT NULL,
        bridge_url TEXT    NOT NULL DEFAULT '',
        last_used  TEXT,
        created_at TEXT    NOT NULL
    );

    CREATE TABLE IF NOT EXISTS settings (
        key   TEXT PRIMARY KEY,
        value TEXT
    );
    """)
    conn.commit()
    conn.close()


def _row_to_dict(row) -> dict:
    d = dict(row)
    for field in ('indicators', 'params'):
        if field in d and isinstance(d[field], str):
            try:
                d[field] = json.loads(d[field])
            except Exception:
                d[field] = []
    return d


# ── Strategies ──────────────────────────────────────────────────────────────

def get_all_strategies() -> list:
    conn = get_db()
    rows = conn.execute("SELECT * FROM strategies ORDER BY id").fetchall()
    conn.close()
    return [_row_to_dict(r) for r in rows]


def get_strategy(id_: int) -> Optional[dict]:
    conn = get_db()
    row = conn.execute("SELECT * FROM strategies WHERE id=?", (id_,)).fetchone()
    conn.close()
    return _row_to_dict(row) if row else None


def create_strategy(data: dict) -> int:
    now = datetime.now().isoformat()
    magic = random.randint(10000, 99999)
    conn = get_db()
    cur = conn.execute(
        """INSERT INTO strategies
           (name,symbol,timeframe,direction,indicators,params,
            enabled,status,signal,pnl,win_rate,total_trades,win_count,loss_count,
            max_dd,magic_number,created_at,updated_at)
           VALUES (?,?,?,?,?,?,0,'stopped','NEUTRAL',0,0,0,0,0,0,?,?,?)""",
        (
            data["name"], data["symbol"],
            data.get("timeframe", "M15"), data.get("direction", "Both"),
            json.dumps(data.get("indicators", [])),
            json.dumps(data.get("params", {})),
            magic, now, now,
        ),
    )
    id_ = cur.lastrowid
    conn.commit()
    conn.close()
    return id_


def update_strategy(id_: int, data: dict):
    now = datetime.now().isoformat()
    allowed = {
        "name", "symbol", "timeframe", "direction", "indicators", "params",
        "enabled", "status", "signal", "pnl", "win_rate", "total_trades",
        "win_count", "loss_count", "max_dd",
    }
    fields, values = [], []
    for k, v in data.items():
        if k not in allowed:
            continue
        fields.append(f"{k}=?")
        values.append(json.dumps(v) if isinstance(v, (dict, list)) else v)
    if not fields:
        return
    fields.append("updated_at=?")
    values += [now, id_]
    conn = get_db()
    conn.execute(f"UPDATE strategies SET {','.join(fields)} WHERE id=?", values)
    conn.commit()
    conn.close()


def delete_strategy(id_: int):
    conn = get_db()
    conn.execute("DELETE FROM strategies WHERE id=?", (id_,))
    conn.execute("DELETE FROM trade_log WHERE strategy_id=?", (id_,))
    conn.commit()
    conn.close()


# ── Trade log ────────────────────────────────────────────────────────────────

def log_trade_open(strategy_id: int, symbol: str, trade_type: str, lots: float,
                   open_price: float, sl: float, tp: float, ticket: int = 0) -> int:
    now = datetime.now().isoformat()
    conn = get_db()
    cur = conn.execute(
        """INSERT INTO trade_log (strategy_id,ticket,symbol,type,lots,open_price,sl,tp,status,opened_at)
           VALUES (?,?,?,?,?,?,?,?,'open',?)""",
        (strategy_id, ticket, symbol, trade_type, lots, open_price, sl, tp, now),
    )
    id_ = cur.lastrowid
    conn.commit()
    conn.close()
    return id_


def log_trade_close(log_id: int, close_price: float, profit: float):
    now = datetime.now().isoformat()
    conn = get_db()
    conn.execute(
        "UPDATE trade_log SET close_price=?,profit=?,status='closed',closed_at=? WHERE id=?",
        (close_price, profit, now, log_id),
    )
    conn.commit()
    conn.close()


def get_trade_log(strategy_id: Optional[int] = None, limit: int = 200) -> list:
    conn = get_db()
    if strategy_id is not None:
        rows = conn.execute(
            "SELECT * FROM trade_log WHERE strategy_id=? ORDER BY id DESC LIMIT ?",
            (strategy_id, limit),
        ).fetchall()
    else:
        rows = conn.execute(
            "SELECT * FROM trade_log ORDER BY id DESC LIMIT ?", (limit,)
        ).fetchall()
    conn.close()
    return [dict(r) for r in rows]


# ── Accounts ─────────────────────────────────────────────────────────────────

def get_all_accounts() -> list:
    conn = get_db()
    rows = conn.execute("SELECT * FROM accounts ORDER BY last_used DESC, id DESC").fetchall()
    conn.close()
    return [dict(r) for r in rows]


def save_account(data: dict) -> int:
    now = datetime.now().isoformat()
    conn = get_db()
    # Update if same account+server already exists
    existing = conn.execute(
        "SELECT id FROM accounts WHERE account=? AND server=?",
        (data["account"], data["server"]),
    ).fetchone()
    if existing:
        conn.execute(
            "UPDATE accounts SET nickname=?,password=?,bridge_url=?,last_used=? WHERE id=?",
            (data.get("nickname",""), data["password"], data.get("bridge_url",""), now, existing["id"]),
        )
        conn.commit(); conn.close()
        return existing["id"]
    cur = conn.execute(
        """INSERT INTO accounts (nickname,account,password,server,bridge_url,last_used,created_at)
           VALUES (?,?,?,?,?,?,?)""",
        (data.get("nickname",""), data["account"], data["password"],
         data["server"], data.get("bridge_url",""), now, now),
    )
    id_ = cur.lastrowid
    conn.commit(); conn.close()
    return id_


def touch_account(id_: int):
    conn = get_db()
    conn.execute("UPDATE accounts SET last_used=? WHERE id=?", (datetime.now().isoformat(), id_))
    conn.commit(); conn.close()


def delete_account(id_: int):
    conn = get_db()
    conn.execute("DELETE FROM accounts WHERE id=?", (id_,))
    conn.commit(); conn.close()


# ── Settings ─────────────────────────────────────────────────────────────────

def get_setting(key: str, default=None):
    conn = get_db()
    row = conn.execute("SELECT value FROM settings WHERE key=?", (key,)).fetchone()
    conn.close()
    return row["value"] if row else default


def set_setting(key: str, value: str):
    conn = get_db()
    conn.execute("INSERT OR REPLACE INTO settings (key,value) VALUES (?,?)", (key, value))
    conn.commit()
    conn.close()
