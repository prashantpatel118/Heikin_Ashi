"""Build company_names.csv (SYMBOL,Company name) for the alert, from NSE's public equity list.

  python scripts/make_company_names.py                      downloads the list from NSE
  python scripts/make_company_names.py --from-file EQUITY_L.csv     uses a copy you saved from your browser

If the download is blocked: open https://nsearchives.nseindia.com/content/equities/EQUITY_L.csv in your browser,
save it as EQUITY_L.csv and use --from-file. Commit the resulting company_names.csv next to weekly_alert.py.
The alert also looks names up from NSE on its own when a name is missing, so this file is a backup, not a must.
"""
import argparse
import sys

sys.path.insert(0, ".")
from ema_backtester import names  # noqa: E402

ap = argparse.ArgumentParser()
ap.add_argument("--from-file", help="a saved EQUITY_L.csv")
ap.add_argument("--out", default="company_names.csv")
a = ap.parse_args()

if a.from_file:
    with open(a.from_file, encoding="utf-8-sig", errors="replace") as f:
        found = names.parse_equity_list(f.read())
else:
    found = names.fetch_nse_names()
if not found:
    sys.exit("Could not get the NSE list. Save https://nsearchives.nseindia.com/content/equities/EQUITY_L.csv from your "
             "browser as EQUITY_L.csv and run again with --from-file EQUITY_L.csv")
names.save_names_file(a.out, found)
print(f"Wrote {len(found)} company names to {a.out}. Example: " + ", ".join(f"{k} = {v}" for k, v in list(found.items())[:3]))
