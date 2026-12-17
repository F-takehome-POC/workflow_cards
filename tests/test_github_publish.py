"""The GitHub publish path, against a fake GitHub that records every call."""
import base64
import json
from pathlib import Path

import pytest

from workflow_cards import github as G

ROOT = Path(__file__).resolve().parents[1]


class FakeGitHub:
    def __init__(self, owner_type="Organization", existing_card=None):
        self.calls, self.owner_type, self.existing_card = [], owner_type, existing_card
        self.blobs = {}

    def __call__(self, method, url, body, headers):
        assert headers["Authorization"] == "Bearer test-token"
        path = url.replace("https://api.github.com", "")
        self.calls.append((method, path))
        if method == "GET" and path.startswith("/users/"):
            return 200, {"type": self.owner_type, "login": path.split("/")[2]}
        if method == "GET" and path == "/user":
            return 200, {"login": "someone-else"}
        if method == "GET" and path.endswith("/contents/pyproject.toml"):
            return 200, {"content": base64.b64encode(self.existing_card.encode()).decode()}
        if method == "GET" and path.endswith("/contents/workflow-card.yaml"):
            return 200, {"content": base64.b64encode(self.existing_card.encode()).decode()}
        if method == "GET" and "/git/ref/heads/" in path:
            return 200, {"object": {"sha": "init000"}}
        if method == "GET" and path.startswith("/repos/"):
            if self.existing_card is None:
                return 404, {"message": "Not Found"}
            return 200, {"html_url": "https://github.com/F-takehome-POC/prior-auth-letter", "default_branch": "main", "private": False}
        if method == "POST" and path.startswith("/orgs/"):
            assert body["auto_init"] is True and body["private"] is False
            return 201, {"html_url": f"https://github.com/F-takehome-POC/{body['name']}", "default_branch": "main", "private": False}
        if method == "POST" and path.endswith("/git/blobs"):
            sha = f"blob{len(self.blobs)}"
            self.blobs[sha] = base64.b64decode(body["content"])
            return 201, {"sha": sha}
        if method == "POST" and path.endswith("/git/trees"):
            self.tree = body["tree"]
            return 201, {"sha": "tree1"}
        if method == "POST" and path.endswith("/git/commits"):
            assert body["parents"] == ["init000"]
            return 201, {"sha": "commit123456"}
        if method == "PATCH" and path.endswith("/git/refs/heads/main"):
            return 200, {}
        return 500, {"message": f"unexpected {method} {path}"}


@pytest.fixture
def folder():
    return ROOT / "workflows" / "prior-auth-letter"


def card_of(folder):
    import yaml
    return yaml.safe_load((folder / "workflow-card.yaml").read_text())


def test_creates_repo_in_org_and_commits_every_file(folder):
    fake = FakeGitHub()
    out = G.publish_folder(folder, card_of(folder), "F-takehome-POC", "public", G.GitHub("test-token", transport=fake))
    assert out["action"] == "created" and out["repo"].endswith("/F-takehome-POC/prior-auth-letter")
    assert ("POST", "/orgs/F-takehome-POC/repos") in fake.calls
    paths = {e["path"] for e in fake.tree}
    assert {"workflow-card.yaml", "payload/SKILL.md", "payload/LICENSE"} <= paths
    assert len(paths) == len(G.collect_files(folder))


def test_updates_repo_that_already_holds_this_workflow(folder):
    fake = FakeGitHub(existing_card="id: prior-auth-letter\nname: x\n")
    out = G.publish_folder(folder, card_of(folder), "F-takehome-POC", "public", G.GitHub("test-token", transport=fake))
    assert out["action"] == "updated"
    assert not any(m == "POST" and p.startswith("/orgs/") for m, p in fake.calls)


def test_refuses_to_overwrite_someone_elses_repo(folder):
    fake = FakeGitHub(existing_card="id: something-else\n")
    with pytest.raises(G.GitHubError, match="isn't this workflow"):
        G.publish_folder(folder, card_of(folder), "F-takehome-POC", "public", G.GitHub("test-token", transport=fake))


def test_permission_error_explains_the_fix():
    gh = G.GitHub("test-token", transport=lambda *a: (403, {"message": "Resource not accessible by personal access token"}))
    with pytest.raises(G.GitHubError, match="Administration and Contents"):
        gh.req("POST", "/orgs/F-takehome-POC/repos", {})


def test_missing_token_is_a_clear_error():
    with pytest.raises(G.GitHubError, match="WORKFLOW_CARDS_GITHUB_TOKEN"):
        G.GitHub("")


def test_cli_dry_run_builds_repo_without_github(tmp_path, monkeypatch, capsys):
    from workflow_cards import cli
    before = (ROOT / "registry" / "index.json").read_text()
    monkeypatch.delenv("WORKFLOW_CARDS_GITHUB_TOKEN", raising=False)
    assert cli.main(["publish", str(ROOT / "workflows" / "claim-denial-decoder"), "--dry-run"]) == 0
    out = capsys.readouterr().out
    assert "Dry run" in out and "fail" not in out
    assert (ROOT / "registry" / "index.json").read_text() == before


