# Import statements ("update my planner")

Goal: turn M-Pesa and bank statements into planner rows (v9: **Money In & Out**; v7: Money Log), starting balances and new words to match, asking the person only about what can't be sorted. The script does the reading and sorting the same way every time; you handle the conversation and the judgment calls.

**In the journey this is step 3, before the profile.** A first import gives the person a real month to look at in the first session, and gives you the facts to prefill their Setup and My Plan (`coaching-modes.md` §1). After it, show what landed: money in and out, the three biggest categories, and one insight.

**Where the planner is:** an .xlsx (`PLANNER.xlsx` below) or Google Sheets. With Google Sheets, read the tabs into `READS.json` (`tracker-map.md`, "Reading a v9 planner through Google Sheets") and use it wherever `PLANNER.xlsx` appears. (v7 in Google Sheets: use `export` for paste-ready rows, as before.)

## Folder the person keeps

```
My Money/
  Fnsoko_Money_Planner_2027.xlsx      (or the planner lives in Google Sheets)
  Statements/New/    <- drop new statements here (PDF, CSV or Excel)
  Statements/Done/   <- you move them here after importing
```

Unlocked files only. If a statement is password-protected, the person opens it and saves an unlocked copy (Print > Save as PDF). Never ask for the password.

## Steps

1. **Check the planner**
   `python3 scripts/fnsoko_tools.py check PLANNER.xlsx`. If `ok` is false, follow the `message` and the version rules in SKILL.md.

2. **Read the statements**
   `python3 scripts/fnsoko_tools.py parse "My Money/Statements/New" --out /tmp/parsed.json`
   - **Import M-Pesa and bank statements together** (same folder) so moves between them are matched automatically.
   - The person's own name is found on the statement and removed. If it isn't (unusual layout), pass `--me "First Last"`.
   - Foreign currency: the output lists `NEEDS_RATE`. Ask "What rate should I use? For example, 1 GBP = 165 KES", then rerun with `--fx GBP=165`. Note the rate as ESTIMATED.
   - `LOCKED`, `NO_TEXT`, `NO_ROWS`: tell them the `what_to_do` text in plain words and continue with the other files.
   - The statement's period is in `statements`. If it is outside the planner's year, say so; those rows are not written.

3. **Sort**
   `python3 scripts/fnsoko_tools.py sort /tmp/parsed.json --planner PLANNER.xlsx --out /tmp/sorted.json [--month 2026-10]`
   - **First import: start with the last full month** (`--month`). A full M-Pesa statement often covers 3-6 months and 800+ rows. One month is about 200 rows and 25 questions, which is manageable. Do earlier months later, once the rules (v9 Words to match, v7 My Rules) have learnt their payees.
   This:
   - skips failed rows, duplicate statements and rows already in the planner (Money In & Out or Money Log)
   - **skips what the SMS automation already recorded**: same M-Pesa receipt code (exact), plus its fee. v9: the codes in Money In & Out's Reference column and the Moved SMS Inbox messages, read from the planner or `READS.json`. v7: the logged SMS Inbox texts (from the file, or pass SMS Inbox `C7:D` with `--sms texts.json`). Codes are only compared as one-way hashes; never repeat them
   - lists `possible_doubles`: same amount within a day as a row the SMS automation added, but no code to prove it (bank texts, statements without codes). These are **not** written: ask "Is this the same as the SMS row from [date]?"
   - lists `sms_not_on_statement`: logged SMS payments the statement doesn't show (reversed, failed later, another account). Ask about each
   - cancels reversals and refunds with the original
   - finds transfers between their own accounts. **v9 records both sides** (an out row and an in row on the Transfer category); v7 records one Transfer between my accounts row
   - **v9:** agent or ATM cash = out of M-Pesa and into their Cash account (if Setup has one); a Fuliza draw = Money In on their Fuliza loan; money back from a pot or a loan stays on that pot or loan as Money In. Every row keeps the statement's balance in Balance after, and fees stay one row each, so the planner can check each account (that's why v9 doesn't group fees)
   - applies the rules: **v9 Words to match on Setup** (longest first); **v7 My Rules** (first match wins; a loan category on money in = Borrowed money, a savings category on money in = From my savings / From my emergency fund)
   - v7 only: groups fees per account per month
   - lists `questions`, biggest first

   **SMS users: check, don't re-import.** If the SMS automation covers the month (`already_logged_by_sms` > 0), say what you're doing: "Your SMS already recorded most of October. I'll use the statement to check it: add only what's missing, and show anything that doesn't match." Lead the report with: already recorded by SMS (count), added (count), possible doubles and SMS rows not on the statement (as questions), and whether each account now adds up.

