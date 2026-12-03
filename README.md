# Fnsoko Money Skills

Money skills for your AI, from Fnsoko Literacy Hub. They help you **know your numbers** and climb the **Money Ladder**: budgeting, saving, clearing debt, and growing your money. They're built for Kenyan money (M-Pesa, Fuliza, chamas, SACCOs, HELB) and the **Fnsoko Money Planner**.

> Fnsoko is not a financial adviser. These skills explain options and do the maths. Every decision is yours. They never recommend a specific fund, bank, lender or app.

## What's inside

```
fnsoko-plugins/                       ← marketplace "fnsoko"
└── plugins/
    └── fnsoko-money-skills/          ← plugin "Fnsoko Money Skills"
        └── skills/
            └── fnsoko-money-coach/   ← skill
```

| Skill | What it does |
|---|---|
| `fnsoko-money-coach` | Sets you up data first: connects your M-Pesa and bank SMS and imports your statements so your planner fills itself, then builds your profile from what it sees and asks only about the gaps. Plans and reviews your month, helps with your emergency fund, debt payoff, goals and retirement, and can move an old planner into the new one. Gives you something back too: a weekly check-in, what-ifs, money leaks and your money dashboard (this month, debt-free date, emergency fund, goals, year, net worth and future). Supports the v9 planner (Dec 2026) and v7. Works with the planner's SMS automation: when you import a statement, it skips anything your SMS already logged, and it coaches you towards 50/30/20 one Future step at a time. Always ends with your Money Ladder step and your one next move. |

New skills get added to Fnsoko Money Skills over time.

## Step 1: Get the Fnsoko Money Planner

**[Make your own copy of the Fnsoko Money Planner](https://docs.google.com/spreadsheets/d/1mrwU5XZhVREIratO49QUjQzJqZSXxQ9JJP2mJ8HCiig/copy)** (Google Sheets). To use it in Excel instead: File → Download → Microsoft Excel.

## Step 2: Install the skills

### Claude Code

```
/plugin marketplace add Fnsoko/fnsoko-plugins
/plugin install fnsoko-money-skills@fnsoko
```

Then turn on updates, once: run `/plugin`, open the **Marketplaces** tab, pick **fnsoko**, and choose **Enable auto-update**. (Claude Code leaves auto-update off for marketplaces outside Anthropic's own.)

### Claude.ai and the Claude desktop app (recommended: updates itself)

Add the Fnsoko marketplace once and new versions reach you on their own. The plugin is saved to your Claude account, so it also works in Cowork and Claude Code.

1. In Claude, open **[Customize → Plugins](https://claude.ai/customize/plugins)**.
2. Click **Add → Add marketplace** and paste `Fnsoko/fnsoko-plugins`.
3. Turn on **Sync automatically**, so updates arrive without you doing anything.
4. Add **Fnsoko Money Skills**.
5. Start a chat and say: *"Help me get started with my money."*

In the desktop app, [this link](https://claude.ai/desktop/customize/plugins/new?marketplace=Fnsoko/fnsoko-plugins&plugin=fnsoko-money-skills) fills in the marketplace for you.

### Claude.ai: upload the skill instead (doesn't update)

Only if you can't add a marketplace. An uploaded skill is a fixed copy: to get a newer version you have to upload it again.

1. Download [`fnsoko-money-coach.zip`](https://github.com/Fnsoko/fnsoko-plugins/releases/latest/download/fnsoko-money-coach.zip).
2. In Claude, open **Customize → Skills** (on older versions: **Settings → Capabilities → Skills**), upload a skill, and pick the zip. Don't unzip it first.

### ChatGPT

ChatGPT supports the same open skill format ([Agent Skills](https://agentskills.io)).

1. Download [`fnsoko-money-coach.zip`](https://github.com/Fnsoko/fnsoko-plugins/releases/latest/download/fnsoko-money-coach.zip).
2. In ChatGPT, open **Skills → Create → Upload from your computer**, and pick the zip. On some workspace plans, an admin has to turn Skills on first.

No Skills option? Use the copy-paste prompts in [`fallback-prompts.md`](plugins/fnsoko-money-skills/skills/fnsoko-money-coach/references/fallback-prompts.md) instead.

### Other AI tools

Any tool that supports Agent Skills can use the `plugins/fnsoko-money-skills/skills/fnsoko-money-coach` folder as it is.

## Automate your money messages (optional)

Your phone can send every transaction SMS (M-Pesa, your bank, Airtel Money…) straight into your planner. The planner sorts the standard ones by itself; Claude or ChatGPT sorts the rest on a weekly (or daily) schedule and sends you a short check-in. On a paid Claude plan, scheduled tasks in the Claude app (Cowork) run in the cloud, so the check-in arrives even when your computer is off. In ChatGPT, use **Scheduled tasks** (say "do this every Sunday evening" after a check-in).

1. Copy the **[SMS-ready Fnsoko Money Planner](https://docs.google.com/spreadsheets/d/1mrwU5XZhVREIratO49QUjQzJqZSXxQ9JJP2mJ8HCiig/copy)**. It includes the SMS Inbox tab and its script.
2. In your copy: **Extensions → Apps Script → Deploy → New deployment → Web app** (Execute as Me, Who has access Anyone). Copy the link ending in `/exec`, and keep it private.
3. **iPhone:** add the **[Fnsoko SMS Inbox Automation shortcut](https://www.icloud.com/shortcuts/44261bde5e94486da4ed7bfb3a656878)** and paste your `/exec` link when asked. Then make one automation per keyword: **Automation → Message → Message Contains** `M-PESA` (another for your bank's name) → Run Immediately → Run Shortcut.
   **Android:** install **MacroDroid** and add a macro: trigger **SMS Received** containing `M-PESA` (one more trigger per bank), action **HTTP Request**, POST to your `/exec` link with a text/plain body of `[sms_message]`. Set MacroDroid's battery use to **Unrestricted**. Tested on a real Android phone (Nov 2026); menu names vary a little by phone.
4. In Claude, turn on the **Google Sheets** and **Gmail** connectors and say: *"Help me set up my SMS inbox."* The skill walks you through the rest and offers to schedule it.

## Privacy

Never share passwords, PINs, one-time codes, ID numbers, or full account or phone numbers with any AI. If your statement PDF is locked, unlock it yourself first. The skill will never ask you for these.

## Updates

| How you installed | How you get updates |
|---|---|
| Claude.ai or desktop app, through the marketplace | Automatic with **Sync automatically** on. To pull the latest right away: **Customize → Plugins**, open the Fnsoko marketplace, **Check for updates**. |
| Claude Code | Automatic once **Enable auto-update** is on (see above). To update now: `/plugin marketplace update fnsoko`. |
| Uploaded zip (Claude.ai or ChatGPT) | No automatic updates. Download the newest zip and upload it again. |

Already uploaded the zip to Claude? Remove that skill under **Customize → Skills**, then add the marketplace as above so you never have to re-upload.
