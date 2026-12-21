"""Deterministic checks a workflow card can declare.

The card is the contract. These checks are the parts of that contract a machine can
verify without judgment: a field is present, a code has the right shape, two sources
disagree about a date, the output cites a code that never appeared in the inputs.
Everything else on the card is handed to the operator's Claude (and the operator)
as an explicit question, never silently skipped.
"""
from __future__ import annotations

import re
from datetime import date
from typing import Any

from . import pii

MISSING = object()


# ---------------------------------------------------------------- paths

def get_values(obj: Any, path: str) -> list[Any]:
    """Resolve a dotted path. `trials[].start` fans out over lists.

    Returns a flat list of the values found (empty if none)."""
    parts = path.split(".") if path else []
    current = [obj]
    for part in parts:
        fan = part.endswith("[]")
        key = part[:-2] if fan else part
        nxt = []
        for item in current:
            if not isinstance(item, dict) or key not in item:
                continue
            val = item[key]
            if fan:
                if isinstance(val, list):
                    nxt.extend(val)
            else:
                nxt.append(val)
        current = nxt
    return [v for v in current if not is_blank(v)]


def get_one(obj: Any, path: str) -> Any:
    vals = get_values(obj, path)
    return vals[0] if vals else MISSING


def is_blank(v: Any) -> bool:
    if v is None:
        return True
    if isinstance(v, str) and (not v.strip() or v.strip().lower() in {"unknown", "n/a", "tbd", "?"}):
        return True
    if isinstance(v, (list, dict)) and len(v) == 0:
        return True
    return False


def all_strings(obj: Any) -> list[str]:
    out: list[str] = []
    if isinstance(obj, dict):
        for v in obj.values():
            out.extend(all_strings(v))
    elif isinstance(obj, list):
        for v in obj:
            out.extend(all_strings(v))
    elif obj is not None:
        out.append(str(obj))
    return out


def parse_date(s: Any) -> date | None:
    if not isinstance(s, str):
        return None
    s = s.strip()
    m = re.fullmatch(r"(\d{4})-(\d{2})(?:-(\d{2}))?", s)
    if not m:
        return None
    y, mo, d = int(m.group(1)), int(m.group(2)), int(m.group(3) or 1)
    try:
        return date(y, mo, d)
    except ValueError:
        return None


def finding(kind: str, check_id: str, message: str, severity: str = "warn", **extra) -> dict:
    f = {"kind": kind, "check": check_id, "severity": severity, "message": message}
    f.update({k: v for k, v in extra.items() if v is not None})
    return f


# ---------------------------------------------------------------- input checks

