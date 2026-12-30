# 20 EMA breakout: backtester and trade viewer

Daily strategy for NSE stocks, long only, delivery trades.

* **Buy**: the day's close crosses above the 20 EMA (the previous close was at or below it) **and that candle is green**.
  The order is taken at the **next day's open**.
* **Stop-loss**: **2.5% below the entry price**, checked every day from the entry day. If the low touches it you are
  out at the stop price, or at the open if the stock gapped below it.
* **Sell (profit-aware, the default)**: once 3 red candles in a row have formed (Heikin Ashi by default, regular candles
  optional): if the trade is **not in profit** (the close is at or below your buy price) sell at the next open; if it **is in
  profit**, keep holding until **5 red candles in a row** or a **close more than 5% below the 20 EMA**, whichever comes first.
  A trade that slips from profit into loss while the red streak runs is sold at once, and a green candle ends the streak.
  Settings > Sell rule changes the numbers or switches it off (then it is the original "always sell at the 3rd red candle").
  The stop-loss, if hit first, ends the trade.

One signal module (`ema_backtester/signals.py`) feeds both this app and the live Telegram alert
(`weekly_alert.py`), so the backtest and the alert cannot drift apart.

## Set up (about 10 minutes)

1. **Python 3.11+** and **Postgres 14+**.
   No Postgres? `docker compose up -d` starts one (see `docker-compose.yml`).
2. Install and point the app at your database:
   ```bash
   python -m venv .venv && source .venv/bin/activate        # Windows: .venv\Scripts\activate
   pip install -r requirements.txt
   export DATABASE_URL=postgresql://postgres@localhost:5432/ema_bt   # Windows: set DATABASE_URL=...
   createdb -U postgres ema_bt                                        # once
   ```
3. Load your stocks and the prices (first run downloads full history, about 1 to 3 minutes for 100 stocks):
   ```bash
   python -m ema_backtester init-db
   python -m ema_backtester load-symbols my_stocks.txt
   python -m ema_backtester update
   python -m ema_backtester serve        # open http://127.0.0.1:5000
   ```
   Later, `python -m ema_backtester update` (or the **Update data** button) fetches only new days.
   Failures (a wrong ticker, Yahoo rate limit) are listed in the app and in the command output; run
   `update` again to retry. If Yahoo spells a name differently, add `SYMBOL,YAHOO.TICKER` to `symbol_map.csv`.
4. Want to look around without internet? `python scripts/seed_demo.py 40` loads **synthetic** prices
   (clearly not real). Use a separate database for it.

## Using the app

* **Filter bar**: candle type and fill price re-run the backtest (results are cached); symbol, outcome, exit reason,
  which cross (1st, 2nd...), entry dates and holding days filter instantly. The key figures follow the filters.
* **Trade list**: click or use ↑ / ↓. Each row has a bar showing the size of the result.
* **Chart**: daily candles (Heikin Ashi or regular toggle), the EMA, markers for the cross, the buy, the red candles
  that triggered the exit (R1..R3, amber outline) and the sell or stop.
* **Cost card**: gross, slippage, every charge, net. It always adds up to the cent.
* **Key figures** (they follow the filters): trades, win rate, **total profit on trades** (sum of the winning trades, after
  costs), **total loss on trades** (sum of the losing trades), **net P&L**, **gross P&L**, **XIRR**, profit factor.
  Total profit + total loss = net P&L. Gross - slippage - charges = net.
* **XIRR and profit and loss tab**: XIRR (the yearly return on the money actually put to work, counting every buy and sell
  on its real date), XIRR counting open positions, a cross-check, a gross-versus-net table of winning and losing trades,
  money in the market over time, and results by year. This tab always shows every trade in the backtest.
* **Settings**: every parameter. **Compare strategies** (also a table of the original sell against the profit-aware sell and variations): HA vs regular and next-open vs same-close, side by side,
  plus a table of no stop vs 1.5 / 2.5 / 4 / 6 / 8% stops so you can see what the stop does to results.
* **Rules and assumptions**: the plain-language list of every choice made (below).
* Results are cached in Postgres per (settings, data version). Updating prices or changing a setting creates a new
  run automatically, so you never see stale numbers.

## Choices made where the rules could be read two ways

