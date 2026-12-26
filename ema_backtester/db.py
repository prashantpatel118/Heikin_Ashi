"""Postgres access: schema, small helpers. One short-lived connection per call site."""
import json
from contextlib import contextmanager

import psycopg2
import psycopg2.extras

from . import config

SCHEMA = """
CREATE TABLE IF NOT EXISTS symbols (
    symbol      TEXT PRIMARY KEY,
    yahoo       TEXT NOT NULL,
    status      TEXT NOT NULL DEFAULT 'new',   -- new | ok | error
    error       TEXT,
    last_date   DATE,
    n_rows      INTEGER NOT NULL DEFAULT 0,
    updated_at  TIMESTAMPTZ
);
CREATE TABLE IF NOT EXISTS candles (
    symbol    TEXT NOT NULL REFERENCES symbols(symbol) ON DELETE CASCADE,
    d         DATE NOT NULL,
    open      DOUBLE PRECISION NOT NULL,
    high      DOUBLE PRECISION NOT NULL,
    low       DOUBLE PRECISION NOT NULL,
    close     DOUBLE PRECISION NOT NULL,
    adj_close DOUBLE PRECISION NOT NULL,
    volume    DOUBLE PRECISION NOT NULL DEFAULT 0,
    PRIMARY KEY (symbol, d)
);
CREATE TABLE IF NOT EXISTS runs (            -- one row per distinct (settings, data version)
    id           SERIAL PRIMARY KEY,
    params       JSONB NOT NULL,
    params_hash  TEXT NOT NULL,
    data_version TEXT NOT NULL,
    summary      JSONB NOT NULL,
    extra        JSONB NOT NULL,
    created_at   TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (params_hash, data_version)
);
CREATE TABLE IF NOT EXISTS trades (
    run_id     INTEGER NOT NULL REFERENCES runs(id) ON DELETE CASCADE,
    trade_id   INTEGER NOT NULL,
    symbol     TEXT NOT NULL,
    entry_date DATE NOT NULL,
    exit_date  DATE NOT NULL,
    status     TEXT NOT NULL,
    net_pnl    DOUBLE PRECISION NOT NULL,
    data       JSONB NOT NULL,
    PRIMARY KEY (run_id, trade_id)
);
CREATE INDEX IF NOT EXISTS trades_symbol_idx ON trades (run_id, symbol);
"""


def connect(dsn=None):
    return psycopg2.connect(dsn or config.DATABASE_URL)


@contextmanager
def conn_ctx(dsn=None):
    conn = connect(dsn)
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def init_db(conn):
    with conn.cursor() as cur:
        cur.execute(SCHEMA)
    conn.commit()


def dict_cursor(conn):
    return conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor)


def data_version(conn):
    """Changes whenever candles are added or an adjusted price is revised."""
    with conn.cursor() as cur:
        cur.execute("SELECT count(*), max(d), coalesce(round(sum(adj_close)::numeric, 4), 0) FROM candles")
        n, mx, s = cur.fetchone()
    return f"{n}|{mx}|{s}"


def find_run(conn, phash, version):
    with dict_cursor(conn) as cur:
        cur.execute("SELECT * FROM runs WHERE params_hash=%s AND data_version=%s", (phash, version))
        run = cur.fetchone()
        if not run:
            return None
        cur.execute("SELECT data FROM trades WHERE run_id=%s ORDER BY trade_id", (run["id"],))
        trades = [r["data"] for r in cur.fetchall()]
    out = dict(run["extra"])
    out.update({"run_id": run["id"], "params": run["params"], "data_version": version,
                "summary": run["summary"], "trades": trades})
    return out


def save_run(conn, result):
    """Insert a run and its trades; returns the run id (existing id on a race)."""
    extra = {k: v for k, v in result.items()
             if k not in ("trades", "params", "summary", "run_id", "data_version")}
    with conn.cursor() as cur:
        cur.execute(
            "INSERT INTO runs (params, params_hash, data_version, summary, extra) "
            "VALUES (%s,%s,%s,%s,%s) ON CONFLICT (params_hash, data_version) DO NOTHING RETURNING id",
            (json.dumps(result["params"]), result["params_hash"], result["data_version"],
             json.dumps(result["summary"]), json.dumps(extra)))
        row = cur.fetchone()
        if row is None:
            cur.execute("SELECT id FROM runs WHERE params_hash=%s AND data_version=%s",
                        (result["params_hash"], result["data_version"]))
            conn.commit()
            return cur.fetchone()[0]
        run_id = row[0]
        psycopg2.extras.execute_values(
            cur,
            "INSERT INTO trades (run_id, trade_id, symbol, entry_date, exit_date, status, net_pnl, data) VALUES %s",
            [(run_id, t["id"], t["symbol"], t["entry_date"], t["exit_date"], t["status"], t["net"],
              json.dumps(t)) for t in result["trades"]])
    conn.commit()
    return run_id
