import os, sys, requests
from datetime import datetime
from zoneinfo import ZoneInfo
import yfinance as yf

BOT_TOKEN = os.environ["BOT_TOKEN"]
CHAT_ID = os.environ["CHAT_ID"]

def tg(text):
    for i in range(0, len(text), 3800):
        requests.post(
            f"https://api.telegram.org/bot{BOT_TOKEN}/sendMessage",
            data={"chat_id": CHAT_ID, "text": text[i:i + 3800]}, timeout=30)

def read_list(path):
    if not os.path.exists(path):
        return []
    return [l.strip().upper() for l in open(path) if l.strip()]

def weekly_ha(df):
    w = df.resample("W-FRI").agg(
        {"Open": "first", "High": "max", "Low": "min", "Close": "last"}).dropna()
    if len(w) < 10:
        return None
    ha_close = (w.Open + w.High + w.Low + w.Close) / 4
    ha_open = [(w.Open.iloc[0] + w.Close.iloc[0]) / 2]
    for i in range(1, len(w)):
        ha_open.append((ha_open[-1] + ha_close.iloc[i - 1]) / 2)
    prev_green = ha_close.iloc[-2] > ha_open[-2]
    cur_green = ha_close.iloc[-1] > ha_open[-1]
    return prev_green, cur_green, w.Close.iloc[-1]

def week_is_final():
    now = datetime.now(ZoneInfo("Asia/Kolkata"))
    return now.weekday() >= 5 or (now.weekday() == 4 and now.hour >= 16)

def main():
    symbols = read_list("my_stocks.txt")
    holdings = read_list("holdings.txt")
    tickers = [s + ".NS" for s in symbols]
    try:
        data = yf.download(tickers, period="3y", interval="1d", group_by="ticker",
                           auto_adjust=False, progress=False, threads=True)
    except Exception as e:
        tg(f"HA alert failed: {e}")
        sys.exit(1)

    buys, exits, missing = [], [], []
    for s, t in zip(symbols, tickers):
        try:
            res = weekly_ha(data[t].dropna(subset=["Close"]))
        except Exception:
            res = None
        if res is None:
            missing.append(s)
            continue
        prev_green, cur_green, close = res
        if not prev_green and cur_green:
            buys.append(f"{s}  Close {close:.2f}")
        elif prev_green and not cur_green:
            if not holdings or s in holdings:
                exits.append(f"{s}  Close {close:.2f}")

    tag = "CONFIRMED (week closed)" if week_is_final() else "PROVISIONAL (week still open)"
    if not buys and not exits:
        msg = f"Weekly HA signals {tag}: no new BUY or EXIT signals."
    else:
        msg = f"Weekly HA signals {tag}\n"
        if buys:
            msg += f"\nBUY (red to green): {len(buys)}\n" + "\n".join(buys) + "\n"
        if exits:
            msg += f"\nEXIT (green to red): {len(exits)}\n" + "\n".join(exits) + "\n"
    if missing:
        msg += f"\nNo data for: {', '.join(missing)}"
    tg(msg)

if __name__ == "__main__":
    main()
