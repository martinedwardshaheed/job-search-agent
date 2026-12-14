---
name: follow-ups
description: Find applications whose follow-up is due (day 5–7 and day 12 after applying), draft personalised follow-ups to the named contact or on the original thread, and send them within the candidate's guardrails; mark day-21 silences. Use for "what follow-ups are due?", "chase my applications".
---

1. `python tools/tracker.py due candidate` → rows with `followup_1_due` or
   `followup_2_due` on/before today and not yet sent, and rows to mark `silent` (21+ days).
2. Skip anything inside a `pauses` window and any row whose status moved beyond `applied`.
   An automated receipt (`receipt_date` set) does **not** stop follow-ups: the row is
   still `applied`. A real recruiter reply (`recruiter-replied` or later) does. Rows
   under "CLASSIFY FIRST" (old `acknowledged`): look at the evidence (the email) and run
   `tracker.py classify ... --as receipt|reply` before following up.
3. Dispatch `outreach-agent` with the list. It drafts each follow-up
   (`playbooks/outreach.md` cadence), one specific line per role, no template blast.
4. **Both** gates apply: `follow_up` and the channel's own gate (`email_send` for
   email, `outreach_message` for a LinkedIn message). For each draft write an action
   file (`"kind": "follow_up"`, `"channel"`, `"recipient"`, `"content"`) and run
   `python tools/policy.py check candidate --action <file>`. `ASK` → show the exact
   recipient and text and wait; on approval, `policy.py approve … --fingerprint <fp>` as its own command. `BLOCK` (pause,
   dry-run, manual mode, or the candidate sends email themselves) → hand the draft to
   the candidate. Re-run `check --consume` immediately before sending.
5. After sending (or the candidate confirming they sent it), set
   `followup_N_sent` with `tracker.py update`. Mark day-21 rows `silent`.
