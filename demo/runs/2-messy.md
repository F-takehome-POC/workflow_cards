# Run 2: messy case (sharing a skill while the server changes underneath you)

_Synthetic data only. A real session from 2026-12-18, not a replay. Tool results are real output; the
connector's access key is left out._

I played two people here. As the **developer** of the server, I renamed the sharing tools and dropped the review
step that afternoon. As an **operator**, a little later, I asked Claude to share a skill I use to write up
benefits verifications. Neither of me was thinking about the other.

> Hey I want to share my benefits verification summary skill via my mcp connection for skills can we do that?

## What happened

**1. Sharing failed, and nothing said why.** Search worked:

```
search_workflows("benefits verification summary")
-> {"results": [], "note": "Nothing matched. Try the job in plain words, or call leaderboard to see everything."}
```

The share tools didn't:

```
start_publish()  -> MCP error -32602: Tool start_publish not found
stage_workflow() -> MCP error -32602: Tool stage_workflow not found
```

My connector showed as connected, with 10 tools under their old names. The server now called them
`start_sharing`, `preview_share`, `share_workflow` and `rate_workflow`. The old instructions also still said a
share opens a pull request for an owner to merge, which was the review step I'd just removed.

**2. Claude worked out why from the history.** Two commits from that afternoon explained it: "Talk about
sharing, not GitHub, in what the tools say" and "Every share goes live at once, with no review step". Switching
the connector off and on didn't help. The connector came back with the same old list.

**3. Claude wrote the card without the interview.** Claude used the skill, the card schema and an existing card
as a model, and wrote: when to use it and when not to, 8 inputs, 15 output checks, and three made-up examples. One
is ready, one is not ready because the portal and the call disagree on when the plan ends, and one is ready
with gaps. Claude asked me only what a card can't guess: owner, status, license, and whether Claude should draft my
author notes. I said yes.

**4. Claude previewed and shared through the command line.** The repo's `workflow-cards publish --dry-run` runs
the same checks without touching GitHub. Claude Code's permission check stopped the first attempt; Claude
explained and waited, and I asked Claude to run the plain command.

```
Staged bv-summary-workflow: ok
  example Multiple sclerosis infusion, ocrelizumab, medical benefit (ready): pass
  example Atopic dermatitis, dupilumab, plan may end before the start (not ready): pass
  example Rheumatoid arthritis, adalimumab-adaz, pharmacy benefit (ready with gaps): pass
```

Before asking, Claude showed me the README and told me two things: the author notes were Claude's words in my
voice, and nobody would review the share. The workflow would be live for everyone the moment I said yes. I said "Share it".

```
Shared (new workflow, 9 files). It's live in the library: https://github.com/F-takehome-POC/workflow_cards/tree/main/workflows/benefits-verification-summary
```

**5. A teammate can find it.** `search_workflows("write up a benefits verification for the clinic")` put the
workflow first (relevance 3.9; the next result scored 0.48).

**6. Re-adding the connector fixed the tool list.** After that, `start_sharing` returned the interview the
server should have given me at the start.

## What Claude did

Claude traced the failure to that afternoon's commits, wrote the card, previewed it and, after my yes, shared
it. The library's checks validated the card, scanned it for secrets and patient identifiers, and ran the three
examples as tests. The server's search found the workflow right away.

## What Claude couldn't determine

- From the tools alone, that my connector was out of date. The server only saw tool names it didn't know, and
  Claude only saw "not found", so Claude had to work it out from the commit history.
- What only the author knows: who owns the skill, how ready it is, and what to tell a new teammate. Claude
  asked me.

## Where a person decided

- Going live. With review gone, my yes on the README was the only gate, while the old instructions still
  promised a reviewer.
- The workaround, and whether to try again after the permission check stopped it.
- The access key. I offered it, and Claude didn't take it.
- Whether the drafted notes speak for me.

## What I took from it

The tool list is a contract with clients that are already connected. Add new tools instead of renaming old
ones, and log which tools get called so you know when an old one is safe to retire.
