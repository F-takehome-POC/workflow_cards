"""Workflow cards: the logic behind the MCP tools.

Kept separate from the MCP wiring so it can be tested, scripted, or put behind a
different interface (Slack bot, internal web page) without change.
"""
from __future__ import annotations

import json
import math
import os
import re
import shutil
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import yaml

from . import checks as C

ROOT = Path(__file__).resolve().parent.parent
SPEC = ROOT / "spec" / "workflow-card.schema.json"
CARD_FILE = "workflow-card.yaml"


def home() -> Path:
    """Where the registry lives. Defaults to the repo's own registry/ folder."""
    return Path(os.environ.get("WORKFLOW_CARDS_HOME", ROOT / "registry"))


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


# ================================================================ cards

def load_card_text(text: str) -> dict:
    card = yaml.safe_load(text)
    if not isinstance(card, dict):
        raise ValueError("Card must be a YAML mapping.")
    return card


def validate_card(card: dict) -> list[str]:
    errors: list[str] = []
    try:
        import jsonschema  # optional
        schema = json.loads(SPEC.read_text())
        v = jsonschema.Draft202012Validator(schema)
        for e in sorted(v.iter_errors(card), key=lambda e: list(e.path)):
            where = "/".join(str(p) for p in e.path) or "(card)"
            errors.append(f"{where}: {e.message}")
    except ImportError:
        schema = json.loads(SPEC.read_text())
        for key in schema["required"]:
            if key not in card:
                errors.append(f"(card): '{key}' is a required property")
    ids = [i.get("id") for i in card.get("inputs", [])]
    dupes = [i for i, n in Counter(ids).items() if n > 1]
    if dupes:
        errors.append(f"inputs: duplicate ids {dupes}")
    return errors


# ================================================================ the registry: one repo, a folder per workflow
#
# Every shared workflow is a folder in the organization's workflow_cards repo: workflows/<id>/ holds the card,
# the generated README, the payload (or a link to the payload's own repo) and the examples. Search, check_case,
# grading and the leaderboard all read that one place. With a GitHub token set up they read the repo's main
# branch, so a workflow is live for everyone the moment its pull request is merged; without one they read this
# checkout's workflows/ folder.

WORKFLOWS_DIR = "workflows/"
_cards_cache: dict = {"at": 0.0, "cards": None}


def workflows_root() -> Path:
    """This checkout's workflows/ folder, or a scratch registry's own folder when WORKFLOW_CARDS_HOME points elsewhere."""
    if os.environ.get("WORKFLOW_CARDS_WORKFLOWS"):
        return Path(os.environ["WORKFLOW_CARDS_WORKFLOWS"])
    if home().resolve() == (ROOT / "registry").resolve():
        return ROOT / "workflows"
    return home() / "workflows"


def registry_location() -> tuple[str, str, str]:
    """(owner, repo, branch) of the shared registry."""
    from . import github as G
    cfg = G.config()
    return (cfg.get("owner") or "F-takehome-POC", cfg.get("registry_repo") or cfg.get("usage_repo") or "workflow_cards",
            cfg.get("registry_branch") or "main")


def folder_url(wid: str) -> str:
    owner, repo, branch = registry_location()
    return f"https://github.com/{owner}/{repo}/tree/{branch}/{WORKFLOWS_DIR}{wid}"


def _local_cards() -> dict[str, dict]:
    cards: dict[str, dict] = {}
    roots = [ROOT / "workflows"]
    if workflows_root().resolve() != (ROOT / "workflows").resolve():
        roots.append(workflows_root())  # a scratch registry adds to (and can override) the checkout's workflows
    for root in roots:
        for f in sorted(root.glob(f"*/{CARD_FILE}")) if root.exists() else []:
            card = load_card_text(f.read_text())
            cards[card.get("id", f.parent.name)] = card
    return cards


def _remote_cards(store) -> dict[str, dict]:
    import time
    if _cards_cache["cards"] is not None and time.time() - _cards_cache["at"] < 60:
        return _cards_cache["cards"]
    gh, owner, repo, branch = store
    cards = {}
    for path, sha in gh.list_tree(owner, repo, branch, WORKFLOWS_DIR).items():
        parts = path.split("/")
        if len(parts) == 3 and parts[2] == CARD_FILE:
            card = load_card_text(gh.read_blob(owner, repo, sha))
            cards[card.get("id", parts[1])] = card
    _cards_cache.update(at=time.time(), cards=cards)
    return cards


