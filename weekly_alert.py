"""Weekly Telegram alert. Uses the SAME signal code and settings as the backtester (ema_backtester/), on WEEKLY candles.
Run it on Saturday morning, after Friday's weekly candle is complete (github_workflows/weekly.yml).

Rules (the backtester's defaults, on weekly Heikin Ashi candles):
  BUY   the week's close finishes above the 20 EMA (last week's close was at or below it) on a GREEN candle.
        You buy at the next week's open (Monday). No stop-loss by default on weekly bars.
  SELL  profit-aware (ONLY for stocks in holdings.txt): after 3 red candles in a row, sell if the trade is at a
        loss (close at or below your buy price); if it is in profit keep holding until 5 red candles in a row OR
        a close more than 5% below the 20 EMA, whichever comes first.
  STOP  only if you set a stop below (WEEKLY["stop_type"] = "pct"): for stocks you hold, the week's low touched it.

If the last complete weekly candle is more than 3 days old, nothing is sent (set FORCE=1 to send anyway, for a manual test).

Needs only: requests, pandas, numpy, yfinance  (no Flask, no Postgres).  Secrets: BOT_TOKEN, CHAT_ID.
Files: my_stocks.txt (one symbol per line); optional holdings.txt: "SYMBOL" or "SYMBOL,buy_price" per line.
"""
import csv
import datetime as dt
import os
import sys
from zoneinfo import ZoneInfo

import pandas as pd
import requests
import yfinance as yf

from ema_backtester.config import DEFAULTS as BT
from ema_backtester.costs import round_down_tick
from ema_backtester.signals import SIGNAL_DEFAULTS, latest_signals
from ema_backtester.timeframe import resample_bars

BOT_TOKEN = os.environ.get("BOT_TOKEN", "")
CHAT_ID = os.environ.get("CHAT_ID", "")
# The backtester's settings, switched to weekly bars. In the app choose Time frame = Weekly and Stop-loss = None to get
# exactly these results. A 2.5% stop only suits daily bars; if you use a stop on weekly bars set it here AND in the app.
WEEKLY = {"timeframe": "weekly", "warmup": 40, "stop_type": "none"}
BT = {**BT, **WEEKLY}
TIMEFRAME = "weekly"
PARAMS = {k: BT[k] for k in SIGNAL_DEFAULTS}
STOP_PCT = BT["stop_pct"] if BT["stop_type"] == "pct" else None
FRESH_DAYS = 3
STALE_SYMBOL_DAYS = 10
IST = ZoneInfo("Asia/Kolkata")
COLS = ["open", "high", "low", "close", "adj_close", "volume"]


def now_ist():
    return dt.datetime.now(IST)


def tg(text):
    chunk = ""
    for ln in text.split("\n") + [None]:
        if ln is None or len(chunk) + len(ln) + 1 > 3800:
            if chunk.strip():
                requests.post(
                    f"https://api.telegram.org/bot{BOT_TOKEN}/sendMessage",
                    data={"chat_id": CHAT_ID, "text": chunk},
                    timeout=30,
                )
            chunk = ""
        if ln is not None:
            chunk += ln + "\n"


def sell_advice(r, entry):
    """The sell rule applied to the latest candle of one stock. `r` comes from latest_signals, `entry` is the
    buy price from holdings.txt or None. Returns None, or (level, text) with level SELL, CHECK or WAIT."""
    rc, s = PARAMS["red_count"], r["streak"]
    if not BT["profit_exit"]:
        return ("SELL", f"{rc} reds since {r['red_from']:%d-%b}") if r["three_red"] else None
    if s < rc:
        return None
    reds, pct = BT["profit_reds"], BT["profit_below_ema_pct"]
    far = pct > 0 and r["close"] < r["ema"] * (1 - pct / 100.0)
    limits = f"{reds} reds" + (f" or a close {pct:g}% below the EMA" if pct > 0 else "")
    if entry is not None:
        if r["close"] <= entry:
            return ("SELL", f"{s} reds and at a loss (close {r['close']:.2f}, your buy {entry:.2f})")
        if s >= reds:
            return ("SELL", f"{s} reds in a row, in profit: the wait is over")
        if far:
            return ("SELL", f"{s} reds, in profit, but the close is more than {pct:g}% below the EMA")
        return ("WAIT", f"{s} reds, in profit ({(r['close'] / entry - 1) * 100:+.1f}%): holding until {limits}")
    if s >= reds:
        return ("SELL", f"{s} reds in a row")
    if far:
        return ("SELL", f"{s} reds and a close more than {pct:g}% below the EMA")
    return ("CHECK", f"{s} reds: sell if you are at a loss; if in profit wait for {limits}")