4. **Ask** (max 3 questions per message, biggest first). Use `triage`:
   - Ask the `ask_now` questions first. They usually explain about 80-90% of the unsorted money.
   - Then offer: "There are 17 smaller groups left (78,775 in total). Shall we go through them, or put them under Miscellaneous for now?" Their choice.
   - **Merged questions** (`merged: true`, e.g. "24 different shops, one payment each"): show the 5 biggest items, and suggest a category for each from the shop name (e.g. Haru Restaurant → Eating out, Pharmaplus → Health & pharmacy). Ask them to confirm, then put the rest under one category. Record this with `split` (below).
   - **Money from or to a bank** (`... BANK`, `via API`, `Equity Paybill`, `I&M BANK C2B`) is usually their own account. Ask "Is this your own bank account?" If yes, use the Transfer category (v9 "Move between my accounts"; v7 Transfer between my accounts), make sure that bank is on Setup's accounts (v9) or the Month-End Check (v7), and import its statement too. Otherwise the month can't add up.
   - **"Salary Payment from …" on M-Pesa** is how M-Pesa labels many payments from banks and companies, not proof of salary. Confirm before using Salary.
   - **Investment and SACCO lines** (Ziidi MMF, unit trusts, asset managers, SACCOs): money out goes to their savings category; money back in goes to From my savings. SACCO payments can also be loan repayments, so ask once.

   For each question, show who, how many times, the total and the suggested categories, then offer a rule: For each question show who, how many times, the total and the suggested categories, then offer a rule:

   > **1. JOHN K**: you paid him 6,500 in 3 payments (6 Oct to 20 Oct).
   > Is that Family support, Rent, Gifts & celebrations, or something else?
   > Should I always use that for JOHN K?

   - Big items (`big: true`) always get asked about, even if they look obvious.
   - `refund?` questions: "Was this money back for something you bought?" If yes, answer `Refund (cancel the purchase)`.
   - Merged questions ("8 different payers"), usually customers: "Are these customers paying your business?"
   - Chama: money out to the chama goes to the **Chama** pot (v9) or savings category (v7); a payout coming in is Money In on the same pot (v9) or **From my savings** (v7).
   - "I don't know": v9 leaves the row **To sort** (answer with a category that isn't on Setup, such as `Miscellaneous`, and it's written without one, so it shows yellow on Money In & Out); v7 puts it under **Miscellaneous** with Note CHECK. Don't push.
   - If they reply in a sentence, map it to the nearest category yourself and confirm in one line.

5. **Record the answers** in `/tmp/answers.json`:
   ```json
   {"answers": [{"id": "q1", "category": "Family support", "always": true},
                {"id": "q2", "category": "Emergency fund", "always": true, "keyword": "CIC MONEY MARKET"}],
    "account_map": {"Equity": "Main bank"}}
   ```
   - Merged question with different categories per item:
     `{"id": "q7", "category": "Miscellaneous", "split": [{"note_contains": "HARU", "category": "Eating out", "always": true}]}`
   - `keyword` is optional (the default is the payee shown). Choose a short, specific phrase from the statement that won't catch other payments.
   - `account_map` matches statement accounts to the planner's accounts (v9: Setup's accounts, e.g. `{"Equity": "Equity Bank"}`; v7: Month-End Check rows). If you don't set it, the tool matches by name, then by type (the only bank, the M-Pesa account), then adds the account in an empty row (v9: Setup's accounts list, with its starting balance).

