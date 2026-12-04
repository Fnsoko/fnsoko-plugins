# Move an old planner into v9

For someone on a **v7** (or v6) planner who wants the new one, or who pressed **Fnsoko > Bring in my old planner** in v9 and was told to ask Claude or ChatGPT: *"Move my old Fnsoko planner into my new one."* (That menu item only moves between v8/v9 copies.)

Nothing is changed in the old planner. Everything is written into a fresh v9 copy, and only after they say yes.

## Steps

1. **Get a fresh v9 copy.** They make a new copy from their order page or email and give you both links. If the new copy already has their own rows in it, stop: moving replaces the sample rows, so it must be a fresh copy (or they clear it first).
2. **Read both planners.**
   - Files: use the two .xlsx files.
   - Google Sheets: read the new one into `NEW_READS.json` (`tracker-map.md`, "Reading a v9 planner through Google Sheets"). Read the old one the same way into `OLD_READS.json`: every tab from A1 (Setup, My Money Profile, Money Log, My Budget, My Loans, My Emergency Fund, My Rules, My Goals, Month-End Check, and `Workings!A1:D210` so the version in C205 is there). Named ranges aren't needed for the old one.
3. **Run the move:** `python3 scripts/fnsoko_tools.py migrate OLD --into NEW --out OUT`
   - An .xlsx new planner gives an .xlsx at OUT (it won't overwrite NEW unless they agreed and you pass `--in-place`).
   - A reads file gives Google Sheets writes at OUT.
4. **Show the report before writing.** It lists what moved and two lists to read out:
   - `not_moved`: things with no room (a full list of categories, pots, loans or plan rows). They insert rows **inside** that Setup list, re-read, and run the move again.
   - `check`: things to confirm, below.
5. **On a yes, write.** Send each write with `update_values` (USER_ENTERED). Never write column G of Money In & Out.
6. **Check it with them:**
   - **Every old row went to their main account**, because v7 had no account column. Rows that were really bank or cash can be changed in column E, or left: the month check still works from the balances.
   - **Loans:** "Owed on start date" was worked out as owed today + what the old log repaid this year − Fuliza borrowed. Ask them to compare it with the lender's app and, if they like, fill "Lender says I owe".
   - **Pots and accounts without a starting balance** stay empty: ask for the balance on the start date, or type the figure under **My month-end counts** on My Plan (Date, Account, what's actually in it).
   - Rows the old planner had as Miscellaneous or unsorted come in as **To sort**.
7. **Point their phone at the new planner.** The SMS shortcut or MacroDroid macro still sends to the old planner's link. They switch on the script in the new copy (**Fnsoko > Connect my phone (SMS)**) and paste the new `/exec` link into the shortcut or macro (`sms-inbox.md` Part 1). Update any scheduled task to the new planner too.
8. Finish with Home: what the month looks like, whether it adds up, their Ladder step and one next move. Tell them to keep the old planner as it is for reference.
