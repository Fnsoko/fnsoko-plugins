"""A v9 planner fixture shaped like the Dec 2026 master (sample data cut down)."""
import json, sys, datetime as dt
from openpyxl import Workbook
from openpyxl.workbook.defined_name import DefinedName
def D(s): return dt.datetime.strptime(s, '%d %b %Y')
setup = {6: ['My name', 'Amani (sample)'], 7: ['Currency', 'KSh'], 8: ["Year I'm planning", 2026], 9: ['Payday', 25], 10: ['My age', 31], 11: ['Irregular?', 'Yes'],
 15: ['Account', 'Type', 'Balance on start date', 'Start date'],
 16: ['M-Pesa', 'Mobile money', 36000, D('1 Jul 2026')], 17: ['Equity Bank', 'Bank', 24300, D('1 Jul 2026')], 18: ['Cash', 'Cash', 1500, D('1 Jul 2026')],
 30: ['Category', 'Group', 'Need or want', 'Due day', 'Words to match in SMS']}
cats = [['Salary','Income','–',25,'ACME LTD'],['Side hustle','Income','–'],['Rent','Bills','Need',2,'LANDLORD'],['Electricity tokens','Bills','Need',None,'KPLC'],
 ['Water','Bills','Need',12,'NAIROBI WATER'],['Internet / WiFi','Bills','Need',10,'SAFARICOM HOME'],['Airtime & data','Bills','Need',None,'AIRTIME, BUNDLES'],
 ['TV & streaming','Bills','Want',8,'NETFLIX, SHOWMAX'],['Bank & M-Pesa fees','Bills','Need',None,'TRANSACTION COST, LEDGER FEE'],
 ['Groceries','Everyday','Need',None,'NAIVAS, QUICKMART, CARREFOUR'],['Transport','Everyday','Need'],['Eating out','Everyday','Want',None,'JAVA HOUSE, KFC, ARTCAFFE'],
 ['Personal care','Everyday','Want'],['Fun & entertainment','Everyday','Want',None,'CENTURY'],['Family support','Everyday','Need',15],['Clothing','Everyday','Want',None,'MR PRICE'],
 ['Gifts & celebrations','Everyday','Want'],['Move between my accounts','Transfer','–',None,'WITHDRAW, EQUITY BULK']]
for i, c in enumerate(cats): setup[31 + i] = c
setup[75] = ['Pot','Type','Balance on start date','Target','By when','Value now','As at','Words','Adjust']
pots = [['Emergency fund','Emergency fund',45000,None,None,None,None,'CIC MONEY MARKET','No'],['SACCO savings','SACCO',80000,None,None,None,None,'STIMA SACCO','No'],
 ['Land plot','Land / property',60000,300000,D('31 Dec 2028'),None,None,'KITENGELA','Yes'],['Pension','Pension',40000,None,None,52500,D('30 Nov 2026'),'PENSION','No']]
for i, c in enumerate(pots): setup[76 + i] = c
setup[95] = ['Loan','Type','Owed on start date','Interest','Lender says','As at','Words']
loans = [['Fuliza','Overdraft (Fuliza)',3500,'100%',None,None,'FULIZA'],['Tala loan','Mobile loan',8000,'90%',None,None,'TALA'],['HELB loan','HELB',180000,'4%',None,None,'HELB']]
for i, c in enumerate(loans): setup[96 + i] = c
plan = {7: ['Category','Usual month'] + 'Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec'.split(), 8: ['Salary', 85000], 9: ['Side hustle', 0], 16: ['↑ Need more rows?'],
 18: ['Category','Usual month'], 19: ['Rent',22000], 20: ['Electricity tokens',2500], 21: ['Water',800], 22: ['Internet / WiFi',3000], 23: ['Airtime & data',1600],
 24: ['TV & streaming',1100], 25: ['Bank & M-Pesa fees',150], 33: ['↑ Need more rows?'],
 35: ['Category','Usual month'], 36: ['Groceries',10000] + [None]*11 + [14000], 37: ['Transport',6000], 38: ['Eating out',4000], 39: ['Personal care',1200],
 40: ['Fun & entertainment',2500], 41: ['Family support',5000], 42: ['Clothing',1500], 43: ['Gifts & celebrations',0], 51: ['↑ Need more rows?'],
 54: ['Category','Usual month'], 55: ['Emergency fund',4000], 56: ['SACCO savings',3000], 57: ['Land plot',3000], 58: ['Pension',2000], 65: ['↑ Need more rows?'],
 67: ['Category','Usual month'], 68: ['Fuliza',0], 69: ['Tala loan',1000], 70: ['HELB loan',2500], 77: ['↑ Need more rows?']}
