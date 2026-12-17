"""Create and update workflow repos through the GitHub REST API.

No git binary and no gh CLI: one token, plain HTTPS, so publish behaves the same on any machine.
The token comes from the environment or ~/.workflow-cards/config.json, never from the conversation.

Token: a fine-grained personal access token whose resource owner is the organization, with
  Repository permissions -> Administration: Read and write, Contents: Read and write, Metadata: Read.
(A classic token with the `repo` scope also works.)
"""
from __future__ import annotations

import base64
import json
import os
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Callable

CONFIG_PATH = Path(os.environ.get("WORKFLOW_CARDS_CONFIG", Path.home() / ".workflow-cards" / "config.json"))
SKIP = {".git", "__pycache__", ".DS_Store", "node_modules", ".venv", "venv", ".pytest_cache", "build", "dist"}


class GitHubError(Exception):
    pass


def config() -> dict:
    """Settings, environment first, then the config file."""
    cfg: dict = {}
    if CONFIG_PATH.exists():
        cfg.update(json.loads(CONFIG_PATH.read_text()))
    env = {
        "token": os.environ.get("WORKFLOW_CARDS_GITHUB_TOKEN") or os.environ.get("GITHUB_TOKEN"),
        "owner": os.environ.get("WORKFLOW_CARDS_GITHUB_OWNER"),
        "visibility": os.environ.get("WORKFLOW_CARDS_VISIBILITY"),
        "api": os.environ.get("WORKFLOW_CARDS_GITHUB_API"),
    }
    cfg.update({k: v for k, v in env.items() if v})
    cfg.setdefault("api", "https://api.github.com")
    cfg.setdefault("visibility", "private")
    return cfg


