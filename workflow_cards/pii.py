"""A basic scan for personal information (PII) in workflows coming into the library.

Definition. Personally identifiable information is any information that can be used to distinguish or trace one
person's identity, on its own or combined with other information linked or linkable to that person (the generic
definition in NIST SP 800-122). This scan looks only for the direct identifiers in that definition, the kinds that
point at one person on their own, in two groups:

  always:          formats that are never safe to share: US Social Security numbers, payment card numbers, Medicare
                   numbers (MBI), email addresses, phone numbers and IP addresses. The only ones allowed are reserved
                   test values that can't belong to anyone (555-0100 to 555-0199, @example.com, 9xx SSNs, ...).
  unless_synthetic: a person's name, date of birth, record or ID number (MRN, member, account, policy, claim),
                   street address, driver's license or passport number. Allowed in a file that says in its first
                   5 lines that it's synthetic or fictional, or on a line that says so, because worked examples need
                   made-up patients. Those are listed so the author can confirm them.

It's a pattern scan: it finds identifiers that look like identifiers, not a name dropped into a sentence with no
label, and it can't tell a real person's details from made-up ones that aren't marked. The author still confirms.
The Worker keeps a line-for-line twin in worker/src/pii.ts.
"""
from __future__ import annotations

import re
from pathlib import Path
from typing import Callable

DEFINITION = (
    "PII is any information that can be used to distinguish or trace one person's identity, on its own or combined "
    "with other information linked or linkable to them (NIST SP 800-122). This basic scan looks for the direct "
    "identifiers: names, dates of birth, ID and record numbers, street addresses, Social Security, Medicare, "
    "driver's license and passport numbers, payment cards, email addresses, phone numbers and IP addresses.")

HEADER_LINES = 5  # a file is marked synthetic by a note in its first lines, like examples' "Synthetic case, not a real patient."
SYNTHETIC = re.compile(r"\b(synthetic|fictional|fictitious|made[- ]up|not a real (patient|person|member))\b", re.I)

# Words a label's value can start with that aren't a name: "Patient: Not Applicable", "Member: See Notes".
_NOT_NAMES = {"not", "none", "unknown", "see", "same", "pending", "to", "the", "this", "that", "a", "an", "yes", "no",
              "required", "optional", "missing", "name", "first", "last", "full", "patient", "member", "as", "per",
              "if", "from", "for", "with"}
_PLACEHOLDER_SURNAMES = {"doe", "roe", "public", "placeholder", "sample", "example", "test"}

_PEOPLE = (r"patient|member|subscriber|insured|beneficiary|enrollee|client|customer|employee|guarantor|guardian|"
           r"caregiver|policy ?holder|cardholder")
_SEP = r"[\"'*_]*\s*[:=]\s*[\"'*_]*\s*"          # "label": "value", **Label:** value, label = value
_SEP_OPT = r"[\"'*_]*\s*[:=#]?\s*[\"'*_]*\s*"    # same, but "Member ID NRH-4471820" with no colon counts too
_MONTH = r"(?:jan|feb|mar|apr|may|jun|jul|aug|sep|sept|oct|nov|dec)[a-z]*\.?"


def _name(v: str) -> bool:
    m = re.match(r"(?:(?:Mr|Mrs|Ms|Mx|Miss|Dr)\.?\s+)?([A-Z][a-z'’-]+)(?:\s+[A-Z]\.?)?\s+([A-Z][a-zA-Z'’-]+)", v.strip())
    return bool(m) and m.group(1).lower() not in _NOT_NAMES and m.group(2).lower() not in _PLACEHOLDER_SURNAMES


def _id_number(v: str) -> bool:
    return len(re.findall(r"\d", v)) >= 4 and not re.fullmatch(r"\d{4}-\d{2}-\d{2}", v) and "XXX" not in v.upper()


def _luhn(v: str) -> bool:
    d = re.sub(r"\D", "", v)
    if not 13 <= len(d) <= 19 or not re.match(r"4|5[1-5]|2[2-7]|3[47]|6", d):
        return False
    total = 0
    for i, ch in enumerate(reversed(d)):
        n = int(ch) * (2 if i % 2 else 1)
        total += n - 9 if n > 9 else n
    return total % 10 == 0