| Question | Choice |
|---|---|
| Which bar triggers, which fills | Signal on a finished daily bar. Default fill: **next day's open**. "Same day's close" is offered but flagged optimistic. |
| A cross and an exit on the same day | Exit, and **ignore** the buy (toggle: exit and re-enter at the same fill). |
| Doji (open = close) | Not red. |
| Third red fires again on the 4th, 5th red? | **No**: only on the day the Nth red forms. |
| Buy while holding / sell while flat | Ignored. One position per stock. |
| Stop-loss (default 2.5%) | Measured from the entry price before slippage, rounded down to the tick. Checked from the entry bar on (an entry at the open can be stopped out the same day). If low <= stop, fill at `min(stop, open)`, so a gap fills at the open. The sell fill then also gets slippage. |
| "Green" candle | Same candle type as the red rule (Heikin Ashi by default): close above open. A doji is neither green nor red. Setting: "Entry candle must be green". |
| After a stop-out | A new buy needs a fresh cross above the EMA on a green candle. |
| Signal on the last bar of data | Listed as **pending**, never counted as a trade. |
| Position open at the end | Shown as open, valued at the last close with estimated selling costs, kept out of closed-trade metrics. |
| Warm-up | First 60 bars per stock never signal (setting). Volume filter needs 20 prior bars. |
| Splits, bonuses, dividends | Prices adjusted with Yahoo's adjusted close. Volume is not adjusted. A revised adjusted price triggers a full re-download of that stock. |
| Holidays / missing days | No candle, skipped, nothing invented. |
| Circuit-limit days | Treated normally. A fill at the open or close is assumed possible, which may not hold when a stock is locked. |
| Failed download, too little history | Stock left out and listed under **Not tested**. |
| Rupee amount too small for one share | Signal skipped and noted. |
| Today's unfinished candle | Dropped while NSE is open (before 15:45 IST). |
| Drawdown | Closed-trade equity curve from the starting capital; rupee and percent maxima measured separately. |
| Time in market | Days held ÷ (stocks tested × trading days in range). |

## Costs (delivery)

Checked on 19 Dec 2026 against Groww's pricing and help pages. **Rates change; confirm against your contract notes.**
All rates live in `ema_backtester/costs.py`.

