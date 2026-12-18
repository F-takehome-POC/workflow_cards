"""The GitHub publish path, against a fake GitHub that records every call."""
import base64
import json
import os
from pathlib import Path

import pytest

from workflow_cards import github as G

ROOT = Path(__file__).resolve().parents[1]


class FakeRegistry:
    """A fake F-takehome-POC/workflow_cards: main's files, and the commit a share saves onto main."""

    def __init__(self, files=None):
        self.files = dict(files or {"README.md": b"registry\n"})  # main, path -> bytes
        self.calls, self.blobs, self.refs, self.pulls = [], {}, {}, []
        self.moved_by_someone_else = 0  # how many times main moves under a share before it saves
        self.tree = self.commit = None

    def __call__(self, method, url, body, headers):
        assert headers["Authorization"] == "Bearer test-token"
        path = url.replace("https://api.github.com", "")
        self.calls.append((method, path))
        base = "/repos/F-takehome-POC/workflow_cards"
        if method == "GET" and path == base:
            return 200, {"full_name": "F-takehome-POC/workflow_cards", "private": True, "default_branch": "main"}
        if method == "GET" and path == f"{base}/git/ref/heads/main":
            return 200, {"object": {"sha": "main0"}}
        if method == "GET" and path == f"{base}/git/commits/main0":
            return 200, {"tree": {"sha": "maintree"}}
        if method == "GET" and path in (f"{base}/git/trees/main?recursive=1", f"{base}/git/trees/main0?recursive=1"):
            return 200, {"tree": [{"path": p, "type": "blob", "sha": G.git_blob_sha(c)} for p, c in self.files.items()]}
        if method == "GET" and path.startswith(f"{base}/git/blobs/"):
            sha = path.rsplit("/", 1)[1]
            content = next(c for c in self.files.values() if G.git_blob_sha(c) == sha)
            return 200, {"content": base64.b64encode(content).decode()}
        if method == "POST" and path == f"{base}/git/blobs":
            content = base64.b64decode(body["content"])
            self.blobs[G.git_blob_sha(content)] = content
            return 201, {"sha": G.git_blob_sha(content)}
        if method == "POST" and path == f"{base}/git/trees":
            assert body["base_tree"] == "maintree"  # builds on main, never replaces it
            self.tree = body["tree"]
            return 201, {"sha": "newtree"}
        if method == "POST" and path == f"{base}/git/commits":
            assert body["parents"] == ["main0"] and body["tree"] == "newtree"
            self.commit = body
            return 201, {"sha": "commit1"}
        if method == "PATCH" and path == f"{base}/git/refs/heads/main":
            assert body == {"sha": "commit1", "force": False}  # a fast-forward only, never a force
            if self.moved_by_someone_else:
                self.moved_by_someone_else -= 1
                return 422, {"message": "Update is not a fast forward"}
            self.refs["main"] = body["sha"]
            return 200, {"object": {"sha": body["sha"]}}
        if method == "POST" and (path == f"{base}/pulls" or path == f"{base}/git/refs"):
            raise AssertionError("sharing never opens a branch or a pull request")
        return 500, {"message": f"unexpected {method} {path}"}

    def writes(self):
        return [c for c in self.calls if c[0] != "GET"]


@pytest.fixture
def folder():
    return ROOT / "workflows" / "prior-auth-letter"


def on_main(folder, wid="prior-auth-letter"):
    return {f"workflows/{wid}/{rel}": c for rel, c in G.collect_files(folder).items()}


def share(fake, folder, wid="prior-auth-letter"):
    gh = G.GitHub("test-token", transport=fake)
    G.time.sleep, real_sleep = (lambda s: None), G.time.sleep
    try:
        return G.save_workflow(folder, wid, "Prior authorization letter", "body", "F-takehome-POC", "workflow_cards", "main", gh)
    finally:
        G.time.sleep = real_sleep


def test_new_workflow_goes_live_on_main_at_once(folder):
    fake = FakeRegistry()
    out = share(fake, folder)
    assert out["action"] == "saved" and out["new_workflow"] and out["commit"] == "commit1"
    assert fake.refs["main"] == "commit1"  # main moved: it's live
    paths = {e["path"] for e in fake.tree}
    assert paths == set(on_main(folder))  # every file of the folder, under workflows/<id>/, nothing else
    assert "workflows/prior-auth-letter/payload/LICENSE" in paths
    assert fake.commit["message"].startswith("Add workflow: Prior authorization letter")
    assert not any("/orgs/" in c[1] or c[1] == "/user/repos" for c in fake.calls)  # no repo is ever created


