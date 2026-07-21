# Input Schema v1

## Required columns

| Column | Type | Meaning |
| --- | --- | --- |
| `trade_date` | ISO date | Market trading date. |
| `symbol` | string | Stable security identifier. One row per symbol-date. |
| `open`, `close`, `pre_close` | number | Prices in one internally consistent adjustment convention. |
| `amount`, `volume` | number | Daily turnover. Zero or missing values make entry/exit non-tradable. |
| `up_limit`, `down_limit` | number | Daily price limits in the same convention as prices. |
| signal column | number | A value known after close(t); larger values form the long cohort. |

## Optional columns

| Column | Type | Meaning |
| --- | --- | --- |
| `is_st` | boolean or Y/N-style text | Historical special-treatment status. `Y`, `YES`, `TRUE`, `1`, `ST`, and `*ST` are interpreted as true. Default configuration excludes true rows. |

## Invariants

- `trade_date` and `symbol` must be unique together.
- The panel must include the market dates needed for entry and each requested exit horizon.
- Missing prices, limits or turnover never create a tradable order.
- The signal must not use data observed after close(t).
- A row is not evidence of an actual trade; the package has no order-book or fill information.

## Output files

- `summary.csv`: horizon-level factor audit metrics.
- `daily_metrics.csv`: cross-sectional metrics by signal date.
- `positions.csv`: selected security cohorts and their execution state.
- `calendar_portfolio.csv`: cash-constrained open-to-open calendar portfolio marks.
- `portfolio_summary.csv`: unannualised calendar portfolio summary.
