# Update: the profit-aware sell rule (tested 21 Dec 2026)

Rule: once 3 red candles in a row have formed, sell if the trade is not in profit (close at or below the buy price); if it is in profit,
keep holding until 5 red candles in a row OR a close more than 5% below the 20 EMA, whichever is first. Same data and split as below.
Weekly bars, no stop-loss (the original buy rule):

| | Trades | Avg per trade | Win rate | Total profit | Total loss | Net P&L | XIRR | Avg hold | 1st half / 2nd half |
|---|---|---|---|---|---|---|---|---|---|
| YOUR LIST, original sell | 1022 | +11.63% | 43% | Rs 87.9 lakh | -Rs 28.9 lakh | Rs 59.1 lakh | 36.0% | 84 d | +6.48 / +15.10 |
| YOUR LIST, profit-aware | 959 | +23.07% | 37% | Rs 139.7 lakh | -Rs 29.6 lakh | Rs 110.2 lakh | 41.3% | 122 d | +13.24 / +27.27 |
| OTHER 271 STOCKS, original sell | 3768 | +5.98% | 39% | Rs 218.9 lakh | -Rs 106.6 lakh | Rs 112.3 lakh | 24.3% | 81 d | +5.10 / +6.49 |
| OTHER 271 STOCKS, profit-aware | 3534 | +10.32% | 32% | Rs 289.1 lakh | -Rs 107.2 lakh | Rs 181.8 lakh | 27.3% | 112 d | +9.09 / +10.26 |

Variations on your list (weekly): 4 reds or 5% below EMA: +16.40%, XIRR 41.4%; 6 reds: +27.21%, XIRR 41.9%; 5 reds or 3%: +22.56%, XIRR 41.3%;
5 reds or 8%: +23.36%, XIRR 40.7%; 5 reds only: +23.47%, XIRR 40.9%.
Daily bars with the 2.5% stop (your list): original -0.15% per trade, XIRR -5.3%, net -Rs 5.5 lakh; profit-aware +0.33%, XIRR +7.1%,
net +Rs 11.3 lakh (first half -0.62%, second half +0.98%): better, but still weak on daily bars.

What this says
* The rule helped on both stock groups and in both halves. The gain comes from letting winners run: total loss barely changed
  (-28.9 to -29.6 lakh) while total profit rose (87.9 to 139.7 lakh).
* It is not free. The win rate drops (43% to 37%, 39% to 32%) because some trades held in profit slide back before the exit, and the
  average hold is about a month longer, so more money is tied up. That is why XIRR rises less (36.0% to 41.3%, 24.3% to 27.3%) than
  profit per trade does.
* The "5% below the 20 EMA" limit hardly matters (5 reds only: XIRR 40.9% vs 41.3%). What helps is waiting for more red candles;
  6 reds was slightly better still. Waiting longer also adds risk in a falling market, which this sample (2016 to 2026, mostly rising) tests little.
* By year (weekly, average per trade, original vs profit-aware): better in 2018 and 2021 to 2026, worse in 2017 (+7.9 vs +3.1), 2019
  (-4.0 vs -7.2) and 2020 (+4.0 vs -3.0) on your list, and worse in 2017, 2020 and 2023 on the other stocks (2023: +13.6 vs +6.8).
  The years it loses are the ones with sharp reversals.
* The same cautions as below apply: hindsight in the stock lists, one long rising period, and many settings tried.

---

# What the backtests said (run on 21 Dec 2026)

**Data:** public NSE end-of-day files (github.com/BennyThadikaran/eod2_data), adjusted for splits and bonuses but not
dividends, 1 Jan 2016 to 4 Dec 2026. Your list: 101 stocks (3 of your symbols are not in that data set: DIAPOWER, ASMTEC,
TRIL; 2 had under a year of history). Comparison universe: 271 other liquid NSE stocks drawn at random.
In-sample = before 22 Jul 2022, out-of-sample = after. Returns are % of the money put in each trade, after slippage and charges
(about 0.65% per trade). Every trade is ₹50,000, no limit on how many run at once.