* Brokerage: lower of ₹20 and 0.1% per order, at least ₹2 (Groww's help page for delivery orders).
  Another Groww page I found listed a different brokerage line, so treat this as the number to verify first.
  It is a setting in the app.
* STT 0.1% on buy and sell. NSE exchange charge 0.00297%, SEBI 0.0001%, investor protection fund 0.0001% (all both sides).
  Stamp duty 0.015% on buy. Depository ₹3.50 + Groww ₹16.50 per sale (none under ₹100). GST 18% on brokerage,
  exchange, SEBI, IPFT and depository charges.
* Slippage: 0.1% of price per side by default; buys round up and sells round down to the ₹0.05 tick.

## Time frames and research

* **Time frame** (daily, weekly, monthly) is in the filter bar and Settings. Weekly and monthly bars are built from the daily
  data; a bar still forming is ignored; fills at "next open" happen on the next bar's first trading day. Switching resets the
  warm-up bars. A 2.5% stop is far too tight for weekly bars (try 8 to 12%).
* `python -m ema_backtester research --out research_report.html` compares time frames, candle types and stops, tests one
  change at a time, and looks inside the trades (how far winners dip, results by market condition and by year), each with a
  first-half / second-half split and a 95% interval. It also compares with simply holding the stocks.
* `scripts/research_csv.py` and `scripts/bias_check.py` run the same on folders of CSV files. See `RESEARCH_FINDINGS.md`
  for what they showed on 21 Dec 2026, and read its cautions before changing any rule.

## Tests

```bash
pip install -r requirements-dev.txt
export TEST_DATABASE_URL=postgresql://postgres@localhost:5432/ema_test   # a throwaway database: tables are dropped!
pytest -q                           # 162 tests; DB tests are skipped if Postgres is unreachable
python scripts/hand_check.py        # one trade with every number, for checking by hand
```
Optional UI smoke test (needs Node and `npm i jsdom`, with the app running on a *demo* database):
`node scripts/ui_smoke_test.js` (edit `BASE` at the top if your port differs).

What the tests cover: EMA, cross detection, Heikin Ashi, the Nth-red rule (including no repeat), both fill modes,
gap-down and intrabar stops, tick rounding, the full cost stack (one trade checked by hand), drawdown, open and
pending trades, data updates (incremental, splits, failures), caching and invalidation, the API, and **parity**
between the shared signals and the logic the live alert used before the refactor.

## Live alert (GitHub Actions): weekly, Saturday morning

The alert is `weekly_alert.py` (the old daily alert is gone). It uses the same signal code and settings as the backtester,
on **weekly** candles, and runs once a week after Friday's candle is complete.

1. In your alert repo, **delete or disable the old daily workflow** (Actions tab > the workflow > "..." > Disable workflow,
   or delete its file in `.github/workflows/`) and delete `weekly_alert.py`.
2. Copy in `ema_backtester/` (the whole folder), `weekly_alert.py`, `my_stocks.txt` and `requirements-alert.txt`, and add
   `github_workflows/weekly.yml` as `.github/workflows/weekly.yml` (Saturday 9:00 AM IST). The `BOT_TOKEN` and `CHAT_ID`
   secrets stay as they are.
3. Test it once with Actions > weekly-signals > Run workflow (the manual run sends even if the candle is a few days old).

What it sends: **BUY** for every stock in `my_stocks.txt` (the week closed above the 20 EMA on a green candle; buy at Monday's
open), and, **only for the stocks you list in `holdings.txt`**, **SELL** (the profit-aware rule: 3 reds and at a loss, or 5 reds, or
a close 5% below the EMA), **CHECK your buy price** (3 or 4 reds when it can't tell if you are in profit), **HOLD** (in profit, still
waiting) and, only if a stop is configured, **STOP-LOSS touched**. With no `holdings.txt` (or an empty one) there are no sell
alerts at all, and the message says so.

`holdings.txt`: one stock per line, `SYMBOL,buy_price` (see `holdings.example.txt`). You may type the company name instead of the
symbol (`Aadhar Housing Finance,450`). A stock in `holdings.txt` is checked for SELL even if it is not in `my_stocks.txt`.

**Company names:** the alert shows "Aadhar Housing Finance", not "AADHARHFC". Names come from `company_names.csv` (optional, one
`SYMBOL,Company name` per line), then from NSE's public equity list, then, for stocks that appear in the message only, from
Yahoo. A stock with no name found is shown by its symbol. To build `company_names.csv` for every NSE stock on your own computer:
`python scripts/make_company_names.py` (or save NSE's EQUITY_L.csv from your browser and add `--from-file EQUITY_L.csv`), then
commit the file. Set `SHOW_SYMBOL = True` in `weekly_alert.py` to show "Name (SYMBOL)".

A week whose Friday is a market holiday (last trading day Thursday) counts as complete from Saturday, so its signals are sent.
If the last complete weekly candle is more than 3 days old (for example a midweek run), nothing is sent.

The alert switches the backtester's settings to weekly bars with no stop-loss (a 2.5% stop only suits daily bars). To get the
same numbers in the app, choose Time frame = Weekly and Stop-loss = None. If you want a stop on weekly bars, set it in
`WEEKLY` at the top of `weekly_alert.py` and in the app. Small differences between the backtest and the alert are possible
because Heikin Ashi candles depend on how far back the history starts; they settle within a few weeks of data.

## Known limits

* Yahoo Finance data is free but unofficial: occasional gaps, revised adjusted prices and rate limits happen.
* Daily bars cannot tell which came first inside a day, so a stop and a target on one bar are not both modelled
  (only the stop exists). Stops are assumed to fill at the stop price unless gapped.
* No position limit or capital constraint: every signal is taken, so many simultaneous buys may need more money
  than you have. The equity curve starts from the capital you enter but does not stop trades when money runs out.
* Past results do not predict future ones, and this is not investment advice.

## Files

```
ema_backtester/signals.py   shared signal rules (pandas only)
ema_backtester/engine.py    trade simulation per stock
ema_backtester/costs.py     slippage, tick rounding, charges
ema_backtester/metrics.py   win rate, profit factor, drawdown...
ema_backtester/data.py      Yahoo download and incremental updates
ema_backtester/db.py        Postgres schema (symbols, candles, runs, trades)
ema_backtester/service.py   running backtests, caching, chart data
ema_backtester/app.py       Flask API    templates/ static/   the web page
weekly_alert.py              live Telegram alert using the shared signals
tests/                      pytest suite
```
