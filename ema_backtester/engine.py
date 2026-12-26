"""Trade simulation for ONE symbol on daily bars. No database, no Flask.

Explicit rules (the UI "Rules" tab prints the same text):
  * Signals are computed on closed bars. In `next_open` mode a signal on bar t is
    filled at the OPEN of bar t+1 (no look-ahead). In `same_close` mode it is
    filled at the CLOSE of bar t (optimistic: you cannot know the close in advance).
  * One long position per stock. A BUY while in a position is ignored.
  * If an exit signal and a fresh buy signal fall on the same bar, the exit is
    taken and the buy is ignored (toggle: ignore_buy_on_exit_bar). With the
    toggle off, the position is exited and re-entered on the same fill.
  * Stop-loss (optional) is checked every bar after entry, including the entry
    bar when filled at the open. If low <= stop, the fill is min(stop, open),
    so a gap down fills at the open, not at the stop.
  * Sell rule (profit_exit on, the default). While the current red-candle streak is at least `red_count`:
      - trade NOT in profit (the bar's close is at or below the entry price): sell;
      - trade in profit: keep holding, and sell when the streak reaches `profit_reds` red candles OR the
        bar's close is more than `profit_below_ema_pct` percent below the EMA, whichever comes first.
    A green candle ends the streak (nothing is sold until a new streak reaches `red_count`). A trade that
    slips from profit into loss while the streak is still running is sold at that bar. With profit_exit off the
    sell is the original one: the `red_count`-th red candle in a row.
  * A signal on the very last bar in next_open mode cannot be filled: it is
    reported as "pending" and never counted as a trade.
  * A position still open on the last bar is marked at that close, flagged
    status="open" and charged estimated exit costs.
  * If the rupee amount cannot buy even one share, the signal is skipped and
    listed under `skipped`.
"""
import math

import pandas as pd

from . import costs
from .signals import compute_signals


def _build_trade(symbol, pos, exit_i, exit_raw, reason, df, p, status="closed", exit_at_open=False):
    dates = df.index
    odates = pd.DatetimeIndex(df["OpenDate"]) if "OpenDate" in df.columns else df.index    # first trading day of each bar
    entry_day = odates[pos["entry_i"]] if pos.get("at_open") else dates[pos["entry_i"]]
    exit_day = odates[exit_i] if exit_at_open else dates[exit_i]
    entry_raw = pos["entry_raw"]
    bf = costs.buy_fill(entry_raw, p)
    sf = costs.sell_fill(exit_raw, p)
    qty = pos["qty"]
    gross = (exit_raw - entry_raw) * qty
    slippage = ((bf - entry_raw) + (exit_raw - sf)) * qty
    ch = costs.charges(bf * qty, sf * qty, p)
    net = (sf - bf) * qty - ch["total"]
    bars = exit_i - pos["entry_i"]
    return {
        "symbol": symbol, "status": status, "exit_reason": reason,
        "entry_date": entry_day.strftime("%Y-%m-%d"),
        "exit_date": exit_day.strftime("%Y-%m-%d"),
        "entry_bar": dates[pos["entry_i"]].strftime("%Y-%m-%d"),     # bar labels (close dates), used by the chart
        "exit_bar": dates[exit_i].strftime("%Y-%m-%d"),
        "entry_signal_date": dates[pos["signal_i"]].strftime("%Y-%m-%d"),
        "exit_signal_date": (dates[pos["exit_signal_i"]].strftime("%Y-%m-%d")
                             if pos.get("exit_signal_i") is not None else None),
        "trigger_dates": pos.get("trigger_dates") or [],
        "entry_raw": round(entry_raw, 4), "exit_raw": round(exit_raw, 4),
        "entry_price": bf, "exit_price": sf, "qty": qty,
        "bars_held": bars,
        "holding_days": (exit_day - entry_day).days,
        "gross": round(gross, 2), "slippage": round(slippage, 2),
        "charges": ch, "net": round(net - 0.0, 2),
        "whipsaw": bool(status == "closed" and net < 0 and bars <= p["whipsaw_bars"]),
        "stop": pos["stop"],
    }


