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
PARAMS = {k: BT[k] for k in SIGNAL_DEFAULTS}        # same values the backtester uses
STOP_PCT = BT["stop_pct"] if BT["stop_type"] == "pct" else None   # None = no stop
FRESH_DAYS = 3                                      # how old the last complete weekly candle may be (calendar days)


def today_ist():
    return dt.datetime.now(ZoneInfo("Asia/Kolkata")).date()


def tg(text):
    chunk = ""
    for ln in text.split("\n") + [None]:
        if ln is None or len(chunk) + len(ln) + 1 > 3800:
            if chunk.strip():
                requests.post(f"https://api.telegram.org/bot{BOT_TOKEN}/sendMessage",
                              data={"chat_id": CHAT_ID, "text": chunk}, timeout=30)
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
    return [l.split("#")[0].strip().upper() for l in open(path) if l.split("#")[0].strip()]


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


def main():
    symbols = read_list("my_stocks.txt")
    holdings = read_holdings()
    tickers = [s + ".NS" for s in symbols]
    try:
        data = yf.download(tickers, period="3y", interval="1d", group_by="ticker",
                           auto_adjust=True, progress=False, threads=True)
    except Exception as e:
        tg(f"Weekly alert failed: {e}")
        sys.exit(1)

    buys, sells, checks, waits, stops, red_cross, missing, dates = [], [], [], [], [], [], [], []
    for s, t in zip(symbols, tickers):
        try:
            r = latest_signals(resample_bars(data[t].dropna(subset=["Close"]), TIMEFRAME), PARAMS)
        except Exception:
            r = None
        if r is None:
            missing.append(s)
            continue
        dates.append(r["date"])
        base = f"{s}  Close {r['close']:.2f}  EMA{PARAMS['ema_len']} {r['ema']:.2f} ({r['pct']:+.1f}%)"
        if r["crossed_up"]:
            note = ""
            if STOP_PCT:
                ref = round_down_tick(r["close"] * (1 - STOP_PCT / 100))
                note = f"  | stop about {ref:.2f} ({STOP_PCT:g}% below your fill)"
            buys.append((r["pct"], f"{base}  Vol {r['vratio']:.1f}x{note}"))
        elif r["cross_any"] and PARAMS["require_green"] and not r["green"]:
            red_cross.append(s)
        entry = holdings.get(s)
        advice = sell_advice(r, entry) if (not holdings or s in holdings) else None
        if advice:
            level, why = advice
            {"SELL": sells, "CHECK": checks, "WAIT": waits}[level].append((r["pct"], f"{base}  ({why})"))
        if STOP_PCT and entry:
            stop = round_down_tick(entry * (1 - STOP_PCT / 100))
            if r["low"] <= stop:
                stops.append((s, entry, stop, r["low"], r["close"]))

    if not dates:
        tg("Weekly alert: no data for any stock.")
        return
    last_bar = max(dates)
    age = (today_ist() - last_bar.date()).days
    if age > FRESH_DAYS and not os.environ.get("FORCE"):
        print(f"Last complete weekly candle ended {last_bar:%d-%b-%Y} ({age} days ago): nothing new, no message sent.")
        return

    kind = "Heikin Ashi" if PARAMS["candle"] == "HA" else "regular"
    msg = f"Weekly signals v1 - {kind} candles, {PARAMS['ema_len']} EMA\nWeek ending: {last_bar:%a %d-%b-%Y}\n"
    green_txt = " on a green candle" if PARAMS["require_green"] else ""
    msg += f"\n=== BUY: week closed above the {PARAMS['ema_len']} EMA{green_txt} ({len(buys)}) ===\n"
    msg += "Buy at the next week's open (Monday).\n" if buys else ""
    msg += "\n".join(t for _, t in sorted(buys, reverse=True)) if buys else "none"
    msg += f"\n\n=== SELL ({len(sells)}) ===\n"
    msg += "\n".join(t for _, t in sorted(sells)) if sells else "none"
    if checks:
        msg += f"\n\n=== CHECK your buy price ({len(checks)}) ===\n" + "\n".join(t for _, t in sorted(checks))
    if waits:
        msg += f"\n\n=== HOLD: in profit, waiting ({len(waits)}) ===\n" + "\n".join(t for _, t in sorted(waits))
    if stops:
        msg += f"\n\n=== STOP-LOSS touched this week ({len(stops)}) ===\n"
        msg += "\n".join(f"{s}  entry {e:.2f}  stop {st:.2f}  week low {lo:.2f}  close {c:.2f}"
                         for s, e, st, lo, c in stops)
    if red_cross:
        msg += f"\n\nCrossed above the EMA on a red candle, skipped: {', '.join(red_cross)}"
    if missing:
        msg += f"\n\nNo data for: {', '.join(missing)}"
    tg(msg)


if __name__ == "__main__":
    main()
