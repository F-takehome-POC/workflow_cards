# workflow-cards

Share an AI workflow with a teammate who didn't write it, and give them what the author knows: when it applies, what to feed it, and how to tell a good output from a bad one.

A prototype built for the Forus AI Platform & Enablement take-home (scenario: *making an AI workflow reusable*). All data is synthetic.

## The problem

A strong operator has a prompt, skill or script that works for them because they know which cases it fits, which inputs to double-check, and what to look for in the output. None of that travels with the file. A teammate who picks it up gets the tool without the judgment, which is how a confident, wrong prior auth letter ends up in front of a prescriber.

## The idea: a card beside the payload

Every shared workflow is a folder in one registry repo, this one, with two parts that are kept apart on purpose:

```
workflows/prior-auth-letter/
├── workflow-card.yaml   ← the front page: when to use, inputs, checks, what stays human
├── README.md            ← generated from the card
├── payload/             ← the workflow itself, untouched: a prompt, a Claude skill, Python, a whole app
└── examples/            ← three input/output pairs, which double as the workflow's tests
```

A payload that's a full app with its own tests and deploys can keep its own repo: its card says `payload.repo: https://github.com/...` instead of `payload.path`, and the registry folder holds just the card, README and examples.

**Sharing is live at once.** `publish` saves `workflows/<id>/` straight onto `main` in one commit, with the check results in the commit message, so a new workflow or a change to one is in search, fit checks and the leaderboard right away. Anyone can share a change to an existing workflow, not only whoever shared it first. The gate is the automatic checks (valid card, secret and personal-information scan, examples pass), not a person; the commit history is the audit trail, and the library's maintainers look after upkeep afterwards.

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

People talk to it in sharing words: look up, download, share, rate. GitHub is where the library lives, but the tools keep it out of the conversation: results link to a workflow's page, a share comes back as "live in the library", and the server's instructions tell Claude not to bring up repos, branches or pull requests unless someone asks how it works.

**Teammate side**

| Tool | What it does |
|---|---|
| `search_workflows` | Finds workflows for a task in plain words (BM25 over the cards), with each one's track record. |
| `get_workflow` | Returns the full card. |
| `install_workflow` | Pulls the workflow straight from the registry and sets it up, no clone or git: a Claude skill goes into `~/.claude/skills/<id>/` (plus a zip to upload in Claude Desktop or claude.ai), anything else into `~/.workflow-cards/installed/<id>/`. Running it again updates the install; it won't overwrite a folder it didn't make. `return_files=true` returns the files instead of writing them, for a hosted server. |
| `check_case` | Before running: fit signals, missing / invalid / conflicting inputs (sent as nested objects or flat dotted keys like `patient.name`), the fit questions to put to the operator, and what still needs a person. Verdict: `ready`, `ready_with_gaps` or `blocked`. |
| `grade_output` | After running: machine checks on the output, the items Claude must judge with a quote, and the human-judgment list. |
| `rate_workflow` | Feedback after a use: worked / partly / didn't, with a note. Claude sends its own read right after grading (`reported_by="claude"`), then asks the operator the card's feedback question and sends their answer (`reported_by="operator"`). Both go to the team's usage log on GitHub. |
| `leaderboard` | Two rankings side by side: most pulled (installs plus card reads) and best feedback (people's verdicts, plus Claude's reads at half weight). |

**Skills that come with the connector.** Every workflow whose payload is a Claude skill is also served as a skill over MCP (the `io.modelcontextprotocol/skills` extension, generally available in Claude since December 2026). Connecting the server is enough: Claude sees each skill's name and description, loads it when a task fits, and always gets the current version, with the card and examples beside it under `workflow-card/`, laid out exactly as `install_workflow` installs it. Not every workflow can be a skill: an app, a codebase or a script with its own dependencies stays a download (`install_workflow`) or code in its own project (`payload.repo`), and its card still drives `check_case` and `grade_output`. Claude Pro, Max and Ultra load connector skills by default; Team and Enterprise need an admin to turn them on until January 21, 2027.

