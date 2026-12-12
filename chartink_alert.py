import os, sys, requests
import pandas as pd
import yfinance as yf

BOT_TOKEN = os.environ["BOT_TOKEN"]
CHAT_ID = os.environ["CHAT_ID"]

def tg(text):
    for i in range(0, len(text), 3800):
        requests.post(
            f"https://api.telegram.org/bot{BOT_TOKEN}/sendMessage",
            data={"chat_id": CHAT_ID, "text": text[i:i + 3800]}, timeout=30)

def weekly_ha(df):
    w = df.resample("W-FRI").agg(
        {"Open": "first", "High": "max", "Low": "min", "Close": "last"}).dropna()
    if len(w) < 10:
        return None
    ha_close = (w.Open + w.High + w.Low + w.Close) / 4
    ha_open = [(w.Open.iloc[0] + w.Close.iloc[0]) / 2]
    for i in range(1, len(w)):
        ha_open.append((ha_open[-1] + ha_close.iloc[i - 1]) / 2)
    return ha_close.iloc[-1], ha_open[-1], w.Close.iloc[-1]

def main():
    symbols = [l.strip().upper() for l in open("my_stocks.txt") if l.strip()]
    tickers = [s + ".NS" for s in symbols]
    try:
        data = yf.download(tickers, period="3y", interval="1d", group_by="ticker",
                           auto_adjust=False, progress=False, threads=True)
    except Exception as e:
        tg(f"HA alert failed: {e}")
        sys.exit(1)

    green, missing = [], []
    for s, t in zip(symbols, tickers):
        try:
            df = data[t].dropna(subset=["Close"])
            res = weekly_ha(df)
        except Exception:
            res = None
        if res is None:
            missing.append(s)
        elif res[0] > res[1]:
            green.append((s, res[2], res[0], res[1]))

    if green:
        lines = [f"{s}  Close {c:.2f}  (HA C {hc:.2f} > HA O {ho:.2f})"
                 for s, c, hc, ho in green]
        msg = f"Weekly HA Close > HA Open: {len(green)} of {len(symbols)} stocks\n" + "\n".join(lines)
    else:
        msg = "No stocks with weekly HA Close > HA Open today."
    if missing:
        msg += f"\n\nNo data for: {', '.join(missing)}"
    tg(msg)

if __name__ == "__main__":
    main()
