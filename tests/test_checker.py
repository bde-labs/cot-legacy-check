import json
import random
import subprocess
import sys
import unittest
from datetime import date
from pathlib import Path

from cot_legacy_check.__main__ import CHANGES, PERCENTS, POSITIONS, TRAPS, check


def row(day='2026-11-24', code='000001', **fields):
    d = date.fromisoformat(day)
    return {'cftc_contract_market_code': code, 'report_date_as_yyyy_mm_dd': day + 'T00:00:00.000', 'yyyy_report_week_ww': f'{d.year} Report Week {(d.timetuple().tm_yday + 6) // 7}', **fields}


def run_cli(*args, data=None):
    return subprocess.run([sys.executable, '-B', '-m', 'cot_legacy_check', *args], input=data, stdout=subprocess.PIPE, stderr=subprocess.PIPE)


def check_cli(rows, expected_exit, as_of=None):
    findings = check(rows, as_of)
    args = ('--as-of', as_of.isoformat(timespec='minutes'), '-') if as_of else ('-',)
    result = run_cli(*args, data=json.dumps(rows).encode())
    if result.returncode != expected_exit:
        raise AssertionError((result.returncode, expected_exit, result.stderr, result.stdout))
    return [(f[0], f[1]) for f in findings]


def ids(rows, expected_exit, as_of=None):
    return [check_id for check_id, _ in check_cli(rows, expected_exit, as_of)]


