from __future__ import annotations

import sys
import unittest
from pathlib import Path

import numpy as np
import pandas as pd


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from a_share_executability_audit.core import (
    AuditConfig, portfolio_summary, run_audit, run_audit_detail, run_audit_with_portfolios,
)


def make_panel() -> pd.DataFrame:
    dates = pd.bdate_range("2024-01-02", periods=16)
    rows = []
    for asset in range(6):
        price = 10.0 + asset
        for index, date in enumerate(dates):
            pre_close = price
            open_price = pre_close * 1.002
            close_price = open_price * (1 + 0.002 * (asset - 2))
            if asset == 5 and index == 1:
                open_price = pre_close * 1.10
            rows.append({
                "trade_date": date, "symbol": f"S{asset}", "open": open_price,
                "close": close_price, "pre_close": pre_close, "amount": 1000,
                "volume": 100, "up_limit": pre_close * 1.10, "down_limit": pre_close * 0.90,
                "signal": float(asset),
            })
            price = close_price
    return pd.DataFrame(rows)


class AuditTests(unittest.TestCase):
    def test_upper_limit_entry_is_excluded_from_top_portfolio(self) -> None:
        summary, daily = run_audit(make_panel(), "signal", AuditConfig(horizons=(2,), min_universe=5))
        self.assertEqual(len(summary), 1)
        self.assertGreater(daily["top_entry_blocked_rate"].max(), 0)
        self.assertTrue(np.isfinite(summary.loc[0, "paper_top_return"]))

    def test_positions_explain_entry_block_and_exit_schedule(self) -> None:
        _, _, positions = run_audit_detail(make_panel(), "signal", AuditConfig(horizons=(2,), min_universe=5))
        blocked = positions.loc[positions["entry_block_reason"] == "upper_limit"]
        self.assertFalse(blocked.empty)
        self.assertFalse(blocked["executed"].any())
        self.assertTrue(positions["scheduled_exit_date"].notna().all())

    def test_lower_limit_exit_is_delayed_to_next_sellable_day(self) -> None:
        panel = make_panel()
        dates = sorted(panel["trade_date"].unique())
        panel.loc[panel["symbol"] == "S4", "signal"] = 10.0
        planned_exit = (panel["symbol"] == "S4") & (panel["trade_date"] == dates[3])
        panel.loc[planned_exit, "open"] = panel.loc[planned_exit, "down_limit"]
        _, _, positions = run_audit_detail(panel, "signal", AuditConfig(horizons=(2,), min_universe=5))
        cohort = positions.loc[(positions["signal_date"] == dates[0]) & (positions["symbol"] == "S4")].iloc[0]
        self.assertTrue(cohort["executed"])
        self.assertEqual(cohort["exit_delay_days"], 1)

    def test_calendar_portfolio_respects_cash_constraint(self) -> None:
        _, _, _, portfolio = run_audit_with_portfolios(
            make_panel(), "signal", AuditConfig(horizons=(2,), min_universe=5)
        )
        self.assertFalse(portfolio.empty)
        self.assertTrue((portfolio["nav"] > 0).all())
        self.assertTrue(portfolio["cash_weight"].between(0, 1).all())
        self.assertTrue((portfolio["gross_exposure"] <= 1.0 + 1e-12).all())
        self.assertTrue((portfolio["allocated_new_cohort_capital"] <= portfolio["requested_new_cohort_capital"] + 1e-12).all())
        summary = portfolio_summary(portfolio)
        self.assertEqual(summary.loc[0, "portfolio_days"], len(portfolio))
        self.assertLessEqual(summary.loc[0, "max_drawdown"], 0)

    def test_vendor_y_n_st_encoding_is_normalised(self) -> None:
        panel = make_panel()
        dates = sorted(panel["trade_date"].unique())
        panel["is_st"] = "N"
        panel.loc[(panel["symbol"] == "S5") & (panel["trade_date"] == dates[0]), "is_st"] = "Y"
        summary, _, positions = run_audit_detail(panel, "signal", AuditConfig(horizons=(2,), min_universe=5))
        first_cohort = positions.loc[positions["signal_date"] == dates[0]]
        self.assertNotIn("S5", first_cohort["symbol"].tolist())
        self.assertTrue(summary.loc[0, "st_filter_available"])

    def test_st_status_after_entry_does_not_block_exit(self) -> None:
        panel = make_panel()
        dates = sorted(panel["trade_date"].unique())
        panel["is_st"] = "N"
        panel.loc[(panel["symbol"] == "S4") & (panel["trade_date"] == dates[3]), "is_st"] = "Y"
        panel.loc[panel["symbol"] == "S4", "signal"] = 10.0
        _, _, positions = run_audit_detail(panel, "signal", AuditConfig(horizons=(2,), min_universe=5))
        cohort = positions.loc[(positions["signal_date"] == dates[0]) & (positions["symbol"] == "S4")].iloc[0]
        self.assertTrue(cohort["executed"])
        self.assertEqual(cohort["exit_delay_days"], 0)

    def test_duplicate_keys_fail_fast(self) -> None:
        panel = make_panel()
        duplicated = pd.concat([panel, panel.iloc[[0]]], ignore_index=True)
        with self.assertRaisesRegex(ValueError, "duplicate"):
            run_audit(duplicated, "signal", AuditConfig(horizons=(2,), min_universe=5))


if __name__ == "__main__":
    unittest.main()
