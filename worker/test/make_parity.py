"""Writes the Python server's answers for the demo cases, so the Worker's tests can check it gives the same ones.
Run from the repo root: python3 worker/test/make_parity.py"""
import json, pathlib, sys
sys.path.insert(0, ".")
from workflow_cards import core

out = {}
for case in sorted(pathlib.Path("demo/cases").iterdir()):
    inputs = json.loads((case / "inputs.json").read_text())
    notes = (case / "case-notes.md").read_text()
    wid = json.loads((case / "run.json").read_text()).get("workflow", "prior-auth-letter") if (case / "run.json").exists() else "prior-auth-letter"
    r = {"workflow": wid, "check": core.check_case(wid, inputs, notes)}
    for f in ("letter.md", "naive-draft.md"):
        if (case / f).exists():
            g = core.grade_output(wid, inputs, (case / f).read_text())
            r["grade_" + f] = {"machine_verdict": g["machine_verdict"], "machine_checks": g["machine_checks"]}
    out[case.name] = r
pathlib.Path("worker/test/fixtures/parity.json").write_text(json.dumps(out, indent=2, default=str) + "\n")
print({k: (v["check"]["verdict"], {g: v[g]["machine_verdict"] for g in v if g.startswith("grade_")}) for k, v in out.items()})
