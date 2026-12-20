# Claude handoff · finish P3

Branch desk/p3-approvals-browser starts from merged P2 main commit 1015d0d.
The user requested a handoff because the current session allowance is low. P3 is INCOMPLETE. Do not merge this scaffold or enable its new controls as a finished feature.

## Current ownership and state

Dev Claude implemented the practice review panel, screenshot display, full-fingerprint approval UI, control buttons, IPC validation and preload methods. Sol defined the contracts and drafted a fixture-only Python policy/tracker bridge.

Host.practiceState returns unavailable / P3_NOT_READY. Host.practice always rejects. Host.closePractice is a no-op. These are intentional guards, so the incomplete feature cannot record approvals or manipulate a browser.

platform/persistence/practice_worker.py is an unintegrated draft. It has only been syntax-checked. Its setup, PDF build, fit check, tracker commands and approval path have NOT been exercised end to end. Treat all of them as needing review. Existing tools/policy.py is unchanged. Runtime adapters cannot access this bridge.

Local typecheck, the two desktop tests, worker compilation and git diff validation passed at handoff. The new unavailable-state behavior is covered by the shell test. Full Python, P0 and CI validation have NOT been rerun for this scaffold. Earlier P2 results do not validate P3.

## Your task

Read docs/desk/README.md and platform/desktop/README.md first. Continue this branch, preserving existing work. You own the remaining P3 integration, tests and documentation until delivery. User will merge the final PR.

1. Implement a practice controller in platform/desktop/src, owned by Host. Use the existing PracticeAction and PracticeSnapshot contracts. Replace the guarded Host methods only when the controller is ready. Remove the unavailable UI guard at that time.
2. The controller must launch its own mock ATS and disposable Playwright browser over a private pipe. Only the controller owns Playwright. No renderer/runtime CDP endpoint, arbitrary script, selector, URL or filesystem path. Reuse P0's tested Gate semantics or an equivalent tested serial input owner.
3. Make start prepare a fictional candidate copied from examples/sample-candidate, a real generated CV, stored sample posting and a passing fit report. Existing tests/conftest.py clear_application and fitted_cv show the proven sequence. Review the practice worker's hardcoded CV path, report path, tracker commands and canonical URL. Handle missing PDF tools as a visible error.
4. Bind each review to the workspace, per-launch human session, action revision, full fingerprint, exact answers and actual attachment bytes. IPC may accept only named commands and the current fingerprint. No model-exposed endpoint may record consent.
5. Review practice_worker.py carefully. Its marker and temporary-directory naming checks are fixture restrictions, not evidence of human consent. Its direct ledger append is an unreviewed proposal. Do not enable it based on environment cleanup or provenance labels. Either implement and prove the trusted human approval service, or keep the existing candidate terminal fallback. Never strip CODEX environment markers to invoke policy approve.
6. Apply policy checks immediately before every write. Exercise all three approval modes using the existing policy schema. BLOCK must stop regardless of a UI approval. Fresh decisions are required after changed answers, files, account, day, target or control handoff. Do not revive consumed approvals.
7. On final submit, obtain an atomic tracker reservation, verify the final browser values and uploaded file against the approved payload, recheck and consume approval, mark submitting, click once, require authoritative confirmation, then update the tracker. A timeout after the click enters reconciliation. Never retry automatically.
8. Implement take-control as an exclusive handoff. Invalidate queued agent writes immediately, wait for active input to finish, then acknowledge human ownership. Hand-back must re-read the page and invalidate stale consent. Do not solve OTP or CAPTCHA. For the demo use a simulated human checkpoint. Any mock ATS extension should be optional so P0 tests remain unchanged.
9. Preserve run events and redacted receipt evidence in SQLite. Reconcile with the existing tracker and attempt records. P1's fake run remains labelled separately. Restart during submitting must not create a fresh attempt to the same unresolved role. Keep candidate files authoritative.
10. OS lock, closing the shell, cancellation and errors must stop owned browser/ATS/runtime processes. Avoid orphan processes, fixed ports and deletion outside an explicitly verified disposable directory. Preserve needed attempt/receipt records. Do not log passwords, codes, tokens, CV contents or native account identities.

## Required validation

Add meaningful tests for human versus agent capabilities, stale/replayed decisions, changed attachment bytes, wrong fingerprint, cross-session access, concurrent clicks, pause while writes are queued, policy BLOCK, all three modes, final browser mismatch, recovery from an uncertain submit and exactly one receipt/tracker row.

Run the actual Electron practice UI test through the entire mock application. The first upload intentionally fails. Verify the error is seen, the CV is uploaded twice, all answers are reviewed, handoff happens, final approval is fresh, the server records exactly one submission and receipt MOCK-0001 is reflected in the tracker.

Keep the existing 428 Python tests and P0/P1/P2 tests passing. Update the IPC API allowlist test when the bridge is completed. Current CI includes Windows and Linux desktop smoke tests, browser tests and the Python matrix.

~~~powershell
npm --prefix platform/desktop run typecheck
npm --prefix platform/desktop test
npm --prefix platform/p0 test
python -m pytest -q
python tools/sync_codex.py --check
python tools/token_budget.py --runtime claude --check
python tools/token_budget.py --runtime codex --check
git diff --check
~~~

Native paid/subscription diagnostics are opt-in. Use replay fixtures for ordinary CI. Do not spend allowance repeatedly to test UI behavior.

## Delivery

Keep changes on this branch. Update the draft PR description around the completed implementation. Record test results for the exact final commit. Wait for all current CI checks to pass, then mark the PR ready. Leave merge to the user. If any P3 requirement remains incomplete, state it explicitly and keep the PR draft.

Do not claim that a cooperative mock client proves arbitrary native-runtime isolation. Until that boundary is demonstrated, keep real submissions human-operated and candidate ledger approvals on the existing trusted fallback.
