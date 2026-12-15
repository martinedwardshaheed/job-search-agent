---
name: guardrails
description: Show or change the candidate's guardrails, meaning how much the agents may do without asking. Covers mode (approve each phase / autopilot / approve every action), per-phase approvals, daily limits, channels, who sends email, pauses and custom rules. Use for "show my rules", "switch to autopilot", "pause outreach until Monday", "always ask before messaging".
argument-hint: "[show | <change in plain words>]"
---

# Guardrails

1. Read `candidate/guardrails.yaml`.
2. No argument or `show` → explain the current settings in plain language, one
   line each, then the non-negotiable rules (CLAUDE.md) that apply regardless.
3. A change → translate it to the YAML change, show the before/after in plain
   words, and **ask the candidate to confirm** before writing it. Examples:
   - "switch to autopilot" → `mode: autopilot`. Warn once: the agents will submit
     and send within the limits without asking. Suggest keeping `outreach_message`
     and `email_send` as approvals at first.
   - "pause outreach until Monday" → add a `pauses` entry with exact dates.
   - "never apply via Easy Apply" → `channels.linkedin_easy_apply: never`.
   - "always ask before messaging" → `approvals.outreach_message: true`.
   - "stop updating yourself" / "ask before updating" → `updates: off` / `ask`
     (default `auto`). "undo the last update" → `python tools/update.py rollback candidate`.
   - "switch to automatic" / "why isn't it applying?" → check `candidate/browser.yaml`.
     If `engine: manual`, explain that manual mode never applies, and on their OK run
     `python tools/browser_setup.py set playwright-profile` (or the automatic option
     they prefer), then ask them to restart Claude Code.
   - "switch to manual" → explain that the agents will then **not apply for them**,
     get an explicit yes, then run `python tools/browser_setup.py set manual --confirm-manual`.
   - Anything that has no field → add it to `custom_rules` verbatim.
4. Refuse changes that would break a non-negotiable rule (e.g. "let the agent do
   my assessments", "skip CAPTCHA by any means", "add experience I don't have").
   Explain why in one sentence.
5. `limits.stop_on_platform_warning` cannot be set to false.
6. After writing, append a dated line to `candidate/lessons.md` recording the change.
