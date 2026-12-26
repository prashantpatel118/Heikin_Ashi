"""Compare the earlier rules with the weekly SMA-touch rules on your list and a neutral universe.
python scripts/new_rules_check.py <your_csv_folder> <other_csv_folder> [mine|other]"""
import sys, time
import numpy as np
sys.path.insert(0, "."); sys.path.insert(0, "scripts")
from csv_frames import load_dir
from bias_check import liquid
from ema_backtester import research, metrics
from ema_backtester.config import DEFAULTS

OLD = dict(ma_type="ema", ma_source="close", entry_mode="close", exit_on_ma=False)
NEW = dict(ma_type="sma", ma_source="ha", entry_mode="touch", exit_on_ma=True)
D = dict(timeframe="daily", warmup=60)
W = dict(timeframe="weekly", warmup=40)
CONFIGS = [
    ("OLD daily  EMA close-cross, 3 reds, 2.5% stop", {**OLD, **D, "stop_type": "pct", "stop_pct": 2.5}),
    ("OLD daily  EMA close-cross, 3 reds, no stop",   {**OLD, **D, "stop_type": "none"}),
    ("OLD weekly EMA close-cross, 3 reds, no stop",   {**OLD, **W, "stop_type": "none"}),
    ("NEW weekly SMA touch + MA exit, no stop",       {**NEW, **W, "stop_type": "none"}),
    ("NEW weekly ... with 12% stop",                  {**NEW, **W, "stop_type": "pct", "stop_pct": 12.0}),
    ("NEW weekly ... close-above entry (not touch)",  {**NEW, **W, "entry_mode": "close", "stop_type": "none"}),
    ("NEW weekly ... without the MA exit",            {**NEW, **W, "exit_on_ma": False, "stop_type": "none"}),
    ("NEW weekly ... SMA on regular prices",          {**NEW, **W, "ma_source": "close", "stop_type": "none"}),
    ("NEW weekly ... EMA instead of SMA",             {**NEW, **W, "ma_type": "ema", "stop_type": "none"}),
    ("NEW weekly ... 5 reds",                         {**NEW, **W, "red_count": 5, "stop_type": "none"}),
    ("NEW daily  SMA touch + MA exit, no stop",       {**NEW, **D, "stop_type": "none"}),
    ("NEW daily  ... with 8% stop",                   {**NEW, **D, "stop_type": "pct", "stop_pct": 8.0}),
]

def run(name, frames, split):
    prepared = research.prepare(frames)
    print(f"\n##### {name}: {len(frames)} stocks")
    print(f"{'rules':<47}{'n':>5}{'avg%':>7}{'±CI':>6}{'win%':>5}{'PF':>5}{'hold':>6}{'%/30d':>7}{'XIRR%':>7} | {'IS':>6} | {'OOS':>6}")
    done = {}
    for label, over in CONFIGS:
        p = {**DEFAULTS, **over}
        r, trades = research.three_way(prepared[p["timeframe"]], p, split)
        f = r["full"]
        x = metrics.xirr_summary(trades, p)
        per30 = f["exp_pct"] / f["avg_hold_days"] * 30 if f["avg_hold_days"] else float("nan")
        print(f"{label:<47}{f['trades']:>5}{f['exp_pct']:>+7.2f}{f['ci_pct']:>6.2f}{f['win_rate']:>5.0f}{(f['profit_factor'] or 0):>5.2f}"
              f"{f['avg_hold_days']:>6.0f}{per30:>+7.2f}{(x.get('xirr_closed') if x.get('has_data') and x.get('xirr_closed') is not None else float('nan')):>7.1f}"
              f" | {r['train']['exp_pct']:>+6.2f} | {r['test']['exp_pct']:>+6.2f}", flush=True)
        if label.startswith("NEW weekly SMA touch"):
            hold = np.mean([t["bars_held"] for t in trades if t["status"] == "closed"])
            dr = research.drift_benchmark(prepared["weekly"], hold)
            print(f"{'   hold ANY stock the same ' + str(round(hold)) + ' weeks (before costs)':<47}{dr['n']:>5}{dr['mean']:>+7.2f}   (median {dr['median']:+.2f}, {dr['share_positive']:.0f}% positive)", flush=True)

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
