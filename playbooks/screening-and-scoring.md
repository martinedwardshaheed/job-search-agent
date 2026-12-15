# Screening and scoring

How `job-scout` decides whether a role is worth the candidate's time. This
order was learned from a real campaign where every rejection came from a role
that failed a check we could have run before applying.

## 1. Screening order — never deviate

Run the cheap, decisive checks first. A role that fails any gate is rejected
**before** scoring, with the reason logged so it is never re-surfaced.

1. **Location and arrangement.** Check against `targets.yaml → locations`.
   A rejected city is a hard reject even if everything else is perfect. A place
   may be accepted only for some arrangements (e.g. "hybrid only").
2. **Work authorisation.** Nationals-only roles (Emiratisation, Saudisation,
   "citizens only"), roles needing a visa type the candidate lacks, or roles that
   say "no sponsorship" when the candidate needs it → reject. See the market pack.
3. **Years gate.** Read the number verbatim. Above `seniority.max_years_required`
   → reject. In practice this kills more roles than anything else.
4. **Qualifications section, not the responsibilities.** Aggregator excerpts
   often cut the posting off before "Requirements". Fetch the real posting.
5. **Mandatory-requirement gate.** Search the JD for *mandatory, must have, must
   demonstrate, required, essential* next to anything matching a `gaps[].keywords`
   entry in `profile.yaml`. If one is unmet → **do not apply**, even at a high
   score. These buried gates cost more applications than any headline mismatch.
   The same rule runs again on the finished CV (`tools/fit_report.py`, see
   `documents-and-honesty.md`).
6. **Employer screener questions.** Open them before building a CV. Twice in the
   source campaign the screener described a different job from the JD body
   (scores fell from 72% to 40% and from 68% to 45% once read).
7. **Liveness.** Follow the apply button to its final URL and read that page.
   An aggregator listing that renders proves nothing: in one sweep, three of eight
   "open" roles were closed at the employer's end.
8. **Identity fit.** Does the title move the candidate toward their
   `roles.lead_titles`? Skill overlap alone is not enough. A role that buries the
   candidate's main credential is a step backwards even at a high match.
9. **Scam signals** → reject: application fees, WhatsApp-only contact, a free-mail
   recruiter for a "large company", a passport or ID request before an offer,
   salary far above market for a junior title, an unverifiable "confidential company"
   with no named agency.

## 2. Score (100 points)

Use the `job-description-analyzer` skill for the extraction, then this rubric.
Weights can be tuned per candidate in `targets.yaml`.

| Block | Points | How |
|---|---|---|
| **Title fit** | 25 | 25 = a `lead_titles` match · 15–20 = adjacent (`also_search`) · 0 = a title the candidate has never done (e.g. Product Owner for a PMO profile) |
| **Experience band** | 20 | 20 if the candidate's years sit inside the asked range · 10 if one band off · 0 if well outside |
| **Core skill overlap** | 25 | 5 per must-have skill the candidate can evidence from `profile.yaml`, max 25 |
| **Differentiators** | 15 | from `targets.yaml → differentiators` (a language, a certification, a domain) |
| **Practical fit** | 15 | 5 location/arrangement · 5 salary at/above floor (or band suggests it) · 5 competition (under ~50 applicants = 5, under ~150 = 3, 300+ = 0) |

### Bands

| Score | Action |
|---|---|
| 80–100 | **Priority.** Deep tailoring, find a named contact, outreach the same day. |
| 70–79 | **Standard.** Tailored CV + letter. |
| below `score_floor` (default 70) | **Reject.** Log it so it isn't re-surfaced. |

**Why a floor of 70:** in the source campaign every rejection scored 65 or
under and nothing scored 68+ was rejected. The floor is a guardrail setting; a
candidate can change it, but should know why it is there.

**Why competition counts:** a 90-point role with 800 applicants converts worse
than a 70-point role with 20. Apply within hours of a posting going live where
possible.

## 3. Output format (every shortlist)

For each role: score, final apply URL, the years requirement **verbatim**, what
matches, the honest gaps, whether screener questions were read, the best apply
channel (company portal / email / Easy Apply) and why.

Then a **rejected** table with the specific reason per role.

If the market produced fewer good roles than asked for, say so. Six real roles
beat ten padded ones.

## 4. Sourcing habits that work

- Search by **company name** and by **domain vocabulary** (`roles.search_vocabulary`),
  not just job titles. Generic title searches return the wrong seniority and industry.
- Prefer sources that index only live requisitions (ATS-native search such as
  `jobs.workable.com`) over aggregators. See the market pack for the ranked list.
- Check `companies.target` career portals directly each run. They post before the boards.
- Deduplicate against the tracker by company + role + requisition ID with
  `python tools/tracker.py seen candidate --company ... --role_title ... --job_url ...`
  (the same identity rules as `reserve`). A repost under a new title is still a
  duplicate: the command lists the company's other applications to compare.
