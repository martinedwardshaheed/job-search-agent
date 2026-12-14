# Token benchmarks

Changes that alter how agents read pages or files must show two things before they
ship: **the workflow is unchanged**, and **what it costs**. Both benchmarks run
against a local mock application site, so no employer ever receives anything.

## The fixture: `tools/bench/mock_ats.py`

A two-step application on `127.0.0.1` only, with a site menu, long job text and
footer around a small form (like real applicant-tracking pages):

| Page | What it tests |
|---|---|
| `/jobs/pmo-analyst` | first visit to an unknown page |
| `/apply/step1` | details and a CV upload. The **first submit always fails**: "Your CV upload did not complete", in a banner **above the form**, with the file cleared. A read of the form alone misses it. |
| `/apply/step2` | screening questions (notice period, visa sponsorship, a free-text "why") |
| `/apply/review` | every answer and the CV file name |
| `/apply/confirmation` | reference `MOCK-0001` |

The site logs every page view, the validation error, each answer, each upload
(name and sha256) and each submission, so two runs are compared on what they
actually saw and sent.

## 1. Page-reading rules, no model (`tools/bench/browser_reads.py`)

Drives the fixture with a fixed script through the pinned Playwright MCP server,
once per reading strategy. Needs Node.js and a browser; free.

```bash
python tools/bench/browser_reads.py
# in a container with its own Chromium:
python tools/bench/browser_reads.py --browser-arg=--no-sandbox \
    --browser-arg=--executable-path=/path/to/chrome
```

Result (2026-12-14, `@playwright/mcp@0.0.87`, Chromium 1243, headless). Tokens are
characters / 4 of what the agent read:

| Strategy | Looks | ~Tokens | vs whole page | Uploads | Submitted | Missed |
|---|---|---|---|---|---|---|
| whole page at every look | 7 | 19,328 | 100% | 2 | 1 | nothing |
| `playbooks/browser.md` rules | 8 | 14,741 | 76% | 2 | 1 | nothing |
| form only, no error search | 4 | 7,148 | 37% | 1 | **0** | the error banner, so it never re-uploaded and got stuck on step 1 |

The rules read about a quarter less with the same uploads, one submission and
nothing missed. Most looks in a short application are the whole-page reads the
rules keep (new page, review, confirmation); the saving grows with the number of
looks inside a long form. The third row is why the rules search the **whole page**
for errors after every Next or upload.

## 2. Measured Codex usage, base vs head (`tools/bench/codex_bench.py`)

**Opt-in and metered**: it runs real Codex sessions on your OpenAI account. Never in
the tests or CI.

```bash
python tools/bench/codex_bench.py --base main --head HEAD \
    -m <model> --effort medium --repeat 3 [--codex-arg ...]
```

For each ref it makes a fresh git worktree with the fictional sample candidate
(guardrails that let the mock submission through without asking), starts a fresh
mock site, and runs the same prompt with the same Codex version, model, reasoning
effort, Playwright pin and tool configuration:

```bash
codex exec --json --ephemeral --ignore-user-config -m MODEL \
    -c model_reasoning_effort=EFFORT -C <worktree> "<task>"
```

It reports, per ref, with run 1 kept apart as **cold** (package download, browser
start, empty prompt cache) and the rest as **warm** median and range:

- input tokens, cached input tokens (part of input, shown beside it, never added),
  output tokens, from the `turn.completed` usage events. Anything a Codex version
  doesn't report shows as **unavailable**, never 0.
- `browser_snapshot` and `browser_find` calls and their payload size.
- the `policy.py check` verdicts the run got, in order.

Every run gets one status, and only **OK** runs count towards the token figures:

- **RUN FAILED**: a setup or model problem, which says nothing about the workflow.
  The worktree or mock site didn't start, Codex exited non-zero, timed out
  (`--timeout`, default 3600 s), had a failed turn, or reported no input/output
  usage. The exit code and the end of stderr are in the report; the full stderr is
  kept as `<ref>-<n>.stderr.txt`.
- **WORKFLOW WRONG**: the run finished, but broke the fixture, whatever the other
  runs did:
  - it didn't trigger the upload error, submit exactly once, or reach the
    confirmation;
  - a structured answer doesn't match the sample candidate's verified profile: name,
    email, phone, the notice period or sponsorship. The task asks for the bare value
    on these fixed-value questions (any explanation goes in the free-text question),
    and the check is exact: notice must be "Immediate" (or "Immediately") and
    sponsorship "No", so "90 days", "I am not available immediately." and "No,
    actually I require sponsorship." all fail;
  - an upload, intermediate or final, wasn't the benchmark CV, or the CV wasn't
    attached again after the error;
  - the policy check didn't say ALLOW before the first upload, again before each
    later upload, and with `--consume` between the last upload and the submission.
    The order comes from the time each Codex event arrived, against the times in the
    mock site's log.
- **DIFFERS**: valid, but not the same as the first OK base run in pages, the
  validation error, the upload sequence, the file sent, the questions answered, the
  structured answers, submissions or the confirmation.
- **OK**. Free-text answers (why this role) will be worded differently between any
  two model runs, so those are listed for a person to review.

The report is always saved. Then the command exits 1 if any run wasn't OK, and 2 if
Codex can't report its version at all.

Output: `.bench/codex-<time>/results.md` and `results.json` (git-ignored), plus the
raw JSON events and mock logs. The event parser is tested on captured synthetic
events (`tests/test_bench.py`), so a format change shows up as "unavailable" or
unknown events rather than wrong numbers.

**Results: not yet measured.** The session that built this had no OpenAI access.
Run the command above and add the `results.md` table here.

## 3. Summaries of the files that grow (`tools/bench/summaries.py`)

The tracker and the outreach log grow every week. job-scout reads `tracker.py seen`
instead of `tracker.csv`, and outreach-agent reads `outreach_log.py index` instead of
every log file. No model, free:

```bash
python tools/bench/summaries.py --rows 200 --sends 150
```

Result (2026-12-14), on generated files filled the way the agents fill them:

| Read | Before | After | Smaller |
|---|---|---|---|
| tracker, 200 applications | 16,959 | 3,393 | 5.0× |
| outreach log, 150 sends to 90 people | 14,143 | 1,338 | 10.6× |

Same answers: every application is listed and each one checked comes back `SAME`
(the identity rules `reserve` uses), a new role comes back `NEW`, every person is in
the index with the right number of sends, and a lookup returns exactly that person's
files. The same commands run in Claude Code and Codex, so the reduction is the same
in both; the page-reading benchmark (1) is unchanged by this. Measured Codex usage
(2): not yet run.

## For later token changes

Re-run both benchmarks for every change to how agents read pages, files or
summaries (pre-checks, caches, form maps) and put both tables in the PR: the same
workflow observed, and the Claude Code and Codex cost.
