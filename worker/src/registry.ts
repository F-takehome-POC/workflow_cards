// The logic behind the hosted MCP tools: a port of workflow_cards/core.py that reads and writes the registry repo
// on GitHub (workflows/<id>/ folders, the usage/ log, LEADERBOARD.md and leaderboard.html) instead of a disk.

import { parse as parseYaml } from "yaml";
import { Validator } from "@cfworker/json-schema";
import { zipSync } from "fflate";
import schema from "../../spec/workflow-card.schema.json";
import * as C from "./checks";
import * as PII from "./pii";
import { FileMap, GitHub, GitHubError, saveWorkflow } from "./github";

type Json = any;
type Card = Record<string, Json>;

export const CARD_FILE = "workflow-card.yaml";
const WORKFLOWS_DIR = "workflows/";
const USAGE_DIR = "usage/";
export const SHARED_EVENTS = new Set(["served", "installed", "reported", "assessed"]);
export const OUTCOMES = ["worked", "partly", "did_not_work"] as const;
const enc = new TextEncoder();
const dec = new TextDecoder();

export type Settings = {
  gh: GitHub;
  owner: string;
  repo: string;
  branch: string;
  /** Public address of this Worker, for download links. */
  baseUrl: string;
  /** The access key, for download links. */
  key: string;
  dailyEventLimit: number;
  dailyPublishLimit: number;
  now?: () => Date;
};

// Per-isolate caches. A Worker isolate lives for a while between requests, so most calls skip a GitHub read.
const treeCache = { at: 0, tree: null as Record<string, string> | null };
const cardBySha = new Map<string, Card>();
const blobBySha = new Map<string, Uint8Array>(); // blobs never change, so a sha is a safe key
const skillsCache = { key: "", skills: null as Skill[] | null, files: null as FileMap | null };

export class ToolError extends Error {}

/** For tests: forget the cached tree and cards. */
export function resetCaches(): void {
  treeCache.tree = null; treeCache.at = 0; cardBySha.clear(); blobBySha.clear();
  skillsCache.key = ""; skillsCache.skills = null; skillsCache.files = null;
}

/** A skill served over MCP (the io.modelcontextprotocol/skills extension): its SKILL.md URI, frontmatter and files. */
export type Skill = {
  uri: string; frontmatter: Record<string, Json>; resources: { uri: string; digest: string; size: number }[];
  _meta: Record<string, string>;
};

/** How long a client may keep the skills list: the library listing is re-read at most every 20 seconds. */
export const SKILLS_TTL_MS = 20_000;

/** A short fingerprint of a served skill: it changes exactly when any of its files does (same as the Python server). */
export async function skillVersion(resources: { uri: string; digest: string }[]): Promise<string> {
  const lines = [...resources].sort((a, b) => (a.uri < b.uri ? -1 : a.uri > b.uri ? 1 : 0)).map((r) => `${r.uri} ${r.digest}`);
  return (await sha256(enc.encode(lines.join("\n")))).slice("sha256:".length, "sha256:".length + 12);
}

export const FROZEN_COPY = "Installing is optional: the workflow-cards connector already serves this workflow as a skill, always " +
  "the latest version. A copy saved on this computer is frozen: it won't change when the library does. " +
  "Run install_workflow again to update it.";
const SKILL_UPLOAD = "upload the zip as a skill in Claude's settings (under Plugins in current Claude apps, Capabilities > Skills in older ones)";

const SKILL_NAME = /^[a-z0-9]+(?:-[a-z0-9]+)*$/;

/** The SKILL.md frontmatter, if it parses and its name is a valid skill name. */
export function skillFrontmatter(md: Uint8Array): Record<string, Json> | null {
  const m = /^---[ \t]*\r?\n([\s\S]*?)\r?\n---[ \t]*\r?$/m.exec(dec.decode(md));
  if (!m || m.index !== 0) return null;
  try {
    const fm = parseYaml(m[1]);
    return C.isObj(fm) && typeof fm.name === "string" && fm.name.length <= 64 && SKILL_NAME.test(fm.name) ? fm : null;
  } catch { return null; }
}

/** skill:// URI for a path, escaped the way the MCP Python SDK does it. */
export function skillUri(path: string): string {
  const q = (x: string, safe: string) => [...enc.encode(x)].map((b) => {
    const ch = String.fromCharCode(b);
    return /[A-Za-z0-9_.~-]/.test(ch) || safe.includes(ch) ? ch : "%" + b.toString(16).toUpperCase().padStart(2, "0");
  }).join("");
  const i = path.indexOf("/");
  return "skill://" + q(path.slice(0, i), "!$&'()*+,;=") + "/" + q(path.slice(i + 1), "/!$&'()*+,;=:@");
}

async function sha256(bytes: Uint8Array): Promise<string> {
  const d = new Uint8Array(await crypto.subtle.digest("SHA-256", bytes));
  return "sha256:" + [...d].map((b) => b.toString(16).padStart(2, "0")).join("");
}

export class Registry {
  constructor(private s: Settings) {}

  now(): Date { return this.s.now ? this.s.now() : new Date(); }
  stamp(): string { return this.now().toISOString().replace(/\.\d{3}Z$/, "Z"); }

  // ============================================================ the repo

  /** Every file on the branch, path -> blob sha. One GitHub call, cached for 20 seconds. */
  async tree(fresh = false): Promise<Record<string, string>> {
    const t = Date.now();
    if (fresh || !treeCache.tree || t - treeCache.at > 20_000) {
      treeCache.tree = await this.s.gh.listTree(this.s.owner, this.s.repo, this.s.branch);
      treeCache.at = t;
    }
    return treeCache.tree;
  }

  folderUrl(wid: string): string {
    return `https://github.com/${this.s.owner}/${this.s.repo}/tree/${this.s.branch}/${WORKFLOWS_DIR}${wid}`;
  }

