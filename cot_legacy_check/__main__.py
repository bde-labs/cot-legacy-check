import argparse
from collections import Counter
from datetime import date, datetime, time, timedelta
from decimal import Decimal, Inexact, InvalidOperation, localcontext
import json
import re
import sys
from typing import Any, NoReturn

POSITIONS = '''open_interest_all noncomm_positions_long_all noncomm_positions_short_all noncomm_postions_spread_all comm_positions_long_all comm_positions_short_all tot_rept_positions_long_all tot_rept_positions_short nonrept_positions_long_all nonrept_positions_short_all open_interest_old open_interest_other comm_positions_long_old comm_positions_long_other comm_positions_short_old comm_positions_short_other noncomm_positions_long_old noncomm_positions_long_other noncomm_positions_short_old noncomm_positions_short_other'''.split()
CHANGES = '''change_in_open_interest_all change_in_noncomm_long_all change_in_noncomm_short_all change_in_noncomm_spead_all change_in_comm_long_all change_in_comm_short_all change_in_nonrept_long_all change_in_nonrept_short_all'''.split()
PERCENTS = '''pct_of_oi_noncomm_long_all pct_of_oi_noncomm_short_all pct_of_oi_noncomm_spread pct_of_oi_comm_long_all pct_of_oi_comm_short_all pct_of_oi_tot_rept_long_all pct_of_oi_tot_rept_short pct_of_oi_nonrept_long_all pct_of_oi_nonrept_short_all'''.split()
PERCENT_POS = POSITIONS[1:]
CHANGE_POS = [POSITIONS[i] for i in (0, 1, 2, 3, 4, 5, 8, 9)]
TRAPS = list(zip('''noncomm_positions_spread_all change_in_noncomm_spread_all tot_rept_positions_short_all pct_of_oi_noncomm_spread_all pct_of_oi_tot_rept_short_all'''.split(), '''noncomm_postions_spread_all change_in_noncomm_spead_all tot_rept_positions_short pct_of_oi_noncomm_spread pct_of_oi_tot_rept_short'''.split()))
HOLIDAYS = {date.fromisoformat(s) for s in '''2026-01-01 2026-01-19 2026-02-16 2026-05-25 2026-06-19 2026-07-03 2026-09-07 2026-10-12 2026-11-11 2026-11-26 2026-12-25 2027-01-01 2027-01-18 2027-02-15 2027-05-31 2027-06-18 2027-07-05 2027-09-06 2027-10-11 2027-11-11 2027-11-25 2027-12-24'''.split()}


def matches(pattern: str, value: Any) -> bool:
    return isinstance(value, str) and re.fullmatch(pattern, value, re.ASCII) is not None


def parse_date(value: Any) -> date | None:
    if not matches(r'([0-9]{4})-([0-9]{2})-([0-9]{2})T00:00:00\.000', value):
        return None
    try:
        return date.fromisoformat(value[:10])
    except ValueError:
        return None


def parse_as_of(value: str) -> datetime:
    if not matches(r'[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}', value):
        raise ValueError('invalid as-of timestamp')
    try:
        return datetime.strptime(value, '%Y-%m-%dT%H:%M')
    except ValueError:
        raise ValueError('invalid as-of timestamp') from None


def reject_constant(value: str) -> NoReturn:
    raise ValueError('invalid JSON constant')


def parse_json_decimal(value: str) -> Decimal | None:
    try:
        return Decimal(value)
    except InvalidOperation:
        # JSON numbers are never valid string fields, even outside Decimal's range.
        return None


