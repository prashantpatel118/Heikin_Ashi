"""Weekly Telegram alert. Uses the SAME signal code and settings as the backtester (ema_backtester/), on WEEKLY candles.
Run it on Saturday morning, after Friday's weekly candle is complete (github_workflows/weekly.yml).

Rules (the backtester's defaults, on weekly Heikin Ashi candles):
  BUY   the week's close finishes above the 20 EMA (last week's close was at or below it) on a GREEN candle.
        You buy at the next week's open (Monday). No stop-loss by default on weekly bars.
  SELL  profit-aware: after 3 red candles in a row, sell if the trade is at a loss (close at or below your buy price);
        if it is in profit keep holding until 5 red candles in a row OR a close more than 5% below the 20 EMA,
        whichever comes first. The buy price comes from holdings.txt; without one the alert tells you what to check.
        You sell at the next week's open.
  STOP  only if you set a stop below (WEEKLY["stop_type"] = "pct"): for stocks you hold, the week's low touched it.

If the last complete weekly candle is more than 3 days old, nothing is sent (set FORCE=1 to send anyway, for a manual test).

Needs only: requests, pandas, numpy, yfinance  (no Flask, no Postgres).  Secrets: BOT_TOKEN, CHAT_ID.
Files: my_stocks.txt (one symbol per line); optional holdings.txt: "SYMBOL" or "SYMBOL,buy_price" per line.
"""
import datetime as dt
import os
import sys
from zoneinfo import ZoneInfo

import pandas as pd
import requests
import yfinance as yf

from ema_backtester.config import DEFAULTS as BT
from ema_backtester.costs import round_down_tick
from ema_backtester.data import clean, drop_incomplete, load_symbol_map
from ema_backtester.signals import SIGNAL_DEFAULTS, latest_signals
from ema_backtester.timeframe import resample_bars

IST = ZoneInfo("Asia/Kolkata")
FRESH_DAYS = 3
STALE_SYMBOL_DAYS = 10  # flag any symbol lagging more than ~1.5 weeks behind max_bar


def to_adjusted_frame(df: pd.DataFrame) -> pd.DataFrame:
    """Match data.py load_frames() scaling on fetched daily OHLCV."""
    d = clean(df)
    if d.empty:
        return d
    factor = d["adj_close"] / d["close"]
    out = pd.DataFrame(
        {
            "Open": d["open"] * factor,
            "High": d["high"] * factor,
            "Low": d["low"] * factor,
            "Close": d["adj_close"],
            "Volume": d["volume"],
        },
        index=d.index,
    )
    return out.astype(float)


def fetch_latest_daily(symbols: list[str], symbol_map: dict[str, str], now: dt.datetime) -> dict[str, pd.DataFrame]:
    """Fetch recent daily bars via yf.Ticker.history (same path as data.py) with clean + drop_incomplete."""
    frames: dict[str, pd.DataFrame] = {}
    start = (now.date() - dt.timedelta(days=3 * 365)).isoformat()
    for sym in symbols:
        yahoo = symbol_map.get(sym, f"{sym}.NS")
        try:
            raw = yf.Ticker(yahoo).history(
                start=start, interval="1d", auto_adjust=False, actions=False
            )
            if raw is None or raw.empty:
                continue
            renamed = raw.rename(
                columns={
                    "Open": "open",
                    "High": "high",
                    "Low": "low",
                    "Close": "close",
                    "Adj Close": "adj_close",
                    "Volume": "volume",
                }
            )
            idx = pd.to_datetime(renamed.index)
            if getattr(idx, "tz", None) is not None:
                idx = idx.tz_localize(None)
            renamed.index = idx.normalize()
            trimmed = drop_incomplete(renamed, now=now)
            adj = to_adjusted_frame(trimmed)
            if not adj.empty:
                frames[sym] = adj
        except Exception:
            continue
    return frames
