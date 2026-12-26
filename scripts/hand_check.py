"""Print ONE trade with every number, so you can verify it by hand against a chart.
Uses a small made-up price pattern (the same one the tests use). Usage: python scripts/hand_check.py
"""
import sys

sys.path.insert(0, ".")
import pandas as pd  # noqa: E402

from ema_backtester import costs, engine  # noqa: E402
from ema_backtester.config import DEFAULTS  # noqa: E402
from ema_backtester.signals import compute_signals  # noqa: E402

rows = [(100, 101, 99, 100)] * 30 + [(90, 91, 89, 90)] * 5
rows += [(95, 106, 94, 105), (106, 108, 105, 107)]
rows += [(107, 108, 104, 105), (105, 106, 102, 103), (103, 104, 100, 101)]
rows += [(100, 101, 99, 100)] * 25
idx = pd.bdate_range("2026-01-05", periods=len(rows))
df = pd.DataFrame(rows, columns=["Open", "High", "Low", "Close"], index=idx).assign(Volume=1e6)
p = dict(DEFAULTS, candle="regular", warmup=20)

sig = compute_signals(df, p)
print("Bars around the trade (regular candles):")
print(pd.concat([df[["Open", "High", "Low", "Close"]], sig[["ema", "red", "buy", "sell"]].round(2)], axis=1).iloc[33:42].to_string())
t = engine.backtest_symbol("DEMO", df, p)[0][0]
print(f"\nRules in use: green-candle cross, stop-loss {p['stop_pct']}%, exit on {p['red_count']} red candles")
print("\nTrade:")
for k in ("entry_signal_date", "entry_date", "entry_raw", "entry_price", "stop", "exit_reason", "exit_signal_date",
          "exit_date", "exit_raw", "exit_price", "qty", "gross", "slippage", "net"):
    print(f"  {k:<18} {t[k]}")
print("  charges            ", t["charges"])
print("\nBy hand:")
bf, sf = costs.buy_fill(106, p), costs.sell_fill(t["exit_raw"], p)
print(f"  signal    = bar 23-Feb: close 105 crossed above the EMA and the candle is green (open 95 < close 105)")
print(f"  entry     = next day's open 106; buy fill = 106 x 1.001 = 106.106 -> up to tick = {bf}")
print(f"  stop      = 106 x (1 - 2.5%) = 103.35; 25-Feb low is 104 (holds), 26-Feb low is 102 (touches the stop)")
print(f"  exit      = stop price {t['exit_raw']} (the day opened at 105, above the stop, so no gap); sell fill = {t['exit_raw']} x 0.999 -> down to tick = {sf}")
print(f"  qty       = floor(50000 / {bf}) = {int(50000 // bf)}")
print(f"  gross     = ({t['exit_raw']} - 106) x {t['qty']} = {round((t['exit_raw'] - 106) * t['qty'], 2)}")
print(f"  net       = ({sf} - {bf}) x {t['qty']} - charges {t['charges']['total']} = {round((sf - bf) * t['qty'] - t['charges']['total'], 2)}")