  async allCards(): Promise<Record<string, Card>> {
    const out: Record<string, Card> = {};
    for (const [path, sha] of Object.entries(await this.tree())) {
      const parts = path.split("/");
      if (parts.length !== 3 || parts[0] + "/" !== WORKFLOWS_DIR || parts[2] !== CARD_FILE) continue;
      let card = cardBySha.get(sha);
      if (!card) {
        card = loadCardText(await this.s.gh.readBlob(this.s.owner, this.s.repo, sha));
        cardBySha.set(sha, card);
      }
      out[card.id ?? parts[1]] = card;
    }
    return out;
  }

  async index(): Promise<Record<string, Record<string, Json>>> {
    const out: Record<string, Record<string, Json>> = {};
    for (const [wid, card] of Object.entries(await this.allCards()).sort(([a], [b]) => a.localeCompare(b)))
      out[wid] = {
        name: card.name, summary: card.summary, repo: this.folderUrl(wid), payload_repo: card.payload?.repo ?? null,
        payload_type: card.payload?.type, owner: card.owner?.name, status: card.status ?? "draft",
      };
    return out;
  }

  async getCard(wid: string): Promise<Card> {
    const cards = await this.allCards();
    if (!(wid in cards)) throw new ToolError(`No workflow '${wid}'. Known: ${Object.keys(cards).sort().join(", ") || "none"}`);
    return cards[wid];
  }

  // ============================================================ search (BM25 over cards)

  async search(query: string, limit = 5): Promise<Json[]> {
    const cards = await this.allCards();
    const idx = await this.index();
    const docs: Record<string, string[]> = {};
    for (const [wid, card] of Object.entries(cards)) docs[wid] = tokens(cardDoc(card));
    const n = Object.keys(docs).length;
    if (!n) return [];
    const q = tokens(query);
    const avg = Object.values(docs).reduce((a, d) => a + d.length, 0) / n;
    const df = new Map<string, number>();
    for (const d of Object.values(docs)) for (const t of new Set(d)) df.set(t, (df.get(t) ?? 0) + 1);
    const usage = this.usageStats(await this.usagePaths());
    const results = [];
    for (const [wid, toks] of Object.entries(docs)) {
      const tf = new Map<string, number>();
      for (const t of toks) tf.set(t, (tf.get(t) ?? 0) + 1);
      let score = 0;
      const hits = new Set<string>();
      for (const t of q) {
        const f = tf.get(t);
        if (!f) continue;
        const d = df.get(t)!;
        score += Math.log(1 + (n - d + 0.5) / (d + 0.5)) * f * 2.2 / (f + 1.2 * (0.25 + 0.75 * toks.length / avg));
        hits.add(t);
      }
      if (score > 0) {
        const u = usage[wid] ?? {};
        results.push({
          id: wid, name: idx[wid].name, summary: idx[wid].summary, repo: idx[wid].repo, status: idx[wid].status,
          matched_terms: [...hits].sort(), relevance: Math.round(score * 100) / 100,
          track_record: `${u.worked ?? 0} worked, ${u.partly ?? 0} partly, ${u.did_not_work ?? 0} didn't, of ${u.served ?? 0} uses`,
        });
      }
    }
    results.sort((a, b) => b.relevance - a.relevance);
    return results.slice(0, limit);
  }

  // ============================================================ teammate side

  async serve(wid: string): Promise<Json> {
    const card = await this.getCard(wid);
    const logged = await this.logUse(wid, "served");
    return {
      card, registry_folder: this.folderUrl(wid), payload_repo: card.payload?.repo ?? null,
      next: "Ask the operator for the inputs on the card, then call check_case before running the payload. " +
        "If the operator doesn't have it yet, install_workflow gives you its files and a download link.",
      ...(logged.note ? { logging: logged.note } : {}),
    };
  }

  async checkCase(wid: string, inputs: Json, caseNotes = ""): Promise<Json> {
    const card = await this.getCard(wid);
    inputs = C.expandDotted(C.isObj(inputs) ? inputs : {});
    const findings: C.Finding[] = [];
    for (const rule of card.fit_rules ?? []) findings.push(...C.runInputCheck(rule, inputs).map((f) => ({ ...f, stage: "fit" })));

    const notesLow = (caseNotes || "").toLowerCase() + " " + C.allStrings(inputs).join(" ").toLowerCase();
    const fitQuestions: Json[] = [];
    for (const crit of card.do_not_use_when) {
      const hit = (crit.signals ?? []).filter((s: string) => new RegExp("\\b" + escapeRe(s.toLowerCase()) + "\\b").test(notesLow));
      if (hit.length)
        findings.push(C.finding("fit_warning", "do_not_use_when",
          `Case mentions [${hit.map((h: string) => `'${h}'`).join(", ")}], which suggests: "${crit.text}"`, crit.hard ? "block" : "warn", { stage: "fit" }));
      if (crit.ask) fitQuestions.push({ criterion: crit.text, ask: crit.ask, signal_found: hit.length > 0 });
    }
    for (const crit of card.use_when) if (crit.ask) fitQuestions.push({ criterion: crit.text, ask: crit.ask, signal_found: null });

    for (const spec of card.inputs) {
      const present = C.getValues(inputs, spec.id).length > 0;
      if (spec.required && !present) {
        const sev = (spec.if_missing ?? "block") === "block" ? "block" : "warn";
        findings.push(C.finding("missing", "required", `Missing: ${spec.label}. ${spec.how_to_check}`, sev,
          { path: spec.id, stage: "inputs", handling: sev === "block" ? "do not run" : "run, and the output must mark it to confirm" }));
      }
      if (present) for (const chk of spec.checks ?? []) findings.push(...C.runInputCheck(chk, inputs, spec.id).map((f) => ({ ...f, stage: "inputs" })));
    }
    for (const rule of card.rules ?? []) findings.push(...C.runInputCheck(rule, inputs).map((f) => ({ ...f, stage: "inputs" })));

    const known = new Set<string>(card.inputs.map((s: Json) => s.id));
    const extra = Object.keys(inputs).filter((k) => !known.has(k) && !k.startsWith("_") && ![...known].some((s) => s.startsWith(k + "."))).sort();
    const verdict = findings.some((f) => f.severity === "block") ? "blocked" : findings.length ? "ready_with_gaps" : "ready";
    return {
      workflow: wid, verdict,
      what_that_means: {
        ready: "Inputs are complete and consistent. Run it.",
        ready_with_gaps: "You can run it, but the findings below must show up in the output as items to confirm, and someone has to resolve them before anything is sent.",
        blocked: "Don't run it yet. Fix the blocking findings first, or pick a different workflow.",
      }[verdict],
      findings, fit_questions_for_operator: fitQuestions, inputs_not_on_card: extra,
      how_to_run: card.payload.how_to_run,
      carry_into_the_run: findings.filter((f) => ["conflict", "missing", "unconfirmed", "warning"].includes(f.kind)).map((f) => f.message),
      still_needs_a_person: card.human_judgment,
      note: "Nothing about this case is stored. Only use counts and the verdicts you report go to the team's log.",
    };
  }