def all_cards() -> dict[str, dict]:
    """Every workflow in the registry: the repo's main branch when GitHub is set up, plus this checkout's folder."""
    cards = _local_cards()
    store = usage_store()
    if store:
        from .github import GitHubError
        try:
            cards.update(_remote_cards(store))
        except GitHubError:
            pass  # can't reach GitHub right now: this checkout's copy still works
    return cards


def load_index() -> dict:
    out = {}
    for wid, card in sorted(all_cards().items()):
        out[wid] = {
            "name": card["name"], "summary": card["summary"], "repo": folder_url(wid),
            "payload_repo": card["payload"].get("repo"), "payload_type": card["payload"]["type"],
            "owner": card["owner"].get("name"), "status": card.get("status", "draft"),
        }
    return {"workflows": out}


def get_card(wid: str) -> dict:
    cards = all_cards()
    if wid not in cards:
        raise KeyError(f"No workflow '{wid}'. Known: {', '.join(sorted(cards)) or 'none'}")
    return cards[wid]


# ================================================================ search (BM25 over cards)

def _tokens(text: str) -> list[str]:
    stop = {"the", "a", "an", "and", "or", "to", "of", "for", "in", "on", "is", "it", "this", "that", "with", "be", "when", "use", "you", "your", "are", "as", "by", "at", "from", "not", "i", "my", "we"}
    return [t for t in re.findall(r"[a-z0-9]+", text.lower()) if t not in stop and len(t) > 1]


def _card_doc(card: dict) -> str:
    parts = [card["name"], card["name"], card["summary"], " ".join(card.get("tags", [])) * 2]
    parts += [c["text"] for c in card.get("use_when", [])]
    parts += [i["label"] for i in card.get("inputs", [])]
    parts += [card["output"]["description"]]
    return " ".join(parts)


def search(query: str, limit: int = 5) -> list[dict]:
    idx = load_index()["workflows"]
    docs = {}
    for wid in idx:
        try:
            docs[wid] = _tokens(_card_doc(get_card(wid)))
        except KeyError:
            continue
    if not docs:
        return []
    q = _tokens(query)
    n = len(docs)
    avg = sum(len(d) for d in docs.values()) / n
    df = Counter(t for d in docs.values() for t in set(d))
    usage = usage_stats()
    results = []
    for wid, toks in docs.items():
        tf = Counter(toks)
        score, hits = 0.0, []
        for t in q:
            if t not in tf:
                continue
            idf = math.log(1 + (n - df[t] + 0.5) / (df[t] + 0.5))
            score += idf * tf[t] * 2.2 / (tf[t] + 1.2 * (0.25 + 0.75 * len(toks) / avg))
            hits.append(t)
        if score > 0:
            u = usage.get(wid, {})
            results.append({
                "id": wid,
                "name": idx[wid]["name"],
                "summary": idx[wid]["summary"],
                "repo": idx[wid]["repo"],
                "status": idx[wid]["status"],
                "matched_terms": sorted(set(hits)),
                "relevance": round(score, 2),
                "track_record": f"{u.get('worked', 0)} worked, {u.get('partly', 0)} partly, {u.get('did_not_work', 0)} didn't, of {u.get('served', 0)} uses",
            })
    results.sort(key=lambda r: -r["relevance"])
    return results[:limit]


# ================================================================ teammate side