def read_list(path):
    if not os.path.exists(path):
        return []
    return [line.split("#")[0].strip().upper() for line in open(path) if line.split("#")[0].strip()]


def read_holdings(path="holdings.txt"):
    """{symbol: entry_price or None}. Lines: SYMBOL  or  SYMBOL,entry_price"""
    out = {}
    for line in read_list(path):
        parts = [x.strip() for x in line.split(",")]
        price = None
        if len(parts) > 1 and parts[1]:
            try:
                price = float(parts[1])
            except ValueError:
                price = None
        out[parts[0]] = price
    return out


def load_symbol_map(path="symbol_map.csv"):
    mapping = {}
    if path and os.path.exists(path):
        with open(path, newline="") as f:
            for row in csv.reader(f):
                if len(row) >= 2 and row[0].strip() and not row[0].startswith("#"):
                    mapping[row[0].strip().upper()] = row[1].strip()
    return mapping


def clean(df):
    df = df.copy()
    df = df[~df.index.duplicated(keep="last")].sort_index()
    df = df.dropna(subset=["open", "high", "low", "close", "adj_close"])
    df = df[(df[["open", "high", "low", "close", "adj_close"]] > 0).all(axis=1)]
    df = df[df["high"] >= df["low"]]
    df["volume"] = df["volume"].fillna(0)
    return df


def drop_incomplete(df, now=None):
    now = now or now_ist()
    if len(df) and df.index[-1].date() == now.date() and now.weekday() < 5 \
            and now.time() < dt.time(15, 45):
        return df.iloc[:-1]
    return df


def fetch_adjusted_daily(yahoo, start, now):
    raw = yf.Ticker(yahoo).history(start=start, interval="1d", auto_adjust=False, actions=False)
    if raw is None or raw.empty:
        return None
    df = raw.rename(
        columns={
            "Open": "open",
            "High": "high",
            "Low": "low",
            "Close": "close",
            "Adj Close": "adj_close",
            "Volume": "volume",
        }
    )
    idx = pd.to_datetime(df.index)
    if getattr(idx, "tz", None) is not None:
        idx = idx.tz_localize(None)
    df.index = idx.normalize()
    df = drop_incomplete(clean(df[COLS]), now=now)
    if df.empty:
        return None
    factor = df["adj_close"] / df["close"]
    adj = pd.DataFrame(
        {
            "Open": df["open"] * factor,
            "High": df["high"] * factor,
            "Low": df["low"] * factor,
            "Close": df["adj_close"],
            "Volume": df["volume"],
        },
        index=df.index,
    )
    return adj.astype(float)