class CheckerTests(unittest.TestCase):
    def test_cli_missing_file_arg_exits_2(self):
        result = run_cli()
        self.assertEqual(result.returncode, 2)
        self.assertTrue(result.stderr)

    def test_cli_unknown_option_and_extra_arg_exit_2(self):
        for args in (('--bogus',), ('--as', '2026-11-24T15:30', '-'), ('-', 'extra')):
            self.assertEqual(run_cli(*args).returncode, 2)

    def test_cli_missing_as_of_value_and_bad_as_of_exit_2(self):
        self.assertEqual(run_cli('--as-of').returncode, 2)
        for value in ('2026-11-24', '2026-11-24T15:30:00', '2026-11-24T15:30Z', '2026-02-29T15:30'):
            self.assertEqual(run_cli('--as-of', value, '-', data=b'[]').returncode, 2)

    def test_cli_nonexistent_file_and_invalid_json_exit_2(self):
        self.assertEqual(run_cli('missing-file.json').returncode, 2)
        for data in (b'{', b'\xff', b'[NaN]', b'[Infinity]', b'[-Infinity]', b'{"rows":[],"rows":[]}', b'1', b'{"rows":[],"extra":1}', b'[1]'):
            self.assertEqual(run_cli('-', data=data).returncode, 2, data)

    def test_clean_three_week_two_market_file_exits_0(self):
        expected = b'summary: rows=6 errors=0 warnings=0 info=0\ncounts: none\n'
        data = Path('samples/clean.json').read_bytes()
        for result in (run_cli('samples/clean.json'), run_cli('-', data=data)):
            self.assertEqual(result.returncode, 0)
            self.assertEqual(result.stdout, expected)

    def test_wrapped_rows_and_empty_inputs_exit_0(self):
        for data in ([], {'rows': []}, {'rows': [row(unrecognized='anything')]}):
            self.assertEqual(run_cli('-', data=json.dumps(data).encode()).returncode, 0)
        base = json.dumps(row())[:-1]
        for number in ('1e999999999999999999999999', '1e-999999999999999999999999', '9' * 5000):
            result = run_cli('-', data=('[%s, "unknown": {"value": %s}}]' % (base, number)).encode())
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(result.stdout, b'summary: rows=1 errors=0 warnings=0 info=0\ncounts: none\n')
            result = run_cli('-', data=('[%s, "open_interest_all": %s}]' % (base, number)).encode())
            self.assertEqual(result.returncode, 1, result.stderr)
            self.assertIn(b'bad-value error', result.stdout)

    def test_column_name_traps_error_without_false_identity_errors(self):
        for wrong, api in TRAPS:
            r = row(**{wrong: '1'})
            findings = check([r])
            self.assertEqual(check_cli([r], 1), [('column-name', 'error')])
            self.assertEqual([f[0] for f in findings], ['column-name'])
            self.assertIn(api, findings[0][-1])
            r[api] = '1'
            self.assertEqual(check_cli([r], 0), [])

    def test_bad_value_fail_closed_allowlists(self):
        for code in ('', '+', 'bad code', '000001\n', None):
            self.assertIn(('bad-value', 'error'), check_cli([row(code=code)], 1))
        r = row(); del r['cftc_contract_market_code']
        self.assertIn(('bad-value', 'error'), check_cli([r], 1))
        for name in (' ', 'a\n', None):
            self.assertIn(('bad-value', 'error'), check_cli([row(contract_market_name=name)], 1))
        for field in (POSITIONS[0], CHANGES[0], PERCENTS[0]):
            for value in (None, 1, True, '-0', '01', ' 1', '١', '9' * 65):
                self.assertIn(('bad-value', 'error'), check_cli([row(**{field: value})], 1), (field, value))
        for field in (POSITIONS[0], PERCENTS[0]):
            self.assertIn(('bad-value', 'error'), check_cli([row(**{field: '-1'})], 1))

    def test_report_date_and_week_label_checks(self):
        for value in (None, '2026-11-24', '2026-02-29T00:00:00.000', '2026-11-25T00:00:00.000'):
            r = row(); r['report_date_as_yyyy_mm_dd'] = value
            self.assertIn(('report-date', 'error'), check_cli([r], 1))
        r = row(); del r['report_date_as_yyyy_mm_dd']
        self.assertIn(('report-date', 'error'), check_cli([r], 1))
        for label in (None, 'wrong'):
            self.assertEqual(check_cli([row(yyyy_report_week_ww=label)], 0), [('week-label', 'warning')])
        missing_label = row(); del missing_label['yyyy_report_week_ww']
        self.assertEqual(check_cli([missing_label], 0), [('week-label', 'warning')])

    def test_identities_ordinary_vs_consolidated_tolerance(self):
        base = dict(noncomm_positions_long_all='10', noncomm_positions_short_all='10', noncomm_postions_spread_all='0', comm_positions_long_all='0', comm_positions_short_all='0', tot_rept_positions_long_all='11', tot_rept_positions_short='11', nonrept_positions_long_all='0', nonrept_positions_short_all='0', open_interest_all='12')
        self.assertEqual(check_cli([row(**base)], 1).count(('identity-mismatch', 'error')), 4)
        self.assertEqual(check_cli([row(code='99999+', **base)], 0), [])
        base['open_interest_all'] = '13'
        self.assertIn(('identity-mismatch', 'error'), check_cli([row(code='99999+', **base)], 1))

    def test_old_plus_other_and_crop_year_gap(self):
        for code in ('000001', '99999+'):
            for stem in ('open_interest', 'comm_positions_long', 'comm_positions_short'):
                self.assertIn(('old-plus-other', 'error'), check_cli([row(code=code, **{stem+'_all':'2', stem+'_old':'0', stem+'_other':'1'})], 1))
            for stem in ('noncomm_positions_long', 'noncomm_positions_short'):
                self.assertEqual(check_cli([row(code=code, **{stem+'_all':'2', stem+'_old':'0', stem+'_other':'1'})], 0), [('crop-year-gap', 'info')])

    def test_percent_tolerance_boundaries_and_zero_oi(self):
        for oi, pos, pct, fails in [('2000','41','2.0',False), ('2000','41','2.1',False), ('2000','41','2.2',True), ('2000','41','1.9',True), ('7268','149','2.0',False), ('1000000','20501','2.0',False), ('1000000','20502','2.0',True), ('2000','41','2.'+'0'*50,False), ('0','41','99',False)]:
            found = check_cli([row(open_interest_all=oi, noncomm_positions_long_all=pos, pct_of_oi_noncomm_long_all=pct)], 1 if fails else 0)
            self.assertEqual(('percent-mismatch', 'error') in found, fails, (oi, pos, pct))

    def test_weekly_changes_exact_plus_gap_missing_and_order(self):
        def pair(code='000001', change='1', day='2026-11-24'):
            prev = row('2026-11-17', code, open_interest_all='10')
            curr = row(day, code, open_interest_all='10', **{k: '0' for k in CHANGES})
            if change is None: del curr[CHANGES[0]]
            else: curr[CHANGES[0]] = change
            return prev, curr
        prev, curr = pair(); self.assertIn(('change-mismatch', 'error'), check_cli([curr, prev], 1))
        prev, curr = pair('99999+'); self.assertEqual(check_cli([curr, prev], 0), [])
        prev, curr = pair('99999+', '2'); self.assertIn(('change-mismatch', 'error'), check_cli([curr, prev], 1))
        prev, curr = pair(change=None); self.assertEqual(check_cli([curr, prev], 0), [('change-missing', 'warning')])
        prev, curr = pair(day='2026-12-01'); self.assertEqual(check_cli([curr, prev], 0).count(('change-after-gap', 'warning')), 8)
        for k in CHANGES: del curr[k]
        self.assertEqual(check_cli([curr, prev], 0), [])
        prev, curr = pair(change='0')
        duplicate = row('2026-11-17', open_interest_all='99')
        self.assertEqual(check_cli([curr, prev, duplicate], 1), [('duplicate-row', 'error')])
        prev, curr = pair(change='1')
        self.assertEqual(check_cli([curr, prev, duplicate], 1), [('duplicate-row', 'error'), ('change-mismatch', 'error')])

    def test_release_time_look_ahead_derived_and_holiday_table(self):
        from cot_legacy_check.__main__ import parse_as_of
        cases = [('2025-12-30','2026-01-02T15:30','2026-01-05T15:30',True,False), ('2025-12-30','2026-01-05T15:30','2026-01-05T15:30',False,False), ('2026-11-24','2026-11-27T15:00','2026-11-30T15:30',True,False), ('2026-11-24','2026-11-30T15:30','2026-11-30T15:30',False,False), ('2026-12-01','2026-12-04T15:30','2026-12-04T15:30',False,False), ('2026-12-29','2027-01-04T15:30','2027-01-04T15:30',False,False), ('2027-12-21','2027-12-27T15:30','2027-12-27T15:30',False,False), ('2027-12-28','2027-12-31T15:30','2027-12-31T15:30',False,True), ('2028-01-04','2028-01-07T15:30','2028-01-07T15:30',False,True), ('2025-12-23','2025-12-26T15:30','2025-12-26T15:30',False,True)]
        for day, asof, release, look, holiday in cases:
            findings = check([row(day)], parse_as_of(asof))
            result = run_cli('--as-of', asof, '-', data=json.dumps([row(day)]).encode())
            self.assertEqual(result.returncode, 1 if look else 0, result.stderr)
            self.assertEqual(any(f[0] == 'look-ahead' for f in findings), look)
            self.assertEqual(any(f[0] == 'holiday-table' for f in findings), holiday)
            self.assertIn('derived release ' + release, ' '.join(f[-1] for f in findings))

    def test_fuzz_fail_closed_parser_no_crash_and_single_line_output(self):
        rng = random.Random(42)
        alphabet = 'abc09+_- \n\r\x00١%'
        fields = POSITIONS + CHANGES + PERCENTS + ['cftc_contract_market_code', 'contract_market_name', 'report_date_as_yyyy_mm_dd', 'yyyy_report_week_ww']
        for i in range(250):
            value = ''.join(rng.choice(alphabet) for _ in range(rng.randrange(30))) if i < 249 else '9' * 5000
            for field in fields:
                for finding in check([row(**{field: value})]):
                    self.assertNotIn('\n', ' '.join(finding))
                    self.assertNotIn('\r', ' '.join(finding))


if __name__ == '__main__':
    unittest.main()
