"""Replay the teammate-side demo run through the real MCP server over stdio and write a readable transcript.

Only cases with a run.json are replayed. Run 2 (demo/runs/2-messy.md) is a record of a live sharing session, so
it isn't replayed; demo/cases/2-messy stays as fixtures for the tests.

The letters themselves (demo/cases/*/letter.md) were drafted by Claude following payload/SKILL.md from
the prior-auth-letter registry folder, with the check_case findings in hand. Everything else below is a real tool call.

    python demo/run_demo.py            # replays against a scratch copy of the registry
    python demo/run_demo.py --record   # also records the reports (to the team's log on GitHub when set up)
"""
import asyncio
import json
import os
import shutil
import sys
import tempfile
from pathlib import Path

from mcp import ClientSession
from mcp.client.stdio import StdioServerParameters, stdio_client

ROOT = Path(__file__).resolve().parent.parent
CASES = ROOT / "demo" / "cases"
OUT = ROOT / "demo" / "runs"
WID = "prior-auth-letter"


def block(obj) -> str:
    return "```json\n" + json.dumps(obj, indent=2) + "\n```"


async def call(s, name, args):
    res = await s.call_tool(name, args)
    return json.loads(res.content[0].text)


async def run_case(s, case_dir: Path) -> str:
    run = json.loads((case_dir / "run.json").read_text())
    inputs = json.loads((case_dir / "inputs.json").read_text())
    notes = (case_dir / "case-notes.md").read_text()
    letter = (case_dir / "letter.md").read_text()
    L = [f"# {run['title']}", "", "_Synthetic data only. Tool results below are real output from the workflow-cards MCP server; "
         "the letter was drafted by Claude following the payload skill._", ""]
    L += ["## The operator's ask", "", f"> {run['operator_ask']}", "", "<details><summary>Case notes the operator had</summary>", "", notes, "", "</details>", ""]

    found = await call(s, "search_workflows", {"query": run["search_query"]})
    L += ["## 1. Find a workflow", "", f"`search_workflows(\"{run['search_query']}\")`", "", block(found), ""]

    card = await call(s, "get_workflow", {"workflow_id": WID})
    c = card["card"]
    L += ["## 2. Read the card", "", f"`get_workflow(\"{WID}\")` returned the full card ({len(c['inputs'])} inputs, "
          f"{len(c['output']['checklist'])} output checks, {len(c['human_judgment'])} human-judgment items). "
          f"Its page in the library: {card['page']}", "", "Claude extracted the inputs from the case notes into the card's fields:", "", block(inputs), ""]

    chk = await call(s, "check_case", {"workflow_id": WID, "inputs": inputs, "case_notes": notes})
    inst = await call(s, "install_workflow", {"workflow_id": WID})
    L += ["### Install it (first time only)", "",
          f"`install_workflow(\"{WID}\")` downloaded it from the library and set it up, nothing to do by hand: "
          f"{inst['kind']}, {inst['files']} files, from {inst['source']}. "
          "In the demo it goes to a scratch folder; for a real operator it's `~/.claude/skills/prior-auth-letter/`, "
          "plus a zip to upload in Claude Desktop or claude.ai.", ""]

    L += ["## 3. Check the case before running", "", f"**Verdict: `{chk['verdict']}`.** {chk['what_that_means']}", ""]
    if chk["findings"]:
        L += ["| Severity | Kind | Finding |", "|---|---|---|"] + [f"| {f['severity']} | {f['kind']} | {f['message']} |" for f in chk["findings"]] + [""]
    else:
        L += ["No missing, invalid or conflicting inputs.", ""]
    L += ["Fit questions the card has Claude put to the operator, with the operator's answers:", ""]
    for q in chk["fit_questions_for_operator"]:
        L.append(f"- **{q['ask']}** {run['fit_answers'].get(q['ask'], '(not asked)')}")
    L += ["", "<details><summary>Full check_case result</summary>", "", block(chk), "", "</details>", ""]

    L += ["## 4. Run the payload", "", "Claude loaded `payload/SKILL.md` and was given the inputs plus every finding above as facts to confirm.", "", "<details open><summary>The letter</summary>", "", letter, "", "</details>", ""]

    if run.get("naive_draft"):
        naive = (case_dir / run["naive_draft"]).read_text()
        g0 = await call(s, "grade_output", {"workflow_id": WID, "inputs": inputs, "output": naive})
        L += ["### For contrast: a draft written without the card", "",
              "Same case, drafted the way a teammate might without the card's findings: guesses the ICD-10 code, picks the chart's methotrexate dates, and repeats the phone-call sulfasalazine as fact. (Written by hand for the demo.)", "",
              "| Check | Result | Evidence |", "|---|---|---|"] + [f"| {a['check']} | {a['result']} | {a['evidence']} |" for a in g0["machine_checks"]]
        L += ["", "Judged by Claude, with quotes:", ""] + [f"- **{j['id']}: {j['result']}.** {j['quote']}" for j in run["naive_judged"]]
        L += ["", "<details><summary>The draft</summary>", "", naive, "", "</details>", ""]

    g = await call(s, "grade_output", {"workflow_id": WID, "inputs": inputs, "output": letter})
    L += ["## 5. Grade the output", "", f"**Machine checks: {g['machine_verdict']}.**", "", "| Check | Result | Evidence |", "|---|---|---|"]
    L += [f"| {a['check']} | {a['result']} | {a['evidence']} |" for a in g["machine_checks"]]
    L += ["", "Checks the card leaves to judgment, answered by Claude with a quote from the letter:", ""]
    texts = {j["id"]: j["check"] for j in g["for_you_to_judge"]}
    L += [f"- **{texts.get(j['id'], j['id'])}: {j['result']}.** \"{j['quote']}\"" for j in run["judged"]]
    L += ["", "**Still needs a person** (from the card, shown to the operator every time):", ""] + [f"- {h}" for h in g["still_needs_a_person"]] + [""]

    judged_ok = all(j["result"] == "pass" for j in run["judged"])
    mine = ("did_not_work" if g["machine_verdict"] == "fail" else
            "worked" if judged_ok and chk["verdict"] == "ready" else "partly")
    why = {"worked": "every check passed and the case had no open items",
           "partly": f"every check passed, but check_case left {len(chk['findings'])} item(s) for the clinic to confirm",
           "did_not_work": "machine checks failed"}[mine]
    await call(s, "rate_workflow", {"workflow_id": WID, "outcome": mine, "note": f"Claude's read: {why}.", "reported_by": "claude"})
    rep = await call(s, "rate_workflow", {"workflow_id": WID, "outcome": run["report"]["outcome"], "note": run["report"]["note"],
                                       "reported_by": "operator"})
    L += ["## 6. Feedback", "",
          f"Claude's own read, sent right after grading: `rate_workflow(\"{WID}\", \"{mine}\", reported_by=\"claude\")`, because {why}.", "",
          f"Then Claude asked the operator: *{g['feedback']['ask_operator']}*", "",
          f"Operator's answer: `rate_workflow(\"{WID}\", \"{run['report']['outcome']}\", reported_by=\"operator\")`. {run['report']['note']}", "",
          "Leaderboard after this run (people's verdicts count in full, Claude's at half):", "",
          block([{k: r[k] for k in ('name', 'pulls', 'worked', 'partly', 'did_not_work', 'claude_worked', 'claude_partly', 'score')}
                 for r in rep["leaderboard_now"]]), ""]

    readout = case_dir / "readout.md"
    if readout.exists():
        L += [readout.read_text()]
    return "\n".join(L)


