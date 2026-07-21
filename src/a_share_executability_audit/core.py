from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd


REQUIRED_COLUMNS = {
    "trade_date", "symbol", "open", "close", "pre_close", "amount",
    "volume", "up_limit", "down_limit",
}
NUMERIC_COLUMNS = REQUIRED_COLUMNS - {"trade_date", "symbol"}


@dataclass(frozen=True)
class AuditConfig:
    horizons: tuple[int, ...] = (5, 20)
    top_fraction: float = 0.10
    max_sell_delay: int = 5
    min_universe: int = 30
    limit_tolerance: float = 0.0001
    exclude_st: bool = True


def _validate(frame: pd.DataFrame, signal: str, config: AuditConfig) -> pd.DataFrame:
    missing = (REQUIRED_COLUMNS | {signal}) - set(frame.columns)
    if missing:
        raise ValueError(f"Input is missing columns: {', '.join(sorted(missing))}")
    if not 0 < config.top_fraction < 1:
        raise ValueError("top_fraction must be between 0 and 1")
    if not config.horizons or any(h < 1 for h in config.horizons):
        raise ValueError("horizons must contain positive integers")
    output = frame.copy()
    output["trade_date"] = pd.to_datetime(output["trade_date"], errors="raise")
    for column in NUMERIC_COLUMNS | {signal}:
        converted = pd.to_numeric(output[column], errors="coerce")
        invalid = output[column].notna() & converted.isna()
        if invalid.any():
            raise ValueError(f"Column {column!r} contains non-numeric values")
        output[column] = converted
    if output.duplicated(["trade_date", "symbol"]).any():
        raise ValueError("Input has duplicate trade_date-symbol rows")
    # is_st is optional; output fields record whether the filter was available.
    output["_st_available"] = "is_st" in output.columns
    if "is_st" in output.columns:
        raw_st = output["is_st"]
        if pd.api.types.is_bool_dtype(raw_st):
            output["_is_st"] = raw_st.fillna(False).astype(bool)
        else:
            output["_is_st"] = raw_st.astype("string").str.strip().str.upper().isin(
                {"1", "TRUE", "T", "Y", "YES", "ST", "*ST"}
            )
    else:
        output["_is_st"] = False
    return output.sort_values(["symbol", "trade_date"], kind="stable").reset_index(drop=True)


def _open_index(panel: pd.DataFrame) -> pd.Series:
    """Build an adjusted open-price index using vendor-adjusted pre_close."""
    group = panel.groupby("symbol", sort=False)
    one_period = (panel["close"] / panel["open"]) * (
        group["open"].shift(-1) / group["pre_close"].shift(-1)
    )
    one_period = one_period.where((one_period > 0.5) & (one_period < 1.5))
    return one_period.groupby(panel["symbol"], sort=False).transform(
        lambda value: np.log(value).fillna(0.0).shift(1, fill_value=0.0).cumsum()
    )


def _newey_west_tstat(values: pd.Series, lags: int) -> float:
    sample = values.dropna().to_numpy(dtype=float)
    if len(sample) < 30:
        return np.nan
    centered = sample - sample.mean()
    variance = np.mean(centered * centered)
    for lag in range(1, min(lags, len(sample) - 1) + 1):
        covariance = np.mean(centered[lag:] * centered[:-lag])
        variance += 2 * (1 - lag / (lags + 1)) * covariance
    return sample.mean() / np.sqrt(variance / len(sample)) if variance > 0 else np.nan


def _rank_ic(signal: pd.Series, outcome: pd.Series) -> float:
    usable = signal.notna() & outcome.notna() & np.isfinite(signal) & np.isfinite(outcome)
    if usable.sum() < 5 or signal[usable].nunique() < 3 or outcome[usable].nunique() < 3:
        return np.nan
    return signal[usable].corr(outcome[usable], method="spearman")