def simulate(symbol, df, sig, p):
    """Return (trades, pending, skipped) for one symbol."""
    n = len(df)
    o = df["Open"].to_numpy(float)
    l = df["Low"].to_numpy(float)
    c = df["Close"].to_numpy(float)
    atr = sig["atr"].to_numpy(float)
    buy = sig["buy"].to_numpy(bool)
    sell = sig["sell"].to_numpy(bool)
    streak = sig["streak"].to_numpy(float) if "streak" in sig.columns else None
    ema_arr = sig["ema"].to_numpy(float) if "ema" in sig.columns else None
    dyn = bool(p.get("profit_exit")) and streak is not None and ema_arr is not None
    reds_profit = int(p.get("profit_reds", 5))
    below_pct = float(p.get("profit_below_ema_pct", 5.0))
    dyn_kind, dyn_len = {}, {}          # per signal bar: why the profit-aware rule sold, and how long the streak was
    nxt = p["fill_mode"] == "next_open"
    rc = p["red_count"]

    def reason_of(i):
        return dyn_kind.get(i, "red_streak")

    def exit_decision(i):
        """Does the open position get sold on the close of bar i?"""
        if not dyn:
            return bool(sell[i])
        s_ = int(streak[i]) if streak[i] == streak[i] else 0
        if s_ < rc:
            return False
        if c[i] <= pos["entry_raw"]:
            kind = "red_streak"                                   # not in profit: sell after the usual red candles
        elif s_ >= reds_profit:
            kind = "red_streak_profit"                            # in profit: the longer streak is complete
        elif below_pct > 0 and c[i] < ema_arr[i] * (1 - below_pct / 100.0):
            kind = "below_ema"                                    # in profit: price is far enough below the EMA
        else:
            return False
        dyn_kind[i], dyn_len[i] = kind, s_
        return True

    trades, pending, skipped = [], [], []
    pos = None
    orders = []  # executed at the open of the next bar

    def open_pos(i, raw, signal_i, at_open):
        bf = costs.buy_fill(raw, p)
        qty = p["qty"] if p["sizing"] == "qty" else int(math.floor(p["amount"] / bf))
        if qty < 1:
            skipped.append({"symbol": symbol, "date": df.index[signal_i].strftime("%Y-%m-%d"),
                            "reason": "amount too small for one share"})
            return None
        stop = None
        if p["stop_type"] == "pct":
            stop = costs.round_down_tick(raw * (1 - p["stop_pct"] / 100.0))
        elif p["stop_type"] == "atr" and atr[signal_i] == atr[signal_i]:
            stop = costs.round_down_tick(raw - p["stop_atr"] * atr[signal_i])
        if stop is not None and stop <= 0:
            stop = None
        return {"entry_i": i, "entry_raw": raw, "qty": qty, "stop": stop, "signal_i": signal_i, "at_open": at_open}

    def close_pos(i, raw, reason, exit_signal_i=None, at_open=False):
        nonlocal pos
        pos["exit_signal_i"] = exit_signal_i
        if reason in ("red_streak", "red_streak_profit", "below_ema") and exit_signal_i is not None:
            n_red = dyn_len.get(exit_signal_i, rc)
            pos["trigger_dates"] = [df.index[k].strftime("%Y-%m-%d")
                                    for k in range(exit_signal_i - n_red + 1, exit_signal_i + 1)]
        trades.append(_build_trade(symbol, pos, i, raw, reason, df, p, exit_at_open=at_open))
        pos = None

    for i in range(n):
        # 1) orders scheduled on the previous bar fill at this bar's open
        for kind, sig_i in orders:
            if kind == "exit" and pos is not None:
                close_pos(i, o[i], reason_of(sig_i), sig_i, at_open=True)
            elif kind == "entry" and pos is None:
                pos = open_pos(i, o[i], sig_i, True)
        orders = []

        # 2) stop-loss
        if pos is not None and pos["stop"] is not None and pos["entry_i"] <= i and l[i] <= pos["stop"]:
            close_pos(i, min(pos["stop"], o[i]), "stop_loss")

        # 3) signals at this bar's close
        if pos is not None:
            if exit_decision(i):
                if nxt:
                    if i + 1 < n:
                        orders.append(("exit", i))
                    else:
                        pending.append({"symbol": symbol, "side": "SELL",
                                        "signal_date": df.index[i].strftime("%Y-%m-%d")})
                else:
                    close_pos(i, c[i], reason_of(i), i)
                if buy[i] and not p["ignore_buy_on_exit_bar"]:
                    if nxt:
                        if i + 1 < n:
                            orders.append(("entry", i))
                        else:
                            pending.append({"symbol": symbol, "side": "BUY",
                                            "signal_date": df.index[i].strftime("%Y-%m-%d")})
                    else:
                        pos = open_pos(i, c[i], i, False)
        elif buy[i]:
            if nxt:
                if i + 1 < n:
                    orders.append(("entry", i))
                else:
                    pending.append({"symbol": symbol, "side": "BUY",
                                    "signal_date": df.index[i].strftime("%Y-%m-%d")})
            else:
                pos = open_pos(i, c[i], i, False)

    if pos is not None:
        t = _build_trade(symbol, pos, n - 1, c[n - 1], "open", df, p, status="open")
        trades.append(t)
    for k, t in enumerate(trades, 1):
        t["trade_no"] = k          # which cross for this stock (1st, 2nd, ...)
    return trades, pending, skipped