def check_case(wid: str, inputs: dict, case_notes: str = "") -> dict:
    """Before running: does this case fit, and are the inputs complete and consistent?"""
    card = get_card(wid)
    findings: list[dict] = []

    # 1. deterministic fit rules
    for rule in card.get("fit_rules", []):
        findings += [dict(f, stage="fit") for f in C.run_input_check(rule, inputs)]

    # 2. do-not-use signals in the notes
    notes_low = (case_notes or "").lower() + " " + " ".join(C.all_strings(inputs)).lower()
    fit_questions = []
    for crit in card["do_not_use_when"]:
        hit = [s for s in crit.get("signals", []) if re.search(r"\b" + re.escape(s.lower()) + r"\b", notes_low)]
        if hit:
            findings.append(C.finding("fit_warning", "do_not_use_when", f"Case mentions {hit}, which suggests: \"{crit['text']}\"", "block" if crit.get("hard") else "warn", stage="fit"))
        if crit.get("ask"):
            fit_questions.append({"criterion": crit["text"], "ask": crit["ask"], "signal_found": bool(hit)})
    for crit in card["use_when"]:
        if crit.get("ask"):
            fit_questions.append({"criterion": crit["text"], "ask": crit["ask"], "signal_found": None})

    # 3. inputs
    for spec in card["inputs"]:
        present = bool(C.get_values(inputs, spec["id"]))
        if spec.get("required") and not present:
            sev = "block" if spec.get("if_missing", "block") == "block" else "warn"
            findings.append(C.finding("missing", "required", f"Missing: {spec['label']}. {spec['how_to_check']}", sev, path=spec["id"], stage="inputs",
                                      handling="do not run" if sev == "block" else "run, and the output must mark it to confirm"))
        if present:
            for chk in spec.get("checks", []):
                findings += [dict(f, stage="inputs") for f in C.run_input_check(chk, inputs, spec["id"])]
    for rule in card.get("rules", []):
        findings += [dict(f, stage="inputs") for f in C.run_input_check(rule, inputs)]

    known = {s["id"] for s in card["inputs"]}
    extra = sorted(k for k in inputs if k not in known and not k.startswith("_") and not any(s.startswith(k + ".") for s in known))

    blocking = [f for f in findings if f["severity"] == "block"]
    verdict = "blocked" if blocking else ("ready_with_gaps" if findings else "ready")
    log_use(wid, "checked", verdict=verdict)
    return {
        "workflow": wid,
        "verdict": verdict,
        "what_that_means": {
            "ready": "Inputs are complete and consistent. Run it.",
            "ready_with_gaps": "You can run it, but the findings below must show up in the output as items to confirm, and someone has to resolve them before anything is sent.",
            "blocked": "Don't run it yet. Fix the blocking findings first, or pick a different workflow.",
        }[verdict],
        "findings": findings,
        "fit_questions_for_operator": fit_questions,
        "inputs_not_on_card": extra,
        "how_to_run": card["payload"]["how_to_run"],
        "carry_into_the_run": [f["message"] for f in findings if f["kind"] in {"conflict", "missing", "unconfirmed", "warning"}],
    }


def grade_output(wid: str, inputs: dict, output: str) -> dict:
    """After running: grade the output against the card's checklist."""
    card = get_card(wid)
    auto, judge = [], []
    for item in card["output"]["checklist"]:
        if item.get("auto"):
            ok, evidence = C.run_output_check(item["auto"], inputs, output)
            auto.append({"id": item["id"], "check": item["text"], "result": "pass" if ok else "fail", "evidence": evidence})
        else:
            judge.append({"id": item["id"], "check": item["text"], "how": "Judge pass/fail and quote the line of the output that shows it. If you can't quote it, it fails."})
    fails = [a for a in auto if a["result"] == "fail"]
    log_use(wid, "graded", auto_fails=len(fails))
    return {
        "workflow": wid,
        "machine_checks": auto,
        "machine_verdict": "fail" if fails else "pass",
        "for_you_to_judge": judge,
        "still_needs_a_person": card["human_judgment"],
        "next": "Show the operator the failures first, then the judged items, then the human-judgment list. After they've used it, call report_use with how it went.",
    }


def run_examples(card: dict, base: Path) -> list[dict]:
    """The card's three examples are its regression tests: every example output must pass
    the card's own machine checks against its example input."""
    results = []
    for ex in card["examples"]:
        try:
            inp_raw = (base / ex["input"]).read_text()
            inputs = json.loads(inp_raw) if ex["input"].endswith(".json") else {"text": inp_raw}
            out = (base / ex["output"]).read_text()
        except FileNotFoundError as e:
            results.append({"example": ex["name"], "result": "fail", "detail": f"file not found: {e.filename}"})
            continue
        fails = []
        for item in card["output"]["checklist"]:
            if item.get("auto"):
                ok, ev = C.run_output_check(item["auto"], inputs, out)
                if not ok:
                    fails.append(f"{item['id']}: {ev}")
        results.append({"example": ex["name"], "result": "pass" if not fails else "fail", "detail": fails or "all machine checks pass"})
    return results


# ================================================================ usage + leaderboard
#
# The leaderboard is the team's, not one machine's. Whenever a GitHub token and organization are set up,
# "served" and "reported" events go to the organization's workflow_cards repo as one small file each
# (usage/<workflow>/<time>-<event>[-<outcome>]-<random>.json). A new file per event means two people
# reporting at once never edit the same file, and the board can be counted from the file names in a
# single read of the repo's tree. Every such commit also refreshes LEADERBOARD.md and leaderboard.html
# in that repo, so the board on GitHub is always current.
#
# With no token (dry runs, tests, a laptop with nothing set up) or WORKFLOW_CARDS_USAGE=local, events go to
# registry/usage.jsonl instead. "checked" and "graded" stay local either way: they're the operator's own
# working steps, not the team's verdict.

