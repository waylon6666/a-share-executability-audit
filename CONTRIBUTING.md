# Contributing

## Contribution standards

- Do not submit market data, vendor exports, credentials, local paths, account identifiers, or investment recommendations.
- Keep the project vendor-neutral and do not add automatic data downloads.
- Preserve the distinction between a conservative feasibility audit and realised execution PnL.
- Add or update a unit test for every change in trading eligibility, timing, or portfolio accounting.

## Verification

```powershell
python -m pip install -e .
python -m unittest discover -s tests -v
a-share-executability-audit --demo --output .\demo_output
```

## Pull requests

Describe the input-contract change, trading-timing impact, tests run, and compatibility implications. Do not represent a feasibility result as an investable strategy without separately documented execution evidence.