def run_input_check(check: dict, inputs: dict, input_id: str | None = None) -> list[dict]:
    t = check["type"]
    path = check.get("path", input_id)
    sev = check.get("severity", "warn")
    label = check.get("message")
    vals = get_values(inputs, path) if path else []

    if t == "required":
        if not vals:
            return [finding("missing", t, label or f"`{path}` is missing.", sev, path=path)]
        return []

    if t == "required_if":
        cond_vals = [str(v).lower() for v in get_values(inputs, check["when"]["path"])]
        if str(check["when"]["equals"]).lower() in cond_vals and not vals:
            return [finding("missing", t, label or f"`{path}` is required when {check['when']['path']} is {check['when']['equals']}.", sev, path=path)]
        return []

    if t == "pattern":
        rx = re.compile(check["pattern"])
        bad = [v for v in vals if not rx.fullmatch(str(v).strip())]
        return [finding("invalid", t, (label or f"`{path}` value doesn't look right") + f": {v!r}", sev, path=path) for v in bad]

    if t == "date":
        bad = [v for v in vals if parse_date(v) is None]
        return [finding("invalid", t, f"`{path}` should be a date like 2026-03-01: {v!r}", sev, path=path) for v in bad]

    if t == "one_of":
        allowed = [str(a).lower() for a in check["values"]]
        bad = [v for v in vals if str(v).lower() not in allowed]
        return [finding("invalid", t, label or f"`{path}` must be one of {check['values']}: got {v!r}", sev, path=path) for v in bad]

    if t == "min_count":
        items = _items(inputs, check["list"])
        items = [i for i in items if _where(i, check.get("where"))]
        if len(items) < check["n"]:
            return [finding("missing", t, label or f"Need at least {check['n']} item(s) in `{check['list']}`, found {len(items)}.", sev, path=check["list"])]
        return []

    if t == "date_order":
        out = []
        for i, item in enumerate(_items(inputs, check["list"])):
            s, e = parse_date(item.get(check["start"])), parse_date(item.get(check["end"]))
            if s and e and e < s:
                out.append(finding("invalid", t, f"{_name(item, check)} ends before it starts ({item.get(check['start'])} to {item.get(check['end'])}).", sev, path=f"{check['list']}[{i}]"))
        return out

    if t == "min_duration_days":
        out = []
        for i, item in enumerate(_items(inputs, check["list"])):
            if not _where(item, check.get("where")):
                continue
            s, e = parse_date(item.get(check["start"])), parse_date(item.get(check["end"]))
            if s and e and (e - s).days < check["days"]:
                out.append(finding("warning", t, (label or "Trial is shorter than the usual minimum") + f": {_name(item, check)} ran {(e - s).days} days ({item.get(check['start'])} to {item.get(check['end'])}); expected at least {check['days']}.", sev, path=f"{check['list']}[{i}]"))
        return out

    if t == "no_conflicting_dates":
        groups: dict[str, list[dict]] = {}
        for item in _items(inputs, check["list"]):
            key = str(item.get(check["key"], "")).strip().lower()
            if key:
                groups.setdefault(key, []).append(item)
        out = []
        for key, items in groups.items():
            spans = {(str(i.get(check["start"])), str(i.get(check["end"]))) for i in items}
            if len(items) > 1 and len(spans) > 1:
                detail = "; ".join(f"{i.get('source', 'unknown source')}: {i.get(check['start'])} to {i.get(check['end'])}" for i in items)
                out.append(finding("conflict", t, f"Sources disagree on the dates for {items[0].get(check['key'])}: {detail}.", sev, path=check["list"]))
        return out

    if t == "unconfirmed_items":
        # Name the row and its source: the same drug can have a confirmed row from the chart and an unconfirmed one.
        where = check["list"].replace("[]", "")
        rows = [(n, i) for n, i in enumerate(_items(inputs, check["list"]), 1)
                if str(i.get(check.get("flag", "confirmed"), "true")).lower() in {"false", "no", "0"}]
        return [finding("unconfirmed", t, f"Row {n} of {where} ({_name(i, check)}, from {i.get('source', 'an unverified source')}) isn't confirmed by the chart.", sev, path=check["list"]) for n, i in rows]

    return [finding("error", t, f"Unknown check type `{t}` on the card.", "warn")]


def expand_dotted(inputs: Any) -> Any:
    """Inputs as nested objects, also when they come as flat dotted keys like {"patient.name": "..."}, the way the
    card names its inputs. A nested value wins over a dotted key for the same input. Keys with [] stay as they are."""
    import copy
    if not isinstance(inputs, dict):
        return inputs
    out = copy.deepcopy({k: v for k, v in inputs.items() if "." not in k or "[]" in k})
    for key, value in inputs.items():
        if "." not in key or "[]" in key:
            continue
        *parents, leaf = key.split(".")
        node = out
        for part in parents:
            if node.get(part) is None:
                node[part] = {}
            node = node[part]
            if not isinstance(node, dict):
                break
        if isinstance(node, dict):
            node.setdefault(leaf, copy.deepcopy(value))
        else:
            out[key] = value  # something that isn't an object is already there: keep the key as it came
    return out


def _items(inputs: Any, path: str) -> list[Any]:
    """Items of a list input, whether the path names the list or fans out with []."""
    out = []
    for v in get_values(inputs, path):
        out.extend(v if isinstance(v, list) else [v])
    return [i for i in out if isinstance(i, dict)]


