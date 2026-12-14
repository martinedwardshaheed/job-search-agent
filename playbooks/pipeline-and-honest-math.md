# Pipeline, tracking and the honest-math test

`candidate/applications/tracker.csv` is the pipeline of record. It is kept
honest: rejections and silence are logged as faithfully as wins, because the
ratios tell you whether the positioning works.

## Tracker fields

| Field | Meaning |
|---|---|
| `date_applied` | YYYY-MM-DD of the verified submission |
| `market`, `location` | the market pack id and the job's city |
| `source_platform` | where the role was found |
| `apply_channel` | company-portal / email / linkedin-easy-apply / board-easy-apply / agency / referral |
| `score` | the scout's score at the time |
| `cv_file` | the exact file sent |
| `gaps_declared` | gap topics declared in the form or letter |
| `hr_contact_*`, `contact_channel`, `contact_sent` | named contact and when they were reached |
| `followup_1_due` | applied + 5 working days · `followup_2_due` = +7 more |
| `status` | queued · applied · recruiter-replied · assessment · screening · interview · offer · rejected · silent · withdrawn (`acknowledged` only on old rows, see below) |
| `furthest_status` | the furthest forward stage ever reached (maintained by `tracker.py`). A later rejection doesn't lower it, so "interviewed, then rejected" still counts as a reply |
| `status_date` | when the status last changed |
| `receipt_date` | when an **automated** receipt arrived ("we received your application"). Evidence of submission, never a reply. The row stays `applied` |
| `job_url`, `application_id` | the canonical job URL and the employer's requisition/application ID: the row's identity |
| `evidence` | path to the confirmation screenshot/email note |
| `notes` | traps hit, anything unusual |

**Identity.** Two rows are the same application when they share a requisition ID
(per employer) or a canonical job URL, not when they share a title: an employer
can have two "PMO Analyst" requisitions. `tracker.py add` is idempotent on that
identity, and refuses a same-title row it can't tell apart until you give the
requisition ID. When both rows have a requisition ID, the IDs decide, even if
they share a generic apply URL. Backfill, updates (`--match "application_id=..."`) and
reservations use the same identity.

**Attempts.** `tracker.py reserve` before Submit (it prints a token; the same
paused workflow resumes with `--token`, anyone else is refused), `submitting --token`
right before the click (once per reservation), `add` after verifying. A run that dies in between leaves an UNRESOLVED
attempt that `due`, `stats` and `attempts` show until the employer's applied list or
a confirmation email settles it.

**Receipts vs replies.** A receipt is evidence, not interest. Record it with
`--receipt_date` (`--status acknowledged` does the same and keeps the status
`applied`). Follow-ups and the 21-day silence still apply. Only a person's reply or
real progression counts as a reply. Old rows marked `acknowledged` have an unknown
source: they count as no reply until `tracker.py classify ... --as receipt|reply`
settles them from the evidence.

Never leave `status` blank; a blank corrupts the ratios. Set `silent` at 21 days
with no response. Use `tools/tracker.py` to add rows and compute due follow-ups.
Back up the file before bulk edits (`tracker.py backup`).

**Trackers started before `furthest_status` existed:** rows already marked
`rejected`, `silent` or `withdrawn` have no record of how far they got, so an
interview that ended in rejection would count as "no reply". `tracker.py stats`
warns about these rows. Fix them with `python tools/tracker.py backfill <candidate_dir>`,
which reads the automatic `tracker.csv.bak-*` backups and fills in the furthest stage
each row ever reached. For rows no backup covers, set it by hand:
`tracker.py update <candidate_dir> --match "company=X;role_title=Y" --furthest_status interview`.

## Weekly review (pipeline-analyst)

Report numbers first, then interpretation:

- applications this week and cumulative
- **reply rate** = applications whose `furthest_status` ever reached
  recruiter-replied, assessment, screening, interview or offer / applied.
  Automated receipts don't count.
- reply rate **by channel** and **with vs. without a named contact**
- reply rate by market, if more than one
- rejections, each with its reason
- **recurring gaps**: count gap topics across rejected and low-score roles.
  Separate **closable** gaps (a skill or vocabulary that can be learned) from
  **non-closable** ones (years of experience, nationality). Only closable gaps go into the study plan.

## The honest-math test

Typical cold-application reply rates are a few percent. Use the market pack's
figure where it has one.

- **Under 2% reply rate after 100+ applications → the positioning is wrong.**
  Stop adding volume. Rewrite the title line, summary and target list.
- **Two weeks with fewer than 2 recruiter replies** → same verdict.
- **Direct portals outperform aggregators 2×** → shift the mix.
- Say it plainly when the numbers say so. That is the whole point of the role.

## Watch for

- Applications logged as submitted but never confirmed against the authoritative record.
- The same gap answered differently for two employers.
- Duplicate applications, including reposts under a new title.
- Stale CVs on job-board profiles still showing an old job as "present".
- Employer auto-rejects within hours. Deprioritise employers whose ATS does this
  repeatedly for the candidate's profile.
