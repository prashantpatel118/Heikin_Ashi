import os, sys, requests
import numpy as np
import pandas as pd
import yfinance as yf

BOT_TOKEN = os.environ["BOT_TOKEN"]
CHAT_ID = os.environ["CHAT_ID"]

CANDLE = "HA"      # "HA" = Heikin Ashi candles, "normal" = regular candles (used for the red-candle rule)
EMA_LEN = 20       # BUY when close crosses above this EMA
RED_COUNT = 3      # SELL when this many red candles in a row form

def tg(text):
    chunk = ""
    for ln in text.split("\n"):
        if len(chunk) + len(ln) + 1 > 3800:
            requests.post(f"https://api.telegram.org/bot{BOT_TOKEN}/sendMessage",
                          data={"chat_id": CHAT_ID, "text": chunk}, timeout=30)
            chunk = ""
        chunk += ln + "\n"
    if chunk.strip():
        requests.post(f"https://api.telegram.org/bot{BOT_TOKEN}/sendMessage",
                      data={"chat_id": CHAT_ID, "text": chunk}, timeout=30)

def read_list(path):
    if not os.path.exists(path):
        return []
    return [l.strip().upper() for l in open(path) if l.strip()]

def red_series(df):
    if CANDLE == "normal":
        return (df.Close < df.Open).tolist()
    hc = ((df.Open + df.High + df.Low + df.Close) / 4).tolist()
    ho = [(df.Open.iloc[0] + df.Close.iloc[0]) / 2]
    for i in range(1, len(df)):
        ho.append((ho[-1] + hc[i - 1]) / 2)
    return [hc[i] < ho[i] for i in range(len(df))]

def analyse(df):
    df = df.dropna(subset=["Open", "High", "Low", "Close"])
    if len(df) < EMA_LEN + RED_COUNT + 10:
        return None
    ema = df.Close.ewm(span=EMA_LEN, adjust=False).mean()
    crossed_up = df.Close.iloc[-1] > ema.iloc[-1] and df.Close.iloc[-2] <= ema.iloc[-2]
    red = red_series(df)
    n = RED_COUNT
    three_red = all(red[-n:]) and not red[-n - 1]     # fires only on the day the 3rd red forms
    vavg = df.Volume.iloc[-21:-1].mean()
    vratio = df.Volume.iloc[-1] / vavg if vavg and vavg > 0 else float("nan")
    return {
        "crossed_up": bool(crossed_up), "three_red": bool(three_red),
        "close": df.Close.iloc[-1], "ema": ema.iloc[-1],
        "pct": (df.Close.iloc[-1] / ema.iloc[-1] - 1) * 100,
        "vratio": vratio, "date": df.index[-1], "red_from": df.index[-n],
    }

def main():
    symbols = read_list("my_stocks.txt")
    holdings = read_list("holdings.txt")
    tickers = [s + ".NS" for s in symbols]
    try:
        data = yf.download(tickers, period="1y", interval="1d", group_by="ticker",
                           auto_adjust=False, progress=False, threads=True)
    except Exception as e:
        tg(f"Daily alert failed: {e}")
        sys.exit(1)

    buys, sells, missing, dates = [], [], [], []
    for s, t in zip(symbols, tickers):
        try:
            r = analyse(data[t].dropna(subset=["Close"]))
        except Exception:
            r = None
        if r is None:
            missing.append(s)
            continue
        dates.append(r["date"])
        if r["crossed_up"]:
            buys.append((r["pct"], f"{s}  Close {r['close']:.2f}  EMA{EMA_LEN} {r['ema']:.2f} "
                                   f"({r['pct']:+.1f}%)  Vol {r['vratio']:.1f}x"))
        if r["three_red"] and (not holdings or s in holdings):
            sells.append((r["pct"], f"{s}  Close {r['close']:.2f}  EMA{EMA_LEN} {r['ema']:.2f} "
                                    f"({r['pct']:+.1f}%)  reds since {r['red_from']:%d-%b}"))

    latest = max(dates) if dates else None
    kind = "Heikin Ashi" if CANDLE == "HA" else "regular"
    msg = (f"Daily signals v1 - {kind} candles\n"
           f"Latest data: {latest:%a %d-%b-%Y}\n" if latest is not None
           else "Daily signals v1 - no data\n")
    msg += f"\n=== BUY: close crossed above {EMA_LEN} EMA ({len(buys)}) ===\n"
    msg += "\n".join(t for _, t in sorted(buys, reverse=True)) if buys else "none"
    msg += f"\n\n=== SELL: {RED_COUNT} red candles in a row ({len(sells)}) ===\n"
    msg += "\n".join(t for _, t in sorted(sells)) if sells else "none"
    if missing:
        msg += f"\n\nNo data for: {', '.join(missing)}"
    tg(msg)

if __name__ == "__main__":
    main()
