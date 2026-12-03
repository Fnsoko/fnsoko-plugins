import datetime as dt, sys
from openpyxl import Workbook
wb = Workbook(); wb.remove(wb.active)
S = {n: wb.create_sheet(n) for n in ['Setup','My Rules','Money Log','My Budget','Month-End Check','My Money Profile','My Emergency Fund','My Loans','Workings','My Money Ladder']}
S['Workings']['C205'] = 'FNSOKO-PLANNER-v7'
su = S['Setup']; su['C6'] = 2026; su['C7'] = 'KSh'
for i, n in enumerate(['Salary', 'Freelance']): su[f'B{13+i}'] = n
for i, (n, t) in enumerate([('Rent','Need'), ('Netflix','Want'), ('Bank & M-Pesa fees','Need')]): su[f'C{13+i}'] = n; su[f'D{13+i}'] = t
for i, (n, t) in enumerate([('Groceries','Need'), ('Eating out','Want')]): su[f'E{13+i}'] = n; su[f'F{13+i}'] = t
for i, n in enumerate(['Emergency fund', 'Laptop', 'Chama']): su[f'G{13+i}'] = n
for i, n in enumerate(['Fuliza', 'HELB']): su[f'H{13+i}'] = n
for i, (k, c) in enumerate([('NAIVAS','Groceries'), ('KFC','Eating out'), ('FULIZA','Borrowed money'), ('WITHDRAW','Cash withdrawal'), ('ACME','Salary')]):
    S['My Rules'][f'B{12+i}'] = k; S['My Rules'][f'C{12+i}'] = c
log = [('2026-10-01','Salary',90000,'Salary','SMS'), ('2026-10-02','Rent',25000,'Rent','Me'), ('2026-10-03','Groceries',2300,'Naivas','Claude'),
       ('2026-10-04','Cash withdrawal',3000,'Agent','SMS'), ('2026-10-05','Borrowed money',1000,'Fuliza','SMS'), ('2026-10-06','Fuliza',1000,'Fuliza repay','SMS'),
       ('2026-10-07','Transfer between my accounts',10000,'Bank to M-Pesa','Me'), ('2026-10-08','Emergency fund',5000,'MMF','Me'),
       ('2026-10-09','From my savings',2000,'Chama payout','Me'), ('2026-10-10','Miscellaneous',400,'?','Me')]
for i, (d, c, a, n, b) in enumerate(log):
    r = 10 + i; ml = S['Money Log']; ml[f'B{r}'] = dt.datetime.fromisoformat(d); ml[f'C{r}'] = c; ml[f'D{r}'] = a; ml[f'E{r}'] = n; ml[f'F{r}'] = b
bu = S['My Budget']
for top, names in zip((10, 64, 118, 172, 226), [['Salary','Freelance'], ['Rent','Netflix','Bank & M-Pesa fees'], ['Groceries','Eating out'], ['Emergency fund','Laptop','Chama'], ['Fuliza','HELB']]):
    for i, n in enumerate(names):
        bu[f'B{top+i}'] = n; bu[f'C{top+i}'] = 1000 * (i + 1)
bu['O64'] = 30000
me = S['Month-End Check']
for i, (n, t, st) in enumerate([('M-Pesa','M-Pesa',5000), ('KCB','Bank',20000), ('Cash','Cash',None)]):
    me[f'B{16+i}'] = n; me[f'C{16+i}'] = t; me[f'D{16+i}'] = st
pr = S['My Money Profile']; pr['B78'] = 'Rent'; pr['D78'] = 5
pr['C156'] = 15000; pr['B157'] = 'Laptop'; pr['C157'] = 10000; pr['D157'] = 80000; pr['E157'] = dt.datetime(2027, 6, 30); pr['B158'] = 'Chama'; pr['C158'] = 4000
S['My Emergency Fund']['H11'] = 'Emergency fund'
lo = S['My Loans']
for i, (n, owe, rate, per) in enumerate([('Fuliza', 2000, 0.075, 'per month'), ('HELB', 150000, 0.04, 'per year')]):
    lo[f'C{17+i}'] = n; lo[f'F{17+i}'] = owe; lo[f'G{17+i}'] = rate; lo[f'H{17+i}'] = per
wb.create_sheet('My Goals'); wb.save(sys.argv[1] if len(sys.argv) > 1 else 'v7.xlsx'); print('ok')
