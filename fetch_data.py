"""Pull the universe and prices.

Universe: current S&P 500 members in three GICS sectors (Information Technology,
Energy, Health Care), from the Wikipedia constituents table.
Prices: daily adjusted closes (splits and dividends) from Yahoo's public chart
endpoint, 2010-01-01 to the latest close. Raw prices are cached in data/raw/
and are NOT committed (gitignored). Only the ticker list is committed.
"""
import io
import json
import time
from pathlib import Path

import pandas as pd
import requests

ROOT = Path(__file__).parent
RAW = ROOT / "data" / "raw"
UA = {"User-Agent": "Mozilla/5.0 (research script)"}
SECTORS = {"Information Technology": "Tech", "Energy": "Energy", "Health Care": "Health"}
START = 1262304000  # 2010-01-01 UTC


def fetch_universe() -> pd.DataFrame:
    url = "https://en.wikipedia.org/wiki/List_of_S%26P_500_companies"
    html = requests.get(url, headers=UA, timeout=30).text
    df = pd.read_html(io.StringIO(html), attrs={"id": "constituents"})[0]
    df = df[df["GICS Sector"].isin(SECTORS)].copy()
    df["sleeve"] = df["GICS Sector"].map(SECTORS)
    df["ticker"] = df["Symbol"].str.replace(".", "-", regex=False)
    out = df[["ticker", "Security", "GICS Sector", "sleeve"]].rename(columns={"Security": "name", "GICS Sector": "gics_sector"})
    out = out.sort_values(["sleeve", "ticker"]).reset_index(drop=True)
    out.to_csv(ROOT / "data" / "universe.csv", index=False)
    return out


def fetch_prices(ticker: str) -> pd.Series | None:
    path = RAW / f"{ticker}.json"
    if not path.exists():
        url = (f"https://query1.finance.yahoo.com/v8/finance/chart/{ticker}"
               f"?period1={START}&period2={int(time.time())}&interval=1d&events=div,splits")
        for attempt in range(4):
            try:
                r = requests.get(url, headers=UA, timeout=30)
                break
            except requests.RequestException:
                time.sleep(5 * (attempt + 1))
        else:
            print("fail", ticker, "connection")
            return None
        if r.status_code != 200:
            print("fail", ticker, r.status_code)
            return None
        path.write_text(r.text)
        time.sleep(0.4)
    js = json.loads(path.read_text())
    res = js["chart"]["result"][0]
    ts = pd.to_datetime(res["timestamp"], unit="s").normalize()
    adj = res["indicators"]["adjclose"][0]["adjclose"]
    s = pd.Series(adj, index=ts, name=ticker, dtype=float)
    return s[~s.index.duplicated(keep="last")]


def main():
    RAW.mkdir(parents=True, exist_ok=True)
    uni = fetch_universe()
    series = []
    for t in uni["ticker"]:
        s = fetch_prices(t)
        if s is not None:
            series.append(s)
    px = pd.concat(series, axis=1).sort_index()
    px.to_csv(RAW / "prices.csv")
    print(f"universe {len(uni)} names, prices {px.shape}, {px.index.min().date()} to {px.index.max().date()}")


if __name__ == "__main__":
    main()
