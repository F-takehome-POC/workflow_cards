// Deterministic checks a workflow card can declare. A line-for-line port of workflow_cards/checks.py, so the
// hosted server and the Python package judge a case and an output the same way.

import * as PII from "./pii";

export type Json = any;
export type Finding = Record<string, Json> & { kind: string; check: string; severity: string; message: string };

const BLANK = new Set(["unknown", "n/a", "tbd", "?"]);

export function isBlank(v: Json): boolean {
  if (v === null || v === undefined) return true;
  if (typeof v === "string" && (!v.trim() || BLANK.has(v.trim().toLowerCase()))) return true;
  if (Array.isArray(v) && v.length === 0) return true;
  if (isObj(v) && Object.keys(v).length === 0) return true;
  return false;
}

export function isObj(v: Json): v is Record<string, Json> {
  return v !== null && typeof v === "object" && !Array.isArray(v);
}

/** Resolve a dotted path. `trials[].start` fans out over lists. Blank values are dropped. */
export function getValues(obj: Json, path: string): Json[] {
  const parts = path ? path.split(".") : [];
  let current: Json[] = [obj];
  for (const part of parts) {
    const fan = part.endsWith("[]");
    const key = fan ? part.slice(0, -2) : part;
    const next: Json[] = [];
    for (const item of current) {
      if (!isObj(item) || !(key in item)) continue;
      const val = item[key];
      if (fan) {
        if (Array.isArray(val)) next.push(...val);
      } else next.push(val);
    }
    current = next;
  }
  return current.filter((v) => !isBlank(v));
}

export function allStrings(obj: Json): string[] {
  if (isObj(obj)) return Object.values(obj).flatMap(allStrings);
  if (Array.isArray(obj)) return obj.flatMap(allStrings);
  if (obj === null || obj === undefined) return [];
  return [pyStr(obj)];
}

/** str() as Python prints it, so messages and matching agree with the Python package. */
export function pyStr(v: Json): string {
  if (v === true) return "True";
  if (v === false) return "False";
  if (v === null || v === undefined) return "None";
  return String(v);
}

/** repr() of a string or number, for messages. */
function pyRepr(v: Json): string {
  if (typeof v === "string") return v.includes("'") && !v.includes('"') ? `"${v}"` : `'${v.replace(/'/g, "\\'")}'`;
  return pyStr(v);
}

export function parseDate(s: Json): Date | null {
  if (typeof s !== "string") return null;
  const m = /^(\d{4})-(\d{2})(?:-(\d{2}))?$/.exec(s.trim());
  if (!m) return null;
  const y = +m[1], mo = +m[2], d = +(m[3] ?? 1);
  const dt = new Date(Date.UTC(y, mo - 1, d));
  if (dt.getUTCFullYear() !== y || dt.getUTCMonth() !== mo - 1 || dt.getUTCDate() !== d) return null;
  return dt;
}

const days = (a: Date, b: Date) => Math.round((b.getTime() - a.getTime()) / 86400000);

export function finding(kind: string, check: string, message: string, severity = "warn", extra: Record<string, Json> = {}): Finding {
  const f: Finding = { kind, check, severity, message };
  for (const [k, v] of Object.entries(extra)) if (v !== undefined && v !== null) f[k] = v;
  return f;
}

const full = (pattern: string) => new RegExp(`^(?:${pattern})$`);

/** Inputs as nested objects, also when they come as flat dotted keys like {"patient.name": "..."}, the way the card
 *  names its inputs. A nested value wins over a dotted key for the same input. Keys with [] stay as they are. */
export function expandDotted(inputs: Json): Json {
  if (!isObj(inputs)) return inputs;
  const plain = (k: string) => !k.includes(".") || k.includes("[]");
  const out: Record<string, Json> = structuredClone(Object.fromEntries(Object.entries(inputs).filter(([k]) => plain(k))));
  for (const [key, value] of Object.entries(inputs)) {
    if (plain(key)) continue;
    const parts = key.split(".");
    const leaf = parts.pop()!;
    let node: Json = out;
    for (const part of parts) {
      if (node[part] === null || node[part] === undefined) node[part] = {};
      node = node[part];
      if (!isObj(node)) break;
    }
    if (isObj(node)) { if (!(leaf in node)) node[leaf] = structuredClone(value); }
    else out[key] = value; // something that isn't an object is already there: keep the key as it came
  }
  return out;
}

function items(inputs: Json, path: string): Record<string, Json>[] {
  const out: Json[] = [];
  for (const v of getValues(inputs, path)) Array.isArray(v) ? out.push(...v) : out.push(v);
  return out.filter(isObj);
}

