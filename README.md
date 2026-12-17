# workflow-cards

Share an AI workflow with a teammate who didn't write it, and give them what the author knows: when it applies, what to feed it, and how to tell a good output from a bad one.

A prototype built for the Forus AI Platform & Enablement take-home (scenario: *making an AI workflow reusable*). All data is synthetic.

## The problem

A strong operator has a prompt, skill or script that works for them because they know which cases it fits, which inputs to double-check, and what to look for in the output. None of that travels with the file. A teammate who picks it up gets the tool without the judgment, which is how a confident, wrong prior auth letter ends up in front of a prescriber.

## The idea: a card beside the payload

Every shared workflow lives in its own repo with two parts that are kept apart on purpose:

```
prior-auth-letter/
├── workflow-card.yaml   ← the front page: when to use, inputs, checks, what stays human
├── README.md            ← generated from the card
├── payload/             ← the workflow itself, untouched: a prompt, a Claude skill, Python, a whole app
└── examples/            ← three input/output pairs, which double as the workflow's tests
```

The payload can be anything. The card is the same shape for all of them, so one tool can find, check and grade any workflow without knowing how it's built. The card format is in [`spec/workflow-card.schema.json`](spec/workflow-card.schema.json), with a fill-in template in [`spec/card-template.yaml`](spec/card-template.yaml).

A card holds:

