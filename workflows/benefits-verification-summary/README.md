# Benefits verification summary for the prescriber's office

> Turns specialty-drug benefits verification notes (payer calls, a portal readout, or both) into a one-screen summary for the prescriber's office: a status line on whether coverage is confirmed for the planned start date, then one table of what the payer said, each fact tagged with its source. Flags calls with no reference number, plan dates near the start, and sources that disagree, instead of guessing.

**Shared by:** Gabe · **Team:** Access Operations (fictional) · **Status:** pilot · **Payload:** claude-skill in [`payload/`](payload/)

This README is generated from [`workflow-card.yaml`](workflow-card.yaml), the front page that sits beside the payload. This folder is one entry in the team's workflow registry. If you use the [workflow-cards MCP](../../README.md), your Claude reads the card for you: it checks a case fits, checks your inputs, and grades the output.

## Use it when

- You've finished a benefits check for a specialty drug (at least one payer call or portal check) and the prescriber's office needs the results.
- You're re-verifying benefits for a patient already on therapy, for a new plan year or a plan change.
- You have notes from more than one source (a call and the portal, or two calls) and need them written up side by side without picking one.

## Don't use it when

- The benefits check hasn't been done yet. This writes up what the payer said; it doesn't run the check.
- You need the prior authorization letter itself. Use the prior-auth-letter workflow.
- The summary is for the patient (a cost estimate or an explanation of benefits). This one is written for the prescriber's office.
- A claim was already denied after the drug was given. Use the claim-denial-decoder workflow.

## What to give it

| Input | Needed? | How to check it |
|---|---|---|
| Patient name | Required (mark to confirm if missing) | Exactly as on the insurance card. |
| Member ID | Required (mark to confirm if missing) | Copy from the insurance card or the portal, never from memory or an old case. |
| Payer and plan type (commercial, Medicare Advantage, Medicaid managed care) | Required | As on the card or the portal's eligibility screen. |
| Prescriber's office (who receives the summary) | Required | The office that ordered the drug and will act on the summary. |
| Drug (name and strength) | Required | Exactly as on the prescription or referral, including the biosimilar name if one is prescribed. |
| J-code or NDC, if the case has one | Optional | Only if it's already on the referral or the prescription. Never look one up from the drug name. |
| Planned start date (first dose or first fill) | Required | From the office or the infusion schedule. If it's only "as soon as possible", ask for a target date; the status depends on it. |
| Sources, one per payer call, portal check, payer letter, teammate message or patient report | Required | Each with its date. Calls also need the rep's name and the reference number, copied from your call log. Keep a teammate's or patient's report as its own source, even when it sounds certain. |

## How to run it

1. In Claude, load the skill in payload/SKILL.md (Claude Code: copy the folder to ~/.claude/skills/;
   claude.ai: upload it under Settings > Capabilities > Skills).
2. Paste the call notes, portal readout and any teammate messages as they are (or JSON with the input
   names on this card), plus every finding from check_case, and ask: "Write up the BV summary for the office."
3. Grade the draft with grade_output, then check it against the call log and the portal screen before
   anyone sends it.

Needs: Claude with Skills enabled

## How to judge the output

A one-screen summary (about 25 lines) for the prescriber's office: a status line (ready, ready with gaps or not ready) that says whether coverage is confirmed for the planned start date; one table of what the payer said (coverage, term date, plan year and reset date, benefit, prior authorization, specialty pharmacy or site of care, deductible, out-of-pocket max, cost share) with a source tag on every fact; one to three sentences for the office; the not-a-guarantee line; and an internal list of what to confirm before sending.

- [ ] Opens with a status of ready, ready with gaps or not ready that answers "is coverage confirmed for the planned start date?" _(machine-checked)_
- [ ] The drug is named exactly as in the inputs _(machine-checked)_
- [ ] The member ID appears exactly as in the inputs _(machine-checked)_
- [ ] Every call reference number appears exactly as in the inputs _(machine-checked)_
- [ ] Every J-code in the summary appears in the inputs (nothing looked up) _(machine-checked)_
- [ ] The Plan year row gives the reset date _(machine-checked)_
- [ ] Includes "Benefits quoted by the payer are not a guarantee of payment." _(machine-checked)_
- [ ] Nothing says the drug will be covered, approved or paid _(machine-checked)_
- [ ] Ends with "To confirm before sending" _(machine-checked)_
- [ ] Every fact in the table carries a source tag
- [ ] Where sources disagree, both versions are in the same row and neither is picked
- [ ] A call with no reference number is marked on the Sources line and on the to-confirm list
- [ ] Teammate and patient reports are tagged unverified and don't change any other row
- [ ] Nothing appears that no source stated; gaps say "Not stated"
- [ ] Fits on one screen, and no point is made twice

## Still needs a person

- The operator checks the draft against the call log and the portal screen, and a person sends it to the office. The summary is a draft until then.
- When sources disagree, or a call has no reference number, a person calls the payer back. The workflow only flags it.
- Whether to tell the office to hold the start date, and for how long.
- A plan change reported by the patient or a teammate is confirmed with the payer before anyone acts on it.

## Examples

These are also the workflow's tests: each example output must pass the machine checks above.

- **Multiple sclerosis infusion, ocrelizumab, medical benefit (ready)**: [input](examples/01-ocrelizumab-ready/input.json) → [output](examples/01-ocrelizumab-ready/output.md)
- **Atopic dermatitis, dupilumab, plan may end before the start (not ready)**: [input](examples/02-dupilumab-not-ready/input.json) → [output](examples/02-dupilumab-not-ready/output.md). Awkward case. Portal and call disagree on the term date, the call has no reference number, and a teammate reports an unverified plan change.
- **Rheumatoid arthritis, adalimumab-adaz, pharmacy benefit (ready with gaps)**: [input](examples/03-adalimumab-gaps/input.json) → [output](examples/03-adalimumab-gaps/output.md). Deductible not stated and the plan year resets about 40 days after the start.

## From the author

I use this after every specialty-drug benefits check, before anything goes to the prescriber's office.
What the skill alone doesn't teach a new teammate:
- A call with no reference number didn't settle anything. Its facts still go in the summary, but get the
  number before the office acts on them.
- Check the plan's end date and reset date against the planned start, not against today. Most surprises
  are a plan that ends December 31 or a deductible that resets right after the first dose.
- When the portal and the call disagree, don't trust the one that looks more official. Show both and call back.
- "On the formulary" isn't "covered", and a patient's or teammate's word about a new plan isn't a coverage
  fact until the payer confirms it.
The summary is always a draft. I read it against the call log and the portal screen before it goes out.