def _attach_horizon_columns(panel: pd.DataFrame, horizon: int, config: AuditConfig) -> pd.DataFrame:
    output = panel.copy()
    dates = pd.Index(sorted(output["trade_date"].unique()))
    date_position = {date: position for position, date in enumerate(dates)}
    output["_date_position"] = output["trade_date"].map(date_position)
    output["_open_index"] = _open_index(output)
    indexed = output.set_index(["symbol", "trade_date"])

    def lookup(column: str, offset: int) -> pd.Series:
        target_dates = output["_date_position"].map(
            lambda position: dates[position + offset] if position + offset < len(dates) else pd.NaT
        )
        keys = pd.MultiIndex.from_arrays([output["symbol"], target_dates])
        return pd.Series(indexed[column].reindex(keys).to_numpy(), index=output.index)

    def target_date(offset: int) -> pd.Series:
        return output["_date_position"].map(
            lambda position: dates[position + offset] if position + offset < len(dates) else pd.NaT
        )

    entry_index = lookup("_open_index", 1)
    target_exit_index = lookup("_open_index", horizon + 1)
    output["paper_return"] = np.exp(target_exit_index - entry_index) - 1.0
    output["entry_open_index"] = np.exp(entry_index)
    entry_open = lookup("open", 1)
    entry_limit = lookup("up_limit", 1)
    entry_amount = lookup("amount", 1)
    entry_volume = lookup("volume", 1)
    entry_st = lookup("_is_st", 1).astype("boolean").fillna(True).astype(bool)
    output["entry_trade_date"] = target_date(1)
    output["scheduled_exit_date"] = target_date(horizon + 1)
    output["entry_suspended"] = (entry_amount <= 0) | (entry_volume <= 0) | entry_amount.isna() | entry_volume.isna()
    output["entry_at_upper_limit"] = (entry_open > 0) & (entry_limit > 0) & (
        entry_open >= entry_limit * (1 - config.limit_tolerance)
    )
    output["entry_st_blocked"] = entry_st if config.exclude_st else False
    output["entry_buyable"] = (
        (entry_open > 0) & (entry_limit > 0) & ~output["entry_at_upper_limit"]
        & ~output["entry_suspended"] & ~output["entry_st_blocked"]
    )
    possible_exits: list[pd.Series] = []
    possible_exit_dates: list[pd.Series] = []
    for delay in range(config.max_sell_delay + 1):
        exit_open = lookup("open", horizon + 1 + delay)
        exit_limit = lookup("down_limit", horizon + 1 + delay)
        exit_index = lookup("_open_index", horizon + 1 + delay)
        exit_amount = lookup("amount", horizon + 1 + delay)
        exit_volume = lookup("volume", horizon + 1 + delay)
        sellable = (
            (exit_open > 0) & (exit_limit > 0) & (exit_open > exit_limit * (1 + config.limit_tolerance))
            & (exit_amount > 0) & (exit_volume > 0)
        )
        possible_exits.append(exit_index.where(sellable))
        possible_exit_dates.append(target_date(horizon + 1 + delay).where(sellable))
    actual_exit_index = pd.concat(possible_exits, axis=1).bfill(axis=1).iloc[:, 0]
    output["actual_exit_date"] = pd.concat(possible_exit_dates, axis=1).bfill(axis=1).iloc[:, 0]
    output["exit_delay_days"] = (
        output["actual_exit_date"].map(date_position) - output["scheduled_exit_date"].map(date_position)
    )
    output["actual_exit_open_index"] = np.exp(actual_exit_index)
    output["constrained_return"] = np.exp(actual_exit_index - entry_index) - 1.0
    return output


def _daily_metrics(
    panel: pd.DataFrame, signal: str, config: AuditConfig, horizon: int
) -> tuple[pd.DataFrame, pd.DataFrame]:
    records: list[dict[str, object]] = []
    positions: list[pd.DataFrame] = []
    for date, day in panel.groupby("trade_date", sort=True):
        eligible = day.loc[
            day[signal].notna() & day["paper_return"].notna() & (day["amount"] > 0) & (day["volume"] > 0)
        ].copy()
        if config.exclude_st:
            eligible = eligible.loc[~eligible["_is_st"]]
        if len(eligible) < config.min_universe:
            continue
        top_count = max(1, int(np.ceil(len(eligible) * config.top_fraction)))
        top = eligible.nlargest(top_count, signal, keep="first")
        executable = top.loc[top["entry_buyable"] & top["constrained_return"].notna()]
        selected = top.loc[:, [
            "trade_date", "symbol", signal, "entry_trade_date", "scheduled_exit_date", "actual_exit_date",
            "exit_delay_days", "entry_buyable", "entry_at_upper_limit", "entry_suspended", "entry_st_blocked",
            "paper_return", "constrained_return", "entry_open_index", "actual_exit_open_index",
        ]].copy()
        selected = selected.rename(columns={"trade_date": "signal_date", signal: "signal_value"})
        selected["horizon_days"] = horizon
        selected["entry_block_reason"] = np.select(
            [
                selected["entry_at_upper_limit"],
                selected["entry_suspended"],
                selected["entry_st_blocked"],
                ~selected["entry_buyable"],
            ],
            ["upper_limit", "suspended_or_missing", "st", "other"],
            default="",
        )
        selected["executed"] = selected["entry_buyable"] & selected["constrained_return"].notna()
        positions.append(selected)
        records.append({
            "trade_date": date,
            "paper_rank_ic": _rank_ic(eligible[signal], eligible["paper_return"]),
            "executable_rank_ic": _rank_ic(
                eligible.loc[eligible["entry_buyable"], signal],
                eligible.loc[eligible["entry_buyable"], "paper_return"],
            ),
            "paper_top_return": top["paper_return"].mean(),
            "constrained_top_return": executable["constrained_return"].mean(),
            "universe_n": len(eligible),
            "top_n": len(top),
            "top_entry_blocked_rate": 1 - len(executable) / len(top),
            "universe_entry_blocked_rate": 1 - eligible["entry_buyable"].mean(),
            "top_exit_delayed_rate": executable["exit_delay_days"].gt(0).mean() if len(executable) else np.nan,
            "mean_exit_delay_days": executable["exit_delay_days"].mean() if len(executable) else np.nan,
            "st_filter_available": bool(day["_st_available"].iloc[0]),
        })
    return pd.DataFrame(records), pd.concat(positions, ignore_index=True) if positions else pd.DataFrame()


