# tlh-decay-check

How much tax-loss harvesting does a sector-weighted direct index actually throw off, year by year, and how much of the gain from rebalancing trims do those losses cover? A lot-level backtest on 156 S&P 500 stocks over 12 start years (2010 to 2021).

## Why this, and who it is for

[Autonomous](https://becomeautonomous.com) (Autonomous Technologies Group, [YC F25](https://www.ycombinator.com/companies/autonomous-technologies-group), New York) is an AI wealth manager. Its site describes an "Autonomous Index", a sector-weighted portfolio rebalanced to target weights, where trims are paired with harvested losses to offset gains. The YC page also describes personalized direct indexing with continuous monitoring for tax-loss harvesting, rebalancing, and cash deployment.

Those three jobs (harvest, rebalance, deploy cash) interact. Every buy restarts the 30-day wash-sale clock on that name, and every rebalance trim realizes a gain. This repo measures the interaction on real prices with a transparent rule set, so the numbers can be compared against any production engine.

## What I built

- `fetch_data.py` pulls the universe (current S&P 500 members in Information Technology, Energy, and Health Care from the Wikipedia constituents table, mapped to Tech, Energy, and Health sleeves) and daily split and dividend adjusted closes from Yahoo's public chart endpoint, Jan 2010 to Dec 18, 2026. Raw prices are cached locally and not committed.
- `tlh_sim.py` is a lot-level simulator. $1M is split equally across the three sleeves and equally across names inside each sleeve. On the first trading day of each month it
  1. adds the optional deposit to the sleeves furthest below target,
  2. harvests every lot down 5% or more from cost, unless a kept lot of that name was bought in the prior 30 days (wash sale), then blocks rebuying that name for 31 days and puts the proceeds into sleeve peers,
  3. on quarter starts, trims overweight sleeves back to target selling highest-cost lots first (HIFO) and logs the realized gain.
- `run_all.py` runs 12 vintages (each January from 2010 to 2021, 5 years each) under four setups and writes `results/yearly.csv` and `results/summary.json`.
- `tests/` checks the harvest math, the threshold, the wash-sale block, the rebalance gain, and that every headline number below matches `results/summary.json`.

## Results (median across 12 vintages)

**Harvest decays fast.** In the base setup (lump sum, quarterly rebalance), the median vintage harvested <!--num:base.median_harvest_pct_by_year.1-->8.8% of portfolio value in year 1, then <!--num:base.median_harvest_pct_by_year.2-->2.7% in year 2 and <!--num:base.median_harvest_pct_by_year.4-->1.4% in year 4. Year 1 held <!--num:base.share_of_5yr_loss_in_year1_median-->28.6% of the 5-year total for the median vintage. Over 5 years the median vintage harvested <!--num:base.median_5yr_loss_pct_of_money_in-->23.1% of the money put in.

**Rebalancing keeps the harvest alive.** With no rebalancing, year 4 harvest drops to <!--num:no_rebalance.median_harvest_pct_by_year.4-->0.4% and the 5-year total to <!--num:no_rebalance.median_5yr_loss_pct_of_money_in-->18.5%. The buys on the underweight side of each rebalance create fresh lots that can be harvested later.

**Trims outrun harvests late in life.** Over the full 5 years, harvested losses were at least as large as rebalancing gains in <!--num:base.vintages_where_losses_cover_rebalance_gains-->6 of 12 vintages (median ratio <!--num:base.median_5yr_loss_to_rebalance_gain_ratio-->1.0). In years 4 and 5 alone, losses covered gains in only <!--num:base.vintages_late_losses_cover_late_gains-->1 of 12.

**Where new cash goes matters most.** With a monthly deposit of 1% of the starting value, spreading each deposit across every name in the sleeve restarts the wash-sale clock on every name it buys, every month. The median vintage then harvested only <!--num:monthly_1pct_deposits.median_harvest_pct_by_year.1-->3.6% in year 1 and <!--num:monthly_1pct_deposits.median_5yr_loss_pct_of_money_in-->14.2% of money put in over 5 years. Routing the same deposits only into names that hold no losing lot ("wash-aware") lifted that to <!--num:monthly_1pct_deposits_wash_aware.median_harvest_pct_by_year.1-->9.3% in year 1 and <!--num:monthly_1pct_deposits_wash_aware.median_5yr_loss_pct_of_money_in-->19.9% over 5 years, and losses covered rebalance gains in <!--num:monthly_1pct_deposits_wash_aware.vintages_where_losses_cover_rebalance_gains-->11 of 12 vintages versus <!--num:monthly_1pct_deposits.vintages_where_losses_cover_rebalance_gains-->10 of 12.

Per-vintage, per-year numbers are in `results/yearly.csv`. The 2020 vintage is the outlier (about 31% harvested in year 1 from the March 2020 drawdown).

## How to run

```
python3.12 -m venv .venv && .venv/bin/pip install pandas numpy requests lxml pytest
.venv/bin/python fetch_data.py     # about 3 minutes, caches prices in data/raw/
.venv/bin/python run_all.py        # about 4 minutes
.venv/bin/python -m pytest -q
```

## Limits

- Survivorship bias. The universe is today's S&P 500 members, so names that were dropped or went bankrupt are missing. That likely understates losses available to harvest.
- Three sleeves only. Autonomous's index also has Space and Crypto sleeves. Most of those names have short public histories, so they are left out. Higher-volatility sleeves would likely harvest more.
- Harvested losses are measured in dollars, not tax saved. Harvesting lowers cost basis, so part of the benefit is deferral. Short versus long term character of rebalance gains is logged in `results/yearly.csv` but not netted against a tax schedule.
- Monthly checks only. A daily scan would catch intra-month dips and harvest more.
- Equal weight inside each sleeve, no trading costs, no tracking-error constraint on the substitutes bought after a harvest.
- One harvest rule (5% below cost) and one wash-aware rule. Both are simple on purpose and easy to swap.

## Data

Ticker and sector list from Wikipedia's "List of S&P 500 companies" (CC BY-SA 4.0), saved in `data/universe.csv`. Prices from Yahoo Finance's public chart endpoint, fetched by the script and not redistributed here.
