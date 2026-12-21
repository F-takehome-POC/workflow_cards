// A basic scan for personal information (PII) in workflows coming into the library. The hosted twin of
// workflow_cards/pii.py, kept line for line; the tests check both give the same answers.
//
// Definition. PII is any information that can be used to distinguish or trace one person's identity, on its own or
// combined with other information linked or linkable to that person (NIST SP 800-122). The scan looks only for the
// direct identifiers, in two groups:
//   always:           Social Security, payment card and Medicare numbers, email addresses, phone numbers and IP
//                     addresses. Only reserved test values pass (555-0100 to 555-0199, @example.com, 9xx SSNs, ...).
//   unless_synthetic: a person's name, date of birth, record or ID number, street address, driver's license or
//                     passport number. Allowed in a file that says in its first 5 lines that it's synthetic or
//                     fictional, or on a line that says so, and listed so the author can confirm them.

export const DEFINITION =
  "PII is any information that can be used to distinguish or trace one person's identity, on its own or combined " +
  "with other information linked or linkable to them (NIST SP 800-122). This basic scan looks for the direct " +
  "identifiers: names, dates of birth, ID and record numbers, street addresses, Social Security, Medicare, " +
  "driver's license and passport numbers, payment cards, email addresses, phone numbers and IP addresses.";

const HEADER_LINES = 5; // a file is marked synthetic by a note in its first lines, like examples' "Synthetic case, not a real patient."
const SYNTHETIC = /\b(synthetic|fictional|fictitious|made[- ]up|not a real (patient|person|member))\b/i;

// Words a label's value can start with that aren't a name: "Patient: Not Applicable", "Member: See Notes".
const NOT_NAMES = new Set(["not", "none", "unknown", "see", "same", "pending", "to", "the", "this", "that", "a", "an", "yes", "no",
  "required", "optional", "missing", "name", "first", "last", "full", "patient", "member", "as", "per", "if", "from", "for", "with"]);
const PLACEHOLDER_SURNAMES = new Set(["doe", "roe", "public", "placeholder", "sample", "example", "test"]);

const PEOPLE = "patient|member|subscriber|insured|beneficiary|enrollee|client|customer|employee|guarantor|guardian|caregiver|policy ?holder|cardholder";
const SEP = "[\"'*_]*\\s*[:=]\\s*[\"'*_]*\\s*"; // "label": "value", **Label:** value, label = value
const SEP_OPT = "[\"'*_]*\\s*[:=#]?\\s*[\"'*_]*\\s*"; // same, but "Member ID NRH-4471820" with no colon counts too
const MONTH = "(?:jan|feb|mar|apr|may|jun|jul|aug|sep|sept|oct|nov|dec)[a-z]*\\.?";

function isName(v: string): boolean {
  const m = /^(?:(?:Mr|Mrs|Ms|Mx|Miss|Dr)\.?\s+)?([A-Z][a-z'’-]+)(?:\s+[A-Z]\.?)?\s+([A-Z][a-zA-Z'’-]+)/.exec(v.trim());
  return !!m && !NOT_NAMES.has(m[1].toLowerCase()) && !PLACEHOLDER_SURNAMES.has(m[2].toLowerCase());
}

function isIdNumber(v: string): boolean {
  return (v.match(/\d/g) ?? []).length >= 4 && !/^\d{4}-\d{2}-\d{2}$/.test(v) && !v.toUpperCase().includes("XXX");
}

function luhn(v: string): boolean {
  const d = v.replace(/\D/g, "");
  if (d.length < 13 || d.length > 19 || !/^(4|5[1-5]|2[2-7]|3[47]|6)/.test(d)) return false;
  let total = 0;
  [...d].reverse().forEach((ch, i) => {
    const n = Number(ch) * (i % 2 ? 2 : 1);
    total += n > 9 ? n - 9 : n;
  });
  return total % 10 === 0;
}

function isEmail(v: string): boolean {
  const domain = v.split("@").pop()!.toLowerCase();
  return !/(^|\.)(example\.(com|org|net)|example|test|invalid|localhost)$/.test(domain);
}

