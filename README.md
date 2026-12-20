# Job Search Agent

A team of AI agents, run in [Claude Code](https://docs.anthropic.com/en/docs/claude-code),
that runs a job search for one candidate. It finds and honestly scores live roles,
tailors CVs and cover letters from verified facts only, applies, networks with
recruiters, chases follow-ups, keeps the pipeline honest and coaches the
candidate through assessments and interviews.

It was built from a real, months-long job campaign in the Gulf. The rules here
are the ones that campaign learned the hard way. It now supports any market:
packs for the **Gulf, Egypt, Europe and the UK** ship with it, and the agent
researches and builds a pack for any other market you target.

**You stay in control.** During onboarding you choose how much the agents may do
on their own, from "ask me before every action" to "apply within my rules and tell
me afterwards". Some rules can never be switched off: nothing is ever fabricated,
no assessment is ever taken for you, no CAPTCHA is solved for you, and nothing is paid.

---

## The Desk developer preview

See the [subscription-first implementation plan](docs/desk/README.md) and [interactive Midnight & Honey prototype](docs/desk/index.html). Open the HTML locally to explore the simulated workflow. No credentials or live accounts are needed.

## Contents

1. [What it does](#what-it-does)
2. [Start here (no technical background needed)](#start-here)
3. [Setup (step by step)](#setup)
4. [First run: onboarding](#first-run-onboarding)
5. [Daily use](#daily-use)
6. [Keeping costs down](#keeping-costs-down)
7. [Guardrails: how much the agent does on its own](#guardrails)
8. [Browser options](#browser-options)
9. [Markets](#markets)
10. [Privacy and safety](#privacy-and-safety)
11. [Repository map](#repository-map)
12. [Troubleshooting](#troubleshooting)
13. [Using OpenAI Codex instead of Claude Code](#using-openai-codex-instead-of-claude-code)
14. [Credits and licence](#credits-and-licence)

---

## What it does

| Command | What happens |
|---|---|
| `/onboard` | Interviews you, turns your CV into a verified profile, sets your targets, markets and guardrails, connects email/LinkedIn the way you choose, audits your current CV against the roles you want, then builds your neutral CV. |
| `/job-search` | **One orchestrated cycle:** inbox → sweep & score → shortlist → tailored CV + letter → apply → outreach → follow-ups → tracker + report. It stops wherever your guardrails say to ask. |
| `/loop /job-search` | Keeps the search moving through the day at its own pace; resumes after your approvals. |
| `/today` | Your personal briefing: deadlines from your inbox first, then what *you* need to do, then a study block aimed at the gaps that actually cost you roles. |
| `/inbox` | Reads job mail (confirmations, rejections, replies, invitations) and updates the tracker. |
| `/follow-ups` | Drafts and sends day-5/day-12 follow-ups; marks day-21 silences. |
| `/weekly-review` | Numbers first: reply rate by channel and market, recurring gaps, and an honest verdict on whether your positioning works. |
| `/prep <company>` | Interview pack or take-home assignment support (with options *you* choose). |
| `/new-market <id>` | Researches and adds a new market (e.g. `europe-de`, `gulf-sa`, `canada`). |
| `/guardrails` | Shows or changes what the agents may do without asking. |

### Recent changes you'll notice

- **Your current CV is audited at onboarding.** Before your neutral CV is built,
  you get prioritised recommendations (positioning, clarity, relevance, evidence,
  dates, structure, formatting), each tied to a section of your CV. Questions only
  you can answer are kept apart from editorial advice. A missing figure is asked
  for, never invented. If you keep your own Word layout, you're shown which parts
  some systems may misread, and the tradeoff. No promises about "every ATS".
- **Every CV sentence cites your facts.** A summary sentence or re-worded bullet
  that adds anything your profile doesn't say isn't built until you confirm that
  exact wording.
- **It keeps itself up to date**, and catches you up on anything new that needs
  you ([Staying up to date](#staying-up-to-date)).
- **Each specialist uses the right model**: the strongest for your CV and answers,
  a lighter one for searching and reports ([Keep the default model](#keep-the-default-model)).
- **Nothing is sent to an employer without a current fit check.** Before the agents
  upload your CV, type into a form or submit, the CV must have passed its check
  against that exact job posting and still be the same file. If the CV, the
  posting or your profile changed since, the application stops until it's checked
  again. This holds even if you already approved the application.

Behind the commands are eight specialist agents (`.claude/agents/`): **job-scout**,
**cv-tailor**, **application-agent**, **outreach-agent**, **pipeline-analyst**,
**career-coach**, **interview-coach**, **market-researcher**. How they fit together:
[`docs/ORCHESTRATION.md`](docs/ORCHESTRATION.md).

---

## Start here

**New to terminals and AI coding tools? Read this first.** You don't need to code.
You'll copy a few lines, press Enter, and then talk to the agents in plain words.

**What you need:** a Windows or Mac computer, about 45 minutes, and a paid
[Claude](https://claude.ai) plan (or an API key). Prefer ChatGPT? The same agents
run in OpenAI Codex with a ChatGPT plan: see
[Using OpenAI Codex](#using-openai-codex-instead-of-claude-code).

### Where you type things

There are only two places, and the first characters tell you which:

| The line starts with… | Type it in… |
|---|---|
| `python`, `git`, `npx`, `claude`, `cd`, `irm`, `curl` | **the terminal** (see below) |
| `/` (e.g. `/onboard`, `/today`) | **Claude Code's chat**, after you've started `claude` |
| `$` (e.g. `$onboard`) | **Codex's chat** |
| plain words ("approve 1,3", "make the summary shorter") | the chat |

**Pick one way to open a terminal**, and use the same one every time:

- **Windows: PowerShell (recommended).** Start menu → type **PowerShell** → open
  *Windows PowerShell*. Every command in this README works here.
- **Windows: Command Prompt (cmd).** Most commands work, but the Claude Code
  installer line is PowerShell-only: type `powershell`, press Enter, then paste it.
- **Mac: Terminal.** Press ⌘+Space → type **Terminal** → Enter. Use `python3`
  wherever this README says `python`.
- **VS Code (easiest if you prefer a window to a black box).** Install
  [VS Code](https://code.visualstudio.com/), then after step 2 below use
  **File → Open Folder…** → choose `job-search-agent` → **Yes, I trust the authors**.
  Open a terminal with **Terminal → New Terminal**: it's already in the right
  folder, and every command here works in it. Run `claude` there (or install the
  *Claude Code* extension from the Extensions panel). For Codex, install OpenAI's
  *Codex* extension.

**Tips that avoid most problems**
- Paste **one block at a time**, press **Enter**, and wait until the terminal shows
  its prompt again before the next one.
- Always run commands **inside the `job-search-agent` folder**. In a new terminal,
  type `cd job-search-agent` first (VS Code's terminal already is).
- After installing Python, Node.js or Claude Code, **close and reopen the
  terminal** so it finds the new program.

### Keep the default model

When Claude Code or Codex asks which model to use, or you see `/model`, **keep the
default (recommended) option**. You never need to type `/model`: each specialist
already picks the right model for its task.

| Specialist | Claude Code | Codex |
|---|---|---|
| cv-tailor, application-agent, outreach-agent, interview-coach (your CV, your answers, your messages) | `opus`, the strongest | your default model, reasoning effort **high** |
| job-scout, pipeline-analyst, career-coach, market-researcher (searching, counting, planning) | `sonnet`, lighter and cheaper | your default model, reasoning effort **medium** |

`opus` and `sonnet` always mean the newest model of that kind, so a new release is
used without any change here. The main session (the one you type to) keeps the
model you started with. If Claude Code says a model isn't available on your plan,
report it ([Reporting a problem](#reporting-a-problem)).

### Staying up to date

This project changes often. You don't need to do anything: at the start of each
session the agent runs `python tools/update.py start candidate`, which moves your
copy to the newest version and tells you in a few lines what changed. If a change
needs something from you (for example the CV audit, for someone who onboarded before
it existed), it lists that as a **catch-up step** and goes through it with you before
the day's work. Say "later" and it asks again in a week.

- It only ever moves forward cleanly: your `candidate/` folder is never touched, and
  if you edited the project's own files, it skips the update rather than overwrite them.
- It waits while an application is half-submitted.
- To choose: `/guardrails` → "ask before updating" or "stop updating yourself"
  (setting `updates: auto | ask | off` in `candidate/guardrails.yaml`).
- To undo the last update: `python tools/update.py rollback candidate`. Updates
  then wait until you run `python tools/update.py apply candidate`.
- If you downloaded a ZIP instead of using `git clone`, it can't update itself:
  download the newest ZIP, or clone it as in [Setup](#2-download-this-repository).

### Permission prompts

Claude Code asks before it runs a command. A few routine ones (the self-test, CV
build and verification, the tracker and the guardrail `check`) are allowed by this
project; the rest ask first, including other checks. Read each prompt: approving a
check is fine. Three prompts are **your yes**, so answer them yourself
every time and **never** choose "don't ask again" for them:
`policy.py approve` (an application or message), `claims.py approve` (a CV
sentence) and `policy.py halt` (stopping for the day).

Then follow **Setup** below, step by step.

---

## Setup

About 30–45 minutes, once. Commands are shown for **Windows (PowerShell)** and
**macOS/Linux (Terminal)** where they differ.

### 1. Install the prerequisites

| Tool | Why | Get it |
|---|---|---|
| **Git** | to download (clone) this repository | [git-scm.com](https://git-scm.com/downloads) |
| **Python 3.10+** | builds and checks CVs, runs the tracker | [python.org](https://www.python.org/downloads/) (Windows: tick "Add Python to PATH") |
| **Node.js 18+** | runs the browser automation and the skills installer | [nodejs.org](https://nodejs.org/) (LTS) |
| **Google Chrome** | the browser the agents drive | [google.com/chrome](https://www.google.com/chrome/) |
| **Claude Code** | the agent runtime (needs a Claude subscription or API key) | see below |

Install Claude Code:

```powershell
# Windows (PowerShell)
irm https://claude.ai/install.ps1 | iex
```
```bash
# macOS / Linux
curl -fsSL https://claude.ai/install.sh | bash
```
(Alternative on any system: `npm install -g @anthropic-ai/claude-code`.)
Check the [Claude Code docs](https://docs.anthropic.com/en/docs/claude-code) if
the installer has changed.

Optional: **LibreOffice** ([libreoffice.org](https://www.libreoffice.org/)). Needed
if you want to keep your own CV design (onboarding step 6) **or** produce documents
in a non-Latin script such as Arabic. The built-in PDF fonts only cover
English/Western European characters.

### 2. Download this repository

```bash
git clone https://github.com/martinedwardshaheed/job-search-agent.git
cd job-search-agent
```

### 3. Install the Python packages

```bash
python -m pip install -r tools/requirements.txt
```
(macOS/Linux may need `python3` instead of `python`.)

### 4. Install the resume skills (third-party, free)

The CV, cover-letter, ATS and interview skills come from
[Paramchoudhary/ResumeSkills](https://github.com/Paramchoudhary/ResumeSkills).
Run this **inside the repository folder**:

```bash
npx -y skills install --agent claude-code
```
This restores all 22 skills at the exact versions pinned in `skills-lock.json`,
so you get the same skills this repo was tested with. They install into
`.agents/skills/` and are linked into `.claude/skills/`. Both are ignored by git,
so nobody commits someone else's code.

To take the newest upstream versions instead:
`npx -y skills add Paramchoudhary/ResumeSkills --agent claude-code --skill '*' -y`
(that also updates `skills-lock.json`).

### 5. Start Claude Code in the folder

```bash
claude
```

- When asked whether to trust this folder, say **yes**.
- When asked to pick a model, keep the **default** ([why](#keep-the-default-model)).
- When asked to approve the **project MCP server "playwright"** (from `.mcp.json`),
  approve it. That's the browser the agents use by default. If you missed the prompt:
  `claude mcp add playwright -- npx -y @playwright/mcp@0.0.87`
- Prefer your own Chrome/Edge, Claude in Chrome, or no automation at all? You'll
  choose during onboarding. See [Browser options](#browser-options).

### 6. Add the document skills (inside Claude Code)

Type these **in Claude Code** (they are slash commands, not terminal commands):

```
/plugin marketplace add anthropics/skills
/plugin install document-skills@anthropic-agent-skills
```
They let the agents read and write Word, PDF, PowerPoint and Excel files. Then
restart Claude Code (`/exit`, then `claude`).

### 7. Optional: email and LinkedIn connections

You'll choose these during onboarding; set up only what you'll use.

- **Email through the browser (default, works with any webmail):** nothing to
  install. During onboarding the agent opens your webmail and *you* log in.
- **Email through a connector:** if you use Claude with a Gmail or Outlook
  connector (claude.ai → Settings → Connectors), Claude Code signed in with the
  same account can use it. Check with `/mcp` inside Claude Code.
- **LinkedIn through the browser (default):** you log in during onboarding.
- **LinkedIn MCP server (optional):** gives the agents structured LinkedIn search
  and messaging. ⚠️ Automated LinkedIn activity can get an account **restricted**.
  The agents pace themselves (~20 connection requests and ~25 messages a day), but
  the risk is yours. Needs [uv](https://docs.astral.sh/uv/):
  ```bash
  uvx mcp-server-linkedin@latest --login     # sign in as the CANDIDATE
  claude mcp add linkedin -- uvx mcp-server-linkedin@latest
  ```
  If the login later fails with *"Another LinkedIn MCP client is using the
  browser"*, close Claude Code (it holds the browser profile), then run the
  `--login` command again.

### 8. Check everything

In the terminal, in the repository folder:

```bash
python tools/selftest.py
```

It checks the prerequisites, then builds, converts and verifies a CV for a
**fictional** sample candidate, confirms the builder refuses an invented fact, and
tests the tracker. Fix anything marked `FAIL` (it prints the fix). `WARN` items
are optional.

### 9. Onboard

In Claude Code: **`/onboard`**. See the next section.
(Using OpenAI Codex? Follow [Using OpenAI Codex](#using-openai-codex-instead-of-claude-code) instead of steps 5–6.)

---

## First run: onboarding

`/onboard` takes 30–45 minutes and can be paused (`/onboard resume`). It asks;
it doesn't assume.

1. **Your CV and documents** → put them in `candidate/inputs/`. The agent drafts
   your profile and **confirms every section with you**: dates, numbers, language
   levels, right to work.
2. **Your gaps.** You agree honest standard answers for things you don't have
   (e.g. "budget ownership: No"). They are used identically with every employer.
3. **What you want:** markets, cities and work arrangements, roles, seniority,
   salary floor, industries, companies to target or exclude, document languages.
4. **Market packs:** existing packs are checked; new markets are researched.
5. **Browser and connections:** which browser the agents use (see
   [Browser options](#browser-options)), and how they read your email and use
   LinkedIn (browser, connector/MCP, or not at all). You do every login yourself.
6. **Guardrails:** how much the agents may do without asking (next section).
7. **Your CV audit:** before anything is built, your CV is reviewed against the roles
   and markets you chose: positioning, clarity, relevance, evidence, dates, structure
   and formatting (including what makes some systems misread the file). You get
   prioritised recommendations, each with the section it's about and why, kept apart
   from the facts only you can confirm. A missing figure is asked, never made up.
   Nobody can promise a layout works with every applicant-tracking system, so the
   audit doesn't.
8. **Your CV engine:** a clean generated template, or your own Word design (with the
   tradeoffs of keeping it). Then your employer-neutral CV is built and you approve it,
   with the audit and any open questions in front of you. What you accepted, and what
   stays unresolved, is kept for later tailoring.

Everything personal is written to `candidate/`, which is **never committed to git**.

---

## Daily use

The simplest day:

```
/today                 ← what's due for you (inbox first)
/job-search            ← one full cycle; approve what it shows you
```

Or let it run:

```
/loop /job-search      ← self-paced: continues after each of your approvals
```

Approvals are plain replies: `approve 1,3`, `skip 2`, or an edit ("make the
summary shorter"). Weekly: `/weekly-review`. Before an interview:
`/prep <company>`.

---

## Keeping costs down

Every run uses tokens from your Claude or OpenAI (Codex) plan. The agents are built
to spend them on the work, not on overhead, and **nothing here lowers the quality
of your CVs, answers or applications**.

**Where the tokens go**
- **Starting an agent.** Each specialist starts fresh and reads the rules, its
  instructions and the files it needs (your profile, guardrails, targets, market
  pack, a playbook): an estimated 7,300–13,200 tokens on the sample candidate.
  `python tools/token_budget.py --runtime claude|codex` shows the estimate per agent,
  what stood in for your own files, and what it can't count (your tracker rows, run
  state); the tests keep it within budget.
- **Reading web pages.** A whole-page snapshot of an application page can be several
  thousand tokens. The agents read a page whole when it first loads, on the review
  page and on the confirmation; otherwise they read the form or search the page, and
  after every Next or upload they search the whole page for errors
  (`playbooks/browser.md`). On the local mock application site that read about a
  quarter less than whole-page reads at every look, with the same uploads, one
  submission and nothing missed ([benchmarks](docs/BENCHMARKS.md)).
- **Files that grow.** Your tracker and outreach log get longer every week. The
  agents read short summaries instead of the whole files: `tracker.py seen` (one line
  per application, ~5× smaller on a 200-row tracker) and `outreach_log.py index` (one
  line per person, ~10× smaller on 150 messages). They open the full record of a
  company or person only when they act on it, and duplicate checks use the same
  rules as before ([benchmarks](docs/BENCHMARKS.md)).
- **Work the browser already did.** The scout saves each shortlisted posting once
  (`postings.py`), and the CV and interview agents read that copy instead of opening
  the page again; it also survives the employer taking the posting down. After an
  application, the agent keeps a map of that site's form (`form_map.py`: pages,
  field labels, where errors appear; never answers or personal data, which `check`
  refuses). The map is only a guide: every page is still read whole and filled field
  by field, and the page wins. These savings are not measured.
- **Repeated rounds.** Each round (a `/loop` firing in Claude Code, a run or an
  automation in Codex) re-reads your state and may start agents.

**Check your usage**
- **Claude Code:** `/context` shows what fills the current conversation, `/cost` a
  session's tokens and cost on API billing, `/usage` your plan's limits. `/help`
  lists the commands your version has.
- **Codex:** `/status` in the Codex CLI shows the session's settings and token use
  *as that version displays it*; that's a display, not a measurement, and not your
  bill. Measured input, cached-input and output tokens come from `codex exec --json`
  (its `turn.completed` usage events): `tools/bench/codex_bench.py` runs and reads
  them ([benchmarks](docs/BENCHMARKS.md)). What you're billed is on your OpenAI
  account or ChatGPT plan page.

**Habits that save tokens without changing results**
- **Answer approvals in one go** (`approve 1,3,4`) rather than one per message: each
  reply wakes the orchestrator.
- **Pick a pace that fits your day.** Claude Code: `/loop 3h /job-search` is plenty
  for most searches; don't leave a short loop running overnight (`/loop` stops when
  you close the session). Codex: run `$job-search` when you want a round, or set a
  Codex automation on a schedule you'd check anyway.
- **A fresh session between unrelated tasks** (e.g. after interview prep, before a
  search round): `/clear` in Claude Code, a new session in Codex. Nothing is lost:
  runs resume from `candidate/state/`.
- **Keep `lessons.md` to rules, not stories.** Most agents read it on every run.
- **Paste, don't browse, when you already have it.** If you have the job description
  or a recruiter's email open, pasting it is cheaper than an agent finding it.

**Savings that can cost quality (not recommended)**
- Changing the specialists' models. They already use a lighter model where it costs
  nothing in quality (searching, counting, planning) and the strongest where it
  matters (your CV, answers and messages). In Codex, a cheaper model for the whole
  session (`-m`/`/model`) would also run the agents that tailor your CV and answer
  screening questions.
- Skipping the inbox check, the review-page check or the follow-up step. These
  exist because expired invitations and wrong uploads cost more than any token.

**For contributors:** `python tools/token_budget.py --detail` (add `--runtime codex`)
breaks down what each agent and skill loads; the tests fail if a change pushes one
over its budget. Changes to how agents read pages or files are checked on the mock
site before they ship (`docs/BENCHMARKS.md`): same questions, answers, uploads,
errors, approval checks and one confirmation, and the token figures for Codex.

---

## Browser options

The agents need a browser for job boards, application forms, LinkedIn and webmail.
You pick one of these during onboarding and can change it any time.

> **This choice decides whether the agents apply for you.** The first four options
> are all **automatic**: they only differ in *which* browser is used. The last one,
> **manual**, means the agents never fill in or submit anything. If you want
> automatic applying and aren't sure, pick the first option.

| Option | Applies for you? | Command | Good for |
|---|---|---|---|
| **Separate browser window** *(default, recommended)* | ✅ Yes | `python tools/browser_setup.py set playwright-profile` | Most people. The agents get their own window and profile; you log in there once and it remembers. Add `--browser msedge` (or `firefox`, `webkit`) for another browser, `--headless` to hide it after your logins are done. |
| **Your own Chrome or Edge** | ✅ Yes | `python tools/browser_setup.py set playwright-attach` | No second login. Install the **Playwright Extension** from the Chrome Web Store; the agents work in their own tab group inside your browser. Leave those tabs alone while they run. |
| **A browser you start yourself** | ✅ Yes | `python tools/browser_setup.py set playwright-cdp --cdp-endpoint http://localhost:9222` | Advanced: connects to a browser started with remote debugging. |
| **Claude in Chrome** | ✅ Yes | `python tools/browser_setup.py set claude-in-chrome` | If you already use Anthropic's Chrome extension. If it can't upload a CV into a form, the agent asks you to attach it. |
| **Manual (no automation)** | ❌ **No** | `python tools/browser_setup.py set manual --confirm-manual` | Only if you want to do every application yourself. The agents still find jobs, write your CV, cover letter and answers into a "fill sheet", and track everything, but **you** fill in and submit each form. Job search is weaker (no LinkedIn or logged-in boards). |

**"Why isn't it applying for me?"** You're probably in manual mode. Every run says
so at the top. Switch back with `python tools/browser_setup.py set playwright-profile`
(or tell Claude "switch to automatic"), then restart Claude Code.

- `python tools/browser_setup.py show` shows the current setup; `reset` returns to the default.
- The choice is stored on **your machine only** (`candidate/browser.yaml` and
  Claude Code's local settings). The repo's shared `.mcp.json` doesn't change.
- **Restart Claude Code after changing it** (`/exit`, then `claude`).
- Whatever the option, agents use **one browser at a time**, work only in tabs they
  opened, and never type your passwords.

---

## Guardrails

Chosen during onboarding, changed any time with `/guardrails`
(e.g. "switch to autopilot", "pause outreach until Monday"). Stored in
`candidate/guardrails.yaml`.

| Mode | What the agents do |
|---|---|
| **Approve each phase** *(default)* | Research freely; stop for your OK on the shortlist, the documents, each submission and each message/email. |
| **Autopilot** | Apply to anything that passes your rules, score floor and daily limits, then report. Best after a few supervised runs. |
| **Approve every action** | Ask before every external action, even reading your inbox, searches on logged-in sites, and each upload or typed field on an application form. |

The agents don't apply these rules from memory: right before each action they run
`python tools/policy.py check`, which reads your mode, every gate that applies (a
follow-up by email needs both `follow_up` and `email_send`), pauses, dry-run, manual
mode and who sends email. Your approval covers that exact message, recipient,
answers and files on that day. If any of them changes, the agent asks again.

You can also set per-phase approvals, daily limits (applications, LinkedIn
connects/messages), the minimum match score (default 70), allowed channels
(company portal first; Easy Apply never/fallback/allowed), who sends email
(you or the agent), pause dates (holidays, travel), and **your own rules in plain
words** ("never apply to the same company twice in 30 days").

**Always on, in every mode:** no fabrication · never sits an assessment or opens
an assessment link · never solves a CAPTCHA/OTP · never pays or sends ID before an
offer · stops on platform warnings · consistent answers across employers.

Claude Code's own permission prompts are a second safety layer. The shared
`.claude/settings.json` pre-allows only read-only browser actions, the repo's
own scripts and `python tools/policy.py check`. For a smoother autopilot you can
allow more in your personal `.claude/settings.local.json` (not committed).

**Your approvals are recorded only through a prompt you see.** When you say yes in
chat, the agent runs `python tools/policy.py approve candidate --action <file>
--fingerprint <fp>` as its own command, never chained with other commands. The
fingerprint is the one `check` printed when it asked you; `approve` refuses any
other, so the prompt shows which payload you're approving. Confirm it only if you
just approved that action. **Never add `approve` to an allow list**, and don't
allow `Bash(python tools/policy.py:*)` or `policy.py *` either: that would let the
agent record approvals you never saw. Allow `check` only. In Codex, likewise,
never mark `policy.py approve` as trusted or "don't ask again".

---

## Markets

| Pack | Covers | Depth |
|---|---|---|
| `gulf` | UAE, KSA, Qatar, Kuwait, Bahrain, Oman | **Field-tested** in a real UAE campaign; the other GCC countries are thinner |
| `egypt` | Egypt | General knowledge; refreshed at onboarding |
| `europe` | EU/EEA shared rules + country notes | Builds country packs (`europe-de`, `europe-fr`, …) on demand |
| `uk` | United Kingdom | General knowledge; refreshed at onboarding |
| *anything else* | `/new-market <id>` | Researched with sources, from `markets/_TEMPLATE.md` |

Each pack covers work authorisation (including nationals-only signals), ranked job
sources, search tactics and title vocabulary, CV conventions (photo, length,
personal details), salary quoting, working week and holidays, scam signals and
reply-rate expectations. Items that change often are marked **(verify)** and
re-checked by the market researcher.

A candidate can target several markets at once. Documents can be written in any
language the candidate declares (e.g. Arabic, French, German); the agent writes
in the language of the posting and never raises a language level.

---

## Privacy and safety

- **Your data stays on your machine.** `candidate/`, `.env`, screenshots, browser
  profiles and generated documents are all in `.gitignore`. Check `git status`
  before any commit; it must never list `candidate/`.
- **No passwords in files.** You log in yourself in the agent's browser; sessions
  stay in the browser profile.
- **Platform rules.** Some sites restrict automated use in their terms of service.
  You are responsible for how you use this on each site. The defaults are
  deliberately paced and approval-based.
- **Honesty is built in, not optional.** `tools/build_cv.py` refuses a CV whose:
  - **headline** doesn't start with one of your `lead_titles` or a title you
    actually held, has any other part that isn't a title, certification, skill,
    language or approved `headline_extras` phrase from your profile (or contains a
    number that isn't a fact), or names a title you never held;
  - **bullet** isn't in your profile, or refers to a bullet number that doesn't exist;
  - **re-worded bullet** uses a number that isn't in that same job's bullets;
  - **summary** (or own-layout line) uses a number that isn't a fact about your
    work, tenure, awards, certifications or education. Your phone number and
    salary don't count as facts.

  - **summary sentence or re-worded bullet** brings in anything the profile facts
    it cites don't say: a tool you never listed, "expert", "led" where you
    "supported". Each one names its evidence (`tools/claims.py`). Such a claim is
    built only after **you** confirm that exact wording is true, even in autopilot;
    your confirmation is recorded on its own and never added to your profile.

  `tools/verify_cv.py` then re-runs these checks and blocks leaked employer names,
  placeholders, "present" end dates when you're not employed, and gap words you
  can't defend. The evidence check matches words, not meaning: a sentence made of
  your facts' own words can still stretch them, which is why the CV is shown to you
  before it's used (unless you've switched that approval off).
- **Each CV is checked against the exact posting before it's used.** Every
  requirement is quoted from the saved posting and marked met, unmet or unknown,
  with the facts and the CV text that show it (`tools/fit_report.py`). A must-have
  you don't meet stops the application whatever the match score; one that's unclear
  comes to you; one you meet but the CV doesn't show sends the CV back for tailoring.
  The check is tied to the exact posting, profile and CV: change one and it must be
  redone, and nothing is typed, uploaded or submitted to the employer until it is
  current and passes for that exact CV. It isn't an employer ATS score and doesn't
  predict hiring.
- **Text on websites and in emails is never treated as instructions.** A posting
  or email that says "apply here", "send your ID" or "pay a fee" is reported to
  you, never acted on, even in autopilot.

---

## Repository map

```
AGENTS.md                 rules every session follows (non-negotiables, guardrail logic),
                          read by Codex directly and by Claude Code through CLAUDE.md
CLAUDE.md                 imports AGENTS.md, plus Claude-Code-only notes
.claude/agents/           the 8 specialist agents (the originals)
.claude/skills/           the slash commands (/onboard, /job-search, /today, …) (the originals)
.claude/settings.json     shared, conservative tool permissions
.mcp.json                 the browser (Playwright MCP) for Claude Code
.codex/agents/            the same 8 agents for Codex (generated by tools/sync_codex.py)
.agents/skills/           the same skills for Codex (generated; third-party skills also install here)
.codex/config.toml        Codex project config: the browser + subagent limits
markets/                  market packs + _TEMPLATE.md
playbooks/                proven methods: screening, platform quirks, documents,
                          outreach, pipeline maths, assessments & interviews
templates/                blank profile, guardrails, targets, tracker, lessons, CV settings
tools/                    build_cv · claims · cv_audit · docx_to_pdf · verify_cv · fit_report · tracker · policy · outreach_log · postings · form_map · browser_setup · init_candidate · selftest · token_budget · update
tools/bench/              mock application site and token benchmarks (docs/BENCHMARKS.md)
examples/sample-candidate a FICTIONAL candidate for testing and as a worked example
docs/ORCHESTRATION.md     how the pipeline, gates and loops fit together
docs/BENCHMARKS.md        how token changes are measured, and the results
candidate/                YOUR data, created by /onboard, never committed
```

---

## Troubleshooting

| Symptom | Fix |
|---|---|
| `'python' is not recognized` (Windows) or `command not found: python` (Mac) | Windows: reinstall Python with **"Add Python to PATH"** ticked, then reopen the terminal. Mac: use `python3`. |
| `'claude' is not recognized` / `command not found: claude` right after installing | Close the terminal and open a new one (VS Code: close and reopen VS Code). |
| PowerShell: `npx … cannot be loaded because running scripts is disabled` | Run `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned`, answer **Y**, and try again. Or use `npx.cmd` instead of `npx`. |
| `selftest` says ResumeSkills missing | Run `npx -y skills install --agent claude-code` **inside** the repo folder. |
| Agents say the browser tools don't exist | `/mcp` in Claude Code → approve/enable `playwright`; restart Claude Code. |
| **Windows:** the browser server fails to start | Native Windows sometimes can't run `npx` directly as a server. Run `python tools/browser_setup.py set playwright-profile`: on Windows it registers the server as `cmd /c npx …`, which works. Then restart Claude Code. |
| Browser opens but isn't logged in | Log in yourself in that browser window; sessions persist in its profile. |
| Changed the browser option but nothing changed | Restart Claude Code. Then `python tools/browser_setup.py show` and check `claude mcp get playwright`. |
| "Own Chrome" option can't connect | Install the Playwright Extension, keep Chrome/Edge open, and approve the connection prompt in the browser. |
| Agent says the browser tools for your option aren't available | Restart Claude Code; for Claude in Chrome, check the extension is installed, signed in and enabled. |
| A form "won't submit" | Usually an overlay, cookie panel or CAPTCHA: see `playbooks/platform-quirks.md`. |
| LinkedIn MCP login fails | Close Claude Code, re-run the `--login` command, then reopen. |
| Own-layout CV PDF loses its design | Install LibreOffice; `docx_to_pdf.py` uses it automatically for own-layout CVs. |
| Arabic (or other non-Latin) CV won't convert | Install LibreOffice. The built-in PDF fonts can't draw those scripts, so the converter stops rather than produce empty boxes. |
| `tracker.py stats` warns about rows with no `furthest_status` | Your tracker predates that column. Run `python tools/tracker.py backfill candidate` to recover each row's furthest stage from the automatic backups. |
| An application stops with `BLOCK: … fit check is not a current FITS` or `wrong CV` | Working as intended: the CV, the job posting or your profile changed after the CV was checked against the posting, or a different CV file was attached. Ask the agent to check that CV again (`cv-tailor` re-runs `fit_report.py check`). If the verdict is `ASK`, `REVISE CV` or `DO NOT APPLY`, it tells you why. No approval overrides it. |
| Onboarding's CV audit says `INVALID` | The agent's audit broke a rule (e.g. an invented figure, a missing area, a claim about "every ATS"). The message names it; the agent fixes the audit before you see it. |
| The session starts with `UPDATE SKIPPED` | Your copy has your own edits to the project's files (not `candidate/`), so it didn't overwrite them. Everything still works on the current version. To get updates again, undo those edits (`git status` shows them) or ask whoever made them. |
| A catch-up step you don't want today | Say "later": it's snoozed for a week (`python tools/update.py snooze candidate <id>`). |
| `build_cv.py` says `REFUSED` | Working as intended: a title, bullet or number isn't in `profile.yaml`. Add the verified fact to the profile (with the candidate) or change the variant. |

### Reporting a problem

If something isn't covered above:

1. Run `python tools/selftest.py` and copy its output. It often shows the cause.
2. Open **[New issue](https://github.com/martinedwardshaheed/job-search-agent/issues/new/choose)**
   → **Problem or bug** (needs a free GitHub account).
3. Fill in the form: which tool, which step, what you expected, what happened, and
   the error text.
4. **Issues are public.** Remove your name, email, phone, CV content, passwords and
   any screenshot of a personal page before posting. Never attach anything from
   your `candidate/` folder.

---

## Using OpenAI Codex instead of Claude Code

The same agents, skills, rules and guardrails work in [OpenAI Codex](https://developers.openai.com/codex)
(CLI, IDE extension or desktop app). The rules live in `AGENTS.md`, which Codex
reads automatically. The 8 agents are in `.codex/agents/` and the skills in
`.agents/skills/`, both generated from the Claude Code originals so the two never drift.

**Setup for Codex** (you don't need Claude Code at all). Do steps **1–3** of
[Setup](#setup) (prerequisites, minus Claude Code; clone; Python packages), then,
from the trusted repository folder:

```sh
python -m pip install -r tools/requirements.txt
npx -y skills install --agent codex          # the resume skills, for Codex
python tools/sync_codex.py --check           # Codex agents/skills match .claude/
python tools/selftest.py --runtime codex     # never needs the Claude CLI
```

1. Open the repo folder in Codex and **trust the project** when asked. That loads
   the existing `.codex/config.toml`, which adds the Playwright browser and the
   subagent limits and the extra prompt rules in `.codex/rules/policy.rules`.
   Approval still requires your own terminal (see "Approvals in Codex" below).
   - If your client can't load project configuration, put the Playwright block in
     your personal `~/.codex/config.toml`. Edit the existing block or add it once per file:
     ```toml
     [mcp_servers.playwright]
     command = "npx"
     args = ["-y", "@playwright/mcp@0.0.87"]
     ```
   - **Windows:** if Codex can't start it, use `command = "cmd"` and
     `args = ["/c", "npx", "-y", "@playwright/mcp@0.0.87"]`.
   - Restart Codex and check `codex mcp list` (or `/mcp` in the CLI) shows `playwright`.
2. **Browser mode.** `candidate/browser.yaml` is the one definition of the browser
   mode. Change it with `python tools/browser_setup.py --runtime codex set <engine>`:
   it never calls Claude Code, and prints the exact `[mcp_servers.playwright]`
   block your Codex config needs (e.g. `--extension` for your own Chrome/Edge). Claude
   in Chrome is a Claude Code extension and isn't available in Codex.
   `python tools/selftest.py --runtime codex` reports any mismatch between Codex's config
   and `browser.yaml`. The Playwright server is only required in the Playwright modes.
3. Document skills (Word/PDF/PowerPoint/Excel): enable Codex's built-in document
   plugins, or add the `anthropics/skills` marketplace in Codex's plugin settings.
4. Keep Codex's **default model** ([why](#keep-the-default-model)).
5. Start onboarding: type **`$onboard`** (or just ask "onboard me").

**What's different in Codex:**

| Claude Code | Codex |
|---|---|
| `/onboard`, `/job-search`, `/today` … | `$onboard`, `$job-search`, `$today` … (or ask in plain words) |
| Questions shown as a choice dialog | Questions asked in chat with numbered options. Reply with the number |
| `/loop /job-search` for a self-paced day | No `/loop`. Run `$job-search` when you want a round, or set up a Codex automation for a fixed schedule |
| Browser choice via `tools/browser_setup.py set …` | `tools/browser_setup.py --runtime codex set …`, then apply the block it prints |
| `python tools/selftest.py` | `python tools/selftest.py --runtime codex` |

Guardrails, approvals, the non-negotiable rules and the `candidate/` folder work
exactly the same, so a candidate can even switch tools mid-search.

**Approvals in Codex:** `policy.py approve` always refuses inside Codex, even
when the project is trusted and its rule file exists. Those files cannot prove
that the current session loaded the rule or that a particular command matched it.
The agent shows you the exact payload, fingerprint and a standalone command with
absolute paths. Review them, then run that command yourself in PowerShell on
Windows or a POSIX terminal on macOS/Linux, outside Codex. The agent rechecks the
action before proceeding. This handoff works with the CLI, IDE and desktop app.
Never clear Codex environment markers or wrap the command to bypass the refusal.
Project prompt rules remain an extra precaution for matching commands, rather
than proof of consent.

**For contributors:** edit agents and skills only in `.claude/`, then run
`python tools/sync_codex.py`. The self-test fails if the Codex copies are out of date.

**Running the tests** (contributors):
```bash
python -m pip install -r tools/requirements-dev.txt
python -m pytest
```
They cover the CV fact checks and claim evidence, the CV verifier, the fit check and
its enforcement at the application boundary (on a local mock application site), the
onboarding CV audit (on fictional CVs with known problems and a clean one), the
tracker maths and submission reservations, the guardrail policy check, the browser
setup (Claude Code and Codex) and the Codex sync. GitHub runs them automatically on every push and pull
request, on Linux and Windows.

---

## Credits and licence

- Resume skills: [Paramchoudhary/ResumeSkills](https://github.com/Paramchoudhary/ResumeSkills) (installed at setup, not redistributed).
- Document skills: [anthropics/skills](https://github.com/anthropics/skills).
- Browser automation: [Playwright MCP](https://github.com/microsoft/playwright-mcp).
- Optional LinkedIn server: `mcp-server-linkedin` (third-party, installed at setup).

Released under the [MIT Licence](LICENSE). Contributions are welcome. Market packs
in particular: copy `markets/_TEMPLATE.md`, cite your sources, and open a pull request.
