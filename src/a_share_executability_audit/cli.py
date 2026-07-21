from __future__ import annotations

import argparse
from pathlib import Path

import numpy as np
import pandas as pd

from . import __version__
from .core import AuditConfig, portfolio_summary, run_audit_with_portfolios


def _demo_panel() -> pd.DataFrame:
    """Create deterministic synthetic data; it contains no market observations."""
    rng = np.random.default_rng(7)
    dates = pd.bdate_range("2024-01-02", periods=80)
    records: list[dict[str, object]] = []
    for asset in range(40):
        price = 10 + asset / 10
        for position, date in enumerate(dates):
            pre_close = price
            overnight = rng.normal(0, 0.012)
            open_price = pre_close * (1 + overnight)
            close_price = open_price * (1 + rng.normal(0, 0.015))
            signal = rng.normal() + (0.4 if asset % 10 == 0 and position % 9 == 0 else 0)
            up_limit = pre_close * 1.10
            down_limit = pre_close * 0.90
            if asset % 10 == 0 and position % 9 == 1:
                open_price = up_limit
            records.append({
                "trade_date": date, "symbol": f"S{asset:03d}", "open": open_price,
                "close": close_price, "pre_close": pre_close, "amount": 1_000_000,
                "volume": 100_000, "up_limit": up_limit, "down_limit": down_limit,
                "demo_signal": signal,
            })
            price = close_price
    return pd.DataFrame(records)


def _methodology() -> str:
    return """# Methodology\n\nSignal values are assumed known after close(t). Paper and constrained portfolios enter at open(t+1). Paper portfolios exit at open(t+1+h). Constrained portfolios reject stocks that open at the upper limit, are suspended, or are excluded by the optional ST filter. An exit at the lower limit or during a suspension is delayed by up to the configured number of market days. ST status after entry does not independently block an exit. `positions.csv` records every selected security, including entry blocks and actual exit dates. `calendar_portfolio.csv` allocates at most 1/horizon of initial NAV to each new cohort and caps allocation by free cash; delayed exits reduce later allocation. Results are conservative feasibility estimates, not realised execution PnL.\n"""


def main() -> None:
    parser = argparse.ArgumentParser(description="Audit paper versus conservative A-share factor executability.")
    parser.add_argument("--input", type=Path, help="CSV panel with market columns and a signal column")
    parser.add_argument("--signal", help="Signal column; larger values form the long portfolio")
    parser.add_argument("--horizons", default="5,20", help="Comma-separated holding horizons")
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--demo", action="store_true", help="Run a deterministic synthetic demonstration")
    parser.add_argument("--include-st", action="store_true", help="Do not exclude rows marked is_st")
    parser.add_argument("--version", action="version", version=f"a-share-executability-audit {__version__}")
    args = parser.parse_args()
    if args.demo:
        panel, signal = _demo_panel(), "demo_signal"
        args.output.mkdir(parents=True, exist_ok=True)
        panel.to_csv(args.output / "synthetic_demo_panel.csv", index=False)
    elif args.input and args.signal:
        panel, signal = pd.read_csv(args.input), args.signal
    else:
        parser.error("Provide --demo, or both --input and --signal.")
    horizons = tuple(int(value) for value in args.horizons.split(",") if value.strip())
    summary, daily, positions, portfolio = run_audit_with_portfolios(
        panel, signal, AuditConfig(horizons=horizons, exclude_st=not args.include_st)
    )
    args.output.mkdir(parents=True, exist_ok=True)
    summary.to_csv(args.output / "summary.csv", index=False)
    daily.to_csv(args.output / "daily_metrics.csv", index=False)
    positions.to_csv(args.output / "positions.csv", index=False)
    portfolio.to_csv(args.output / "calendar_portfolio.csv", index=False)
    portfolio_summary(portfolio).to_csv(args.output / "portfolio_summary.csv", index=False)
    (args.output / "methodology.md").write_text(_methodology(), encoding="utf-8")
    print(summary.to_string(index=False))


if __name__ == "__main__":
    main()
