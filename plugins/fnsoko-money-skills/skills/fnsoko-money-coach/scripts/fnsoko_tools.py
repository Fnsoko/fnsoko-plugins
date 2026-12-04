#!/usr/bin/env python3
"""Fnsoko Money Planner tools.

Subcommands
  check   planner.xlsx                      -> what the planner holds (version, categories, rules, accounts)
  parse   FILES... --out parsed.json        -> read statements (M-Pesa / bank, CSV / XLSX / PDF) into clean rows
  sort    parsed.json --planner P --out S   -> apply My Rules, find own-account transfers, fees, reversals, refunds
  write   sorted.json --planner P --answers A --out NEW.xlsx -> write rows, new rules and closing balances
  export  sorted.json [--answers A]         -> paste-ready text for Google Sheets
  migrate OLD --into NEW --out OUT          -> move a v7 (or v6) planner into a fresh v9 copy
  insights / dashboard                      -> what the numbers say (see references/insights.md)

A v9 planner can be given as an .xlsx file or as Google Sheets reads (a .json file of each tab from A1, see
references/tracker-map.md). With reads, `write` and `migrate` save Google Sheets writes (range + values) to send with
the connector instead of a new .xlsx.
  log     --folder F --mode M ...           -> opt-in, anonymous usage line (no names, no amounts)

Privacy: account numbers, phone numbers, receipt codes and full personal names never leave the parse step.
Receipt codes are kept only as a one-way hash to catch duplicate statements.
"""
import argparse, csv, datetime as dt, hashlib, io, json, os, re, sys
from collections import defaultdict, OrderedDict

# Planner versions this skill can read and write, newest first. Policy: the current version and the
# one before it. When a new planner version comes out, add it at the front, keep the previous one,
# and drop the one before that. v9 (Dec 2026) is a new layout with its own reader and writer (the "v9 planner"
# section below); v7 uses the layout table (layout(ver)). See references/maintenance.md.
SUPPORTED_VERSIONS = ('FNSOKO-PLANNER-v9', 'FNSOKO-PLANNER-v7')
CURRENT_VERSION = SUPPORTED_VERSIONS[0]
EXPECTED_VERSION = CURRENT_VERSION  # kept for older callers


def version_status(ver):
    """'current', 'previous' (both supported), 'older' (too old to write to) or 'unknown' (newer or not a planner)."""
    if ver == CURRENT_VERSION:
        return 'current'
    if ver in SUPPORTED_VERSIONS:
        return 'previous'
    m = re.fullmatch(r'FNSOKO-PLANNER-v(\d+)', str(ver or '').strip())
    cur = int(re.search(r'(\d+)$', CURRENT_VERSION).group(1))
    if m and int(m.group(1)) < cur:
        return 'older'
    return 'unknown'


def require_supported(ver, nothing_written=False):
    if ver not in SUPPORTED_VERSIONS:
        tail = ' Nothing was written.' if nothing_written else ''
        fail('VERSION', f"Planner version {ver} is not one this skill can write to ({', '.join(SUPPORTED_VERSIONS)}).{tail}")
SPECIALS = ['Transfer between my accounts', 'Cash withdrawal', 'From my emergency fund', 'From my savings', 'Borrowed money']
GROUP_COLS = OrderedDict([('Income', 'B'), ('Bills', 'C'), ('Everyday', 'D'), ('Savings', 'E'), ('Debt', 'F')])  # v5/v6

# Where things sit in each planner version. v7 (Dec 2026): up to 50 categories per group with Need/Want
# beside the Bills and Everyday names, 50-row Budget sections, longer Profile lists, Money Log to row 10009.
_V6 = {
    'setup_cols': GROUP_COLS, 'setup_rows': range(13, 28),
    'needwant': [(r, n, t) for r in range(36, 51) for n, t in (('B', 'C'), ('D', 'E'))],
    'log_last': 2009, 'budget_tops': (10, 29, 48, 67, 86), 'budget_size': 15,
    'profile_income': range(23, 38), 'profile_mustpay': range(43, 73),
}
_V7 = {
    'setup_cols': OrderedDict([('Income', 'B'), ('Bills', 'C'), ('Everyday', 'E'), ('Savings', 'G'), ('Debt', 'H')]),
    'setup_rows': range(13, 63),
    'needwant': [(r, n, t) for r in range(13, 63) for n, t in (('C', 'D'), ('E', 'F'))],
    'log_last': 10009, 'budget_tops': (10, 64, 118, 172, 226), 'budget_size': 50,
    'profile_income': range(23, 73), 'profile_mustpay': range(78, 138),
}
_V5 = dict(_V6, profile_income=range(23, 29), profile_mustpay=range(34, 44))


def layout(ver):
    """Cell layout for a planner version (unknown versions get the current layout, for reading only)."""
    return {'FNSOKO-PLANNER-v5': _V5, 'FNSOKO-PLANNER-v6': _V6}.get(str(ver or '').strip(), _V7)


# ----------------------------------------------------------------------------- helpers
def fail(code, msg):
    print(json.dumps({'ok': False, 'error': code, 'message': msg}, ensure_ascii=False))
    sys.exit(2)


def to_amount(v):
    if v is None:
        return None
    if isinstance(v, (int, float)):
        return float(v)
    s = str(v).strip()
    if not s or s in ('-', '--'):
        return None
    neg = s.startswith('(') and s.endswith(')') or s.startswith('-') or s.upper().endswith('DR')
    s = re.sub(r'[^0-9.]', '', s)
    if not s or s == '.':
        return None
    try:
        x = float(s)
    except ValueError:
        return None
    return -x if neg else x


DATE_FORMATS = ['%Y-%m-%d %H:%M:%S', '%Y-%m-%d %H:%M', '%Y-%m-%d', '%d/%m/%Y %H:%M:%S', '%d/%m/%Y %H:%M', '%d/%m/%Y',
                '%d-%m-%Y', '%d.%m.%Y', '%d/%m/%y', '%d-%b-%Y', '%d %b %Y', '%d-%b-%y', '%d %B %Y', '%b %d, %Y']


def to_date(v):
    if v is None:
        return None
    if isinstance(v, dt.datetime):
        return v
    if isinstance(v, dt.date):
        return dt.datetime(v.year, v.month, v.day)
    s = str(v).strip()
    for f in DATE_FORMATS:
        try:
            return dt.datetime.strptime(s, f)
        except ValueError:
            pass
    m = re.match(r'(\d{4}-\d{2}-\d{2})', s)
    if m:
        return dt.datetime.strptime(m.group(1), '%Y-%m-%d')
    return None


def norm(s):
    return re.sub(r'[^a-z0-9]', '', str(s or '').lower())


# ----------------------------------------------------------------------------- privacy cleaning
RE_RECEIPT = re.compile(r'\b(?=[A-Z0-9]{10}\b)(?=[A-Z0-9]*\d)(?=[A-Z0-9]*[A-Z])[A-Z0-9]{10}\b')
RE_PHONE = re.compile(r'(\+?254|\b0)\s?[17]\d{2}[\s*xX]*\d{0,3}[\s*xX]*\d{3}\b|\b254[17]\d{8}\b|\b0[17]\d{2}\*+\d{3}\b|\b\d{3,6}\*{2,}\d{2,4}\b')
RE_LONGNUM = re.compile(r'\b\d{8,}\b')
OWN_NAMES = []   # the account holder's own name words, removed everywhere
RE_ACC = re.compile(r'\b(acc(?:ount)?\.?\s*(?:no\.?)?\s*[:#]?\s*)[\w-]+', re.I)
PERSON_PATTERNS = [r'customer transfer(?! of funds charge)', r'funds received from', r'send money', r'received from', r'sent to',
                   r'transfer to', r'transfer from', r'p2p']
BUSINESS_PATTERNS = [r'merchant payment', r'pay ?bill', r'buy goods', r'till', r'business payment', r'salary payment',
                     r'pos ', r'online payment']


def normalise_raw(raw):
    s = ' '.join(str(raw or '').replace('|', ' ').split())
    s = re.sub(r'exchange rate\s+\S+', ' ', s, flags=re.I)                              # bank noise
    s = re.sub(r'\b\d{2}-\d{2}-\d{4}\s*/\s*\d{2}:\d{2}(:\d{2})?', ' ', s)                 # card date/time stamps
    s = re.sub(r'\b\d{2}-\d{2}-\d{4}\s+\d{6,8}\b', ' ', s)                               # masked card numbers
    s = re.sub(r'\+\d{8,}', ' ', s)                                                       # international phone numbers
    s = re.sub(r'\bKE-[A-Z0-9-]{6,}\b', ' ', s, flags=re.I)                               # bank transfer references
    s = re.sub(r'\b\w*\d{10,}\w*\b', ' ', s)                                             # long IDs with letters
    s = re.sub(r'\b[A-Z]{1,4}\d{5,}(?:-\d+)*\b', ' ', s)                                   # reference codes like RD2645609-106074
    s = re.sub(r'^(debit card txn at|card purchase at|pos purchase|pos)\s+', '', s, flags=re.I)
    s = re.sub(r'\bfuliza\s*m-?\s?pesa\b', ' ', s, flags=re.I)          # payments made with Fuliza: sort by who was paid
    s = re.sub(r'\b(salary|business) payment from\b', 'Payment from', s, flags=re.I)   # M-Pesa B2C label, not proof of salary
    s = re.sub(r'\s*via API\.?.*$', '', s, flags=re.I)
    s = re.sub(r'original conversation id( is)?\s*\S+', '', s, flags=re.I)
    for nm in OWN_NAMES:
        s = re.sub(r'\b' + re.escape(nm) + r'\b', '', s, flags=re.I)
    return ' '.join(s.split())


def short_person(name):
    words = [w for w in re.findall(r"[A-Za-z']+", name) if len(w) > 1]
    if not words:
        return ''
    if len(words) == 1:
        return words[0].upper()
    return f'{words[0].upper()} {words[1][0].upper()}'


def clean_details(raw):
    """Return (note, counterparty, kind, paybill). Removes codes, phones, account numbers; shortens personal names."""
    s = normalise_raw(raw)
    paybill = None
    m = re.search(r'(?:pay ?bill|merchant payment(?: online)?|buy goods|till)\s*(?:to|no\.?)?\s*(\d{5,7})', s, re.I)
    if m:
        paybill = m.group(1)
    s2 = RE_ACC.sub('', s)
    s2 = RE_RECEIPT.sub('', s2)
    s2 = RE_PHONE.sub('', s2)
    s2 = RE_LONGNUM.sub('', s2)
    low = s2.lower()
    kind = 'other'
    if any(re.search(p, low) for p in PERSON_PATTERNS):
        kind = 'person'
    elif any(re.search(p, low) for p in BUSINESS_PATTERNS):
        kind = 'business'
    if re.search(r'charge|transaction cost|excise|stamp duty|ledger fee|service fee|commission|maintenance fee', low):
        kind = 'fee'
    counterparty = ''
    if ' - ' in s2:
        counterparty = s2.split(' - ', 1)[1].strip()
    elif kind == 'person':
        counterparty = re.sub('|'.join(PERSON_PATTERNS), '', low, flags=re.I).strip().upper()
    counterparty = re.sub(r'\s+', ' ', re.sub(r'[^A-Za-z0-9&\'. -]', ' ', counterparty)).strip(' .-')
    counterparty = re.sub(r'\s+acc\.?$', '', counterparty, flags=re.I)              # account label left after its number was removed
    if kind == 'person':
        counterparty = short_person(counterparty)
    head = s2.split(' - ', 1)[0]
    outward = bool(re.search(r'\b(to|sent)\b', head.lower()))
    head = re.sub(r'\b(to|from)\s*$', '', re.sub(r'\s+', ' ', re.sub(r'[\d*]+', '', head))).strip(' .-')
    if kind == 'person':
        note = ('Sent to ' if outward else 'From ') + counterparty if counterparty else head
    else:
        note = counterparty if (counterparty and kind == 'business') else (head + (' ' + counterparty if counterparty else '')).strip()
    note = re.sub(r'\s+', ' ', note).strip()[:60]
    return note, counterparty.upper(), kind, paybill


def head_of(raw):
    h = normalise_raw(raw).split(' - ', 1)[0]
    h = re.sub(r'[\d*+]+', ' ', RE_PHONE.sub(' ', h))
    return re.sub(r'\s+', ' ', re.sub(r'\b(to|from)\s*$', '', h.strip(), flags=re.I)).strip().upper()[:40]


# ----------------------------------------------------------------------------- reading files
HEAD = {
    'receipt': ['receipt no', 'receipt', 'transaction id', 'trans id', 'reference', 'ref no', 'ref'],
    'date': ['completion time', 'transaction date', 'txn date', 'trans date', 'entry date', 'posting date', 'post date', 'book date',
             'date', 'initiation time', 'value date'],
    'details': ['details', 'narrative', 'description', 'particulars', 'transaction details', 'narration', 'remarks'],
    'status': ['transaction status', 'status'],
    'in': ['paid in', 'money in', 'credit', 'credits', 'deposits', 'deposit', 'cr', 'credit amount'],
    'out': ['withdrawn', 'money out', 'debit', 'debits', 'withdrawals', 'withdrawal', 'dr', 'paid out', 'debit amount'],
    'amount': ['amount', 'transaction amount'],
    'balance': ['balance', 'running balance', 'ledger balance', 'book balance', 'available balance', 'closing balance'],
    'currency': ['currency', 'ccy'],
}


def map_header(cells):
    cols = {}
    low = [str(c or '').strip().lower() for c in cells]
    clean = [re.sub(r'\s+', ' ', re.sub(r'\s*\(.*\)$', '', h)) for h in low]
    for exact in (True, False):            # exact names first, then names squashed into a neighbour (e.g. 'tuspaid in')
        for key, names in HEAD.items():
            for i, hh in enumerate(clean):
                if key in cols or i in cols.values():
                    continue
                if (hh in names) if exact else any(len(n) > 4 and n in hh for n in names):
                    cols[key] = i
    if 'date' in cols and 'details' in cols and ('in' in cols or 'out' in cols or 'amount' in cols):
        cur = None
        for h in low:
            m = re.search(r'\(([a-z]{3})\)', h)
            if m:
                cur = m.group(1).upper()
        return cols, cur
    return None, None


def rows_from_table(table, src, account, kind_hint, currency):
    out, cols, cur, fixed = [], None, None, False
    for row in table:
        if cols is None:
            cols, cur = map_header(row)
            if cols is not None:
                low = ' '.join(str(c or '').lower() for c in row)
                if 'receipt' in low and 'paid in' in low and 'withdrawn' in low:
                    kind_hint = 'M-Pesa'
            continue
        if not row or all(c in (None, '') for c in row):
            continue
        if not out and not fixed:
            fixed = True
            if to_date(row[0]) and cols.get('date') != 0 and 0 not in cols.values():
                cols['date'] = 0                      # an unnamed first column holding the entry date
            last = len(row) - 1
            if 'balance' not in cols and last not in cols.values() and to_amount(row[last]) is not None:
                cols['balance'] = last                # an unnamed last column holding the running balance
        joined = ' '.join(str(c or '') for c in row).lower()
        if re.search(r'closing balance|balance from previous|opening balance|balance b/?f|balance c/?f|brought forward|carried forward', joined):
            continue
        g = lambda k: row[cols[k]] if k in cols and cols[k] < len(row) else None
        d = to_date(g('date'))
        if d is None:
            if out and g('details'):          # wrapped description line
                out[-1]['raw'] += ' ' + str(g('details'))
            continue
        a_in, a_out = to_amount(g('in')), to_amount(g('out'))
        if 'amount' in cols and a_in is None and a_out is None:
            a = to_amount(g('amount'))
            if a is not None:
                a_in, a_out = (a, None) if a > 0 else (None, -a)
        if a_out is not None and a_out < 0:
            a_out = -a_out
        if a_in is not None and a_in < 0:
            a_out, a_in = -a_in, None
        if not a_in and not a_out:
            continue
        status = str(g('status') or 'Completed')
        out.append({'source': os.path.basename(src), 'account': account, 'account_type': kind_hint,
                    'currency': (str(g('currency')).upper() if g('currency') else None) or cur or currency,
                    'date': d, 'raw': str(g('details') or ''), 'status': status,
                    'in': round(a_in or 0, 2), 'out': round(a_out or 0, 2), 'balance': to_amount(g('balance')),
                    'receipt': str(g('receipt') or '')})
    for r in out:
        r['account_type'] = kind_hint
    return out, cols is not None


MPESA_LINE = re.compile(r'^([A-Z0-9]{10})\s+(\d{4}-\d{2}-\d{2}\s+\d{2}:\d{2}(?::\d{2})?)\s+(.*?)\s+(Completed|Failed|Reversed)\s+'
                        r'(-?[\d,]+\.\d{2})\s+(?:(-?[\d,]+\.\d{2})\s+)?(-?[\d,]+\.\d{2})?\s*$')


def rows_from_mpesa_text(text, src, account, currency):
    out = []
    for line in text.splitlines():
        line = line.strip()
        m = MPESA_LINE.match(line)
        if m:
            rec, when, det, status, a1, a2, bal = m.groups()
            nums = [to_amount(x) for x in (a1, a2) if x]
            a_in = a_out = 0.0
            if len(nums) == 2:
                a_in, a_out = abs(nums[0] or 0), abs(nums[1] or 0)
            elif nums:
                a_out = abs(nums[0]) if nums[0] < 0 else 0
                a_in = nums[0] if nums[0] > 0 else 0
            out.append({'source': os.path.basename(src), 'account': account, 'account_type': 'M-Pesa', 'currency': currency,
                        'date': to_date(when), 'raw': det, 'status': status, 'in': a_in, 'out': a_out,
                        'balance': to_amount(bal), 'receipt': rec})
        elif out and line and not re.match(r'^(page|receipt|m-pesa|statement|customer|mobile|email|date of|disclaimer)', line, re.I):
            if len(line) < 80 and not re.search(r'\d{1,3}(,\d{3})*\.\d{2}', line):
                out[-1]['raw'] += ' ' + line
    return out


def read_pdf(path):
    try:
        from pypdf import PdfReader
        r = PdfReader(path)
        if r.is_encrypted:
            return None, 'LOCKED'
    except Exception:
        pass
    tables, text = [], ''
    try:
        import pdfplumber
        with pdfplumber.open(path) as pdf:
            for p in pdf.pages:
                for t in p.extract_tables() or []:
                    tables.append(t)
                text += (p.extract_text() or '') + '\n'
    except Exception as e:
        if 'password' in str(e).lower() or 'encrypt' in str(e).lower():
            return None, 'LOCKED'
        try:
            import subprocess
            text = subprocess.run(['pdftotext', '-layout', path, '-'], capture_output=True, text=True).stdout
        except Exception:
            text = ''
    if not tables and not text.strip():
        return None, 'NO_TEXT'
    return (tables, text), None