SHARED_EVENTS = {"served", "reported"}
USAGE_DIR = "usage/"
_shared_cache: dict = {"at": 0.0, "paths": None}


def usage_path() -> Path:
    return home() / "usage.jsonl"


def usage_store():
    """(GitHub client, owner, repo, branch) for the team's shared log, or None when it isn't set up."""
    if os.environ.get("WORKFLOW_CARDS_NO_LOG") or os.environ.get("WORKFLOW_CARDS_USAGE", "").lower() == "local":
        return None
    from . import github as G
    cfg = G.config()
    if not (cfg.get("token") and cfg.get("owner")):
        return None
    return (G.GitHub(cfg["token"], cfg["api"]), cfg["owner"], cfg.get("usage_repo", "workflow_cards"),
            cfg.get("usage_branch", "main"))


def _event_path(e: dict) -> str:
    stamp = e["ts"].replace("-", "").replace(":", "")
    kind = e["event"] + (f"-{e['outcome']}" if e.get("outcome") else "")
    return f"{USAGE_DIR}{e['workflow']}/{stamp}-{kind}-{os.urandom(3).hex()}.json"


def _parse_event_path(path: str) -> dict | None:
    """usage/<wid>/<YYYYMMDDTHHMMSSZ>-<event>[-<outcome>]-<rand>.json -> event fields, or None."""
    parts = path[len(USAGE_DIR):].split("/")
    if len(parts) != 2 or not parts[1].endswith(".json"):
        return None
    bits = parts[1][:-5].split("-")
    if len(bits) not in (3, 4):
        return None
    ts = bits[0]
    if len(ts) != 16:
        return None
    e = {"workflow": parts[0], "event": bits[1],
         "ts": f"{ts[0:4]}-{ts[4:6]}-{ts[6:8]}T{ts[9:11]}:{ts[11:13]}:{ts[13:15]}Z"}
    if len(bits) == 4:
        e["outcome"] = bits[2]
    return e


def _shared_paths(store, fresh: bool = False) -> list[str]:
    import time
    if fresh or _shared_cache["paths"] is None or time.time() - _shared_cache["at"] > 20:
        gh, owner, repo, branch = store
        _shared_cache["paths"] = list(gh.list_tree(owner, repo, branch, USAGE_DIR))
        _shared_cache["at"] = time.time()
    return _shared_cache["paths"]


def _share(store, e: dict) -> str:
    """Commit one event file (plus refreshed leaderboard pages) to the shared log. Returns the commit sha."""
    gh, owner, repo, branch = store
    path = _event_path(e)

    def build() -> dict[str, bytes]:
        paths = _shared_paths(store, fresh=True) + [path]
        md, html = render_leaderboard(leaderboard(usage_stats(paths)), source="the usage/ folder, one file per event")
        return {path: (json.dumps(e, indent=2) + "\n").encode(), "LEADERBOARD.md": md.encode(), "leaderboard.html": html.encode()}

    what = f"{e['outcome'].replace('_', ' ')} report" if e.get("outcome") else e["event"]
    sha = gh.add_files(owner, repo, build, f"Usage: {e['workflow']} {what}", branch)
    _shared_cache["paths"] = None
    return sha


def log_use(wid: str, event: str, **data: Any) -> dict:
    """Record one event. Returns where it went: {"shared": True, "commit": sha} or {"shared": False, ...}."""
    if os.environ.get("WORKFLOW_CARDS_NO_LOG"):
        return {"shared": False, "logged": False}
    e = {"ts": _now(), "workflow": wid, "event": event, **{k: v for k, v in data.items() if v is not None}}
    store = usage_store() if event in SHARED_EVENTS else None
    if store:
        from .github import GitHubError
        try:
            return {"shared": True, "commit": _share(store, e)}
        except GitHubError as err:
            if event == "reported":
                raise  # a report that didn't reach the team's log must say so, not quietly stay on one machine
            e["not_shared"] = str(err)[:200]
    usage_path().parent.mkdir(parents=True, exist_ok=True)
    with usage_path().open("a") as f:
        f.write(json.dumps(e) + "\n")
    return {"shared": False, "logged": True}