def reject_duplicates(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError('duplicate JSON object key')
        result[key] = value
    return result


def check(rows: list[dict[str, Any]], as_of: datetime | None = None) -> list[tuple[str, str, str, str, str]]:
    findings: list[tuple[str, str, str, str, str]] = []
    chain: list[tuple[str, date, int, dict[str, Any], dict[str, Any], int]] = []

    def emit(check_id: str, severity: str, code: str, day: str, message: str) -> None:
        findings.append((check_id, severity, code, day, message))

    for index, row in enumerate(rows):
        raw_code = row.get('cftc_contract_market_code')
        valid_code = isinstance(raw_code, str) and len(raw_code) <= 64 and matches(r'[A-Za-z0-9][A-Za-z0-9_-]*\+?', raw_code)
        code = raw_code if valid_code else ('missing-code' if 'cftc_contract_market_code' not in row else 'invalid-code')
        raw_date = row.get('report_date_as_yyyy_mm_dd')
        day = parse_date(raw_date)
        display = day.isoformat() if day else ('missing-date' if 'report_date_as_yyyy_mm_dd' not in row else 'invalid-date')
        def add(check_id: str, severity: str, message: str) -> None:
            emit(check_id, severity, code, display, message)
        for wrong, api in TRAPS:
            if wrong in row and api not in row:
                add('column-name', 'error', f"uses corrected spelling '{wrong}'; use CFTC API spelling '{api}'")
        if not valid_code:
            add('bad-value', 'error', 'invalid or missing cftc_contract_market_code')
        if 'contract_market_name' in row:
            name = row['contract_market_name']
            if not matches(r'[^\x00-\x1f\x7f]+', name) or not name.strip():
                add('bad-value', 'error', 'invalid contract_market_name')
        values: dict[str, Any] = {}
        for fields, pattern, convert in ((POSITIONS, r'(?:0|[1-9][0-9]*)', int), (CHANGES, r'(?:0|-?[1-9][0-9]*)', int), (PERCENTS, r'(?:0|[1-9][0-9]*)(?:\.[0-9]+)?', Decimal)):
            for field in fields:
                if field not in row:
                    continue
                val = row[field]
                if not isinstance(val, str) or len(val) > 64 or not matches(pattern, val):
                    add('bad-value', 'error', f'invalid {field}')
                else:
                    values[field] = convert(val)
        if day is None or day.weekday() != 1:
            add('report-date', 'error', 'invalid or missing Tuesday report_date_as_yyyy_mm_dd')
        if day is not None:
            expected = f'{day.year} Report Week {(day.timetuple().tm_yday + 6) // 7}'
            if row.get('yyyy_report_week_ww') != expected:
                add('week-label', 'warning', f'yyyy_report_week_ww should be {expected}')
        tol = 1 if valid_code and code.endswith('+') else 0
        identities = [(1, 3, 4, 6), (2, 3, 5, 7), (6, 8, 0), (7, 9, 0)]
        for ids in identities:
            fields = [POSITIONS[i] for i in ids]
            if all(f in values for f in fields):
                total = sum(values[f] for f in fields[:-1])
                if abs(total - values[fields[-1]]) > tol:
                    add('identity-mismatch', 'error', f"{' + '.join(fields[:-1])} = {total} differs from {fields[-1]} = {values[fields[-1]]}")
        groups = [('open_interest', 'open_interest'), ('comm_long', 'comm_positions_long'), ('comm_short', 'comm_positions_short'), ('noncomm_long', 'noncomm_positions_long'), ('noncomm_short', 'noncomm_positions_short')]
        for label, stem in groups:
            old, other, whole = stem + '_old', stem + '_other', stem + '_all'
            if all(f in values for f in (old, other, whole)):
                total = values[old] + values[other]
                if total != values[whole]:
                    kind, severity = ('crop-year-gap', 'info') if label.startswith('noncomm') else ('old-plus-other', 'error')
                    add(kind, severity, f'{label}: {old} + {other} = {total} differs from {whole} = {values[whole]}')
        oi = values.get('open_interest_all')
        if oi:
            for pct_field, pos_field in zip(PERCENTS, PERCENT_POS):
                if pct_field not in values or pos_field not in values:
                    continue
                pct, pos = values[pct_field], values[pos_field]
                with localcontext() as ctx:
                    ctx.prec = max(28, len(str(oi)) + len(str(pos)) + len(pct.as_tuple().digits) + abs(pct.as_tuple().exponent) + 16)
                    ctx.traps[Inexact] = True
                    mismatch = abs(pct * Decimal(oi) - Decimal(100 * pos)) > Decimal('0.0501') * Decimal(oi)
                if mismatch:
                    add('percent-mismatch', 'error', f'{pct_field} = {pct} differs from 100 * {pos_field} / open_interest_all ({pos} / {oi}) by more than 0.0501')
        if day is not None and day.weekday() == 1:
            if valid_code:
                chain.append((code, day, index, row, values, tol))
            if as_of is not None:
                rel = day + timedelta(days=3)
                if not date(2025, 12, 30) <= day <= date(2027, 12, 21):
                    add('holiday-table', 'warning', 'report date outside built-in 2026-2027 holiday table; using plain Friday rule')
                elif any(day + timedelta(days=i) in HOLIDAYS for i in range(4)):
                    rel += timedelta(days=1)
                    while rel.weekday() >= 5 or rel in HOLIDAYS:
                        rel += timedelta(days=1)
                release = datetime.combine(rel, time(15, 30))
                release_text = release.isoformat(timespec='minutes')
                add('derived-release', 'info', f'derived release {release_text} US/Eastern')
                if release > as_of:
                    add('look-ahead', 'error', f'derived release {release_text} US/Eastern is after as-of {as_of.isoformat(timespec="minutes")} US/Eastern')
    previous: dict[str, tuple[date, dict[str, Any]]] = {}
    for code, day, index, row, values, tol in sorted(chain, key=lambda item: item[:3]):
        prev = previous.get(code)
        if prev and day == prev[0]:
            emit('duplicate-row', 'error', code, day.isoformat(), 'duplicate report date')
            continue
        if prev:
            gap = (day - prev[0]).days
            for change, pos in zip(CHANGES, CHANGE_POS):
                if gap == 7:
                    if change not in row:
                        emit('change-missing', 'warning', code, day.isoformat(), f'missing {change}')
                    elif change in values and pos in values and pos in prev[1]:
                        expected = values[pos] - prev[1][pos]
                        if abs(values[change] - expected) > tol:
                            emit('change-mismatch', 'error', code, day.isoformat(), f'{change} = {values[change]} differs from {pos} change = {expected}')
                elif gap > 7 and change in row:
                    emit('change-after-gap', 'warning', code, day.isoformat(), f'{change} follows a gap of {gap} days')
        previous[code] = (day, values)
    return findings


def main() -> int:
    parser = argparse.ArgumentParser(description='Check synthetic COT Legacy rows offline.', allow_abbrev=False)
    parser.add_argument('--as-of')
    parser.add_argument('file')
    args = parser.parse_args()
    try:
        as_of = parse_as_of(args.as_of) if args.as_of is not None else None
        if args.file == '-':
            text = sys.stdin.buffer.read().decode('utf-8')
        else:
            with open(args.file, encoding='utf-8') as source:
                text = source.read()
        data = json.loads(text, parse_float=parse_json_decimal, parse_int=Decimal, parse_constant=reject_constant, object_pairs_hook=reject_duplicates)
        if isinstance(data, dict) and set(data) == {'rows'}:
            data = data['rows']
        if not isinstance(data, list) or any(not isinstance(row, dict) for row in data):
            raise ValueError('expected a list of row objects or a rows wrapper')
        findings = check(data, as_of)
    except (OSError, UnicodeError, ValueError, RecursionError, OverflowError) as exc:
        print(f'error: {exc}', file=sys.stderr)
        return 2
    for check_id, severity, code, day, message in findings:
        print(f'{check_id} {severity} {code} {day}: {message}')
    severities = Counter(item[1] for item in findings)
    counts = Counter(item[0] for item in findings)
    print(f"summary: rows={len(data)} errors={severities['error']} warnings={severities['warning']} info={severities['info']}")
    print('counts: ' + (' '.join(f'{key}={counts[key]}' for key in sorted(counts)) or 'none'))
    return 1 if severities['error'] else 0


if __name__ == '__main__':
    sys.exit(main())
