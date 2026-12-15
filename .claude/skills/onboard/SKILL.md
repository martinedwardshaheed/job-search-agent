---
name: onboard
description: First-run onboarding for a new candidate. Interviews the candidate, turns their CV into a verified profile, captures target markets, roles, locations and salary, sets their guardrails (how much the agents may do without asking), connects email and LinkedIn the way they choose, builds their neutral CV and prepares the first run. Use when candidate/profile.yaml does not exist, or when the candidate says "set me up", "onboard me" or "start over".
argument-hint: "[resume]  (continue an onboarding that was interrupted)"
---

# Onboarding a candidate

You are setting up a job search for a real person. Two principles:

1. **Ask, don't assume.** Every fact, preference and permission comes from the
   candidate. Use the AskUserQuestion tool for choices; plain questions for facts.
   Ask in small batches (3–6 questions), never a wall of questions.
2. **Nothing unconfirmed goes into `profile.yaml`.** Extract, show, confirm.

Keep progress in `candidate/state/onboarding.md` (step reached, answers so far)
so `/onboard resume` can continue after an interruption.

---

## Step 0 — Prepare
1. Run the self-test for the runtime you are in: `python tools/selftest.py` in
   Claude Code, `python tools/selftest.py --runtime codex` in Codex (it never needs
   the Claude CLI). If it fails, show the fix it prints and stop until it passes
   (setup isn't finished; point to README → Setup, or README → Using OpenAI Codex).
2. If `candidate/profile.yaml` already exists, ask: continue editing it, or start
   over (back up the old `candidate/` to `candidate-backup-<date>/` first)?
3. Run `python tools/init_candidate.py`. It creates the `candidate/` folders and
   copies the templates. It never overwrites existing files.
4. Tell the candidate in two sentences what happens next and roughly how long it
   takes (about 30–45 minutes; they can stop and `/onboard resume` any time).

## Step 1 — Who they are (→ profile.yaml)
1. Ask them to put their current CV (PDF or DOCX) into `candidate/inputs/`, plus
   anything else useful: LinkedIn PDF export, certificates, experience letters,
   portfolio links.
2. Read everything. Draft `profile.yaml`: identity, work authorisation,
   availability, languages, experience (every bullet), education, certifications,
   awards, skills.
3. **Confirm in batches.** Show each section and ask: correct? anything missing?
   anything overstated? Pay special attention to:
   - exact start/end dates (month + year), current employment status
   - numbers in bullets: keep only numbers the candidate confirms
   - language levels in their own words
   - right to work per country, visa type and expiry, sponsorship need
4. Compute `tenure_statements` from the confirmed dates (exact years and months,
   no rounding) and show them for approval.
5. **Gaps.** Ask: "Which requirements do job ads in your field often ask for that
   you don't have?" Add the common gaps for the role family (e.g. budget ownership,
   a certification, a tool, a methodology, years). For each, agree the honest
   standard answer, the yes/no or years answer for screeners, and the keywords that
   trigger it. These answers will be used identically everywhere.