def guess_account(path, header_text):
    name = os.path.basename(path).lower()
    blob = (name + ' ' + header_text[:300].lower())
    if 'mpesa' in name.replace('-', '') or 'safaricom' in name:
        return 'M-Pesa', 'M-Pesa'
    if re.search(r'receipt no.*paid in.*withdrawn', header_text.lower().replace('\n', ' ')) or 'm-pesa statement' in blob:
        return 'M-Pesa', 'M-Pesa'
    for short, full in (('scb', 'Standard Chartered'), ('stanchart', 'Standard Chartered'), ('ncba', 'NCBA'),
                        ('kcb', 'KCB'), ('coop', 'Co-op'), ('im_', 'I&M'), ('dtb', 'DTB')):
        if re.search(r'(^|[^a-z])' + re.escape(short), name):
            return full, 'Bank'
    for bank in ['equity', 'kcb', 'co-op', 'coop', 'cooperative', 'ncba', 'absa', 'stanbic', 'dtb', 'i&m', 'family', 'stanchart',
                 'standard chartered', 'barclays', 'monzo', 'revolut', 'wise', 'hsbc', 'lloyds', 'chase']:
        if bank in blob:
            return bank.replace('coop', 'Co-op').title() if bank != 'i&m' else 'I&M', 'Bank'
    m = re.search(r'\b([A-Z][A-Z&]{2,})\s+BANK\b', header_text[:600])
    if m and m.group(1) not in ('THE', 'YOUR', 'MOBILE', 'ONLINE', 'INTERNET', 'SAMPLE'):
        return m.group(1).title() + ' Bank', 'Bank'
    return os.path.splitext(os.path.basename(path))[0][:24], 'Bank'


def learn_own_name(text):
    """The account holder's name, from 'Customer Name:' or the address block at the top of a bank statement."""
    found = []
    m = re.search(r'(?:customer|account|client)\s*name\s*:?\s*([A-Za-z][A-Za-z \'.-]{2,60})', text[:3000], re.I)
    if m:
        found = re.findall(r"[A-Za-z']{3,}", m.group(1).split('\n')[0])
    else:
        for line in text[:1500].splitlines()[:12]:
            first = re.split(r'\s{3,}', line.strip())[0]
            words = re.findall(r"[A-Za-z']+", first)
            if 2 <= len(words) <= 4 and first.isupper() and not re.search(
                    r'STATEMENT|ACCOUNT|BANK|BOX|KENYA|NAIROBI|BRANCH|LIMITED|LTD|PERIOD|DATE|CURRENT|SAVINGS', first):
                found = words
                break
    for w in found:
        if len(w) >= 3 and w.lower() not in ('mobile', 'number', 'email', 'address', 'mrs', 'miss') \
                and w.upper() not in [x.upper() for x in OWN_NAMES]:
            OWN_NAMES.append(w)


def file_text(path):
    ext = os.path.splitext(path)[1].lower()
    try:
        if ext == '.pdf':
            import subprocess
            return subprocess.run(['pdftotext', '-l', '1', '-layout', path, '-'], capture_output=True, text=True).stdout
        if ext in ('.csv', '.txt'):
            return open(path, encoding='utf-8-sig', errors='replace').read(3000)
    except Exception:
        pass
    return ''


def parse_file(path, account=None, currency=None):
    ext = os.path.splitext(path)[1].lower()
    tables, text = [], ''
    if ext == '.pdf':
        res, err = read_pdf(path)
        if err:
            return [], err
        tables, text = res
    elif ext in ('.csv', '.txt'):
        with open(path, newline='', encoding='utf-8-sig', errors='replace') as f:
            raw = f.read()
        try:
            dialect = csv.Sniffer().sniff(raw[:2000], delimiters=',;\t')
        except csv.Error:
            dialect = csv.excel
        tables = [list(csv.reader(io.StringIO(raw), dialect))]
        text = raw[:3000]
    elif ext in ('.xlsx', '.xls'):
        import pandas as pd
        for _, df in pd.read_excel(path, header=None, sheet_name=None).items():
            tables.append(df.where(df.notna(), None).values.tolist())
    else:
        return [], 'UNKNOWN_TYPE'
    acc, acc_type = guess_account(path, text[:1500])
    learn_own_name(text)
    if account:
        acc = account
    rows, found = [], False
    for t in tables:
        r, ok = rows_from_table(t, path, acc, acc_type, currency)
        rows += r
        found = found or ok
    if not rows and text:
        rows = rows_from_mpesa_text(text, path, acc, currency)
        if rows:
            acc_type = 'M-Pesa'
    if not rows:
        return [], 'NO_ROWS'
    types = {r['account_type'] for r in rows}
    if 'M-Pesa' in types and acc_type != 'M-Pesa' and not account:
        acc = 'M-Pesa'
    for r in rows:
        r['account_type'] = 'M-Pesa' if 'M-Pesa' in types else acc_type
        r['account'] = acc
    return rows, None


def receipt_hash(code):
    """One-way hash of an M-Pesa receipt code, so a statement row can be matched to its SMS without keeping the code."""
    code = str(code or '').strip().upper()
    return hashlib.sha1(code.encode()).hexdigest()[:16] if RE_RECEIPT.fullmatch(code) else None


RE_SMS_AMOUNT = re.compile(r'K(?:sh|ES)\.?\s?([\d,]+(?:\.\d{1,2})?)', re.I)
RE_SMS_DATE = re.compile(r'(?:^|[^a-z])on\s*(\d{1,2})/(\d{1,2})/(\d{2,4})\s*at', re.I)


def sms_facts(messages):
    """From SMS Inbox texts that were logged: receipt hash, date and amount of each M-Pesa transaction.
    The codes themselves are not kept."""
    out = []
    for m in messages:
        t = re.sub(r'\s+', ' ', str(m or '')).strip().lstrip("'")
        code = t[:10].upper()
        if not RE_RECEIPT.fullmatch(code) or not re.search(r'confirmed', t, re.I):
            continue
        am, dm = RE_SMS_AMOUNT.search(t), RE_SMS_DATE.search(t)
        d = None
        if dm:
            y = int(dm.group(3)); y = y + 2000 if y < 100 else y
            try:
                d = dt.date(y, int(dm.group(2)), int(dm.group(1))).isoformat()
            except ValueError:
                d = None
        out.append({'receipt_h': receipt_hash(code), 'date': d, 'amount': to_amount(am.group(1)) if am else None})
    return out


def finish_rows(rows, fx):
    out = []
    for r in rows:
        note, cp, kind, paybill = clean_details(r['raw'])
        cur = (r.get('currency') or 'KES').upper()
        rate = 1.0
        if cur != 'KES':
            rate = fx.get(cur)
        h = hashlib.sha1(f"{r['receipt']}|{r['account']}|{r['date']}|{r['raw'][:25]}|{r['in']}|{r['out']}|{r['balance']}".encode()).hexdigest()[:16]
        out.append({'account': r['account'], 'account_type': r['account_type'], 'currency': cur, 'fx_rate': rate,
                    'date': r['date'].strftime('%Y-%m-%d %H:%M:%S'), 'status': r['status'],
                    'in': round(r['in'] * rate, 2) if rate else r['in'], 'out': round(r['out'] * rate, 2) if rate else r['out'],
                    'balance': round(r['balance'] * rate, 2) if (r['balance'] is not None and rate) else r['balance'],
                    'note': note, 'counterparty': cp, 'kind': kind, 'paybill': paybill,
                    'match_text': (r['raw_upper_clean']), 'dup_key': h, 'source': r['source'], 'head': head_of(r['raw']),
                    'receipt_h': receipt_hash(r['receipt'])})
    return out


def cmd_parse(a):
    fx = {}
    for item in a.fx or []:
        k, v = item.split('=')
        fx[k.upper()] = float(v)
    files = []
    for p in a.files:
        if os.path.isdir(p):
            files += [os.path.join(p, f) for f in sorted(os.listdir(p)) if not f.startswith('.')]
        else:
            files.append(p)
    all_rows, problems, statements = [], [], []
    for f in files:
        learn_own_name(file_text(f))
    if a.me:
        OWN_NAMES.extend(w for w in re.findall(r"[A-Za-z']{3,}", a.me) if w not in OWN_NAMES)
    for f in files:
        rows, err = parse_file(f, a.account, a.currency)
        if err:
            problems.append({'file': os.path.basename(f), 'problem': err, 'what_to_do': {
                'LOCKED': 'This statement is password-protected. Open it yourself and save an unlocked copy (Print > Save as PDF). Never share the password.',
                'NO_TEXT': 'This looks like a scan or photo. Download the digital statement (PDF or CSV) from your bank or M-Pesa app instead.',
                'NO_ROWS': 'I could not find a transactions table. Try the CSV or Excel download, or tell me the column names.',
                'UNKNOWN_TYPE': 'Use PDF, CSV or Excel statements.'}[err]})
            continue
        for r in rows:
            r['raw_upper_clean'] = ''
        for r in rows:
            note, cp, kind, pb = clean_details(r['raw'])
            r['raw_upper_clean'] = ' '.join(x for x in [head_of(r['raw']), note.upper(), cp, ('PAYBILL ' + pb) if pb else '', kind.upper()] if x)
        cur = {(r.get('currency') or 'KES').upper() for r in rows}
        missing_fx = [c for c in cur if c != 'KES' and c not in fx]
        if missing_fx:
            problems.append({'file': os.path.basename(f), 'problem': 'NEEDS_RATE', 'currency': missing_fx,
                             'what_to_do': f'Ask: what rate should I use to turn {", ".join(missing_fx)} into KES? (e.g. 1 GBP = 165 KES)'})
            continue
        clean = finish_rows(rows, fx)
        ds = sorted(r['date'] for r in clean)
        statements.append({'file': os.path.basename(f), 'account': clean[0]['account'], 'account_type': clean[0]['account_type'],
                           'currency': clean[0]['currency'], 'from': ds[0][:10], 'to': ds[-1][:10], 'rows': len(clean)})
        all_rows += clean
    res = {'ok': True, 'statements': statements, 'problems': problems, 'transactions': all_rows}
    with open(a.out, 'w') as fh:
        json.dump(res, fh, indent=1, ensure_ascii=False)
    print(json.dumps({'ok': True, 'statements': statements, 'problems': problems, 'transactions': len(all_rows)}, ensure_ascii=False))


# ----------------------------------------------------------------------------- reading the planner
def load_planner(path, data_only=False):
    from openpyxl import load_workbook
    return load_workbook(path, data_only=data_only)


def planner_info(path):
    book, wb = open_book(path)
    ver = planner_version(book)
    if is_v9(ver):
        return planner_info_v9(book, ver), wb
    if wb is None:
        fail('INPUT', f'Google Sheets reads work for v9 planners. This planner is {ver}: download it as .xlsx, or use the paste-ready export.')
    L = layout(ver)
    su = wb['Setup']
    cats = OrderedDict((g, [str(su[f'{c}{r}'].value).strip() for r in L['setup_rows'] if su[f'{c}{r}'].value
                            and str(su[f'{c}{r}'].value).strip()]) for g, c in L['setup_cols'].items())
    rules = []
    rl = wb['My Rules']
    r = 12
    for r in range(12, 312):
        k, c = rl[f'B{r}'].value, rl[f'C{r}'].value
        if k and c:
            rules.append({'row': r, 'keyword': str(k).strip().upper(), 'category': str(c).strip()})
    ef = wb['My Emergency Fund']['H11'].value
    goals = [wb['My Goals'][f'C{r}'].value for r in range(15, 27) if wb['My Goals'][f'C{r}'].value]
    ml = wb['Money Log']
    existing, last = [], 9
    for r in range(10, L['log_last'] + 1):
        b, c, d = ml[f'B{r}'].value, ml[f'C{r}'].value, ml[f'D{r}'].value
        if b or c or d:
            last = r
            dd = to_date(b)
            existing.append({'date': dd.strftime('%Y-%m-%d') if dd else None, 'category': c, 'amount': d,
                             'added_by': str(ml[f'F{r}'].value or '').strip()})
    sms = []
    if 'SMS Inbox' in wb.sheetnames:
        si = wb['SMS Inbox']
        for r in range(7, si.max_row + 1):
            msg, logged = si[f'C{r}'].value, si[f'D{r}'].value
            if msg and logged not in (None, '') and not str(logged).startswith('Skipped'):
                sms.append(str(msg))
    me = wb['Month-End Check']
    accounts = [{'row': r, 'name': me[f'B{r}'].value, 'type': me[f'C{r}'].value} for r in range(16, 24)]
    year = su['C6'].value
    return {'version': ver, 'year': year, 'currency': su['C7'].value, 'categories': cats, 'specials': SPECIALS,
            'rules': rules, 'ef_category': ef, 'goals': goals, 'existing': existing, 'last_row': last,
            'accounts': accounts, 'sms': sms, 'log_last': L['log_last']}, wb


def cmd_check(a):
    info, _ = planner_info(a.planner)
    status = version_status(info['version'])
    ok = status in ('current', 'previous')
    all_cats = set(sum(info['categories'].values(), [])) | set(SPECIALS)
    broken = [x for x in info['rules'] if x['category'] not in all_cats]
    out = {'ok': ok, 'version': info['version'], 'version_status': status, 'supported': list(SUPPORTED_VERSIONS),
           'current': CURRENT_VERSION, 'year': info['year'], 'currency': info['currency'],
           'categories': info['categories'], 'ef_category': info['ef_category'], 'goals': info['goals'],
           'rules': len(info['rules']), 'broken_rules': broken[:10], 'money_log_rows': len(info['existing']),
           'last_date_logged': max([e['date'] for e in info['existing'] if e['date']], default=None),
           'accounts': [x for x in info['accounts'] if x['name']]}
    if info.get('v9'):
        out.update({'pots': info['pots'], 'loans': info['loans'], 'transfer_category': info['transfer_cat'],
                    'fuliza_loan': info['fuliza_cat'],
                    'month_end_counts': {'where': f"{info['counts_sheet']} B:D (CountDate, CountAcct, CountBal)",
                                         'filled': info['counts'][-6:],
                                         'next_empty_row': info['counts_first_empty']},
                    'rows_to_sort': sum(1 for e in info['existing'] if e['status'] == 'To sort')})
        if not info['transfer_cat']:
            out['warning'] = 'Setup has no Transfer category (e.g. "Move between my accounts"). Ask them to add one before importing.'
    if status == 'previous':
        out['message'] = ('This planner is the previous version (v7). Work with it as normal. At the end, mention once that the '
                          'v9 planner is out, and that moving across is one step with you (references/move-to-v9.md). Never push it.')
    elif status == 'older':
        out['message'] = ('This planner is older than this skill can write to. Do not write to it. Keep coaching from what '
                          'it shows, and offer to walk them through copying their white boxes into the latest planner.')
    elif not ok:
        out['message'] = ('This planner is newer than this skill, or not a Fnsoko planner. Do not write to it. Ask them to '
                          'update the Fnsoko Money Skills plugin (Customize > Plugins > Check for updates), then try again.')
    print(json.dumps(out, indent=1, ensure_ascii=False, default=str))


# ----------------------------------------------------------------------------- sorting
def group_of(cat, cats):
    for g, lst in cats.items():
        if cat in lst:
            return g
    return 'Special' if cat in SPECIALS else None


def find_cat(cats, *words):
    for g in cats.values():
        for c in g:
            if any(w in c.lower() for w in words):
                return c
    return None


