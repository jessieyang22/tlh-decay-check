"""Run every vintage (Jan 2010 to Jan 2021, 5 years each) under three setups and
write results/yearly.csv and results/summary.json."""
import json
from pathlib import Path

import pandas as pd

from tlh_sim import Config, simulate, yearly

ROOT = Path(__file__).parent
SETUPS = {
    "base": dict(contrib_pct=0.0, rebalance=True),
    "monthly_1pct_deposits": dict(contrib_pct=0.01, rebalance=True),
    "monthly_1pct_deposits_wash_aware": dict(contrib_pct=0.01, rebalance=True, wash_aware=True),
    "no_rebalance": dict(contrib_pct=0.0, rebalance=False),
}
VINTAGES = range(2010, 2022)


def load():
    px = pd.read_csv(ROOT / "data" / "raw" / "prices.csv", index_col=0, parse_dates=True).ffill()
    uni = pd.read_csv(ROOT / "data" / "universe.csv")
    return px, uni


def main():
    px, uni = load()
    frames = []
    for name, kw in SETUPS.items():
        for v in VINTAGES:
            start = px.index[px.index >= f"{v}-01-01"][0]
            y = yearly(simulate(px, uni, Config(start=start, **kw)))
            y["setup"] = name
            frames.append(y)
            print(name, v, " ".join(f"{h:.1f}" for h in y["harvest_pct"]))
    allr = pd.concat(frames, ignore_index=True)
    out = ROOT / "results"
    out.mkdir(exist_ok=True)
    allr.round(4).to_csv(out / "yearly.csv", index=False)

    s = {}
    for name in SETUPS:
        r = allr[allr.setup == name]
        med = r.groupby("year")["harvest_pct"].median()
        tot = r.groupby("vintage").agg(loss=("harvest_loss", "sum"), gain=("reb_gain", "sum"),
                                       contrib=("contrib", "sum"))
        tot["loss_pct_of_money_in"] = 100 * tot["loss"] / (1_000_000 + tot["contrib"])
        entry = {
            "median_harvest_pct_by_year": {int(k): round(float(x), 1) for k, x in med.items()},
            "median_5yr_loss_pct_of_money_in": round(float(tot["loss_pct_of_money_in"].median()), 1),
            "share_of_5yr_loss_in_year1_median": round(float(
                (r[r.year == 1].set_index("vintage")["harvest_loss"] / tot["loss"]).median() * 100), 1),
            "vintages": len(tot),
        }
        if name != "no_rebalance":
            cov = tot["loss"] / tot["gain"].where(tot["gain"] > 0)
            entry["median_5yr_loss_to_rebalance_gain_ratio"] = round(float(cov.median()), 2)
            entry["vintages_where_losses_cover_rebalance_gains"] = int((tot["loss"] >= tot["gain"]).sum())
            # year 4-5 coverage: are trims still matched by harvests late in life
            late = r[r.year >= 4].groupby("vintage").agg(loss=("harvest_loss", "sum"), gain=("reb_gain", "sum"))
            entry["vintages_late_losses_cover_late_gains"] = int((late["loss"] >= late["gain"]).sum())
        s[name] = entry
    (out / "summary.json").write_text(json.dumps(s, indent=2))
    print(json.dumps(s, indent=2))


if __name__ == "__main__":
    main()
