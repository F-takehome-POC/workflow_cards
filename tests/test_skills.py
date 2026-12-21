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


def test_a_skills_version_tag_changes_with_any_of_its_files(monkeypatch):
    monkeypatch.setattr(core, "usage_store", lambda: None)
    monkeypatch.setitem(core._skills_cache, "files", None)
    files, owners = dict(core.skill_files()), core.skill_owners()
    tag = lambda fs: {s.name: s.meta for s in server.build_skill_catalog(fs, owners).skills.values()}
    before = tag(files)
    assert before["prior-authorization-letter"] == {"workflow-cards/workflow": "prior-auth-letter",
                                                    "workflow-cards/status": before["prior-authorization-letter"]["workflow-cards/status"],
                                                    "workflow-cards/version": before["prior-authorization-letter"]["workflow-cards/version"]}
    files["prior-authorization-letter/workflow-card/workflow-card.yaml"] += b"\n# changed\n"
    after = tag(files)
    assert after["prior-authorization-letter"]["workflow-cards/version"] != before["prior-authorization-letter"]["workflow-cards/version"]
    assert after["claim-denial-decoder"] == before["claim-denial-decoder"]
    monkeypatch.setitem(core._skills_cache, "files", None)


def test_installing_a_skill_says_the_copy_is_frozen(tmp_path, monkeypatch):
    monkeypatch.setenv("WORKFLOW_CARDS_SKILLS_DIR", str(tmp_path / "skills"))
    monkeypatch.setenv("WORKFLOW_CARDS_INSTALLS", str(tmp_path / "installed"))
    assert "frozen" in core.install("prior-auth-letter")["installing_is_optional"]