def cmd_sort(a):
    parsed = json.load(open(a.parsed))
    info, _ = planner_info(a.planner)
    require_supported(info['version'])
    cats = info['categories']
    v9 = bool(info.get('v9'))
    tcat = info.get('transfer_cat')
    fees_cat = next((c for c in cats.get('Bills', []) + cats.get('Everyday', []) if re.search(r'(bank|m-?pesa).*(fee|charge)|(fee|charge).*(bank|m-?pesa)', c.lower())), None)
    pool = [t for t in parsed['transactions'] if not a.month or t['date'][:7] in a.month]
    tx = [t for t in pool if t['status'].lower().startswith('complet')]
    failed = len(pool) - len(tx)
    for t in tx:
        t['dt'] = dt.datetime.strptime(t['date'], '%Y-%m-%d %H:%M:%S')
        t['amt'] = t['in'] or t['out']
        t['dir'] = 'in' if t['in'] else 'out'
        t['cat'] = None
        t['why'] = None
    # 1. duplicates across overlapping statements
    seen, uniq, dups = set(), [], 0
    for t in sorted(tx, key=lambda x: x['dt']):
        if t['dup_key'] in seen:
            dups += 1
            continue
        seen.add(t['dup_key'])
        uniq.append(t)
    tx = uniq
    # 1b. already logged from the SMS Inbox. Same M-Pesa receipt code = same transaction (exact).
    #     The fee that goes with it is skipped too: same code, or a charge row within 5 minutes after it.
    sms_msgs = list(info.get('sms') or [])
    if getattr(a, 'sms', None):
        raw = open(a.sms).read()
        try:
            extra = json.loads(raw)
            sms_msgs += [str(x) for x in (extra if isinstance(extra, list) else [])]
        except ValueError:
            sms_msgs += [l for l in raw.splitlines() if l.strip()]
    sms = sms_facts(sms_msgs)
    sms_h = {x['receipt_h'] for x in sms if x['receipt_h']} | set(info.get('ref_hashes') or ())
    by_sms, kept = [], []
    for t in tx:
        (by_sms if t.get('receipt_h') in sms_h else kept).append(t)
    for t in list(kept):
        if re.search(r'charge|transaction cost|fee', t['match_text'], re.I) and any(
                m['account'] == t['account'] and dt.timedelta(0) <= t['dt'] - m['dt'] <= dt.timedelta(minutes=5) for m in by_sms):
            kept.remove(t); by_sms.append(t)
    tx = kept
    # 1c. likely doubles that can't be matched by code (bank texts, statements without codes): same amount,
    #     within a day, as a Money Log row added by SMS. Not written; Claude asks the person.
    sms_rows = [e for e in info['existing'] if e.get('added_by') == 'SMS' and e['date'] and isinstance(e['amount'], (int, float))
                and (not v9 or e.get('category') != info.get('balance_cat'))]
    possible, kept, used = [], [], set()
    for t in tx:
        hit = next((i for i, e in enumerate(sms_rows) if i not in used and abs(float(e['amount']) - t['amt']) < 0.01
                    and abs((dt.date.fromisoformat(e['date']) - t['dt'].date()).days) <= 1), None)
        if hit is None:
            kept.append(t)
        else:
            used.add(hit)
            possible.append({'date': t['dt'].strftime('%Y-%m-%d'), 'amount': t['amt'], 'direction': t['dir'], 'note': t['note'],
                             'account': t['account'], 'matches_money_log': {k: sms_rows[hit][k] for k in ('date', 'category', 'amount')}})
    tx = kept
    # 1d. SMS rows the statement doesn't show (reversed, failed later, or another account): for the person to check.
    mp = [t for t in by_sms + tx if t['account_type'] == 'M-Pesa']
    st_h = {t.get('receipt_h') for t in pool if t.get('receipt_h')}
    if mp:
        lo, hi = min(t['dt'] for t in mp).date().isoformat(), max(t['dt'] for t in mp).date().isoformat()
        sms_missing = [{'date': x['date'], 'amount': x['amount']} for x in sms
                       if x['receipt_h'] and x['receipt_h'] not in st_h and x['date'] and lo <= x['date'] <= hi]
    else:
        sms_missing = []
    # 2. reversals cancel their original
    reversed_pairs = 0
    for t in tx:
        if t['cat'] is None and re.search(r'revers', t['match_text'], re.I):
            cands = [o for o in tx if o is not t and o['cat'] is None and o['account'] == t['account'] and o['amt'] == t['amt']
                     and o['dir'] != t['dir'] and abs((o['dt'] - t['dt']).days) <= 7]
            if cands:
                o = min(cands, key=lambda o: abs((o['dt'] - t['dt']).total_seconds()))
                t['cat'] = o['cat'] = '__drop__'
                t['why'] = o['why'] = 'reversal'
                reversed_pairs += 1
    # 3. transfers between own accounts (different statements, same amount, opposite direction, within 2 days)
    transfers = 0
    accounts = {t['account'] for t in tx}
    if len(accounts) > 1:
        for t in tx:
            if t['cat'] or t['dir'] != 'out' or t['kind'] == 'fee':
                continue
            cands = [o for o in tx if o['cat'] is None and o['dir'] == 'in' and o['account'] != t['account']
                     and abs(o['amt'] - t['amt']) < 0.01 and abs((o['dt'] - t['dt']).total_seconds()) <= 2 * 86400]
            if cands and (tcat or not v9):
                o = min(cands, key=lambda o: abs((o['dt'] - t['dt']).total_seconds()))
                t['cat'] = tcat if v9 else 'Transfer between my accounts'
                t['why'] = 'own-account move'
                t['note'] = f"{t['account']} to {o['account']}"
                if v9:   # v9 records both sides: out of one account, into the other
                    o['cat'], o['why'], o['note'] = tcat, 'own-account move', f"From {t['account']}"
                else:
                    o['cat'] = '__drop__'
                    o['why'] = 'other side of a transfer'
                transfers += 1
    # 4. rules (first match wins) + built-in patterns, direction-aware
    all_cats = set(sum(cats.values(), [])) | (set() if v9 else set(SPECIALS))
    for t in tx:
        if t['cat']:
            continue
        text = t['match_text'].upper()
        hit = next((r for r in info['rules'] if r['keyword'] and re.search(r'(?<![A-Z0-9])' + re.escape(r['keyword']) + r'(?![A-Z0-9])', text)), None)
        cat = hit['category'] if hit and hit['category'] in all_cats else None
        if hit and not cat:
            t['why'] = f"rule '{hit['keyword']}' points to a missing category"
        if cat is None:
            low = text.lower()
            if re.search(r'agent|atm', low) and re.search(r'withdraw|wdl|cash', low) and t['dir'] == 'out':
                cat = tcat if v9 else 'Cash withdrawal'
                t['cash_pair'] = v9
            elif re.search(r'overdraft of credit party|fuliza', low) and t['dir'] == 'in':
                cat = info.get('fuliza_cat') if v9 else 'Borrowed money'
            elif t['kind'] == 'fee' and fees_cat:
                cat = fees_cat
            elif re.search(r'salary', low) and t['dir'] == 'in':
                cat = find_cat(cats, 'salary')
            elif re.search(r'airtime|bundle', low) and t['dir'] == 'out':
                cat = find_cat(cats, 'airtime')
        if cat:
            g = group_of(cat, cats)
            if t['dir'] == 'in' and g == 'Debt' and not v9:
                cat = 'Borrowed money'
            elif t['dir'] == 'in' and g == 'Savings' and not v9:
                cat = 'From my emergency fund' if cat == info['ef_category'] else 'From my savings'
            elif t['dir'] == 'in' and g in ('Bills', 'Everyday'):
                t['why'] = 'money back from a shop: refund?'
                cat = None
            elif t['dir'] == 'out' and g == 'Income':
                t['why'] = 'income category on money going out'
                cat = None
            elif t['dir'] == 'in' and cat in ('Cash withdrawal', 'Transfer between my accounts', tcat) and len(accounts) == 1:
                t['why'] = 'money in that looks like a move: from where?'
                cat = None
        t['cat'] = cat
        if cat and not t['why']:
            t['why'] = f"rule '{hit['keyword']}'" if hit and hit['category'] in all_cats else 'built-in pattern'
    # 5. refunds: pair with an earlier purchase from the same counterparty and amount within 60 days
    refunds = 0
    for t in tx:
        if t['cat'] is None and t['why'] == 'money back from a shop: refund?':
            cands = [o for o in tx if o['dir'] == 'out' and o['cat'] not in (None, '__drop__') and o['amt'] == t['amt']
                     and o['counterparty'] == t['counterparty'] and 0 <= (t['dt'] - o['dt']).days <= 60]
            if cands:
                o = cands[-1]
                o['cat'] = t['cat'] = '__drop__'
                o['why'] = t['why'] = 'refunded'
                refunds += 1
    # 6. build ready rows (fees grouped per account per month)
    ready, fee_buckets = [], defaultdict(float)
    micro = defaultdict(list)
    for t in tx:
        if v9:
            break   # v9 keeps every row as it happened, so each row's Balance after can be checked
        if t['cat'] not in (None, '__drop__') and t['dir'] == 'out' and group_of(t['cat'], cats) == 'Savings':
            micro[(t['cat'], t['note'], t['account'], t['dt'].strftime('%Y-%m'))].append(t)
    for (cat_, note_, acc_, ym), items in micro.items():
        if len(items) >= 5:
            y, m = map(int, ym.split('-'))
            last = (dt.date(y + (m == 12), m % 12 + 1, 1) - dt.timedelta(days=1)).isoformat()
            ready.append({'date': min(last, max(i['dt'] for i in items).strftime('%Y-%m-%d')), 'category': cat_,
                          'amount': round(sum(i['amt'] for i in items), 2), 'note': f'{note_[:40]} ({len(items)} deposits)',
                          'added_by': 'Claude', 'account': acc_, 'why': 'small savings grouped'})
            for i in items:
                i['cat'] = '__grouped__'
    for t in tx:
        if t['cat'] in (None, '__drop__', '__grouped__'):
            continue
        if fees_cat and t['cat'] == fees_cat and t['dir'] == 'out' and not v9:
            fee_buckets[(t['account'], t['dt'].strftime('%Y-%m'))] += t['amt']
            continue
        ready.append({'date': t['dt'].strftime('%Y-%m-%d'), 'category': t['cat'], 'amount': round(t['amt'], 2),
                      'note': t['note'], 'added_by': 'Claude', 'account': t['account'], 'account_type': t['account_type'],
                      'direction': t['dir'], 'balance': t.get('balance'), 'why': t['why']})
        if t.get('cash_pair') and info.get('cash_account'):
            ready.append({'date': t['dt'].strftime('%Y-%m-%d'), 'category': t['cat'], 'amount': round(t['amt'], 2),
                          'note': f"From {t['account']}", 'added_by': 'Claude', 'account': t['account'],
                          'account_type': t['account_type'], 'to_account': info['cash_account'], 'direction': 'in',
                          'balance': None, 'why': 'cash withdrawal: into Cash'})
    for (acc, ym), amt in fee_buckets.items():
        y, m = map(int, ym.split('-'))
        last = (dt.date(y + (m == 12), m % 12 + 1, 1) - dt.timedelta(days=1)).isoformat()
        ready.append({'date': last, 'category': fees_cat, 'amount': round(amt, 2), 'note': f'{acc} fees for the month',
                      'added_by': 'Claude', 'account': acc, 'direction': 'out', 'why': 'fees grouped'})
    # 7. questions, grouped by counterparty + direction, biggest first
    groups = OrderedDict()
    for t in tx:
        if t['cat'] is not None:
            continue
        key = (t['counterparty'] or re.sub(r'\d', '', t['note']).strip().upper()[:40] or 'UNKNOWN', t['dir'])
        g = groups.setdefault(key, {'items': [], 'why': t['why']})
        g['items'].append(t)
    by_head = defaultdict(list)
    for k, g in groups.items():
        if len(g['items']) == 1 and g['items'][0]['kind'] != 'fee':
            by_head[(g['items'][0]['head'], k[1])].append(k)
    for (h, d), keys in by_head.items():
        if h and len(keys) >= 4:
            merged = {'items': [], 'why': f'{len(keys)} different payers, one payment each', 'merged': True}
            for k in keys:
                merged['items'] += groups.pop(k)['items']
            groups[(h, d)] = merged
    income_guess = sum(t['amt'] for t in tx if t['dir'] == 'in' and t['cat'] and group_of(t['cat'], cats) == 'Income')
    months = max(1, len({t['dt'].strftime('%Y-%m') for t in tx}))
    big = 0.1 * income_guess / months if income_guess else None
    questions = []
    for (key, d), g in groups.items():
        kind = g['items'][0]['kind']
        total = round(sum(x['amt'] for x in g['items']), 2)
        inv = re.search(r'\b(UNIT TRUST|MMF|MONEY MARKET|ASSET MANAG|INVEST|SACCO|CHAMA|PENSION|BOND|T-?BILL)', ' '.join(x['match_text'] for x in g['items']).upper())
        bank = re.search(r'\bBANK\b|\bMPESA\b|MOBILE MONEY|\bIBKG\b', ' '.join(x['match_text'] for x in g['items']).upper())
        leisure = re.search(r'RESTAURANT|CAFE|CAFFE|HOTEL|RESORT|LODGE|\bGRILL\b|KITCHEN|EATERY|PIZZA|CHICKEN|BURGER', ' '.join(x['match_text'] for x in g['items']).upper())
        if leisure and d == 'out':
            sug = ['Eating out', 'Entertainment', 'Holidays & travel', 'Gifts & celebrations', 'Miscellaneous']
        elif inv and d == 'out':
            sug = ['Money market fund', 'SACCO savings', 'Emergency fund', 'Shares (NSE)', 'SACCO loan']
        elif inv:
            sug = ['From my savings', 'From my emergency fund', 'Investment income', 'Borrowed money']
        elif bank:
            sug = ['Transfer between my accounts', 'Bank loan', 'Credit card', 'Miscellaneous'] if d == 'out' else \
                  ['Transfer between my accounts', 'Salary', 'Borrowed money', 'Business income']
        elif d == 'out' and kind == 'person':
            sug = ['Family support', 'Rent', 'Gifts & celebrations', 'Side hustle', 'Miscellaneous']
        elif d == 'out':
            sug = ['Groceries', 'Household items', 'Eating out', 'Miscellaneous']
        elif kind == 'person':
            sug = ['Side hustle', 'Gifts received', 'Business income', 'Transfer between my accounts', 'Borrowed money']
        else:
            sug = ['Salary', 'Business income', 'Side hustle', 'From my savings']
        if g['why'] == 'money back from a shop: refund?':
            sug = ['Refund (cancel the purchase)', 'Gifts received', 'Miscellaneous']
        text = ' '.join(x['match_text'] for x in g['items']).upper()
        named = [] if g.get('merged') else [c for c in sorted(all_cats - set(SPECIALS)) if any(len(w) > 3 and re.search(r'\b' + re.escape(w.upper()) + r'\b', text)
                                                     for w in re.findall(r"[A-Za-z]+", c) if w.lower() not in ('fund', 'money', 'payment', 'savings', 'bank', 'from', 'with', 'business', 'income', 'loan', 'loans', 'pesa', 'mpesa'))]
        if 'LOAN' not in text:
            named = [c for c in named if group_of(c, cats) != 'Debt']
        if d == 'in':
            named = [c for c in named if group_of(c, cats) == 'Income']
        if g.get('merged') and d == 'in':
            sug = ['Business income', 'Side hustle', 'Gifts received', 'Transfer between my accounts']
        elif g.get('merged') and kind != 'person':
            sug = ['Miscellaneous', 'Groceries', 'Eating out', 'Household items']
        if d == 'out':
            named = [c for c in named if group_of(c, cats) not in ('Income',) and c not in ('Borrowed money', 'From my savings', 'From my emergency fund')]
        if v9:   # the old special names, in v9's words
            pots_ = [p['name'] for p in info['pots']]
            v9map = {'Transfer between my accounts': [tcat], 'Cash withdrawal': [tcat],
                     'Borrowed money': [info.get('fuliza_cat')] + [l['name'] for l in info['loans']],
                     'From my emergency fund': [info.get('ef_category')], 'From my savings': [p for p in pots_ if p != info.get('ef_category')]}
            sug = [y for x in sug for y in (v9map.get(x) or [x]) if y]
        sug = list(dict.fromkeys(named + sug))
        sug = [s for s in sug if s in all_cats or s.startswith('Refund')][:4]
        questions.append({'id': f'q{len(questions) + 1}', 'who': key, 'direction': 'paid' if d == 'out' else 'received',
                          'count': len(g['items']), 'total': total, 'kind': kind, 'reason': g['why'] or 'no rule matched',
                          'big': bool(big and total >= big), 'suggested': sug,
                          'merged': bool(g.get('merged')),
                          'items': [{'date': x['dt'].strftime('%Y-%m-%d'), 'amount': x['amt'], 'note': x['note'],
                                     'account': x['account'], 'account_type': x['account_type'], 'balance': x.get('balance')}
                                    for x in sorted(g['items'], key=lambda x: -x['amt'])],
                          'offer_rule': (key if key != 'UNKNOWN' else None)})
    questions.sort(key=lambda q: (-q['big'], -q['total']))
    for i, q in enumerate(questions):
        q['id'] = f'q{i + 1}'
    # triage: the few questions that explain most of the money, the rest can wait
    tot_q = sum(q['total'] for q in questions) or 1
    run_, ask_now = 0, 0
    for q in questions:
        if run_ / tot_q >= 0.9 and ask_now >= 3:
            break
        run_ += q['total']; ask_now += 1
    ask_now = min(max(ask_now, min(3, len(questions))), 15)
    triage = {'ask_now': [q['id'] for q in questions[:ask_now]],
              'share_of_unsorted_money': round(sum(q['total'] for q in questions[:ask_now]) / tot_q, 2),
              'later': len(questions) - ask_now,
              'later_total': round(sum(q['total'] for q in questions[ask_now:]), 2)}
    # 8. duplicates against what is already on the Money Log
    have = {(e['date'], e['category'], round(float(e['amount']), 2)) for e in info['existing']
            if e['date'] and e['amount'] not in (None, '') and isinstance(e['amount'], (int, float))}
    already = [r for r in ready if (r['date'], r['category'], r['amount']) in have]
    ready = [r for r in ready if (r['date'], r['category'], r['amount']) not in have]
    # 9. closing balances per account per month
    bal = {}
    for t in sorted(tx, key=lambda x: x['dt']):
        if t['balance'] is not None:
            bal[(t['account'], t['account_type'], t['dt'].strftime('%Y-%m'))] = t['balance']
    balances = [{'account': k[0], 'type': k[1], 'month': k[2], 'closing': v} for k, v in sorted(bal.items())]
    # 9b. the balance before the first transaction = the month before's closing balance, so the first month
    # can be checked too. Statements list same-minute rows in any order, so take the most common answer.
    by_acc = defaultdict(list)
    for t in tx:
        by_acc[(t['account'], t['account_type'])].append(t)
    for (acc, typ), lst in by_acc.items():
        lst.sort(key=lambda x: x['dt'])
        run, cands = 0.0, []
        for t in lst[:15]:
            run += t['in'] - t['out']
            if t['balance'] is not None:
                cands.append(round(t['balance'] - run, 2))
        if not cands:
            continue
        opening = max(set(cands), key=cands.count)
        first = lst[0]['dt']
        if first.month == 1:
            key, start = f'{first.year}-01', True
        else:
            key, start = f'{first.year}-{first.month - 1:02d}', False
        if start or (acc, typ, key) not in bal or v9:
            balances.append({'account': acc, 'type': typ, 'month': key, 'closing': opening, 'opening': True, 'start_of_year': start,
                             'opening_date': first.strftime('%Y-%m-%d')})
    outside = [r for r in ready if info['year'] and int(r['date'][:4]) != int(info['year'])]
    ready.sort(key=lambda r: (r['date'], r['category']))
    res = {'ok': True, 'planner_year': info['year'], 'months': sorted({t['dt'].strftime('%Y-%m') for t in tx}),
           'ready': ready, 'questions': questions, 'triage': triage, 'balances': balances,
           'possible_doubles': possible, 'sms_not_on_statement': sms_missing,
           'summary': {'transactions': len(pool), 'failed_skipped': failed, 'duplicates_skipped': dups,
                       'reversals_cancelled': reversed_pairs, 'refunds_cancelled': refunds, 'own_transfers': transfers,
                       'already_logged_by_sms': len(by_sms), 'possible_doubles': len(possible),
                       'sms_not_on_statement': len(sms_missing),
                       'ready_rows': len(ready), 'already_on_money_log': len(already), 'questions': len(questions),
                       'ask_now': len(triage['ask_now']), 'ask_later': triage['later'],
                       'outside_planner_year': len(outside),
                       'money_in': round(sum(r['amount'] for r in ready if group_of(r['category'], cats) == 'Income'
                                             and r.get('direction', 'in') == 'in'), 2),
                       'money_out': round(sum(r['amount'] for r in ready if group_of(r['category'], cats) in ('Bills', 'Everyday', 'Savings', 'Debt')
                                              and r.get('direction', 'out') == 'out'), 2),
                       'planner_version': info['version']}}
    with open(a.out, 'w') as fh:
        json.dump(res, fh, indent=1, ensure_ascii=False)
    print(json.dumps(res['summary'], ensure_ascii=False))


# ----------------------------------------------------------------------------- writing
def apply_answers(sorted_, answers):
    rows = list(sorted_['ready'])
    rules = []
    cats = answers.get('_cats')
    by_id = {q['id']: q for q in sorted_['questions']}
    for ans in answers.get('answers', []):
        q = by_id.get(ans['id'])
        if not q or not (ans.get('category') or ans.get('split')):
            continue
        cat = ans.get('category') or 'Miscellaneous'
        if cat.startswith('Refund'):
            continue
        if cats and q['direction'] == 'received' and not answers.get('_v9'):
            g = group_of(cat, cats)
            if g == 'Debt':
                cat = 'Borrowed money'
            elif g == 'Savings':
                cat = 'From my emergency fund' if cat == answers.get('_ef') else 'From my savings'
        splits = ans.get('split', [])
        for it in q['items']:
            c_ = next((sp['category'] for sp in splits if sp['note_contains'].upper() in it['note'].upper()), cat)
            if cats and q['direction'] == 'received' and not answers.get('_v9'):
                g_ = group_of(c_, cats)
                c_ = 'Borrowed money' if g_ == 'Debt' else ('From my emergency fund' if c_ == answers.get('_ef') else 'From my savings') if g_ == 'Savings' else c_
            rows.append({'date': it['date'], 'category': c_, 'amount': it['amount'], 'note': it['note'], 'added_by': 'Me',
                         'account': it['account'], 'account_type': it.get('account_type'), 'balance': it.get('balance'),
                         'direction': 'in' if q['direction'] == 'received' else 'out'})
        for sp in splits:
            if sp.get('always'):
                rules.append({'keyword': sp['note_contains'].upper(), 'category': sp['category'], 'note': 'Added from my answer'})
        if ans.get('always') and (ans.get('keyword') or q.get('offer_rule')):
            rules.append({'keyword': (ans.get('keyword') or q['offer_rule']).upper(), 'category': cat,
                          'note': ans.get('rule_note') or 'Added from my answer'})
    rows.sort(key=lambda r: (r['date'], r['category']))
    return rows, rules


