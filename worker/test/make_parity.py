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

# The PII scan: Python's answers on sample texts and on every workflow and demo folder, for the Worker's pii.ts.
from workflow_cards import pii
sys.path.insert(0, "tests")
from test_pii import REAL, FAKE_OR_PLACEHOLDER
samples = {
    "real": {"notes.md": REAL},
    "fake_or_placeholder": {"skill.md": FAKE_OR_PLACEHOLDER},
    "synthetic_file": {"examples/01/input.md": "Synthetic case, not a real patient.\n" + REAL},
    "marker_on_one_line": {"SKILL.md": "# Skill\n" * 5 + "Patient: Jordan Ellis (synthetic)\nPatient: Maria Gonzalez"},
}
scans = {}
for name, texts in samples.items():
    found, allowed = pii.find(texts)
    scans[name] = {"texts": texts, "found": found, "allowed": allowed}
for root in sorted([*pathlib.Path("workflows").iterdir(), pathlib.Path("demo")]):
    texts = pii.read_texts(str(root))
    found, allowed = pii.find(texts)
    scans[str(root)] = {"root": str(root), "files": sorted(texts), "found": found, "allowed": allowed}
pathlib.Path("worker/test/fixtures/pii_parity.json").write_text(json.dumps(scans, indent=2, ensure_ascii=False) + "\n")
print({k: (len(v["found"]), len(v["allowed"])) for k, v in scans.items()})

# Skills over MCP: what the Python server's skills/list returns for the library in this checkout.
core.usage_store = lambda: None  # read this checkout, the same files the Worker's tests seed their fake GitHub with
core._skills_cache["files"] = None
from workflow_cards import server
catalog = server.build_skill_catalog(core.skill_files(), core.skill_owners())
skills = [s.model_dump(by_alias=True, exclude_none=True, mode="json") for s in catalog.skills.values()]
pathlib.Path("worker/test/fixtures/skills_parity.json").write_text(json.dumps(skills, indent=2, ensure_ascii=False) + "\n")
print("skills:", [s["uri"] for s in skills])