def _where(item: Any, where: dict | None) -> bool:
    if not where:
        return True
    if not isinstance(item, dict):
        return False
    return all(str(item.get(k, "")).lower() == str(v).lower() for k, v in where.items())


def _name(item: dict, check: dict) -> str:
    return str(item.get(check.get("key", "drug")) or item.get("name") or "item")


# ---------------------------------------------------------------- output checks

def run_output_check(check: dict, inputs: dict, output: str) -> tuple[bool, str]:
    """Return (passed, evidence)."""
    t = check["type"]
    low = output.lower()

    if t == "has_text":
        m = re.search(check["pattern"], output, re.IGNORECASE | re.MULTILINE)
        return (bool(m), f"found: {m.group(0)[:80]!r}" if m else f"no match for /{check['pattern']}/")

    if t == "mentions_input":
        vals = [str(v) for v in get_values(inputs, check["path"])]
        if not vals:
            return (True, f"`{check['path']}` not provided, nothing to mention")
        missing = [v for v in vals if v.lower() not in low]
        return (not missing, "all mentioned" if not missing else f"not mentioned: {missing}")

    if t == "codes_from_inputs_only":
        known = {s.upper() for s in all_strings(inputs)}
        known_tokens = set()
        for s in known:
            known_tokens.update(re.findall(r"[A-Z0-9.]+", s))
        invented = []
        for rx in check["patterns"]:
            for code in re.findall(rx, output):
                if code.upper() not in known_tokens:
                    invented.append(code)
        invented = sorted(set(invented))
        return (not invented, "every code appears in the inputs" if not invented else f"codes not found in the inputs (possible invention): {invented}")

    if t == "quotes_input":
        vals = [str(v) for v in get_values(inputs, check["path"])]
        if not vals:
            return (True, "nothing to quote")
        n = check.get("min_chars", 30)
        text = re.sub(r"\s+", " ", vals[0])
        out_norm = re.sub(r"\s+", " ", output)
        for i in range(0, max(1, len(text) - n + 1), 5):
            chunk = text[i:i + n]
            if len(chunk) == n and chunk.lower() in out_norm.lower():
                return (True, f"quotes: {chunk!r}")
        return (False, f"no {n}-character stretch of `{check['path']}` is quoted")

    if t == "flags_missing_inputs":
        # Every required-but-missing input must show up as a to-confirm marker.
        marker = re.compile(check.get("marker", r"(to confirm|confirm before|\[confirm|TO CONFIRM)"), re.IGNORECASE)
        missing = [p for p in check.get("paths", []) if not get_values(inputs, p)]
        if not missing:
            return (True, "no missing inputs to flag")
        return (bool(marker.search(output)), f"missing {missing}; " + ("output carries a to-confirm marker" if marker.search(output) else "output has no to-confirm marker"))

    if t == "not_has_text":
        m = re.search(check["pattern"], output, re.IGNORECASE | re.MULTILINE)
        return (not m, "absent" if not m else f"found forbidden text: {m.group(0)[:80]!r}")

    return (False, f"unknown output check `{t}`")


# ---------------------------------------------------------------- scrub before publish

SECRET_PATTERNS = {
    "API key or token": r"\b(sk-[A-Za-z0-9_-]{16,}|ghp_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,}|xox[bp]-[A-Za-z0-9-]{10,}|AKIA[0-9A-Z]{16})\b",
}


def scrub(texts: dict[str, str]) -> list[dict]:
    """Flag text that looks like a secret or personal information (see pii.py for what counts and what's allowed).
    Anything returned blocks a share and keeps a rating note from being saved."""
    hits = []
    for name, text in texts.items():
        for label, rx in SECRET_PATTERNS.items():
            for m in re.finditer(rx, text, re.IGNORECASE):
                hits.append({"file": name, "line": text.count("\n", 0, m.start()) + 1, "kind": label, "match": pii.mask(m.group(0))})
    found, _ = pii.find(texts)
    return hits + [{k: h[k] for k in ("file", "line", "kind", "match")} for h in found]