def main():
    now = now_ist()
    symbols = read_list("my_stocks.txt")
    holdings = read_holdings()
    symbol_map = load_symbol_map("symbol_map.csv")
    all_symbols = list(dict.fromkeys(symbols + list(holdings.keys())))
    start = (now.date() - dt.timedelta(days=3 * 365)).isoformat()

    frames = {}
    missing = []
    for sym in all_symbols:
        yahoo = symbol_map.get(sym, f"{sym}.NS")
        try:
            adj = fetch_adjusted_daily(yahoo, start, now)
        except Exception:
            adj = None
        if adj is None or adj.empty:
            missing.append(sym)
        else:
            frames[sym] = adj

    buys, sells, checks, waits, stops, red_cross, bar_dates = [], [], [], [], [], [], {}
    for sym in symbols:
        adj = frames.get(sym)
        if adj is None:
            continue
        try:
            r = latest_signals(resample_bars(adj, TIMEFRAME), PARAMS)
        except Exception:
            r = None
        if r is None:
            missing.append(sym)
            continue
        bar_dates[sym] = r["date"]
        base = f"{sym}  Close {r['close']:.2f}  EMA{PARAMS['ema_len']} {r['ema']:.2f} ({r['pct']:+.1f}%)"
        if r["crossed_up"]:
            note = ""
            if STOP_PCT:
                ref = round_down_tick(r["close"] * (1 - STOP_PCT / 100))
                note = f"  | stop about {ref:.2f} ({STOP_PCT:g}% below your fill)"
            buys.append((r["pct"], f"{base}  Vol {r['vratio']:.1f}x{note}"))
        elif r["cross_any"] and PARAMS["require_green"] and not r["green"]:
            red_cross.append(sym)

    for sym, entry in holdings.items():
        adj = frames.get(sym)
        if adj is None:
            if sym not in missing:
                missing.append(sym)
            continue
        try:
            r = latest_signals(resample_bars(adj, TIMEFRAME), PARAMS)
        except Exception:
            r = None
        if r is None:
            if sym not in missing:
                missing.append(sym)
            continue
        bar_dates[sym] = r["date"]
        base = f"{sym}  Close {r['close']:.2f}  EMA{PARAMS['ema_len']} {r['ema']:.2f} ({r['pct']:+.1f}%)"
        advice = sell_advice(r, entry)
        if advice:
            level, why = advice
            {"SELL": sells, "CHECK": checks, "WAIT": waits}[level].append((r["pct"], f"{base}  ({why})"))
        if STOP_PCT and entry:
            stop = round_down_tick(entry * (1 - STOP_PCT / 100))
            if r["low"] <= stop:
                stops.append((sym, entry, stop, r["low"], r["close"]))

    if not bar_dates:
        tg("Weekly alert: no data for any stock.")
        return

    last_bar = max(bar_dates.values())
    age = (now.date() - last_bar.date()).days
    if age > FRESH_DAYS and not os.environ.get("FORCE"):
        print(f"Last complete weekly candle ended {last_bar:%d-%b-%Y} ({age} days ago): nothing new, no message sent.")
        return

    stale = [
        f"{sym} ({d:%d-%b})"
        for sym, d in sorted(bar_dates.items())
        if (last_bar.date() - d.date()).days > STALE_SYMBOL_DAYS
    ]

    kind = "Heikin Ashi" if PARAMS["candle"] == "HA" else "regular"
    msg = (
        f"Weekly signals v1 - {kind} candles, {PARAMS['ema_len']} EMA\n"
        f"Week ending: {last_bar:%a %d-%b-%Y} (run {now:%d-%b %H:%M} IST)\n"
    )
    green_txt = " on a green candle" if PARAMS["require_green"] else ""
    msg += f"\n=== BUY: week closed above the {PARAMS['ema_len']} EMA{green_txt} ({len(buys)}) ===\n"
    msg += "Buy at the next week's open (Monday).\n" if buys else ""
    msg += "\n".join(text for _, text in sorted(buys, reverse=True)) if buys else "none"

    msg += f"\n\n=== HOLDINGS SELL ({len(sells)}) ===\n"
    if not holdings:
        msg += "holdings.txt is empty"
    else:
        msg += "\n".join(text for _, text in sorted(sells)) if sells else "none"

    if checks:
        msg += f"\n\n=== HOLDINGS CHECK buy price ({len(checks)}) ===\n" + "\n".join(text for _, text in sorted(checks))
    if waits:
        msg += f"\n\n=== HOLDINGS HOLD: in profit, waiting ({len(waits)}) ===\n" + "\n".join(text for _, text in sorted(waits))
    if stops:
        msg += f"\n\n=== HOLDINGS STOP-LOSS touched this week ({len(stops)}) ===\n"
        msg += "\n".join(
            f"{sym}  entry {e:.2f}  stop {st:.2f}  week low {lo:.2f}  close {c:.2f}"
            for sym, e, st, lo, c in stops
        )
    if red_cross:
        msg += f"\n\nCrossed above the EMA on a red candle, skipped: {', '.join(sorted(set(red_cross)))}"
    if stale:
        msg += f"\n\nLagging symbols (>{STALE_SYMBOL_DAYS}d behind): {', '.join(stale)}"
    if missing:
        msg += f"\n\nNo data for: {', '.join(sorted(set(missing)))}"
    tg(msg)


if __name__ == "__main__":
    main()