  async gradeOutput(wid: string, inputs: Json, output: string): Promise<Json> {
    const card = await this.getCard(wid);
    inputs = C.expandDotted(C.isObj(inputs) ? inputs : {});
    const auto: Json[] = [], judge: Json[] = [];
    for (const item of card.output.checklist) {
      if (item.auto) {
        const [ok, evidence] = C.runOutputCheck(item.auto, inputs, output);
        auto.push({ id: item.id, check: item.text, result: ok ? "pass" : "fail", evidence });
      } else judge.push({ id: item.id, check: item.text, how: "Judge pass/fail and quote the line of the output that shows it. If you can't quote it, it fails." });
    }
    const fails = auto.filter((a) => a.result === "fail");
    return {
      workflow: wid, machine_checks: auto, machine_verdict: fails.length ? "fail" : "pass", for_you_to_judge: judge,
      still_needs_a_person: card.human_judgment,
      next: "Show the operator the failures first, then the judged items, then the human-judgment list. " +
        "Then give feedback: call rate_workflow with reported_by=\"claude\" and your own read (worked, partly or " +
        "did_not_work) from these checks, and ask the operator the question in feedback.ask_operator.",
      feedback: feedbackAsk(card.name),
    };
  }

  async reportUse(wid: string, outcome: string, note = "", operator = "", reportedBy = "operator"): Promise<Json> {
    if (!(OUTCOMES as readonly string[]).includes(outcome)) throw new ToolError("outcome must be worked, partly or did_not_work");
    if (!["operator", "claude"].includes(reportedBy)) throw new ToolError("reported_by must be operator or claude");
    const card = await this.getCard(wid);
    const dropped: string[] = [];
    if (note && C.scrub({ note }).length) { dropped.push("note"); note = ""; }
    if (operator && C.scrub({ operator }).length) { dropped.push("operator"); operator = ""; }
    const event = reportedBy === "operator" ? "reported" : "assessed";
    let where;
    try {
      where = await this.logUse(wid, event, { outcome, note: note.slice(0, 500) || undefined, operator: operator.slice(0, 80) || undefined });
    } catch (e) {
      if (!(e instanceof GitHubError)) throw e;
      return { recorded: false, workflow: wid, outcome, error: `The rating didn't reach the team's library just now: ${e.message}` };
    }
    const out: Json = {
      recorded: where.shared, workflow: wid, outcome, reported_by: reportedBy, shared_with_team: where.shared,
      ...(where.note ? { not_recorded_because: where.note } : {}),
      ...(dropped.length ? { left_out: `The ${dropped.join(" and ")} looked like it held a contact detail, ID number or secret, so it wasn't saved. Rephrase without it if it matters.` } : {}),
      leaderboard_now: (await this.leaderboard()).slice(0, 5),
    };
    if (reportedBy === "claude") out.next = feedbackAsk(card.name).ask_operator;
    return out;
  }

  // ============================================================ install

  /** Every file of workflows/<wid>/ from the registry, by its path inside the folder. */
  async workflowFiles(wid: string): Promise<FileMap> {
    const prefix = `${WORKFLOWS_DIR}${wid}/`;
    const out: FileMap = {};
    const entries = Object.entries(await this.tree()).filter(([p]) => p.startsWith(prefix));
    if (!entries.length) throw new ToolError(`No files for workflow '${wid}'.`);
    for (const [path, sha] of entries) {
      let blob = blobBySha.get(sha);
      if (!blob) { blob = await this.s.gh.readBlobBytes(this.s.owner, this.s.repo, sha); blobBySha.set(sha, blob); }
      out[path.slice(prefix.length)] = blob;
    }
    return out;
  }

  // ============================================================ skills over MCP

