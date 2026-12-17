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