async def main():
    env = {**os.environ, "PYTHONPATH": str(ROOT)}
    if "--record" not in sys.argv:
        scratch = Path(tempfile.mkdtemp()) / "registry"
        shutil.copytree(ROOT / "registry", scratch, ignore=shutil.ignore_patterns("usage.jsonl"))
        env["WORKFLOW_CARDS_HOME"] = str(scratch)
        env["WORKFLOW_CARDS_USAGE"] = "local"  # a practice run never posts to the team's leaderboard
    installs = Path(tempfile.mkdtemp())  # the demo never writes into your own ~/.claude/skills
    env["WORKFLOW_CARDS_SKILLS_DIR"] = str(installs / "skills")
    env["WORKFLOW_CARDS_INSTALLS"] = str(installs / "installed")
    params = StdioServerParameters(command=sys.executable, args=["-m", "workflow_cards.server"], cwd=str(ROOT), env=env)
    OUT.mkdir(parents=True, exist_ok=True)
    async with stdio_client(params) as (r, w):
        async with ClientSession(r, w) as s:
            await s.initialize()
            for case in sorted(p for p in CASES.iterdir() if (p / "run.json").is_file()):
                (OUT / f"{case.name}.md").write_text(await run_case(s, case))
                print("wrote", OUT / f"{case.name}.md")


if __name__ == "__main__":
    asyncio.run(main())