function where(item: Json, w?: Record<string, Json>): boolean {
  if (!w) return true;
  if (!isObj(item)) return false;
  return Object.entries(w).every(([k, v]) => pyStr(item[k] ?? "").toLowerCase() === pyStr(v).toLowerCase());
}

function name(item: Record<string, Json>, check: Json): string {
  return pyStr(item[check.key ?? "drug"] || item.name || "item");
}

// ------------------------------------------------------------------ input checks

export function runInputCheck(check: Json, inputs: Json, inputId?: string): Finding[] {
  const t: string = check.type;
  const path: string | undefined = check.path ?? inputId;
  const sev: string = check.severity ?? "warn";
  const label: string | undefined = check.message;
  const vals = path ? getValues(inputs, path) : [];

  switch (t) {
    case "required":
      return vals.length ? [] : [finding("missing", t, label ?? `\`${path}\` is missing.`, sev, { path })];

    case "required_if": {
      const cond = getValues(inputs, check.when.path).map((v) => pyStr(v).toLowerCase());
      if (cond.includes(pyStr(check.when.equals).toLowerCase()) && !vals.length)
        return [finding("missing", t, label ?? `\`${path}\` is required when ${check.when.path} is ${check.when.equals}.`, sev, { path })];
      return [];
    }

    case "pattern": {
      const rx = full(check.pattern);
      return vals
        .filter((v) => !rx.test(pyStr(v).trim()))
        .map((v) => finding("invalid", t, (label ?? `\`${path}\` value doesn't look right`) + `: ${pyRepr(v)}`, sev, { path }));
    }

    case "date":
      return vals.filter((v) => parseDate(v) === null)
        .map((v) => finding("invalid", t, `\`${path}\` should be a date like 2026-03-01: ${pyRepr(v)}`, sev, { path }));

    case "one_of": {
      const allowed = (check.values as Json[]).map((a) => pyStr(a).toLowerCase());
      return vals.filter((v) => !allowed.includes(pyStr(v).toLowerCase()))
        .map((v) => finding("invalid", t, label ?? `\`${path}\` must be one of ${JSON.stringify(check.values)}: got ${pyRepr(v)}`, sev, { path }));
    }

    case "min_count": {
      const its = items(inputs, check.list).filter((i) => where(i, check.where));
      return its.length < check.n
        ? [finding("missing", t, label ?? `Need at least ${check.n} item(s) in \`${check.list}\`, found ${its.length}.`, sev, { path: check.list })]
        : [];
    }

    case "date_order":
      return items(inputs, check.list).flatMap((item, i) => {
        const s = parseDate(item[check.start]), e = parseDate(item[check.end]);
        return s && e && e < s
          ? [finding("invalid", t, `${name(item, check)} ends before it starts (${pyStr(item[check.start])} to ${pyStr(item[check.end])}).`, sev, { path: `${check.list}[${i}]` })]
          : [];
      });

    case "min_duration_days":
      return items(inputs, check.list).flatMap((item, i) => {
        if (!where(item, check.where)) return [];
        const s = parseDate(item[check.start]), e = parseDate(item[check.end]);
        if (!(s && e) || days(s, e) >= check.days) return [];
        return [finding("warning", t, (label ?? "Trial is shorter than the usual minimum") +
          `: ${name(item, check)} ran ${days(s, e)} days (${pyStr(item[check.start])} to ${pyStr(item[check.end])}); expected at least ${check.days}.`, sev,
          { path: `${check.list}[${i}]` })];
      });

    case "no_conflicting_dates": {
      const groups = new Map<string, Record<string, Json>[]>();
      for (const item of items(inputs, check.list)) {
        const key = pyStr(item[check.key] ?? "").trim().toLowerCase();
        if (key) groups.set(key, [...(groups.get(key) ?? []), item]);
      }
      const out: Finding[] = [];
      for (const its of groups.values()) {
        const spans = new Set(its.map((i) => `${pyStr(i[check.start])}|${pyStr(i[check.end])}`));
        if (its.length > 1 && spans.size > 1) {
          const detail = its.map((i) => `${i.source ?? "unknown source"}: ${pyStr(i[check.start])} to ${pyStr(i[check.end])}`).join("; ");
          out.push(finding("conflict", t, `Sources disagree on the dates for ${pyStr(its[0][check.key])}: ${detail}.`, sev, { path: check.list }));
        }
      }
      return out;
    }

    case "unconfirmed_items": {
      // Name the row and its source: the same drug can have a confirmed row from the chart and an unconfirmed one.
      const where = String(check.list).replace(/\[\]/g, "");
      return items(inputs, check.list)
        .map((i, n) => [n + 1, i] as const)
        .filter(([, i]) => ["false", "no", "0"].includes(pyStr(i[check.flag ?? "confirmed"] ?? "true").toLowerCase()))
        .map(([n, i]) => finding("unconfirmed", t, `Row ${n} of ${where} (${name(i, check)}, from ${i.source ?? "an unverified source"}) isn't confirmed by the chart.`, sev, { path: check.list }));
    }
  }
  return [finding("error", t, `Unknown check type \`${t}\` on the card.`, "warn")];
}