class GitHub:
    def __init__(self, token: str, api: str = "https://api.github.com",
                 transport: Callable[[str, str, dict | None, dict], tuple[int, dict]] | None = None):
        if not token:
            raise GitHubError("No GitHub token. Set WORKFLOW_CARDS_GITHUB_TOKEN or put \"token\" in ~/.workflow-cards/config.json.")
        self.token, self.api = token, api.rstrip("/")
        self.transport = transport or self._http

    # -------------------------------------------------------------- http
    def _http(self, method: str, url: str, body: dict | None, headers: dict) -> tuple[int, dict]:
        data = json.dumps(body).encode() if body is not None else None
        req = urllib.request.Request(url, data=data, method=method, headers=headers)
        try:
            with urllib.request.urlopen(req, timeout=30) as r:
                raw = r.read()
                return r.status, (json.loads(raw) if raw else {})
        except urllib.error.HTTPError as e:
            raw = e.read()
            try:
                return e.code, json.loads(raw) if raw else {}
            except json.JSONDecodeError:
                return e.code, {"message": raw.decode(errors="ignore")[:300]}

    def req(self, method: str, path: str, body: dict | None = None, ok=(200, 201)) -> dict:
        headers = {"Authorization": f"Bearer {self.token}", "Accept": "application/vnd.github+json",
                   "X-GitHub-Api-Version": "2022-11-28", "User-Agent": "workflow-cards"}
        status, data = self.transport(method, self.api + path, body, headers)
        if status not in ok:
            raise GitHubError(self._explain(status, path, data))
        return data

    @staticmethod
    def _explain(status: int, path: str, data: dict) -> str:
        msg = data.get("message", "")
        hint = {
            401: "The token is invalid or expired.",
            403: "The token can't do this. It needs Administration and Contents read/write on the organization's repositories, "
                 "and the organization may need to approve the token (Organization settings > Personal access tokens > Pending requests).",
            404: "Not found, or the token can't see it. Check the organization name and that the token's resource owner is that organization.",
            422: "GitHub rejected the request.",
        }.get(status, "")
        return f"GitHub {status} on {path}: {msg}. {hint}".strip()

    # -------------------------------------------------------------- calls
    def whoami(self) -> dict:
        return self.req("GET", "/user")

    def owner_type(self, owner: str) -> str:
        return self.req("GET", f"/users/{owner}").get("type", "User")

    def get_repo(self, owner: str, name: str) -> dict | None:
        try:
            return self.req("GET", f"/repos/{owner}/{name}")
        except GitHubError as e:
            if "GitHub 404" in str(e):
                return None
            raise

    def create_repo(self, owner: str, name: str, description: str, private: bool) -> dict:
        body = {"name": name, "description": description[:350], "private": private, "auto_init": True,
                "has_wiki": False, "has_projects": False}
        if self.owner_type(owner) == "Organization":
            return self.req("POST", f"/orgs/{owner}/repos", body)
        if self.whoami()["login"].lower() != owner.lower():
            raise GitHubError(f"The token belongs to another account and can't create repos for user {owner}.")
        return self.req("POST", "/user/repos", body)

    def read_file(self, owner: str, name: str, path: str) -> str | None:
        try:
            d = self.req("GET", f"/repos/{owner}/{name}/contents/{path}")
        except GitHubError:
            return None
        return base64.b64decode(d.get("content", "")).decode(errors="ignore")

    def root_names(self, owner: str, name: str) -> list[str]:
        """File names at the top of the default branch ([] if empty or unreadable)."""
        try:
            d = self.req("GET", f"/repos/{owner}/{name}/contents")
        except GitHubError:
            return []
        return [x.get("name", "") for x in d] if isinstance(d, list) else []

    def list_tree(self, owner: str, name: str, branch: str = "main", prefix: str = "") -> dict[str, str]:
        """Every file under `prefix` on the branch, path -> blob sha, in one call ({} if the repo or branch is empty)."""
        try:
            d = self.req("GET", f"/repos/{owner}/{name}/git/trees/{branch}?recursive=1")
        except GitHubError as e:
            if "GitHub 404" in str(e) or "GitHub 409" in str(e):
                return {}
            raise
        return {t["path"]: t["sha"] for t in d.get("tree", []) if t.get("type") == "blob" and t["path"].startswith(prefix)}

    def add_files(self, owner: str, name: str, build: Callable[[], dict[str, bytes]], message: str,
                  branch: str = "main", tries: int = 5) -> str:
        """Add or replace a few files on top of the branch in one commit, leaving everything else as it is.

        `build` is called on every attempt, so files that depend on what's already there (the leaderboard
        pages) are worked out again if someone else committed first and the branch moved."""
        base = f"/repos/{owner}/{name}"
        last = None
        for attempt in range(tries):
            parent = self.req("GET", f"{base}/git/ref/heads/{branch}")["object"]["sha"]
            base_tree = self.req("GET", f"{base}/git/commits/{parent}")["tree"]["sha"]
            entries = []
            for path, content in sorted(build().items()):
                blob = self.req("POST", f"{base}/git/blobs", {"content": base64.b64encode(content).decode(), "encoding": "base64"})
                entries.append({"path": path, "mode": "100644", "type": "blob", "sha": blob["sha"]})
            tree = self.req("POST", f"{base}/git/trees", {"base_tree": base_tree, "tree": entries})
            commit = self.req("POST", f"{base}/git/commits", {"message": message, "tree": tree["sha"], "parents": [parent]})
            try:
                self.req("PATCH", f"{base}/git/refs/heads/{branch}", {"sha": commit["sha"], "force": False})
                return commit["sha"]
            except GitHubError as e:  # someone else committed in between: start again from the new tip
                if "GitHub 422" not in str(e) and "GitHub 409" not in str(e):
                    raise
                last = e
                time.sleep(0.5 * (attempt + 1))
        raise GitHubError(f"Couldn't add to {owner}/{name} after {tries} tries: {last}")

    def commit_tree(self, owner: str, name: str, branch: str, files: dict[str, bytes], message: str,
                    keep_prefix: str = "") -> str:
        """Replace the whole branch contents with `files` in one commit. Returns the commit sha.
        Files already on the branch under `keep_prefix` (the shared usage log) are kept as they are."""
        base = f"/repos/{owner}/{name}"
        ref = None
        for _ in range(10):  # a brand-new repo's first commit can take a moment to appear
            try:
                ref = self.req("GET", f"{base}/git/ref/heads/{branch}")
                break
            except GitHubError:
                time.sleep(1)
        if ref is None:
            raise GitHubError(f"Branch {branch} never appeared in {owner}/{name}.")
        parent = ref["object"]["sha"]
        entries = []
        if keep_prefix:
            for path, sha in sorted(self.list_tree(owner, name, branch, keep_prefix).items()):
                if path not in files:
                    entries.append({"path": path, "mode": "100644", "type": "blob", "sha": sha})
        for path, content in sorted(files.items()):
            blob = self.req("POST", f"{base}/git/blobs", {"content": base64.b64encode(content).decode(), "encoding": "base64"})
            entries.append({"path": path, "mode": "100644", "type": "blob", "sha": blob["sha"]})
        tree = self.req("POST", f"{base}/git/trees", {"tree": entries})
        commit = self.req("POST", f"{base}/git/commits", {"message": message, "tree": tree["sha"], "parents": [parent]})
        self.req("PATCH", f"{base}/git/refs/heads/{branch}", {"sha": commit["sha"], "force": False})
        return commit["sha"]


