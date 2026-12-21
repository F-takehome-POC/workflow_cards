"""The basic PII scan on workflows coming into the library (workflow_cards/pii.py)."""
import json
from pathlib import Path

from workflow_cards import core, pii

ROOT = Path(__file__).resolve().parents[1]

REAL = """# Notes from last week
Patient: Maria Gonzalez was seen on 2026-10-14.
"patient_name": "Robert Chen",
"patient": {"name": "Alicia Brown"},
**Member:** Tom Weller
DOB: 03/14/1984
date of birth March 3, 1980
Member ID NRH-4471820
MRN: 00123456
SSN 123-45-6789
Card 4111 1111 1111 1111
MBI 1EG4-TE5-MK72
Email maria.g@gmail.com, phone (415) 555-2671
Lives at 742 Evergreen Terrace, IP 8.8.8.8
Passport number: X12345678
"""

FAKE_OR_PLACEHOLDER = """Patient: Jane Doe
Patient: [patient name]
Patient: Not Applicable
Call 555-0142 or 1-800-555-1234, mail jane@example.com
SSN 900-00-0001, MBI 1EG4-TE5-MK73, IP 192.0.2.10, 10.0.0.1, v1.2.3.4
DOB: YYYY-MM-DD; Member ID: XXXX-1234; planned_start 2027-01-12; Dr. Priya Raman
ICD-10 L20.89, NDC 0024-5914-01, J2350, timestamp 20261218173403
Seen 3 times by Dr. Raman. Version 2.4.0.
"""

EVERY_KIND = {"Person's name", "Date of birth", "Record or ID number", "US SSN", "Payment card number",
              "Medicare number (MBI)", "Email address", "Phone number", "IP address", "Street address",
              "Driver's license or passport number"}


def test_finds_every_kind_of_direct_identifier_with_its_line():
    found, allowed = pii.find({"notes.md": REAL})
    assert {h["kind"] for h in found} == EVERY_KIND
    assert not allowed
    assert {"file": "notes.md", "line": 2, "kind": "Person's name", "match": "Mar…"} == {k: found[0][k] for k in ("file", "line", "kind", "match")}
    assert all("Gonzalez" not in json.dumps(h) for h in found)  # matches are masked
    assert all(h["how_to_fix"] for h in found)


def test_reserved_test_values_and_placeholders_pass():
    assert pii.find({"skill.md": FAKE_OR_PLACEHOLDER}) == ([], [])


def test_synthetic_files_may_hold_made_up_people_but_never_real_formats():
    found, allowed = pii.find({"examples/01/input.md": "Synthetic case, not a real patient.\n" + REAL})
    assert {h["kind"] for h in found} == {"US SSN", "Payment card number", "Medicare number (MBI)", "Email address",
                                          "Phone number", "IP address"}
    assert {h["kind"] for h in allowed} == {"Person's name", "Date of birth", "Record or ID number", "Street address",
                                            "Driver's license or passport number"}
    one_line, _ = pii.find({"SKILL.md": "# Skill\n" * 5 + "Patient: Jordan Ellis (synthetic)\nPatient: Maria Gonzalez"})
    assert [h["line"] for h in one_line] == [7]  # past the first lines, a marker covers only its own line ...
    late_note, _ = pii.find({"SKILL.md": "\n" * 5 + "Examples here are synthetic.\nPatient: Maria Gonzalez"})
    assert len(late_note) == 1  # ... unless it's a note in the file's first lines


def test_every_workflow_in_the_library_passes():
    for folder in sorted((ROOT / "workflows").iterdir()):
        result = pii.scan(pii.read_texts(str(folder)))
        assert result["clean"], (folder.name, result["found"])


def test_preview_share_refuses_a_skill_with_personal_information(tmp_path, monkeypatch):
    monkeypatch.setenv("WORKFLOW_CARDS_STAGING", str(tmp_path / "staging"))
    src = ROOT / "workflows" / "claim-denial-decoder"
    payload = tmp_path / "payload"
    payload.mkdir()
    (payload / "SKILL.md").write_text((src / "payload" / "SKILL.md").read_text() + "\nWorked case: Patient: Maria Gonzalez, DOB: 03/14/1984\n")
    examples = []
    card = core.load_card_text((src / "workflow-card.yaml").read_text())
    for ex in card["examples"]:
        examples.append({"input_path": ex["input"], "input_text": (src / ex["input"]).read_text(),
                         "output_path": ex["output"], "output_text": (src / ex["output"]).read_text()})
    staged = core.stage((src / "workflow-card.yaml").read_text(), str(payload), examples)
    assert not staged["ok"]
    assert {h["kind"] for h in staged["possible_secrets_or_identifiers"]} == {"Person's name", "Date of birth"}
    assert staged["personal_information_scan"]["clean"] is False
    assert "Date of birth" in staged["personal_information_scan"]["how_to_fix"]


def test_scan_for_pii_tool_takes_a_path_or_files(tmp_path):
    (tmp_path / "SKILL.md").write_text("Email the patient at maria.g@gmail.com")
    by_path = core.scan_for_pii(str(tmp_path))
    by_files = core.scan_for_pii(files={"SKILL.md": "Email the patient at maria.g@gmail.com"})
    assert by_path["clean"] is False and by_path["found"][0]["kind"] == "Email address"
    assert by_files["found"] == by_path["found"]
    assert "NIST SP 800-122" in by_path["definition"]
    assert core.scan_for_pii()["ok"] is False


def test_rating_notes_with_personal_information_are_flagged():
    assert core.C.scrub({"note": "Patient: Maria Gonzalez, member ID NRH-4471820"})
    assert not core.C.scrub({"note": "Worked; the step therapy dates needed a second look"})
