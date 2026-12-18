# Run 1: ordinary case (plaque psoriasis, risankizumab)

_Synthetic data only. Tool results below are real output from the workflow-cards MCP server; the letter was drafted by Claude following the payload skill._

## The operator's ask

> Clinicals needed on a psoriasis PA from Riverbend Dermatology. Is there a shared workflow for writing the letter?

<details><summary>Case notes the operator had</summary>

# Case: plaque psoriasis, risankizumab (synthetic)

_Everything here is made up for the demo. No real patient, clinic or plan._

**Queue item:** New PA request from Riverbend Dermatology (fictional). Payer returned "clinicals needed".

**From the referral and chart notes the clinic sent:**
- Patient: Morgan Lee (synthetic). Plan: Northwind Health Plan, commercial PPO. Member ID NWH-0081132.
- Prescriber: Dr. Hana Sato, MD, Dermatology.
- Dx: plaque psoriasis, L40.0. Visit 2026-11-10: BSA 15%, PASI 14, DLQI 16. Scalp and both elbows, knees.
- Rx: risankizumab-rzaa 150 mg SC at weeks 0 and 4, then every 12 weeks.
- Tried: clobetasol 0.05% ointment 2025-10-01 to 2026-01-10, inadequate. Methotrexate 15 mg weekly 2026-01-12 to 2026-05-18, inadequate response at 16 weeks. NB-UVB phototherapy 3x weekly 2026-05-26 to 2026-09-01, inadequate.
- Pharmacy fill history for methotrexate matches the chart (first fill 2026-01-12, last fill 2026-04-20, 28-day supplies).

**Payer policy excerpt (Northwind, fictional):** Covered for moderate-to-severe plaque psoriasis (BSA >= 10% or PASI >= 10) after inadequate response to at least one conventional systemic therapy or phototherapy.


</details>

## 1. Find a workflow

`search_workflows("prior auth letter biologic psoriasis clinicals needed")`

```json
[
  {
    "id": "prior-auth-letter",
    "name": "Prior authorization letter for a specialty drug",
    "summary": "Drafts a prior authorization or appeal letter (letter of medical necessity) for a specialty drug from the chart facts, marks anything unverified as \"to confirm\", and hands it to the prescriber to review and sign.",
    "page": "https://github.com/F-takehome-POC/workflow_cards/tree/main/workflows/prior-auth-letter",
    "status": "pilot",
    "matched_terms": [
      "biologic",
      "letter",
      "prior"
    ],
    "relevance": 2.47,
    "track_record": "0 worked, 0 partly, 0 didn't, of 0 uses"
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
  "_note": "Synthetic case. Inputs as the operator's Claude extracted them from case-notes.md.",
  "request_type": "initial",
  "payer": "Northwind Health Plan, commercial PPO (fictional)",
  "member_id": "NWH-0081132",
  "patient": {
    "name": "Morgan Lee (synthetic)"
  },
  "prescriber": {
    "name": "Dr. Hana Sato, MD, Dermatology (fictional)"
  },
  "drug": {
    "name": "risankizumab-rzaa 150 mg",
    "dose": "150 mg subcutaneously at weeks 0 and 4, then every 12 weeks"
  },
  "diagnosis": {
    "description": "Plaque psoriasis",
    "icd10": "L40.0"
  },
  "severity": "BSA 15%, PASI 14, DLQI 16 (visit 2026-11-10); scalp, both elbows and knees",
  "step_therapy": [
    {
      "drug": "clobetasol 0.05% ointment",
      "start": "2025-10-01",
      "end": "2026-01-10",
      "outcome": "inadequate response",
      "source": "clinic notes",
      "confirmed": true
    },
    {
      "drug": "methotrexate 15 mg weekly",
      "start": "2026-01-12",
      "end": "2026-05-18",
      "outcome": "inadequate response at 16 weeks",
      "source": "clinic notes; matches pharmacy fills",
      "confirmed": true
    },
    {
      "drug": "NB-UVB phototherapy 3x weekly",
      "start": "2026-05-26",
      "end": "2026-09-01",
      "outcome": "inadequate response",
      "source": "clinic notes",
      "confirmed": true
    }
  ],
  "payer_criteria": "Moderate-to-severe plaque psoriasis (BSA >= 10% or PASI >= 10) after inadequate response to at least one conventional systemic therapy or phototherapy."
}
```

### Install it (first time only)

`install_workflow("prior-auth-letter")` downloaded it from the library and set it up, nothing to do by hand: claude-skill, 10 files, from the team's library. In the demo it goes to a scratch folder; for a real operator it's `~/.claude/skills/prior-auth-letter/`, plus a zip to upload in Claude Desktop or claude.ai.

## 3. Check the case before running

**Verdict: `ready`.** Inputs are complete and consistent. Run it.

No missing, invalid or conflicting inputs.

Fit questions the card has Claude put to the operator, with the operator's answers:

- **Does this payer take a letter, or only its own ePA form? If ePA only, answer the form; this letter can still feed the free-text box.** Northwind takes a letter by fax or portal.
- **Is the diagnosis confirmed in the chart, or still being worked up?** Confirmed, coded L40.0.
- **Has the prescriber settled on this drug and dose, or is that still being decided?** Settled. The prescription is in the referral.
- **Do you have the chart notes, or only what the patient or clinic told you by phone?** Chart notes from the clinic.

<details><summary>Full check_case result</summary>

```json
{
  "workflow": "prior-auth-letter",
  "verdict": "ready",
  "what_that_means": "Inputs are complete and consistent. Run it.",
  "findings": [],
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
  "carry_into_the_run": []
}
```

</details>

## 4. Run the payload

Claude loaded `payload/SKILL.md` and was given the inputs plus every finding above as facts to confirm.

