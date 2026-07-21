# A-share Executability Audit

A small, reproducible audit tool for the gap between paper factor performance and conservative A-share executability. It accepts a daily CSV panel and a user-supplied signal, then compares paper Rank IC/top-decile returns with a constrained version that blocks upper-limit entries and delays unsellable exits.

It contains no market data, vendor adapter, credential, trading signal, or investment recommendation. Without order-book data, its constrained results are conservative feasibility estimates, not realised execution PnL.

## Quick Start

```bash
python -m pip install -e .
a-share-executability-audit --demo --output ./demo_output
```

Required CSV columns are documented in [the v1 input schema](docs/input-schema-v1.md). The tool writes factor-level summaries, daily metrics, security-level cohort records, a cash-constrained calendar portfolio, and an unannualised portfolio summary.

## Scope and limitations

The package handles explicit upper/lower limits, suspensions inferred from missing or zero turnover, optional ST exclusion, delayed exits, cohort overlap, and cash constraints. It does not model transaction costs, market impact, borrow availability, intraday limit breaks, or real fill probability.

See the Chinese [README](README.md), [CONTRIBUTING.md](CONTRIBUTING.md), and [DISCLAIMER.md](DISCLAIMER.md) before opening an issue or pull request.