def test_a_share_starts_again_if_someone_else_saved_first(folder):
    fake = FakeRegistry()
    fake.moved_by_someone_else = 1
    out = share(fake, folder)
    assert out["action"] == "saved" and fake.refs["main"] == "commit1"
    assert sum(1 for c in fake.calls if c[0] == "PATCH") == 2


def test_update_changes_only_what_changed_and_removes_dropped_files(folder):
    files = on_main(folder)
    files["workflows/prior-auth-letter/README.md"] = b"an older README\n"
    files["workflows/prior-auth-letter/notes-from-v1.md"] = b"dropped since\n"
    files["workflows/claim-denial-decoder/workflow-card.yaml"] = b"someone else's workflow\n"
    fake = FakeRegistry({"README.md": b"registry\n", **files})
    out = share(fake, folder)
    assert out["action"] == "saved" and not out["new_workflow"] and out["files_changed"] == 2
    assert {(e["path"], e["sha"] is None) for e in fake.tree} == {
        ("workflows/prior-auth-letter/README.md", False),
        ("workflows/prior-auth-letter/notes-from-v1.md", True)}
    assert len(fake.blobs) == 1  # unchanged files aren't uploaded again
    assert fake.commit["message"].startswith("Update workflow:")


def test_sharing_what_main_already_has_writes_nothing(folder):
    fake = FakeRegistry({"README.md": b"registry\n", **on_main(folder)})
    out = share(fake, folder)
    assert out["action"] == "unchanged" and "already has exactly this version" in out["note"]
    assert fake.writes() == []


def test_publish_end_to_end_from_the_cli(tmp_path, monkeypatch, capsys, folder):
    from workflow_cards import cli, core
    fake = FakeRegistry()
    real = G.GitHub
    monkeypatch.setattr(G, "GitHub", lambda token, api="https://api.github.com": real(token, api, transport=fake))
    monkeypatch.setenv("WORKFLOW_CARDS_GITHUB_TOKEN", "test-token")
    monkeypatch.setenv("WORKFLOW_CARDS_GITHUB_OWNER", "F-takehome-POC")
    monkeypatch.setenv("WORKFLOW_CARDS_STAGING", str(tmp_path / "staging"))
    monkeypatch.setattr(G, "CONFIG_PATH", tmp_path / "none.json")
    assert cli.main(["publish", str(folder)]) == 0
    out = capsys.readouterr().out
    assert "Shared (new workflow" in out and "live in the library" in out
    body = fake.commit["message"]
    assert "3 of 3 pass" in body and "clean" in body


def test_a_card_can_point_to_a_payload_that_keeps_its_own_repo(tmp_path, monkeypatch, folder):
    import yaml
    from workflow_cards import core
    card = yaml.safe_load((folder / "workflow-card.yaml").read_text())
    card["id"], card["payload"] = "big-app-demo", {"type": "codebase", "repo": "https://github.com/F-takehome-POC/big-app",
                                                    "how_to_run": card["payload"]["how_to_run"]}
    assert core.validate_card(card) == []
    examples = []
    for ex in card["examples"]:
        examples.append({k + "_path": ex[k] for k in ("input", "output") if ex.get(k)} |
                        {k + "_text": (folder / ex[k]).read_text() for k in ("input", "output") if ex.get(k)})
    monkeypatch.setenv("WORKFLOW_CARDS_STAGING", str(tmp_path / "staging"))
    out = core.stage(yaml.safe_dump(card, sort_keys=False), "", examples)
    assert out["ok"], out
    staged = tmp_path / "staging" / "big-app-demo"
    assert not (staged / "payload").exists() and "github.com/F-takehome-POC/big-app" in (staged / "README.md").read_text()
    bad = dict(card, payload={"type": "codebase", "how_to_run": "x"})
    assert any("payload" in e for e in core.validate_card(bad))  # needs a path or a repo