def test_publish_self_creates_the_library_repo_without_build_junk():
    fake = FakeGitHub()
    out = G.publish_self(ROOT, "F-takehome-POC", "public", G.GitHub("test-token", transport=fake))
    assert out["action"] == "created" and out["repo"].endswith("/F-takehome-POC/workflow_cards")
    paths = {e["path"] for e in fake.tree}
    assert {"pyproject.toml", "workflow_cards/server.py", "workflows/prior-auth-letter/payload/LICENSE"} <= paths
    assert not any("__pycache__" in p or p.endswith(".pyc") or ".egg-info" in p for p in paths)


def test_publish_self_refuses_an_unrelated_repo():
    fake = FakeGitHub(existing_card='[project]\nname = "something-else"\n')
    with pytest.raises(G.GitHubError, match="isn't the workflow-cards server"):
        G.publish_self(ROOT, "F-takehome-POC", "public", G.GitHub("test-token", transport=fake))


class HalfMadeRepo(FakeGitHub):
    """A repo an earlier publish created (auto-init README only) before it stopped."""

    def __init__(self, description, names=("README.md",)):
        super().__init__(existing_card="")
        self.description, self.names = description, list(names)

    def __call__(self, method, url, body, headers):
        path = url.replace("https://api.github.com", "")
        if method == "GET" and path.endswith("/contents/workflow-card.yaml"):
            self.calls.append((method, path))
            return 404, {"message": "Not Found"}
        if method == "GET" and path.endswith("/contents"):
            self.calls.append((method, path))
            return 200, [{"name": n} for n in self.names]
        if method == "GET" and path.startswith("/repos/") and path.count("/") == 3:
            self.calls.append((method, path))
            return 200, {"html_url": "https://github.com/F-takehome-POC/prior-auth-letter", "default_branch": "main",
                         "private": False, "description": self.description}
        return super().__call__(method, url, body, headers)


def test_finishes_a_publish_that_stopped_after_creating_the_repo(folder):
    card = card_of(folder)
    fake = HalfMadeRepo(card["summary"][:350])
    out = G.publish_folder(folder, card, "F-takehome-POC", "public", G.GitHub("test-token", transport=fake))
    assert out["action"] == "created"
    assert not any(m == "POST" and p.startswith("/orgs/") for m, p in fake.calls)
    assert {"workflow-card.yaml", "payload/SKILL.md"} <= {e["path"] for e in fake.tree}


def test_still_refuses_an_unrelated_repo_with_only_a_readme(folder):
    fake = HalfMadeRepo("Someone else's project")
    with pytest.raises(G.GitHubError, match="isn't this workflow"):
        G.publish_folder(folder, card_of(folder), "F-takehome-POC", "public", G.GitHub("test-token", transport=fake))


def test_report_use_regenerates_the_leaderboard_pages(tmp_path, monkeypatch):
    import shutil
    from workflow_cards import core
    shutil.copytree(ROOT / "registry", tmp_path / "registry")
    monkeypatch.setenv("WORKFLOW_CARDS_HOME", str(tmp_path / "registry"))
    monkeypatch.delenv("WORKFLOW_CARDS_NO_LOG", raising=False)
    before = (ROOT / "LEADERBOARD.md").read_text()
    core.report_use("claim-denial-decoder", "worked", "test")
    page = (tmp_path / "registry" / "LEADERBOARD.md").read_text()
    row = next(l for l in page.splitlines() if "claim-denial-decoder" in l)
    assert "| 1 | 0 | 0 | 1 |" in row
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
    return core, fake, tmp_path


def test_report_goes_to_the_team_log_on_github_not_this_machine(shared):
    core, fake, tmp = shared
    out = core.report_use("claim-denial-decoder", "did_not_work", "synthetic test", "Ops team B")
    assert out["recorded"] and out["shared_with_team"]
    usage = [p for p in fake.files if p.startswith("usage/claim-denial-decoder/")]
    assert len(usage) == 1 and "-reported-did_not_work-" in usage[0]
    assert fake.last_tree["base_tree"].startswith("t-")  # adds to what's there, never replaces it
    assert json.loads(fake.files[usage[0]])["operator"] == "Ops team B"
    assert "claim-denial-decoder" in fake.files["LEADERBOARD.md"] and "| 0 | 0 | 1 | -1 |" in fake.files["LEADERBOARD.md"]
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
    assert "| 0 | 2 | 0 | 0 | 2 |" in fake.files["LEADERBOARD.md"]  # page rebuilt after the race


def test_a_report_that_cant_reach_github_says_so(shared, monkeypatch):
    core, fake, tmp = shared
    def broken(*a, **k):
        return 403, {"message": "Resource not accessible"}
    fake_gh = G.GitHub("test-token", transport=broken)
    monkeypatch.setattr(core, "usage_store", lambda: (fake_gh, "F-takehome-POC", "workflow_cards", "main"))
    out = core.report_use("prior-auth-letter", "worked", "synthetic test")
    assert out["recorded"] is False and "didn't reach the team's log" in out["error"]


def test_republishing_the_server_keeps_the_usage_log():
    fake = SharedLog()
    fake.files = {"usage/prior-auth-letter/20261217T144812Z-served-111111.json": "{}", "README.md": "old"}
    G.GitHub("test-token", transport=fake).commit_tree("F-takehome-POC", "workflow_cards", "main", {"README.md": b"new"},
                                                       "msg", keep_prefix="usage/")
    assert {"README.md", "usage/prior-auth-letter/20261217T144812Z-served-111111.json"} <= {e["path"] for e in fake.last_tree["tree"]}
