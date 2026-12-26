"""Compare the strategy on YOUR list against a neutral, liquid universe of other NSE stocks.
Your list was picked with hindsight (growth screens), so it flatters trend-following.
python scripts/bias_check.py <your_csv_folder> <other_csv_folder>"""
import sys, time
import numpy as np
sys.path.insert(0, "."); sys.path.insert(0, "scripts")
from csv_frames import load_dir
from ema_backtester import research
from ema_backtester.config import DEFAULTS
from ema_backtester.timeframe import DEFAULT_WARMUP

def liquid(frames, min_turnover_cr=5.0, min_price=20.0):
    keep = {}
    for s, d in frames.items():
        last = d.iloc[-250:]
        if last.index[-1] < d.index.max() - np.timedelta64(30, "D"):
            continue                                   # stopped trading / delisted
        turnover = (last["Close"] * last["Volume"]).median() / 1e7        # rupees crore per day
        if turnover >= min_turnover_cr and last["Close"].iloc[-1] >= min_price:
            keep[s] = d
    return keep

CONFIGS = [("daily", None), ("daily", 2.5), ("daily", 4.0), ("daily", 6.0), ("daily", 8.0), ("daily", 10.0),
           ("weekly", None), ("weekly", 8.0), ("weekly", 12.0), ("weekly", 20.0),
           ("monthly", None), ("monthly", 15.0), ("monthly", 20.0)]

def run(name, frames, split, base):
    prepared = research.prepare(frames)
    print(f"\n##### {name}: {len(frames)} stocks")
    print(f"{'config':<18}{'n':>6}{'avg%':>8}{'±CI':>6}{'win%':>6}{'PF':>6}{'hold':>7}{'%/30d':>7} | {'IS n':>5}{'IS avg':>8} | {'OOS n':>5}{'OOS avg':>8}")
    for tf, stop in CONFIGS:
        p = {**base, "timeframe": tf, "candle": "HA", "warmup": DEFAULT_WARMUP[tf],
             "stop_type": "none" if stop is None else "pct", "stop_pct": stop or 2.5}
        res, trades = research.three_way(prepared[tf], p, split)
        f, t, o = res["full"], res["train"], res["test"]
        per30 = f["exp_pct"] / f["avg_hold_days"] * 30 if f["avg_hold_days"] else float("nan")
        print(f"{tf[:3]+' '+('no stop' if stop is None else str(stop)+'%'):<18}{f['trades']:>6}{f['exp_pct']:>+8.2f}{f['ci_pct']:>6.2f}{f['win_rate']:>6.0f}"
              f"{(f['profit_factor'] or 0):>6.2f}{f['avg_hold_days']:>7.0f}{per30:>+7.2f} | {t['trades']:>5}{t['exp_pct']:>+8.2f} | {o['trades']:>5}{o['exp_pct']:>+8.2f}", flush=True)
        if stop is None:
            hold = np.mean([x["bars_held"] for x in trades if x["status"] == "closed"])
            dr = research.drift_benchmark(prepared[tf], hold)
            print(f"{'   hold anything':<18}{dr['n']:>6}{dr['mean']:>+8.2f}  (same {hold:.0f}-bar hold on every bar, before costs; median {dr['median']:+.2f}, {dr['share_positive']:.0f}% positive)", flush=True)

if __name__ == "__main__":
    t0 = time.time()
    mine = load_dir(sys.argv[1])
    other = liquid(load_dir(sys.argv[2]))
    print(f"your list: {len(mine)} stocks; neutral liquid universe: {len(other)} stocks")
    split = research.split_date({**mine, **other})
    base = {**DEFAULTS}
    which = sys.argv[3] if len(sys.argv) > 3 else "both"
    if which in ("both", "mine"):
        run("YOUR LIST", mine, split, base)
    if which in ("both", "other"):
        run("NEUTRAL LIQUID UNIVERSE", other, split, base)
    print(f"\nsplit {split}; {time.time()-t0:.0f}s")