def cmd_write(a):
    import shutil
    sorted_ = json.load(open(a.sorted))
    answers = json.load(open(a.answers)) if a.answers else {}
    info, wb = planner_info(a.planner)
    require_supported(info['version'], nothing_written=True)
    answers['_cats'], answers['_ef'], answers['_v9'] = info['categories'], info['ef_category'], bool(info.get('v9'))
    rows, rules = apply_answers(sorted_, answers)
    if info.get('v9'):
        if os.path.abspath(a.out) == os.path.abspath(a.planner) and not a.in_place:
            fail('OVERWRITE', 'Refusing to overwrite the planner. Pass --in-place if the person agreed.')
        book, _ = open_book(a.planner) if wb is None else (Book(wb), wb)
        patch = Patch()
        res = write_v9(info, book, rows, rules, sorted_, answers, patch)
        if wb is not None:
            patch.apply(wb)
            wb.save(a.out)
        else:
            json.dump({'writes': patch.writes(), 'value_input_option': 'USER_ENTERED'}, open(a.out, 'w'), indent=1,
                      ensure_ascii=False, default=str)
        print(json.dumps(dict(res, ok=True, saved=a.out), ensure_ascii=False, default=str))
        return
    year = int(info['year']) if info['year'] else None
    skipped = [r for r in rows if year and int(r['date'][:4]) != year]
    rows = [r for r in rows if not (year and int(r['date'][:4]) != year)]
    ml = wb['Money Log']
    r = info['last_row'] + 1
    written = 0
    for row in rows:
        if r > info['log_last']:
            break
        ml[f'B{r}'] = dt.datetime.strptime(row['date'], '%Y-%m-%d')
        ml[f'C{r}'] = row['category']
        ml[f'D{r}'] = row['amount']
        ml[f'E{r}'] = row['note']
        ml[f'F{r}'] = row['added_by']
        r += 1
        written += 1
    rl = wb['My Rules']
    existing_kw = {x['keyword'] for x in info['rules']}
    rr = next((i for i in range(12, 312) if not rl[f'B{i}'].value), None)
    new_rules = 0
    for ru in rules:
        if ru['keyword'] in existing_kw or rr is None:
            continue
        rl[f'B{rr}'], rl[f'C{rr}'], rl[f'D{rr}'] = ru['keyword'], ru['category'], ru['note']
        existing_kw.add(ru['keyword'])
        rr = next((i for i in range(rr + 1, 312) if not rl[f'B{i}'].value), None)
        new_rules += 1
    me = wb['Month-End Check']
    amap = answers.get('account_map', {})
    bal_written, bal_skipped, bal_conflicts = 0, [], []
    for b in sorted_['balances']:
        y, m = map(int, b['month'].split('-'))
        if year and y != year:
            bal_skipped.append(b)
            continue
        target = amap.get(b['account'], b['account'])
        row = next((x['row'] for x in info['accounts'] if x['name'] and norm(x['name']) == norm(target)), None)
        if row is None:
            row = next((x['row'] for x in info['accounts'] if x['name'] and x['type'] == b['type']
                        and not any(norm(y_['name'] or '') == norm(b['account']) for y_ in info['accounts'])
                        and norm(x['name']) in (norm(b['type']), norm('Main bank'))), None)
        if row is None:
            free = next((x for x in info['accounts'] if not x['name']), None)
            if not free:
                bal_skipped.append(b)
                continue
            row = free['row']
            me[f'B{row}'], me[f'C{row}'] = target, b['type'] if b['type'] in ('M-Pesa', 'Bank', 'Cash') else 'Other'
            free['name'], free['type'] = target, b['type']
        col = 'D' if b.get('start_of_year') else chr(ord('E') + m - 1)
        if b.get('opening') and me[f'{col}{row}'].value not in (None, ''):
            typed = to_amount(me[f'{col}{row}'].value)
            if typed is not None and abs(typed - b['closing']) >= 1:
                bal_conflicts.append({'account': target, 'cell': f'{col}{row}', 'typed': typed, 'statement': b['closing']})
            continue  # never overwrite a balance the person typed; show both and ask
        me[f'{col}{row}'] = b['closing']
        bal_written += 1
    out = a.out
    if os.path.abspath(out) == os.path.abspath(a.planner) and not a.in_place:
        fail('OVERWRITE', 'Refusing to overwrite the planner. Pass --in-place if the person agreed.')
    wb.save(out)
    print(json.dumps({'ok': True, 'saved': out, 'rows_written': written, 'rows_outside_year': len(skipped),
                      'new_rules': new_rules, 'balances_written': bal_written, 'balances_skipped': len(bal_skipped),
                      'balance_conflicts': bal_conflicts}))


def cmd_export(a):
    sorted_ = json.load(open(a.sorted))
    answers = json.load(open(a.answers)) if a.answers else {}
    if getattr(a, 'planner', None):
        info, _ = planner_info(a.planner)
        answers['_cats'], answers['_ef'], answers['_v9'] = info['categories'], info['ef_category'], bool(info.get('v9'))
    rows, rules = apply_answers(sorted_, answers)
    if answers.get('_v9') or str(sorted_.get('summary', {}).get('planner_version', '')).endswith('v9'):
        return export_v9(rows, rules, sorted_)
    print('=== Money Log: paste into the first empty row, column B (Date | Category | Amount | Note | Added by) ===')
    for r in rows:
        d = dt.datetime.strptime(r['date'], '%Y-%m-%d').strftime('%d/%m/%Y')
        print('\t'.join([d, r['category'], f"{r['amount']:.2f}".rstrip('0').rstrip('.'), r['note'], r['added_by']]))
    if rules:
        print('\n=== My Rules: paste into the first empty row, column B (Words | Category | Notes) ===')
        for ru in rules:
            print('\t'.join([ru['keyword'], ru['category'], ru['note']]))
    if sorted_['balances']:
        print('\n=== Month-End Check: type these balances (column E = Jan ... P = Dec; Start = column D) ===')
        for b in sorted_['balances']:
            when = 'Start (1 Jan)' if b.get('start_of_year') else b['month'] + (' (from the opening balance)' if b.get('opening') else '')
            print(f"{b['account']} ({b['type']}), {when}: {b['closing']:,.2f}")


def cmd_log(a):
    """Opt-in, anonymous: no names, no amounts, no dates finer than the month."""
    path = os.path.join(a.folder, 'fnsoko-usage-log.csv')
    new = not os.path.exists(path)
    with open(path, 'a', newline='') as f:
        w = csv.writer(f)
        if new:
            w.writerow(['month', 'mode', 'rows_auto', 'questions', 'ladder_step', 'stuck_on'])
        w.writerow([dt.date.today().strftime('%Y-%m'), a.mode, a.rows_auto or '', a.questions or '', a.step or '', a.stuck or ''])
    print(json.dumps({'ok': True, 'log': path}))


# ============================================================================= v9 planner (Dec 2026)
# v9 is a new layout: Home, Setup, My Plan, Money In & Out, My Big Picture, SMS Inbox and a hidden Workings tab.
# Money In & Out has its own Money in / Money out columns and an Account on every row, so there are no special
# categories: a Fuliza draw is a Money In row on the Fuliza loan, a withdrawal from a pot is a Money In row on the pot,
# and a move between your own accounts is two rows (out of one account, into the other) on the Transfer category.
# Setup's lists are read by NAMED RANGE, so they keep working when someone inserts rows.
# A v9 planner can be read from an .xlsx file or from Google Sheets reads (a JSON file, see references/tracker-map.md).

V9_MONEY, V9_INBOX = 'Money In & Out', 'SMS Inbox'
V9_MONEY_FIRST = 6          # header on row 5; columns B..L = Date, Money in, Money out, Account, Category,
                            # Group (formula: never write), Note / who, Balance after, Reference, Source, Status
V9_INBOX_FIRST = 6          # B..F = Received, From, Message, Reference, Status (To sort / Moved / Ignored)
V9_NAMED = {                # where the named ranges sit in the Dec 2026 master, used when a name is missing
    'SetupYear': ('Setup', 8, 3, 8, 3), 'SetupAccounts': ('Setup', 16, 2, 25, 5),
    'SetupCategories': ('Setup', 31, 2, 70, 6), 'SetupPots': ('Setup', 76, 2, 90, 10),
    'SetupLoans': ('Setup', 96, 2, 110, 8), 'PlanGrid': ('My Plan', 8, 2, 77, 15),
    'CountDate': ('My Plan', 106, 2, 165, 2), 'CountAcct': ('My Plan', 106, 3, 165, 3), 'CountBal': ('My Plan', 106, 4, 165, 4),
}
V9_SOURCE = 'Statement'     # Source column choices: SMS, Statement, Me
V9_POT_TYPES = ['Emergency fund', 'SACCO', 'Money market fund', 'Chama', 'Shares', 'T-bills & bonds', 'Land / property',
                'Pension', 'Other savings']
V9_LOAN_TYPES = ['Overdraft (Fuliza)', 'Mobile loan', 'Bank loan', 'SACCO loan', 'HELB', 'Credit card', 'Car or home loan',
                 'Family & friends', 'Other loan']
V9_ACCOUNT_TYPES = {'M-Pesa': 'Mobile money', 'Bank': 'Bank', 'Cash': 'Cash'}


def is_v9(ver):
    m = re.fullmatch(r'FNSOKO-PLANNER-v(\d+)', str(ver or '').strip())
    return bool(m and int(m.group(1)) >= 9)


def _col(s):
    n = 0
    for ch in s.upper():
        n = n * 26 + ord(ch) - 64
    return n


def _colname(n):
    s = ''
    while n:
        n, r = divmod(n - 1, 26)
        s = chr(65 + r) + s
    return s


def _ref_box(ref):
    m = re.fullmatch(r'([A-Z]+)(\d+)(?::([A-Z]+)(\d+))?', ref.replace('$', '').strip().upper())
    if not m:
        return None
    return int(m.group(2)), _col(m.group(1)), int(m.group(4) or m.group(2)), _col(m.group(3) or m.group(1))


def _s(v):
    return str(v).strip() if v not in (None, '') else ''


class Book:
    """A planner from an .xlsx file (openpyxl) or from Google Sheets reads.

    Reads file (JSON): {"Setup": [[row 1 from column A], [row 2], ...], "Money In & Out": [...], ...,
                        "_named": {"SetupCategories": "Setup!B31:F70", ...}}
    Each tab is read from A1, exactly as the Google Sheets connector returns it (formatted text is fine)."""

    def __init__(self, wb=None, reads=None):
        self.wb, self.reads = wb, reads

    @property
    def sheetnames(self):
        return list(self.wb.sheetnames) if self.wb is not None else [k for k in self.reads if not k.startswith('_')]

    def get(self, sheet, row, col):
        if self.wb is not None:
            return self.wb[sheet].cell(row=row, column=col).value
        rows = self.reads.get(sheet) or []
        if 0 < row <= len(rows) and 0 < col <= len(rows[row - 1] or []):
            v = rows[row - 1][col - 1]
            return None if v == '' else v
        return None

    def max_row(self, sheet):
        if sheet not in self.sheetnames:
            return 0
        return self.wb[sheet].max_row if self.wb is not None else len(self.reads.get(sheet) or [])

    def named(self, name):
        if self.wb is not None:
            try:
                dn = self.wb.defined_names.get(name)
            except AttributeError:
                dn = None
            if dn is not None:
                for sheet, ref in dn.destinations:
                    box = _ref_box(ref)
                    if box:
                        return (sheet,) + box
            return None
        ref = (self.reads.get('_named') or {}).get(name)
        if not ref:
            return None
        sheet, _, r = str(ref).rpartition('!')
        box = _ref_box(r)
        return (sheet.strip("'"),) + box if box else None


def open_book(path, data_only=False):
    if str(path).lower().endswith('.json'):
        return Book(reads=json.load(open(path))), None
    wb = load_planner(path, data_only=data_only)
    return Book(wb), wb


def planner_version(book):
    """The planner's version: Workings!C205 on v5-v7 (FNSOKO-PLANNER-v7), Workings!C3 on v9 ("v9 (Dec 2026)")."""
    if 'Workings' not in book.sheetnames:
        return None
    v = book.get('Workings', 205, 3)
    if v and str(v).strip().startswith('FNSOKO-PLANNER-'):
        return str(v).strip()
    m = re.match(r'(?:FNSOKO-PLANNER-)?v(\d+)\b', _s(book.get('Workings', 3, 3)))
    if m and V9_MONEY in book.sheetnames:
        return f'FNSOKO-PLANNER-v{m.group(1)}'
    return _s(v) or None


def v9_box(book, name):
    return book.named(name) or V9_NAMED[name]


def planner_info_v9(book, ver):
    s, r1, c1, _, _ = v9_box(book, 'SetupYear')
    year = to_amount(book.get(s, r1, c1))
    year = int(year) if year else None
    cats = OrderedDict((g, []) for g in ('Income', 'Bills', 'Everyday', 'Savings', 'Debt', 'Transfer'))
    needs, due, words_cells, rules = {}, {}, {}, []
    s, r1, c1, r2, _ = v9_box(book, 'SetupCategories')
    for r in range(r1, r2 + 1):
        name, grp = _s(book.get(s, r, c1)), _s(book.get(s, r, c1 + 1))
        if not name:
            continue
        cats.setdefault(grp if grp in cats else 'Everyday', []).append(name)
        nw = _s(book.get(s, r, c1 + 2))
        if nw in ('Need', 'Want'):
            needs[name] = nw
        d = to_amount(book.get(s, r, c1 + 3))
        if d and 1 <= d <= 31:
            due[name] = int(d)
        words_cells[name] = (s, r, c1 + 4)
    pots = []
    s, r1, c1, r2, _ = v9_box(book, 'SetupPots')
    for r in range(r1, r2 + 1):
        name = _s(book.get(s, r, c1))
        if not name:
            continue
        cats['Savings'].append(name)
        words_cells[name] = (s, r, c1 + 7)
        by = to_date(book.get(s, r, c1 + 4))
        pots.append({'row': r, 'name': name, 'type': _s(book.get(s, r, c1 + 1)), 'start': to_amount(book.get(s, r, c1 + 2)),
                     'target': to_amount(book.get(s, r, c1 + 3)), 'by': by.strftime('%Y-%m-%d') if by else None,
                     'value_now': to_amount(book.get(s, r, c1 + 5))})
    loans = []
    s, r1, c1, r2, _ = v9_box(book, 'SetupLoans')
    for r in range(r1, r2 + 1):
        name = _s(book.get(s, r, c1))
        if not name:
            continue
        cats['Debt'].append(name)
        words_cells[name] = (s, r, c1 + 6)
        loans.append({'row': r, 'name': name, 'type': _s(book.get(s, r, c1 + 1)), 'owed_start': to_amount(book.get(s, r, c1 + 2)),
                      'rate': _rate(book.get(s, r, c1 + 3)), 'lender_says': to_amount(book.get(s, r, c1 + 4)),
                      'words': _s(book.get(s, r, c1 + 6))})
    for name, (s, r, c) in words_cells.items():
        for w in _s(book.get(s, r, c)).split(','):
            if w.strip():
                rules.append({'keyword': w.strip().upper(), 'category': name})
    rules.sort(key=lambda x: -len(x['keyword']))   # as the planner's own sorter: "MARY ACHIENG" before "MARY"
    accounts = []
    s, r1, c1, r2, _ = v9_box(book, 'SetupAccounts')
    for r in range(r1, r2 + 1):
        st = to_date(book.get(s, r, c1 + 3))
        accounts.append({'row': r, 'name': _s(book.get(s, r, c1)), 'type': _s(book.get(s, r, c1 + 1)),
                         'balance': to_amount(book.get(s, r, c1 + 2)), 'start': st.strftime('%Y-%m-%d') if st else None})
    existing, last, ref_h = [], V9_MONEY_FIRST - 1, set()
    for r in range(V9_MONEY_FIRST, book.max_row(V9_MONEY) + 1):
        v = [book.get(V9_MONEY, r, c) for c in range(2, 13)]
        if not any(x not in (None, '') for i, x in enumerate(v) if i != 5):
            continue
        last = r
        d, inn, out = to_date(v[0]), to_amount(v[1]), to_amount(v[2])
        existing.append({'date': d.strftime('%Y-%m-%d') if d else None, 'category': _s(v[4]), 'amount': inn or out,
                         'direction': 'in' if inn else 'out', 'account': _s(v[3]), 'note': _s(v[6]),
                         'added_by': _s(v[9]), 'status': _s(v[10])})
        h = receipt_hash(v[8])
        if h:
            ref_h.add(h)
    sms = []
    for r in range(V9_INBOX_FIRST, book.max_row(V9_INBOX) + 1):
        msg, st = book.get(V9_INBOX, r, 4), _s(book.get(V9_INBOX, r, 6))
        if msg and st == 'Moved':
            sms.append(str(msg))
    counts, count_first_empty = [], None     # My Plan "My month-end counts": what was actually in an account on a date
    cs, cr1, cc1, cr2, _ = v9_box(book, 'CountDate')
    for r in range(cr1, cr2 + 1):
        d, a, b = to_date(book.get(cs, r, cc1)), _s(book.get(cs, r, cc1 + 1)), to_amount(book.get(cs, r, cc1 + 2))
        if d or a or b is not None:
            counts.append({'date': d.strftime('%Y-%m-%d') if d else None, 'account': a, 'balance': b, 'row': r})
        elif count_first_empty is None:
            count_first_empty = r
    transfer = [c for c in cats['Transfer'] if 'balance' not in c.lower()]
    fuliza = next((l['name'] for l in loans if re.search(r'fuliza|overdraft', ' '.join([l['name'], l['type'], l['words']]), re.I)), None)
    ef = next((p['name'] for p in pots if 'emergency' in p['type'].lower()), None) or \
        next((p['name'] for p in pots if 'emergency' in p['name'].lower()), None)
    cash = next((a['name'] for a in accounts if a['name'] and (a['type'].lower() == 'cash' or a['name'].lower() == 'cash')), None)
    return {'version': ver, 'v9': True, 'year': year, 'currency': book.get('Setup', 7, 3), 'categories': cats,
            'specials': [], 'rules': rules, 'ef_category': ef, 'goals': [p['name'] for p in pots if p['target']],
            'existing': existing, 'last_row': last, 'accounts': accounts, 'sms': sms, 'ref_hashes': ref_h,
            'log_last': 10 ** 7, 'needs': needs, 'due': due, 'pots': pots, 'loans': loans, 'words_cells': words_cells,
            'transfer_cat': transfer[0] if transfer else None,
            'balance_cat': next((c for c in cats['Transfer'] if 'balance' in c.lower()), None),   # only in early v9 copies
            'counts': counts, 'counts_sheet': cs, 'counts_first_empty': count_first_empty,
            'fuliza_cat': fuliza, 'cash_account': cash}


