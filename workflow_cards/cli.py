"""Command line for authors and for the demo.

  workflow-cards doctor                         check the token and the organization
  workflow-cards publish workflows/prior-auth-letter            create the repo on GitHub
  workflow-cards publish workflows/prior-auth-letter --dry-run  build it locally, touch nothing
  workflow-cards publish-self                   create the library's own repo (workflow_cards) in the organization
  workflow-cards leaderboard [--write]          print the ranking (--write regenerates the pages)

A source folder holds workflow-card.yaml, the payload folder the card names, and the examples the card lists.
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
    return core.stage(card_text, str(src / card["payload"]["path"].rstrip("/")), examples)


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
                          visibility=args.visibility or "", backend="local" if args.dry_run else "github",
                          owner=args.owner or "")
    if not result["ok"]:
        print("Publish failed: " + result["error"], file=sys.stderr)
        return 1
    if args.dry_run:
        print(f"Dry run: the repo would hold everything in {result['folder']}")
    else:
        print(f"{result['action'].capitalize()} {result['repo']} ({result['visibility']}), commit {result['commit'][:7]}")
    return 0


def cmd_doctor(args) -> int:
    from . import github as G
    cfg = G.config()
    print(f"Config file: {G.CONFIG_PATH} ({'found' if G.CONFIG_PATH.exists() else 'not found'})")
    src = ("WORKFLOW_CARDS_GITHUB_TOKEN" if os.environ.get("WORKFLOW_CARDS_GITHUB_TOKEN") else
           "GITHUB_TOKEN" if os.environ.get("GITHUB_TOKEN") else "config file" if cfg.get("token") else "")
    print(f"Token: {'set, from ' + src if src else 'MISSING'}")
    print(f"Owner: {cfg.get('owner') or 'MISSING'}   Visibility: {cfg['visibility']}")
    if not cfg.get("token") or not cfg.get("owner"):
        print("Set WORKFLOW_CARDS_GITHUB_TOKEN and WORKFLOW_CARDS_GITHUB_OWNER, or fill in the config file. See README > Setup.")
        return 1
    try:
        gh = G.GitHub(cfg["token"], cfg["api"])
        kind = gh.owner_type(cfg["owner"])
        print(f"GitHub sees {cfg['owner']} as: {kind}")
        if kind == "Organization":
            repos = gh.req("GET", f"/orgs/{cfg['owner']}/repos?per_page=100")
            print(f"Repos the token can see in {cfg['owner']}: {', '.join(r['name'] for r in repos) or 'none yet'}")
    except G.GitHubError as e:
        print(f"Problem: {e}")
        return 1
    usage_repo = cfg.get("usage_repo", "workflow_cards")
    try:
        n = len(gh.list_tree(cfg["owner"], usage_repo, cfg.get("usage_branch", "main"), "usage/"))
        print(f"Team usage log: {cfg['owner']}/{usage_repo}/usage ({n} events so far)")
    except G.GitHubError as e:
        print(f"Team usage log: can't read {cfg['owner']}/{usage_repo} ({e}). The token needs Contents read/write on it.")
        return 1
    print("Ready to publish.")
    return 0


def cmd_publish_self(args) -> int:
    from . import github as G
    root = Path(__file__).resolve().parents[1]
    cfg = G.config()
    owner, visibility = args.owner or cfg.get("owner", ""), args.visibility or cfg["visibility"]
    files = G.collect_files(root)
    if args.dry_run:
        print(f"Dry run: would put {len(files)} files from {root} in {owner or '<owner>'}/workflow_cards ({visibility}).")
        return 0
    if not owner:
        print("No GitHub owner. Set WORKFLOW_CARDS_GITHUB_OWNER. See README > Setup.", file=sys.stderr)
        return 1
    try:
        out = G.publish_self(root, owner, visibility, G.GitHub(cfg.get("token", ""), cfg["api"]))
    except G.GitHubError as e:
        print(f"Publish failed: {e}", file=sys.stderr)
        return 1
    print(f"{out['action'].capitalize()} {out['repo']} ({out['visibility']}), commit {out['commit'][:7]}")
    return 0


def cmd_leaderboard(args) -> int:
    from . import core
    print("From the team's log on GitHub" if core.usage_store() else "From this machine's log (no GitHub token set up)")
    for i, row in enumerate(core.leaderboard(), 1):
        print(f"{i}. {row['id']}  score {row['score']:g}  served {row['served']}  reports {row['reports']}")
    if args.write:
        for path in core.write_leaderboard():
            print(f"Wrote {path}")
    return 0


def main(argv=None) -> int:
    p = argparse.ArgumentParser(prog="workflow-cards")
    sub = p.add_subparsers(dest="cmd", required=True)
    pub = sub.add_parser("publish", help="create or update a workflow's repo from a source folder")
    pub.add_argument("folder")
    pub.add_argument("--dry-run", action="store_true", help="build the repo locally and touch nothing on GitHub")
    pub.add_argument("--visibility", choices=["public", "private"])
    pub.add_argument("--owner", help="GitHub organization (default: from config)")
    pub.set_defaults(func=cmd_publish)
    me = sub.add_parser("publish-self", help="create or update the library's own workflow_cards repo")
    me.add_argument("--dry-run", action="store_true")
    me.add_argument("--visibility", choices=["public", "private"])
    me.add_argument("--owner")
    me.set_defaults(func=cmd_publish_self)
    sub.add_parser("doctor", help="check the token and organization").set_defaults(func=cmd_doctor)
    lb = sub.add_parser("leaderboard", help="print the ranking")
    lb.add_argument("--write", action="store_true", help="also regenerate LEADERBOARD.md and leaderboard.html")
    lb.set_defaults(func=cmd_leaderboard)
    args = p.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
