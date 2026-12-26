"""Original sell (always at the 3rd red candle) vs the profit-aware sell, on folders of daily CSV files.
python scripts/sell_rule_check.py <your_csv_folder> <other_csv_folder> [mine|other]"""
import sys, time
import numpy as np
sys.path.insert(0, "."); sys.path.insert(0, "scripts")
from csv_frames import load_dir
from bias_check import liquid
from ema_backtester import research, metrics
from ema_backtester.config import DEFAULTS

SELLS = [("original: 3 reds", {"profit_exit": False}),
         ("profit-aware: 5 reds or 5% below EMA", {"profit_exit": True, "profit_reds": 5, "profit_below_ema_pct": 5.0}),
         ("  wait 4 reds or 5%", {"profit_exit": True, "profit_reds": 4, "profit_below_ema_pct": 5.0}),
         ("  wait 6 reds or 5%", {"profit_exit": True, "profit_reds": 6, "profit_below_ema_pct": 5.0}),
         ("  wait 5 reds or 3%", {"profit_exit": True, "profit_reds": 5, "profit_below_ema_pct": 3.0}),
         ("  wait 5 reds or 8%", {"profit_exit": True, "profit_reds": 5, "profit_below_ema_pct": 8.0}),
         ("  wait 5 reds only", {"profit_exit": True, "profit_reds": 5, "profit_below_ema_pct": 0.0})]
SETUPS = [("WEEKLY, no stop", {"timeframe": "weekly", "warmup": 40, "stop_type": "none"}),
          ("DAILY, 2.5% stop", {"timeframe": "daily", "warmup": 60, "stop_type": "pct", "stop_pct": 2.5})]

def run(name, frames, split):
    prepared = research.prepare(frames)
    print(f"\n##### {name}: {len(frames)} stocks")
    for setup, base in SETUPS:
        print(f"\n  {setup}")
        print(f"  {'sell rule':<40}{'n':>5}{'avg%':>7}{'±CI':>6}{'win%':>5}{'profit':>10}{'loss':>10}{'net':>10}{'hold':>6}{'XIRR':>7} | {'IS':>6} | {'OOS':>6}")
        for label, over in SELLS:
            p = {**DEFAULTS, **base, **over}
            r, trades = research.three_way(prepared[p["timeframe"]], p, split)
            f = r["full"]; s = metrics.summarize(trades, p, f["tested"], 1)
            x = metrics.xirr_summary(trades, p)
            xv = x.get("xirr_closed") if x.get("has_data") else None
            print(f"  {label:<40}{f['trades']:>5}{f['exp_pct']:>+7.2f}{f['ci_pct']:>6.2f}{f['win_rate']:>5.0f}{s['profit_total']/1e5:>9.1f}L{s['loss_total']/1e5:>9.1f}L{s['net_pnl']/1e5:>9.1f}L{f['avg_hold_days']:>6.0f}{(xv if xv is not None else float('nan')):>7.1f} | {r['train']['exp_pct']:>+6.2f} | {r['test']['exp_pct']:>+6.2f}", flush=True)

if __name__ == "__main__":
    t0 = time.time()
    mine = load_dir(sys.argv[1]); other = liquid(load_dir(sys.argv[2]))
    split = research.split_date({**mine, **other})
    which = sys.argv[3] if len(sys.argv) > 3 else "both"
    if which in ("both", "mine"):
        run("YOUR LIST", mine, split)
    if which in ("both", "other"):
        run("NEUTRAL LIQUID UNIVERSE", other, split)
    print(f"\nsplit {split}; {time.time()-t0:.0f}s")
