import os, sys, requests
from bs4 import BeautifulSoup

SCAN_CLAUSE = os.environ["SCAN_CLAUSE"]
BOT_TOKEN = os.environ["BOT_TOKEN"]
CHAT_ID = os.environ["CHAT_ID"]

def tg(text):
    requests.post(f"https://api.telegram.org/bot{BOT_TOKEN}/sendMessage",
                  data={"chat_id": CHAT_ID, "text": text}, timeout=30)

def run_screener():
    s = requests.Session()
    s.headers["User-Agent"] = "Mozilla/5.0"
    r = s.get("https://chartink.com/screener", timeout=30)
    token = BeautifulSoup(r.text, "html.parser").find(
        "meta", {"name": "csrf-token"})["content"]
    resp = s.post("https://chartink.com/screener/process",
                  headers={"x-csrf-token": token},
                  data={"scan_clause": SCAN_CLAUSE}, timeout=60)
    return resp.json()["data"]

def main():
    try:
        results = run_screener()
    except Exception as e:
        tg(f"Chartink alert failed: {e}")
        sys.exit(1)

    mine = {l.strip().upper() for l in open("my_stocks.txt") if l.strip()}
    common = [d for d in results if d["nsecode"].upper() in mine]

    if common:
        lines = [f"{d['nsecode']} ({d['name']}) Close: {d['close']}" for d in common]
        tg("Weekly HA Close > HA Open, matches from your list:\n" + "\n".join(lines))
    else:
        tg("No common stocks today.")

if __name__ == "__main__":
    main()
