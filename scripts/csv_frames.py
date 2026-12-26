"""Read daily CSVs (Date,Open,High,Low,Close,Volume,...) from a folder into the frames dict the
research and backtest code use. Written for the public NSE end-of-day files (eod2_data), which are
adjusted for splits and bonuses but NOT for dividends."""
import glob
import os

import pandas as pd


def load_dir(path, since="2016-01-01", min_rows=250, only=None):
    frames = {}
    for f in sorted(glob.glob(os.path.join(path, "*.csv"))):
        sym = os.path.basename(f)[:-4].upper()
        if only and sym not in only:
            continue
        try:
            d = pd.read_csv(f, usecols=["Date", "Open", "High", "Low", "Close", "Volume"], parse_dates=["Date"])
        except Exception:
            continue
        d = d.dropna().drop_duplicates("Date").sort_values("Date")
        d = d[(d[["Open", "High", "Low", "Close"]] > 0).all(axis=1) & (d["High"] >= d["Low"])]
        d = d[d["Date"] >= since].set_index("Date")
        if len(d) >= min_rows:
            frames[sym] = d.astype(float)
    return frames
