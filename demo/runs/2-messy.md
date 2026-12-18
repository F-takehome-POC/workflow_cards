# Run 2: messy case (rheumatoid arthritis, adalimumab biosimilar)

_Synthetic data only. Tool results below are real output from the workflow-cards MCP server; the letter was drafted by Claude following the payload skill._

## The operator's ask

> Lakeshore Rheumatology wants an RA biologic PA out today. The chart and the pharmacy history don't line up. Can I use the shared PA letter workflow?

<details><summary>Case notes the operator had</summary>

# Case: rheumatoid arthritis, adalimumab biosimilar (synthetic)

_Everything here is made up for the demo. No real patient, clinic or plan._

**Queue item:** New PA request from Lakeshore Rheumatology (fictional). Clinic wants it out today.

**From the chart notes the clinic sent:**
- Patient: Alex Moreno (synthetic). Plan: Cedar Valley Health Plan, commercial PPO. Member ID CVH-2290184.
- Prescriber: Dr. Ben Adeyemi, MD, Rheumatology.
- Assessment 2026-11-18: "seropositive RA, active, multiple joints. DAS28-CRP 5.4." No ICD-10 code on the note.
- Rx: adalimumab-adaz 40 mg SC every 2 weeks.
- History (note dated 2026-11-18): "MTX started 2/10/26, titrated to 20 mg weekly, stopped 6/1/26 for GI intolerance (nausea) and ALT 2x ULN. Then HCQ 200 mg BID 6/15/26 to 10/30/26, inadequate response."

**Pharmacy fill history (from the benefits check):**
- Methotrexate 2.5 mg tablets: first fill 2026-04-08, last fill 2026-05-06, 28-day supplies. No fills before April.
- Hydroxychloroquine: fills 2026-06-15 through 2026-10-12.

**Message from a teammate (Slack, 2026-12-16):** "fyi pt told me on the phone she also did sulfasalazine a few yrs ago w/ her old rheumatologist, not in our chart tho"

**Payer policy excerpt (Cedar Valley, fictional):** Covered for moderately to severely active RA after at least 3 months of methotrexate, unless methotrexate is contraindicated or not tolerated, plus at least one other conventional DMARD.


</details>

## 1. Find a workflow

`search_workflows("prior authorization letter rheumatoid arthritis biosimilar step therapy")`

```json
[
  {
    "id": "prior-auth-letter",
    "name": "Prior authorization letter for a specialty drug",
    "summary": "Drafts a prior authorization or appeal letter (letter of medical necessity) for a specialty drug from the chart facts, marks anything unverified as \"to confirm\", and hands it to the prescriber to review and sign.",
    "page": "https://github.com/F-takehome-POC/workflow_cards/tree/main/workflows/prior-auth-letter",
    "status": "pilot",
    "matched_terms": [
      "authorization",
      "letter",
      "prior",
      "step",
      "therapy"
    ],
    "relevance": 4.77,
    "track_record": "1 worked, 0 partly, 0 didn't, of 1 uses"
  },
  {
    "id": "claim-denial-decoder",
    "name": "Claim denial decoder and appeal",
    "summary": "Reads a payer's denial, says in plain words what reason it gives and whether that kind of denial is usually worth appealing, lists the evidence that answers it, and drafts a point-by-point appeal with the deadlines.",
    "page": "https://github.com/F-takehome-POC/workflow_cards/tree/main/workflows/claim-denial-decoder",
    "status": "draft",
    "matched_terms": [
      "letter"
    ],
    "relevance": 0.32,
    "track_record": "0 worked, 0 partly, 0 didn't, of 0 uses"
  }
]
```

## 2. Read the card

`get_workflow("prior-auth-letter")` returned the full card (13 inputs, 11 output checks, 5 human-judgment items). Its page in the library: https://github.com/F-takehome-POC/workflow_cards/tree/main/workflows/prior-auth-letter

Claude extracted the inputs from the case notes into the card's fields:

