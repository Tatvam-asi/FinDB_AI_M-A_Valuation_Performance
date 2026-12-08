# Recon report

Release: `../1-fairness-opinion-database/releases/v0.2.0` (schema 2.0.0, release 0.2.0)

Deals: 1303. By sector: {'Unknown': 412, 'Technology': 136, 'Trade & Services': 108, 'Life Sciences': 182, 'Manufacturing': 99, 'Industrial Applications & Services': 83, 'Energy & Transportation': 100, 'Banks & Thrifts': 70, 'Real Estate & Construction': 57, 'Finance': 39, 'Crypto Assets': 17}. By first filing year: {'2025': 341, '2023': 355, '2024': 308, '2026': 299}.

## Feasibility (upper bounds before the inclusion rule)

| Family | Candidate items |
| --- | --- |
| A | 2332 |
| B | 11399 |
| C | 183 |
| D | 494 |
| E | 394 |
| G | 818 |

## Family C: why DCF rows are not fully specified

| Missing input | DCF rows |
| --- | --- |
| implied_per_share_low | 42 |
| implied_per_share_high | 42 |
| projections | 159 |
| diluted_shares | 236 |
| net_debt_usd | 178 |
| terminal_method=not_stated | 27 |
| row_excluded_rule1 | 39 |
| discount_rate_low | 3 |
| discount_rate_high | 3 |
| terminal_method=other | 23 |
| analysis_type=nav | 4 |
| terminal_method=both | 1 |

## Rows excluded by hard rule 1

| Table | Excluded rows |
| --- | --- |
| advisors | 22 |
| dcf_assumptions | 39 |
| valuation_bridges | 21 |

Row-level list: `reports/private/recon.json` (gitignored).

## Field coverage (non-null vs evidence-verified)

| Table | Field | Rows | Non-null | Verified |
| --- | --- | --- | --- | --- |
| deals | price_per_share | 1303 | 47 | 47 |
| deals | cash_per_share | 1303 | 68 | 68 |
| deals | exchange_ratio | 1303 | 50 | 50 |
| deals | equity_value_usd | 1303 | 5 | 5 |
| deals | enterprise_value_usd | 1303 | 3 | 3 |
| deals | premium_pct | 1303 | 16 | 16 |
| advisors | total_fee_usd | 197 | 135 | 127 |
| advisors | opinion_fee_usd | 197 | 135 | 117 |
| advisors | contingent_fee_usd | 197 | 52 | 48 |
| analyses | low | 1268 | 801 | 801 |
| analyses | high | 1268 | 801 | 801 |
| analyses | implied_per_share_low | 1268 | 703 | 703 |
| analyses | implied_per_share_high | 1268 | 704 | 704 |
| dcf_assumptions | discount_rate_low | 281 | 278 | 239 |
| dcf_assumptions | discount_rate_high | 281 | 278 | 239 |
| dcf_assumptions | terminal_growth_low | 281 | 90 | 81 |
| dcf_assumptions | terminal_growth_high | 281 | 90 | 81 |
| dcf_assumptions | exit_multiple_low | 281 | 147 | 121 |
| dcf_assumptions | exit_multiple_high | 281 | 147 | 121 |
| dcf_assumptions | valuation_date | 281 | 168 | 139 |
| dcf_assumptions | mid_year_convention | 281 | 84 | 77 |
| dcf_assumptions | implied_per_share_low | 281 | 229 | 200 |
| dcf_assumptions | implied_per_share_high | 281 | 229 | 200 |
| projections | value | 13444 | 13444 | 13444 |
| valuation_bridges | net_debt_usd | 281 | 27 | 18 |
| valuation_bridges | diluted_shares | 281 | 4 | 3 |
