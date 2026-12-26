"""Shared signal logic. Used by BOTH the backtester and the live Telegram alert.

Pure pandas/numpy: no database, no network, no Flask. Keep it that way so the
GitHub Actions alert can import it with only pandas + numpy installed.

Conventions (all explicit):
  * A signal is evaluated on a CLOSED daily bar and belongs to that bar.
  * BUY  = close[t] > EMA[t]  AND  close[t-1] <= EMA[t-1]   (cross up, once)
  * GREEN = Heikin Ashi (HA close > HA open) or regular (close > open). A doji is neither
           red nor green.
  * With require_green (default ON) a BUY needs the crossing candle itself to be green.
  * RED  = Heikin Ashi (HA close < HA open) or regular (close < open).
           A doji (equal open/close) is NOT red.
  * SELL = the Nth red candle in a row forms on bar t:
           red[t-N+1..t] all red AND red[t-N] not red (does not repeat on the
           N+1-th, N+2-th... red).
  * The first `warmup` bars of history never produce signals.
"""
import numpy as np
import pandas as pd

SIGNAL_DEFAULTS = {
    "candle": "HA",          # "HA" or "regular"
    "ema_len": 20,
    "red_count": 3,
    "require_green": True,   # the candle that crosses above the EMA must be green
    "warmup": 60,
    "use_volume": False, "vol_mult": 1.5,
    "use_rsi": False, "rsi_min": 50,
    "use_trend": False, "trend_len": 50,
}


def ema(series, n):
    """EMA with adjust=False; the first close seeds the average."""
    return series.ewm(span=n, adjust=False).mean()


def heikin_ashi(df):
    """HA candles. HA_close=(O+H+L+C)/4, HA_open[0]=(O+C)/2 of the first bar,
    HA_open[t]=(HA_open[t-1]+HA_close[t-1])/2."""
    o = df["Open"].to_numpy(float)
    h = df["High"].to_numpy(float)
    l = df["Low"].to_numpy(float)
    c = df["Close"].to_numpy(float)
    n = len(df)
    hc = (o + h + l + c) / 4.0
    ho = np.empty(n)
    if n:
        ho[0] = (o[0] + c[0]) / 2.0
    for i in range(1, n):
        ho[i] = (ho[i - 1] + hc[i - 1]) / 2.0
    hh = np.maximum.reduce([h, ho, hc]) if n else h
    hl = np.minimum.reduce([l, ho, hc]) if n else l
    return pd.DataFrame({"Open": ho, "High": hh, "Low": hl, "Close": hc}, index=df.index)


def red_flags(df, candle="HA"):
    if candle == "regular":
        return (df["Close"] < df["Open"])
    ha = heikin_ashi(df)
    return (ha["Close"] < ha["Open"])


def green_flags(df, candle="HA"):
    if candle == "regular":
        return (df["Close"] > df["Open"])
    ha = heikin_ashi(df)
    return (ha["Close"] > ha["Open"])


def red_streak(red):
    """Number of red candles in a row ending at each bar (0 on a bar that is not red)."""
    r = red.astype(bool)
    return r.astype(int).groupby((~r).cumsum()).cumsum()


def nth_red(red, n):
    """True only on the bar where the n-th consecutive red forms."""
    r = red.astype(bool)
    run = r.rolling(n).sum() == n
    before_not_red = ~(r.shift(n).fillna(False).astype(bool))
    return (run & before_not_red).fillna(False)


def rsi(close, n=14):
    d = close.diff()
    ag = d.clip(lower=0).ewm(alpha=1 / n, adjust=False).mean()
    al = (-d.clip(upper=0)).ewm(alpha=1 / n, adjust=False).mean()
    out = 100 - 100 / (1 + ag / al)
    return out.where(al != 0, 100.0).where(~((ag == 0) & (al == 0)), 50.0)


def atr(df, n=14):
    pc = df["Close"].shift()
    tr = pd.concat([df["High"] - df["Low"], (df["High"] - pc).abs(),
                    (df["Low"] - pc).abs()], axis=1).max(axis=1)
    return tr.ewm(alpha=1 / n, adjust=False).mean()


def compute_signals(df, params=None):
    """Return a DataFrame (same index as df) with indicator columns and the
    boolean `buy` / `sell` signal columns. `df` needs Open/High/Low/Close/Volume."""
    p = dict(SIGNAL_DEFAULTS)
    if params:
        p.update({k: v for k, v in params.items() if k in SIGNAL_DEFAULTS})
    close = df["Close"]
    e = ema(close, p["ema_len"])
    cross_up = (close > e) & (close.shift(1) <= e.shift(1))
    red = red_flags(df, p["candle"])
    green = green_flags(df, p["candle"])
    sell = nth_red(red, p["red_count"])

    vavg = df["Volume"].shift(1).rolling(20).mean()
    vratio = df["Volume"] / vavg
    r = rsi(close, 14)
    trend = ema(close, p["trend_len"])

    buy = cross_up.copy()
    if p["require_green"]:
        buy &= green
    if p["use_volume"]:
        buy &= vratio > p["vol_mult"]
    if p["use_rsi"]:
        buy &= r > p["rsi_min"]
    if p["use_trend"]:
        buy &= close > trend

    ok = pd.Series(np.arange(len(df)) >= p["warmup"], index=df.index)
    out = pd.DataFrame({
        "ema": e, "red": red, "streak": red_streak(red), "green": green, "cross_up": cross_up.fillna(False),
        "buy": (buy & ok).fillna(False), "sell": (sell & ok).fillna(False),
        "rsi": r, "atr": atr(df, 14), "vratio": vratio, "trend": trend,
    }, index=df.index)
    return out


def latest_signals(df, params=None):
    """What the live daily alert needs: the signal state on the last bar."""
    p = dict(SIGNAL_DEFAULTS)
    if params:
        p.update({k: v for k, v in params.items() if k in SIGNAL_DEFAULTS})
    df = df.dropna(subset=["Open", "High", "Low", "Close"])
    if len(df) <= p["warmup"]:
        return None
    sig = compute_signals(df, p)
    last = sig.iloc[-1]
    n = p["red_count"]
    return {
        "crossed_up": bool(last["buy"]), "three_red": bool(last["sell"]), "streak": int(last["streak"]),
        "cross_any": bool(last["cross_up"]), "green": bool(last["green"]),
        "close": float(df["Close"].iloc[-1]), "low": float(df["Low"].iloc[-1]), "ema": float(last["ema"]),
        "pct": float((df["Close"].iloc[-1] / last["ema"] - 1) * 100),
        "vratio": float(last["vratio"]) if pd.notna(last["vratio"]) else float("nan"),
        "date": df.index[-1], "red_from": df.index[-n],
    }
