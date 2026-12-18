"""Command line for authors and for the demo.

  workflow-cards doctor                                         check the token and the registry repo
  workflow-cards publish path/to/my-workflow                    open a pull request that adds it to the registry
  workflow-cards publish path/to/my-workflow --dry-run          build the registry folder locally, touch nothing
  workflow-cards install <workflow-id>                          put a workflow where Claude can use it, no git
  workflow-cards leaderboard [--write]                          print both rankings (--write regenerates the pages)

A source folder holds workflow-card.yaml, the payload folder the card names (unless payload.repo links to the
payload's own repo), and the examples the card lists. The folders already in workflows/ are valid sources too.
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import sys
import tempfile
from pathlib import Path


def _stage_from_folder(core, src: Path) -> dict:
    card_text = (src / core.CARD_FILE).read_text()
    card = core.load_card_text(card_text)
    examples = []
    for ex in card.get("examples", []):
        item = {}
        for key in ("input", "output"):
            rel = ex.get(key)
            if rel and (src / rel).is_file():
                item[key + "_path"], item[key + "_text"] = rel, (src / rel).read_text()
        examples.append(item)
    path = card["payload"].get("path")
    return core.stage(card_text, str(src / path.rstrip("/")) if path else "", examples)


def cmd_publish(args) -> int:
    src = Path(args.folder).expanduser().resolve()
    if not (src / "workflow-card.yaml").exists():
        print(f"No workflow-card.yaml in {src}", file=sys.stderr)
        return 2
    if args.dry_run:
        # Build in a scratch registry so a dry run never changes the real one.
        scratch = Path(tempfile.mkdtemp(prefix="workflow-cards-dry-run-"))
        from . import core as _c
        shutil.copytree(_c.home(), scratch / "registry")
        os.environ["WORKFLOW_CARDS_HOME"] = str(scratch / "registry")
        os.environ["WORKFLOW_CARDS_STAGING"] = str(scratch / "repos")
        os.environ["WORKFLOW_CARDS_NO_LOG"] = "1"
        os.environ["WORKFLOW_CARDS_USAGE"] = "local"
    from . import core
    staged = _stage_from_folder(core, src)
    print(f"Staged {src.name}: {'ok' if staged['ok'] else 'problems'}")
    for r in staged["examples_as_tests"]:
        print(f"  example {r.get('example', r.get('name', '?'))}: {r['result']}")
    if not staged["ok"]:
        print(json.dumps({k: staged[k] for k in ("errors", "possible_secrets_or_identifiers")}, indent=2))
        return 1
    result = core.publish(core.load_card_text((src / core.CARD_FILE).read_text())["id"],
                          backend="local" if args.dry_run else "github")
    if not result["ok"]:
        print("Publish failed: " + result["error"], file=sys.stderr)
        return 1
    if args.dry_run:
        n = sum(1 for p in Path(result["folder"]).rglob("*") if p.is_file())
        print(f"Dry run: the pull request would add these {n} files as workflows/{result['workflow']}/ -> {result['folder']}")
    elif result["action"] == "unchanged":
        print(result["note"])
    else:
        kind = "new workflow" if result["new_workflow"] else "update"
        print(f"Opened pull request #{result['number']} ({kind}, {result['files_changed']} files): {result['pull_request']}")
        print("Merging it publishes the workflow for everyone.")
    return 0


def cmd_doctor(args) -> int:
    from . import github as G
    from . import core
    cfg = G.config()
    print(f"Config file: {G.CONFIG_PATH} ({'found' if G.CONFIG_PATH.exists() else 'not found'})")
    src = ("WORKFLOW_CARDS_GITHUB_TOKEN" if os.environ.get("WORKFLOW_CARDS_GITHUB_TOKEN") else
           "GITHUB_TOKEN" if os.environ.get("GITHUB_TOKEN") else "config file" if cfg.get("token") else "")
    print(f"Token: {'set, from ' + src if src else 'MISSING'}")
    print(f"Owner: {cfg.get('owner') or 'MISSING'}")
    if not cfg.get("token") or not cfg.get("owner"):
        print("Set WORKFLOW_CARDS_GITHUB_TOKEN and WORKFLOW_CARDS_GITHUB_OWNER, or fill in the config file. See README > Setup.")
        return 1
    owner, repo, branch = core.registry_location()
    try:
        gh = G.GitHub(cfg["token"], cfg["api"])
        info = gh.get_repo(owner, repo)
        if not info:
            print(f"Registry: can't see {owner}/{repo}. Give the token access to that repo.")
            return 1
        tree = gh.list_tree(owner, repo, branch, "")
    except G.GitHubError as e:
        print(f"Problem: {e}")
        return 1
    workflows = sorted({p.split("/")[1] for p in tree if p.startswith("workflows/") and p.endswith("/" + core.CARD_FILE)})
    usage = [p for p in tree if p.startswith("usage/")]
    print(f"Registry: {owner}/{repo} ({'private' if info.get('private') else 'public'}), branch {branch}")
    print(f"Workflows on {branch}: {', '.join(workflows) or 'none yet'}")
    print(f"Team usage log: {len(usage)} events so far")
    print("Reading works. Publishing also needs Pull requests: Read and write, and reports need Contents: Read and write;")
    print("GitHub only shows those when they're used, so the first publish is the real test.")
    return 0


def cmd_install(args) -> int:
    from . import core
    try:
        out = core.install(args.workflow_id)
    except KeyError as e:
        print(str(e).strip("'\""), file=sys.stderr)
        return 2
    if not out["ok"]:
        print(out["error"], file=sys.stderr)
        return 1
    print(f"Installed {out['name']} ({out['kind']}, {out['files']} files, from {out['source']}) -> {out['installed_to']}")
    if out.get("upload_zip"):
        print(f"For Claude Desktop or claude.ai, upload {out['upload_zip']}")
    return 0


def cmd_leaderboard(args) -> int:
    from . import core
    print("From the team's log on GitHub" if core.usage_store() else "From this machine's log (no GitHub token set up)")
    rows = core.leaderboard()
    print("\nMost pulled")
    for i, r in enumerate(core.most_pulled(rows), 1):
        print(f"{i}. {r['id']}  pulls {r['pulls']}  (installs {r['installed']}, card reads {r['served']})")
    print("\nBest feedback")
    for i, r in enumerate(rows, 1):
        print(f"{i}. {r['id']}  score {r['score']:g}  people {r['worked']}/{r['partly']}/{r['did_not_work']}  "
              f"Claude {r['claude_worked']}/{r['claude_partly']}/{r['claude_did_not_work']}  (worked/partly/didn't)")
    if args.write:
        for path in core.write_leaderboard():
            print(f"Wrote {path}")
    return 0


def main(argv=None) -> int:
    p = argparse.ArgumentParser(prog="workflow-cards")
    sub = p.add_subparsers(dest="cmd", required=True)
    pub = sub.add_parser("publish", help="open a pull request that adds or updates a workflow in the registry")
    pub.add_argument("folder")
    pub.add_argument("--dry-run", action="store_true", help="build the registry folder locally and touch nothing on GitHub")
    pub.set_defaults(func=cmd_publish)
    sub.add_parser("doctor", help="check the token and the registry repo").set_defaults(func=cmd_doctor)
    ins = sub.add_parser("install", help="put a workflow where Claude can use it, straight from the registry")
    ins.add_argument("workflow_id")
    ins.set_defaults(func=cmd_install)
    lb = sub.add_parser("leaderboard", help="print the ranking")
    lb.add_argument("--write", action="store_true", help="also regenerate LEADERBOARD.md and leaderboard.html")
    lb.set_defaults(func=cmd_leaderboard)
    args = p.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