  /** Every library workflow that is a Claude skill, laid out as install_workflow installs it, keyed
   *  `<skill name>/<path>`. Apps, scripts and other payloads aren't skills: they stay downloads or code in their own
   *  project. Rebuilt only when the library changes. */
  async skillFiles(): Promise<{ skills: Skill[]; files: FileMap }> {
    const tree = await this.tree();
    const key = Object.entries(tree).filter(([path]) => path.startsWith(WORKFLOWS_DIR)).map(([path, sha]) => `${path}@${sha}`).sort().join("\n");
    if (skillsCache.key === key && skillsCache.skills && skillsCache.files) return { skills: skillsCache.skills, files: skillsCache.files };
    const files: FileMap = {};
    const skills: Skill[] = [];
    for (const [wid, card] of Object.entries(await this.allCards()).sort(([a], [b]) => (a < b ? -1 : a > b ? 1 : 0))) {
      const p = card.payload ?? {};
      if (card.status === "retired" || p.type !== "claude-skill" || !p.path) continue;
      let laid: FileMap;
      try {
        const [kind, out] = layout(card, await this.workflowFiles(wid));
        if (kind !== "claude-skill") continue;
        laid = out;
      } catch (e) { if (e instanceof ToolError) continue; throw e; }
      const fm = skillFrontmatter(laid["SKILL.md"]);
      if (!fm || skills.some((sk) => sk.frontmatter.name === fm.name)) continue;
      const paths = Object.keys(laid).map((rel) => `${fm.name}/${rel}`).sort();
      for (const rel of Object.keys(laid)) files[`${fm.name}/${rel}`] = laid[rel];
      const resources = await Promise.all(paths.map(async (path) => ({ uri: skillUri(path), digest: await sha256(files[path]), size: files[path].length })));
      skills.push({
        uri: skillUri(`${fm.name}/SKILL.md`), frontmatter: fm, resources,
        _meta: { "workflow-cards/workflow": wid, "workflow-cards/status": card.status ?? "draft", "workflow-cards/version": await skillVersion(resources) },
      });
    }
    Object.assign(skillsCache, { key, skills, files });
    return { skills, files };
  }

  async installFiles(wid: string): Promise<{ card: Card; kind: string; files: FileMap }> {
    const card = await this.getCard(wid);
    const p = card.payload;
    if (p.repo && !p.path) throw new ToolError(`This workflow is too big to download from the library: it lives in its own project (${p.repo}). Follow how_to_run with that link.`);
    const [kind, files] = layout(card, await this.workflowFiles(wid));
    return { card, kind, files };
  }

  downloadUrl(wid: string): string {
    return `${this.s.baseUrl}/w/${encodeURIComponent(this.s.key)}/install/${wid}.zip`;
  }

  async install(wid: string, includeFiles = true): Promise<Json> {
    const { card, kind, files } = await this.installFiles(wid);
    const logged = await this.logUse(wid, "installed", { to: "hosted" });
    const out: Record<string, Json> = {};
    if (includeFiles)
      for (const [rel, c] of Object.entries(files).sort()) {
        try { out[rel] = { text: new TextDecoder("utf-8", { fatal: true }).decode(c) }; }
        catch { out[rel] = { base64: btoa(String.fromCharCode(...c)) }; }
      }
    return {
      ok: true, workflow: wid, name: card.name, kind, source: "the team's library",
      how_to_run: card.payload.how_to_run,
      ...(kind === "claude-skill" ? { installing_is_optional: FROZEN_COPY } : {}),
      download_zip: this.downloadUrl(wid),
      ...(includeFiles ? { files: out } : { file_count: Object.keys(files).length }),
      save_it: kind === "claude-skill"
        ? `If you can write files on the operator's machine (Claude Code), save every file under ~/.claude/skills/${wid}/ keeping the paths, then start a new session to load the skill. ` +
          `Otherwise give the operator the download_zip link: they download it and ${SKILL_UPLOAD}.`
        : `If you can write files on the operator's machine, save every file under a folder named ${wid}, keeping the paths. Otherwise give the operator the download_zip link.`,
      next: "Before each use: get_workflow and check_case. After: grade_output, then rate_workflow, and offer the operator the feedback question it gives you.",
      ...(logged.note ? { logging: logged.note } : {}),
    };
  }

  /** The workflow as a zip, laid out to unpack straight into a skills folder. Counts as an install. */
  async zip(wid: string): Promise<Uint8Array> {
    const { files } = await this.installFiles(wid);
    const z: Record<string, Uint8Array> = {};
    for (const [rel, c] of Object.entries(files)) z[`${wid}/${rel}`] = c;
    await this.logUse(wid, "installed", { to: "zip" });
    return zipSync(z, { level: 6 });
  }

  // ============================================================ usage log + leaderboard

  async usagePaths(fresh = false): Promise<string[]> {
    return Object.keys(await this.tree(fresh)).filter((p) => p.startsWith(USAGE_DIR));
  }

  /** Record one team event as its own file in usage/, refreshing the leaderboard pages in the same commit.
   *  Past the daily limit nothing is written and the reason comes back, so a public link can't flood the repo. */
  async logUse(wid: string, event: string, data: Record<string, Json> = {}): Promise<{ shared: boolean; commit?: string; note?: string }> {
    if (!SHARED_EVENTS.has(event)) return { shared: false };
    const today = this.stamp().slice(0, 10).replace(/-/g, "");
    const count = (await this.usagePaths()).filter((p) => p.split("/")[2]?.startsWith(today)).length;
    if (count >= this.s.dailyEventLimit)
      return { shared: false, note: `The demo's daily limit of ${this.s.dailyEventLimit} logged events is used up, so this wasn't added to the leaderboard. It resets at midnight UTC.` };
    const e: Record<string, Json> = { ts: this.stamp(), workflow: wid, event, via: "hosted" };
    for (const [k, v] of Object.entries(data)) if (v !== undefined && v !== null && v !== "") e[k] = v;
    const path = eventPath(e);
    const what = e.outcome ? `${String(e.outcome).replace("_", " ")} report` : event;
    const sha = await this.s.gh.addFiles(this.s.owner, this.s.repo, async () => {
      const paths = [...(await this.usagePaths(true)), path];
      const [md, html] = this.render(await this.leaderboard(this.usageStats(paths)), "the usage/ folder, one file per event");
      return { [path]: enc.encode(JSON.stringify(e, null, 2) + "\n"), "LEADERBOARD.md": enc.encode(md), "leaderboard.html": enc.encode(html) };
    }, `Usage: ${wid} ${what}`, this.s.branch);
    treeCache.tree = null;
    return { shared: true, commit: sha };
  }

