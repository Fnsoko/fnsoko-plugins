# Coaching modes

## §1 Profile: prefill from the data, then ask only what's missing

This comes **after** their money data is connected (SMS and/or a statement), so it starts from facts. If there's no data yet (they'd rather talk first, or have no statement), run the interview from scratch with the same rounds.

### Step 1: prefill from what the data shows

From the imported month(s) and anything already in the planner, draft:
- **Income:** each source, how much, which day it lands (the salary credit date is their payday).
- **Must-pay costs:** rent, utilities, school fees, family support, loan repayments: the amounts and the days they go out (due days).
- **Everyday spending:** each category's monthly total, from a **low** month if there's more than one.
- **Pots:** money going to an MMF, SACCO, chama or pension, and anything coming back.
- **Loans:** Fuliza and mobile loans drawn and repaid, other repayments seen.
- **Accounts:** every account that showed up (M-Pesa, each bank, cash).

Show it as one short table per block, each figure labelled KNOWN (seen in the data) or ESTIMATED, then **the key number**: usual money in minus usual money out.

### Step 2: the interview, for the gaps only (up to 5 rounds, 3 questions each)

| Round | Ask about (skip what the data already answers) |
|---|---|
| 1 The basics | Name, age, payday, is income irregular?; main money challenge; a low month's income |
| 2 What must go out | Bills the data can't see (paid in cash, paid by someone else, yearly); loans and what they still owe (the lender's app figure), the interest rate; people they support |
| 3 Everyday life | Cash spending (a rough weekly figure); subscriptions; what they'd call a want |
| 4 What they have | Balances in each pot today; emergency fund; cash in hand |
| 5 Where they're going | One goal (amount, date); what happens to extra money; what they're open to |

After **every** round: the tables (labelled), the key number, one or two findings in plain words ("Bills are only 13% of income, so most money goes elsewhere"), new words explained, a "still to check" list, and the next 3 questions. If they say the rounds are done, stop asking.

### Step 3: write it where it belongs (show first, write on a yes)

**v9 (Google Sheets reads, or the file):**
- **Setup, About me:** C6 name, C8 year, C9 payday, C10 age, C11 irregular (Yes/No).
- **Setup, My accounts** (`SetupAccounts`): every account, its type, the balance on the day their records begin and that date. A statement import already filled these where they were empty.
- **Setup, My categories** (`SetupCategories`): add any category they need (Group Income / Bills / Everyday, Need or want, due day) and **Words to match** for payees they pay often. Keep "Move between my accounts" (Transfer).
- **Setup, My savings pots** (`SetupPots`): each pot with its type (one typed **Emergency fund**), balance on the start date, and a target and date for goals.
- **Setup, My loans** (`SetupLoans`): each loan, type, owed on the start date, interest % a year (a monthly rate × 12; Fuliza: ask them to check the current fee in the app), and "Lender says I owe" with the date if the app shows a different figure.
- **Setup, big-picture choices** (optional, `SetupChoices`): emergency fund months, extra loan payment, which loan first, retirement age and income, return and inflation assumptions. Leave them empty when they have no view: the planner has sensible defaults.
- **My Plan:** the usual month for each category (from a low month; irregular income at 0 or a realistic low), and only the months that differ.
- Write only white boxes, matched by name. Never type over a formula, a header or the grey "↑ Need more rows?" lines. A list that's full needs a row inserted **inside** it (right-click > Insert 1 row above): ask the person to do it, then write.
- Afterwards read Home back (the Ladder step, money in vs plan, the emergency fund months) and say it in one sentence, so they see it landed. Say which boxes you filled and which you left empty.

**v7:** show the final profile in My Money Profile's layout and ask "Shall I fill this in for you?". On a yes, write it into the Profile's **white boxes only** (cells in `tracker-map.md`, v7 Input cells): Why I'm doing this (C15:C17), Money coming in (C:G of rows 23-72), Must pay (C:F of rows 78-137), Money I owe (C:G of rows 143-150, with "per month" or "per year" in G, and the rate as a percentage like 4%), Savings & goals (C:G of rows 157-168, plus C156 for what the emergency fund holds now), My money rules (C172:C175) and Still to find out (C179:C183). A name they need that isn't on the Profile yet: add it on Setup first, ask them to run Fnsoko > Tidy my lists, then write the amounts. Match every line to the name in column B; never type over column B or a formula. Put KNOWN, ESTIMATED or UNKNOWN in each "How sure?" box, and today's date in **Last checked (C6)**. Then read the four totals at the top back.