def test_cards_on_main_are_what_search_sees(monkeypatch, folder):
    from workflow_cards import core
    new = (folder / "workflow-card.yaml").read_text().replace("id: prior-auth-letter", "id: merged-elsewhere", 1)
    fake = FakeRegistry({"workflows/merged-elsewhere/workflow-card.yaml": new.encode()})
    gh = G.GitHub("test-token", transport=fake)
    monkeypatch.setattr(core, "usage_store", lambda: (gh, "F-takehome-POC", "workflow_cards", "main"))
    core._cards_cache["cards"] = None
    try:
        index = core.load_index()["workflows"]
        assert {"merged-elsewhere", "prior-auth-letter", "claim-denial-decoder"} <= set(index)
        assert index["merged-elsewhere"]["repo"].endswith("/workflow_cards/tree/main/workflows/merged-elsewhere")
    finally:
        core._cards_cache["cards"] = None


def test_permission_error_explains_the_fix():
    gh = G.GitHub("test-token", transport=lambda *a: (403, {"message": "Resource not accessible by personal access token"}))
    with pytest.raises(G.GitHubError, match="Contents read/write"):
        gh.req("PATCH", "/repos/F-takehome-POC/workflow_cards/git/refs/heads/main", {})


def test_missing_token_is_a_clear_error():
    with pytest.raises(G.GitHubError, match="WORKFLOW_CARDS_GITHUB_TOKEN"):
        G.GitHub("")


def test_cli_dry_run_builds_the_folder_without_github(monkeypatch, capsys):
    from workflow_cards import cli
    before = {p: p.read_bytes() for p in (ROOT / "workflows").rglob("*") if p.is_file()}
    monkeypatch.delenv("WORKFLOW_CARDS_GITHUB_TOKEN", raising=False)
    for k in ("WORKFLOW_CARDS_HOME", "WORKFLOW_CARDS_STAGING", "WORKFLOW_CARDS_NO_LOG", "WORKFLOW_CARDS_USAGE"):
        monkeypatch.setenv(k, os.environ.get(k, ""))  # the dry run sets these; put them back afterwards
    assert cli.main(["publish", str(ROOT / "workflows" / "claim-denial-decoder"), "--dry-run"]) == 0
    out = capsys.readouterr().out
    assert "Dry run" in out and "workflows/claim-denial-decoder/" in out and "fail" not in out
    assert {p: p.read_bytes() for p in (ROOT / "workflows").rglob("*") if p.is_file()} == before


def test_report_use_regenerates_the_leaderboard_pages(tmp_path, monkeypatch):
    import shutil
    from workflow_cards import core
    shutil.copytree(ROOT / "registry", tmp_path / "registry")
    monkeypatch.setenv("WORKFLOW_CARDS_HOME", str(tmp_path / "registry"))
    monkeypatch.delenv("WORKFLOW_CARDS_NO_LOG", raising=False)
    before = (ROOT / "LEADERBOARD.md").read_text()
    core.report_use("claim-denial-decoder", "worked", "test")
    page = (tmp_path / "registry" / "LEADERBOARD.md").read_text()
    feedback = page.split("## Best feedback", 1)[1]
    row = next(l for l in feedback.splitlines() if "claim-denial-decoder" in l)
    assert "| 1 | 0 | 0 | 0 / 0 / 0 | 1 |" in row
    assert (tmp_path / "registry" / "leaderboard.html").exists()
    assert (ROOT / "LEADERBOARD.md").read_text() == before  # a scratch registry never touches the repo's page