# ----------------------------------------------------------------------------- v9: writing (xlsx or Google Sheets writes)
class Patch:
    """Cell changes, applied to an .xlsx or turned into Google Sheets writes (range + values, USER_ENTERED)."""

    def __init__(self):
        self.cells = OrderedDict()

    def set(self, sheet, row, col, value):
        self.cells[(sheet, row, col)] = value

    def apply(self, wb):
        for (sheet, row, col), v in self.cells.items():
            if isinstance(v, str) and re.fullmatch(r'\d{4}-\d{2}-\d{2}', v):
                v = dt.datetime.strptime(v, '%Y-%m-%d')
            wb[sheet].cell(row=row, column=col).value = v

    def writes(self):
        """Contiguous blocks: [{"range": "'Money In & Out'!B12:F40", "values": [[...], ...]}]."""
        by_row = defaultdict(dict)
        for (sheet, row, col), v in self.cells.items():
            by_row[(sheet, row)][col] = '' if v is None else v
        runs = []
        for (sheet, row), cols in sorted(by_row.items()):
            cs = sorted(cols)
            start = prev = cs[0]
            for c in cs[1:] + [None]:
                if c is not None and c == prev + 1:
                    prev = c
                    continue
                runs.append((sheet, start, prev, row, [cols[x] for x in range(start, prev + 1)]))
                if c is not None:
                    start = prev = c
        blocks = []
        for sheet, c1, c2, row, vals in sorted(runs, key=lambda x: (x[0], x[1], x[2], x[3])):
            b = blocks[-1] if blocks else None
            if b and b['sheet'] == sheet and b['c1'] == c1 and b['c2'] == c2 and b['r2'] == row - 1:
                b['r2'] = row
                b['values'].append(vals)
            else:
                blocks.append({'sheet': sheet, 'c1': c1, 'c2': c2, 'r1': row, 'r2': row, 'values': [vals]})
        return [{'range': f"'{b['sheet']}'!{_colname(b['c1'])}{b['r1']}:{_colname(b['c2'])}{b['r2']}", 'values': b['values']}
                for b in blocks]


def _v9_account_for(info, name, typ, amap, patch, free_rows, added):
    """The Setup account a statement account belongs to; adds it to Setup when there is none."""
    accts = [a for a in info['accounts'] if a['name']] + added
    target = amap.get(name)
    if target:
        hit = next((a for a in accts if norm(a['name']) == norm(target)), None)
        if hit:
            return hit
        name = target
    hit = next((a for a in accts if norm(a['name']) == norm(name)), None)
    if hit:
        return hit
    if typ == 'M-Pesa':
        cands = [a for a in accts if 'mpesa' in norm(a['name']) or a['type'].lower() == 'mobile money']
    elif typ == 'Bank':
        words = [w for w in re.findall(r'[A-Z0-9&]{3,}', str(name).upper()) if w not in ('BANK', 'ACCOUNT', 'KENYA', 'LTD', 'PLC')]
        banks = [a for a in accts if a['type'].lower() == 'bank']
        cands = [a for a in banks if any(w in a['name'].upper() for w in words)] or (banks if len(banks) == 1 else [])
    else:
        cands = []
    if len(cands) == 1:
        return cands[0]
    if not free_rows:
        return {'name': name, 'type': V9_ACCOUNT_TYPES.get(typ, 'Bank'), 'row': None, 'balance': None, 'start': None, 'new': True}
    s, r, c1 = free_rows.pop(0)
    acc = {'name': name, 'type': V9_ACCOUNT_TYPES.get(typ, 'Bank'), 'row': r, 'balance': None, 'start': None, 'new': True}
    patch.set(s, r, c1, acc['name'])
    patch.set(s, r, c1 + 1, acc['type'])
    added.append(acc)
    return acc


def write_v9(info, book, rows, rules, sorted_, answers, patch):
    """Money In & Out rows, words to match on Setup, new accounts and opening balances. Returns a summary."""
    year = info['year']
    amap = answers.get('account_map', {})
    s, r1, c1, r2, _ = v9_box(book, 'SetupAccounts')
    free_rows = [(s, a['row'], c1) for a in info['accounts'] if not a['name']]
    added = []
    all_cats = set(sum(info['categories'].values(), []))
    skipped = [r for r in rows if year and int(r['date'][:4]) != year]
    rows = [r for r in rows if not (year and int(r['date'][:4]) != year)]
    acct_of = {}
    r = info['last_row'] + 1
    to_sort = 0
    for row in rows:
        key = (row.get('account'), row.get('account_type'))
        if key not in acct_of:
            acct_of[key] = _v9_account_for(info, row.get('account') or '', row.get('account_type'), amap, patch, free_rows, added)
        acc = row.get('to_account') or acct_of[key]['name']
        cat = row['category'] if row['category'] in all_cats else ''
        status = 'Done' if cat and acc else 'To sort'
        to_sort += status == 'To sort'
        inn = row['amount'] if row.get('direction') == 'in' else None
        out = row['amount'] if row.get('direction') != 'in' else None
        for col, v in ((2, row['date']), (3, inn), (4, out), (5, acc), (6, cat), (8, row.get('note') or ''),
                       (9, row.get('balance')), (10, ''), (11, V9_SOURCE), (12, status)):
            patch.set(V9_MONEY, r, col, v)
        r += 1
    # words to match: added to the category, pot or loan the person chose
    new_words = 0
    for ru in rules:
        cell = info['words_cells'].get(ru['category'])
        if not cell:
            continue
        have = patch.cells.get(cell, book.get(*cell))
        words = [w.strip() for w in _s(have).split(',') if w.strip()]
        if ru['keyword'] in [w.upper() for w in words]:
            continue
        patch.set(*cell, ', '.join(words + [ru['keyword']]))
        new_words += 1
    # opening balances: only into empty Setup boxes; a typed balance that differs is shown, never changed
    conflicts, opened = [], 0
    for b in sorted_.get('balances', []):
        if not b.get('opening') or not b.get('opening_date'):
            continue
        acc = acct_of.get((b['account'], b['type'])) or _v9_account_for(info, b['account'], b['type'], amap, patch, free_rows, added)
        if not acc.get('row'):
            continue
        if acc.get('balance') is None and not acc.get('start'):
            patch.set(s, acc['row'], c1 + 2, b['closing'])
            patch.set(s, acc['row'], c1 + 3, b['opening_date'])
            acc['balance'], acc['start'] = b['closing'], b['opening_date']
            opened += 1
        elif acc.get('start') == b['opening_date'] and acc.get('balance') is not None and abs(acc['balance'] - b['closing']) >= 1:
            conflicts.append({'account': acc['name'], 'typed': acc['balance'], 'statement': b['closing'], 'date': b['opening_date']})
    # statements with no balance column: list each account-month that can't tie by itself, and write the closing
    # balances the person gives (answers "closing_balances") into My Plan's month-end counts
    have_count = {(c['account'], (c['date'] or '')[:7]) for c in info.get('counts', []) if c['balance'] is not None}
    months = OrderedDict()
    for row in rows:
        acc = row.get('to_account') or acct_of[(row.get('account'), row.get('account_type'))]['name']
        k = (acc, row['date'][:7])
        m = months.setdefault(k, {'last': row['date'], 'has_balance': False})
        m['last'] = max(m['last'], row['date'])
        if row.get('balance') is not None and not row.get('to_account'):
            m['has_balance'] = True
    given = {(g.get('account'), str(g.get('date'))[:7]): g for g in answers.get('closing_balances', [])
             if g.get('account') and g.get('date') and to_amount(g.get('balance')) is not None}
    needed, counts_written = [], 0
    cr = info.get('counts_first_empty')
    cs, cr1, cc1, cr2, _ = v9_box(book, 'CountDate')
    used = {c['row'] for c in info.get('counts', [])}
    for (acc, mon), m in months.items():
        if m['has_balance'] or (acc, mon) in have_count or not acc:
            continue
        g = given.get((acc, mon))
        if not g:
            needed.append({'account': acc, 'month': mon, 'date': m['last'],
                           'ask': f"What was the {acc} balance at the end of the statement on {m['last']}?"})
            continue
        while cr and (cr in used) and cr <= cr2:
            cr += 1
        if not cr or cr > cr2:
            needed.append({'account': acc, 'month': mon, 'date': m['last'], 'ask': 'My month-end counts is full: insert rows inside it'})
            continue
        patch.set(cs, cr, cc1, str(g['date'])[:10])
        patch.set(cs, cr, cc1 + 1, acc)
        patch.set(cs, cr, cc1 + 2, to_amount(g['balance']))
        used.add(cr)
        counts_written += 1
    return {'rows_written': len(rows), 'rows_to_sort': to_sort, 'rows_outside_year': len(skipped), 'new_words': new_words,
            'accounts_added': [a['name'] for a in added], 'start_balances_filled': opened, 'balance_conflicts': conflicts,
            'closing_balances_needed': needed, 'month_end_counts_written': counts_written,
            'accounts_not_added': sorted({a['name'] for a in acct_of.values() if a.get('new') and not a.get('row')})}


def export_v9(rows, rules, sorted_):
    print('=== Money In & Out, part 1: paste at column B of the first empty row (Date | Money in | Money out | Account | Category) ===')
    for r in rows:
        d = dt.datetime.strptime(r['date'], '%Y-%m-%d').strftime('%d/%m/%Y')
        amt = f"{r['amount']:.2f}".rstrip('0').rstrip('.')
        print('\t'.join([d, amt if r.get('direction') == 'in' else '', '' if r.get('direction') == 'in' else amt,
                         r.get('to_account') or r.get('account') or '', r['category']]))
    print('\n=== Money In & Out, part 2: paste at column H of the same rows (Note | Balance after | Reference | Source | Status). '
          'Never paste into column G (Group): it fills itself ===')
    for r in rows:
        bal = '' if r.get('balance') is None else f"{r['balance']:.2f}".rstrip('0').rstrip('.')
        print('\t'.join([r.get('note') or '', bal, '', V9_SOURCE, 'Done']))
    if rules:
        print('\n=== Setup, "Words to match in SMS": add these words to the category, pot or loan named ===')
        for ru in rules:
            print(f"{ru['category']}: {ru['keyword']}")
    opening = [b for b in sorted_.get('balances', []) if b.get('opening') and b.get('opening_date')]
    if opening:
        print('\n=== Setup, My accounts: only if "Balance on start date" is empty (Balance | Start date) ===')
        for b in opening:
            print(f"{b['account']}: {b['closing']:,.2f} | {b['opening_date']}")


# ----------------------------------------------------------------------------- v9: insights
def _wk_label(book, label, col=3, rows=800):
    for r in range(1, min(book.max_row('Workings'), rows) + 1):
        if _s(book.get('Workings', r, 2)) == label:
            return book.get('Workings', r, col)
    return None


def _wk_row(book, label, rows=800):
    for r in range(1, min(book.max_row('Workings'), rows) + 1):
        if _s(book.get('Workings', r, 2)) == label:
            return r
    return None


def v9_log(existing, cats, ef):
    """Money In & Out rows as insight rows: transfers (and early-v9 Balance check rows) left out; money back out of a pot or a
    loan drawn shown the way the insights expect (From my savings / Borrowed money)."""
    grp = {c: g for g, lst in cats.items() for c in lst}
    log = []
    for e in existing:
        cat, g = e.get('category'), grp.get(e.get('category'))
        amt = to_amount(e.get('amount'))
        if not (e.get('date') and cat and amt) or g in (None, 'Transfer'):
            continue
        if e.get('direction') == 'in':
            if g == 'Debt':
                cat = 'Borrowed money'
            elif g == 'Savings':
                cat = 'From my emergency fund' if cat == ef else 'From my savings'
            elif g != 'Income':
                continue   # money back from a shop: a refund, not income
        elif g == 'Income':
            continue
        log.append({'date': e['date'], 'category': cat, 'amount': abs(amt), 'note': e.get('note') or ''})
    return log


def _v9_plan(book, cats):
    s, r1, c1, r2, _ = v9_box(book, 'PlanGrid')
    allc = set(sum(cats.values(), []))
    budget = {}
    for r in range(r1, r2 + 1):
        n = _s(book.get(s, r, c1))
        if n not in allc:
            continue
        months = {}
        for i in range(1, 13):
            v = to_amount(book.get(s, r, c1 + 1 + i))
            if v is not None:
                months[str(i)] = v
        budget[n] = {'usual': to_amount(book.get(s, r, c1 + 1)) or 0, 'months': months}
    return budget


def insight_data_v9(book, info):
    cats = OrderedDict((g, l) for g, l in info['categories'].items() if g != 'Transfer')
    budget = _v9_plan(book, info['categories'])
    flows = defaultdict(float)   # money into (+) and out of (-) each pot or loan, from Money In & Out
    for e in info['existing']:
        a = to_amount(e.get('amount')) or 0
        flows[e['category']] += a if e['direction'] == 'out' else -a
    goals = []
    for p in info['pots']:
        if p['target']:
            saved = p['value_now'] if p['value_now'] is not None else (p['start'] or 0) + flows.get(p['name'], 0)
            goals.append({'name': p['name'], 'target': p['target'], 'saved': saved, 'date': p['by']})
    loans = []
    for l in info['loans']:
        owe = l['lender_says'] if l['lender_says'] is not None else (l['owed_start'] or 0) - flows.get(l['name'], 0)
        if owe and owe > 0:
            loans.append({'name': l['name'], 'owe': owe, 'rate': l['rate'], 'per': 'year',
                          'payment': (budget.get(l['name']) or {}).get('usual', 0)})
    bills_due = [{'name': c, 'amount': (budget.get(c) or {}).get('usual', 0), 'day': d} for c, d in info['due'].items()
                 if c in cats.get('Bills', []) + cats.get('Everyday', []) and (budget.get(c) or {}).get('usual')]
    income_expected = [{'name': c, 'amount': (budget.get(c) or {}).get('usual', 0), 'kind': ''} for c in cats.get('Income', [])
                       if (budget.get(c) or {}).get('usual')]
    essentials = to_amount(_wk_label(book, 'Must-pay a month')) or 0
    months = to_amount(_wk_label(book, 'EF target months')) or 0
    ef = {'essentials': essentials, 'target': essentials * months, 'balance': to_amount(_wk_label(book, 'Emergency fund now')) or 0,
          'category': info['ef_category']}
    month_status, not_logged = {}, {}
    top = _wk_row(book, 'Does each month add up? (by account)')
    if top:
        r = next((x for x in range(top + 1, top + 25) if _s(book.get('Workings', x, 2)) == 'Month'), None)
        if r:
            for i in range(1, 13):
                st = _s(book.get('Workings', r, 3 + i))
                if st:
                    month_status[str(i)] = st
                if st.lower().startswith('adds up'):
                    not_logged[str(i)] = 0
    step = to_amount(_wk_label(book, 'Current step'))
    fs = _wk_label(book, 'Future aim for now')
    return {'version': info['version'], 'year': info['year'], 'currency': info['currency'], 'categories': cats,
            'needs': info['needs'], 'fees_category': next((c for c in sum(cats.values(), []) if 'fee' in c.lower()), None),
            'log': v9_log(info['existing'], info['categories'], info['ef_category']), 'budget': budget,
            'income_expected': income_expected, 'bills_due': bills_due, 'emergency_fund': ef, 'goals': goals, 'loans': loans,
            'month_end_balances': {}, 'not_logged': not_logged, 'month_status': month_status,
            'ladder_step': int(step) if step else None, 'expensive_from': 0.2,
            'future_step': _rate(fs) if fs not in (None, '') else None}


# ----------------------------------------------------------------------------- moving a v7 (or v6) planner into v9
def _guess(name, options, table):
    low = str(name).lower()
    for pat, val in table:
        if re.search(pat, low):
            return val
    return options[-1]


POT_GUESS = [(r'emergenc', 'Emergency fund'), (r'sacco', 'SACCO'), (r'mmf|money market', 'Money market fund'), (r'chama', 'Chama'),
             (r'share|stock|nse', 'Shares'), (r't-?bill|bond', 'T-bills & bonds'), (r'land|plot|house|property', 'Land / property'),
             (r'pension|retire', 'Pension')]
LOAN_GUESS = [(r'fuliza|overdraft', 'Overdraft (Fuliza)'), (r'helb', 'HELB'), (r'tala|branch|zash|okash|mobile|m-?shwari|kcb m', 'Mobile loan'),
              (r'sacco', 'SACCO loan'), (r'credit card|card', 'Credit card'), (r'car|mortgage|home', 'Car or home loan'),
              (r'family|friend', 'Family & friends'), (r'bank', 'Bank loan')]