6. `lead_titles` (titles they may truthfully lead with) and `never_claim_titles`.
   Also agree a few `headline_extras`: short phrases they're happy to see in a CV
   headline beyond their titles, certifications, skills and languages (e.g. "Power BI
   Dashboards", "7 years in telecom"). The CV builder refuses any headline part that isn't
   one of these known phrases, so a headline can never claim something unconfirmed.
7. Salary: currency, period, last salary (or "prefer not to say"), ask range,
   single number for forms.
8. Private fields (DOB, photo, marital status, military status where relevant):
   record only if they agree, and note which markets they're OK printing them for.

## Step 2 — What they want (→ targets.yaml)
Ask, with options where sensible:
- **Markets.** Which countries/regions? (Shipped packs: `gulf`, `egypt`, `europe`,
  `uk`; anything else gets researched.) More than one is fine.
- **Locations.** For each acceptable city: on-site / hybrid / remote? Hard-reject
  cities? Remote from anywhere? Willing to relocate, and where?
- **Roles.** Lead titles, adjacent titles, titles to avoid (e.g. ones that anchor
  a low salary band in that market; explain this using the market pack).
- **Seniority.** The most years-required they would still apply to.
- **Industries** to prefer or avoid. **Companies** to target or exclude (current
  employer, past bad experiences).
- **Salary floor** per market.
- **Differentiators** to score (languages, certifications, clearances, domain).
- **Document languages** they can work and be interviewed in.
- How many good roles per run they want to see.

## Step 3 — Market packs
For each chosen market:
- If `markets/<id>.md` exists: show `last_reviewed`. If older than 90 days, or the
  candidate's role family isn't covered well, offer a refresh via `market-researcher`.
- If it doesn't exist: dispatch `market-researcher` to build it (country-level for
  Europe, e.g. `europe-de`). Summarise the key points to the candidate,
  especially work-authorisation and the title-anchoring advice.

## Step 4 — Browser and connections (→ browser.yaml, guardrails.yaml: email, linkedin)

**4a. Browser.** First say, in plain words, before showing any options:

