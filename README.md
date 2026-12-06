# cot-legacy-check

Offline checker for CFTC Legacy Futures Only Commitments of Traders (COT) row identities, weekly changes, and release dates.

[![Checks](https://github.com/bde-labs/cot-legacy-check/actions/workflows/checks.yml/badge.svg)](https://github.com/bde-labs/cot-legacy-check/actions/workflows/checks.yml) ![Python 3.10+](https://img.shields.io/badge/python-3.10%2B-blue) ![Zero Dependencies](https://img.shields.io/badge/dependencies-none-brightgreen) ![MIT License](https://img.shields.io/badge/license-MIT-green)

## Quickstart

Run directly with `uvx` or install with `pipx` (Python 3.10+, zero dependencies):

```sh
# Run without installing on a JSON rows file
uvx --from git+https://github.com/bde-labs/cot-legacy-check cot-legacy-check rows.json

# Or install as a CLI command
pipx install git+https://github.com/bde-labs/cot-legacy-check
cot-legacy-check --as-of 2026-11-30T15:30 rows.json

# Or clone the repository and run on the bundled synthetic samples
git clone https://github.com/bde-labs/cot-legacy-check.git && cd cot-legacy-check
python3 -B -m cot_legacy_check samples/clean.json
```

Example output from `samples/clean.json` (exits 0):

```text
summary: rows=6 errors=0 warnings=0 info=0
counts: none
```

Example output from `samples/failing.json` (exits 1):

```text
column-name error 000001 2026-11-24: uses corrected spelling 'noncomm_positions_spread_all'; use CFTC API spelling 'noncomm_postions_spread_all'
summary: rows=1 errors=1 warnings=0 info=0
counts: column-name=1
```

## Overview

Check synthetic CFTC Legacy Futures Only rows offline. The CFTC publishes Commitments of Traders data as a public report. This tool does not redistribute that data or fetch the API. Samples contain invented rows only.

Run `python3 -B -m cot_legacy_check [--as-of YYYY-MM-DDTHH:MM] <file>` (or `cot-legacy-check` when installed). Use `-` for standard input. Input is a JSON array of row objects or an object with only a `rows` array. Values for the checked fields are strings. An absent field is not zero. The optional timestamp is a US/Eastern wall clock time. Exit 0 means no errors, 1 means findings include errors, and 2 means invalid input or usage.

## Checks

The check IDs are `column-name`, `bad-value`, `report-date`, `week-label`, `identity-mismatch`, `old-plus-other`, `crop-year-gap`, `percent-mismatch`, `duplicate-row`, `change-missing`, `change-mismatch`, `change-after-gap`, `holiday-table`, `derived-release`, and `look-ahead`.

The identities check reportable long and short positions against their components, and open interest against reportable plus nonreportable positions. Old plus other is checked against all. Consolidated codes ending in `+` allow a one-contract difference for the four all-group identities and weekly changes. The week label uses calendar year and `(day of year + 6) // 7`. Percent checks allow a 0.0501 percentage point difference. These identities, tolerance, week formula, and release rule come from a 10-week one-dataset test plus the CFTC's own pages and can change. The Consolidated tolerance and week-label formula are observed, not documented by the CFTC.

The built-in 2026–2027 federal holiday table comes from OPM. The release rule reproduces the CFTC's 2026 list of 52 dates but is an inference. The 2027 release dates are derived, not published by CFTC. One-off special delays are not modelled. Outside the table range the tool uses a plain Friday rule and warns.

A clean result does not mean data are right or useful. This tool is not a trading signal or investment advice.

Run `bash check` to run the tests and smoke checks.

## Contributing

Bug reports and feature requests are welcome in [Issues](https://github.com/bde-labs/cot-legacy-check/issues). Questions and general discussion belong in [Discussions](https://github.com/bde-labs/cot-legacy-check/discussions).
