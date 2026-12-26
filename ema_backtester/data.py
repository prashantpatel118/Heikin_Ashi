"""Price data: read the symbol list, download from Yahoo Finance, store in Postgres.

Choices (stated in the README and the UI Rules tab):
  * Source: Yahoo Finance, ticker SYMBOL.NS (same source as the live alert).
  * Raw OHLC and Adj Close are both stored. Loading applies factor = adj/close to
    O/H/L/C, so splits, bonuses and dividends are adjusted. Volume is NOT adjusted.
  * Incremental update: only the last ~10 days are re-fetched. If Yahoo revised the
    adjusted prices of those days (a dividend, split or bonus), the whole history of
    that symbol is replaced so old and new bars stay on the same scale.
  * The still-forming candle of today is dropped while the market is open.
"""
import csv
import datetime as dt
import os
from concurrent.futures import ThreadPoolExecutor
from zoneinfo import ZoneInfo

import pandas as pd
import psycopg2.extras

from . import config, db

IST = ZoneInfo("Asia/Kolkata")
OVERLAP_DAYS = 10
COLS = ["open", "high", "low", "close", "adj_close", "volume"]


class DataError(Exception):
    pass


def read_symbols_file(path):
    seen, out = set(), []
    with open(path) as f:
        for line in f:
            s = line.split("#")[0].strip().upper()
            if s and s not in seen:
                seen.add(s)
                out.append(s)
    return out


def load_symbol_map(path):
    """Optional CSV: symbol,yahoo_ticker  (for names Yahoo spells differently)."""
    m = {}
    if path and os.path.exists(path):
        with open(path, newline="") as f:
            for row in csv.reader(f):
                if len(row) >= 2 and row[0].strip() and not row[0].startswith("#"):
                    m[row[0].strip().upper()] = row[1].strip()
    return m


def register_symbols(conn, symbols, mapping=None):
    mapping = mapping or {}
    with conn.cursor() as cur:
        psycopg2.extras.execute_values(
            cur,
            "INSERT INTO symbols (symbol, yahoo) VALUES %s ON CONFLICT (symbol) DO UPDATE SET yahoo = EXCLUDED.yahoo",
            [(s, mapping.get(s, s + ".NS")) for s in symbols])
    conn.commit()
    return len(symbols)


def fetch_yahoo(yahoo, start=None):
    """Download daily bars. Returns a DataFrame indexed by date with COLS columns."""
    import yfinance as yf
    try:
        raw = yf.Ticker(yahoo).history(start=start, period=None if start else "max",
                                       interval="1d", auto_adjust=False, actions=False)
    except Exception as e:  # network, rate limit, delisted...
        raise DataError(f"download failed: {e}")
    if raw is None or raw.empty:
        raise DataError("Yahoo returned no data for this ticker")
    df = raw.rename(columns={"Open": "open", "High": "high", "Low": "low", "Close": "close",
                             "Adj Close": "adj_close", "Volume": "volume"})
    idx = pd.to_datetime(df.index)
    if getattr(idx, "tz", None) is not None:
        idx = idx.tz_localize(None)
    df.index = idx.normalize()
    return df[COLS]


def clean(df):
    """Drop unusable rows (NaN, non-positive prices, high<low) and duplicate dates."""
    df = df.copy()
    df = df[~df.index.duplicated(keep="last")].sort_index()
    df = df.dropna(subset=["open", "high", "low", "close", "adj_close"])
    df = df[(df[["open", "high", "low", "close", "adj_close"]] > 0).all(axis=1)]
    df = df[df["high"] >= df["low"]]
    df["volume"] = df["volume"].fillna(0)
    return df


def drop_incomplete(df, now=None):
    """Drop today's candle while the NSE session is still running (before 15:45 IST)."""
    now = now or dt.datetime.now(IST)
    if len(df) and df.index[-1].date() == now.date() and now.weekday() < 5 \
            and now.time() < dt.time(15, 45):
        return df.iloc[:-1]
    return df


def _store(conn, symbol, df, replace=False):
    rows = [(symbol, d.date(), float(r.open), float(r.high), float(r.low), float(r.close),
             float(r.adj_close), float(r.volume)) for d, r in df.iterrows()]
    with conn.cursor() as cur:
        if replace:
            cur.execute("DELETE FROM candles WHERE symbol=%s", (symbol,))
        psycopg2.extras.execute_values(
            cur,
            "INSERT INTO candles (symbol,d,open,high,low,close,adj_close,volume) VALUES %s "
            "ON CONFLICT (symbol,d) DO UPDATE SET open=EXCLUDED.open, high=EXCLUDED.high, "
            "low=EXCLUDED.low, close=EXCLUDED.close, adj_close=EXCLUDED.adj_close, volume=EXCLUDED.volume",
            rows, page_size=1000)
        cur.execute(
            "UPDATE symbols SET status='ok', error=NULL, updated_at=now(), "
            "last_date=(SELECT max(d) FROM candles WHERE symbol=%s), "
            "n_rows=(SELECT count(*) FROM candles WHERE symbol=%s) WHERE symbol=%s",
            (symbol, symbol, symbol))
    conn.commit()
    return len(rows)