def read_old_planner(book):
    """Everything a v7 (or v6) planner holds that the v9 planner has a place for."""
    ver = planner_version(book)
    if ver not in ('FNSOKO-PLANNER-v7', 'FNSOKO-PLANNER-v6'):
        fail('VERSION', f'The old planner is {ver or "not a Fnsoko planner"}. Moving across works from a v7 or v6 planner.')
    L = layout(ver)
    g = lambda sh, ref: book.get(sh, *_ref_box(ref)[:2])
    cats = OrderedDict((grp, [_s(g('Setup', f'{c}{r}')) for r in L['setup_rows'] if _s(g('Setup', f'{c}{r}'))])
                       for grp, c in L['setup_cols'].items())
    needs = {}
    for r, nc, tc in L['needwant']:
        n = _s(g('Setup', f'{nc}{r}'))
        if n:
            needs[n] = 'Want' if _s(g('Setup', f'{tc}{r}')).lower().startswith('want') else 'Need'
    rules = defaultdict(list)
    for r in range(12, 312):
        k, c = _s(g('My Rules', f'B{r}')), _s(g('My Rules', f'C{r}'))
        if k and c:
            rules[c].append(k.upper())
    log = []
    for r in range(10, min(L['log_last'], book.max_row('Money Log')) + 1):
        d, c, a = to_date(g('Money Log', f'B{r}')), _s(g('Money Log', f'C{r}')), to_amount(g('Money Log', f'D{r}'))
        if d and c and a:
            log.append({'date': d.strftime('%Y-%m-%d'), 'category': c, 'amount': abs(a), 'note': _s(g('Money Log', f'E{r}')),
                        'added_by': _s(g('Money Log', f'F{r}'))})
    budget = {}
    for top in L['budget_tops']:
        for r in range(top, top + L['budget_size']):
            n = _s(g('My Budget', f'B{r}'))
            if not n or n.startswith('⚠️'):
                continue
            budget[n] = {'usual': to_amount(g('My Budget', f'C{r}')),
                         'months': {i: to_amount(g('My Budget', f'{col}{r}')) for i, col in enumerate('DEFGHIJKLMNO', start=1)
                                    if to_amount(g('My Budget', f'{col}{r}')) is not None}}
    accounts = []
    for r in range(16, 24):
        n = _s(g('Month-End Check', f'B{r}'))
        if n:
            accounts.append({'name': n, 'type': _s(g('Month-End Check', f'C{r}')), 'start': to_amount(g('Month-End Check', f'D{r}'))})
    due = {}
    for r in L['profile_mustpay']:
        n, d = _s(g('My Money Profile', f'B{r}')), to_amount(g('My Money Profile', f'D{r}'))
        if n and d and 1 <= d <= 31:
            due[n] = int(d)
    sav_rows = range(157, 169) if ver.endswith('v7') else range(92, 104)
    ef_row = 156 if ver.endswith('v7') else 91
    saved = {}
    for r in list(sav_rows):
        n = _s(g('My Money Profile', f'B{r}'))
        if n:
            by = to_date(g('My Money Profile', f'E{r}'))
            saved[n] = {'have': to_amount(g('My Money Profile', f'C{r}')), 'target': to_amount(g('My Money Profile', f'D{r}')),
                        'by': by.strftime('%Y-%m-%d') if by else None}
    ef_cat = _s(g('My Emergency Fund', 'H11')) or 'Emergency fund'
    saved.setdefault(ef_cat, {'have': to_amount(g('My Money Profile', f'C{ef_row}')), 'target': None, 'by': None})
    loans = {}
    for r in range(17, 25):
        n = _s(g('My Loans', f'C{r}'))
        if n:
            rate = _rate(g('My Loans', f'G{r}'))
            if 'month' in _s(g('My Loans', f'H{r}')).lower():
                rate *= 12
            loans[n] = {'owe': to_amount(g('My Loans', f'F{r}')), 'rate': rate}
    yr = to_amount(g('Setup', 'C6'))
    return {'version': ver, 'year': int(yr) if yr else None, 'currency': _s(g('Setup', 'C7')), 'categories': cats,
            'needs': needs, 'rules': rules, 'log': log, 'budget': budget, 'accounts': accounts, 'due': due,
            'saved': saved, 'ef_category': ef_cat, 'loans': loans}


def _plan_sections(book):
    """My Plan's five lists (Income, Bills, Everyday, Savings, Loans): the rows under each 'Category | Usual month' header."""
    s, r1, c1, r2, _ = v9_box(book, 'PlanGrid')
    secs, r = [], 1
    last = max(r2, book.max_row(s))
    while r <= last:
        if _s(book.get(s, r, c1)) == 'Category' and _s(book.get(s, r, c1 + 1)) == 'Usual month':
            rows = []
            r += 1
            while r <= last and not _s(book.get(s, r, c1)).startswith(('↑', '⚠️')) and \
                    not (_s(book.get(s, r, c1)) == 'Category' and _s(book.get(s, r, c1 + 1)) == 'Usual month') and r <= r2:
                rows.append(r)
                r += 1
            secs.append(rows)
            continue
        r += 1
    return s, c1, secs[:5]


def migrate(old, new_book, new_info):
    """Patch for the new planner + a report. The new planner's sample rows are replaced."""
    p, report = Patch(), {'not_moved': [], 'check': []}
    if old['year']:
        s, r, c, _, _ = v9_box(new_book, 'SetupYear')
        p.set(s, r, c, old['year'])
    if old['currency']:
        p.set('Setup', 7, 3, old['currency'])
    # accounts
    s, r1, c1, r2, _ = v9_box(new_book, 'SetupAccounts')
    accs = old['accounts'] or [{'name': 'M-Pesa', 'type': 'M-Pesa', 'start': None}]
    start = f"{old['year']}-01-01" if old['year'] else None
    for i, r in enumerate(range(r1, r2 + 1)):
        a = accs[i] if i < len(accs) else None
        vals = [a['name'], V9_ACCOUNT_TYPES.get(a['type'], 'Bank' if 'bank' in a['type'].lower() else 'Mobile money'),
                a['start'], start if a['start'] is not None else None] if a else [None] * 4
        for j, v in enumerate(vals):
            p.set(s, r, c1 + j, v)
    if len(accs) > r2 - r1 + 1:
        report['not_moved'].append(f'{len(accs) - (r2 - r1 + 1)} accounts (the list is full)')
    main_acc = next((a['name'] for a in accs if a['type'] == 'M-Pesa'), accs[0]['name'])
    cash_acc = next((a['name'] for a in accs if a['type'] == 'Cash' or a['name'].lower() == 'cash'), None)
    words = old['rules']
    transfer_cat = 'Move between my accounts'
    tw = sorted(set(words.get('Transfer between my accounts', []) + words.get('Cash withdrawal', [])))
    # categories
    s, r1, c1, r2, _ = v9_box(new_book, 'SetupCategories')
    rows = []
    for grp in ('Income', 'Bills', 'Everyday'):
        for n in old['categories'].get(grp, []):
            rows.append([n, grp, '–' if grp == 'Income' else old['needs'].get(n, 'Need' if grp == 'Bills' else 'Want'),
                         old['due'].get(n), ', '.join(words.get(n, []))])
    rows += [[transfer_cat, 'Transfer', '–', None, ', '.join(tw)]]
    for i, r in enumerate(range(r1, r2 + 1)):
        for j, v in enumerate(rows[i] if i < len(rows) else [None] * 5):
            p.set(s, r, c1 + j, v)
    if len(rows) > r2 - r1 + 1:
        report['not_moved'].append('categories: ' + ', '.join(x[0] for x in rows[r2 - r1 + 1:]) + ' (the list is full: insert rows inside it, then run this again)')
    # pots
    s, r1, c1, r2, _ = v9_box(new_book, 'SetupPots')
    pots = old['categories'].get('Savings', [])
    for i, r in enumerate(range(r1, r2 + 1)):
        n = pots[i] if i < len(pots) else None
        if n:
            sv = old['saved'].get(n) or {}
            typ = 'Emergency fund' if n == old['ef_category'] else _guess(n, V9_POT_TYPES, POT_GUESS[1:])
            vals = [n, typ, sv.get('have'), sv.get('target'), sv.get('by'), None, None, ', '.join(words.get(n, [])), 'No']
            if sv.get('have') is None:
                report['check'].append(f'{n}: no starting balance in the old Profile, so Balance on start date is empty')
        else:
            vals = [None] * 9
        for j, v in enumerate(vals):
            p.set(s, r, c1 + j, v)
    if len(pots) > r2 - r1 + 1:
        report['not_moved'].append('savings pots: ' + ', '.join(pots[r2 - r1 + 1:]))
    # loans: v9 counts repayments from the start date, so "owed on start date" = owed today + what the old log repaid
    s, r1, c1, r2, _ = v9_box(new_book, 'SetupLoans')
    ln = old['categories'].get('Debt', [])
    fuliza = next((n for n in ln if re.search(r'fuliza|overdraft', n, re.I)), None)
    repaid = defaultdict(float)   # repaid minus borrowed this year, per loan
    for e in old['log']:
        repaid[e['category']] += e['amount']
        if e['category'] == 'Borrowed money' and fuliza and re.search(r'fuliza|overdraft', e['note'], re.I):
            repaid[fuliza] -= e['amount']
    for i, r in enumerate(range(r1, r2 + 1)):
        n = ln[i] if i < len(ln) else None
        if n:
            lo = old['loans'].get(n) or {}
            owe = lo.get('owe')
            owed_start = (owe or 0) + repaid.get(n, 0) if owe is not None else None
            w = words.get(n, []) + (words.get('Borrowed money', []) if n == fuliza else [])
            rate = round(lo['rate'], 4) if lo.get('rate') is not None else None
            vals = [n, _guess(n, V9_LOAN_TYPES, LOAN_GUESS), owed_start, rate, None, None, ', '.join(sorted(set(w)))]
            report['check'].append(f'{n}: owed on start date set to {owed_start:,.0f} (owed today, plus what the old log repaid this year, '
                                   'less what it borrowed). '
                                   'Check it against the lender' if owed_start is not None else f'{n}: no amount owed in the old planner')
        else:
            vals = [None] * 7
        for j, v in enumerate(vals):
            p.set(s, r, c1 + j, v)
    if len(ln) > r2 - r1 + 1:
        report['not_moved'].append('loans: ' + ', '.join(ln[r2 - r1 + 1:]))
    # My Plan: names and amounts; a month is written only where it differs from the usual
    ps, pc, secs = _plan_sections(new_book)
    lists = [old['categories'].get('Income', []), old['categories'].get('Bills', []), old['categories'].get('Everyday', []), pots, ln]
    for sec, names in zip(secs, lists):
        for i, r in enumerate(sec):
            n = names[i] if i < len(names) else None
            b = old['budget'].get(n) or {}
            usual = b.get('usual')
            vals = [n, usual] + [(b.get('months') or {}).get(m) if (b.get('months') or {}).get(m) not in (None, usual) else None
                                  for m in range(1, 13)] if n else [None] * 14
            for j, v in enumerate(vals):
                p.set(ps, r, pc + j, v)
        if len(names) > len(sec):
            report['not_moved'].append('My Plan rows: ' + ', '.join(names[len(sec):]))
    # Money In & Out (the old Money Log had no accounts: rows go to the main account unless the category says otherwise)
    grp = {c: g for g, lst in old['categories'].items() for c in lst}
    r = V9_MONEY_FIRST
    out_rows, to_sort = [], 0
    for e in sorted(old['log'], key=lambda x: x['date']):
        c, g = e['category'], grp.get(e['category'])
        src = 'SMS' if e['added_by'] == 'SMS' else 'Me'
        base = {'date': e['date'], 'amount': e['amount'], 'note': e['note'], 'account': main_acc, 'source': src}
        if g == 'Income':
            out_rows.append(dict(base, dir='in', cat=c))
        elif g in ('Bills', 'Everyday', 'Savings', 'Debt'):
            out_rows.append(dict(base, dir='out', cat=c))
        elif c == 'Cash withdrawal':
            out_rows.append(dict(base, dir='out', cat=transfer_cat))
            out_rows.append(dict(base, dir='in', cat=transfer_cat, account=cash_acc) if cash_acc else
                            dict(base, dir='in', cat='', note=(e['note'] + ' (cash: which account?)').strip()))
        elif c == 'Transfer between my accounts':
            out_rows.append(dict(base, dir='out', cat='', note=(e['note'] + ' (move: from which account to which?)').strip()))
        elif c == 'From my emergency fund':
            out_rows.append(dict(base, dir='in', cat=old['ef_category'] if old['ef_category'] in pots else ''))
        elif c == 'Borrowed money':
            is_f = fuliza and re.search(r'fuliza|overdraft', e['note'], re.I)
            out_rows.append(dict(base, dir='in', cat=fuliza if is_f else ''))
        else:   # From my savings, Miscellaneous or a removed category: the person picks
            out_rows.append(dict(base, dir='in' if c == 'From my savings' else 'out', cat='',
                                 note=(e['note'] + f' (was: {c})').strip()))
    have = new_book.max_row(V9_MONEY)
    for x in out_rows:
        status = 'Done' if x['cat'] and x['account'] else 'To sort'
        to_sort += status == 'To sort'
        for col, v in ((2, x['date']), (3, x['amount'] if x['dir'] == 'in' else None), (4, x['amount'] if x['dir'] == 'out' else None),
                       (5, x['account']), (6, x['cat'] or None), (8, x['note']), (9, None), (10, None), (11, x['source']), (12, status)):
            p.set(V9_MONEY, r, col, v)
        r += 1
    for rr in range(r, max(have, V9_MONEY_FIRST) + 1):   # clear the sample rows below
        if any(new_book.get(V9_MONEY, rr, c) not in (None, '') for c in (2, 3, 4, 5, 6, 8, 9, 10, 11, 12)):
            for c in (2, 3, 4, 5, 6, 8, 9, 10, 11, 12):
                p.set(V9_MONEY, rr, c, None)
    if any(a['type'] == 'Bank' for a in accs):
        report['check'].append(f'Every old row went to {main_acc}, because the old planner had no account column. Bank rows '
                               'will show as not adding up until their account is changed, or until a bank statement is imported.')
    report.update({'money_rows': len(out_rows), 'to_sort': to_sort, 'categories': len(rows), 'pots': len(pots), 'loans': len(ln),
                   'accounts': len(accs)})
    return p, report


def cmd_migrate(a):
    old_book, _ = open_book(a.old, data_only=True)
    old = read_old_planner(old_book)
    new_book, new_wb = open_book(a.new)
    ver = planner_version(new_book)
    if not is_v9(ver) or ver not in SUPPORTED_VERSIONS:
        fail('VERSION', f'The new planner is {ver or "not a Fnsoko planner"}. Move into a {CURRENT_VERSION} copy.')
    info = planner_info_v9(new_book, ver)
    patch, report = migrate(old, new_book, info)
    if new_wb is not None:
        if os.path.abspath(a.out) == os.path.abspath(a.new) and not a.in_place:
            fail('OVERWRITE', 'Refusing to overwrite the new planner. Pass --in-place if the person agreed.')
        patch.apply(new_wb)
        new_wb.save(a.out)
    else:
        json.dump({'writes': patch.writes(), 'value_input_option': 'USER_ENTERED'}, open(a.out, 'w'), indent=1, ensure_ascii=False,
                  default=str)
    print(json.dumps(dict(report, ok=True, saved=a.out, old_version=old['version'], new_version=ver), ensure_ascii=False, default=str))


# ----------------------------------------------------------------------------- insights
# One command, many angles on the same data: leaks, pace, what-ifs, cash crunch, payday patterns,
# health check, letter facts and investing readiness. Input = a planner .xlsx, or a JSON file Claude
# builds from Google Sheets reads (shape in references/insights.md). Output = facts as JSON; Claude
# writes the words. Every figure here is from the person's own log, so label it with `coverage`.

INSIGHT_SPECIAL_IN = ('From my emergency fund', 'From my savings', 'Borrowed money')
SMALL_SPEND_MAX = 1500      # a "small" spend, in their currency
SMALL_SPEND_MIN_COUNT = 4   # this many in a month makes it worth showing
PAYDAY_WINDOW = 5           # days from payday counted as "right after payday"


def _month_key(d):
    return f'{d.year:04d}-{d.month:02d}'


def _days_in_month(y, m):
    nxt = dt.date(y + (m == 12), m % 12 + 1, 1)
    return (nxt - dt.timedelta(days=1)).day


def _note_key(note, cat):
    words = re.findall(r'[a-z]+', str(note or '').lower())
    words = [w for w in words if w not in ('to', 'from', 'the', 'paid', 'payment', 'pay', 'for', 'mpesa', 'm', 'pesa')]
    return ' '.join(words[:3]) or str(cat).lower()


def _r(x):
    return None if x is None else round(float(x), 2)


def _p(x):
    return None if x is None else round(float(x), 3)


def insight_data_from_planner(path):
    """Read everything the insights need from a downloaded planner (.xlsx with cached values)."""
    info, _ = planner_info(path)
    if info.get('v9'):
        book, _ = open_book(path, data_only=True)
        return insight_data_v9(book, planner_info_v9(book, info['version']))
    wb = load_planner(path, data_only=True)
    ver = info['version']
    L = layout(ver)
    su, ml = wb['Setup'], wb['Money Log']
    needs = {}
    for r, nc, tc in L['needwant']:
        n, t = su[f'{nc}{r}'].value, su[f'{tc}{r}'].value
        if n and str(n).strip():
            needs[str(n).strip()] = str(t or 'Need').strip()
    log = []
    for r in range(10, L['log_last'] + 1):
        d, c, a, n = to_date(ml[f'B{r}'].value), ml[f'C{r}'].value, to_amount(ml[f'D{r}'].value), ml[f'E{r}'].value
        if d and c and a:
            log.append({'date': d.strftime('%Y-%m-%d'), 'category': str(c).strip(), 'amount': abs(a), 'note': n or ''})
    bu = wb['My Budget']
    budget = {}
    for top in L['budget_tops']:
        for r in range(top, top + L['budget_size']):
            n = bu[f'B{r}'].value
            if not n or str(n).startswith('⚠️'):
                continue
            months = {}
            for i, col in enumerate('DEFGHIJKLMNO', start=1):
                v = to_amount(bu[f'{col}{r}'].value)
                if v is not None:
                    months[str(i)] = v
            budget[str(n).strip()] = {'usual': to_amount(bu[f'C{r}'].value) or 0, 'months': months}
    pr = wb['My Money Profile']
    inc_rows, bill_rows = L['profile_income'], L['profile_mustpay']
    income_expected = [{'name': pr[f'B{r}'].value, 'amount': to_amount(pr[f'D{r}'].value) or 0, 'kind': pr[f'C{r}'].value}
                       for r in inc_rows if pr[f'B{r}'].value and not str(pr[f'B{r}'].value).startswith('⚠️')
                       and to_amount(pr[f'D{r}'].value)]
    bills_due = []
    for r in bill_rows:
        n, a, day = pr[f'B{r}'].value, to_amount(pr[f'C{r}'].value), to_amount(pr[f'D{r}'].value)
        if n and a and not str(n).startswith('⚠️'):
            bills_due.append({'name': n, 'amount': a, 'day': int(day) if day and 1 <= day <= 31 else None})
    wk = wb['Workings']
    ef = {'essentials': to_amount(wk['C214'].value) or 0, 'target': to_amount(wk['C215'].value) or 0,
          'balance': to_amount(wk['C218'].value) or 0, 'category': info['ef_category']}
    goals = []
    for r in range(252, 264):
        n = wk[f'B{r}'].value
        if n:
            dd = to_date(wk[f'D{r}'].value)
            goals.append({'name': n, 'target': to_amount(wk[f'G{r}'].value) or 0, 'saved': to_amount(wk[f'H{r}'].value) or 0,
                          'date': dd.strftime('%Y-%m-%d') if dd else None})
    lo = wb['My Loans']
    loans = []
    for r in range(17, 25):
        n, owe = lo[f'C{r}'].value, to_amount(lo[f'F{r}'].value)
        if n and owe:
            loans.append({'name': n, 'owe': owe, 'rate': to_amount(lo[f'G{r}'].value) or 0,
                          'per': 'month' if str(lo[f'H{r}'].value or '').startswith('per month') else 'year',
                          'payment': to_amount(lo[f'I{r}'].value) or 0})
    me = wb['Month-End Check']
    balances = {}
    for i, col in enumerate('EFGHIJKLMNOP', start=1):
        tot = [to_amount(me[f'{col}{r}'].value) for r in range(16, 24)]
        tot = [x for x in tot if x is not None]
        if tot:
            balances[str(i)] = sum(tot)
    not_logged = {str(i): to_amount(me[f'I{r}'].value) for i, r in enumerate(range(31, 43), start=1)
                  if to_amount(me[f'I{r}'].value) is not None}
    step = wk['C196'].value
    fee_cat = next((c for c in sum(info['categories'].values(), []) if 'fee' in c.lower()), None)
    return {'version': ver, 'year': info['year'], 'currency': info['currency'], 'categories': info['categories'],
            'needs': needs, 'fees_category': fee_cat, 'log': log, 'budget': budget,
            'income_expected': income_expected, 'bills_due': bills_due, 'emergency_fund': ef, 'goals': goals,
            'loans': loans, 'month_end_balances': balances, 'not_logged': not_logged,
            'ladder_step': int(step) if isinstance(step, (int, float)) else None,
            'expensive_from': to_amount(wb['My Money Ladder']['G30'].value) or 0.2,
            'future_step': _future_step_cell(wk),
            **_extra_from_workbook(wb)}