## 1. The 2.5% stop-loss is what makes the daily strategy lose money
| Daily, Heikin Ashi | Your list: avg per trade | Win rate | Neutral universe |
|---|---|---|---|
| 2.5% stop (current) | -0.15% (PF 0.94) | 20% | -0.18% |
| 4% | +0.27% | 28% | +0.05% |
| 8% | +0.60% | 35% | +0.33% |
| No stop | +1.00% | 36% | +0.55% |

74% of trades hit the 2.5% stop, on average 1.6 days after entry, losing 3.2% each. 44% of trades that would have gone on
to win dipped 2.5% or more first (22% dipped 4%, 10% dipped 6%). Daily candles in these stocks simply move more than 2.5%.

## 2. Weekly and monthly look better per trade, mostly because trades last longer
Weekly, no stop: +11.6% per trade on your list (+6.0% neutral), about 12 weeks held, positive in both halves.
Monthly: +123% per trade on 124 trades. That number is not believable as a forecast: your list was picked from stocks that
already grew strongly, so holding them through any trend looks wonderful. Per 30 days held, weekly is about +4.2% and daily
no-stop about +1.9% on your list; on the neutral universe +2.2% and +1.0%. Fewer, longer trades also pay the 0.65% cost less often.

## 3. The 20 EMA entry adds little beyond owning stocks that went up
Buying ANY of these stocks on ANY day and holding the same number of bars:
| Universe | Hold anything (before costs) | Strategy, no stop (after costs) |
|---|---|---|
| Your list, daily, 11 bars | +1.56% | +1.00% |
| Neutral, daily, 11 bars | +1.02% (about +0.4% after costs) | +0.55% |
| Neutral, weekly, 12 bars | +5.76% | +5.98% |
So most of the profit is the market going up in these stocks, not the signal. The gaps are within the margin of error.

## 4. Changes that helped in BOTH universes and BOTH halves (daily, Heikin Ashi, 8% stop as the base)
* Exit after 4 / 5 / 6 red candles instead of 3: neutral +0.33 -> +0.67 / +1.14 / +1.63; your list +0.60 -> +1.15 / +1.90 / +2.83.
  Holds get longer (15 -> 21 / 28 / 37 days), so this is partly more market exposure, but it also cuts costs.
* A volatility stop (4 x ATR) beat a fixed 8% stop: neutral +0.51 vs +0.33; your list +0.93 vs +0.60.
* Only buying when the close is above the 50 EMA: neutral +0.44 vs +0.33; your list +0.83 vs +0.60 (small, within noise alone).
Did NOT help: volume above 1.5x (hurt), RSI above 50 (nothing), EMA 50 instead of 20 (worse), regular candles (worse than
Heikin Ashi), the green-candle requirement (no change at all: a cross on a red candle was rare).

Combined (4 x ATR stop, 5 reds, close above 50 EMA): neutral +1.86% (first half +1.87, second half +1.67),
your list +3.50% (+2.17 / +4.32), versus -0.18% and -0.15% for the current rules.

## 5. Cautions that matter more than any of the numbers
* Survivorship: both universes are stocks listed TODAY. Your list was also chosen by a growth screen, so it flatters trend following.
* Regime: results swing with the market. The current and the improved rules both lost money in 2018 and 2019 on your list; 2025 was weak
  (between -0.6% and +1.1% per trade depending on the rules and the universe) and was also weak for simply holding stocks (+0.5% to +1.6%).
* A 4 x ATR stop sits on average 15 to 17% below the entry. A loss is then about 6 times larger than with a 2.5% stop, so
  position size must come down. The worst single trades were -38% (your list) and -58% (neutral): gaps happen.
* Many settings were tried, so the best-looking one is partly luck. Confirm on data the rules have never seen (paper trade).
* Dividends are not included, and the max-drawdown percentages assume unlimited simultaneous positions on a Rs 10 lakh base: do not
  read them as what a real account would have gone through.
