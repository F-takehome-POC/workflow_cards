"""Skills over MCP: library workflows that are Claude skills come with the connector."""
import asyncio

from workflow_cards import core, server


def _skills(monkeypatch=None):
    from mcp import Client
    from mcp.extensions.skills.client import SkillsClientExtension

    async def run():
        async with Client(server.mcp, extensions=[SkillsClientExtension()]) as c:
            sk = c.extension(SkillsClientExtension)
            skills = (await sk.list_skills()).skills
            got = (await sk.get_skill(skills[0].uri)).skill
            first = await sk.read_file(got, "SKILL.md")  # the client checks the digest
            return skills, first.text
    return asyncio.run(run())


def test_every_skill_workflow_is_served_as_a_skill(monkeypatch):
    monkeypatch.setattr(core, "usage_store", lambda: None)
    monkeypatch.setitem(core._skills_cache, "files", None)
    skills, text = _skills()
    assert [s.uri for s in skills] == ["skill://benefits-verification-summary/SKILL.md",
                                       "skill://claim-denial-decoder/SKILL.md",
                                       "skill://prior-authorization-letter/SKILL.md"]
    assert text.startswith("---\nname: benefits-verification-summary")
    for s in skills:  # the card travels with the skill, as when it's installed
        assert s.uri.replace("SKILL.md", "workflow-card/workflow-card.yaml") in {r.uri for r in s.resources}


def test_workflows_that_arent_skills_stay_downloads(monkeypatch):
    cards = dict(core.all_cards())
    app = {**cards["claim-denial-decoder"], "id": "intake-app", "payload": {"type": "codebase", "path": "payload/", "how_to_run": "x"}}
    linked = {**cards["claim-denial-decoder"], "id": "big-app", "payload": {"type": "claude-skill", "repo": "https://example.com/x", "how_to_run": "x"}}
    retired = {**cards["prior-auth-letter"], "status": "retired"}
    monkeypatch.setattr(core, "all_cards", lambda: {"intake-app": app, "big-app": linked, "prior-auth-letter": retired,
                                                    "claim-denial-decoder": cards["claim-denial-decoder"]})
    monkeypatch.setattr(core, "usage_store", lambda: None)
    monkeypatch.setitem(core._skills_cache, "files", None)
    assert {k.split("/")[0] for k in core.skill_files()} == {"claim-denial-decoder"}
    monkeypatch.setitem(core._skills_cache, "files", None)


def test_skill_name_comes_from_the_payload_frontmatter():
    assert core.skill_name(b"---\nname: prior-authorization-letter\ndescription: x\n---\nbody") == "prior-authorization-letter"
    assert core.skill_name(b"---\nname: Not Valid\n---\n") is None
    assert core.skill_name(b"no frontmatter") is None
