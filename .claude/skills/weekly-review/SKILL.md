---
name: weekly-review
description: Weekly pipeline review. Covers numbers first (applications, reply rate by channel and market, named-contact effect), rejections and reasons, recurring closable vs non-closable gaps, the honest-math verdict on positioning, and an updated study plan. Use for "how are we doing?", "weekly review", "is it working?".
---

1. Run `/inbox` first so statuses are current.
2. Dispatch `pipeline-analyst`. It writes `candidate/reviews/YYYY-MM-DD-review.md`.
3. If the honest-math test fails (under 2% replies after 100+ applications, or
   under 2 recruiter replies in two weeks), present the analyst's positioning
   rewrite proposal and **ask the candidate** before changing
   `targets.yaml` or the CV title lines.
4. Pass the closable gaps to `career-coach` to refresh `candidate/skill-plan.md`.
5. Show the candidate: the numbers, the verdict, the top 3 changes proposed, and
   the follow-ups due this week.