class SharedLog:
    """A fake workflow_cards repo: a branch tip, a tree of files, and commits that can race."""

    def __init__(self, race_once=False):
        self.files, self.tip, self.n, self.race_once, self.calls = {}, "c0", 0, race_once, []
        self.pending = None

    def __call__(self, method, url, body, headers):
        path = url.replace("https://api.github.com", "")
        self.calls.append((method, path))
        base = "/repos/F-takehome-POC/workflow_cards"
        if method == "GET" and path == f"{base}/git/trees/main?recursive=1":
            return 200, {"tree": [{"path": p, "type": "blob", "sha": f"s-{p}"} for p in self.files]}
        if method == "GET" and path == f"{base}/git/ref/heads/main":
            return 200, {"object": {"sha": self.tip}}
        if method == "GET" and path.startswith(f"{base}/git/commits/"):
            return 200, {"tree": {"sha": "t-" + path.rsplit("/", 1)[1]}}
        if method == "GET" and path.startswith(f"{base}/git/blobs/s-"):
            text = self.files[path[len(f"{base}/git/blobs/s-"):]]
            return 200, {"content": base64.b64encode(text.encode()).decode()}
        if method == "POST" and path == f"{base}/git/blobs":
            return 201, {"sha": base64.b64decode(body["content"]).decode()}
        if method == "POST" and path == f"{base}/git/trees":
            self.last_tree = body
            self.pending = {e["path"]: e["sha"] for e in body["tree"]}
            return 201, {"sha": "tree"}
        if method == "POST" and path == f"{base}/git/commits":
            self.n += 1
            return 201, {"sha": f"c{self.n}", "parent": body["parents"][0]}
        if method == "PATCH" and path == f"{base}/git/refs/heads/main":
            if self.race_once:  # someone else committed first
                self.race_once = False
                self.files["usage/prior-auth-letter/20261217T150000Z-reported-worked-aaaaaa.json"] = "{}"
                self.tip = "other"
                return 422, {"message": "Update is not a fast forward"}
            self.files.update(self.pending)
            self.tip = body["sha"]
            return 200, {}
        return 500, {"message": f"unexpected {method} {path}"}


@pytest.fixture
def shared(tmp_path, monkeypatch):
    import shutil
    from workflow_cards import core
    shutil.copytree(ROOT / "registry", tmp_path / "registry")
    (tmp_path / "registry" / "usage.jsonl").write_text("")
    monkeypatch.setenv("WORKFLOW_CARDS_HOME", str(tmp_path / "registry"))
    monkeypatch.delenv("WORKFLOW_CARDS_NO_LOG", raising=False)
    fake = SharedLog()
    gh = G.GitHub("test-token", transport=fake)
    monkeypatch.setattr(core, "usage_store", lambda: (gh, "F-takehome-POC", "workflow_cards", "main"))
    core._shared_cache["paths"] = None
    core._cards_cache["cards"] = None
    return core, fake, tmp_path


def test_report_goes_to_the_team_log_on_github_not_this_machine(shared):
    core, fake, tmp = shared
    out = core.report_use("claim-denial-decoder", "did_not_work", "synthetic test", "Ops team B")
    assert out["recorded"] and out["shared_with_team"]
    usage = [p for p in fake.files if p.startswith("usage/claim-denial-decoder/")]
    assert len(usage) == 1 and "-reported-did_not_work-" in usage[0]
    assert fake.last_tree["base_tree"].startswith("t-")  # adds to what's there, never replaces it
    assert json.loads(fake.files[usage[0]])["operator"] == "Ops team B"
    assert "claim-denial-decoder" in fake.files["LEADERBOARD.md"] and "| 0 | 0 | 1 | 0 / 0 / 0 | -1 |" in fake.files["LEADERBOARD.md"]
    assert (tmp / "registry" / "usage.jsonl").read_text() == ""  # nothing kept only on this machine


def test_every_machine_reads_the_same_board(shared):
    core, fake, _ = shared
    fake.files["usage/prior-auth-letter/20261217T144812Z-served-111111.json"] = "{}"
    fake.files["usage/prior-auth-letter/20261217T144812Z-reported-worked-222222.json"] = "{}"
    fake.files["usage/prior-auth-letter/20261217T144813Z-reported-partly-333333.json"] = "{}"
    row = next(r for r in core.leaderboard() if r["id"] == "prior-auth-letter")
    assert (row["served"], row["worked"], row["partly"], row["score"]) == (1, 1, 1, 1.5)


def test_two_reports_at_once_both_count(shared):
    core, fake, _ = shared
    fake.race_once = True
    out = core.report_use("prior-auth-letter", "worked", "synthetic test")
    assert out["recorded"]
    reports = [p for p in fake.files if "-reported-worked-" in p and p.startswith("usage/prior-auth-letter/")]
    assert len(reports) == 2  # the other person's report and this one
    assert "| 2 | 0 | 0 | 0 / 0 / 0 | 2 |" in fake.files["LEADERBOARD.md"]  # page rebuilt after the race


