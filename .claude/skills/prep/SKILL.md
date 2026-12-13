---
name: prep
description: Prepare for an interview, assessment centre or take-home assignment for a specific application, including company brief, STAR stories, gap answers, salary script and cheat sheet, or an assignment workspace with a submission folder, a guidance folder and options for the candidate to choose. Use for "I have an interview with X", "help me with this assignment", "prep me for Thursday".
argument-hint: "<company or tracker row> [interview | assignment]"
---

1. Find the tracker row and the invitation/brief (ask the candidate to drop any
   attachment into `candidate/inputs/`).
2. Interview → dispatch `interview-coach` for an interview pack.
   Assignment → dispatch `interview-coach` in assignment mode. Present the options
   it prepares and **let the candidate choose** before anything final is built.
3. Live tests and assessments: provide practice and conditions only, never answers.
4. Update the tracker status (`interview` / `assessment`) and add the date to
   `candidate/state/` so `/today` reminds the candidate.
5. Nothing is sent to the employer until the candidate says so (`email_send` gate).
