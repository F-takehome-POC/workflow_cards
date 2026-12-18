"""Talk to the team's registry repo through the GitHub REST API.

No git binary and no gh CLI: one token, plain HTTPS, so publish behaves the same on any machine (or a host).
The token comes from the environment or ~/.workflow-cards/config.json, never from the conversation.

Token: a fine-grained personal access token whose resource owner is the organization, limited to the
workflow_cards repo, with Repository permissions -> Contents: Read and write
(Metadata: Read is added for you), and nothing else. It never creates repos, so it needs no Administration permission.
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
        "api": os.environ.get("WORKFLOW_CARDS_GITHUB_API"),
    }
    cfg.update({k: v for k, v in env.items() if v})
    cfg.setdefault("api", "https://api.github.com")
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
            403: "The token can't do this. It needs Contents read/write on the registry repo, "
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

    def read_file(self, owner: str, name: str, path: str) -> str | None:
        try:
            d = self.req("GET", f"/repos/{owner}/{name}/contents/{path}")
        except GitHubError:
            return None
        return base64.b64decode(d.get("content", "")).decode(errors="ignore")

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

    def read_blob_bytes(self, owner: str, name: str, sha: str) -> bytes:
        d = self.req("GET", f"/repos/{owner}/{name}/git/blobs/{sha}")
        return base64.b64decode(d.get("content", ""))

    def read_blob(self, owner: str, name: str, sha: str) -> str:
        return self.read_blob_bytes(owner, name, sha).decode(errors="ignore")


def git_blob_sha(content: bytes) -> str:
    """The sha git gives a file with these bytes, so unchanged files are skipped without uploading them."""
    import hashlib
    return hashlib.sha1(b"blob %d\0" % len(content) + content).hexdigest()


def collect_files(folder: Path) -> dict[str, bytes]:
    out = {}
    for p in sorted(folder.rglob("*")):
        parts = p.relative_to(folder).parts
        if p.is_file() and not (set(parts) & SKIP) and not any(x.endswith(".egg-info") for x in parts) and p.suffix != ".pyc":
            out[p.relative_to(folder).as_posix()] = p.read_bytes()
    return out


def save_workflow(folder: Path, wid: str, title: str, body: str, owner: str, repo: str, branch: str,
                  gh: GitHub, tries: int = 5) -> dict:
    """Save workflows/<wid>/ = the contents of `folder` straight onto `branch`, live at once.

    One commit: files in the folder are added or replaced, files under workflows/<wid>/ that the folder no longer
    has are removed, and nothing outside that folder changes. If someone else committed first, it starts again
    from the new tip. If the branch already holds exactly this, nothing is written."""
    prefix = f"workflows/{wid}/"
    api = f"/repos/{owner}/{repo}"
    after = f"https://github.com/{owner}/{repo}/tree/{branch}/{prefix.rstrip('/')}"
    files = collect_files(folder)
    last = None
    for attempt in range(tries):
        parent = gh.req("GET", f"{api}/git/ref/heads/{branch}")["object"]["sha"]
        base_tree = gh.req("GET", f"{api}/git/commits/{parent}")["tree"]["sha"]
        existing = gh.list_tree(owner, repo, parent, prefix)
        entries = []
        for rel, content in sorted(files.items()):
            if existing.get(prefix + rel) == git_blob_sha(content):
                continue  # the library already has this exact file
            blob = gh.req("POST", f"{api}/git/blobs", {"content": base64.b64encode(content).decode(), "encoding": "base64"})
            entries.append({"path": prefix + rel, "mode": "100644", "type": "blob", "sha": blob["sha"]})
        for path in sorted(existing):
            if path[len(prefix):] not in files:
                entries.append({"path": path, "mode": "100644", "type": "blob", "sha": None})  # removed from the folder
        if not entries:
            return {"action": "unchanged", "folder": after, "note": f"{owner}/{repo} already has exactly this version of {wid}."}
        is_new = not existing
        tree = gh.req("POST", f"{api}/git/trees", {"base_tree": base_tree, "tree": entries})
        message = f"{'Add' if is_new else 'Update'} workflow: {title}\n\n{body}"
        commit = gh.req("POST", f"{api}/git/commits", {"message": message, "tree": tree["sha"], "parents": [parent]})
        try:
            gh.req("PATCH", f"{api}/git/refs/heads/{branch}", {"sha": commit["sha"], "force": False})
            return {"action": "saved", "commit": commit["sha"], "new_workflow": is_new, "files_changed": len(entries), "folder": after}
        except GitHubError as e:  # someone else committed in between: start again from the new tip
            if "GitHub 422" not in str(e) and "GitHub 409" not in str(e):
                raise
            last = e
            time.sleep(0.5 * (attempt + 1))
    raise GitHubError(f"Couldn't save {wid} to {owner}/{repo} after {tries} tries: {last}")