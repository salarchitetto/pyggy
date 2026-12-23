# Reference data

Bundled JSON in `src/pyggy/reference_data/`. Each file records its `sources` (with URLs),
`version` and `retrieved` date, and the app shows these next to any figure that uses them.

| Dataset | File | Source | How it's built |
|---|---|---|---|
| IRS brackets, standard deduction, capital-gains breakpoints, 401(k)/IRA/HSA limits | `tax/irs_<year>.json` | IRS Rev. Procs. and Notices (linked in each file) | Transcribed by hand, then `verify-irs` checks every figure appears in the official PDFs |
| NJ town effective tax rates | `property_tax/nj_<year>.json` | NJ Division of Taxation, General Tax Rates by County and Municipality | `nj --year` parses the PDF (all 564 towns) |
| County effective tax rates | `property_tax/counties_acs_<year>.json` | Census ACS 5-year B25103 / B25077 | `census --year --key` (needs a free Census API key) |
| States with no tax on wages (RSU rate) | `tax/state_wage_tax.json` | Each state's own revenue site (linked per state) | Checked by hand; `until` ends a row when a new tax starts (Washington, 2028) |
| State 529 tax breaks | `education/state_529.json` | Each state's own revenue site (linked per row) | Checked by hand; a row says "no break" only when `verified` |
| Net worth by age (peers) | `peers/scf_<year>_networth_by_age.json` | Fed SCF bulletin Table 2 + public extract | `scf --year`: published medians/means, plus percentiles computed from the extract (fails if they differ from published medians by >3%) |

## Yearly checklist

1. **November:** the IRS publishes next year's figures (inflation Rev. Proc. in Oct/Nov, retirement-limit Notice in Nov,
   HSA Rev. Proc. around May). Copy last year's `irs_<year>.json`, update the numbers and source URLs, then run
   `uv run python scripts/update_reference_data.py verify-irs`. Every figure must be found.
2. **Spring:** NJ publishes the new year's tax-rate PDF. Run `nj --year <year>`.
3. **December:** the Census releases new ACS 5-year estimates. Run `census --year <year> --key $CENSUS_API_KEY`.
4. **Every three years** (2028 survey, published 2029): run `scf --year <year>`.
5. Run `uv run pytest`. `tests/test_reference_data.py` checks structure and sanity.

Not included yet: Vanguard *How America Saves* balances by age. Vanguard's site blocks automated access,
so a maintainer must transcribe it from the PDF report; peer comparisons are a post-MVP feature (decision 30).
