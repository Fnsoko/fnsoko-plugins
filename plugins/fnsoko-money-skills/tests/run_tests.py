#!/usr/bin/env python3
"""Checks for the Fnsoko Money Coach script. Needs openpyxl. Run: python3 tests/run_tests.py

Builds a v9 planner (as .xlsx and as Google Sheets reads) and a v7 planner from tests/fixtures, then runs
check, parse, sort, write, insights, dashboard and migrate, and checks what comes out. The fixtures use made-up data."""
import json, os, subprocess, sys, tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
TOOL = os.path.join(HERE, '..', 'skills', 'fnsoko-money-coach', 'scripts', 'fnsoko_tools.py')
FX = os.path.join(HERE, 'fixtures')
fails = []


def run(*args):
    p = subprocess.run([sys.executable, TOOL] + list(args), capture_output=True, text=True)
    if p.returncode:
        fails.append(f'{args[0]} failed: {p.stdout[-400:]} {p.stderr[-400:]}')
        return {}
    try:
        return json.loads(p.stdout)
    except ValueError:
        return p.stdout


def check(ok, what):
    print(('PASS ' if ok else 'FAIL ') + what)
    if not ok:
        fails.append(what)


with tempfile.TemporaryDirectory() as t:
    j = lambda n: os.path.join(t, n)
    subprocess.run([sys.executable, os.path.join(FX, 'build_v9.py'), t], check=True, capture_output=True)
    subprocess.run([sys.executable, os.path.join(FX, 'build_v7.py'), j('v7.xlsx')], check=True, capture_output=True)
    for planner in ('v9.xlsx', 'v9_reads.json'):
        c = run('check', j(planner))
        check(c.get('version') == 'FNSOKO-PLANNER-v9' and c.get('ok'), f'{planner}: check reads v9')
        check(c.get('transfer_category') == 'Move between my accounts' and c.get('fuliza_loan') == 'Fuliza', f'{planner}: Transfer category and Fuliza loan found')
        mc = c.get('month_end_counts') or {}
        check(len(mc.get('filled', [])) == 2 and mc.get('next_empty_row') == 108, f'{planner}: month-end counts read from My Plan')
    run('parse', os.path.join(FX, 'statements'), '--out', j('p.json'))
    s = run('sort', j('p.json'), '--planner', j('v9.xlsx'), '--out', j('s.json'))
    check(s.get('already_logged_by_sms') == 1, 'v9: a statement row already logged by SMS (same M-Pesa code) is skipped')
    srt = json.load(open(j('s.json')))
    rows = srt['ready']
    moves = [r for r in rows if r['category'] == 'Move between my accounts']
    check(len(moves) == 4 and {r['direction'] for r in moves} == {'in', 'out'}, 'v9: moves are written on both sides (bank to M-Pesa, M-Pesa to Cash)')
    check(any(r['category'] == 'Fuliza' and r['direction'] == 'in' for r in rows), 'v9: a Fuliza draw is Money In on the Fuliza loan')
    check(not any(r['category'] in ('Borrowed money', 'Cash withdrawal', 'Transfer between my accounts') for r in rows), 'v9: no v7 special categories')
    check(all(r.get('balance') is not None for r in rows if not r.get('to_account')), 'v9: statement balances kept on each row')
    json.dump({'answers': [{'id': q['id'], 'category': 'Family support' if 'PETER' in str(q['who']) else 'Rent', 'always': True}
                           for q in srt['questions']]}, open(j('a.json'), 'w'))
    w = run('write', j('s.json'), '--planner', j('v9.xlsx'), '--answers', j('a.json'), '--out', j('v9_out.xlsx'))
    check(w.get('rows_written') == 14 and w.get('rows_to_sort') == 0, 'v9: rows written to Money In & Out, all sorted')
    w2 = run('write', j('s.json'), '--planner', j('v9_reads.json'), '--answers', j('a.json'), '--out', j('w.json'))
    ranges = [x['range'] for x in json.load(open(j('w.json')))['writes']]
    check(not any("!G" in r or ':G' in r for r in ranges if 'Money In & Out' in r), 'v9 reads: Sheets writes never touch the Group column')
    check(any(r.startswith("'Money In & Out'!B") for r in ranges) and any(r.startswith("'Money In & Out'!H") for r in ranges), 'v9 reads: writes for B:F and H:L')
    i = run('insights', '--planner', j('v9_out.xlsx'), '--month', '2026-09', '--today', '2026-09-30')
    check(i.get('ok') and i['totals']['in'] == 85000, 'v9: insights read Money In & Out (Fuliza draw and moves are not income)')
    d = run('dashboard', '--planner', j('v9_out.xlsx'), '--month', '2026-09', '--today', '2026-09-30', '--out', j('d.html'))
    check(d.get('ok'), 'v9: dashboard builds')
    run('parse', os.path.join(FX, 'statements_no_balance'), '--out', j('pn.json'))
    run('sort', j('pn.json'), '--planner', j('v9_reads.json'), '--out', j('sn.json'))
    json.dump({}, open(j('an0.json'), 'w'))
    wn = run('write', j('sn.json'), '--planner', j('v9_reads.json'), '--answers', j('an0.json'), '--out', j('wn0.json'))
    check([x['account'] for x in wn.get('closing_balances_needed', [])] == ['Equity Bank'], 'v9: a statement with no balance column asks for the closing balance')
    json.dump({'closing_balances': [{'account': 'Equity Bank', 'date': '2026-10-12', 'balance': 90000}]}, open(j('an1.json'), 'w'))
    wn = run('write', j('sn.json'), '--planner', j('v9_reads.json'), '--answers', j('an1.json'), '--out', j('wn1.json'))
    counts = [x for x in json.load(open(j('wn1.json')))['writes'] if x['range'].startswith("'My Plan'!B108")]
    check(wn.get('month_end_counts_written') == 1 and counts and counts[0]['values'][0][1:] == ['Equity Bank', 90000.0],
          'v9: the closing balance goes into My month-end counts')
    m = run('migrate', j('v7.xlsx'), '--into', j('v9.xlsx'), '--out', j('moved.xlsx'))
    check(m.get('money_rows') == 11 and m.get('to_sort') == 3, 'migrate: v7 Money Log moved, unclear rows left To sort')
    c = run('check', j('moved.xlsx'))
    check(c.get('categories', {}).get('Savings') == ['Emergency fund', 'Laptop', 'Chama'], 'migrate: savings became pots')
    check('Balance check' not in sum(c.get('categories', {}).values(), []), 'migrate: no Balance check category (counts go on My Plan)')
    check(next((l['owed_start'] for l in c.get('loans', []) if l['name'] == 'Fuliza'), None) == 2000, 'migrate: Fuliza owed on start date nets borrowing and repayments')
    m2 = run('migrate', j('v7.xlsx'), '--into', j('v9_reads.json'), '--out', j('mw.json'))
    check(bool(json.load(open(j('mw.json')))['writes']), 'migrate: Google Sheets writes made from reads')
    c7 = run('check', j('v7.xlsx'))
    check(c7.get('version_status') == 'previous', 'v7: still supported as the previous version')
    s7 = run('sort', j('p.json'), '--planner', j('v7.xlsx'), '--out', j('s7.json'))
    w7 = run('write', j('s7.json'), '--planner', j('v7.xlsx'), '--out', j('v7_out.xlsx'))
    check(w7.get('rows_written', 0) > 0, 'v7: import still writes to the Money Log')

print(f"\n{'All checks passed' if not fails else str(len(fails)) + ' failed'}")
sys.exit(1 if fails else 0)