def report_use(wid: str, outcome: str, note: str = "", operator: str = "") -> dict:
    if outcome not in {"worked", "partly", "did_not_work"}:
        raise ValueError("outcome must be worked, partly or did_not_work")
    get_card(wid)
    from .github import GitHubError
    try:
        where = log_use(wid, "reported", outcome=outcome, note=note[:500], operator=operator or None)
    except GitHubError as err:
        return {"recorded": False, "workflow": wid, "outcome": outcome,
                "error": f"The report didn't reach the team's log on GitHub: {err}"}
    if where.get("logged") and not where.get("shared"):
        try:  # local mode: keep the local pages in step with the local log
            write_leaderboard()
        except OSError:
            pass
    return {"recorded": where.get("shared") or where.get("logged", False), "workflow": wid, "outcome": outcome,
            "shared_with_team": bool(where.get("shared")), "leaderboard_now": leaderboard()[:5]}


def usage_stats(shared_paths: list[str] | None = None) -> dict[str, dict]:
    """Counts per workflow. Served and reported come from the team's log when it's set up, otherwise from
    the local file; checked and graded always come from the local file."""
    if shared_paths is None:
        store = usage_store()
        if store:
            from .github import GitHubError
            try:
                shared_paths = _shared_paths(store)
            except GitHubError:
                shared_paths = None  # can't read the team's log right now: show this machine's instead
    events = []
    if usage_path().exists():
        for line in usage_path().read_text().splitlines():
            if line.strip():
                e = json.loads(line)
                if shared_paths is None or e["event"] not in SHARED_EVENTS:
                    events.append(e)
    for path in shared_paths or []:
        e = _parse_event_path(path)
        if e and e["event"] in SHARED_EVENTS:
            events.append(e)
    stats: dict[str, dict] = {}
    for e in sorted(events, key=lambda x: x["ts"]):
        s = stats.setdefault(e["workflow"], {"served": 0, "checked": 0, "graded": 0, "worked": 0, "partly": 0, "did_not_work": 0, "last_used": None, "notes": []})
        if e["event"] in ("served", "checked", "graded"):
            s[e["event"]] += 1
        elif e["event"] == "reported" and e.get("outcome") in ("worked", "partly", "did_not_work"):
            s[e["outcome"]] += 1
            if e.get("note"):
                s["notes"].append(e["note"])
        s["last_used"] = e["ts"]
    return stats


def leaderboard(stats: dict[str, dict] | None = None) -> list[dict]:
    """Ranked by what teammates report back, not by stars or views.

    score = worked + 0.5 * partly - did_not_work, ties broken by times served."""
    idx = load_index()["workflows"]
    stats = usage_stats() if stats is None else stats
    rows = []
    for wid, meta in idx.items():
        s = stats.get(wid, {})
        reports = s.get("worked", 0) + s.get("partly", 0) + s.get("did_not_work", 0)
        rows.append({
            "id": wid, "name": meta["name"], "repo": meta["repo"], "owner": meta["owner"], "status": meta["status"],
            "served": s.get("served", 0), "reports": reports,
            "worked": s.get("worked", 0), "partly": s.get("partly", 0), "did_not_work": s.get("did_not_work", 0),
            "worked_rate": f"{round(100 * s.get('worked', 0) / reports)}%" if reports else "no reports yet",
            "score": s.get("worked", 0) + 0.5 * s.get("partly", 0) - s.get("did_not_work", 0),
            "last_used": s.get("last_used"),
        })
    rows.sort(key=lambda r: (-r["score"], -r["served"], r["name"]))
    return rows


RANKING = ("Ranked by what teammates report after using a workflow (worked = 1, partly = 0.5, didn't = -1), "
           "then by times served. Stars and page views don't count.")


def render_leaderboard(rows: list[dict], source: str = "registry/usage.jsonl") -> tuple[str, str]:
    """LEADERBOARD.md and leaderboard.html as text."""
    md = ["# Workflow leaderboard", "", RANKING, "",
          "| # | Workflow | Owner | Served | Worked | Partly | Didn't | Score |", "|---|---|---|---|---|---|---|---|"]
    for i, r in enumerate(rows, 1):
        md.append(f"| {i} | [{r['name']}]({r['repo']}) | {r['owner']} | {r['served']} | {r['worked']} | {r['partly']} | {r['did_not_work']} | {r['score']:g} |")
    md += ["", f"_Generated {_now()} from {source}._", ""]
    trs = "\n".join(
        f"<tr><td>{i}</td><td><a href=\"{r['repo']}\">{r['name']}</a><div class=s>{r['status']}</div></td><td>{r['owner']}</td><td>{r['served']}</td>"
        f"<td>{r['worked']}</td><td>{r['partly']}</td><td>{r['did_not_work']}</td><td><b>{r['score']:g}</b></td></tr>"
        for i, r in enumerate(rows, 1))
    html = f"""<!doctype html><html lang=en><meta charset=utf-8><meta name=viewport content="width=device-width,initial-scale=1">
<title>Workflow leaderboard</title>
<style>body{{font:15px/1.5 system-ui,sans-serif;max-width:820px;margin:40px auto;padding:0 16px;color:#1d1d1f}}
table{{border-collapse:collapse;width:100%}}th,td{{text-align:left;padding:10px 8px;border-bottom:1px solid #e5e5e5}}
th{{font-size:12px;text-transform:uppercase;letter-spacing:.04em;color:#666}}.s{{font-size:12px;color:#888}}a{{color:#0a58ca;text-decoration:none}}
p{{color:#555}}</style>
<h1>Workflow leaderboard</h1>
<p>{RANKING}</p>
<table><tr><th>#</th><th>Workflow</th><th>Owner</th><th>Served</th><th>Worked</th><th>Partly</th><th>Didn't</th><th>Score</th></tr>
{trs}</table><p class=s>Generated {_now()} from {source}.</p></html>
"""
    return "\n".join(md), html