def test_a_report_that_cant_reach_github_says_so(shared, monkeypatch):
    core, fake, tmp = shared
    def broken(*a, **k):
        return 403, {"message": "Resource not accessible"}
    fake_gh = G.GitHub("test-token", transport=broken)
    monkeypatch.setattr(core, "usage_store", lambda: (fake_gh, "F-takehome-POC", "workflow_cards", "main"))
    out = core.report_use("prior-auth-letter", "worked", "synthetic test")
    assert out["recorded"] is False and "didn't reach the team's library" in out["error"]


# ------------------------------------------------------------------ install, feedback, two rankings

def test_install_puts_a_skill_where_claude_code_finds_it(tmp_path, monkeypatch):
    import zipfile
    from workflow_cards import core
    monkeypatch.setenv("WORKFLOW_CARDS_SKILLS_DIR", str(tmp_path / "skills"))
    monkeypatch.setenv("WORKFLOW_CARDS_INSTALLS", str(tmp_path / "installed"))
    out = core.install("prior-auth-letter")
    assert out["ok"] and out["kind"] == "claude-skill" and out["source"] == "this checkout"
    root = tmp_path / "skills" / "prior-auth-letter"
    assert (root / "SKILL.md").read_text() == (ROOT / "workflows/prior-auth-letter/payload/SKILL.md").read_text()
    assert (root / "LICENSE").exists() and (root / "workflow-card" / "workflow-card.yaml").exists()
    assert (root / "workflow-card" / "examples").is_dir()
    names = zipfile.ZipFile(out["upload_zip"]).namelist()
    assert "prior-auth-letter/SKILL.md" in names
    (root / "SKILL.md").write_text("stale")
    assert core.install("prior-auth-letter")["ok"]  # installing again updates it
    assert (root / "SKILL.md").read_text() != "stale"


def test_install_leaves_a_folder_it_didnt_make_alone(tmp_path, monkeypatch):
    from workflow_cards import core
    monkeypatch.setenv("WORKFLOW_CARDS_SKILLS_DIR", str(tmp_path / "skills"))
    monkeypatch.setenv("WORKFLOW_CARDS_INSTALLS", str(tmp_path / "installed"))
    mine = tmp_path / "skills" / "prior-auth-letter"
    mine.mkdir(parents=True)
    (mine / "SKILL.md").write_text("my own skill")
    out = core.install("prior-auth-letter")
    assert not out["ok"] and "left alone" in out["error"]
    assert (mine / "SKILL.md").read_text() == "my own skill"


def test_install_pulls_from_main_on_github_and_counts_as_a_pull(shared):
    core, fake, tmp = shared
    for rel, c in G.collect_files(ROOT / "workflows" / "claim-denial-decoder").items():
        fake.files[f"workflows/claim-denial-decoder/{rel}"] = c.decode()
    out = core.install("claim-denial-decoder", return_files=True)
    assert out["ok"] and out["source"] == "F-takehome-POC/workflow_cards on main"
    assert "SKILL.md" in out["files"] and "references/worked-example.md" in out["files"]
    installs = [p for p in fake.files if p.startswith("usage/claim-denial-decoder/") and "-installed-" in p]
    assert len(installs) == 1
    pulled = core.most_pulled()
    assert pulled[0]["id"] == "claim-denial-decoder" and pulled[0]["installed"] == 1


def test_claude_and_the_operator_both_give_feedback(shared):
    core, fake, _ = shared
    graded = core.grade_output("prior-auth-letter", {}, "A letter.")
    assert "reported_by" in graded["next"] and "worked, partly, or didn't" in graded["feedback"]["ask_operator"]
    mine = core.report_use("prior-auth-letter", "partly", "two judged checks failed", reported_by="claude")
    assert mine["recorded"] and "worked, partly, or didn't" in mine["next"]
    core.report_use("prior-auth-letter", "worked", "sent as drafted after edits", "Ops team B")
    assert any("-assessed-partly-" in p for p in fake.files) and any("-reported-worked-" in p for p in fake.files)
    row = next(r for r in core.leaderboard() if r["id"] == "prior-auth-letter")
    assert (row["worked"], row["claude_partly"], row["score"]) == (1, 1, 1.25)
    page = fake.files["LEADERBOARD.md"]
    assert "## Most pulled" in page and "## Best feedback" in page and "| 1 | 0 | 0 | 0 / 1 / 0 | 1.25 |" in page
    with pytest.raises(ValueError):
        core.report_use("prior-auth-letter", "worked", reported_by="someone")
