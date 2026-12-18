# Claim denial decoder and appeal

> Reads a payer's denial, says in plain words what reason it gives and whether that kind of denial is usually worth appealing, lists the evidence that answers it, and drafts a point-by-point appeal with the deadlines.

**Shared by:** Gabe (packaging); Mohit Aggarwal (original skill) · **Team:** Access Operations (fictional) · **Status:** draft · **Payload:** claude-skill in [`payload/`](payload/)

This README is generated from [`workflow-card.yaml`](workflow-card.yaml), the front page that sits beside the payload. This folder is one entry in the team's workflow registry. If you use the [workflow-cards MCP](../../README.md), your Claude reads the card for you: it checks a case fits, checks your inputs, and grades the output.

## Use it when

- A claim or PA was denied and you have the denial letter or its text.
- You need to decide whether an appeal is worth it before anyone spends time on one.

## Don't use it when

- There's no written denial yet, only a phone call or a portal status.
- The appeal deadline has already passed. That's a late-filing or good-cause question for a supervisor.
- The payer is asking for a peer-to-peer, not a written appeal.

## What to give it

| Input | Needed? | How to check it |
|---|---|---|
| Payer and plan type | Required | From the denial letter header. Plan type decides which external review applies. |
| Denial letter text, including the stated reason and the appeal rights section | Required | Paste the letter itself, not a summary. The appeal quotes it. |
| Date on the denial letter | Required (mark to confirm if missing) | The letter's own date, not the day you received it. |
| What was requested or claimed, when, and what happened so far | Required | Service or drug, dates of service, any PA numbers, and who has talked to the payer. |
| The policy or drug-policy text that applies | Optional | The strongest appeal sentences quote the payer's own policy. |
| What has already been sent, and what the payer says it never received | Optional | Fax confirmations and portal upload receipts. |

## How to run it

1. Load the skill in payload/SKILL.md (Claude Code: copy the folder to ~/.claude/skills/;
   claude.ai: upload it under Settings > Capabilities > Skills).
2. Paste the denial letter text and the claim story, plus any findings from check_case, and ask:
   "Decode this denial and draft the appeal."
3. Grade the result with grade_output.

Needs: Claude with Skills enabled

## How to judge the output

Five parts: the decode (reason in plain words, its type, honest appeal-odds framing), an evidence checklist table, the appeal letter quoting the denial, the escalation ladder, and a deadlines box, ending with the skill's disclaimer line verbatim.

- [ ] The appeal quotes the denial's own words _(machine-checked)_
- [ ] Has an evidence checklist matched to the denial _(machine-checked)_
- [ ] Has an escalation ladder past the first appeal _(machine-checked)_
- [ ] Has a deadlines box _(machine-checked)_
- [ ] Doesn't promise overturn odds as percentages _(machine-checked)_
- [ ] Ends with the disclaimer line verbatim _(machine-checked)_
- [ ] The appeal-odds framing is honest; a likely-solid denial is called that, with the alternative path
- [ ] The appeal answers only the grounds the denial cited
- [ ] Every assertion in the appeal points to an enclosed document

## Still needs a person

- Whether to appeal at all, or take another path (negotiation, assistance programs, another drug).
- What to ask the prescriber to write, and getting it signed.
- Reading the plan's own appeal-rights section to pick the right external review route.
- Sending it by a trackable route before the deadline, and following up.

## Examples

These are also the workflow's tests: each example output must pass the machine checks above.

- **Knee MRI, "not medically necessary" (from the original skill)**: [input](examples/01-mri-not-necessary/input.json) → [output](examples/01-mri-not-necessary/output.md). The original author's worked example, reshaped into card inputs.
- **Infusion claim denied for units over the maximum (coding error)**: [input](examples/02-units-coding-error/input.json) → [output](examples/02-units-coding-error/output.md)
- **Claim for a date after coverage ended (likely solid)**: [input](examples/03-coverage-lapsed/input.json) → [output](examples/03-coverage-lapsed/output.md). Awkward case. The honest answer is "don't appeal this; do this instead".

## From the author

Most of our denials are one of three kinds: medical necessity, coding or units, and paperwork "not
received". The first two are usually worth answering; the third is a resend with proof. The skill's
best habit is refusing to argue grounds the denial didn't cite. The thing new teammates miss is the
deadline: file adequate and on time, then supplement.
(Synthetic context written for the Forus take-home prototype.)

## License and credit

The payload is the claim-denial-decoder skill by Mohit Aggarwal, from https://github.com/mohitagw15856/pm-claude-skills (MIT, (c) 2026 Mohit Aggarwal), copied unchanged, including its worked example. The card, the other two examples and the checks are new.

Payload license: MIT. See `payload/LICENSE` where present.
