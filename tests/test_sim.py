import json
import re
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from tlh_sim import Config, simulate, yearly  # noqa: E402


def toy(path_a, path_b, path_c=None):
    idx = pd.bdate_range("2020-01-01", periods=len(path_a))
    data = {"A": path_a, "B": path_b}
    if path_c is not None:
        data["C"] = path_c
    px = pd.DataFrame(data, index=idx, dtype=float)
    uni = pd.DataFrame({"ticker": list(data), "sleeve": ["S1", "S1", "S2"][: len(data)]})
    return px, uni


def test_no_harvest_when_prices_only_rise():
    n = 400
    px, uni = toy(np.linspace(100, 200, n), np.linspace(50, 90, n))
    out = simulate(px, uni, Config(start=px.index[0], years=1, rebalance=False))
    assert out["harvest_loss"].sum() == 0


def test_harvest_books_exact_loss():
    # A drops 20% at day 30 and stays there. B flat. Initial 1M in one sleeve, 500k each.
    n = 300
    a = np.r_[np.full(30, 100.0), np.full(n - 30, 80.0)]
    px, uni = toy(a, np.full(n, 10.0))
    out = simulate(px, uni, Config(start=px.index[0], years=1, rebalance=False))
    assert out["harvest_loss"].sum() == pytest.approx(100_000, rel=1e-9)
    # value is conserved: harvesting moves money, it does not destroy it
    assert out["value"].iloc[-1] == pytest.approx(900_000, rel=1e-9)


def test_small_dip_below_threshold_not_harvested():
    n = 300
    a = np.r_[np.full(30, 100.0), np.full(n - 30, 97.0)]
    px, uni = toy(a, np.full(n, 10.0))
    out = simulate(px, uni, Config(start=px.index[0], years=1, threshold=0.05, rebalance=False))
    assert out["harvest_loss"].sum() == 0


def test_wash_sale_blocks_rebuy():
    # A drops, gets harvested. It cannot be bought again for 31 days, so the
    # proceeds land in B, and A is never bought on the harvest date.
    n = 300
    a = np.r_[np.full(30, 100.0), np.full(n - 30, 80.0)]
    px, uni = toy(a, np.full(n, 10.0))
    cfg = Config(start=px.index[0], years=1, rebalance=False)
    out = simulate(px, uni, cfg)
    harvest_day = out.loc[out["harvest_loss"] > 0, "date"].iloc[0]
    assert harvest_day > px.index[29]


def test_rebalance_realizes_gain_on_trim():
    n = 300
    a = np.linspace(100, 200, n)  # sleeve S1 doubles
    c = np.full(n, 10.0)           # sleeve S2 flat
    px, uni = toy(a, np.full(n, 10.0), c)
    out = simulate(px, uni, Config(start=px.index[0], years=1, rebalance=True))
    y = yearly(out)
    assert y["reb_gain"].sum() > 0
    assert out["harvest_loss"].sum() == 0


def test_readme_numbers_match_results():
    s = json.loads((ROOT / "results" / "summary.json").read_text())
    readme = (ROOT / "README.md").read_text()
    pairs = re.findall(r"<!--num:([a-z0-9_.]+)-->([-0-9.]+)", readme)
    assert len(pairs) >= 6, "README must tag its headline numbers"
    for key, shown in pairs:
        node = s
        for part in key.split("."):
            node = node[part]
        assert float(shown) == pytest.approx(float(node)), f"{key}: README {shown} vs results {node}"