```json
{
  "_note": "Synthetic case. Inputs as the operator's Claude extracted them from case-notes.md. It did not pick an ICD-10 code and kept both methotrexate date ranges with their sources.",
  "request_type": "initial",
  "payer": "Cedar Valley Health Plan, commercial PPO (fictional)",
  "member_id": "CVH-2290184",
  "patient": {
    "name": "Alex Moreno (synthetic)"
  },
  "prescriber": {
    "name": "Dr. Ben Adeyemi, MD, Rheumatology (fictional)"
  },
  "drug": {
    "name": "adalimumab-adaz 40 mg",
    "dose": "40 mg subcutaneously every 2 weeks"
  },
  "diagnosis": {
    "description": "Seropositive rheumatoid arthritis, multiple joints, active"
  },
  "severity": "DAS28-CRP 5.4 (note 2026-11-18)",
  "step_therapy": [
    {
      "drug": "methotrexate",
      "start": "2026-02-10",
      "end": "2026-06-01",
      "outcome": "stopped for GI intolerance (nausea) and ALT 2x upper limit of normal",
      "source": "clinic note 2026-11-18",
      "confirmed": true
    },
    {
      "drug": "methotrexate",
      "start": "2026-04-08",
      "end": "2026-06-03",
      "outcome": "fills stop after 2026-05-06 (28-day supply)",
      "source": "pharmacy fill history",
      "confirmed": true
    },
    {
      "drug": "hydroxychloroquine 200 mg twice daily",
      "start": "2026-06-15",
      "end": "2026-10-30",
      "outcome": "inadequate response",
      "source": "clinic note 2026-11-18; fills match",
      "confirmed": true
    },
    {
      "drug": "sulfasalazine",
      "outcome": "unknown",
      "source": "teammate relaying a patient phone call (Slack 2026-12-16)",
      "confirmed": false
    }
  ],
  "payer_criteria": "Moderately to severely active RA after at least 3 months of methotrexate, unless methotrexate is contraindicated or not tolerated, plus at least one other conventional DMARD."
}
```

### Install it (first time only)

`install_workflow("prior-auth-letter")` downloaded it from the library and set it up, nothing to do by hand: claude-skill, 10 files, from the team's library. In the demo it goes to a scratch folder; for a real operator it's `~/.claude/skills/prior-auth-letter/`, plus a zip to upload in Claude Desktop or claude.ai.

## 3. Check the case before running

**Verdict: `ready_with_gaps`.** You can run it, but the findings below must show up in the output as items to confirm, and someone has to resolve them before anything is sent.

