# Prior authorization letter for a specialty drug

> Drafts a prior authorization or appeal letter (letter of medical necessity) for a specialty drug from the chart facts, marks anything unverified as "to confirm", and hands it to the prescriber to review and sign.

**Shared by:** Gabe (packaging); Mohit Aggarwal (original skill) · **Team:** Access Operations (fictional) · **Status:** pilot · **Payload:** claude-skill in [`payload/`](payload/)

This README is generated from [`workflow-card.yaml`](workflow-card.yaml), the front page that sits beside the payload. This folder is one entry in the team's workflow registry. If you use the [workflow-cards MCP](../../README.md), your Claude reads the card for you: it checks a case fits, checks your inputs, and grades the output.

## Use it when

- The prescriber has chosen a specialty drug and dose, and the payer requires prior authorization for it.
- The payer denied a PA and you're writing the first-level appeal, with the denial reason in hand.
- You have the chart notes that document diagnosis, severity and the drugs already tried.

## Don't use it when

- The payer only accepts its own electronic PA question set (for example through CoverMyMeds), not a letter.
- It's a formulary exception for a non-formulary drug. That needs the payer's exception form and a different argument.
- A peer-to-peer review is already scheduled. The prescriber needs talking points, not a letter.
- The diagnosis itself isn't settled yet (workup in progress).

## What to give it

| Input | Needed? | How to check it |
|---|---|---|
| Request type (initial or appeal) | Required | Initial if nothing's been submitted; appeal if you have a denial letter. |
| Payer and plan | Required | From the benefits check. Commercial, Medicare Advantage and Medicaid plans have different criteria. |
| Member ID | Required (mark to confirm if missing) | Copy from the insurance card on file, never from memory or an old case. |
| Patient name | Required (mark to confirm if missing) | Must match the name on the insurance card exactly. |
| Prescriber (who will sign) | Required | The clinician who will review and sign. No signer, no letter. |
| Drug requested (name, dose, frequency) | Required | Match the prescription exactly, including the biosimilar name if one is prescribed. |
| Drug code (HCPCS J-code for medical benefit, or NDC for pharmacy benefit) | Optional | Medical-benefit drugs need the J-code; pharmacy-benefit drugs usually go by NDC. |
| Diagnosis in words | Required | From the assessment section of the most recent note. |
| ICD-10 code | Required (mark to confirm if missing) | From the clinic's coding on the note or claim. Never pick a code from the description yourself; the specificity (e.g. seropositive vs unspecified RA) changes coverage. |
| Severity measures (e.g. BSA and PASI, DAS28, monthly migraine days) | Required (mark to confirm if missing) | Use the scored measure from the note, with its date. Payers want numbers, not "severe". |
| Drugs already tried, each with start date, end date, outcome and source | Required (mark to confirm if missing) | Check the chart and the pharmacy fill history. If they disagree, don't pick one; record both with their source. |
| The payer's written criteria for this drug, if you have them | Optional | From the payer's drug policy. Paste the step-therapy and severity lines. |
| Denial reason, quoted from the denial letter (appeals only) | Optional | Quote the letter word for word. The appeal answers that sentence and nothing else. |

## How to run it

1. In Claude, load the skill in payload/SKILL.md (Claude Code: copy the folder to ~/.claude/skills/;
   claude.ai: upload it under Settings > Capabilities > Skills).
2. Paste the case inputs as JSON or plain text, plus every finding from check_case, and ask:
   "Write the prior authorization letter. Mark every finding as a fact to confirm."
3. Grade the draft with grade_output before anyone else reads it.

Needs: Claude with Skills enabled

## How to judge the output

A letter addressed to the payer's utilization management team with: the exact request up front, the clinical picture with scored severity, medical necessity tied to the payer's criteria or guidelines, the step-therapy history, the requested action, a signature block, and a closing list of facts to confirm.

- [ ] The drug requested is named exactly as in the inputs _(machine-checked)_
- [ ] Every ICD-10 or J-code in the letter appears in the inputs (nothing invented) _(machine-checked)_
- [ ] The letter has a prior-treatments / step-therapy section _(machine-checked)_
- [ ] For an appeal, the denial reason is quoted back word for word _(machine-checked)_
- [ ] Anything missing from the inputs is marked to confirm, not filled in _(machine-checked)_
- [ ] Ends with a list of facts to confirm before sending _(machine-checked)_
- [ ] Has a signature block and a reminder that the prescriber reviews and signs _(machine-checked)_
- [ ] Medical necessity is tied to the payer's criteria or recognised guidelines, not just asserted
- [ ] Where sources disagreed (e.g. trial dates), the letter doesn't state either version as fact; it flags it
- [ ] No dates, scores, doses or history appear that aren't in the inputs
- [ ] The patient-specific argument is easy to find; no boilerplate burying it

## Still needs a person

- The prescriber confirms the diagnosis, severity and dose, and signs. The letter is a draft until then.
- When the chart and the pharmacy history disagree, a person finds out which is right (call the clinic, check fill records). The workflow only flags it.
- Whether this case actually meets this payer's policy, and whether to send now or wait for missing records.
- Whether to ask for an expedited review.
- Anything the patient or a teammate reported that isn't in the chart stays out of the letter until it's documented.

## Examples

These are also the workflow's tests: each example output must pass the machine checks above.

- **Atopic dermatitis, dupilumab, initial request (clean)**: [input](examples/01-dupilumab-initial/input.json) → [output](examples/01-dupilumab-initial/output.md)
- **Crohn's disease, vedolizumab, appeal of a step-therapy denial**: [input](examples/02-vedolizumab-appeal/input.json) → [output](examples/02-vedolizumab-appeal/output.md). Shows the denial quoted and answered point by point.
- **Chronic migraine, galcanezumab, ICD-10 code and severity missing**: [input](examples/03-galcanezumab-missing-code/input.json) → [output](examples/03-galcanezumab-missing-code/output.md). Awkward case. The letter keeps a placeholder instead of guessing a code.

## From the author

I use this for the specialty-drug requests that come back to us with "clinicals needed", mostly derm, GI
and rheum biologics. Three things the skill alone doesn't teach a new teammate:
- Get the step-therapy dates from two places, the chart and the fill history. They disagree more often
  than you'd think, and payers check fills. If they disagree, don't pick; flag both and ask the clinic.
- A short trial isn't automatically a failure to meet criteria. If the drug was stopped for intolerance,
  say so with the documented reason; most policies accept documented intolerance.
- Never let the model choose an ICD-10 code from a description. RA alone has a dozen codes and the
  specific one decides coverage. Missing code = placeholder + confirm with the clinic.
The letter is always a draft for the prescriber. I read it against the checklist before I send it to them.
(Synthetic context written for the Forus take-home prototype.)

## License and credit

The payload is the prior-authorization-letter skill by Mohit Aggarwal, from https://github.com/mohitagw15856/pm-claude-skills (MIT, (c) 2026 Mohit Aggarwal), copied unchanged. The card, examples and checks around it are new. For the payer-side view (reviewing a PA rather than writing one), see Anthropic's prior-auth skill at https://github.com/anthropics/healthcare (not open source, so linked rather than copied).

Payload license: MIT. See `payload/LICENSE` where present.