**Keeping skills current.** Skills are read straight from `main`, so a shared change reaches the hosted server within about 20 seconds, with no redeploy (the local server: about two minutes, and only with a GitHub token; otherwise `git pull`). All of a skill's files come from one snapshot. The skills list tells clients to re-check after 20 seconds (`ttlMs`), and each skill carries a version tag in `_meta` (`workflow-cards/version`, a fingerprint of its files, plus its workflow and status), so you can tell which version Claude loaded. A conversation keeps the skill it already loaded, so start a new chat to pick up a change. A copy saved with `install_workflow` is frozen, and the tool says so.

**Author side**

| Tool | What it does |
|---|---|
| `start_sharing` | Returns the interview the author's Claude runs (job, fit, inputs, failure modes, output checks, human judgment, three examples), detects the payload type and, given a path, runs the PII scan on it. |
| `scan_for_pii` | Checks a skill or workflow for personal information on its own, before sharing: what it found with the file, line and how to fix it, plus the made-up details it let through as synthetic. Nothing is saved. See [The PII scan](#the-pii-scan). |
| `preview_share` | Builds the registry folder, validates the card, scans for secrets and personal information, and runs the three examples as tests. |
| `share_workflow` | After the author approves the README preview: saves `workflows/<id>/` straight into the registry through the GitHub API, live at once. `backend="local"` is a dry run that writes the folder on disk only. |

## The PII scan

Every workflow coming into the library is scanned for personal information before it can go live. `preview_share` shows the result, `share_workflow` refuses anything that fails it, and `scan_for_pii` runs it on a skill by itself. Rating notes go through the same scan and are dropped if they fail.

**What counts.** A generic definition, after NIST SP 800-122: personal information (PII) is anything that can distinguish or trace one person's identity, alone or combined with other information linked or linkable to them. The scan looks for the direct identifiers in that definition, in two groups:

| Group | What it looks for | What's allowed |
|---|---|---|
| Never shared | US Social Security numbers, payment card numbers (Luhn-checked), Medicare numbers (MBI), email addresses, phone numbers, IP addresses | Only reserved test values that can't belong to anyone: 555-0100 to 555-0199, toll-free numbers, `@example.com`, 900-series SSNs, CMS's sample MBI, private and documentation IP ranges |
| Allowed when marked synthetic | A person's name after a label (`Patient:`, `"patient_name"`, `**Member:**`), date of birth, record and ID numbers (MRN, member, account, policy, claim), street addresses, driver's license and passport numbers | Made-up values in a file that says in its first 5 lines that it's synthetic or fictional, or on a line that says so. Placeholders like `[patient name]` and `Jane Doe` always pass |

Each hit comes back with its file, line, kind, the first three characters only, and how to fix it. What the synthetic rule let through is listed too, so the author confirms it's made up.

**What it doesn't do.** It's a pattern scan in [`workflow_cards/pii.py`](workflow_cards/pii.py) (and its twin [`worker/src/pii.ts`](worker/src/pii.ts), held to the same answers by the tests). It won't catch a name dropped into a sentence with no label, indirect identifiers like a rare diagnosis plus a town, or real details in a file wrongly marked synthetic. The author's yes on the preview is still the last check.

## Hosted: one link, nothing to install

The same eleven tools also run as a remote MCP server on Cloudflare Workers ([`worker/`](worker)). A reviewer adds one URL to Claude as a connector and uses it from Claude on the web, Desktop or Code, with no clone, no Python and nobody's laptop involved. It reads and writes this repo through the GitHub API.

- **Why TypeScript, not the Python server:** Cloudflare's runtime for Python can't make the Python server's GitHub calls, and the official MCP SDK for TypeScript runs there as is. The port keeps the logic line for line: the tests check that it gives the Python server's answers on both demo cases.
- **Install, hosted:** the server can't write to the operator's disk, so `install_workflow` returns every file for Claude to save (Claude Code puts a skill in `~/.claude/skills/<id>/`) plus a `download_zip` link to upload as a skill in Claude's settings.
- **Publish, hosted:** `preview_share` and `share_workflow` take the card and the payload files in the call. Publishing still runs every check, then saves the workflow straight into the library.
- **Guards:** the MCP address contains an access key, and without it every request gets "not found". Logged events stop at 200 a day and shared workflows at 10 a day (both settable in `wrangler.jsonc`); past the limit the tools still answer but nothing is written. Report notes that look like they hold personal information or a secret are dropped before anything is saved, and a publish with one is refused. Fit checks and grading store nothing.
- **Pages:** `/` explains how to connect, `/leaderboard` shows the live board.

### Setting it up (once, about 10 minutes)

1. **Make the GitHub key.** In GitHub, create a fine-grained personal access token with resource owner **F-takehome-POC**, access to **workflow_cards** only, and repository permission **Contents: Read and write**. No other permissions are needed. Copy it; don't paste it anywhere else.
2. **Make a free Cloudflare account** and open **Workers & Pages**.
3. **Connect the repo:** Create > Import a repository > GitHub, pick `F-takehome-POC/workflow_cards`. Name the Worker `workflow-cards`, set **Root directory** (under advanced settings) to `worker`, and keep the deploy command `npx wrangler deploy`. Deploy. Every push to `main` now redeploys by itself.
4. **Add the two secrets** on the new Worker, under Settings > Variables and Secrets, type **Secret**:
   - `GITHUB_TOKEN`: the key from step 1.
   - `ACCESS_KEY`: any long random string, like a password for the demo.
5. **Connect Claude:** in Claude, Settings > Plugins (Connectors in older Claude apps) > Add custom connector, with the URL `https://workflow-cards.<your-subdomain>.workers.dev/mcp/<ACCESS_KEY>`. Give reviewers the same URL, pasted as plain text: some mail apps wrap links in a redirect (Gmail sends `https://www.google.com/url?q=...`), and the connector needs the address itself.

Open `https://workflow-cards.<your-subdomain>.workers.dev/` to check: it says what's missing if a secret isn't set.

**Keeping it up to date.** If the Worker was deployed by hand with `wrangler deploy` instead of step 3, it keeps running the version it was deployed with. Either connect the repo (on the Worker: Settings > Build > Connect, root directory `worker`), or redeploy by hand after each change: `git pull`, then `cd worker && npx wrangler deploy`. Every rating and download also saves to `main`, so with the repo connected, set the build's **watch paths** to `worker/*` and `spec/*` to skip rebuilding for those.

### Testing it

```bash
cd worker && npm install
npm test                                              # 37 tests against a fake GitHub, incl. parity with the Python server
npx tsx test/smoke.ts https://<worker>/mcp/<ACCESS_KEY>   # the whole teammate flow against the live server
```

To run it locally against the fake GitHub: `npx tsx test/serveFake.ts 8788`, put `GITHUB_TOKEN=x`, `ACCESS_KEY=local-key` and `GITHUB_API=http://127.0.0.1:8788` in `worker/.dev.vars`, then `npx wrangler dev`.

## Run it on your own machine

Tested on Linux with Python 3.9, 3.11 and 3.13. Not tested on macOS. Nothing here is platform-specific, but see "Older Macs" below.

```bash
git clone https://github.com/F-takehome-POC/workflow_cards && cd workflow_cards   # or unzip workflow-cards.zip
python3 -m venv .venv && . .venv/bin/activate
pip install -U pip                      # older pip can't do the editable install below
pip install -e ".[mcp,dev]"
python -m pytest -q                     # 46 tests: demo cases, checks, search, the PII scan, skills over MCP, publish, install, feedback and the team usage log (GitHub faked)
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

Restart Claude Desktop after editing it. Then ask something like *"I need a prior auth letter for a psoriasis biologic, is there a shared workflow?"* and paste the case notes. Claude installs the workflow itself with `install_workflow`, or run `workflow-cards install prior-auth-letter`; nobody copies folders or uses git.

`WORKFLOW_CARDS_HOME` points the server at a different registry folder; `WORKFLOW_CARDS_STAGING` at a different staging folder.

### Older Macs

- **The publish command needs only Python 3.9 and PyYAML.** That's the `python3` that Apple's Command Line Tools install (`xcode-select --install`). `pip install -e .` without `[mcp]` is enough for `workflow-cards doctor` and `publish`.
- **The MCP server needs Python 3.10 or newer**, because the official `mcp` package does. If `python3 --version` says 3.9, install a current Python from python.org (its macOS installers cover older macOS releases) and make the venv with that one, for example `/usr/local/bin/python3.12 -m venv .venv`.
- **If Claude Desktop or Claude Code won't run on the Mac,** the server can't be used from it there. The publish command still runs, and [Run 1](demo/runs/1-ordinary.md) shows the teammate side.
- **Use the editable install** (`-e`). The server reads the workflows and leaderboard inside this folder, and `git pull` brings in workflows others have shared.

## Setup: publishing to GitHub

Publishing needs one credential that belongs to the team's GitHub organization (here, `F-takehome-POC`). It lives on the machine that runs the server, never in a chat. It can't create or delete repos: it only writes workflow folders and the usage log in the registry.

1. **Make the token.** On GitHub, open Settings > Developer settings > Personal access tokens > Fine-grained tokens > Generate new token.
   - Resource owner: `F-takehome-POC`
   - Repository access: Only select repositories > `workflow_cards`
   - Repository permissions: Contents **Read and write** (Metadata read is added for you). Nothing else: no Pull requests, no Administration.
   - If the organization requires approval, approve it under the organization's Settings > Personal access tokens > Pending requests.
   - Contents write is for saving shared workflows and the team's usage log (the `usage/` folder).
2. **Put it where the server reads it.** Either a config file:

   ```bash
   mkdir -p ~/.workflow-cards && cat > ~/.workflow-cards/config.json <<'JSON'
   { "token": "PASTE-TOKEN-HERE", "owner": "F-takehome-POC" }
   JSON
   chmod 600 ~/.workflow-cards/config.json
   ```

   or environment variables: `WORKFLOW_CARDS_GITHUB_TOKEN` and `WORKFLOW_CARDS_GITHUB_OWNER`. The environment wins over the file.
   For the MCP server, pass them in its config instead: `claude mcp add workflow-cards -e WORKFLOW_CARDS_GITHUB_TOKEN=... -e WORKFLOW_CARDS_GITHUB_OWNER=F-takehome-POC -- ...`, or an `"env": {...}` block beside `"command"` in Claude Desktop. The config file works for both.
3. **Check it.** `workflow-cards doctor` says whether the token can read the registry, which workflows are on `main`, and how many usage events the team log holds.

### Smoke test

```bash
workflow-cards publish workflows/claim-denial-decoder --dry-run   # builds the folder in a scratch copy, touches nothing on GitHub
workflow-cards publish workflows/claim-denial-decoder             # "already has exactly this version": nothing new to save
```

To see a share go live, change something and publish again, for example a line in `workflows/claim-denial-decoder/workflow-card.yaml`, or a copy of a workflow folder with a new `id`. The command prints the workflow's page, and the change is live for everyone at once.

Before anything goes up, the card is validated, the files are scanned for secrets and personal information, and the three examples must pass the card's own checks. Publishing changes only that workflow's folder; files dropped from it are removed in the same commit.

In a chat, the author's Claude does the same thing through `start_sharing`, `preview_share` and `share_workflow`, and the dry run is `share_workflow` with `backend="local"`.

## Demo runs

Run 1 is the teammate side: using a shared workflow. Run 2 is the author side: sharing a new one. Tool results in both are real server output.

- **[Run 1: ordinary](demo/runs/1-ordinary.md)**, the [prior authorization letter](workflows/prior-auth-letter) workflow on plaque psoriasis, risankizumab. Every input present and consistent, verdict `ready`, letter passes all checks. The only open items are the submission route and the benefit type. The letter was drafted by Claude following the payload skill.
- **[Run 2: messy](demo/runs/2-messy.md)**: I play both the server's developer and an operator sharing a benefits verification skill. The developer renamed the share tools that afternoon; the operator's connector still had the old names, so sharing failed with no explanation. Claude worked out why, wrote the card, and shared it through the command line once the operator had read the README and said yes.

`demo/run_demo.py` replays Run 1. Run 2 is a record of a live session, so it isn't replayed; the old messy case in `demo/cases/2-messy/` stays as fixtures for the tests.

## Workflows in the registry

| Workflow | Payload | Source |
|---|---|---|
| [prior-auth-letter](workflows/prior-auth-letter) | Claude skill | MIT, by Mohit Aggarwal ([pm-claude-skills](https://github.com/mohitagw15856/pm-claude-skills)) |
| [claim-denial-decoder](workflows/claim-denial-decoder) | Claude skill | MIT, by Mohit Aggarwal ([pm-claude-skills](https://github.com/mohitagw15856/pm-claude-skills)) |
| [benefits-verification-summary](workflows/benefits-verification-summary) | Claude skill | By Gabe, shared in [Run 2](demo/runs/2-messy.md) |

Cards, examples and checks are new; the first two payloads are copied unchanged with their licenses. Those two were first published as repos of their own before the registry moved to one repo; those repos have since been deleted, and the folders here replace them. Ranking: [LEADERBOARD.md](LEADERBOARD.md) (also [leaderboard.html](leaderboard.html)) shows two lists side by side.

- **Most pulled:** installs plus card reads. It shows what people reach for.
- **Best feedback:** each verdict scores worked 1, partly 0.5, didn't -1. People's own verdicts count in full; Claude's read of the output after each use counts half, so a workflow gets a signal even when the operator skips the question.

Stars and views don't count. The counts live in [`usage/`](usage), one small file per pull or verdict, written by whichever machine ran the workflow, and each one commits a fresh copy of both pages, so the whole team reads the same board. One file per event means two people reporting at once never touch the same file, and the board is counted from the file names in one read. The events there now are from the two demo runs, which are simulated.

## What's real and what's stubbed

**Works end to end:** the card spec, all eleven tools over stdio and as a hosted remote server, installing without git, Claude's and the operator's feedback, input/fit/output checks, examples-as-tests, secret and PII scan, search, usage logging, leaderboard, and publishing: `workflow-cards publish` and the `share_workflow` tool save the workflow straight into the registry through the GitHub API with the org's token, or build the folder on disk as a dry run.

**Stubbed or simplified:**
- The registry is this repo's `workflows/` folder, not a service. With a token set up, the server reads cards from `main` on GitHub, so a shared workflow shows up in search without a `git pull`; its payload and examples still need one. Usage is shared through GitHub (`usage/`), so the leaderboard is team-wide wherever the org token is set up; with no token (dry runs, tests) it falls back to `registry/usage.jsonl` on that machine. Fit checks and grading stay in the local log, since they're the operator's working steps.
- Search is keyword ranking (BM25), fine for tens of cards. Past that, add embeddings over the card text.
- The live publish is tested against a fake GitHub (new workflow, update with a removed file, nothing changed, someone else saving at the same moment, a card whose payload keeps its own repo). It has run against the real one once, through `workflow-cards publish` ([Run 2](demo/runs/2-messy.md)); the hosted server's `share_workflow` hasn't yet. The earlier repo-per-workflow publish did run for real; the usage log is tested against the fake (including two reports at once).
- The hosted server is tested in Cloudflare's own runtime on this machine against a fake GitHub, including the full teammate and author flows; it hasn't yet run against the real GitHub org.
- No per-person auth or per-team permissions: one shared access key for the demo. Every reader can see every card.
- Outcome reports in the demo are simulated.

## Rolling it out (notes for the onsite)

- **Start with one team and one workflow**, with a small maintainer team for the library. Make the card a condition of sharing, not paperwork after the fact.
- **Measure what matters:** pulls against worked rate (a workflow everyone installs and nobody rates well needs a maintainer's attention), where Claude's read and the operator's verdict disagree, how often `check_case` blocks or flags (a card that never flags anything isn't checking much), and the rate of machine-check failures on real outputs.
- **Close the loop:** a "didn't work" report goes to the library's maintainers with the case, not back to whoever shared it. Sharing a workflow shouldn't mean maintaining it forever. Fixes come back as a new example, so the bug can't return.
- **Promote by evidence:** `draft` → `pilot` → `trusted` on report counts and worked rate, not on who wrote it.

## License

MIT for this repo. Workflow payloads carry their own licenses.