  usageStats(paths: string[]): Record<string, Record<string, Json>> {
    const events = paths.map(parseEventPath).filter((e): e is Record<string, string> => !!e && SHARED_EVENTS.has(e.event));
    events.sort((a, b) => a.ts.localeCompare(b.ts));
    const stats: Record<string, Record<string, Json>> = {};
    for (const e of events) {
      const s = (stats[e.workflow] ??= { served: 0, installed: 0, worked: 0, partly: 0, did_not_work: 0,
        claude_worked: 0, claude_partly: 0, claude_did_not_work: 0, last_used: null });
      if (e.event === "served" || e.event === "installed") s[e.event]++;
      else if (e.event === "reported" && (OUTCOMES as readonly string[]).includes(e.outcome)) s[e.outcome]++;
      else if (e.event === "assessed" && (OUTCOMES as readonly string[]).includes(e.outcome)) s["claude_" + e.outcome]++;
      s.last_used = e.ts;
    }
    return stats;
  }

  /** Every workflow with its pulls and feedback, ranked by feedback. People's verdicts count in full
   *  (worked 1, partly 0.5, didn't -1), Claude's reads at half. Pulls = installs + card reads. */
  async leaderboard(stats?: Record<string, Record<string, Json>>): Promise<Json[]> {
    const idx = await this.index();
    stats ??= this.usageStats(await this.usagePaths());
    const rows = Object.entries(idx).map(([wid, meta]) => {
      const s = stats![wid] ?? {};
      const g = (k: string): number => s[k] ?? 0;
      const reports = g("worked") + g("partly") + g("did_not_work");
      const people = g("worked") + 0.5 * g("partly") - g("did_not_work");
      const claude = g("claude_worked") + 0.5 * g("claude_partly") - g("claude_did_not_work");
      return {
        id: wid, name: meta.name, repo: meta.repo, owner: meta.owner, status: meta.status,
        installed: g("installed"), served: g("served"), pulls: g("installed") + g("served"),
        reports, worked: g("worked"), partly: g("partly"), did_not_work: g("did_not_work"),
        claude_reads: g("claude_worked") + g("claude_partly") + g("claude_did_not_work"),
        claude_worked: g("claude_worked"), claude_partly: g("claude_partly"), claude_did_not_work: g("claude_did_not_work"),
        worked_rate: reports ? `${Math.round((100 * g("worked")) / reports)}%` : "no reports yet",
        score: people + 0.5 * claude, last_used: s.last_used ?? null,
      };
    });
    rows.sort((a, b) => b.score - a.score || b.pulls - a.pulls || a.name.localeCompare(b.name));
    return rows;
  }

  async leaderboardViews(): Promise<Json> {
    const rows = await this.leaderboard();
    const keep = (r: Json, keys: string[]) => Object.fromEntries(["id", "name", "repo", "status", ...keys].map((k) => [k, r[k]]));
    return {
      most_pulled: mostPulled(rows).map((r) => keep(r, ["pulls", "installed", "served"])),
      best_feedback: rows.map((r) => keep(r, ["score", "worked", "partly", "did_not_work", "worked_rate", "claude_worked", "claude_partly", "claude_did_not_work"])),
      how_ranked: RANKING,
      page: `${this.s.baseUrl}/leaderboard`,
    };
  }

  render(rows: Json[], source: string): [string, string] {
    const pulled = mostPulled(rows);
    const now = this.stamp();
    const read = (r: Json) => `${r.claude_worked} / ${r.claude_partly} / ${r.claude_did_not_work}`;
    const md = ["# Workflow leaderboard", "", RANKING, "", "## Most pulled", "", "| # | Workflow | Installs | Card reads | Pulls |", "|---|---|---|---|---|",
      ...pulled.map((r, i) => `| ${i + 1} | [${r.name}](${r.repo}) | ${r.installed} | ${r.served} | ${r.pulls} |`),
      "", "## Best feedback", "", "| # | Workflow | Worked | Partly | Didn't | Claude's read (worked / partly / didn't) | Score |", "|---|---|---|---|---|---|---|",
      ...rows.map((r, i) => `| ${i + 1} | [${r.name}](${r.repo}) | ${r.worked} | ${r.partly} | ${r.did_not_work} | ${read(r)} | ${fmt(r.score)} |`),
      "", `_Generated ${now} from ${source}._`, ""];
    const link = (r: Json) => `<a href="${esc(r.repo)}">${esc(r.name)}</a><div class=s>${esc(r.status)}</div>`;
    const pulledTrs = pulled.map((r, i) => `<tr><td>${i + 1}</td><td>${link(r)}</td><td>${r.installed}</td><td>${r.served}</td><td><b>${r.pulls}</b></td></tr>`).join("\n");
    const fbTrs = rows.map((r, i) => `<tr><td>${i + 1}</td><td>${link(r)}</td><td>${r.worked}</td><td>${r.partly}</td><td>${r.did_not_work}</td><td>${read(r)}</td><td><b>${fmt(r.score)}</b></td></tr>`).join("\n");
    const html = `<!doctype html><html lang=en><meta charset=utf-8><meta name=viewport content="width=device-width,initial-scale=1">
<title>Workflow leaderboard</title>
<style>body{font:15px/1.5 system-ui,sans-serif;max-width:1100px;margin:40px auto;padding:0 16px;color:#1d1d1f}
.cols{display:flex;gap:32px;flex-wrap:wrap}.cols>div{flex:1;min-width:320px}
table{border-collapse:collapse;width:100%}th,td{text-align:left;padding:10px 8px;border-bottom:1px solid #e5e5e5}
th{font-size:12px;text-transform:uppercase;letter-spacing:.04em;color:#666}.s{font-size:12px;color:#888}a{color:#0a58ca;text-decoration:none}
p{color:#555}</style>
<h1>Workflow leaderboard</h1>
<p>${RANKING}</p>
<div class=cols><div><h2>Most pulled</h2>
<table><tr><th>#</th><th>Workflow</th><th>Installs</th><th>Card reads</th><th>Pulls</th></tr>
${pulledTrs}</table></div>
<div><h2>Best feedback</h2>
<table><tr><th>#</th><th>Workflow</th><th>Worked</th><th>Partly</th><th>Didn't</th><th>Claude's read</th><th>Score</th></tr>
${fbTrs}</table></div></div><p class=s>Generated ${now} from ${source}.</p></html>
`;
    return [md.join("\n"), html];
  }

