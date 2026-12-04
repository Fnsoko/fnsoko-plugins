# Keeping the skill and the planner in step

## Versions

- **v9** stores its version in `Workings!C3` (e.g. "v9 (Dec 2026)"); **v7** in `Workings!C205` (`FNSOKO-PLANNER-v7`). `planner_version()` checks C205 first, then C3 (a `v<number>` there plus a Money In & Out tab). The script lists the versions it supports in `SUPPORTED_VERSIONS`, newest first: today v9 and v7.
- **Policy: the skill supports the current and the previous planner version**, so nobody is cut off the day a new planner comes out. Older planners can still be moved across (`move-to-v9.md`).
- **v9 is read by named ranges** (`SetupAccounts`, `SetupCategories`, `SetupPots`, `SetupLoans`, `PlanGrid`, `SetupYear`, `CountDate`/`CountAcct`/`CountBal`, …) with the Dec 2026 addresses in `V9_NAMED` as a fallback, and Workings figures **by their label** in column B. So inserting rows inside a list, or moving Workings rows, keeps the version. Renaming a label, a named range, a tab, or a Money In & Out column does not.
- **Prefer changes that keep the version.** New help text, new dropdown values the skill doesn't write, and new tabs nothing reads all stay on the same version.
- **Any change that moves an input the skill writes, renames a tab, label or named range, or changes a special category (Move between my accounts, the Fuliza loan type) = a new version.** When you make one:
  1. Set the new version in the planner's Workings C3.
  2. Add it at the front of `SUPPORTED_VERSIONS`, keep the previous version, and drop the one before that.
  3. Update the v9 code in `scripts/fnsoko_tools.py` (`V9_NAMED`, the Money In & Out columns, `_wk_label` labels) and `tests/fixtures/build_v9.py`.
  4. Update `tracker-map.md`, noting where the previous version differs.
  5. Bump the plugin version and release, so marketplace installs update before people get the new planner.

## Before you release a change

1. `python3 tests/run_tests.py` (needs openpyxl). It builds a v9 planner (as .xlsx and as a Google Sheets reads file) and a v7 planner from `tests/fixtures/`, then checks check, sort, write, insights, dashboard and migrate. Every check must pass.
2. Try one real conversation on a fresh copy of the current planner: connect data, profile, plan, schedule.
3. If you changed a prompt or an output format, update `fallback-prompts.md`.

## Adding a new bank or statement format

1. Put an anonymised sample (fake names and amounts) in `tests/fixtures/statements/`.
2. If the header uses new words, add them to `HEAD` in `scripts/fnsoko_tools.py`.
3. Add checks to `run_tests.py`, then run the tests.

## The starter words to match

- Every quarter, look at which payees people are asked about most (from the opt-in usage log or class feedback). Add common merchants to the starter **Words to match** on the master's Setup categories (v9; My Rules in v7).
- Keep rules short and specific; more specific above more general (UBER EATS above UBER).
- Never add personal names to the starter list.

## The usage log (opt-in)

`python3 scripts/fnsoko_tools.py log --folder "My Money" --mode import --rows-auto 52 --questions 6 --step 2 --stuck "chama payout"`

It writes `fnsoko-usage-log.csv` in their folder: month, mode, counts, step, a few words on where they got stuck. No names, no amounts. Only with their yes. Fnsoko collects these only if the person chooses to share the file.