> "This choice decides **whether the agents apply for you**. The first four options
> are all automatic: the agents find jobs, fill in the forms and submit (within the
> guardrails you'll set next). They only differ in *which* browser they use. Only
> the last option is manual: you'd do every application yourself."

Then ask (AskUserQuestion, recommended option first), with these exact descriptions
(details in `playbooks/browser.md`):

| Option | Applies for you? | Description to show |
|---|---|---|
| **Separate browser window** (recommended) | ✅ Yes | The agents get their own Chrome window and apply there. You log in to your accounts in that window once; it remembers. Can be Edge/Firefox instead. |
| **My own Chrome/Edge** | ✅ Yes | The agents apply inside your normal browser, in their own tab group, so no second login. Needs the free "Playwright Extension". Don't use those tabs while they work. |
| **A browser I start myself** | ✅ Yes | Advanced (remote debugging). Only if you know you need it. |
| **Claude in Chrome** | ✅ Yes | Only if you already use Anthropic's Claude in Chrome extension. It may ask you to attach the CV yourself on some forms. |
| **No automation (manual)** | ❌ **No** | The agents find jobs and write your CVs and answers, but **never fill in or submit anything**. You apply yourself from a "fill sheet". Job search is weaker (no LinkedIn or logged-in job boards). |

**If they pick manual, confirm before applying it.** Ask once more, plainly:
"Just to be sure: with manual mode **the agents will not apply to any job for
you**. You'll fill in and submit every application yourself. Is that what you
want?" Options: "Yes, I'll apply myself" / "No, I want the agents to apply
(separate browser window)". Only on an explicit yes run
`python tools/browser_setup.py set manual --confirm-manual`. Record the choice in
`candidate/lessons.md` with the date.

Apply it with `python tools/browser_setup.py set <engine> [options]` (it prints
the next steps), and tell the candidate to **restart Claude Code** when onboarding
finishes, so the browser tools reload.
**In Codex:** run `python tools/browser_setup.py --runtime codex set <engine> [options]`
instead. It writes `browser.yaml` and prints the exact `[mcp_servers.playwright]`
block for Codex's `config.toml` (it never calls Claude Code). Claude in Chrome is not
available in Codex. Apply the block, restart Codex, and re-run
`python tools/selftest.py --runtime codex`: it reports any mismatch between Codex's
browser config and `browser.yaml`. Then continue with 4b in this session.
Logins happen after the restart if the engine changed.

**4b. Connections.** Ask how the agents should reach each of these, explaining the trade-off in one line:
- **Email:** `browser` (webmail in the automation browser; works with any provider) ·
  `connector` (Gmail/Outlook connector, if they've installed one; cleaner) ·
  `none` (they paste anything relevant).
- **LinkedIn:** `browser` (their own session in the automation browser) ·
  `mcp` (the LinkedIn MCP server, if installed in setup) · `none` (drafts only).
  **State the risk once, plainly:** automated LinkedIn activity can get an account
  restricted; the agents pace themselves, but the risk is theirs to accept.
- For `browser`, open each site in the agents' browser (whichever engine was chosen
  in 4a) and let **them** log in. Never ask for or store their passwords. In
  `manual` mode, skip this.

## Step 5 — Guardrails (→ guardrails.yaml)
Explain the three modes in plain words, then ask which one they want:
- **Approve each phase** (recommended to start): agents research freely and stop
  for approval at the shortlist, documents, submission and outreach steps.
- **Autopilot:** agents apply to anything that passes their rules, score floor and
  daily limits, then report. Best after a few supervised runs.
- **Approve every action:** agents ask before every external action.

Then go through, and let them change any of:
- per-phase `approvals` (show the defaults for their mode)
- `limits`: score floor (explain why 70), applications/day, LinkedIn caps (explain the restriction risk)
- `channels`: company portal first; Easy Apply never/fallback/allowed; agencies
- `email.who_sends`: they send (agent drafts) or the agent sends
- `pauses`: holidays, travel, offer-decision periods (suggest the market's holidays)
- `custom_rules`: "Any rule of your own the agents must always follow?"
- `updates`: auto (recommended: newest version at each session start), ask, or off

Read back the final guardrails in plain language and get an explicit "yes".
Remind them the non-negotiable rules apply in every mode (CLAUDE.md).

## Step 6 — CV audit, CV engine and neutral CV
1. **Audit their CV** against the confirmed roles and markets (Step 2), before
   anything is built. `python tools/cv_audit.py scan candidate <their CV>` lists what
   the file itself shows (sections, dates, contact details, bullets with no figure,
   layout features some parsers read badly). Write `candidate/cv/audit.yaml`
   (format: `templates/cv-audit.template.yaml`): findings on positioning, clarity,
   relevance, evidence, dates, structure and formatting, each with the CV section,
   `fact` (only they can confirm it: a question) or `editorial` (a recommendation),
   priority, proposed change and why. A missing metric is a question, never a
   number you supply. Run `python tools/cv_audit.py check candidate cv/audit.yaml`
   until it isn't `INVALID`, then show them its printout and ask the questions.
   Answers that are facts go into `profile.yaml` in their words. Record each
   `decision`; `check` says `READY` when none is open.
2. Ask: **clean template** (generated from the profile) or **their own layout**
   (their Word CV as the template; only text changes)? Set `layout` in the audit:
   for `own`, its `layout_review` gives each observed parsing risk, the tradeoff and
   your recommendation. Never claim any layout works with every ATS. Record the
   choice in `candidate/cv/settings.yaml`. For `own`, they must provide a .docx;
   check that `tools/build_cv.py` can map its sections (`--inspect`) and agree the mapping.
3. Build the **employer-neutral CV** (variant `neutral`) with `cv-tailor`, applying
   the accepted changes, convert, verify, and show it next to the audit and anything
   still unresolved. Iterate until they approve. This is the CV for job-board
   profiles and Easy Apply. Write the `CARRY FORWARD` lines that `check` prints
   (accepted changes, unresolved limitations) to `candidate/lessons.md` for tailoring.
4. Job-board hygiene: ask which boards hold an old CV of theirs. Old CVs often
   still say "present" for a job they've left. Offer to update them (a
   `profile_edit` action, so follow the guardrails).

## Step 7 — Finish
1. Write `candidate/lessons.md` with any standing instructions they gave.
2. Summarise: markets, targets, guardrail mode, connections, CV.
3. Offer the first run: `/job-search`. Explain the loop options from
   `docs/ORCHESTRATION.md`, e.g. `/loop 4h /job-search` for a self-paced day, or
   `/loop /job-search` to let the agent choose the pace. Explain `/today` for their daily tasks.
4. Mark onboarding complete in `candidate/state/onboarding.md`.
