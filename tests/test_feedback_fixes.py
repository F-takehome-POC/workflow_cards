"""Fixes from a tester's run in Claude Duet (Dec 2026)."""
import json
from pathlib import Path

from workflow_cards import checks as C
from workflow_cards import core

ROOT = Path(__file__).resolve().parents[1]
MESSY = json.loads((ROOT / "demo/cases/2-messy/inputs.json").read_text())
NOTES = (ROOT / "demo/cases/2-messy/case-notes.md").read_text()


def flat(inputs: dict) -> dict:
    """The inputs as flat dotted keys, the way the card names them ("patient.name")."""
    out = {}
    for k, v in inputs.items():
        if isinstance(v, dict):
            out.update({f"{k}.{kk}": vv for kk, vv in v.items()})
        else:
            out[k] = v
    return out


def test_check_case_takes_flat_dotted_keys_as_well_as_nested_objects():
    nested = core.check_case("prior-auth-letter", MESSY, NOTES)
    dotted = core.check_case("prior-auth-letter", flat(MESSY), NOTES)
    assert any("." in k for k in flat(MESSY))
    assert dotted["verdict"] == nested["verdict"] == "ready_with_gaps"
    assert dotted["findings"] == nested["findings"] and dotted["inputs_not_on_card"] == nested["inputs_not_on_card"]


def test_a_nested_value_wins_and_odd_keys_are_left_alone():
    got = C.expand_dotted({"patient.name": "A", "patient": {"name": "B"}, "drug": "x", "drug.name": "y", "trials[].start": "z"})
    assert got == {"patient": {"name": "B"}, "drug": "x", "drug.name": "y", "trials[].start": "z"}


def test_check_case_returns_what_still_needs_a_person():
    got = core.check_case("prior-auth-letter", MESSY, NOTES)
    assert got["still_needs_a_person"] == core.get_card("prior-auth-letter")["human_judgment"]


def test_an_unconfirmed_row_is_named_with_its_source_when_the_chart_has_its_own_row():
    inputs = dict(MESSY, step_therapy=[
        {"drug": "methotrexate", "start": "2026-02-10", "end": "2026-06-01", "source": "clinic note", "confirmed": True},
        {"drug": "methotrexate", "start": "2026-04-08", "end": "2026-05-29", "source": "pharmacy fill history", "confirmed": False},
    ])
    msgs = [f["message"] for f in core.check_case("prior-auth-letter", inputs, NOTES)["findings"] if f["kind"] == "unconfirmed"]
    assert msgs == ["Row 2 of step_therapy (methotrexate, from pharmacy fill history) isn't confirmed by the chart."]