function isPhone(v: string): boolean {
  const d = v.replace(/\D/g, "");
  return !/55501\d\d$/.test(d) && !["800", "833", "844", "855", "866", "877", "888"].includes(d.slice(0, 3));
}

function isIp(v: string): boolean {
  const [a, b, c] = v.split(".").map(Number);
  const reserved = [0, 10, 127].includes(a) || a >= 224 || (a === 169 && b === 254) || (a === 192 && b === 168) ||
    (a === 172 && b >= 16 && b <= 31) || (a === 192 && b === 0 && c === 2) || (a === 198 && b === 51 && c === 100) ||
    (a === 203 && b === 0 && c === 113);
  return !reserved;
}

const isMbi = (v: string) => v.replace(/-/g, "") !== "1EG4TE5MK73"; // the sample number CMS publishes

type Group = "always" | "unless_synthetic";
type Detector = { kind: string; group: Group; rx: string; ci: boolean; ok?: (v: string) => boolean; fix: string };

export const DETECTORS: Detector[] = [
  { kind: "US SSN", group: "always",
    rx: "\\b(?!000|666|9\\d\\d)\\d{3}-(?!00)\\d{2}-(?!0000)\\d{4}\\b|\\b(?:SSN|social security(?: number| no\\.?)?)" + SEP_OPT + "(?<value>\\d{9})\\b",
    ci: true, fix: "Remove it. If an example needs one, use a 900-series number (900-00-0001), which is never issued." },
  { kind: "Payment card number", group: "always", rx: "\\b(?:\\d{4}[ -]){3}\\d{4}\\b|\\b\\d{4}[ -]\\d{6}[ -]\\d{5}\\b|\\b\\d{13,19}\\b",
    ci: false, ok: luhn, fix: "Remove it. A workflow never needs a real card number." },
  { kind: "Medicare number (MBI)", group: "always",
    rx: "\\b[1-9][AC-HJKMNP-RT-Y][AC-HJKMNP-RT-Y0-9]\\d-?[AC-HJKMNP-RT-Y][AC-HJKMNP-RT-Y0-9]\\d-?[AC-HJKMNP-RT-Y]{2}\\d{2}\\b",
    ci: false, ok: isMbi, fix: "Remove it, or use CMS's sample number 1EG4-TE5-MK73." },
  { kind: "Email address", group: "always", rx: "\\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\\.[A-Za-z]{2,}\\b",
    ci: true, ok: isEmail, fix: "Remove it, or use an address at example.com." },
  { kind: "Phone number", group: "always", rx: "\\b\\(?\\d{3}\\)?[-. ]\\d{3}[-. ]\\d{4}\\b",
    ci: false, ok: isPhone, fix: "Remove it, or use a number from 555-0100 to 555-0199, which is reserved for fiction." },
  { kind: "IP address", group: "always", rx: "(?<![\\w.])(?:(?:25[0-5]|2[0-4]\\d|1?\\d?\\d)\\.){3}(?:25[0-5]|2[0-4]\\d|1?\\d?\\d)(?![\\w.])",
    ci: false, ok: isIp, fix: "Remove it, or use one from 192.0.2.0 to 192.0.2.255, which is reserved for documentation." },
  { kind: "Person's name", group: "unless_synthetic",
    rx: "\\b(?:(?:" + PEOPLE + ")(?:'s)?(?:[ _-]?(?:full[ _-]?|legal[ _-]?)?name)?|(?:full|legal)[ _-]?name)" +
      "(?:[\"']?\\s*:\\s*\\{\\s*[\"']?name)?" + SEP + "(?<value>[^\\n\"'*|,;()\\[\\]<>{}]{3,60})",
    ci: true, ok: isName, fix: "Use a made-up name marked (synthetic), or [patient name] as a placeholder." },
  { kind: "Date of birth", group: "unless_synthetic",
    rx: "\\b(?:DOB|D\\.O\\.B\\.?|date[ _-]?of[ _-]?birth|birth[ _-]?date)" + SEP_OPT +
      "(?<value>\\d{1,4}[-/.]\\d{1,2}[-/.]\\d{1,4}|" + MONTH + "\\s+\\d{1,2},?\\s+\\d{4}|\\d{1,2}\\s+" + MONTH + "\\s+\\d{4})",
    ci: true, fix: "Use a made-up date in a file marked synthetic, or [date of birth] as a placeholder." },
  { kind: "Record or ID number", group: "unless_synthetic",
    rx: "\\b(?:MRN|medical[ _-]record(?:[ _-](?:number|no\\.?|num|#))?|chart[ _-]?(?:number|no\\.?|#)|" +
      "(?:member|subscriber|patient|beneficiary|enrollee|insured|policy|account|acct\\.?|claim|health[ _-]plan)[ _-]?(?:id|number|no\\.?|num|#))" +
      SEP_OPT + "(?<value>[A-Z0-9][A-Z0-9-]{3,24})",
    ci: true, ok: isIdNumber, fix: "Use a made-up number in a file marked synthetic, or [member ID] as a placeholder." },
  { kind: "Street address", group: "unless_synthetic",
    rx: "\\b\\d{1,6}\\s+(?:[A-Z][a-zA-Z.'-]*\\s+){1,4}(?:Street|St|Avenue|Ave|Road|Rd|Boulevard|Blvd|Lane|Ln|Drive|Court|Ct|" +
      "Way|Place|Pl|Terrace|Circle|Parkway|Pkwy|Highway|Hwy|Square|Trail)\\b\\.?",
    ci: false, fix: "Use a made-up address in a file marked synthetic, or [address] as a placeholder." },
  { kind: "Driver's license or passport number", group: "unless_synthetic",
    rx: "\\b(?:driver'?s?[ _-]licen[cs]e|passport)(?:[ _-](?:number|no\\.?|num|#))?" + SEP_OPT + "(?<value>[A-Z0-9][A-Z0-9-]{4,19})",
    ci: true, ok: isIdNumber, fix: "Remove it, or use a made-up number in a file marked synthetic." },
];