_SIG_KEYS = ("candle", "ema_len", "red_count", "require_green", "warmup", "use_volume", "vol_mult",
             "use_rsi", "rsi_min", "use_trend", "trend_len")
_SIG_CACHE = {}
_SIG_CACHE_MAX = 4000


def _signals_cached(symbol, df, p):
    """Signals do not depend on stops, dates, fills or costs, so repeated runs over the same prices
    (research grids, train/test splits) reuse them. The key includes a fingerprint of the prices."""
    fp = (symbol, len(df), df.index[0], df.index[-1], round(float(df["Close"].iloc[-1]), 6),
          round(float(df["Close"].sum()), 4), round(float(df["Open"].sum()), 4))
    key = (fp,) + tuple(p.get(k) for k in _SIG_KEYS)
    sig = _SIG_CACHE.get(key)
    if sig is None:
        if len(_SIG_CACHE) >= _SIG_CACHE_MAX:
            _SIG_CACHE.clear()
        sig = _SIG_CACHE[key] = compute_signals(df, p)
    return sig


def backtest_symbol(symbol, df, p):
    """Compute signals on the full history (so indicators are warm), restrict
    signals to [start_date, end_date], then simulate."""
    sig = _signals_cached(symbol, df, p)
    if p.get("end_date"):
        keep = df.index <= p["end_date"]
        df, sig = df[keep], sig[keep]
    if p.get("start_date"):
        before = df.index < p["start_date"]
        sig = sig.copy()
        sig.loc[before, ["buy", "sell"]] = False
    if len(df) == 0:
        return [], [], []
    return simulate(symbol, df, sig, p)


MIN_EXTRA_BARS = 10      # a stock needs warmup + this many bars (on the chosen time frame) to be tested


def run_universe(frames, p, resampled=False):
    """Backtest every stock. `frames` are DAILY frames; they are resampled to p["timeframe"] here
    (pass resampled=True if they already are, to avoid repeating the work).
    Returns dict(trades, pending, skipped, tested, short, dates)."""
    from .timeframe import resample_bars
    need = p["warmup"] + MIN_EXTRA_BARS
    trades, pending, skipped, tested, short, dates = [], [], [], [], [], set()
    for sym, daily in frames.items():
        df = daily if resampled else resample_bars(daily, p["timeframe"])
        if len(df) < need:
            short.append((sym, len(df), need))
            continue
        t, pe, sk = backtest_symbol(sym, df, p)
        trades += t
        pending += pe
        skipped += sk
        tested.append(sym)
        idx = df.index
        if p.get("start_date"):
            idx = idx[idx >= p["start_date"]]
        if p.get("end_date"):
            idx = idx[idx <= p["end_date"]]
        dates.update(idx)
    return {"trades": trades, "pending": pending, "skipped": skipped, "tested": tested,
            "short": short, "dates": dates, "need": need}
