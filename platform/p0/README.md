# P0 approval and browser validation

The fixture now provides a working Midnight & Honey review interface and a single browser broker. Only the broker holds the Playwright connection, over a private pipe. The UI receives screenshots and supports reviewed field corrections. The driver receives a separate capability that cannot decide approvals or claim human control.

## Run locally

~~~powershell
npm ci --prefix platform/p0 --ignore-scripts
npx --prefix platform/p0 playwright install chromium
npm --prefix platform/p0 test
npm --prefix platform/p0 start
~~~

The final command prints a private loopback review link with a fragment capability. Open it to review the fixture action. Keep this link private. Ctrl+C ends the practice session. The app uses a disposable browser and a fictional local ATS. No real portal is allowed. The page keeps the human capability in session storage to survive refresh. It never sends the fragment as a URL path.

## Automated evidence

The browser integration test drives the real review interface in a separate browser. It checks the following.

- Native command approval payloads can be accepted and declined through the UI. Unsupported native requests are denied.
- The driver capability cannot approve requests or transfer control. Requests from unexpected Host or Origin values are rejected.
- A declined action cannot execute. A consumed approval cannot replay. A control transfer cancels pending and approved actions at the old revision.
- Transfer waits for current input to finish before acknowledging human control. Queued input from the former owner is rejected.
- Human correction is proposed, displayed and approved through the review interface, then visible in the actual application.
- The entire mock ATS form is filled, the first failed CV upload is detected, the file is uploaded again, screening answers are reviewed, and exactly one final submission returns MOCK-0001. The ATS log verifies two uploads and one submission.
- Disconnect prevents further execution. Missing human activity expires execution permission after ten seconds. Review requests time out after sixty seconds.
- Browser requests are restricted to the fixture origin. Action types and selectors are allowlisted. Arbitrary shell, script, file and navigation endpoints are absent.

Run the existing candidate-policy suite separately.

~~~powershell
python -m pytest -q tests/test_consent.py
~~~

That suite preserves terminal-only candidate approval under Codex and tests policy consumption, tracker reservations and unresolved-submission recovery. The broker UI authorizes P0 fixture actions only. It cannot write the candidate approval ledger or replace the existing candidate policy. Connecting that ledger to a positive human action remains a later separately reviewed production change.

## Codex subscription evidence

Existing ChatGPT Plus sign-in, quota access, streamed model completion and native approval denial were validated using Codex 0.178.0-alpha.5. These scripts never collect passwords or copy the credential file.

~~~powershell
python platform/p0/codex_probe.py
python platform/p0/codex_turn.py
# Optional metered integration of native approval with the actual review UI
$env:DESK_LIVE_CODEX = "1"
npm --prefix platform/p0 test
Remove-Item Env:DESK_LIVE_CODEX
~~~

Live mode consumes subscription allowance. It sends one tiny fixture task, routes the actual App Server command approval through the broker and clicks Decline using the test operator browser. It expects no marker write and no retries. CI uses protocol fixtures and never signs into a provider. Fresh login, cancellation and actual quota exhaustion still need a dedicated account test.

## Scope of the P0 result

The broker establishes exclusive control among its clients. It does not sandbox arbitrary local programs running as the same OS user. No autonomous Codex agent is given a direct browser connection or a shell bridge by this broker. General runtime isolation and the complete candidate skill orchestration require further work before real application automation. Keep real submissions human-operated until the production boundary is demonstrated.

The browser form test and candidate-policy tests provide complementary evidence. They are not a single end-to-end production candidate run. The mock CV is a fixture, with fictional claims. Runtime command approval cannot authorize candidate submissions.

Dependencies are locked to Playwright 1.61.0 and its installed Chromium revision 1228. Node 22 and Python 3.13 are the CI environment. Browser tests run on Windows and Linux. Read-only preflight and live tests require an installed official Codex client.

The existing design handoff CI passed all four jobs for f0ef1d2. This branch adds separate Windows and Linux browser jobs. Merge requires all current checks to pass.


## Claude Code extension

Run python platform/p0/claude_probe.py to check native sign-in and one metered subscription turn. This requires official Claude Code 2.1.353 and native claude.ai authentication. It refuses explicit API or OAuth credentials in the environment, selects no API fallback and never logs account identity or tokens.

Validated locally with a Pro subscription. One stream-json can_use_tool request was declined and no marker file was created. The request channel requires --permission-prompts host plus --permission-prompt-tool stdio on this version. The isolated fixture explicitly enables Bash to exercise denial. Production browser adapters expose only scoped broker tools.

claude.cjs maps permission requests to the existing review interface. Tests approve and decline fictional native requests through actual buttons and reject unknown tools. These fixture acceptance checks authorize no real command. Candidate approvals remain terminal-confirmed. The existing policy is unchanged.

The local broker enforces separate capabilities and exclusive ownership among its clients. Runtime environment cleanup, ledger metadata and a permission card cannot independently prove candidate consent. A future human approval service needs full fingerprints, session authentication, revision binding, single use and tests against model access before any terminal fallback is removed.
