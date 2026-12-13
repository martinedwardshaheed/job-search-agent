---
name: follow-ups
description: Find applications whose follow-up is due (day 5–7 and day 12 after applying), draft personalised follow-ups to the named contact or on the original thread, and send them within the candidate's guardrails; mark day-21 silences. Use for "what follow-ups are due?", "chase my applications".
---

1. `python tools/tracker.py due candidate` → rows with `followup_1_due` or
   `followup_2_due` on/before today and not yet sent, and rows to mark `silent` (21+ days).
2. Skip anything inside a `pauses` window and any row whose status moved beyond `applied`.
3. Dispatch `outreach-agent` with the list. It drafts each follow-up
   (`playbooks/outreach.md` cadence), one specific line per role, no template blast.
4. Gate `follow_up` (and `email_send` / `outreach_message` for the channel): show
   the drafts and wait for approval if required.
5. After sending (or the candidate confirming they sent it), set
   `followup_N_sent` with `tracker.py update`. Mark day-21 rows `silent`.