export type PiiHit = { file: string; line: number; kind: string; match: string; how_to_fix?: string };

export const mask = (v: string) => v.trim().slice(0, 3) + "…";

const byPlace = (x: PiiHit, y: PiiHit) =>
  x.file !== y.file ? (x.file < y.file ? -1 : 1) : x.line !== y.line ? x.line - y.line : x.kind < y.kind ? -1 : x.kind > y.kind ? 1 : 0;

/** Scan {file: text}. Returns what it found and what it let through as synthetic. Each hit: file, line, kind, match (masked). */
export function find(texts: Record<string, string>): { found: PiiHit[]; allowed: PiiHit[] } {
  const found: PiiHit[] = [];
  const allowed: PiiHit[] = [];
  for (const [file, text] of Object.entries(texts)) {
    const lines = text.split("\n");
    const fileSynthetic = SYNTHETIC.test(lines.slice(0, HEADER_LINES).join("\n"));
    for (const d of DETECTORS) {
      for (const m of text.matchAll(new RegExp(d.rx, d.ci ? "gi" : "g"))) {
        const value = m.groups?.value || m[0];
        if (d.ok && !d.ok(value)) continue;
        const line = text.slice(0, m.index).split("\n").length;
        const hit: PiiHit = { file, line, kind: d.kind, match: mask(value) };
        if (d.group === "unless_synthetic" && (fileSynthetic || SYNTHETIC.test(lines[line - 1]))) allowed.push(hit);
        else found.push({ ...hit, how_to_fix: d.fix });
      }
    }
  }
  return { found: found.sort(byPlace), allowed: allowed.sort(byPlace) };
}

/** The scan as a tool result: what was found, what was let through as synthetic, and what to do next. */
export function scan(texts: Record<string, string>) {
  const { found, allowed } = find(texts);
  return {
    clean: !found.length,
    files_checked: Object.keys(texts).length,
    found,
    allowed_as_synthetic: allowed,
    definition: DEFINITION,
    next: found.length ? "Fix each item in found, then scan again. Sharing is refused until it's clean."
      : allowed.length ? "No personal information found. Ask the author to confirm anything in allowed_as_synthetic is made up."
      : "No personal information found.",
  };
}