money = [('1 Jul 2026',None,500,'M-Pesa','Airtime & data','Safaricom bundles',35500,'UGA741VK2Y','SMS'),
 ('2 Jul 2026',None,22000,'Equity Bank','Rent','Rent to landlord',2300,None,'SMS'),
 ('2 Jul 2026',None,1800,'M-Pesa','Groceries','Quickmart',33700,'UG0WHXAWX1','SMS'),
 ('3 Jul 2026',None,2000,'M-Pesa','Move between my accounts','Agent withdrawal',30640,'UGDUKRT38W','SMS'),
 ('3 Jul 2026',2000,None,'Cash','Move between my accounts','From M-Pesa agent',None,None,'Me'),
 ('4 Jul 2026',None,1300,'M-Pesa','Eating out','Java House',28640,'UG24JU7DJL','SMS'),
 ('9 Jul 2026',None,800,'M-Pesa','Fun & entertainment','Concert ticket',24970,'UGJNRFMXFW','SMS'),
 ('10 Jul 2026',None,1300,'M-Pesa','Eating out','Artcaffe',23270,'UG9P0TXD7T','SMS'),
 ('15 Jul 2026',None,950,'M-Pesa','Eating out','KFC',9050,'UGB2VDBN72','SMS'),
 ('18 Jul 2026',None,950,'M-Pesa','Eating out','KFC',1840,'UGV0ZX4LGA','SMS'),
 ('19 Jul 2026',500,None,'M-Pesa','Fuliza','Fuliza M-Pesa',None,'UGYV3FD6NZ','SMS'),
 ('25 Jul 2026',85000,None,'Equity Bank','Salary','Salary - Acme Ltd',83700,None,'SMS'),
 ('25 Jul 2026',None,950,'M-Pesa','Eating out','KFC',260,'UGPAW2ZMVE','SMS'),
 ('26 Jul 2026',None,40000,'Equity Bank','Move between my accounts','Equity to M-Pesa',43700,None,'SMS'),
 ('26 Jul 2026',40000,None,'M-Pesa','Move between my accounts','From Equity Bank',40260,'UGPC76E2G1','SMS'),
 ('26 Jul 2026',None,11000,'M-Pesa','Fuliza','Fuliza repayment',29260,'UGKFL1T2UV','SMS'),
 ('27 Jul 2026',None,4000,'Equity Bank','Emergency fund','To CIC Money Market Fund',39700,None,'SMS'),
 ('28 Jul 2026',None,1000,'M-Pesa','Tala loan','Tala repayment',24940,'UGHF1Z5LJA','SMS'),
 ('2 Aug 2026',None,22000,'Equity Bank','Rent','Rent to landlord',12580,None,'SMS'),
 ('9 Aug 2026',None,1300,'M-Pesa','Eating out','Artcaffe',12480,'UHCCJFW8FD','SMS'),
 ('14 Aug 2026',8000,None,'M-Pesa','Side hustle','Logo design client',10060,'UHDAYVG9YQ','SMS'),
 ('25 Aug 2026',85000,None,'Equity Bank','Salary','Salary - Acme Ltd',93980,None,'SMS'),
 ('20 Aug 2026',None,640,'M-Pesa',None,'To JOHN DOE',0,'UHXXXX0001','SMS')]
workings = {3: ['Version', 'v9 (Dec 2026)'], 40: ['Must-pay a month', 54550], 41: ['Emergency fund now', 65000], 43: ['EF target months', 6],
 38: ['Future aim for now', 0.2], 74: ['Current step', 3], 90: ['Does each month add up? (by account)'], 103: ['Month', None] + ['Not checked']*6 + ['Adds up','Adds up','Adds up',"Something's missing",'Adds up','Not checked']}
sms = [('1 Jul 2026, 8:36 am','MPESA','UGA741VK2Y Confirmed. Ksh500.00 paid to SAFARICOM BUNDLES on 1/7/26 at 8:36 AM. New M-PESA balance is Ksh35,500.00. Transaction cost, Ksh0.00.','UGA741VK2Y','Moved')]
plan[103] = ['📏 My month-end counts']; plan[105] = ['Date', 'Account', "What's actually in it"]
plan[106] = [D('31 Jul 2026'), 'Cash', 2150]; plan[107] = [D('31 Aug 2026'), 'Cash', 2350]
tabs = {'Home': {}, 'Setup': setup, 'My Plan': plan, 'Money In & Out': {}, 'My Big Picture': {}, 'SMS Inbox': {}, 'Workings': workings}
for i, m in enumerate(money):
    tabs['Money In & Out'][6 + i] = [D(m[0]), m[1], m[2], m[3], m[4], '=group', m[5], m[6], m[7], m[8], 'Done' if m[4] else 'To sort']
tabs['Money In & Out'][5] = ['Date','Money in','Money out','Account','Category','Group','Note / who','Balance after','Reference','Source','Status']
for i, m in enumerate(sms): tabs['SMS Inbox'][6 + i] = list(m)
named = {'SetupYear': 'Setup!$C$8', 'SetupAccounts': 'Setup!$B$16:$E$25', 'SetupCategories': 'Setup!$B$31:$F$70', 'SetupPots': 'Setup!$B$76:$J$90',
         'SetupLoans': 'Setup!$B$96:$H$110', 'PlanGrid': "'My Plan'!$B$8:$O$77",
         'CountDate': "'My Plan'!$B$106:$B$165", 'CountAcct': "'My Plan'!$C$106:$C$165", 'CountBal': "'My Plan'!$D$106:$D$165"}
wb = Workbook(); wb.remove(wb.active)
for t, rows in tabs.items():
    ws = wb.create_sheet(t)
    for r, vals in rows.items():
        for j, v in enumerate(vals):
            if v is not None: ws.cell(row=r, column=2 + j, value=v)
for n, ref in named.items(): wb.defined_names[n] = DefinedName(n, attr_text=ref)
out = sys.argv[1] if len(sys.argv) > 1 else '.'; wb.save(out + '/v9.xlsx')
# the same as Google Sheets reads (formatted text, from A1)
def fmt(v):
    if isinstance(v, dt.datetime): return f'{v.day} {v:%b %Y}'
    if isinstance(v, (int, float)) and not isinstance(v, bool): return f'{v:,.0f}' if v == int(v) else str(v)
    return '' if v is None else str(v)
reads = {}
for t, rows in tabs.items():
    if not rows: reads[t] = []; continue
    n = max(rows); grid = []
    for r in range(1, n + 1):
        vals = rows.get(r, [])
        grid.append(([''] + [fmt(v) for v in vals]) if vals else [])
    reads[t] = grid
reads['_named'] = {k: v.replace('$', '') for k, v in named.items()}
json.dump(reads, open(out + '/v9_reads.json', 'w'), ensure_ascii=False, indent=0)
print('built')