def write_leaderboard(out_dir: Path | None = None) -> list[Path]:
    """Write LEADERBOARD.md and leaderboard.html locally. By default beside the registry: the repo root for the
    repo's own registry, or inside a registry folder set with WORKFLOW_CARDS_HOME (so a scratch run never
    overwrites the repo's files). With the shared log set up, the pages on GitHub refresh by themselves;
    this is for a local copy."""
    if out_dir is None:
        out_dir = ROOT if home().resolve() == (ROOT / "registry").resolve() else home()
    out_dir.mkdir(parents=True, exist_ok=True)
    source = "the team's usage/ folder on GitHub" if usage_store() else "registry/usage.jsonl"
    md, html = render_leaderboard(leaderboard(), source)
    p_md, p_html = out_dir / "LEADERBOARD.md", out_dir / "leaderboard.html"
    p_md.write_text(md)
    p_html.write_text(html)
    return [p_md, p_html]


# ================================================================ author side: publish

INTERVIEW = """You are helping the author package a workflow so a teammate who has never seen it can use it safely.
Interview the author, one or two questions at a time. Fill what you already know from this conversation
(the author's own prompts, files and corrections are the best context you have: dump it into author_context).

Ask about:
1. The job: what recurring task does this do, for whom, and what does "done" look like?
2. When to use it, and when NOT to (the cases where it looks like it applies but doesn't). For each "not",
   what words in a case would tip a teammate off? (these become `signals`)
3. Inputs: every input it needs, where a teammate finds each one, and how they'd check it by hand.
   Which missing inputs should stop the run, and which can be marked "to confirm"?
4. What goes wrong: inputs that tend to conflict, shortcuts people take, the mistakes you've caught.
5. Output: what a good output contains, and how you'd check it in 30 seconds. Which checks are mechanical
   (a section exists, no code appears that wasn't in the inputs) and which need judgment?
6. What must stay with a person, and why.
7. Three real-shaped examples (synthetic data only): the input you'd give and the output you'd accept.
   These become the workflow's regression tests, so pick one plain case and at least one awkward one.
8. The payload itself: what it is (prompt, Claude skill, Python, a whole app), how to run it, what it needs,
   and its license if it came from someone else.

Then call stage_workflow with the card and the payload path. Fix whatever it reports, and only call
publish_workflow after the author has read the README preview and said yes."""


def detect_payload(path: Path) -> dict:
    if path.is_file():
        kind = "claude-skill" if path.name == "SKILL.md" else ("python" if path.suffix == ".py" else "prompt")
        return {"type": kind, "entrypoint": path.name}
    files = [p for p in path.rglob("*") if p.is_file() and ".git" not in p.parts]
    names = {p.name for p in files}
    if "SKILL.md" in names:
        return {"type": "claude-skill", "entrypoint": "SKILL.md", "files": len(files)}
    if {"package.json"} & names or ({"pyproject.toml", "requirements.txt"} & names and len(files) > 5):
        return {"type": "codebase", "entrypoint": "README.md" if "README.md" in names else "", "files": len(files)}
    if any(p.suffix == ".py" for p in files):
        return {"type": "python", "entrypoint": next(p.name for p in files if p.suffix == ".py"), "files": len(files)}
    if any(p.suffix == ".ipynb" for p in files):
        return {"type": "notebook", "files": len(files)}
    return {"type": "prompt" if all(p.suffix in {".md", ".txt"} for p in files) else "other", "files": len(files)}