6. **Write**
   - **v9, Google Sheets:** `python3 scripts/fnsoko_tools.py write /tmp/sorted.json --planner READS.json --answers /tmp/answers.json --out /tmp/writes.json`. It gives the Google Sheets writes: Money In & Out rows (two ranges, B:F and H:L, never the Group column G), new words on Setup, new accounts and starting balances. Show the person the rows, then send each write with `update_values` (USER_ENTERED). Source = `Statement`, Status = `Done` (or `To sort` when a category or account is missing).
   - **A planner file (v9 or v7):** `python3 scripts/fnsoko_tools.py write /tmp/sorted.json --planner PLANNER.xlsx --answers /tmp/answers.json --out "PLANNER (updated).xlsx"`. Only overwrite the original (`--in-place`) if the person said yes.
   - **No write access:** `python3 scripts/fnsoko_tools.py export /tmp/sorted.json --answers /tmp/answers.json --planner READS.json` gives paste-ready blocks. v9: Money In & Out in two blocks (B:F, then H:L), words to match, starting balances. v7 (leave out `--planner` or give the .xlsx): Money Log rows, new My Rules rows, Month-End Check balances.
   - **v9 balances:** each row carries the statement's Balance after, so the planner checks each account by itself (Home "Does [month] add up?"). The balance before the first transaction goes into Setup's "Balance on start date" (with that date) **only if it's empty**; a typed balance that differs is shown in `balance_conflicts`: show both and ask. **A statement with no balance column** (some bank PDFs and exports) can't tie by itself: `write` lists those accounts and months in `closing_balances_needed`, each with a question. Ask the person for the closing balance the statement or their banking app shows on that date, then run `write` again with it in the answers file: `"closing_balances": [{"account": "Equity Bank", "date": "2026-10-12", "balance": 90000}]`. It goes into **My month-end counts** on My Plan (`month_end_counts_written`), and the month can then show "Adds up". If they don't know it, leave it: the month shows "Not checked". Cash and accounts without a statement need a month-end count: type the figure under **My month-end counts** on My Plan (Date, Account, what's actually in it), or the month shows "Not checked".
   - **v7: Month-End Check balances come from the statements too.** The script takes each account's balance at the end of every month, plus the balance before the first transaction (written as the month before's closing, or the Start column if the statement begins in January), so the first month can be checked as well.
     - With the Google Sheets connector, write them yourself: Month-End Check rows 16-23 (B account, C type), D = Start (1 Jan), E..P = Jan..Dec. Match each statement to its account row (add the account in an empty row if it's missing). **Only fill empty cells**; if a typed balance differs from the statement, show both and ask.
     - Be honest about what this proves. Rows and balances from the same statement agree by design, so a statement-only check confirms the **import is complete**. It doesn't cover cash or accounts without a statement. Ask for those balances (cash in hand, other wallets, a SACCO account used for spending), or the month stays PROVISIONAL.

7. **Tidy up.** Move the imported files to `Statements/Done`. Delete `/tmp` files.

8. **Report** in 4 lines:
   - "Added 58 rows: 52 sorted automatically, 6 from your answers. 2 new words to match saved."
   - "Money in 95,000 · out 71,300."
   - "October: M-Pesa and Equity add up ✅, Cash not checked" (v9: read Home "Does [month] add up?" or Workings; v7: Month-End Check VERIFIED / PROVISIONAL / ESTIMATED). Never claim it adds up yourself.
   - "You're on step 2 (starter buffer). Next: save 8,500 more into your emergency fund."

   First import of a new buyer? Go straight on to the profile (`coaching-modes.md` §1): you now know their income, bills, savings and loans, so most of Setup and My Plan can be prefilled.

## When the script can't help

- **A bank format it can't read:** ask for the CSV or Excel download, or read the table yourself and produce rows in the same 5 columns. Label them ESTIMATED until checked.
- **No statements, only memory:** use the Money Profile interview instead.
- **Cash spending:** statements can't see it. Ask for a rough weekly cash figure and log it as ESTIMATED under their usual categories.

## Never

- Change amounts, or invent rows to make totals match.
- Keep phone numbers, account numbers or receipt codes in notes or words to match. The tools strip them; don't add them back.
- Write outside the white input boxes, into Money In & Out column G, or into the Workings tab.