def collect_files(folder: Path) -> dict[str, bytes]:
    out = {}
    for p in sorted(folder.rglob("*")):
        parts = p.relative_to(folder).parts
        if p.is_file() and not (set(parts) & SKIP) and not any(x.endswith(".egg-info") for x in parts) and p.suffix != ".pyc":
            out[p.relative_to(folder).as_posix()] = p.read_bytes()
    return out


def publish_folder(folder: Path, card: dict, owner: str, visibility: str, gh: GitHub) -> dict:
    """Create <owner>/<card id> (or update it if it already holds this workflow) and push the folder."""
    name = card["id"]
    existing = gh.get_repo(owner, name)
    if existing:
        remote_card = gh.read_file(owner, name, "workflow-card.yaml") or ""
        if f"id: {name}" in remote_card:
            action = "updated"
        elif not remote_card and set(gh.root_names(owner, name)) <= {"README.md"} \
                and (existing.get("description") or "") == card["summary"][:350]:
            # An earlier publish created the repo but stopped before its first commit: finish that publish.
            action = "created"
        else:
            raise GitHubError(f"{owner}/{name} already exists and isn't this workflow. Pick another id.")
        repo = existing
    else:
        repo = gh.create_repo(owner, name, card["summary"], private=(visibility != "public"))
        action = "created"
    sha = gh.commit_tree(owner, name, repo.get("default_branch", "main"), collect_files(folder),
                         f"Publish workflow: {card['name']}")
    return {"action": action, "repo": repo["html_url"], "commit": sha, "visibility": "private" if repo.get("private") else "public"}


def publish_self(folder: Path, owner: str, visibility: str, gh: GitHub, name: str = "workflow_cards") -> dict:
    """Put this server's own code in <owner>/workflow_cards, so the library's home repo is made the same way as
    every workflow repo: by the server, with the org's token, no clicking."""
    existing = gh.get_repo(owner, name)
    if existing:
        remote = gh.read_file(owner, name, "pyproject.toml") or ""
        if 'name = "workflow-cards"' not in remote:
            raise GitHubError(f"{owner}/{name} already exists and isn't the workflow-cards server.")
        action, repo = "updated", existing
    else:
        repo = gh.create_repo(owner, name, "Share AI workflows with teammates who didn't write them: a card beside any payload, "
                              "plus an MCP server that checks fit, checks inputs and grades output.",
                              private=(visibility != "public"))
        action = "created"
    sha = gh.commit_tree(owner, name, repo.get("default_branch", "main"), collect_files(folder),
                         "Publish the workflow-cards server", keep_prefix="usage/")
    return {"action": action, "repo": repo["html_url"], "commit": sha, "visibility": "private" if repo.get("private") else "public"}
