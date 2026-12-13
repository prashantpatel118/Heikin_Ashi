import os, sys, requests
from datetime import datetime
from zoneinfo import ZoneInfo
import numpy as np
import pandas as pd
import yfinance as yf

BOT_TOKEN = os.environ["BOT_TOKEN"]
CHAT_ID = os.environ["CHAT_ID"]
HISTORY = "ha_history.csv"
COLS = ["week_end", "symbol", "ha_open", "ha_close", "color"]
WICK_TOL = 0.02     # "no wick" = wick is at most 2% of the candle's range
VOL_MULT = 1.5      # volume must be >= 1.5x the previous 10-week average
ADX_MIN = 20        # trend strength threshold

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

def weekly_ha(df):
    w = df.resample("W-FRI").agg(
        {"Open": "first", "High": "max", "Low": "min",
         "Close": "last", "Volume": "sum"}).dropna(subset=["Open", "High", "Low", "Close"])
    if len(w) < 40:
        return None
    hc = ((w.Open + w.High + w.Low + w.Close) / 4).tolist()
    ho = [(w.Open.iloc[0] + w.Close.iloc[0]) / 2]
    for i in range(1, len(w)):
        ho.append((ho[-1] + hc[i - 1]) / 2)
    hh = [max(w.High.iloc[i], ho[i], hc[i]) for i in range(len(w))]
    hl = [min(w.Low.iloc[i], ho[i], hc[i]) for i in range(len(w))]
    return w, ho, hc, hh, hl

def indicators(w):
    c, h, l = w.Close, w.High, w.Low
    ema30 = c.ewm(span=30, adjust=False).mean()
    d = c.diff()
    ag = d.clip(lower=0).ewm(alpha=1 / 14, adjust=False).mean()
    al = (-d.clip(upper=0)).ewm(alpha=1 / 14, adjust=False).mean()
    rsi = 100 - 100 / (1 + ag / al)
    up, dn = h.diff(), -l.diff()
    pdm = pd.Series(np.where((up > dn) & (up > 0), up, 0.0), index=w.index)
    mdm = pd.Series(np.where((dn > up) & (dn > 0), dn, 0.0), index=w.index)
    tr = pd.concat([h - l, (h - c.shift()).abs(), (l - c.shift()).abs()], axis=1).max(axis=1)
    atr = tr.ewm(alpha=1 / 14, adjust=False).mean()
    pdi = 100 * pdm.ewm(alpha=1 / 14, adjust=False).mean() / atr
    mdi = 100 * mdm.ewm(alpha=1 / 14, adjust=False).mean() / atr
    adx = (100 * (pdi - mdi).abs() / (pdi + mdi)).ewm(alpha=1 / 14, adjust=False).mean()
    macd = c.ewm(span=12, adjust=False).mean() - c.ewm(span=26, adjust=False).mean()
    macd_sig = macd.ewm(span=9, adjust=False).mean()
    vol = w.Volume.iloc[-1]
    vavg = w.Volume.iloc[-11:-1].mean()
    vratio = vol / vavg if vavg and vavg > 0 else float("nan")
    return {"close": c.iloc[-1], "ema": ema30.iloc[-1], "rsi": rsi.iloc[-1],
            "adx": adx.iloc[-1], "macd": macd.iloc[-1], "sig": macd_sig.iloc[-1],
            "vratio": vratio}

def confirmations(ind, side):
    buy = side == "BUY"
    checks = [
        ("EMA", ind["close"] > ind["ema"] if buy else ind["close"] < ind["ema"], ""),
        ("RSI", ind["rsi"] > 50 if buy else ind["rsi"] < 50, f"{ind['rsi']:.0f}"),
        ("VOL", ind["vratio"] >= VOL_MULT, f"{ind['vratio']:.1f}x"),
        ("ADX", ind["adx"] > ADX_MIN, f"{ind['adx']:.0f}"),
        ("MACD", ind["macd"] > ind["sig"] if buy else ind["macd"] < ind["sig"], ""),
    ]
    score = sum(1 for _, ok, _ in checks if ok)
    txt = "  ".join(f"{n}{(' ' + v) if v else ''} {'✔' if ok else '✘'}" for n, ok, v in checks)
    return score, txt

