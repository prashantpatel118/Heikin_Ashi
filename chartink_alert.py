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
    hc = ((w.Open + w.High + w.Low + w.Close) / 4).tolist()
    ho = [(w.Open.iloc[0] + w.Close.iloc[0]) / 2]
    for i in range(1, len(w)):
        ho.append((ho[-1] + hc[i - 1]) / 2)
    return {
        "prev_date": w.index[-2], "cur_date": w.index[-1],
        "prev": (ho[-2], hc[-2]), "cur": (ho[-1], hc[-1]),
        "close": w.Close.iloc[-1], "last_day": df.index[-1],
    }

def week_is_final():
    now = datetime.now(ZoneInfo("Asia/Kolkata"))
    return now.weekday() >= 5 or (now.weekday() == 4 and now.hour >= 16)

def line(s, r, prev_word, cur_word):
    po, pc = r["prev"]
    co, cc = r["cur"]
    return (f"{s}  Close {r['close']:.2f}\n"
            f"   prev wk {r['prev_date']:%d-%b} {prev_word} (HA O {po:.1f} / C {pc:.1f})\n"
            f"   this wk {r['cur_date']:%d-%b} {cur_word} (HA O {co:.1f} / C {cc:.1f})")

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

    buys, exits, missing, last_days = [], [], [], []
    for s, t in zip(symbols, tickers):
        try:
            r = weekly_ha(data[t].dropna(subset=["Close"]))
        except Exception:
            r = None
        if r is None:
            missing.append(s)
            continue
        last_days.append(r["last_day"])
        prev_green = r["prev"][1] > r["prev"][0]
        cur_green = r["cur"][1] > r["cur"][0]
        if (not prev_green) and cur_green:
            buys.append(line(s, r, "RED", "GREEN"))
        elif prev_green and (not cur_green):
            if not holdings or s in holdings:
                exits.append(line(s, r, "GREEN", "RED"))

    tag = "CONFIRMED (week closed)" if week_is_final() else "PROVISIONAL (week still open)"
    newest = max(last_days).strftime("%d-%b-%Y") if last_days else "n/a"
    msg = f"Weekly HA signals - {tag}\nLatest price data: {newest}\n"
    msg += f"\n=== BUY: red -> green ({len(buys)}) ===\n"
    msg += "\n".join(buys) if buys else "none"
    msg += f"\n\n=== EXIT: green -> red ({len(exits)}) ===\n"
    msg += "\n".join(exits) if exits else "none"
    if missing:
        msg += f"\n\nNo data for: {', '.join(missing)}"
    tg(msg)

if __name__ == "__main__":
    main()