def _email(v: str) -> bool:
    domain = v.rsplit("@", 1)[-1].lower()
    return not re.search(r"(^|\.)(example\.(com|org|net)|example|test|invalid|localhost)$", domain)


def _phone(v: str) -> bool:
    d = re.sub(r"\D", "", v)
    return not re.search(r"55501\d\d$", d) and d[:3] not in {"800", "833", "844", "855", "866", "877", "888"}


def _ip(v: str) -> bool:
    a, b, c, _ = (int(x) for x in v.split("."))
    reserved = (a in (0, 10, 127) or a >= 224 or (a, b) in ((169, 254), (192, 168)) or (a == 172 and 16 <= b <= 31)
                or (a, b, c) in ((192, 0, 2), (198, 51, 100), (203, 0, 113)))
    return not reserved


def _mbi(v: str) -> bool:
    return v.replace("-", "") != "1EG4TE5MK73"  # the sample number CMS publishes


# kind, group, regex, case-insensitive, check on the value, how to fix
DETECTORS: list[tuple[str, str, str, bool, Callable[[str], bool] | None, str]] = [
    ("US SSN", "always",
     r"\b(?!000|666|9\d\d)\d{3}-(?!00)\d{2}-(?!0000)\d{4}\b|\b(?:SSN|social security(?: number| no\.?)?)" + _SEP_OPT + r"(?P<value>\d{9})\b",
     True, None, "Remove it. If an example needs one, use a 900-series number (900-00-0001), which is never issued."),
    ("Payment card number", "always", r"\b(?:\d{4}[ -]){3}\d{4}\b|\b\d{4}[ -]\d{6}[ -]\d{5}\b|\b\d{13,19}\b",
     False, _luhn, "Remove it. A workflow never needs a real card number."),
    ("Medicare number (MBI)", "always",
     r"\b[1-9][AC-HJKMNP-RT-Y][AC-HJKMNP-RT-Y0-9]\d-?[AC-HJKMNP-RT-Y][AC-HJKMNP-RT-Y0-9]\d-?[AC-HJKMNP-RT-Y]{2}\d{2}\b",
     False, _mbi, "Remove it, or use CMS's sample number 1EG4-TE5-MK73."),
    ("Email address", "always", r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b",
     True, _email, "Remove it, or use an address at example.com."),
    ("Phone number", "always", r"\b\(?\d{3}\)?[-. ]\d{3}[-. ]\d{4}\b",
     False, _phone, "Remove it, or use a number from 555-0100 to 555-0199, which is reserved for fiction."),
    ("IP address", "always", r"(?<![\w.])(?:(?:25[0-5]|2[0-4]\d|1?\d?\d)\.){3}(?:25[0-5]|2[0-4]\d|1?\d?\d)(?![\w.])",
     False, _ip, "Remove it, or use one from 192.0.2.0 to 192.0.2.255, which is reserved for documentation."),
    ("Person's name", "unless_synthetic",
     r"\b(?:(?:" + _PEOPLE + r")(?:'s)?(?:[ _-]?(?:full[ _-]?|legal[ _-]?)?name)?|(?:full|legal)[ _-]?name)"
     r"(?:[\"']?\s*:\s*\{\s*[\"']?name)?" + _SEP + r"(?P<value>[^\n\"'*|,;()\[\]<>{}]{3,60})",
     True, _name, "Use a made-up name marked (synthetic), or [patient name] as a placeholder."),
    ("Date of birth", "unless_synthetic",
     r"\b(?:DOB|D\.O\.B\.?|date[ _-]?of[ _-]?birth|birth[ _-]?date)" + _SEP_OPT +
     r"(?P<value>\d{1,4}[-/.]\d{1,2}[-/.]\d{1,4}|" + _MONTH + r"\s+\d{1,2},?\s+\d{4}|\d{1,2}\s+" + _MONTH + r"\s+\d{4})",
     True, None, "Use a made-up date in a file marked synthetic, or [date of birth] as a placeholder."),
    ("Record or ID number", "unless_synthetic",
     r"\b(?:MRN|medical[ _-]record(?:[ _-](?:number|no\.?|num|#))?|chart[ _-]?(?:number|no\.?|#)|"
     r"(?:member|subscriber|patient|beneficiary|enrollee|insured|policy|account|acct\.?|claim|health[ _-]plan)[ _-]?(?:id|number|no\.?|num|#))"
     + _SEP_OPT + r"(?P<value>[A-Z0-9][A-Z0-9-]{3,24})",
     True, _id_number, "Use a made-up number in a file marked synthetic, or [member ID] as a placeholder."),
    ("Street address", "unless_synthetic",
     r"\b\d{1,6}\s+(?:[A-Z][a-zA-Z.'-]*\s+){1,4}(?:Street|St|Avenue|Ave|Road|Rd|Boulevard|Blvd|Lane|Ln|Drive|Court|Ct|"
     r"Way|Place|Pl|Terrace|Circle|Parkway|Pkwy|Highway|Hwy|Square|Trail)\b\.?",
     False, None, "Use a made-up address in a file marked synthetic, or [address] as a placeholder."),
    ("Driver's license or passport number", "unless_synthetic",
     r"\b(?:driver'?s?[ _-]licen[cs]e|passport)(?:[ _-](?:number|no\.?|num|#))?" + _SEP_OPT + r"(?P<value>[A-Z0-9][A-Z0-9-]{4,19})",
     True, _id_number, "Remove it, or use a made-up number in a file marked synthetic."),
]
_COMPILED = [(k, g, re.compile(rx, re.I if ci else 0), ok, fix) for k, g, rx, ci, ok, fix in DETECTORS]