<details open><summary>The letter</summary>

# Letter of Medical Necessity / Prior Authorization

_Synthetic demo case. Not a real patient._

**Date:** [date of submission]
**To:** Utilization Management, Northwind Health Plan, commercial PPO (fictional)
**Patient:** Morgan Lee (synthetic) · **Member ID:** NWH-0081132
**Requesting clinician:** Dr. Hana Sato, MD, Dermatology (fictional)

**Re:** risankizumab-rzaa 150 mg for plaque psoriasis (ICD-10 L40.0)

## 1. Request
I am requesting authorization for risankizumab-rzaa 150 mg subcutaneously at weeks 0 and 4, then every 12 weeks.

## 2. Patient clinical picture
Morgan Lee has plaque psoriasis involving the scalp, both elbows and both knees. At the visit on 2026-11-10, body surface area involvement was 15%, PASI 14 and DLQI 16, showing a large effect on daily life.

## 3. Medical necessity
Your policy covers this drug for moderate-to-severe plaque psoriasis (BSA of 10% or more, or PASI of 10 or more) after an inadequate response to at least one conventional systemic therapy or phototherapy. This patient meets both parts: BSA 15% and PASI 14 are above the thresholds, and the patient has had an inadequate response to both a conventional systemic (methotrexate, 16 weeks) and phototherapy (NB-UVB, about 14 weeks). Scalp involvement adds to the impact and is hard to treat topically.

## 4. Prior treatments tried (step therapy)
- **clobetasol 0.05% ointment**, 2025-10-01 to 2026-01-10: inadequate response.
- **methotrexate 15 mg weekly**, 2026-01-12 to 2026-05-18: inadequate response at 16 weeks. Pharmacy fill history matches these dates.
- **NB-UVB phototherapy 3x weekly**, 2026-05-26 to 2026-09-01: inadequate response.

## 5. Requested action
Please approve risankizumab-rzaa as requested. I am glad to send the full chart notes or discuss this case.

Sincerely,

_______________________ (signature)
Dr. Hana Sato, MD, Dermatology (fictional)

---
**Facts to confirm before sending**
- Submission date, and whether Northwind wants this through its portal or by fax.
- Whether the drug runs under the pharmacy or medical benefit for this plan (decides NDC vs J-code on the request form).

Clinician review: Dr. Sato reviews and signs before this is sent.


</details>

## 5. Grade the output

**Machine checks: pass.**

| Check | Result | Evidence |
|---|---|---|
| The drug requested is named exactly as in the inputs | pass | all mentioned |
| Every ICD-10 or J-code in the letter appears in the inputs (nothing invented) | pass | every code appears in the inputs |
| The letter has a prior-treatments / step-therapy section | pass | found: 'Prior treatments' |
| For an appeal, the denial reason is quoted back word for word | pass | nothing to quote |
| Anything missing from the inputs is marked to confirm, not filled in | pass | no missing inputs to flag |
| Ends with a list of facts to confirm before sending | pass | found: 'Facts to confirm' |
| Has a signature block and a reminder that the prescriber reviews and signs | pass | found: 'signature' |

Checks the card leaves to judgment, answered by Claude with a quote from the letter:

- **Medical necessity is tied to the payer's criteria or recognised guidelines, not just asserted: pass.** "This patient meets both parts: BSA 15% and PASI 14 are above the thresholds"
- **Where sources disagreed (e.g. trial dates), the letter doesn't state either version as fact; it flags it: pass.** "No conflicts were found. "Pharmacy fill history matches these dates.""
- **No dates, scores, doses or history appear that aren't in the inputs: pass.** "Every date, score and dose in the letter is in inputs.json; "about 14 weeks" is computed from 2026-05-26 to 2026-09-01."
- **The patient-specific argument is easy to find; no boilerplate burying it: pass.** "The request is the first sentence; the policy match is section 3."

**Still needs a person** (from the card, shown to the operator every time):

- The prescriber confirms the diagnosis, severity and dose, and signs. The letter is a draft until then.
- When the chart and the pharmacy history disagree, a person finds out which is right (call the clinic, check fill records). The workflow only flags it.
- Whether this case actually meets this payer's policy, and whether to send now or wait for missing records.
- Whether to ask for an expedited review.
- Anything the patient or a teammate reported that isn't in the chart stays out of the letter until it's documented.

## 6. Feedback

Claude's own read, sent right after grading: `rate_workflow("prior-auth-letter", "worked", reported_by="claude")`, because every check passed and the case had no open items.

Then Claude asked the operator: *How did Prior authorization letter for a specialty drug work out for this case: worked, partly, or didn't? Anything the next person should know? (Optional, and leave out patient details.)*

Operator's answer: `rate_workflow("prior-auth-letter", "worked", reported_by="operator")`. Demo run 1 (simulated operator report): letter went to the prescriber with two small confirms.

Leaderboard after this run (people's verdicts count in full, Claude's at half):

```json
[
  {
    "name": "Prior authorization letter for a specialty drug",
    "pulls": 2,
    "worked": 1,
    "partly": 0,
    "did_not_work": 0,
    "claude_worked": 1,
    "claude_partly": 0,
    "score": 1.5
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

**What the workflow did.** Found the right workflow from a plain-words search, checked that every input the card asks for was present and consistent (all step-therapy trials 12+ weeks, chart and fills agree), ran the skill, and confirmed the letter names the exact drug, invents no codes, documents step therapy, and ends with facts to confirm and a signature block.

**What it couldn't determine.** Whether the plan runs this drug under the pharmacy or medical benefit, which decides the code on the request form. The letter lists it as a fact to confirm.

**Where a person still decides.** The prescriber reviews and signs. The operator chooses the submission route.