| Part | What it's for |
|---|---|
| `use_when` / `do_not_use_when` | Fit. Each "not" can carry `signals`, words in case notes that tip you off (e.g. "CoverMyMeds" means the payer wants its own ePA form). |
| `inputs` | Every input, how a teammate checks it by hand, whether missing means stop or "mark to confirm", and machine checks (format, dates). |
| `rules` | Checks across inputs: sources that disagree on dates, trials shorter than a policy minimum, facts only reported second-hand. |
| `output.checklist` | How to judge the output. Some items are machine-checked (no diagnosis code that wasn't in the inputs); the rest are judged by Claude with a quote as evidence. |
| `human_judgment` | What a person still decides, shown every time. |
| `examples` | Three real-shaped cases. The card's own checks must pass on them before it can be published. |
| `author_context` | The author's context dump: how they actually use it and what goes wrong. |

## The MCP server

The server never calls a model. It holds the contract and runs the deterministic checks; the operator's own Claude does the reading and drafting. That keeps the checks auditable and the server cheap to run.

**Teammate side**

| Tool | What it does |
|---|---|
| `search_workflows` | Finds workflows for a task in plain words (BM25 over the cards), with each one's track record. |
| `get_workflow` | Returns the full card. |
| `check_case` | Before running: fit signals, missing / invalid / conflicting inputs, and the fit questions to put to the operator. Verdict: `ready`, `ready_with_gaps` or `blocked`. |
| `grade_output` | After running: machine checks on the output, the items Claude must judge with a quote, and the human-judgment list. |
| `report_use` | Worked / partly / didn't, with a note. Goes to the team's usage log on GitHub, which ranks the leaderboard. |
| `leaderboard` | All workflows ranked by reported outcomes. |

**Author side**

| Tool | What it does |
|---|---|
| `start_publish` | Returns the interview the author's Claude runs (job, fit, inputs, failure modes, output checks, human judgment, three examples) and detects the payload type. |
| `stage_workflow` | Builds the repo folder, validates the card, scans for secrets and patient identifiers, and runs the three examples as tests. |
| `publish_workflow` | After the author approves the README preview: creates (or updates) a repo named after the workflow in the team's GitHub organization through the GitHub API, commits the card, README, payload and examples, and registers it. `backend="local"` is a dry run that builds the repo on disk only. |

## Try it

Tested on Linux with Python 3.9, 3.11 and 3.13. Not tested on macOS. Nothing here is platform-specific, but see "Older Macs" below.

```bash
git clone https://github.com/F-takehome-POC/workflow_cards && cd workflow_cards   # or unzip workflow-cards.zip
python3 -m venv .venv && . .venv/bin/activate
pip install -U pip                      # older pip can't do the editable install below
pip install -e ".[mcp,dev]"
python -m pytest -q                     # 25 tests: demo cases, checks, search, scrubbing, GitHub publish and team usage log (faked)
python demo/run_demo.py                 # replays both demo runs through the MCP server (scratch registry)
```

Add the server to Claude Code:

```bash
claude mcp add workflow-cards -- "$(pwd)/.venv/bin/workflow-cards-mcp"
```

Or to Claude Desktop, in `~/Library/Application Support/Claude/claude_desktop_config.json`:

```json
{
  "mcpServers": {
    "workflow-cards": { "command": "/absolute/path/to/workflow-cards/.venv/bin/workflow-cards-mcp" }
  }
}
```

Restart Claude Desktop after editing it. Then ask something like *"I need a prior auth letter for a psoriasis biologic, is there a shared workflow?"* and paste the case notes. To load the payload itself, copy a workflow repo's `payload/` folder into `~/.claude/skills/` (Claude Code) or upload it as a skill (claude.ai).

`WORKFLOW_CARDS_HOME` points the server at a different registry folder; `WORKFLOW_CARDS_STAGING` at a different staging folder.

### Older Macs

- **The publish command needs only Python 3.9 and PyYAML.** That's the `python3` that Apple's Command Line Tools install (`xcode-select --install`). `pip install -e .` without `[mcp]` is enough for `workflow-cards doctor`, `publish` and `publish-self`.
- **The MCP server needs Python 3.10 or newer**, because the official `mcp` package does. If `python3 --version` says 3.9, install a current Python from python.org (its macOS installers cover older macOS releases) and make the venv with that one, for example `/usr/local/bin/python3.12 -m venv .venv`.
- **If Claude Desktop or Claude Code won't run on the Mac,** the server can't be used from it there. The publish command still runs, and the demo transcripts in `demo/runs/` show the teammate side.
- **Use the editable install** (`-e`). The server keeps its registry and leaderboard inside this folder.

## Setup: publishing to GitHub

Publishing needs one credential that belongs to the team's GitHub organization (here, `F-takehome-POC`). It lives on the machine that runs the server, never in a chat.

1. **Make the token.** On GitHub, open Settings > Developer settings > Personal access tokens > Fine-grained tokens > Generate new token.
   - Resource owner: `F-takehome-POC`
   - Repository access: All repositories
   - Repository permissions: Administration **Read and write**, Contents **Read and write** (Metadata read is added for you)
   - If the organization requires approval, approve it under the organization's Settings > Personal access tokens > Pending requests.
   - The same token writes the team's usage log (the `usage/` folder in `workflow_cards`), so every machine and a hosted server share one leaderboard. `workflow-cards doctor` checks it can read that folder.
2. **Put it where the server reads it.** Either a config file:

   ```bash
   mkdir -p ~/.workflow-cards && cat > ~/.workflow-cards/config.json <<'JSON'
   { "token": "PASTE-TOKEN-HERE", "owner": "F-takehome-POC", "visibility": "public" }
   JSON
   chmod 600 ~/.workflow-cards/config.json
   ```

   or environment variables: `WORKFLOW_CARDS_GITHUB_TOKEN`, `WORKFLOW_CARDS_GITHUB_OWNER`, `WORKFLOW_CARDS_VISIBILITY`. The environment wins over the file.
   For the MCP server, pass them in its config instead: `claude mcp add workflow-cards -e WORKFLOW_CARDS_GITHUB_TOKEN=... -e WORKFLOW_CARDS_GITHUB_OWNER=F-takehome-POC -- ...`, or an `"env": {...}` block beside `"command"` in Claude Desktop. The config file works for both.
3. **Check it.** `workflow-cards doctor` says whether the token works and which repos it can see in the organization.

### Smoke test

```bash
workflow-cards publish workflows/prior-auth-letter --dry-run   # builds the repo on disk, touches nothing on GitHub
workflow-cards publish workflows/prior-auth-letter             # creates F-takehome-POC/prior-auth-letter
workflow-cards publish workflows/claim-denial-decoder
workflow-cards publish-self                                    # optional: puts this server's own code in F-takehome-POC/workflow_cards
```

Publishing again updates the same repo with a new commit. It refuses to touch a repo of the same name that holds something else. Before anything goes up, the card is validated, the files are scanned for secrets and patient identifiers, and the three examples must pass the card's own checks.

In a chat, the author's Claude does the same thing through `start_publish`, `stage_workflow` and `publish_workflow`, and the dry run is `publish_workflow` with `backend="local"`.

## Demo runs

Both runs use the [prior authorization letter](https://github.com/F-takehome-POC/prior-auth-letter) workflow. Tool results in the transcripts are real server output; the letters were drafted by Claude following the payload skill.

- **[Run 1: ordinary](demo/runs/1-ordinary.md)**, plaque psoriasis, risankizumab. Every input present and consistent, verdict `ready`, letter passes all checks. The only open items are the submission route and the benefit type.
- **[Run 2: messy](demo/runs/2-messy.md)**, rheumatoid arthritis, adalimumab biosimilar. `check_case` finds four gaps before anything is drafted: no ICD-10 code, chart and pharmacy fills disagree on the methotrexate start date, the fill dates give a trial under 12 weeks, and sulfasalazine exists only as a relayed phone call. The letter carries each one as a fact to confirm and argues the payer's intolerance exception, which holds whichever date is right. For contrast, a plausible draft written without the card guesses a diagnosis code and states the disputed facts; it fails four machine checks.

## Workflows in the registry

| Workflow | Payload | Source |
|---|---|---|
| [prior-auth-letter](https://github.com/F-takehome-POC/prior-auth-letter) | Claude skill | MIT, by Mohit Aggarwal ([pm-claude-skills](https://github.com/mohitagw15856/pm-claude-skills)) |
| [claim-denial-decoder](https://github.com/F-takehome-POC/claim-denial-decoder) | Claude skill | MIT, by Mohit Aggarwal ([pm-claude-skills](https://github.com/mohitagw15856/pm-claude-skills)) |

Cards, examples and checks are new; the payloads are copied unchanged with their licenses. Ranking: [LEADERBOARD.md](LEADERBOARD.md) (also [leaderboard.html](leaderboard.html)). It ranks by reported outcomes (worked 1, partly 0.5, didn't -1), not stars or views. The counts live in [`usage/`](usage), one small file per use or report, written by whichever machine ran the workflow, and every report commits a fresh copy of both pages, so the whole team reads the same board. One file per event means two people reporting at once never touch the same file, and the board is counted from the file names in one read. The four events there now are the two demo runs, which are simulated.

## What's real and what's stubbed

**Works end to end:** the card spec, all nine tools over stdio, input/fit/output checks, examples-as-tests, secret and identifier scan, search, usage logging, leaderboard, and publishing: `workflow-cards publish` and the `publish_workflow` tool create the workflow's repo in the organization through the GitHub API with the org's token, or build it on disk as a dry run.

**Stubbed or simplified:**
- The registry index is a JSON file in this repo, not a service. Usage is shared through GitHub (`usage/`), so the leaderboard is team-wide wherever the org token is set up; with no token (dry runs, tests) it falls back to `registry/usage.jsonl` on that machine. Fit checks and grading stay in the local log, since they're the operator's working steps.
- Search is keyword ranking (BM25), fine for tens of cards. Past that, add embeddings over the card text.
- The GitHub publish and usage paths are tested against a fake GitHub (create vs update, finishing a half-made repo, refusing a foreign repo, two reports at once). Publish has also run for real: both workflow repos in the organization were created by it.
- No auth or per-team permissions. Every reader can see every card.
- Outcome reports in the demo are simulated.

## Rolling it out (notes for the onsite)

- **Start with one team and one workflow** with a known owner. Make the card a condition of sharing, not paperwork after the fact.
- **Measure what matters:** worked rate from `report_use`, how often `check_case` blocks or flags (a card that never flags anything isn't checking much), and the rate of machine-check failures on real outputs.
- **Close the loop:** a "didn't work" report goes to the owner with the case. Fixes come back as a new example, so the bug can't return.
- **Promote by evidence:** `draft` → `pilot` → `trusted` on report counts and worked rate, not on who wrote it.

## License

MIT for this repo. Workflow payloads carry their own licenses.