def mask(v: str) -> str:
    v = v.strip()
    return v[:3] + "…"


def find(texts: dict[str, str]) -> tuple[list[dict], list[dict]]:
    """Scan {file: text}. Returns (found, allowed_as_synthetic). Each hit: file, line, kind, match (masked)."""
    found, allowed = [], []
    for file, text in texts.items():
        lines = text.split("\n")
        file_synthetic = bool(SYNTHETIC.search("\n".join(lines[:HEADER_LINES])))
        for kind, group, rx, ok, fix in _COMPILED:
            for m in rx.finditer(text):
                value = m.group("value") if "value" in rx.groupindex and m.group("value") else m.group(0)
                if ok and not ok(value):
                    continue
                line = text.count("\n", 0, m.start()) + 1
                hit = {"file": file, "line": line, "kind": kind, "match": mask(value)}
                if group == "unless_synthetic" and (file_synthetic or SYNTHETIC.search(lines[line - 1])):
                    allowed.append(hit)
                else:
                    found.append({**hit, "how_to_fix": fix})
    key = lambda h: (h["file"], h["line"], h["kind"])
    return sorted(found, key=key), sorted(allowed, key=key)


def scan(texts: dict[str, str]) -> dict:
    """The scan as a tool result: what was found, what was let through as synthetic, and what to do next."""
    found, allowed = find(texts)
    return {
        "clean": not found,
        "files_checked": len(texts),
        "found": found,
        "allowed_as_synthetic": allowed,
        "definition": DEFINITION,
        "next": ("Fix each item in found, then scan again. Sharing is refused until it's clean." if found else
                 "No personal information found. Ask the author to confirm anything in allowed_as_synthetic is made up."
                 if allowed else "No personal information found."),
    }


SKIP_DIRS = {".git", "node_modules", "__pycache__", ".venv", "venv"}


def read_texts(path: str) -> dict[str, str]:
    """Text files at a path (a file, or a folder walked recursively), by path relative to it."""
    p = Path(path).expanduser()
    if p.is_file():
        return {p.name: p.read_text(errors="ignore")}
    out = {}
    for f in sorted(p.rglob("*")):
        if not f.is_file() or SKIP_DIRS.intersection(f.relative_to(p).parts) or f.stat().st_size > 2_000_000:
            continue
        raw = f.read_bytes()
        if b"\0" in raw[:4096]:
            continue  # binary
        out[str(f.relative_to(p))] = raw.decode("utf-8", errors="ignore")
    return out