// ------------------------------------------------------------------ output checks

function findAll(pattern: string, text: string, flags = "g"): string[] {
  const out: string[] = [];
  for (const m of text.matchAll(new RegExp(pattern, flags))) out.push(m.length > 1 ? (m[1] ?? "") : m[0]);
  return out;
}

export function runOutputCheck(check: Json, inputs: Json, output: string): [boolean, string] {
  const t: string = check.type;
  const low = output.toLowerCase();
  switch (t) {
    case "has_text": {
      const m = new RegExp(check.pattern, "im").exec(output);
      return [!!m, m ? `found: ${pyRepr(m[0].slice(0, 80))}` : `no match for /${check.pattern}/`];
    }
    case "mentions_input": {
      const vals = getValues(inputs, check.path).map(pyStr);
      if (!vals.length) return [true, `\`${check.path}\` not provided, nothing to mention`];
      const missing = vals.filter((v) => !low.includes(v.toLowerCase()));
      return [!missing.length, !missing.length ? "all mentioned" : `not mentioned: [${missing.map(pyRepr).join(", ")}]`];
    }
    case "codes_from_inputs_only": {
      const known = new Set<string>();
      for (const s of allStrings(inputs)) for (const tok of s.toUpperCase().match(/[A-Z0-9.]+/g) ?? []) known.add(tok);
      const invented = new Set<string>();
      for (const rx of check.patterns as string[]) for (const code of findAll(rx, output)) if (!known.has(code.toUpperCase())) invented.add(code);
      const list = [...invented].sort();
      return [!list.length, !list.length ? "every code appears in the inputs"
        : `codes not found in the inputs (possible invention): [${list.map(pyRepr).join(", ")}]`];
    }
    case "quotes_input": {
      const vals = getValues(inputs, check.path).map(pyStr);
      if (!vals.length) return [true, "nothing to quote"];
      const n: number = check.min_chars ?? 30;
      const text = vals[0].replace(/\s+/g, " ");
      const out = output.replace(/\s+/g, " ").toLowerCase();
      for (let i = 0; i < Math.max(1, text.length - n + 1); i += 5) {
        const chunk = text.slice(i, i + n);
        if (chunk.length === n && out.includes(chunk.toLowerCase())) return [true, `quotes: ${pyRepr(chunk)}`];
      }
      return [false, `no ${n}-character stretch of \`${check.path}\` is quoted`];
    }
    case "flags_missing_inputs": {
      const marker = new RegExp(check.marker ?? "(to confirm|confirm before|\\[confirm|TO CONFIRM)", "i");
      const missing = (check.paths ?? []).filter((p: string) => !getValues(inputs, p).length);
      if (!missing.length) return [true, "no missing inputs to flag"];
      const hit = marker.test(output);
      return [hit, `missing [${missing.map(pyRepr).join(", ")}]; ` + (hit ? "output carries a to-confirm marker" : "output has no to-confirm marker")];
    }
    case "not_has_text": {
      const m = new RegExp(check.pattern, "im").exec(output);
      return [!m, !m ? "absent" : `found forbidden text: ${pyRepr(m[0].slice(0, 80))}`];
    }
  }
  return [false, `unknown output check \`${t}\``];
}

// ------------------------------------------------------------------ scrub: secrets and personal information

const SECRET_PATTERNS: Record<string, string> = {
  "API key or token": "\\b(sk-[A-Za-z0-9_-]{16,}|ghp_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,}|xox[bp]-[A-Za-z0-9-]{10,}|AKIA[0-9A-Z]{16})\\b",
};

export type ScrubHit = { file: string; line: number; kind: string; match: string };

/** Flag text that looks like a secret or personal information (see pii.ts for what counts and what's allowed).
 *  Anything returned blocks a share and keeps a rating note from being saved. */
export function scrub(texts: Record<string, string>): ScrubHit[] {
  const hits: ScrubHit[] = [];
  for (const [file, text] of Object.entries(texts)) {
    for (const [kind, rx] of Object.entries(SECRET_PATTERNS)) {
      for (const m of text.matchAll(new RegExp(rx, "gi")))
        hits.push({ file, line: text.slice(0, m.index).split("\n").length, kind, match: PII.mask(m[0]) });
    }
  }
  return [...hits, ...PII.find(texts).found.map(({ file, line, kind, match }) => ({ file, line, kind, match }))];
}