  // ============================================================ author side

  async startPublish(): Promise<Json> {
    const tree = await this.tree();
    const sha = tree["spec/card-template.yaml"];
    const template = sha ? await this.s.gh.readBlob(this.s.owner, this.s.repo, sha) : "(template not found in the library)";
    return {
      interview_for_the_author: INTERVIEW, card_template: template, schema: "spec/workflow-card.schema.json in the library",
      rule: "The card is a separate file from the payload. Never rewrite the payload to fit the card.",
      how_to_send_files: "This server can't read the author's disk. Pass every payload and example file to preview_share as files: {\"payload/SKILL.md\": \"...\", \"examples/01/input.json\": \"...\"}, with paths as the card names them.",
    };
  }

  /** Build the registry folder in memory: card + generated README + payload + examples. Validates the card, scans for
   *  secrets and personal information (PII), and runs the examples as tests. Nothing is written. */
  stage(cardYaml: string, files: Record<string, string> = {}): { ok: boolean; result: Json; card?: Card; folder?: FileMap } {
    let card: Card;
    try { card = loadCardText(cardYaml); } catch (e) { return { ok: false, result: { ok: false, errors: [`Card isn't valid YAML: ${(e as Error).message}`] } }; }
    const errors = validateCard(card);
    if (errors.length && !("id" in card)) return { ok: false, result: { ok: false, errors } };
    const folder: FileMap = {};
    let total = 0;
    for (const [rel, text] of Object.entries(files ?? {})) {
      const clean = rel.replace(/^\.?\/+/, "");
      if (!clean || clean.split("/").some((p) => p === ".." || p === ".git") || [CARD_FILE, "README.md"].includes(clean)) {
        errors.push(`Skipped file path ${JSON.stringify(rel)}: use a plain path inside the workflow folder, and let the server write the card and README.`);
        continue;
      }
      folder[clean] = enc.encode(String(text));
      total += folder[clean].length;
    }
    if (Object.keys(folder).length > 80) errors.push("Too many files for the hosted server (80 at most). Use payload.repo for a big payload.");
    if (total > 1_500_000) errors.push("Files too big for the hosted server (1.5 MB at most). Use payload.repo for a big payload.");
    const pl = card.payload ?? {};
    if (pl.path && !(pl.repo && !Object.keys(folder).some((f) => f.startsWith(pl.path))) && !Object.keys(folder).some((f) => f.startsWith(String(pl.path).replace(/^\.?\//, ""))))
      errors.push(`No payload files under ${pl.path}. Pass them in files, or link a big payload with payload.repo instead of payload.path.`);
    folder[CARD_FILE] = enc.encode(cardYaml);
    let readme = "";
    try { readme = renderReadme(card); folder["README.md"] = enc.encode(readme); } catch (e) { errors.push(`Couldn't build the README: ${(e as Error).message}`); }
    const texts: Record<string, string> = {};
    for (const [rel, c] of Object.entries(folder)) texts[rel] = dec.decode(c);
    const hits = C.scrub(texts);
    const pii = PII.scan(texts);
    const evals = runExamples(card, folder);
    const ok = !errors.length && !hits.length && evals.length > 0 && evals.every((r) => r.result === "pass");
    return {
      ok, card, folder,
      result: {
        ok, workflow: card.id, errors, possible_secrets_or_identifiers: hits,
        personal_information_scan: {
          clean: pii.clean, allowed_as_synthetic: pii.allowed_as_synthetic,
          how_to_fix: Object.fromEntries(pii.found.map((h) => [h.kind, h.how_to_fix])), definition: pii.definition,
        },
        examples_as_tests: evals, readme_preview: readme,
        files: Object.keys(folder).sort(),
        next: ok ? "Show the author the README preview and any problems. Call share_workflow with the same card and files only after they say yes: it goes live in the library right away."
          : "Fix the problems above, then stage again.",
      },
    };
  }

  /** The PII scan on a skill or workflow as it is, sent as {path: text}. Nothing is saved. */
  scanForPii(files: Record<string, string>): Json {
    if (!files || !Object.keys(files).length) throw new ToolError("Send the files to check as {path: text}.");
    const texts: Record<string, string> = {};
    let total = 0;
    for (const [rel, text] of Object.entries(files)) { texts[rel] = String(text); total += texts[rel].length; }
    if (total > 1_500_000) throw new ToolError("Too much text for the hosted server (1.5 MB at most). Scan the payload in parts.");
    return PII.scan(texts);
  }

  async publish(cardYaml: string, files: Record<string, string> = {}): Promise<Json> {
    const staged = this.stage(cardYaml, files);
    if (!staged.ok) return { ok: false, error: "Not published: the card is invalid, an example fails its checks, or something looks like a secret or personal information.", ...staged.result };
    const since = new Date(this.now().getTime() - 86400000).toISOString().replace(/\.\d{3}Z$/, "Z");
    const recent = await this.s.gh.workflowSavesSince(this.s.owner, this.s.repo, this.s.branch, since);
    if (recent >= this.s.dailyPublishLimit)
      return { ok: false, error: `The demo takes ${this.s.dailyPublishLimit} shared workflows a day, and that many came in during the last 24 hours. Try again later.` };
    const card = staged.card!;
    const evals = staged.result.examples_as_tests as Json[];
    const body = [
      `**${card.name}**`, "", `> ${card.summary}`, "",
      `- Shared by: ${card.owner?.name}` + (card.owner?.team ? ` (${card.owner.team})` : ""),
      `- Payload: ${card.payload.type}` + (card.payload.repo && !card.payload.path ? `, in its own repo: ${card.payload.repo}` : ""),
      `- Examples as tests: ${evals.filter((r) => r.result === "pass").length} of ${evals.length} pass the card's own checks`,
      "- Secret and personal-information (PII) scan: clean", "",
      "_Shared through the hosted workflow-cards server._",
    ].join("\n");
    const result = await saveWorkflow(this.s.gh, staged.folder!, card.id, card.name, body, this.s.owner, this.s.repo, this.s.branch);
    return { ok: true, workflow: card.id, ...result,
      next: "Tell the author it's live in the library now: everyone can find and download it." };
  }
}

// ================================================================ helpers

export function loadCardText(text: string): Card {
  const card = parseYaml(text);
  if (!C.isObj(card)) throw new ToolError("Card must be a YAML mapping.");
  return card;
}

const validator = new Validator(schema as any, "2020-12", false);

export function validateCard(card: Card): string[] {
  const errors: string[] = [];
  const r = validator.validate(card);
  if (!r.valid) {
    const seen = new Set<string>();
    for (const e of r.errors) {
      const where = e.instanceLocation.replace(/^#\/?/, "") || "(card)";
      const line = `${where}: ${e.error}`;
      if (!seen.has(line) && e.keyword !== "properties" && e.keyword !== "items" && e.keyword !== "$ref") { seen.add(line); errors.push(line); }
    }
  }
  const ids = (card.inputs ?? []).map((i: Json) => i?.id);
  const dupes = [...new Set(ids.filter((id: Json, i: number) => ids.indexOf(id) !== i))];
  if (dupes.length) errors.push(`inputs: duplicate ids ${JSON.stringify(dupes)}`);
  return errors;
}

/** The card's examples are its regression tests: every example output must pass the card's machine checks. */
export function runExamples(card: Card, folder: FileMap): Json[] {
  return (card.examples ?? []).map((ex: Json) => {
    const inp = folder[String(ex.input).replace(/^\.?\//, "")];
    const out = folder[String(ex.output).replace(/^\.?\//, "")];
    if (!inp || !out) return { example: ex.name, result: "fail", detail: `file not found: ${!inp ? ex.input : ex.output}` };
    let inputs: Json;
    try { inputs = String(ex.input).endsWith(".json") ? JSON.parse(dec.decode(inp)) : { text: dec.decode(inp) }; }
    catch { return { example: ex.name, result: "fail", detail: `${ex.input} isn't valid JSON` }; }
    const fails: string[] = [];
    for (const item of card.output?.checklist ?? []) {
      if (!item.auto) continue;
      const [ok, ev] = C.runOutputCheck(item.auto, inputs, dec.decode(out));
      if (!ok) fails.push(`${item.id}: ${ev}`);
    }
    return { example: ex.name, result: fails.length ? "fail" : "pass", detail: fails.length ? fails : "all machine checks pass" };
  });
}

/** A Claude skill installs flat, SKILL.md at the top, with the card, README and examples under workflow-card/.
 *  Anything else installs as the whole registry folder. */
export function layout(card: Card, files: FileMap): [string, FileMap] {
  const p = card.payload;
  const prefix = String(p.path ?? "").replace(/\/?$/, "/");
  if (p.type !== "claude-skill") return ["folder", { ...files }];
  const out: FileMap = {};
  for (const [rel, c] of Object.entries(files)) out[rel.startsWith(prefix) ? rel.slice(prefix.length) : "workflow-card/" + rel] = c;
  return "SKILL.md" in out ? ["claude-skill", out] : ["folder", { ...files }];
}

function eventPath(e: Record<string, Json>): string {
  const stamp = String(e.ts).replace(/[-:]/g, "");
  const kind = e.event + (e.outcome ? `-${e.outcome}` : "");
  const rand = [...crypto.getRandomValues(new Uint8Array(3))].map((b) => b.toString(16).padStart(2, "0")).join("");
  return `${USAGE_DIR}${e.workflow}/${stamp}-${kind}-${rand}.json`;
}

export function parseEventPath(path: string): Record<string, string> | null {
  if (!path.startsWith(USAGE_DIR)) return null;
  const parts = path.slice(USAGE_DIR.length).split("/");
  if (parts.length !== 2 || !parts[1].endsWith(".json")) return null;
  const bits = parts[1].slice(0, -5).split("-");
  if (bits.length !== 3 && bits.length !== 4) return null;
  const ts = bits[0];
  if (ts.length !== 16) return null;
  const e: Record<string, string> = { workflow: parts[0], event: bits[1],
    ts: `${ts.slice(0, 4)}-${ts.slice(4, 6)}-${ts.slice(6, 8)}T${ts.slice(9, 11)}:${ts.slice(11, 13)}:${ts.slice(13, 15)}Z` };
  if (bits.length === 4) e.outcome = bits[2];
  return e;
}

export function mostPulled(rows: Json[]): Json[] {
  return [...rows].sort((a, b) => b.pulls - a.pulls || b.score - a.score || a.name.localeCompare(b.name));
}

const STOP = new Set(["the", "a", "an", "and", "or", "to", "of", "for", "in", "on", "is", "it", "this", "that", "with", "be", "when", "use", "you", "your", "are", "as", "by", "at", "from", "not", "i", "my", "we"]);
function tokens(text: string): string[] {
  return (text.toLowerCase().match(/[a-z0-9]+/g) ?? []).filter((t) => !STOP.has(t) && t.length > 1);
}

function cardDoc(card: Card): string {
  const tags = (card.tags ?? []).join(" ");
  return [card.name, card.name, card.summary, tags + tags, ...(card.use_when ?? []).map((c: Json) => c.text),
    ...(card.inputs ?? []).map((i: Json) => i.label), card.output?.description ?? ""].join(" ");
}

function escapeRe(s: string): string { return s.replace(/[.*+?^${}()|[\]\\]/g, "\\$&"); }
function esc(s: Json): string { return String(s ?? "").replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;"); }
function fmt(n: number): string { return Number.isInteger(n) ? String(n) : String(n); }

export const RANKING = "Two rankings side by side. Most pulled counts installs plus card reads. Best feedback scores each verdict " +
  "(worked 1, partly 0.5, didn't -1): people's own verdicts count in full, Claude's read of the output after " +
  "each use counts half. Stars and page views don't count.";

function feedbackAsk(name: string) {
  return {
    ask_operator: `How did ${name} work out for this case: worked, partly, or didn't? Anything the next person should know? (Optional, and leave out patient details.)`,
    then: "If they answer, call rate_workflow with their verdict and note and reported_by=\"operator\". If they'd rather not, leave it: your own read is already logged.",
  };
}

function payloadWhere(card: Card): string {
  const pl = card.payload;
  if (pl.repo && !pl.path) return `in its own repo, [${String(pl.repo).replace(/\/$/, "").split("github.com/").pop()}](${pl.repo})`;
  const where = `in [\`${pl.path}\`](${pl.path})`;
  return where + (pl.repo ? `, from [its own repo](${pl.repo})` : "");
}

export function renderReadme(card: Card): string {
  const L: string[] = [`# ${card.name}`, "", `> ${card.summary}`, ""];
  L.push(`**Shared by:** ${card.owner?.name ?? "None"}` + (card.owner?.team ? ` · **Team:** ${card.owner.team}` : "") +
    ` · **Status:** ${card.status ?? "draft"} · **Payload:** ${card.payload.type} ` + payloadWhere(card), "");
  L.push("This README is generated from [`workflow-card.yaml`](workflow-card.yaml), the front page that sits beside the payload. " +
    "This folder is one entry in the team's workflow registry. If you use the [workflow-cards MCP](../../README.md), " +
    "your Claude reads the card for you: it checks a case fits, checks your inputs, and grades the output.", "");
  L.push("## Use it when", "", ...card.use_when.map((c: Json) => `- ${c.text}`), "");
  L.push("## Don't use it when", "", ...card.do_not_use_when.map((c: Json) => `- ${c.text}`), "");
  L.push("## What to give it", "", "| Input | Needed? | How to check it |", "|---|---|---|");
  for (const i of card.inputs) {
    const need = (i.required ? "Required" : "Optional") + (i.required && i.if_missing === "mark_to_confirm" ? " (mark to confirm if missing)" : "");
    L.push(`| ${i.label} | ${need} | ${i.how_to_check} |`);
  }
  L.push("", "## How to run it", "", String(card.payload.how_to_run).trim(), "");
  if (card.payload.requires?.length) L.push("Needs: " + card.payload.requires.join(", "), "");
  L.push("## How to judge the output", "", String(card.output.description).trim(), "");
  L.push(...card.output.checklist.map((c: Json) => `- [ ] ${c.text}` + (c.auto ? " _(machine-checked)_" : "")), "");
  L.push("## Still needs a person", "", ...card.human_judgment.map((h: string) => `- ${h}`), "");
  L.push("## Examples", "", "These are also the workflow's tests: each example output must pass the machine checks above.", "");
  L.push(...card.examples.map((e: Json) => `- **${e.name}**: [input](${e.input}) → [output](${e.output})` + (e.notes ? `. ${e.notes}` : "")), "");
  if (card.author_context) L.push("## From the author", "", String(card.author_context).trim(), "");
  if (card.payload.attribution || card.payload.license) {
    L.push("## License and credit", "");
    if (card.payload.attribution) L.push(String(card.payload.attribution).trim(), "");
    if (card.payload.license) {
      const where = card.payload.path ? `\`${card.payload.path}LICENSE\`` : "the payload's own repo";
      L.push(`Payload license: ${card.payload.license}. See ${where} where present.`, "");
    }
  }
  return L.join("\n");
}

export const INTERVIEW = `You are helping the author package a workflow so a teammate who has never seen it can use it safely.
Interview the author, one or two questions at a time. Fill what you already know from this conversation
(the author's own prompts, files and corrections are the best context you have: dump it into author_context).

Ask about:
1. The job: what recurring task does this do, for whom, and what does "done" look like?
2. When to use it, and when NOT to (the cases where it looks like it applies but doesn't). For each "not",
   what words in a case would tip a teammate off? (these become \`signals\`)
3. Inputs: every input it needs, where a teammate finds each one, and how they'd check it by hand.
   Which missing inputs should stop the run, and which can be marked "to confirm"?
4. What goes wrong: inputs that tend to conflict, shortcuts people take, the mistakes you've caught.
5. Output: what a good output contains, and how you'd check it in 30 seconds. Which checks are mechanical
   (a section exists, no code appears that wasn't in the inputs) and which need judgment?
6. What must stay with a person, and why.
7. Three real-shaped examples (synthetic data only): the input you'd give and the output you'd accept.
   These become the workflow's regression tests, so pick one plain case and at least one awkward one.
   Start each example file with a line saying it's synthetic: the personal-information scan lets made-up names,
   birth dates and ID numbers through only in a file or on a line marked synthetic or fictional.
8. The payload itself: what it is (prompt, Claude skill, Python, a whole app), how to run it, what it needs,
   and its license if it came from someone else.

Then call preview_share with the card and the files. Fix whatever it reports, and only call
share_workflow after the author has read the README preview and said yes.`;