def _summary(metrics: pd.DataFrame, horizon: int) -> dict[str, float | int]:
    return_gap = metrics["paper_top_return"] - metrics["constrained_top_return"]
    ic_gap = metrics["paper_rank_ic"] - metrics["executable_rank_ic"]
    return {
        "horizon_days": horizon,
        "n_signal_dates": len(metrics),
        "paper_rank_ic": metrics["paper_rank_ic"].mean(),
        "executable_rank_ic": metrics["executable_rank_ic"].mean(),
        "ic_discount": ic_gap.mean(),
        "ic_discount_nw_tstat": _newey_west_tstat(ic_gap, horizon - 1),
        "paper_top_return": metrics["paper_top_return"].mean(),
        "constrained_top_return": metrics["constrained_top_return"].mean(),
        "return_discount": return_gap.mean(),
        "return_discount_nw_tstat": _newey_west_tstat(return_gap, horizon - 1),
        "top_entry_blocked_rate": metrics["top_entry_blocked_rate"].mean(),
        "universe_entry_blocked_rate": metrics["universe_entry_blocked_rate"].mean(),
        "top_exit_delayed_rate": metrics["top_exit_delayed_rate"].mean(),
        "mean_exit_delay_days": metrics["mean_exit_delay_days"].mean(),
        "st_filter_available": bool(metrics["st_filter_available"].all()),
    }


def run_audit_detail(
    frame: pd.DataFrame, signal: str, config: AuditConfig | None = None
) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    """Return summary, daily metrics, and selected security cohorts by horizon."""
    active_config = config or AuditConfig()
    panel = _validate(frame, signal, active_config)
    summaries: list[dict[str, float | int]] = []
    all_daily: list[pd.DataFrame] = []
    all_positions: list[pd.DataFrame] = []
    for horizon in active_config.horizons:
        metrics, positions = _daily_metrics(
            _attach_horizon_columns(panel, horizon, active_config), signal, active_config, horizon
        )
        if metrics.empty:
            continue
        metrics["horizon_days"] = horizon
        all_daily.append(metrics)
        all_positions.append(positions)
        summaries.append(_summary(metrics, horizon))
    if not summaries:
        raise ValueError("No valid signal dates. Check panel coverage and min_universe.")
    return (
        pd.DataFrame(summaries),
        pd.concat(all_daily, ignore_index=True),
        pd.concat(all_positions, ignore_index=True),
    )