def is_strong(o, c, h, l):
    rng = h - l
    if rng <= 0:
        return False
    wick = (o - l) if c > o else (h - o)   # green: lower wick, red: upper wick
    return wick / rng <= WICK_TOL

def week_is_final():
    now = datetime.now(ZoneInfo("Asia/Kolkata"))
    return now.weekday() >= 5 or (now.weekday() == 4 and now.hour >= 16)

def save_history(rows):
    try:
        old = pd.read_csv(HISTORY)
        if list(old.columns) != COLS:
            old = pd.DataFrame(columns=COLS)
    except Exception:
        old = pd.DataFrame(columns=COLS)
    new = pd.DataFrame(rows, columns=COLS)
    out = pd.concat([old, new]).drop_duplicates(["week_end", "symbol"], keep="last")
    out.sort_values(["week_end", "symbol"]).to_csv(HISTORY, index=False)

def main():
    symbols = read_list("my_stocks.txt")
    holdings = read_list("holdings.txt")
    tickers = [s + ".NS" for s in symbols]
    final = week_is_final()
    try:
        data = yf.download(tickers, period="3y", interval="1d", group_by="ticker",
                           auto_adjust=False, progress=False, threads=True)
    except Exception as e:
        tg(f"HA alert failed: {e}")
        sys.exit(1)

    buys, sells, missing, rows = [], [], [], []
    week_end = None
    for s, t in zip(symbols, tickers):
        try:
            res = weekly_ha(data[t].dropna(subset=["Close"]))
        except Exception:
            res = None
        if res is None:
            missing.append(s)
            continue
        w, ho, hc, hh, hl = res
        week_end = w.index[-1]
        prev_green = hc[-2] > ho[-2]
        cur_green = hc[-1] > ho[-1]
        strong = "STRONG" if is_strong(ho[-1], hc[-1], hh[-1], hl[-1]) else "normal"

        def entry(side, prev_word, cur_word):
            score, ctxt = confirmations(indicators(w), side)
            text = (f"{s}  Close {w.Close.iloc[-1]:.2f}  [{strong}]  Score {score}/5\n"
                    f"   {ctxt}\n"
                    f"   prev wk {w.index[-2]:%d-%b} {prev_word} (HA O {ho[-2]:.1f} / C {hc[-2]:.1f})\n"
                    f"   this wk {w.index[-1]:%d-%b} {cur_word} (HA O {ho[-1]:.1f} / C {hc[-1]:.1f})")
            return score, text

        if (not prev_green) and cur_green:
            buys.append(entry("BUY", "RED", "GREEN"))
        elif prev_green and (not cur_green):
            if not holdings or s in holdings:
                sells.append(entry("SELL", "GREEN", "RED"))

        if final:
            for i in range(len(w) - 12, len(w)):
                rows.append((w.index[i].strftime("%Y-%m-%d"), s, round(ho[i], 2),
                             round(hc[i], 2), "GREEN" if hc[i] > ho[i] else "RED"))

    if final and rows:
        save_history(rows)

    buys.sort(key=lambda x: -x[0])
    sells.sort(key=lambda x: -x[0])
    tag = "CONFIRMED (week closed)" if final else "PROVISIONAL (week still open)"
    wk = week_end.strftime("%d-%b-%Y") if week_end is not None else "n/a"
    msg = f"Weekly HA signals v4 - {tag}\nWeek ending: {wk}\n"
    msg += f"\n=== BUY: red -> green ({len(buys)}) ===\n"
    msg += "\n".join(t for _, t in buys) if buys else "none"
    msg += f"\n\n=== SELL: green -> red ({len(sells)}) ===\n"
    msg += "\n".join(t for _, t in sells) if sells else "none"
    if missing:
        msg += f"\n\nNo data for: {', '.join(missing)}"
    tg(msg)

if __name__ == "__main__":
    main()