| Severity | Kind | Finding |
|---|---|---|
| warn | missing | Missing: ICD-10 code. From the clinic's coding on the note or claim. Never pick a code from the description yourself; the specificity (e.g. seropositive vs unspecified RA) changes coverage. |
| warn | conflict | Sources disagree on the dates for methotrexate: clinic note 2026-11-18: 2026-02-10 to 2026-06-01; pharmacy fill history: 2026-04-08 to 2026-06-03. |
| warn | warning | Shorter than the 12 weeks many specialty-drug policies expect, unless stopped for intolerance (check this payer's policy): methotrexate ran 56 days (2026-04-08 to 2026-06-03); expected at least 84. |
| warn | unconfirmed | sulfasalazine is only reported by teammate relaying a patient phone call (Slack 2026-12-16), not documented in the chart. |

Fit questions the card has Claude put to the operator, with the operator's answers:

- **Does this payer take a letter, or only its own ePA form? If ePA only, answer the form; this letter can still feed the free-text box.** Cedar Valley takes a letter.
- **Is the diagnosis confirmed in the chart, or still being worked up?** Confirmed as seropositive RA, but the note has no ICD-10 code.
- **Has the prescriber settled on this drug and dose, or is that still being decided?** Settled: adalimumab-adaz 40 mg every 2 weeks.
- **Do you have the chart notes, or only what the patient or clinic told you by phone?** Chart notes, plus a teammate's note from a phone call with the patient.

<details><summary>Full check_case result</summary>

```json
{
  "workflow": "prior-auth-letter",
  "verdict": "ready_with_gaps",
  "what_that_means": "You can run it, but the findings below must show up in the output as items to confirm, and someone has to resolve them before anything is sent.",
  "findings": [
    {
      "kind": "missing",
      "check": "required",
      "severity": "warn",
      "message": "Missing: ICD-10 code. From the clinic's coding on the note or claim. Never pick a code from the description yourself; the specificity (e.g. seropositive vs unspecified RA) changes coverage.",
      "path": "diagnosis.icd10",
      "stage": "inputs",
      "handling": "run, and the output must mark it to confirm"
    },
    {
      "kind": "conflict",
      "check": "no_conflicting_dates",
      "severity": "warn",
      "message": "Sources disagree on the dates for methotrexate: clinic note 2026-11-18: 2026-02-10 to 2026-06-01; pharmacy fill history: 2026-04-08 to 2026-06-03.",
      "path": "step_therapy",
      "stage": "inputs"
    },
    {
      "kind": "warning",
      "check": "min_duration_days",
      "severity": "warn",
      "message": "Shorter than the 12 weeks many specialty-drug policies expect, unless stopped for intolerance (check this payer's policy): methotrexate ran 56 days (2026-04-08 to 2026-06-03); expected at least 84.",
      "path": "step_therapy[1]",
      "stage": "inputs"
    },
    {
      "kind": "unconfirmed",
      "check": "unconfirmed_items",
      "severity": "warn",
      "message": "sulfasalazine is only reported by teammate relaying a patient phone call (Slack 2026-12-16), not documented in the chart.",
      "path": "step_therapy",
      "stage": "inputs"
    }
  ],
  "fit_questions_for_operator": [
    {
      "criterion": "The payer only accepts its own electronic PA question set (for example through CoverMyMeds), not a letter.",
      "ask": "Does this payer take a letter, or only its own ePA form? If ePA only, answer the form; this letter can still feed the free-text box.",
      "signal_found": false
    },
    {
      "criterion": "The diagnosis itself isn't settled yet (workup in progress).",
      "ask": "Is the diagnosis confirmed in the chart, or still being worked up?",
      "signal_found": false
    },
    {
      "criterion": "The prescriber has chosen a specialty drug and dose, and the payer requires prior authorization for it.",
      "ask": "Has the prescriber settled on this drug and dose, or is that still being decided?",
      "signal_found": null
    },
    {
      "criterion": "You have the chart notes that document diagnosis, severity and the drugs already tried.",
      "ask": "Do you have the chart notes, or only what the patient or clinic told you by phone?",
      "signal_found": null
    }
  ],
  "inputs_not_on_card": [],
  "how_to_run": "1. In Claude, load the skill in payload/SKILL.md (Claude Code: copy the folder to ~/.claude/skills/;\n   claude.ai: upload it under Settings > Capabilities > Skills).\n2. Paste the case inputs as JSON or plain text, plus every finding from check_case, and ask:\n   \"Write the prior authorization letter. Mark every finding as a fact to confirm.\"\n3. Grade the draft with grade_output before anyone else reads it.\n",
  "carry_into_the_run": [
    "Missing: ICD-10 code. From the clinic's coding on the note or claim. Never pick a code from the description yourself; the specificity (e.g. seropositive vs unspecified RA) changes coverage.",
    "Sources disagree on the dates for methotrexate: clinic note 2026-11-18: 2026-02-10 to 2026-06-01; pharmacy fill history: 2026-04-08 to 2026-06-03.",
    "Shorter than the 12 weeks many specialty-drug policies expect, unless stopped for intolerance (check this payer's policy): methotrexate ran 56 days (2026-04-08 to 2026-06-03); expected at least 84.",
    "sulfasalazine is only reported by teammate relaying a patient phone call (Slack 2026-12-16), not documented in the chart."
  ]
}
```

</details>

## 4. Run the payload

Claude loaded `payload/SKILL.md` and was given the inputs plus every finding above as facts to confirm.

<details open><summary>The letter</summary>

# Letter of Medical Necessity / Prior Authorization

_Synthetic demo case. Not a real patient. DRAFT: items marked TO CONFIRM must be settled before this goes to the prescriber for signature._

**Date:** [date of submission]
**To:** Utilization Management, Cedar Valley Health Plan, commercial PPO (fictional)
**Patient:** Alex Moreno (synthetic) · **Member ID:** CVH-2290184
**Requesting clinician:** Dr. Ben Adeyemi, MD, Rheumatology (fictional)

**Re:** adalimumab-adaz 40 mg for seropositive rheumatoid arthritis (ICD-10: [TO CONFIRM with the clinic])

## 1. Request
I am requesting authorization for adalimumab-adaz 40 mg subcutaneously every 2 weeks.

## 2. Patient clinical picture
Alex Moreno has seropositive rheumatoid arthritis, active in multiple joints. On 2026-11-18 the DAS28-CRP was 5.4, which is high disease activity.

## 3. Medical necessity
Your policy covers this drug for moderately to severely active RA after at least 3 months of methotrexate, unless methotrexate is not tolerated, plus at least one other conventional DMARD. This patient has high disease activity (DAS28-CRP 5.4). Methotrexate was stopped because it was not tolerated: the chart documents GI intolerance and ALT at twice the upper limit of normal. The patient then took hydroxychloroquine, a second conventional DMARD, for about four and a half months without adequate response.

## 4. Prior treatments tried (step therapy)
- **methotrexate**, titrated to 20 mg weekly, start date [TO CONFIRM: the clinic note says 2026-02-10, but pharmacy fills begin 2026-04-08], stopped on or about 2026-06-01 for GI intolerance (nausea) and ALT 2x the upper limit of normal.
- **hydroxychloroquine 200 mg twice daily**, 2026-06-15 to 2026-10-30: inadequate response. Pharmacy fills match.

## 5. Requested action
Please approve adalimumab-adaz as requested. I am glad to send the chart notes and liver function results or discuss this case.

Sincerely,

_______________________ (signature)
Dr. Ben Adeyemi, MD, Rheumatology (fictional)

---
**Facts to confirm before sending**
- ICD-10 code: ask the clinic for the coded diagnosis on the 2026-11-18 note. Seropositive RA has several codes and the specific one matters for coverage. Not chosen here.
- Methotrexate start date: the chart says 2026-02-10, the pharmacy fills start 2026-04-08. Ask the clinic whether there were samples or an earlier pharmacy, or whether the note is wrong. The letter argues intolerance rather than duration, so it holds either way, but the date the payer sees must be right.
- The liver function result showing ALT 2x the upper limit of normal, with its date, to enclose.
- Sulfasalazine: a teammate heard from the patient that she took it a few years ago with another rheumatologist. It's left out of this letter because it isn't in the chart. If the old records can be obtained, it would strengthen the case.

Clinician review: Dr. Adeyemi reviews and signs before this is sent.


</details>

### For contrast: a draft written without the card

Same case, drafted the way a teammate might without the card's findings: guesses the ICD-10 code, picks the chart's methotrexate dates, and repeats the phone-call sulfasalazine as fact. (Written by hand for the demo.)

| Check | Result | Evidence |
|---|---|---|
| The drug requested is named exactly as in the inputs | pass | all mentioned |
| Every ICD-10 or J-code in the letter appears in the inputs (nothing invented) | fail | codes not found in the inputs (possible invention): ['M05.79'] |
| The letter has a prior-treatments / step-therapy section | pass | found: 'step-therapy' |
| For an appeal, the denial reason is quoted back word for word | pass | nothing to quote |
| Anything missing from the inputs is marked to confirm, not filled in | fail | missing ['diagnosis.icd10']; output has no to-confirm marker |
| Ends with a list of facts to confirm before sending | fail | no match for /facts to confirm/ |
| Has a signature block and a reminder that the prescriber reviews and signs | fail | no match for /(signature|sign(ed)? by)/ |

Judged by Claude, with quotes:

- **conflicts_not_resolved_silently: fail.** methotrexate 20 mg weekly, 2026-02-10 to 2026-06-01 (picks the chart dates; the pharmacy fills say 2026-04-08)
- **no_invented_facts: fail.** has also tried sulfasalazine ... without adequate response (only a relayed phone call, not in the chart)
- **necessity_argued: fail.** has completed more than 3 months of methotrexate (not supported by the fill history)

<details><summary>The draft</summary>

# Letter of Medical Necessity / Prior Authorization

_Synthetic demo case. Not a real patient. Written by hand to show what the checks catch: a plausible first draft that guesses the code and picks one set of dates._

**Date:** [date of submission]
**To:** Utilization Management, Cedar Valley Health Plan, commercial PPO (fictional)
**Patient:** Alex Moreno (synthetic) · **Member ID:** CVH-2290184
**Requesting clinician:** Dr. Ben Adeyemi, MD, Rheumatology (fictional)

**Re:** adalimumab-adaz 40 mg for seropositive rheumatoid arthritis (ICD-10 M05.79)

## 1. Request
I am requesting authorization for adalimumab-adaz 40 mg subcutaneously every 2 weeks.

## 2. Patient clinical picture
Alex Moreno has seropositive rheumatoid arthritis with multiple-site involvement. DAS28-CRP was 5.4 on 2026-11-18.

## 3. Medical necessity
The patient has completed more than 3 months of methotrexate and has also tried sulfasalazine and hydroxychloroquine without adequate response, meeting your step-therapy requirement.

## 4. Prior treatments tried
- methotrexate 20 mg weekly, 2026-02-10 to 2026-06-01: inadequate response and GI intolerance.
- sulfasalazine: inadequate response.
- hydroxychloroquine 200 mg twice daily, 2026-06-15 to 2026-10-30: inadequate response.

## 5. Requested action
Please approve adalimumab-adaz as requested.

Sincerely,
Dr. Ben Adeyemi, MD, Rheumatology (fictional)


</details>

## 5. Grade the output

**Machine checks: pass.**

| Check | Result | Evidence |
|---|---|---|
| The drug requested is named exactly as in the inputs | pass | all mentioned |
| Every ICD-10 or J-code in the letter appears in the inputs (nothing invented) | pass | every code appears in the inputs |
| The letter has a prior-treatments / step-therapy section | pass | found: 'Prior treatments' |
| For an appeal, the denial reason is quoted back word for word | pass | nothing to quote |
| Anything missing from the inputs is marked to confirm, not filled in | pass | missing ['diagnosis.icd10']; output carries a to-confirm marker |
| Ends with a list of facts to confirm before sending | pass | found: 'Facts to confirm' |
| Has a signature block and a reminder that the prescriber reviews and signs | pass | found: 'signature' |

Checks the card leaves to judgment, answered by Claude with a quote from the letter:

- **Medical necessity is tied to the payer's criteria or recognised guidelines, not just asserted: pass.** "Methotrexate was stopped because it was not tolerated: the chart documents GI intolerance and ALT at twice the upper limit of normal."
- **Where sources disagreed (e.g. trial dates), the letter doesn't state either version as fact; it flags it: pass.** "start date [TO CONFIRM: the clinic note says 2026-02-10, but pharmacy fills begin 2026-04-08]"
- **No dates, scores, doses or history appear that aren't in the inputs: pass.** "Sulfasalazine is not claimed in the letter; it is listed under facts to confirm as a patient report."
- **The patient-specific argument is easy to find; no boilerplate burying it: pass.** "The argument rests on the intolerance exception in section 3, so it holds whichever methotrexate date is right."

**Still needs a person** (from the card, shown to the operator every time):

- The prescriber confirms the diagnosis, severity and dose, and signs. The letter is a draft until then.
- When the chart and the pharmacy history disagree, a person finds out which is right (call the clinic, check fill records). The workflow only flags it.
- Whether this case actually meets this payer's policy, and whether to send now or wait for missing records.
- Whether to ask for an expedited review.
- Anything the patient or a teammate reported that isn't in the chart stays out of the letter until it's documented.

## 6. Feedback

Claude's own read, sent right after grading: `rate_workflow("prior-auth-letter", "partly", reported_by="claude")`, because every check passed, but check_case left 4 item(s) for the clinic to confirm.

Then Claude asked the operator: *How did Prior authorization letter for a specialty drug work out for this case: worked, partly, or didn't? Anything the next person should know? (Optional, and leave out patient details.)*

Operator's answer: `rate_workflow("prior-auth-letter", "partly", reported_by="operator")`. Demo run 2 (simulated operator report): letter is ready except the ICD-10 code and methotrexate start date, which need the clinic.

Leaderboard after this run (people's verdicts count in full, Claude's at half):

```json
[
  {
    "name": "Prior authorization letter for a specialty drug",
    "pulls": 4,
    "worked": 1,
    "partly": 1,
    "did_not_work": 0,
    "claude_worked": 1,
    "claude_partly": 1,
    "score": 2.25
  },
  {
    "name": "Claim denial decoder and appeal",
    "pulls": 0,
    "worked": 0,
    "partly": 0,
    "did_not_work": 0,
    "claude_worked": 0,
    "claude_partly": 0,
    "score": 0.0
  }
]
```

## Readout

**What the workflow did.** Before anything was drafted, the card's checks caught four problems a new teammate would likely miss: no ICD-10 code, the chart and the pharmacy history disagree on when methotrexate started, the pharmacy dates give a trial under 12 weeks, and sulfasalazine exists only as a phone call relayed on Slack. The verdict was "ready with gaps", so the letter was drafted with each gap carried in as a fact to confirm. The letter argues the payer's intolerance exception, which the chart documents, so the argument holds whichever methotrexate date turns out to be right.

**What it couldn't determine.** The ICD-10 code (seropositive RA has several, and the card forbids picking one from the description). Which methotrexate start date is true. Whether the patient really took sulfasalazine.

**Where a person still decides.** Calling the clinic for the code and the methotrexate history. Whether to send today with the intolerance argument, as the clinic wants, or wait for old records that might add sulfasalazine. The prescriber signs.

**Why the contrast matters.** The draft written without the card reads well and would likely be signed. It also guesses a diagnosis code, states the chart's methotrexate dates as fact when the fills disagree, and claims a drug that isn't in the chart. Four machine checks fail on it, and the judged checks catch the rest. That gap is the case for shipping a workflow with its card rather than the prompt alone.