def _simulate_calendar_portfolio(
    positions: pd.DataFrame, price_panel: pd.DataFrame, horizon: int
) -> pd.DataFrame:
    """Simulate a cash-constrained, equal-cohort calendar portfolio at open prices.

    Each signal cohort may request 1/horizon of initial NAV. Actual allocation
    is capped by available cash, so delayed exits cannot create leverage.
    Missing intermediate marks retain the prior marked value; they are counted
    explicitly instead of being interpreted as tradable zero-return days.
    """
    executed = positions.loc[positions["executed"]].copy()
    if executed.empty:
        return pd.DataFrame()
    executed["entry_trade_date"] = pd.to_datetime(executed["entry_trade_date"])
    executed["actual_exit_date"] = pd.to_datetime(executed["actual_exit_date"])
    # Portfolio units require a positive price-level index.
    price_map = np.exp(price_panel.set_index(["symbol", "trade_date"])["_open_index"])
    dates = sorted(price_panel["trade_date"].unique())
    start = executed["entry_trade_date"].min()
    end = executed["actual_exit_date"].max()
    dates = [date for date in dates if start <= date <= end]
    entries = {date: cohort for date, cohort in executed.groupby("entry_trade_date", sort=False)}
    exits = {date: cohort for date, cohort in executed.groupby("actual_exit_date", sort=False)}
    active: dict[int, dict[str, object]] = {}
    cash = 1.0
    previous_nav = 1.0
    records: list[dict[str, object]] = []

    for date in dates:
        exited_notional = 0.0
        for row_index in exits.get(date, pd.DataFrame()).index:
            position = active.pop(int(row_index), None)
            if position is None:
                continue
            exit_index = price_map.get((position["symbol"], date), position["last_open_index"])
            value = float(position["units"]) * float(exit_index)
            cash += value
            exited_notional += value

        new_positions = entries.get(date, pd.DataFrame())
        requested_capital = 1.0 / horizon if len(new_positions) else 0.0
        allocated_capital = min(requested_capital, cash)
        if len(new_positions) and allocated_capital > 0:
            allocation_per_security = allocated_capital / len(new_positions)
            for row_index, row in new_positions.iterrows():
                entry_index = float(row["entry_open_index"])
                active[int(row_index)] = {
                    "symbol": row["symbol"],
                    "units": allocation_per_security / entry_index,
                    "last_open_index": entry_index,
                }
            cash -= allocated_capital

        marked_value = 0.0
        missing_marks = 0
        for position in active.values():
            observed_index = price_map.get((position["symbol"], date))
            if pd.isna(observed_index):
                missing_marks += 1
                observed_index = position["last_open_index"]
            position["last_open_index"] = float(observed_index)
            marked_value += float(position["units"]) * float(observed_index)
        nav = cash + marked_value
        records.append({
            "trade_date": date,
            "horizon_days": horizon,
            "nav": nav,
            "daily_return": nav / previous_nav - 1.0,
            "cash_weight": cash / nav if nav else np.nan,
            "gross_exposure": marked_value / nav if nav else np.nan,
            "active_positions": len(active),
            "requested_new_cohort_capital": requested_capital,
            "allocated_new_cohort_capital": allocated_capital,
            "exited_notional": exited_notional,
            "missing_intermediate_marks": missing_marks,
        })
        previous_nav = nav
    return pd.DataFrame(records)


def portfolio_summary(portfolio: pd.DataFrame) -> pd.DataFrame:
    """Summarise calendar portfolios without annualising partial sample periods."""
    if portfolio.empty:
        return pd.DataFrame()
    records: list[dict[str, float | int]] = []
    for horizon, series in portfolio.groupby("horizon_days", sort=True):
        nav = series["nav"].to_numpy(dtype=float)
        drawdown = nav / np.maximum.accumulate(nav) - 1.0
        records.append({
            "horizon_days": horizon,
            "portfolio_days": len(series),
            "initial_nav": nav[0],
            "final_nav": nav[-1],
            "cumulative_return": nav[-1] / nav[0] - 1.0,
            "max_drawdown": drawdown.min(),
            "mean_cash_weight": series["cash_weight"].mean(),
            "max_gross_exposure": series["gross_exposure"].max(),
            "max_active_positions": series["active_positions"].max(),
            "total_missing_intermediate_marks": int(series["missing_intermediate_marks"].sum()),
        })
    return pd.DataFrame(records)


def run_audit_with_portfolios(
    frame: pd.DataFrame, signal: str, config: AuditConfig | None = None
) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    """Return audit results plus cash-constrained calendar portfolio records."""
    active_config = config or AuditConfig()
    panel = _validate(frame, signal, active_config)
    summaries: list[dict[str, float | int]] = []
    all_daily: list[pd.DataFrame] = []
    all_positions: list[pd.DataFrame] = []
    portfolios: list[pd.DataFrame] = []
    for horizon in active_config.horizons:
        horizon_panel = _attach_horizon_columns(panel, horizon, active_config)
        metrics, positions = _daily_metrics(horizon_panel, signal, active_config, horizon)
        if metrics.empty:
            continue
        metrics["horizon_days"] = horizon
        summaries.append(_summary(metrics, horizon))
        all_daily.append(metrics)
        all_positions.append(positions)
        portfolio = _simulate_calendar_portfolio(
            positions, horizon_panel.loc[:, ["symbol", "trade_date", "_open_index"]], horizon
        )
        if not portfolio.empty:
            portfolios.append(portfolio)
    if not summaries:
        raise ValueError("No valid signal dates. Check panel coverage and min_universe.")
    return (
        pd.DataFrame(summaries),
        pd.concat(all_daily, ignore_index=True),
        pd.concat(all_positions, ignore_index=True),
        pd.concat(portfolios, ignore_index=True) if portfolios else pd.DataFrame(),
    )


def run_audit(
    frame: pd.DataFrame, signal: str, config: AuditConfig | None = None
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Return one summary row and daily metrics for each requested horizon."""
    summary, daily, _ = run_audit_detail(frame, signal, config)
    return summary, daily
