"""The card's examples are its tests, and the checks have to bite.

    WORKFLOW_CARDS_NO_LOG=1 python -m pytest -q
"""
import json
import os
from pathlib import Path

os.environ["WORKFLOW_CARDS_NO_LOG"] = "1"

from workflow_cards import core  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
CASES = ROOT / "demo" / "cases"


def _load(case):
    d = CASES / case
    return json.loads((d / "inputs.json").read_text()), (d / "case-notes.md").read_text()


def test_registry_cards_are_valid():
    for wid in core.load_index()["workflows"]:
        assert core.validate_card(core.get_card(wid)) == [], wid


def test_ordinary_case_is_ready():
    inputs, notes = _load("1-ordinary")
    assert core.check_case("prior-auth-letter", inputs, notes)["verdict"] == "ready"


def test_messy_case_finds_every_gap():
    inputs, notes = _load("2-messy")
    r = core.check_case("prior-auth-letter", inputs, notes)
    kinds = sorted(f["kind"] for f in r["findings"])
    assert r["verdict"] == "ready_with_gaps"
    assert kinds == ["conflict", "missing", "unconfirmed", "warning"]


def test_letters_pass_and_naive_draft_fails():
    for case in ("1-ordinary", "2-messy"):
        inputs, _ = _load(case)
        out = (CASES / case / "letter.md").read_text()
        assert core.grade_output("prior-auth-letter", inputs, out)["machine_verdict"] == "pass", case
    inputs, _ = _load("2-messy")
    naive = (CASES / "2-messy" / "naive-draft.md").read_text()
    g = core.grade_output("prior-auth-letter", inputs, naive)
    failed = {a["id"] for a in g["machine_checks"] if a["result"] == "fail"}
    assert {"no_invented_codes", "missing_marked"} <= failed


def test_appeal_without_denial_reason_is_blocked():
    inputs, _ = _load("1-ordinary")
    inputs = dict(inputs, request_type="appeal")
    assert core.check_case("prior-auth-letter", inputs)["verdict"] == "blocked"


def test_do_not_use_signal():
    inputs, _ = _load("1-ordinary")
    r = core.check_case("prior-auth-letter", inputs, "Payer only takes the CoverMyMeds question set for this one.")
    assert any(f["kind"] == "fit_warning" for f in r["findings"])


def test_search_routes_to_the_right_card():
    assert core.search("prior auth letter for a biologic")[0]["id"] == "prior-auth-letter"
    assert core.search("insurer denied the claim, should we appeal")[0]["id"] == "claim-denial-decoder"


def test_payload_detection_is_format_agnostic(tmp_path):
    (tmp_path / "skill").mkdir()
    (tmp_path / "skill" / "SKILL.md").write_text("x")
    app = tmp_path / "app"
    (app / "frontend").mkdir(parents=True)
    (app / "package.json").write_text("{}")
    (app / "frontend" / "index.html").write_text("<p>")
    assert core.detect_payload(tmp_path / "skill")["type"] == "claude-skill"
    assert core.detect_payload(app)["type"] == "codebase"


def test_scrub_flags_secrets_and_ids():
    hits = core.C.scrub({"notes.md": "SSN 123-45-6789, key sk-abcdefghijklmnopqrstuvwx"})
    assert {h["kind"] for h in hits} == {"US SSN", "API key or token"}


def test_what_people_see_talks_about_sharing_not_github():
    import re
    from workflow_cards import server
    words = re.compile(r"pull request|\brepo\b|\bbranch|\bcommit|\bmerge|\bgit\b", re.I)
    shared = server.for_people({"ok": True, "workflow": "x", "action": "saved", "commit": "abc123",
                                "folder": "https://example.test/x", "new_workflow": True, "files_changed": 4})
    assert shared["status"] == "live" and shared["page"] == "https://example.test/x" and "commit" not in shared
    assert "review" not in json.dumps(shared)
    assert server.for_people({"repo": "u", "registry_folder": "u", "card": {"payload": {"repo": "keep"}}}) == \
        {"page": "u", "card": {"payload": {"repo": "keep"}}}
    assert not words.search(server.INSTRUCTIONS.split("How to talk about it")[0])


def test_every_share_is_live_and_upkeep_is_the_maintainers_job():
    from workflow_cards import server
    assert "anyone can share a change to an existing one" in server.INSTRUCTIONS
    assert "maintainers' job, not theirs" in server.INSTRUCTIONS
    assert "live right away" in server.INSTRUCTIONS and "for review" not in server.INSTRUCTIONS
    assert not (ROOT / ".github" / "CODEOWNERS").exists()  # no review gate
