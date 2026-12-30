"""Readable company names for the alert (NSE symbol -> "Aadhar Housing Finance").

Sources, in order: company_names.csv (symbol,name) in the repo, then NSE's public equity list downloaded on the spot
for anything missing. If neither has a name, the symbol itself is shown. Pure Python: no pandas needed.
"""
import csv
import io
import os
import re

NSE_URLS = ("https://nsearchives.nseindia.com/content/equities/EQUITY_L.csv",
            "https://archives.nseindia.com/content/equities/EQUITY_L.csv")
_HEADERS = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/120 Safari/537.36",
            "Accept": "text/csv,*/*"}
_SUFFIX = re.compile(r"[\s,]+(limited|ltd\.?)\s*$", re.I)


def clean_name(name):
    """'Aadhar Housing Finance Limited' -> 'Aadhar Housing Finance' (extra spaces and a trailing Limited/Ltd. removed)."""
    n = " ".join(str(name).split())
    n = _SUFFIX.sub("", n)
    return n.strip(" ,")


def parse_equity_list(text):
    """NSE's EQUITY_L.csv -> {SYMBOL: clean name}. The header has stray spaces; extra columns are ignored."""
    out = {}
    for row in csv.DictReader(io.StringIO(text)):
        row = {(k or "").strip().upper(): (v or "").strip() for k, v in row.items() if k}
        sym, nm = row.get("SYMBOL"), row.get("NAME OF COMPANY")
        if sym and nm:
            out[sym.upper()] = clean_name(nm)
    return out


def load_names_file(path):
    """company_names.csv: one 'SYMBOL,Company name' per line; a header line and # comments are fine."""
    out = {}
    if path and os.path.exists(path):
        with open(path, newline="", encoding="utf-8") as f:
            for row in csv.reader(f):
                if len(row) >= 2 and row[0].strip() and not row[0].lstrip().startswith("#") \
                        and row[0].strip().upper() != "SYMBOL":
                    out[row[0].strip().upper()] = row[1].strip()
    return out


def save_names_file(path, names):
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["symbol", "name"])
        for sym in sorted(names):
            w.writerow([sym, names[sym]])


def fetch_nse_names(timeout=20):
    """Download NSE's equity list. Never raises: returns {} when NSE cannot be reached."""
    try:
        import requests
    except Exception:
        return {}
    for url in NSE_URLS:
        try:
            r = requests.get(url, headers=_HEADERS, timeout=timeout)
            if r.status_code == 200 and "SYMBOL" in r.text[:200].upper():
                names = parse_equity_list(r.text)
                if names:
                    return names
        except Exception:
            continue
    return {}


def yahoo_name(symbol):
    """Last resort for one stock: Yahoo's long company name for SYMBOL.NS. Returns "" when unavailable; never raises."""
    try:
        import yfinance as yf
        t = yf.Ticker(symbol + ".NS")
        info = t.get_info() if hasattr(t, "get_info") else t.info
        n = (info or {}).get("longName") or (info or {}).get("shortName") or ""
        return clean_name(n) if n else ""
    except Exception:
        return ""


def norm(text):
    """Forgiving key for matching names typed by hand: 'Aadhar Housing Finance Ltd.' == 'AADHAR HOUSING FINANCE'."""
    t = clean_name(text).lower().replace("&", " and ")
    return re.sub(r"[^a-z0-9]+", "", t)


def get_names(symbols, csv_path="company_names.csv", fetch=True, need_all=False):
    """{SYMBOL: name} for at least `symbols` (more if the file or NSE list has more).
    The online list is used only if a name is missing (or need_all is set, to look up names typed by hand)."""
    names = load_names_file(csv_path)
    wanted = {s.upper() for s in symbols}
    if fetch and (need_all or any(s not in names for s in wanted)):
        online = fetch_nse_names()
        for s, n in online.items():
            names.setdefault(s, n)
    return names


def resolve(key, names, known=()):
    """Turn what you typed in holdings.txt (a symbol or a company name) into a symbol.
    Returns (symbol, found): found is False when nothing matched and `key` is returned unchanged."""
    k = key.strip().upper()
    if k in names or k in set(known):
        return k, True
    target = norm(key)
    hits = [s for s, n in names.items() if norm(n) == target] if target else []
    if len(hits) == 1:
        return hits[0], True
    return k, False