def _future_step_cell(wk):
    """The person's Future step for now (Workings AG172, planners from 14 Nov 2026). None on older copies."""
    v = wk['AG172'].value
    return float(v) if isinstance(v, (int, float)) and 0 < v < 1 else None


def _cell(ws, ref):
    v = ws[ref].value
    if isinstance(v, (dt.date, dt.datetime)):
        return v.strftime('%Y-%m-%d')
    return v


def _extra_from_workbook(wb):
    """Planner figures the extra dashboards use (debt plan, goal status, fund pace, net worth, future)."""
    need = ('Workings', 'My Loans', 'My Emergency Fund', 'My Future')
    if any(n not in wb.sheetnames for n in need):
        return {}  # not a full planner: the extra dashboard tabs just show what to fill in
    wk, lo, ef, fu = (wb[n] for n in need)
    goal_status = [{'name': wk[f'B{r}'].value, 'horizon': wk[f'F{r}'].value, 'per_month': _cell(wk, f'L{r}'),
                    'months_left': _cell(wk, f'K{r}'), 'status': wk[f'M{r}'].value} for r in range(252, 264) if wk[f'B{r}'].value]
    return {
        'loan_plan': {'start': _cell(lo, 'H9'), 'extra': _cell(lo, 'H10'), 'method': lo['H11'].value,
                      'total_owed': _cell(wk, 'C296'), 'months': _cell(wk, 'C298'), 'debt_free_by': _cell(wk, 'C299'),
                      'interest_plan': _cell(wk, 'C300'), 'debt_free_by_min': _cell(wk, 'C301'), 'interest_min': _cell(wk, 'C302'),
                      'interest_saved': _cell(wk, 'C303'), 'months_sooner': _cell(wk, 'C304'),
                      'pay_this_month': [{'name': wk[f'C{r}'].value, 'pay': _cell(wk, f'O{r}')} for r in range(287, 295) if to_amount(wk[f'D{r}'].value)]},
        'goal_status': goal_status,
        'fund_plan': {'months_target': _cell(ef, 'H8'), 'months_to_target': _cell(wk, 'C225'), 'target_date': _cell(wk, 'C226'),
                      'avg_per_month': _cell(wk, 'C224')},
        'net_worth': {'own': [_cell(wk, f'{c}134') for c in 'DEFGHIJKLMNO'], 'owe': [_cell(wk, f'{c}135') for c in 'DEFGHIJKLMNO'],
                      'net': [_cell(wk, f'{c}136') for c in 'DEFGHIJKLMNO'], 'typed': [_cell(wk, f'{c}137') for c in 'DEFGHIJKLMNO'],
                      'by_type': [[wk[f'B{r}'].value, _cell(wk, f'C{r}')] for r in range(150, 160)],
                      'change_since_first': _cell(wk, 'C147'), 'first_month_name': wk['C148'].value},
        'future': {'age': _cell(fu, 'C6'), 'stop_age': _cell(fu, 'C7'), 'income_wanted': _cell(fu, 'C8'), 'saved': _cell(fu, 'C9'),
                   'monthly': _cell(fu, 'C10'), 'return': _cell(fu, 'C11'), 'inflation': _cell(fu, 'C12'), 'spend_rate': _cell(fu, 'C13')},
    }


def _kind(cat, data):
    for g, lst in data['categories'].items():
        if cat in lst:
            return g
    return 'Special' if cat in SPECIALS else None


def _needwant(cat, kind, data):
    if kind in ('Savings',):
        return 'Future'
    if kind == 'Debt':
        return 'Need'
    if kind in ('Bills', 'Everyday'):
        return 'Want' if data.get('needs', {}).get(cat, 'Need').lower().startswith('want') else 'Need'
    return None


def _month_totals(rows, data):
    t = defaultdict(float)
    for x in rows:
        k = _kind(x['category'], data)
        if k == 'Income':
            t['in'] += x['amount']
        elif k in ('Bills', 'Everyday', 'Savings', 'Debt'):
            t[k] += x['amount']
            t[_needwant(x['category'], k, data)] += x['amount']
        if x['category'] == data.get('fees_category'):
            t['fees'] += x['amount']
        if x['category'] == 'Borrowed money':
            t['borrowed'] += x['amount']
            t['borrow_count'] += 1
    t['spending'] = t['Bills'] + t['Everyday']
    t['out'] = t['spending'] + t['Savings'] + t['Debt']
    return t


def _budget_for(cat, month_no, data):
    b = data.get('budget', {}).get(cat)
    if not b:
        return 0
    if isinstance(b, (int, float)):
        return float(b)
    return float(b.get('months', {}).get(str(month_no), b.get('usual', 0)) or 0)