def start_publish(payload_path: str = "") -> dict:
    template = (ROOT / "spec" / "card-template.yaml").read_text()
    detected = detect_payload(Path(payload_path).expanduser()) if payload_path else None
    return {"interview_for_the_author": INTERVIEW, "detected_payload": detected, "card_template": template,
            "schema": str(SPEC), "rule": "The card is a separate file from the payload. Never rewrite the payload to fit the card."}


def staging_root() -> Path:
    return Path(os.environ.get("WORKFLOW_CARDS_STAGING", Path.home() / ".workflow-cards" / "staging"))


def _payload_where(card: dict) -> str:
    pl = card["payload"]
    if pl.get("repo") and not pl.get("path"):
        return f"in its own repo, [{pl['repo'].rstrip('/').split('github.com/')[-1]}]({pl['repo']})"
    where = f"in [`{pl['path']}`]({pl['path']})"
    return where + (f", from [its own repo]({pl['repo']})" if pl.get("repo") else "")


def render_readme(card: dict) -> str:
    L = [f"# {card['name']}", "", f"> {card['summary']}", ""]
    L += [f"**Owner:** {card['owner'].get('name')}" + (f" · **Team:** {card['owner']['team']}" if card['owner'].get('team') else "") + f" · **Status:** {card.get('status', 'draft')} · **Payload:** {card['payload']['type']} " + _payload_where(card), ""]
    L += ["This README is generated from [`workflow-card.yaml`](workflow-card.yaml), the front page that sits beside the payload. "
          "This folder is one entry in the team's workflow registry. If you use the [workflow-cards MCP](../../README.md), "
          "your Claude reads the card for you: it checks a case fits, checks your inputs, and grades the output.", ""]
    L += ["## Use it when", ""] + [f"- {c['text']}" for c in card["use_when"]] + [""]
    L += ["## Don't use it when", ""] + [f"- {c['text']}" for c in card["do_not_use_when"]] + [""]
    L += ["## What to give it", "", "| Input | Needed? | How to check it |", "|---|---|---|"]
    for i in card["inputs"]:
        need = ("Required" if i.get("required") else "Optional") + (" (mark to confirm if missing)" if i.get("required") and i.get("if_missing") == "mark_to_confirm" else "")
        L.append(f"| {i['label']} | {need} | {i['how_to_check']} |")
    L += ["", "## How to run it", "", card["payload"]["how_to_run"].strip(), ""]
    if card["payload"].get("requires"):
        L += ["Needs: " + ", ".join(card["payload"]["requires"]), ""]
    L += ["## How to judge the output", "", card["output"]["description"].strip(), ""]
    L += [f"- [ ] {c['text']}" + (" _(machine-checked)_" if c.get("auto") else "") for c in card["output"]["checklist"]] + [""]
    L += ["## Still needs a person", ""] + [f"- {h}" for h in card["human_judgment"]] + [""]
    L += ["## Examples", "", "These are also the workflow's tests: each example output must pass the machine checks above.", ""]
    L += [f"- **{e['name']}**: [input]({e['input']}) → [output]({e['output']})" + (f". {e['notes']}" if e.get("notes") else "") for e in card["examples"]] + [""]
    if card.get("author_context"):
        L += ["## From the author", "", card["author_context"].strip(), ""]
    if card["payload"].get("attribution") or card["payload"].get("license"):
        L += ["## License and credit", ""]
        if card["payload"].get("attribution"):
            L += [card["payload"]["attribution"].strip(), ""]
        if card["payload"].get("license"):
            where = f"`{card['payload']['path']}LICENSE`" if card["payload"].get("path") else "the payload's own repo"
            L += [f"Payload license: {card['payload']['license']}. See {where} where present.", ""]
    return "\n".join(L)


