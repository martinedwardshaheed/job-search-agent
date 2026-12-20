# P0 validation record

Tested on Windows with Codex 0.178.0-alpha.5, using the official local App Server over stdio. These scripts are feasibility probes. They are independent of the candidate workspace and use temporary fixtures.

## Observed results

| Capability | Result | Evidence and limit |
|---|---|---|
| Existing subscription detection | Passed | account/read reported chatgpt and plus. No account identifier or credential retained. Fresh browser login, cancellation and expired login are still untested. |
| Quota access | Passed | account/rateLimits/read returned usage windows. Does not guarantee every plan exposes them. No live quota exhaustion induced. |
| Subscription model turn | Passed | Two short gpt-6.1-sol fixture turns completed using the existing session. No API credentials supplied. Uses subscription allowance. |
| Runtime write approval | Passed for denial | item/commandExecution/requestApproval received. Client responded decline. No marker file appeared. Positive human approval UI still needs implementation. |
| Existing candidate approval policy | Passed | 23 consent tests passed. These use fixtures and preserve the requirement for candidate terminal confirmation outside Codex. |
| Shared browser target | Passed | Two independent CDP connections saw the same input. Human correction appeared to the agent client. Viewer frame captured in memory. |
| Handoff enforcement | Partial | Cooperative broker denied one agent write while human owned the tab, then allowed resume. Both CDP clients can still bypass that broker. Production control is unproved. |
| Agent skills and full mock application | Pending | This test used a minimal isolated task. It does not prove the repository workflow loads, fit clearance, recovery or exactly one submission. |
| Runtime isolation | Pending | User runtime configuration may load other tools. No connector was invoked. Need effective-tool inventory and denied-tool bypass tests before application automation. |
| CI for design handoff | Passed | All four Windows/Linux and Python 3.10/3.13 jobs completed successfully for f0ef1d2. |

CI under review is commit f0ef1d2, run https://github.com/martinedwardshaheed/job-search-agent/actions/runs/50658821202.

## Reproduce

Run from the repository root in PowerShell. Requires the official installed Codex client and a signed-in ChatGPT subscription. The first probe performs no model turn. The second consumes subscription capacity and always denies approval requests. Neither logs out or changes the native account.

~~~powershell
python platform/p0/codex_probe.py
python platform/p0/codex_turn.py
python -m pytest -q tests/test_consent.py
~~~

The browser probe was validated with playwright-core 1.61.0 and locally installed Chromium revision 1248. It opens a separate headless profile and loopback fixture. It never attaches to a personal browser. It prints results and deletes its own temporary profile.

~~~powershell
npm install --prefix "$env:TEMP/desk-p0-browser" playwright-core@1.61.0 --ignore-scripts --no-audit --no-fund
node platform/p0/browser_probe.cjs
~~~

The browser installation path in the probe is specific to this Windows machine. Parameterize browser selection and declare dependencies before converting it to portable CI. The frame remains in memory and contains only a fixture form.

## Next P0 gate

1. Add a trusted review panel for native approval requests. Show exact command and scope. Deny by default on disconnect, cancellation or stale decision. Keep candidate policy confirmation separate.
2. Inventory the effective tools of the selected runtime. Disable unbrokered browser, shell, filesystem and connector capabilities. Demonstrate that an adversarial request cannot bypass the action broker. If this cannot be enforced, keep live submission human-operated.
3. Give only one broker access to the actual CDP endpoint. Stream masked frames to a viewer with no CDP credential. Serialize input, acknowledge pause after in-flight action completion and recheck payload on handback.
4. Load the repository's actual sample-candidate workflow. Complete the mock ATS upload-error recovery, final review and authoritative receipt. Verify exactly one submission in the fixture log and tracker.
5. Exercise fresh and cancelled sign-in, account changes, quota pause, interrupted transport and resume. Use a disposable account session for sign-out tests to avoid disrupting the user's active client.

P0 remains open until these gates pass. Do not treat an approval-denial smoke test or two cooperative browser clients as proof of production isolation.

Protocol reference https://developers.openai.com/codex/app-server/.