def _months_to(target_left, monthly):
    if target_left <= 0:
        return 0
    if monthly <= 0:
        return None
    return int(-(-target_left // monthly))


def _payoff(loans, extra=0.0, cap=360):
    """Avalanche payoff (highest monthly rate first). Returns (months, total interest) or (None, None)."""
    ls = [{'owe': float(l['owe']), 'r': (l['rate'] if l.get('per') == 'month' else l['rate'] / 12), 'min': float(l.get('payment') or 0)}
          for l in loans if l.get('owe')]
    if not ls:
        return 0, 0.0
    budget = sum(l['min'] for l in ls) + extra
    interest = 0.0
    for m in range(1, cap + 1):
        for l in ls:
            if l['owe'] > 0:
                i = l['owe'] * l['r']
                interest += i
                l['owe'] += i
        left = budget
        for l in ls:
            p = min(l['min'], l['owe'], left)
            l['owe'] -= p
            left -= p
        for l in sorted(ls, key=lambda z: -z['r']):
            p = min(l['owe'], left)
            l['owe'] -= p
            left -= p
        if all(l['owe'] <= 0.005 for l in ls):
            return m, interest
    return None, None


def _rate(v):
    """'7.5%', 7.5 or 0.075 -> 0.075. Sheets reads come back as formatted text."""
    if v is None or v == '':
        return 0.0
    pct = isinstance(v, str) and '%' in v
    x = to_amount(v) or 0.0
    return x / 100 if pct or x > 1 else x


def _v9_rows_from_data(data):
    """data.json built from a v9 planner: log rows with direction (or Money in / Money out)."""
    rows = []
    for x in data.get('log', []):
        inn, out = to_amount(x.get('in')), to_amount(x.get('out'))
        d = x.get('direction') or ('in' if inn else 'out')
        rows.append({'date': (to_date(x.get('date')) or dt.datetime(1900, 1, 1)).strftime('%Y-%m-%d') if x.get('date') else None,
                     'category': _s(x.get('category')), 'amount': to_amount(x.get('amount')) or inn or out,
                     'direction': d, 'note': x.get('note') or ''})
    return v9_log(rows, data.get('categories') or {}, (data.get('emergency_fund') or {}).get('category'))


def _clean_data(data):
    """Accept Google Sheets' formatted text ('40,699', '7.5%', 'per month', '1') as well as plain numbers."""
    d = dict(data)
    num = lambda v: to_amount(v) or 0.0
    d['loans'] = [dict(l, owe=num(l.get('owe')), payment=num(l.get('payment')), rate=_rate(l.get('rate')),
                       per='month' if 'month' in str(l.get('per', '')).lower() else 'year')
                  for l in data.get('loans', []) if num(l.get('owe'))]
    d['goals'] = [dict(g, target=num(g.get('target')), saved=num(g.get('saved'))) for g in data.get('goals', []) if g.get('name')]
    ef = dict(data.get('emergency_fund') or {})
    for k in ('essentials', 'target', 'balance'):
        if k in ef:
            ef[k] = num(ef[k])
    d['emergency_fund'] = ef
    d['bills_due'] = [dict(b, amount=num(b.get('amount')), day=int(num(b.get('day'))) if num(b.get('day')) else None)
                      for b in data.get('bills_due', []) if b.get('name') and num(b.get('amount'))]
    for k in ('month_end_balances', 'not_logged'):
        d[k] = {str(m): to_amount(v) for m, v in (data.get(k) or {}).items() if to_amount(v) is not None}
    st = to_amount(data.get('ladder_step'))
    d['ladder_step'] = int(st) if st else None
    d['expensive_from'] = _rate(data.get('expensive_from')) or 0.2
    fs = data.get('future_step')
    d['future_step'] = (_rate(fs) or None) if fs not in (None, '') else None
    bud = {}
    for c, v in (data.get('budget') or {}).items():
        if isinstance(v, dict):
            bud[c] = {'usual': num(v.get('usual')), 'months': {str(m): num(x) for m, x in (v.get('months') or {}).items()}}
        else:
            bud[c] = num(v)
    d['budget'] = bud
    return d


def compute_insights(data, month=None, today=None, whatifs=()):
    today = today or dt.date.today()
    if any(('direction' in x or 'in' in x or 'out' in x) for x in data.get('log', [])):
        data = dict(data, log=_v9_rows_from_data(data))
    data = _clean_data(data)
    log = []
    for x in data.get('log', []):
        d = to_date(x.get('date'))
        a = to_amount(x.get('amount'))
        if d and a and x.get('category'):
            log.append({'date': d.date(), 'category': str(x['category']).strip(), 'amount': abs(a), 'note': x.get('note') or ''})
    if not log:
        return {'ok': False, 'message': 'The Money Log is empty, so there is nothing to look at yet. Log a week first.'}
    months = sorted({_month_key(x['date']) for x in log})
    month = month or (_month_key(today) if _month_key(today) in months else months[-1])
    y, mo = map(int, month.split('-'))
    by_month = defaultdict(list)
    for x in log:
        by_month[_month_key(x['date'])].append(x)
    rows = by_month.get(month, [])
    tot = _month_totals(rows, data)
    dim = _days_in_month(y, mo)
    in_progress = (today.year, today.month) == (y, mo)
    day = today.day if in_progress else dim
    prev = [m for m in months if m < month][-3:]
    cur = data.get('currency') or ''
    out = {'ok': True, 'month': month, 'currency': cur, 'in_progress': in_progress, 'day_of_month': day, 'days_in_month': dim,
           'totals': {k: _r(tot[k]) for k in ('in', 'out', 'spending', 'Need', 'Want', 'Future', 'Debt', 'fees')}}
    wk_start = today - dt.timedelta(days=6)
    wk = _month_totals([x for x in log if wk_start <= x['date'] <= today], data)
    seen, dups = defaultdict(int), []
    for x in log:
        if (today - x['date']).days <= 35:
            seen[(x['date'], x['category'], x['amount'])] += 1
    dups = [{'date': d.isoformat(), 'category': c, 'amount': _r(a), 'times': n} for (d, c, a), n in seen.items() if n > 1]
    out['log_checks'] = {'possible_duplicates': dups[:5]}
    out['week'] = {'from': wk_start.isoformat(), 'to': today.isoformat(), 'rows': sum(1 for x in log if wk_start <= x['date'] <= today),
                   **{k: _r(wk[k]) for k in ('in', 'out', 'spending', 'fees', 'borrowed')}}

    # coverage: how much of the month the log explains
    nl = (data.get('not_logged') or {}).get(str(mo))
    if nl is not None and tot['out'] > 0:
        out['coverage'] = {'not_logged': _r(nl), 'share_logged': _r(max(0.0, min(1.0, tot['out'] / (tot['out'] + max(0.0, nl))))),
                           'label': 'VERIFIED' if abs(nl) < 1 else 'PROVISIONAL'}
    elif str((data.get('month_status') or {}).get(str(mo), '')).lower().startswith('something'):
        out['coverage'] = {'label': 'PROVISIONAL', 'note': "The planner's month check says something is missing: an account's balance "
                                                           "doesn't match what's recorded (a fee, cash, or a small send)."}
    else:
        out['coverage'] = {'label': 'ESTIMATED', 'note': 'No Month-End Check balances for this month, so we can only see what was logged.'}

    # 1. leaks
    spend_rows = [x for x in rows if _kind(x['category'], data) in ('Bills', 'Everyday') and x['category'] != data.get('fees_category')]
    groups = defaultdict(list)
    for x in spend_rows:
        groups[(x['category'], _note_key(x['note'], x['category']))].append(x['amount'])
    small = sorted([{'category': c, 'what': k, 'times': len(v), 'total': _r(sum(v)), 'yearly_at_this_pace': _r(sum(v) * 12)}
                                    for (c, k), v in groups.items()
                    if _needwant(c, _kind(c, data), data) == 'Want' and len(v) >= SMALL_SPEND_MIN_COUNT and sorted(v)[len(v) // 2] <= SMALL_SPEND_MAX],
                   key=lambda z: -z['total'])[:5]
    hist = defaultdict(lambda: defaultdict(list))
    for m in prev + [month]:
        for x in by_month.get(m, []):
            if _kind(x['category'], data) in ('Bills', 'Everyday'):
                hist[(x['category'], _note_key(x['note'], x['category']))][m].append(x['amount'])
    subs = []
    for (c, k), per in hist.items():
        ms = [m for m, v in per.items() if len(v) == 1]
        if len(ms) >= 2:
            amts = [per[m][0] for m in ms]
            if max(amts) <= min(amts) * 1.1:
                subs.append({'category': c, 'what': k, 'need_or_want': _needwant(c, _kind(c, data), data), 'monthly': _r(sum(amts) / len(amts)), 'yearly': _r(sum(amts) / len(amts) * 12),
                             'months_seen': len(ms)})
    subs.sort(key=lambda z: (z['need_or_want'] != 'Want', -z['monthly']))
    pricey = []
    for l in data.get('loans', []):
        if not l.get('rate'):
            continue
        monthly = l['rate'] if l.get('per') == 'month' else l['rate'] / 12
        pricey.append({'loan': l['name'], 'rate_as_given': l['rate'], 'per': l.get('per', 'year'),
                       'yearly_simple': _r(monthly * 12), 'yearly_compounded': _r((1 + monthly) ** 12 - 1),
                       'interest_this_month': _r(l['owe'] * monthly), 'expensive': monthly * 12 >= (data.get('expensive_from') or 0.2)})
    out['leaks'] = {
        'fees': {'total': _r(tot['fees']), 'share_of_spending': _p(tot['fees'] / tot['spending']) if tot['spending'] else None,
                 'category': data.get('fees_category')},
        'borrowing': {'times': int(tot['borrow_count']), 'borrowed': _r(tot['borrowed'])},
        'loan_costs': sorted(pricey, key=lambda z: -z['yearly_simple']),
        'small_repeats': small, 'repeating_payments': subs[:8]}

    # 2. pace forecast (or plan vs actual for a finished month)
    cats, counts = defaultdict(float), defaultdict(int)
    for x in rows:
        if _kind(x['category'], data) in ('Bills', 'Everyday'):
            cats[x['category']] += x['amount']
            counts[x['category']] += 1
    pace = []
    allcats = set(cats) | {c for c in (data.get('budget') or {}) if _kind(c, data) in ('Bills', 'Everyday')}
    for c in allcats:
        spent, plan = cats.get(c, 0.0), _budget_for(c, mo, data)
        # Bills and anything paid once so far are one-off payments: don't stretch them over the month.
        if not in_progress:
            proj = spent
        elif _kind(c, data) == 'Bills' or counts.get(c, 0) <= 1:
            proj = max(spent, plan)
        else:
            # Rest of the month = what they usually spend after this day (last 3 months); no history = straight line.
            rest = [sum(x['amount'] for x in by_month[m] if x['category'] == c and x['date'].day > day) for m in prev]
            proj = spent + sum(rest) / len(rest) if rest else spent * dim / day
        if plan or spent:
            pace.append({'category': c, 'spent': _r(spent), 'plan': _r(plan), 'heading_for': _r(proj),
                         'over_by': _r(proj - plan) if plan and proj > plan * 1.1 and (not in_progress or day >= 7) else None,
                         'unplanned': not plan and spent > 0})
    plan_total = sum(_budget_for(c, mo, data) for c in allcats)
    # a plan far from what they really pay (a typo, or a figure that changed) makes every comparison wrong
    plan_off = []
    for c in allcats:
        plan = _budget_for(c, mo, data)
        got = [sum(x['amount'] for x in by_month[m] if x['category'] == c) for m in prev]
        got = [g for g in got if g]
        if plan and len(got) >= 2:
            avg = sum(got) / len(got)
            if abs(avg - plan) > 0.5 * max(plan, avg):
                plan_off.append({'category': c, 'plan': _r(plan), 'usual_logged': _r(avg)})
    out['pace'] = {'share_of_month_gone': _p(day / dim), 'share_of_plan_spent': _p(tot['spending'] / plan_total) if plan_total else None,
                   'too_early': in_progress and day < 7, 'plan_looks_off': plan_off,
                   'all': sorted(pace, key=lambda z: -(z['plan'] or z['spent'])),
                   'heading_over': sorted([p for p in pace if p['over_by']], key=lambda z: -z['over_by'])[:5],
                   'unplanned': sorted([p for p in pace if p['unplanned']], key=lambda z: -z['spent'])[:5],
                   'under_plan': sorted([p for p in pace if p['plan'] and p['heading_for'] < p['plan'] * 0.9], key=lambda z: z['heading_for'] - z['plan'])[:3]}

    # 3. what-ifs: move X a month from a category to the fund, a goal, or the loans
    ef = data.get('emergency_fund') or {}
    ef_cat = ef.get('category')
    def avg_into(cat):
        # the pace is the average of the last three finished months, the chosen month included once it has ended;
        # a fund or goal first paid into during a month still in progress uses that month's deposits so far
        into = lambda m: sum(x['amount'] for x in by_month.get(m, []) if x['category'] == cat)
        ms = (prev + ([] if in_progress else [month]))[-3:] or [month]
        avg = sum(into(m) for m in ms) / len(ms)
        return avg if avg or not in_progress else into(month)
    whats = []
    for w in whatifs:
        cat, _, amt = w.rpartition(':')
        amt = to_amount(amt) or 0
        res = {'move': _r(amt), 'from': cat or None, 'per_year': _r(amt * 12)}
        if ef.get('target'):
            left, now = ef['target'] - ef.get('balance', 0), avg_into(ef_cat) if ef_cat else 0
            res['emergency_fund'] = {'months_now': _months_to(left, now), 'months_with_move': _months_to(left, now + amt)}
        gl = []
        for g in data.get('goals', []):
            if g.get('target'):
                left, now = g['target'] - g.get('saved', 0), avg_into(g['name'])
                gl.append({'goal': g['name'], 'months_now': _months_to(left, now), 'months_with_move': _months_to(left, now + amt)})
        res['goals'] = gl
        if data.get('loans'):
            m0, i0 = _payoff(data['loans'])
            m1, i1 = _payoff(data['loans'], amt)
            res['loans'] = {'months_now': m0, 'months_with_move': m1, 'interest_now': _r(i0), 'interest_with_move': _r(i1),
                            'interest_saved': _r(i0 - i1) if i0 is not None and i1 is not None else None}
        whats.append(res)
    out['what_ifs'] = whats
    # the raw levers, so a dashboard can redo the what-ifs live for any amount
    out['levers'] = {
        'emergency_fund': ({'target': _r(ef.get('target')), 'balance': _r(ef.get('balance', 0)),
                            'left': _r(max(0.0, ef['target'] - ef.get('balance', 0))), 'monthly_now': _r(avg_into(ef_cat) if ef_cat else 0)}
                           if ef.get('target') else None),
        'goals': [{'name': g['name'], 'target': _r(g['target']), 'saved': _r(g.get('saved', 0)),
                   'left': _r(max(0.0, g['target'] - g.get('saved', 0))), 'monthly_now': _r(avg_into(g['name'])), 'date': g.get('date')}
                  for g in data.get('goals', []) if g.get('target')],
        'loans': [{'name': l['name'], 'owe': _r(l['owe']), 'monthly_rate': _p(l['rate'] if l.get('per') == 'month' else l['rate'] / 12),
                   'payment': _r(l.get('payment') or 0)} for l in data.get('loans', [])]}

    # 4. cash crunch: bills due before the money arrives
    pay_days = defaultdict(list)
    for m in months[-4:]:
        for x in by_month[m]:
            if _kind(x['category'], data) == 'Income':
                pay_days[x['category']].append(x['date'].day)
    arrivals = []
    recent = months[-4:]
    for c, ds in pay_days.items():
        if sum(1 for m in recent if any(z['category'] == c for z in by_month[m])) < 2:
            continue  # one-off money (a gift, a sale) isn't a pay day
        typical = sorted(ds)[len(ds) // 2]
        amount = sum(x['amount'] for m in months[-4:] for x in by_month[m] if x['category'] == c) / max(1, len({m for m in months[-4:] if any(z['category'] == c for z in by_month[m])}))
        arrivals.append({'name': c, 'day': typical, 'amount': _r(amount)})
    arrivals.sort(key=lambda z: z['day'])
    bills = sorted([b for b in data.get('bills_due', []) if b.get('day')], key=lambda z: z['day'])
    crunch = None
    if arrivals and bills:
        main = max(arrivals, key=lambda z: z['amount'])
        before = [b for b in bills if b['day'] < main['day']]
        early_in = sum(a['amount'] for a in arrivals if a['day'] <= (before[-1]['day'] if before else 0))
        if before:
            crunch = {'main_income': main['name'], 'arrives_day': main['day'], 'bills_before': before,
                      'due_before_total': _r(sum(b['amount'] for b in before)), 'other_money_in_by_then': _r(early_in)}
    upcoming = []
    if in_progress and arrivals:
        main = max(arrivals, key=lambda z: z['amount'])
        paid = defaultdict(float)
        for x in rows:
            paid[x['category']] += x['amount']
        upcoming = [dict(b, due_in_days=b['day'] - day) for b in bills
                    if b['day'] >= day and b['day'] < main['day'] and paid.get(b['name'], 0) < 0.9 * b['amount']]
    out['cash_crunch'] = {'income_days': arrivals, 'bills_with_due_day': bills, 'crunch': crunch, 'upcoming': upcoming,
                          'bills_missing_due_day': [b['name'] for b in data.get('bills_due', []) if not b.get('day')
                                                    and _kind(b['name'], data) == 'Bills' and b['name'] != data.get('fees_category')]}

    # 5. payday and weekday patterns (last 3 full months, plus this one if finished)
    pat = []
    for m in (prev + ([] if in_progress else [month]))[-3:]:
        mrows = by_month[m]
        inc = [x for x in mrows if _kind(x['category'], data) == 'Income']
        sp = [x for x in mrows if _kind(x['category'], data) in ('Bills', 'Everyday')]
        if not inc or not sp:
            continue
        pd = max(inc, key=lambda z: z['amount'])['date']
        win = sum(x['amount'] for x in sp if 0 <= (x['date'] - pd).days < PAYDAY_WINDOW)
        pat.append({'month': m, 'payday': pd.isoformat(), 'share_spent_in_window': _p(win / sum(x['amount'] for x in sp))})
    wd = defaultdict(float)
    for m in (prev + [month])[-3:]:
        for x in by_month[m]:
            if _kind(x['category'], data) == 'Everyday':
                wd[x['date'].strftime('%A')] += x['amount']
    wtot = sum(wd.values())
    out['patterns'] = {'payday_window_days': PAYDAY_WINDOW, 'after_payday': pat,
                       'average_share_after_payday': _p(sum(p['share_spent_in_window'] for p in pat) / len(pat)) if pat else None,
                       'busiest_day': max(wd, key=wd.get) if wd else None,
                       'busiest_day_share': _p(max(wd.values()) / wtot) if wtot else None}

    # 6. health check, month by month
    trend = []
    for m in (prev + [month]):
        t = _month_totals(by_month[m], data)
        done = not (m == month and in_progress)
        ok = done and t['in'] > 0
        trend.append({'month': m, 'complete': done, 'in': _r(t['in']), 'out': _r(t['out']),
                      'savings_rate': _p(t['Savings'] / t['in']) if ok else None,
                      'debt_to_income': _p(t['Debt'] / t['in']) if ok else None,
                      'fees_share': _p(t['fees'] / t['spending']) if done and t['spending'] else None,
                      'needs': _p(t['Need'] / t['in']) if ok else None, 'wants': _p(t['Want'] / t['in']) if ok else None,
                      'future': _p(t['Future'] / t['in']) if ok else None})
    ess = ef.get('essentials') or 0
    out['health'] = {'months': trend, 'note': 'A month still in progress has no ratios: income often lands at the end.',
                     'emergency_months': _r(ef.get('balance', 0) / ess) if ess else None,
                     'future_step': data.get('future_step'),
                     'guides': {'savings_rate': '20% or more', 'debt_to_income': 'under 30%', 'emergency_months': '3 to 6',
                                'needs': '50% or less', 'wants': '30% or less',
                                'future_step': (f"{round(data['future_step'] * 100)}% for now, on the way to 20%"
                                                if data.get('future_step') else None)}}

    # 7. investing readiness (education only, never a product)
    step = data.get('ladder_step')
    bal = data.get('month_end_balances') or {}
    idle = None
    if bal and ess:
        recent = [bal[k] for k in sorted(bal, key=int)][-3:]
        idle = _r(max(0.0, sum(recent) / len(recent) - ess))
    out['investing'] = {'ladder_step': step, 'ready_to_learn': bool(step and step >= 4),
                        'why_not_yet': None if (step and step >= 4) else 'Clear expensive debt and build a starter buffer first (ladder steps 1-3).',
                        'idle_in_spending_accounts': idle}

    # 8. facts for the month letter
    wins = []
    full = [t for t in trend if t['savings_rate'] is not None]
    if len(full) > 1 and full[-1]['savings_rate'] > full[-2]['savings_rate']:
        wins.append('Saved a bigger share of income than the month before')
    if not in_progress:
        wins += [f"{p['category']} under plan" for p in out['pace']['under_plan']]
    biggest_leak = None
    cands = [('fees', tot['fees'])] + [(f"{s['what']} ({s['category']}) x{s['times']}", s['total']) for s in small]
    cands = [c for c in cands if c[1]]
    if cands:
        biggest_leak = max(cands, key=lambda z: z[1])
    out['letter_facts'] = {'wins': wins[:3], 'biggest_leak': {'what': biggest_leak[0], 'amount': _r(biggest_leak[1])} if biggest_leak else None,
                           'ladder_step': step}
    out['views'] = _views(data, log, by_month, months, ef, ef_cat, today)
    return out


def _views(data, log, by_month, months, ef, ef_cat, today):
    """Inputs for the extra dashboards. Each is None when the planner has nothing for it yet."""
    num = lambda v: to_amount(v) if to_amount(v) is not None else None
    v = {}
    # Debt-free
    loans = data.get('loans', [])
    lp = data.get('loan_plan') or {}
    v['debt'] = None if not loans else {
        'loans': [{'name': l['name'], 'owe': _r(l['owe']), 'monthly_rate': _p(l['rate'] if l.get('per') == 'month' else l['rate'] / 12),
                   'yearly_simple': _p((l['rate'] if l.get('per') == 'month' else l['rate'] / 12) * 12),
                   'yearly_compounded': _p((1 + (l['rate'] if l.get('per') == 'month' else l['rate'] / 12)) ** 12 - 1),
                   'payment': _r(l.get('payment') or 0),
                   'expensive': (l['rate'] if l.get('per') == 'month' else l['rate'] / 12) * 12 >= (data.get('expensive_from') or 0.2)} for l in loans],
        'method': lp.get('method') or 'Avalanche: highest interest first', 'extra': num(lp.get('extra')) or 0,
        'debt_free_by': lp.get('debt_free_by'), 'debt_free_by_min': lp.get('debt_free_by_min'),
        'interest_plan': num(lp.get('interest_plan')), 'interest_min': num(lp.get('interest_min')),
        'interest_saved': num(lp.get('interest_saved')), 'months_sooner': num(lp.get('months_sooner')),
        'pay_this_month': [{'name': x.get('name'), 'pay': num(x.get('pay'))} for x in lp.get('pay_this_month', [])],
        'start': lp.get('start')}
    # Emergency fund: balance at the end of each month, from the Money Log moves
    fp = data.get('fund_plan') or {}
    if ef.get('target') or ef.get('balance'):
        logged = defaultdict(float)
        for x in log:
            if ef_cat and x['category'] == ef_cat:
                logged[_month_key(x['date'])] += x['amount']
            elif x['category'] == 'From my emergency fund':
                logged[_month_key(x['date'])] -= x['amount']
        start = (ef.get('balance') or 0) - sum(logged.values())
        series, run = [], start
        for m in months:
            run += logged.get(m, 0)
            series.append({'month': m, 'balance': _r(run), 'moved': _r(logged.get(m, 0))})
        v['fund'] = {'balance': _r(ef.get('balance') or 0), 'target': _r(ef.get('target') or 0), 'essentials': _r(ef.get('essentials') or 0),
                     'months_covered': _r((ef.get('balance') or 0) / ef['essentials']) if ef.get('essentials') else None,
                     'months_target': num(fp.get('months_target')), 'months_to_target': num(fp.get('months_to_target')),
                     'target_date': fp.get('target_date'), 'avg_per_month': num(fp.get('avg_per_month')), 'series': series,
                     'starting_balance': _r(start)}
    else:
        v['fund'] = None
    # Goals
    st = {g.get('name'): g for g in data.get('goal_status', [])}
    gl = []
    for g in data.get('goals', []):
        s_ = st.get(g['name'], {})
        gl.append({'name': g['name'], 'target': _r(g.get('target') or 0), 'saved': _r(g.get('saved') or 0), 'date': g.get('date'),
                   'per_month': num(s_.get('per_month')), 'months_left': num(s_.get('months_left')), 'status': s_.get('status'),
                   'horizon': s_.get('horizon')})
    for name, s_ in st.items():
        if name not in {g['name'] for g in gl}:
            gl.append({'name': name, 'target': 0, 'saved': None, 'status': s_.get('status')})
    v['goals'] = gl or None
    # Year in review, from the Money Log
    yr = []
    for m in months:
        t = _month_totals(by_month[m], data)
        yr.append({'month': m, 'in': _r(t['in']), 'out': _r(t['out']), 'spending': _r(t['spending']), 'saved': _r(t['Savings']),
                   'savings_rate': _p(t['Savings'] / t['in']) if t['in'] else None,
                   'complete': (int(m[:4]), int(m[5:])) < (today.year, today.month)})
    cats = defaultdict(float)
    for x in log:
        if _kind(x['category'], data) in ('Bills', 'Everyday'):
            cats[x['category']] += x['amount']
    v['year'] = {'months': yr, 'top_spending': [{'category': c, 'total': _r(a)} for c, a in sorted(cats.items(), key=lambda z: -z[1])[:6]],
                 'total_in': _r(sum(m['in'] for m in yr)), 'total_out': _r(sum(m['out'] for m in yr)),
                 'total_saved': _r(sum(m['saved'] for m in yr)), 'fees': _r(sum(x['amount'] for x in log if x['category'] == data.get('fees_category')))} if yr else None
    # Net worth (the planner's own month-by-month figures)
    nw = data.get('net_worth') or {}
    if nw.get('net'):
        names = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec']
        typed = [num(t) or 0 for t in (nw.get('typed') or [])]
        rows = [{'month': names[i], 'own': num(nw['own'][i]) or 0, 'owe': num(nw['owe'][i]) or 0, 'net': num(nw['net'][i]) or 0}
                for i in range(12) if i < len(typed) and typed[i]]
        v['net_worth'] = {'months': rows, 'by_type': [{'type': t, 'value': num(x) or 0} for t, x in nw.get('by_type', []) if num(x)],
                          'change_since_first': num(nw.get('change_since_first')), 'first_month_name': nw.get('first_month_name')} if rows else None
    else:
        v['net_worth'] = None
    # Future (inputs only; the page does the maths so the sliders can move it)
    fu = data.get('future') or {}
    v['future'] = {k: num(fu.get(k)) for k in ('age', 'stop_age', 'income_wanted', 'saved', 'monthly')} | \
                  {k: _rate(fu.get(k)) for k in ('return', 'inflation', 'spend_rate')} if fu else None
    return v


def cmd_insights(a):
    if a.planner:
        data = insight_data_from_planner(a.planner)
        require_supported(data['version'])
    elif a.data:
        data = json.load(open(a.data))
    else:
        fail('INPUT', 'Give --planner PLANNER.xlsx or --data DATA.json')
    today = dt.datetime.strptime(a.today, '%Y-%m-%d').date() if a.today else None
    print(json.dumps(compute_insights(data, a.month, today, a.whatif or ()), indent=1, ensure_ascii=False, default=str))


def cmd_dashboard(a):
    """Fill assets/dashboard-template.html with this person's insights. Output = one self-contained HTML file."""
    if a.planner:
        data = insight_data_from_planner(a.planner)
        require_supported(data['version'])
    elif a.data:
        data = json.load(open(a.data))
    else:
        fail('INPUT', 'Give --planner PLANNER.xlsx or --data DATA.json')
    today = dt.datetime.strptime(a.today, '%Y-%m-%d').date() if a.today else dt.date.today()
    ins = compute_insights(data, a.month, today, ())
    tpl_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'assets', 'dashboard-template.html')
    tpl = open(tpl_path, encoding='utf-8').read()
    start, end = '<!-- FNSOKO-DATA:START -->', '<!-- FNSOKO-DATA:END -->'
    i, j = tpl.index(start), tpl.index(end)
    blob = json.dumps({'name': a.name or '', 'made': today.isoformat(), 'insights': ins}, ensure_ascii=False, default=str)
    blob = blob.replace('</', '<\\/')  # never close the script tag early
    html_out = tpl[:i] + start + '\n<script type="application/json" id="fnsoko-data">' + blob + '</script>\n' + tpl[j:]
    open(a.out, 'w', encoding='utf-8').write(html_out)
    print(json.dumps({'ok': ins.get('ok', False), 'saved': a.out, 'month': ins.get('month'), 'message': ins.get('message')}))


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    s = p.add_subparsers(dest='cmd', required=True)
    c = s.add_parser('check'); c.add_argument('planner')
    c = s.add_parser('parse'); c.add_argument('files', nargs='+'); c.add_argument('--out', required=True)
    c.add_argument('--fx', nargs='*', help='e.g. GBP=165 USD=129'); c.add_argument('--account'); c.add_argument('--currency')
    c.add_argument('--me', help="the person's own name, removed from every line (found automatically on most statements)")
    c = s.add_parser('sort'); c.add_argument('parsed'); c.add_argument('--planner', required=True); c.add_argument('--out', required=True)
    c.add_argument('--month', nargs='*', help='only these months, e.g. 2026-10 (start with the last full month)')
    c.add_argument('--sms', help='SMS Inbox texts (JSON list or one per line) when the planner file has no SMS Inbox, e.g. read through the Google Sheets connector')
    c = s.add_parser('write'); c.add_argument('sorted'); c.add_argument('--planner', required=True); c.add_argument('--answers')
    c.add_argument('--out', required=True); c.add_argument('--in-place', action='store_true')
    c = s.add_parser('export'); c.add_argument('sorted'); c.add_argument('--answers'); c.add_argument('--planner')
    c = s.add_parser('migrate', help='move a v7 (or v6) planner into a fresh v9 copy')
    c.add_argument('old', help='the old planner (.xlsx, or Google Sheets reads .json)')
    c.add_argument('--into', dest='new', required=True, help='the new v9 copy (.xlsx, or Google Sheets reads .json)')
    c.add_argument('--out', required=True, help='.xlsx for a file; .json of Google Sheets writes for reads')
    c.add_argument('--in-place', action='store_true')
    c = s.add_parser('log'); c.add_argument('--folder', required=True); c.add_argument('--mode', required=True)
    c.add_argument('--rows-auto', type=int); c.add_argument('--questions', type=int); c.add_argument('--step', type=int); c.add_argument('--stuck')
    c = s.add_parser('insights', help='leaks, pace, what-ifs, cash crunch, patterns, health check')
    c.add_argument('--planner'); c.add_argument('--data', help='JSON built from Google Sheets reads (see references/insights.md)')
    c.add_argument('--month', help='YYYY-MM (default: this month, or the last month logged)')
    c.add_argument('--today', help='YYYY-MM-DD, for testing'); c.add_argument('--whatif', nargs='*', help='e.g. "Eating out:2000"')
    c = s.add_parser('dashboard', help='insights as a ready-to-publish HTML dashboard')
    c.add_argument('--planner'); c.add_argument('--data'); c.add_argument('--month'); c.add_argument('--today')
    c.add_argument('--name', help="the person's first name for the title (optional)"); c.add_argument('--out', required=True)
    a = p.parse_args()
    {'dashboard': cmd_dashboard, 'check': cmd_check, 'parse': cmd_parse, 'sort': cmd_sort, 'write': cmd_write, 'export': cmd_export, 'log': cmd_log,
     'insights': cmd_insights, 'migrate': cmd_migrate}[a.cmd](a)


if __name__ == '__main__':
    main()
