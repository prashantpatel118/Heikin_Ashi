import numpy as np
import pandas as pd

from ema_backtester.config import DEFAULTS


def make_df(rows, start="2026-01-05"):
    """rows: list of (open, high, low, close[, volume]) on consecutive business days."""
    idx = pd.bdate_range(start=start, periods=len(rows))
    arr = [(r + (1_000_000,))[:5] for r in rows]
    return pd.DataFrame(arr, columns=["Open", "High", "Low", "Close", "Volume"], index=idx, dtype=float)


def flat_df(n, price=100.0):
    return make_df([(price, price + 1, price - 1, price)] * n)


def manual_sig(df, buy_idx=(), sell_idx=(), atr=1.0):
    n = len(df)
    sig = pd.DataFrame(index=df.index)
    sig["buy"] = [i in set(buy_idx) for i in range(n)]
    sig["sell"] = [i in set(sell_idx) for i in range(n)]
    sig["atr"] = atr
    return sig


def P(**kw):
    """Baseline for the older engine tests: no stop-loss and no green-candle requirement.
    Tests of the new defaults use config.DEFAULTS directly."""
    p = dict(DEFAULTS)
    p.update(stop_type="none", require_green=False)
    p.update(kw)
    return p


def random_df(n=300, seed=0):
    r = np.random.default_rng(seed)
    c = 100 + np.cumsum(r.normal(0, 1.5, n))
    c = np.abs(c) + 20
    o = c + r.normal(0, 0.7, n)
    h = np.maximum(o, c) + np.abs(r.normal(0, 0.6, n))
    l = np.minimum(o, c) - np.abs(r.normal(0, 0.6, n))
    v = r.integers(100_000, 1_000_000, n).astype(float)
    return pd.DataFrame({"Open": o, "High": h, "Low": l, "Close": c, "Volume": v},
                        index=pd.bdate_range("2024-01-01", periods=n))


def pattern_rows():
    """30 flat bars, 5 down, a jump through the 20-EMA, 3 red candles, flat again."""
    rows = [(100, 101, 99, 100)] * 30 + [(90, 91, 89, 90)] * 5
    rows += [(95, 106, 94, 105), (106, 108, 105, 107)]
    rows += [(107, 108, 104, 105), (105, 106, 102, 103), (103, 104, 100, 101)]
    rows += [(100, 101, 99, 100)] * 25
    return rows


def yahoo_frame(rows, start="2026-01-05", adj_factor=1.0, volume=1_000_000):
    idx = pd.bdate_range(start=start, periods=len(rows))
    df = pd.DataFrame([r[:4] for r in rows], columns=["open", "high", "low", "close"], index=idx, dtype=float)
    df["adj_close"] = df["close"] * adj_factor
    df["volume"] = float(volume)
    return df


class FakeFetcher:
    """Stands in for Yahoo: yahoo ticker -> DataFrame (or an Exception to raise)."""
    def __init__(self, table):
        self.table, self.calls = table, []

    def __call__(self, yahoo, start=None):
        self.calls.append((yahoo, start))
        v = self.table[yahoo]
        if isinstance(v, Exception):
            raise v
        return v if start is None else v[v.index >= pd.Timestamp(start)]