def stage(card_yaml: str, payload_path: str = "", examples: list[dict] | None = None) -> dict:
    """Assemble a repo folder: card + generated README + untouched payload + examples.
    Validates, scrubs and runs the examples as tests."""
    card = load_card_text(card_yaml)
    errors = validate_card(card)
    if errors and "id" not in card:
        return {"ok": False, "errors": errors}
    dest = staging_root() / card["id"]
    if dest.exists():
        shutil.rmtree(dest)
    dest.mkdir(parents=True)
    pl = card.get("payload", {})
    if pl.get("repo") and not pl.get("path"):
        pass  # big payload: it stays in its own repo and the card links to it
    elif not payload_path:
        errors.append("payload_path is required unless the card's payload.repo links to the payload's own repo")
    else:
        src = Path(payload_path).expanduser()
        pdest = dest / pl["path"].rstrip("/")
        if src.is_dir():
            shutil.copytree(src, pdest, ignore=shutil.ignore_patterns(".git", "node_modules", "__pycache__", ".env", "*.pem", "*.key"))
        elif src.is_file():
            pdest.mkdir(parents=True)
            shutil.copy2(src, pdest / src.name)
        else:
            errors.append(f"payload_path not found: {payload_path}")
    for ex in examples or []:
        for key in ("input", "output"):
            p = dest / ex[key + "_path"] if ex.get(key + "_path") else None
            if p and ex.get(key + "_text") is not None:
                p.parent.mkdir(parents=True, exist_ok=True)
                p.write_text(ex[key + "_text"])
    (dest / CARD_FILE).write_text(card_yaml)
    readme = render_readme(card)
    (dest / "README.md").write_text(readme)

    texts = {str(p.relative_to(dest)): p.read_text(errors="ignore") for p in dest.rglob("*") if p.is_file() and p.stat().st_size < 2_000_000}
    scrub_hits = C.scrub(texts)
    eval_results = run_examples(card, dest)
    ok = not errors and not scrub_hits and all(r["result"] == "pass" for r in eval_results)
    return {"ok": ok, "staged_at": str(dest), "errors": errors, "possible_secrets_or_identifiers": scrub_hits,
            "examples_as_tests": eval_results, "readme_preview": readme,
            "next": "Show the author the README preview and any problems. Publish only after they say yes: publishing opens a pull request for an owner to review." if ok else "Fix the problems above, then stage again."}


def publish(wid: str, backend: str = "github") -> dict:
    """Propose the staged workflow to the team's registry.

    backend=github opens a pull request on the organization's workflow_cards repo that adds or updates
    workflows/<id>/. Merging it is the review step: once it's on main, search and the leaderboard pick it up.
    backend=local is the dry run: the folder is written into this checkout's (or a scratch registry's) workflows/."""
    from . import github as G

    dest = staging_root() / wid
    if not (dest / CARD_FILE).exists():
        return {"ok": False, "error": f"Nothing staged for {wid}. Call stage_workflow first."}
    card = load_card_text((dest / CARD_FILE).read_text())
    recheck = run_examples(card, dest)
    hits = C.scrub({str(p.relative_to(dest)): p.read_text(errors="ignore") for p in dest.rglob("*") if p.is_file() and ".git" not in p.parts})
    if validate_card(card) or hits or any(r["result"] != "pass" for r in recheck):
        return {"ok": False, "error": "Card is invalid, an example fails its checks, or something looks like a secret. Stage again."}

    if backend == "local":
        target = workflows_root() / wid
        if target.exists():
            shutil.rmtree(target)
        shutil.copytree(dest, target, ignore=shutil.ignore_patterns(".git"))
        _cards_cache["cards"] = None
        result = {"action": "dry-run", "folder": str(target)}
    elif backend == "github":
        cfg = G.config()
        owner, repo, branch = registry_location()
        if not cfg.get("owner"):
            return {"ok": False, "error": "No GitHub owner. Set WORKFLOW_CARDS_GITHUB_OWNER (the organization) or \"owner\" in ~/.workflow-cards/config.json."}
        passed = sum(r["result"] == "pass" for r in recheck)
        body = "\n".join([
            f"**{card['name']}**", "", f"> {card['summary']}", "",
            f"- Owner: {card['owner'].get('name')}" + (f" ({card['owner']['team']})" if card['owner'].get('team') else ""),
            f"- Payload: {card['payload']['type']}" + (f", in its own repo: {card['payload']['repo']}" if card['payload'].get('repo') and not card['payload'].get('path') else ""),
            f"- Examples as tests: {passed} of {len(recheck)} pass the card's own checks",
            "- Secret and patient-identifier scan: clean",
            "", "Merging this publishes the workflow: search, fit checks and the leaderboard read it from main.",
            "", "_Opened by workflow-cards publish._"])
        try:
            gh = G.GitHub(cfg.get("token", ""), cfg["api"])
            result = G.open_publish_pr(dest, wid, card["name"], body, owner, repo, branch, gh)
        except G.GitHubError as e:
            return {"ok": False, "error": str(e)}
    else:
        return {"ok": False, "error": "backend must be github or local"}
    log_use(wid, "published", backend=backend)
    return {"ok": True, "workflow": wid, **result}


def serve(wid: str) -> dict:
    card = get_card(wid)
    meta = load_index()["workflows"][wid]
    log_use(wid, "served")
    return {"card": card, "registry_folder": meta["repo"], "payload_repo": meta.get("payload_repo"),
            "next": "Ask the operator for the inputs on the card, then call check_case before running the payload."}
