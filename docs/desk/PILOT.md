# The Desk · pilot guide

*For the developer running a supervised pilot of the local Desk shell (P1–P6). Last updated 21 December 2026.*

The Desk is **practice-only** in this build. Its only application target is the fictional practice portal on the same computer. It copies a sample candidate into a disposable workspace, and the practice worker refuses any other workspace (`FIXTURE_ONLY`). Real submissions are not possible from the Desk, and nothing here changes how the agents in this repository apply.

## Install and start

Requirements: Windows 10/11 (Ubuntu works for development), Node 22+, Python 3.10+, a desktop session.

~~~powershell
python -m pip install -r tools/requirements.txt          # CV build and PDF for the practice
npm ci --prefix platform/p0 --ignore-scripts             # Playwright, used by the practice browser
npx --prefix platform/p0 playwright install chromium
npm ci --prefix platform/desktop --ignore-scripts
node platform/desktop/node_modules/electron/install.js
npm --prefix platform/desktop start
~~~

There is **no signed installer**. The shell runs from source with `npm start`. A signed build needs a code-signing certificate and a packaging choice (for example electron-builder with an Authenticode certificate). Neither is part of this repository. See *Not done* below.

Optional:

- Read-only Gmail: set `DESK_GOOGLE_CLIENT_ID` (and `DESK_GOOGLE_CLIENT_SECRET` if Google issued one). See the [desktop README](../../platform/desktop/README.md#p4-read-only-gmail).
- Practice guardrail mode: `DESK_PRACTICE_MODE`.

## Where the data lives

Everything stays under the Electron user-data folder (on Windows `%APPDATA%\The Desk`, named after the app's product name), or under `DESK_DATA_DIR` if that is set.

| Path | What | Contains personal data? |
|---|---|---|
| `desk.sqlite3` | Orchestration records: demo run, practice runs, receipts, connection status | Codes, identifiers and times only, by design |
| `backups/desk-*.sqlite3` | Copies of the records: daily (keeps 7), manual (keeps 7), before an update (keeps 3) | Same as above |
| `desk.sqlite3.damaged-*`, `desk.sqlite3.replaced-*` | Records set aside by a repair or a restore. Never deleted automatically | Same as above |
| `practice/desk-practice-*/` | A running or unsettled practice workspace (fictional candidate) | Fictional only |
| `connections/local.gmail.vault` | The Gmail refresh token, encrypted by the OS (DPAPI) | Yes: a credential. Removed by **Disconnect** |

Candidate files in `candidate/` are never copied into the Desk's records or backups.

## What happens on its own

- **Every start:** the records are checked before anything opens them.
  - **Damaged:** the file is set aside and the newest good backup is restored. If none exists, the Desk starts with empty records. A notice says which happened and the name of the kept file.
  - **From a newer version:** nothing is changed and nothing runs. A notice offers the backups (see *Rolling back an update*).
  - **From an older version:** a *before an update* copy is taken, then the records are migrated.
  - **Otherwise:** a daily copy is taken if the newest one is more than 20 hours old.
- **Vault:** leftover temporary vault files are removed at start. A vault file this computer cannot decrypt (from another user or machine, or damaged) is removed the first time it is read. If the OS secret store is locked or absent, the file is kept for later.
- **Interrupted practice:** after a crash during the final submit, the Desk shows *Submission outcome unknown* on Today, as a banner on every other screen, in Jobs and in the live desk. It never retries. **Check the portal record** settles it from the portal's own log.

## Rolling back an update

1. Reinstall or check out the earlier version and start it.
2. It shows *These records are from a newer version of The Desk*. Nothing was changed.
3. Go to **Activity → Data and backups**. Choose **Restore…** on the *Before an update* backup, then **Yes, restore this backup**.
4. The newer records are kept beside the restored ones as `desk.sqlite3.replaced-*`. Upgrading again later migrates the restored records as usual. Anything recorded after the backup is not shown by the older version.

## Support instructions

- **Something looks wrong:** note the *Error code* shown on screen. Codes are short identifiers; the Desk never shows messages or paths from errors.
- **Host diagnostics:** start the shell from a terminal (`npm --prefix platform/desktop start`) and copy the lines that start with `Desk`. Uncoded practice errors print their first line there. They carry no answers or tokens.
- **Back up before a change:** **Activity → Data and backups → Back up now**.
- **Reset Gmail:** **Inbox → Disconnect and revoke access**. Google access can also be removed at myaccount.google.com → Security → Third-party connections.
- **Start completely fresh:** quit the Desk, then move the user-data folder elsewhere instead of deleting it. If you are unsure, keep it.
- **Report a problem:** include the error code, the screen, what you pressed, and whether a notice about restored or newer records was shown. Do not send `connections/`. Send only the backup files that are needed.

## Known limits

- **Practice only.** No candidate workspace is connected, and the Codex and Claude Code runtimes do not drive the practice. Real applications stay with the existing agent workflow and its own guardrails.
- **Gmail** was tested against a loopback fake of Google, not a real mailbox. An opted-in test mailbox smoke test is still required.
- **Not built:**
  - Setup, Profile and Rules
  - Documents, with versioned edits
  - Preparation and People
  - Analytics beyond the Jobs summary
  - Calendar, Drive and outbound mail
  - mobile pairing
- **Restore** from a backup drops records newer than that backup. Practice workspaces on disk are left untouched; their tracker stays authoritative.
- Screens refresh on window focus and after actions, not from pushed host events.
- **No signed or packaged build.** No auto-update, so *update rollback* means running the earlier version, as above.

## Pilot sign-off (to be completed by the developer)

Real submissions from the Desk are **not enabled** and must not be enabled before every item below is checked by the developer:

- [ ] Fresh install on a clean Windows account: the practice completes with one receipt.
- [ ] Practice interrupted at the final submit (close the shell): restart shows the unknown outcome, and **Check the portal record** settles it.
- [ ] Gmail smoke test on an opted-in test mailbox: consent, read, revoke and reconnect. No write tool is called.
- [ ] Backup restore: damage `desk.sqlite3` with a copy kept, restart, and confirm the notice and the restored records.
- [ ] Rollback: start an earlier build on newer records, and confirm the notice and the restore.
- [ ] Signed build produced, with its install and uninstall checked.
- [ ] Known limits above read and accepted.
- [ ] Explicit written sign-off recorded by the developer (name and date): ____________________

Automated evidence for most of these items is in `platform/desktop/test/` and `tests/test_desk_*.py`. A ticked box still means a person checked it.

## Moving to a new computer (P8, optional)

If Drive copies are connected, choose *Copy to Drive* for a recent backup on the old computer. On the new computer, install The Desk and open **Activity**. Connect Drive, choose *Download to this computer*, then *Restore…* on that backup. Restore is offered only while the new records have no runs, so nothing is lost. Connect Gmail, Calendar and Drive again: credentials are never copied.