def _mark_error(conn, symbol, msg):
    with conn.cursor() as cur:
        cur.execute("UPDATE symbols SET status=CASE WHEN n_rows>0 THEN status ELSE 'error' END, "
                    "error=%s, updated_at=now() WHERE symbol=%s", (msg[:300], symbol))
    conn.commit()


def _stored_adj(conn, symbol, since):
    with conn.cursor() as cur:
        cur.execute("SELECT d, adj_close FROM candles WHERE symbol=%s AND d>=%s", (symbol, since))
        return {d: a for d, a in cur.fetchall()}


def apply_update(conn, symbol, new_df, last_date, fetcher, yahoo, now=None):
    """Write fetched rows. Returns a result dict. `new_df` may be None (fetch failed)."""
    new_df = drop_incomplete(clean(new_df), now)
    if new_df.empty:
        raise DataError("no usable rows after cleaning")
    if last_date is None:
        n = _store(conn, symbol, new_df, replace=True)
        return {"symbol": symbol, "status": "ok", "rows": n, "full_refresh": True}
    stored = _stored_adj(conn, symbol, last_date - dt.timedelta(days=OVERLAP_DAYS))
    revised = any(abs(float(r.adj_close) / stored[d.date()] - 1) > 0.001
                  for d, r in new_df.iterrows() if d.date() in stored)
    if revised:                                     # split / bonus / dividend -> rebuild
        full = drop_incomplete(clean(fetcher(yahoo, None)), now)
        n = _store(conn, symbol, full, replace=True)
        return {"symbol": symbol, "status": "ok", "rows": n, "full_refresh": True}
    fresh = new_df[new_df.index.date > last_date]
    n = _store(conn, symbol, new_df)                # upsert overlap + new rows
    return {"symbol": symbol, "status": "ok", "rows": len(fresh), "full_refresh": False}


def update_all(conn, symbols=None, fetcher=None, workers=6, progress=None, now=None):
    """Fetch in parallel, write sequentially. Failures are recorded, never raised."""
    fetcher = fetcher or fetch_yahoo
    with db.dict_cursor(conn) as cur:
        if symbols:
            cur.execute("SELECT symbol, yahoo, last_date FROM symbols WHERE symbol = ANY(%s) ORDER BY symbol",
                        ([s.upper() for s in symbols],))
        else:
            cur.execute("SELECT symbol, yahoo, last_date FROM symbols ORDER BY symbol")
        plan = cur.fetchall()

    def job(row):
        start = None
        if row["last_date"] is not None:
            start = (row["last_date"] - dt.timedelta(days=OVERLAP_DAYS)).isoformat()
        try:
            return row, fetcher(row["yahoo"], start), None
        except Exception as e:
            return row, None, str(e)

    results = []
    with ThreadPoolExecutor(max_workers=workers) as ex:
        for i, (row, df, err) in enumerate(ex.map(job, plan), 1):
            try:
                if err:
                    raise DataError(err)
                results.append(apply_update(conn, row["symbol"], df, row["last_date"], fetcher, row["yahoo"], now))
            except Exception as e:
                conn.rollback()
                _mark_error(conn, row["symbol"], str(e))
                results.append({"symbol": row["symbol"], "status": "error", "error": str(e)})
            if progress:
                progress(i, len(plan), row["symbol"])
    return results


def load_frames(conn, symbols=None):
    """symbol -> adjusted OHLCV DataFrame (DatetimeIndex)."""
    q = "SELECT symbol, d, open, high, low, close, adj_close, volume FROM candles"
    args = []
    if symbols:
        q += " WHERE symbol = ANY(%s)"
        args.append(list(symbols))
    q += " ORDER BY symbol, d"
    with conn.cursor() as cur:
        cur.execute(q, args)
        rows = cur.fetchall()
    if not rows:
        return {}
    df = pd.DataFrame(rows, columns=["symbol", "d", "open", "high", "low", "close", "adj_close", "volume"])
    out = {}
    for sym, g in df.groupby("symbol", sort=True):
        f = g["adj_close"] / g["close"]
        a = pd.DataFrame({"Open": g["open"] * f, "High": g["high"] * f, "Low": g["low"] * f,
                          "Close": g["adj_close"], "Volume": g["volume"]})
        a.index = pd.to_datetime(g["d"].values)
        out[sym] = a.astype(float)
    return out