**Not connected, or they'd rather type it:** give the result in the planner's layout, ready to type or paste.

Leave a box empty when they gave no answer; never write a guess.

Run these checks as facts arrive: the leak; emergency cover; whether stated income matches the assets behind it (e.g. bond size × rate ÷ 2 per payout); lumpy income turned into a monthly average, with a warning that it arrives in lumps.

## §2 Plan the month

1. Start from a **low month** of income. Variable income counts as 0 unless they give a realistic low figure.
2. Order: must-pay → minimum debt payments → savings and goals (emergency fund first) → everyday → buffer.
3. Every shilling gets a job. Show money left or the gap.
4. Never drop a required bill to make it fit. For a gap, give up to 3 choices.
5. Show the planned 50/30/20 split. Plan Future at least at their **Future step** (v9: Home "Your next target", Workings "Future aim for now"; v7: My 50-30-20 D12, or the suggestion), and show how far that is from the 20% guide, without pressure.
6. Output a table that matches the planner's budget sections (v9: My Plan's five lists, with pots and loans from Setup; v7: My Budget) and their Setup categories. Label it ESTIMATED if any input is a guess. With the planner connected, show the table and ask before writing; on a yes, write the amounts: v9 into My Plan's usual month (C) and only the months that differ (D..O); v7 into My Budget's white boxes (never the green ones: those come from My Money Profile, so change them there). Otherwise give the table to type in.

## §3 Month-end review

1. **Does it add up?** v9: Home "Does [month] add up?" shows each account as Adds up, Something's missing (where to look: a fee, cash, a small send) or Not checked (for cash and accounts without SMS or a statement, type the figure under **My month-end counts** on My Plan (Date, Account, what's actually in it)). v7: the Month-End Check: VERIFIED, PROVISIONAL (with the amount not logged) or ESTIMATED (no balances). Never call a month verified yourself.
2. **Plan vs actual** where both exist. The 3 biggest differences.
3. **50/30/20, the Future step** and the **lifestyle check** (this month vs the 3 months before). Say Future against their step, then against the 20% guide, in shillings. If they reached their step two months in a row, suggest the next one (+3 points, up to 20%); they type it on My 50-30-20 D12 or leave it empty for the planner's suggestion. Needs over 50% are information, not something to cut. If Wants grew faster than income, name it as lifestyle creep, kindly.
4. **Ladder**: the step and one next move.
5. **Insights** (`insights.md`): run `insights --month YYYY-MM` and add the leaks, the health-check trend and one what-if. Close with the **month letter** (`insights.md` §3).
6. **One lesson, up to 3 actions with dates.** Short answers to copy into the monthly check-in (v9: bottom of My Plan; v7: the reflections at the bottom of Month-End Check): priorities, what went well, what to do better.
7. **Raise or extra money coming?** Decide the split before it arrives (e.g. at least half to Future), using the raise planner (v9: Setup big-picture choices, shown on My Big Picture; v7: My 50-30-20).
8. **Life changed** (new job, loan, baby, move)? Update the profile: old value → new value, then which tabs to update.

## §4 Protect and grow

- **Starter buffer** (1 month of essentials) before attacking debt; the **full emergency fund** (3-6 months) after expensive debt is cleared.
- **Emergency fund:** it lives somewhere safe and quick to reach. Explain the options and how to check a provider is licensed; don't name one.
- **Debt:** list every loan with its rate and whether it's per month. Convert to yearly. Minimums on all; extra on the target loan. Avalanche (least interest) vs snowball (quick wins): they choose. The planner does the schedule (v9: Setup "Which loan do I clear first?" and the extra amount, shown on My Big Picture; v7: My Loans).
- **Goals:** monthly amount = (target − saved) ÷ months left. v9: a pot with a Target is a goal, and every Money Out row on that pot counts. v7: a goal named on My Goals plus a Savings category with the same name means Money Log savings count automatically.
- **Retirement / not needing to work:** use My Big Picture's "My future" (v9) or My Future (v7). Explain the result: the pot in today's money, the income it could pay, the gap, and the extra needed each month. Show what changes with 5 more years or 10% more a month. Always ESTIMATED.
- **Long-term passive income goals** (e.g. "500,000 a month by 35"): convert to future money, work out the pot needed, compare paths (habits only, plug the leak, add income). Say honestly when saving alone can't close the gap, and name the levers: income, time, returns, target.
