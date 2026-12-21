import { beforeEach, describe, expect, it, vi } from "vitest";
import { readFileSync } from "node:fs";
import { join } from "node:path";
import { fileURLToPath } from "node:url";
import { unzipSync } from "fflate";
import { GitHub } from "../src/github";
import { Registry, resetCaches, runExamples, validateCard, loadCardText } from "../src/registry";
import { scrub } from "../src/checks";
import * as PII from "../src/pii";
import worker from "../src/index";
import { FakeGitHub, checkoutFiles } from "./fakeGithub";

const HERE = fileURLToPath(new URL(".", import.meta.url));
const ROOT = join(HERE, "..", "..");
const parity = JSON.parse(readFileSync(join(HERE, "fixtures", "parity.json"), "utf8"));
const piiParity = JSON.parse(readFileSync(join(HERE, "fixtures", "pii_parity.json"), "utf8"));
const skillsParity = JSON.parse(readFileSync(join(HERE, "fixtures", "skills_parity.json"), "utf8"));
const read = (p: string) => readFileSync(join(ROOT, p), "utf8");
const KEY = "test-key-123";

let fake: FakeGitHub;
let clock: Date;

function reg(extra: Partial<ConstructorParameters<typeof Registry>[0]> = {}) {
  return new Registry({
    gh: new GitHub("token", fake.api, fake.fetch), owner: fake.owner, repo: fake.repo, branch: "main",
    baseUrl: "https://wc.example.workers.dev", key: KEY, dailyEventLimit: 200, dailyPublishLimit: 10,
    now: () => clock, ...extra,
  });
}

beforeEach(async () => {
  resetCaches();
  fake = new FakeGitHub();
  await fake.seed(checkoutFiles());
  clock = new Date("2027-01-05T15:00:00Z");
  fake.now = () => clock;
});

describe("cards and examples", () => {
  for (const wid of ["prior-auth-letter", "claim-denial-decoder"]) {
    it(`${wid}: card is valid and every example passes its own checks`, () => {
      const files = checkoutFiles();
      const prefix = `workflows/${wid}/`;
      const folder = Object.fromEntries(Object.entries(files).filter(([p]) => p.startsWith(prefix)).map(([p, c]) => [p.slice(prefix.length), c]));
      const card = loadCardText(read(`${prefix}workflow-card.yaml`));
      expect(validateCard(card)).toEqual([]);
      const res = runExamples(card, folder);
      expect(res.length).toBeGreaterThan(0);
      expect(res.filter((r) => r.result !== "pass")).toEqual([]);
    });
  }
});

describe("same answers as the Python server on the demo cases", () => {
  for (const [name, want] of Object.entries<any>(parity)) {
    it(name, async () => {
      const dir = `demo/cases/${name}/`;
      const inputs = JSON.parse(read(dir + "inputs.json"));
      const got = await reg().checkCase(want.workflow, inputs, read(dir + "case-notes.md"));
      expect(got.verdict).toBe(want.check.verdict);
      const slim = (fs: any[]) => fs.map((f) => [f.kind, f.check, f.severity, f.message]);
      expect(slim(got.findings)).toEqual(slim(want.check.findings));
      expect(got.fit_questions_for_operator).toEqual(want.check.fit_questions_for_operator);
      expect(got.still_needs_a_person).toEqual(want.check.still_needs_a_person);
      // Flat dotted keys ("patient.name"), the way the card names its inputs, give the same answer.
      const flat = Object.fromEntries(Object.entries<any>(inputs).flatMap(([k, v]) =>
        v && typeof v === "object" && !Array.isArray(v) ? Object.entries(v).map(([kk, vv]) => [`${k}.${kk}`, vv]) : [[k, v]]));
      const dotted = await reg().checkCase(want.workflow, flat, read(dir + "case-notes.md"));
      expect(slim(dotted.findings)).toEqual(slim(want.check.findings));
      expect(dotted.verdict).toBe(want.check.verdict);
      for (const key of Object.keys(want).filter((k) => k.startsWith("grade_"))) {
        const g = await reg().gradeOutput(want.workflow, inputs, read(dir + key.slice(6)));
        expect(g.machine_verdict).toBe(want[key].machine_verdict);
        expect(g.machine_checks.map((c: any) => [c.id, c.result])).toEqual(want[key].machine_checks.map((c: any) => [c.id, c.result]));
      }
    });
  }
});

describe("teammate side against a fake GitHub", () => {
  it("search finds the right workflow", async () => {
    expect((await reg().search("prior auth letter for a biologic"))[0].id).toBe("prior-auth-letter");
    expect((await reg().search("insurer denied the claim"))[0].id).toBe("claim-denial-decoder");
  });

  it("get_workflow logs a served event and refreshes the leaderboard in one commit", async () => {
    const before = Object.keys(fake.files()).filter((p) => p.startsWith("usage/")).length;
    const r = await reg().serve("prior-auth-letter");
    expect(r.card.id).toBe("prior-auth-letter");
    const files = fake.files();
    const usage = Object.keys(files).filter((p) => p.startsWith("usage/"));
    expect(usage.length).toBe(before + 1);
    expect(usage.some((p) => /usage\/prior-auth-letter\/20270105T150000Z-served-[0-9a-f]{6}\.json$/.test(p))).toBe(true);
    expect(files["LEADERBOARD.md"]).toContain("## Most pulled");
    expect(files["leaderboard.html"]).toContain("Best feedback");
  });

  it("install returns every file laid out as a skill, plus a zip link", async () => {
    const r = await reg().install("prior-auth-letter");
    expect(r.kind).toBe("claude-skill");
    expect(r.files["SKILL.md"].text).toContain("---");
    expect(Object.keys(r.files).some((p) => p.startsWith("workflow-card/examples/"))).toBe(true);
    expect(r.download_zip).toBe(`https://wc.example.workers.dev/w/${KEY}/install/prior-auth-letter.zip`);
    const lb = await reg().leaderboard();
    expect(lb.find((x) => x.id === "prior-auth-letter")!.installed).toBeGreaterThan(0);
  });

  it("rate_workflow counts on the leaderboard, with Claude's read at half", async () => {
    const start = (await reg().leaderboard()).find((x) => x.id === "claim-denial-decoder")!.score;
    await reg().reportUse("claim-denial-decoder", "worked", "Clear on the appeal deadline", "", "claude");
    clock = new Date("2027-01-05T15:01:00Z");
    await reg().reportUse("claim-denial-decoder", "worked", "", "Ops team", "operator");
    const row = (await reg().leaderboard()).find((x) => x.id === "claim-denial-decoder")!;
    expect(row.score).toBe(start + 1.5);
  });

  it("rate_workflow drops a note that looks like it holds an identifier", async () => {
    const r = await reg().reportUse("prior-auth-letter", "partly", "Patient SSN 123-45-6789 was missing", "", "operator");
    expect(r.left_out).toContain("note");
    const event = Object.entries(fake.files()).find(([p]) => p.includes("reported-partly") && p.includes("20270105"))!;
    expect(event[1]).not.toContain("123-45-6789");
  });

  it("stops logging past the daily limit but still answers", async () => {
    const r1 = reg({ dailyEventLimit: 1 });
    await r1.serve("prior-auth-letter");
    const r = await reg({ dailyEventLimit: 1 }).serve("prior-auth-letter");
    expect(r.card.id).toBe("prior-auth-letter");
    expect(r.logging).toContain("daily limit");
    const today = Object.keys(fake.files()).filter((p) => p.includes("/20270105T"));
    expect(today.length).toBe(1);
  });
});

describe("author side", () => {
  function workflowAsFiles(wid: string) {
    const prefix = `workflows/${wid}/`;
    const files: Record<string, string> = {};
    for (const [p, c] of Object.entries(checkoutFiles()))
      if (p.startsWith(prefix) && !p.endsWith("workflow-card.yaml") && !p.endsWith("README.md")) files[p.slice(prefix.length)] = new TextDecoder().decode(c);
    return { card: read(`${prefix}workflow-card.yaml`), files };
  }

  // Adds a line to the card's summary (works for a one-line or a folded summary).
  const tweak = (card: string, words: string) => card.replace(/^(summary: .*\n(?:  .*\n)*)/m, `$1  ${words}\n`);

  it("stage builds the README and passes the examples", () => {
    const { card, files } = workflowAsFiles("claim-denial-decoder");
    const s = reg().stage(card, files);
    expect(s.result.errors).toEqual([]);
    expect(s.result.possible_secrets_or_identifiers).toEqual([]);
    expect(s.ok).toBe(true);
    expect(s.result.readme_preview).toContain("## Use it when");
  });

  it("a skill's version tag changes when one of its files does, and installing one warns the copy is frozen", async () => {
    const before = (await reg().skillFiles()).skills.find((x) => x.uri.includes("claim-denial-decoder"))!._meta["workflow-cards/version"];
    const { card, files } = workflowAsFiles("claim-denial-decoder");
    expect((await reg().publish(tweak(card, "Now versioned."), files)).ok).toBe(true);
    resetCaches();
    const after = (await reg().skillFiles()).skills.find((x) => x.uri.includes("claim-denial-decoder"))!._meta["workflow-cards/version"];
    expect(after).not.toBe(before);
    const inst = await reg().install("prior-auth-letter", false);
    expect(inst.installing_is_optional).toMatch(/^Installing is optional.*frozen/);
  });

  it("a share saves straight onto main and is live at once, with no branch or pull request", async () => {
    const { card, files } = workflowAsFiles("prior-auth-letter");
    const changed = tweak(card, "Now hosted.");
    const mainBefore = fake.refs.get("main");
    const r = await reg().publish(changed, files);
    expect(r.ok).toBe(true);
    expect(r.action).toBe("saved");
    expect(r.new_workflow).toBe(false);
    expect(fake.refs.get("main")).not.toBe(mainBefore);
    expect(fake.files("main")["workflows/prior-auth-letter/workflow-card.yaml"]).toContain("Now hosted.");
    expect([...fake.refs.keys()]).toEqual(["main"]);
    expect(fake.pulls.length).toBe(0);
    const found = await reg().search("prior auth letter now hosted");
    expect(JSON.stringify(found)).toContain("prior-auth-letter");
  });

  it("a new workflow is live at once too", async () => {
    const { card, files } = workflowAsFiles("claim-denial-decoder");
    const r = await reg().publish(card.replace(/^id: claim-denial-decoder$/m, "id: claim-denial-decoder-copy"), files);
    expect(r.ok).toBe(true);
    expect(r.new_workflow).toBe(true);
    expect(Object.keys(fake.files("main"))).toContain("workflows/claim-denial-decoder-copy/workflow-card.yaml");
  });

  it("preview and publish refuse a skill with personal information in it", async () => {
    const { card, files } = workflowAsFiles("claim-denial-decoder");
    files["payload/SKILL.md"] += "\nWorked case: Patient: Maria Gonzalez, DOB: 03/14/1984\n";
    const s = reg().stage(card, files);
    expect(s.ok).toBe(false);
    expect(s.result.possible_secrets_or_identifiers.map((h: any) => h.kind).sort()).toEqual(["Date of birth", "Person's name"]);
    expect(s.result.personal_information_scan.clean).toBe(false);
    const r = await reg().publish(card, files);
    expect(r.ok).toBe(false);
    expect(r.error).toContain("personal information");
  });

  it("publish refuses a payload with a secret in it", async () => {
    const { card, files } = workflowAsFiles("claim-denial-decoder");
    files["payload/notes.md"] = "token ghp_" + "a".repeat(36);
    const r = await reg().publish(card, files);
    expect(r.ok).toBe(false);
    expect(Object.keys(fake.files("main")).some((p) => p.endsWith("payload/notes.md"))).toBe(false);
  });

  it("publish stops at the daily limit", async () => {
    const { card, files } = workflowAsFiles("prior-auth-letter");
    const r1 = await reg({ dailyPublishLimit: 1 }).publish(tweak(card, "One."), files);
    expect(r1.ok).toBe(true);
    const r2 = await reg({ dailyPublishLimit: 1 }).publish(tweak(card, "Two."), files);
    expect(r2.ok).toBe(false);
    expect(r2.error).toContain("1 shared workflows a day");
  });
});

describe("the Worker over HTTP", () => {
  const env = { GITHUB_TOKEN: "token", ACCESS_KEY: KEY, OWNER: "F-takehome-POC", REPO: "workflow_cards", BRANCH: "main", GITHUB_API: "https://api.github.test" };
  beforeEach(() => { vi.stubGlobal("fetch", fake.fetch); });

  async function rpc(method: string, params: any = {}, key = KEY, e: any = env) {
    const r = await worker.fetch(new Request(`https://wc.example.workers.dev/mcp/${key}`, {
      method: "POST",
      headers: { "content-type": "application/json", accept: "application/json, text/event-stream", "mcp-protocol-version": "2025-06-18" },
      body: JSON.stringify({ jsonrpc: "2.0", id: 1, method, params }),
    }), e);
    return r;
  }

  it("a wrong key gets 404 and no key set refuses everything", async () => {
    expect((await rpc("tools/list", {}, "nope")).status).toBe(404);
    expect((await rpc("tools/list", {}, KEY, { ...env, ACCESS_KEY: undefined })).status).toBe(404);
  });

  it("initialize, list the eleven tools and call one", async () => {
    const init = await rpc("initialize", { protocolVersion: "2025-06-18", capabilities: {}, clientInfo: { name: "test", version: "1" } });
    expect(init.status).toBe(200);
    const initBody: any = await init.json();
    expect(initBody.result.serverInfo.name).toBe("workflow-cards");
    expect(initBody.result.instructions).toContain("check_case");
    const list: any = await (await rpc("tools/list")).json();
    expect(list.result.tools.map((t: any) => t.name).sort()).toEqual(
      ["check_case", "get_workflow", "grade_output", "install_workflow", "leaderboard", "preview_share", "rate_workflow", "scan_for_pii", "search_workflows", "share_workflow", "start_sharing"]);
    const scanned: any = await (await rpc("tools/call", { name: "scan_for_pii", arguments: { files: { "SKILL.md": "Patient: Maria Gonzalez" } } })).json();
    const scan = JSON.parse(scanned.result.content[0].text);
    expect(scan.clean).toBe(false);
    expect(scan.found[0]).toMatchObject({ file: "SKILL.md", line: 1, kind: "Person's name", match: "Mar…" });
    const call: any = await (await rpc("tools/call", { name: "search_workflows", arguments: { query: "prior auth letter for a biologic" } })).json();
    expect(JSON.parse(call.result.content[0].text)[0].id).toBe("prior-auth-letter");
    const lb: any = await (await rpc("tools/call", { name: "leaderboard", arguments: {} })).json();
    expect(JSON.parse(lb.result.content[0].text).page).toBe("https://wc.example.workers.dev/leaderboard");
  });

  it("serves the library's Claude skills exactly as the Python server does", async () => {
    const list: any = await (await rpc("skills/list")).json();
    expect(list.result.skills).toEqual(skillsParity); // incl. each skill's workflow, status and version tag
    expect(list.result).toMatchObject({ ttlMs: 20000, cacheScope: "private" });
    const uri = "skill://prior-authorization-letter/SKILL.md";
    const got: any = await (await rpc("skills/get", { uri })).json();
    expect(got.result.skill.uri).toBe(uri);
    const res: any = await (await rpc("resources/read", { uri })).json();
    const text = res.result.contents[0].text;
    expect(text).toBe(read("workflows/prior-auth-letter/payload/SKILL.md"));
    const digest = [...new Uint8Array(await crypto.subtle.digest("SHA-256", new TextEncoder().encode(text)))].map((b) => b.toString(16).padStart(2, "0")).join("");
    expect(got.result.skill.resources.find((r: any) => r.uri === uri).digest).toBe(`sha256:${digest}`);
    const card: any = await (await rpc("resources/read", { uri: "skill://prior-authorization-letter/workflow-card/workflow-card.yaml" })).json();
    expect(card.result.contents[0].text).toContain("id: prior-auth-letter");
    const missing: any = await (await rpc("skills/get", { uri: "skill://nope/SKILL.md" })).json();
    expect(missing.error.code).toBe(-32602);
    const init: any = await (await rpc("initialize", { protocolVersion: "2025-06-18", capabilities: {}, clientInfo: { name: "t", version: "1" } })).json();
    expect(init.result.capabilities.extensions).toHaveProperty(["io.modelcontextprotocol/skills"]);
  });

  it("talks about sharing, not GitHub, in everything people see", async () => {
    const list: any = await (await rpc("tools/list")).json();
    const init: any = await (await rpc("initialize", { protocolVersion: "2025-06-18", capabilities: {}, clientInfo: { name: "t", version: "1" } })).json();
    const words = /pull request|\brepo\b|\bbranch|\bcommit|\bmerge|\bgit\b/i;
    for (const t of list.result.tools) expect(t.description).not.toMatch(words);
    expect(init.result.instructions.split("How to talk about it")[0]).not.toMatch(/github/i);
    const get: any = await (await rpc("tools/call", { name: "get_workflow", arguments: { workflow_id: "prior-auth-letter" } })).json();
    const got = JSON.parse(get.result.content[0].text);
    expect(got.page).toContain("/workflows/prior-auth-letter");
    expect(got).not.toHaveProperty("registry_folder");
    expect(got.next).not.toMatch(words);
  });

  it("a share comes back as live in the library", async () => {
    const { forPeople } = await import("../src/server");
    const r = forPeople({ ok: true, workflow: "x", action: "saved", commit: "abc", folder: "https://example.test/x", new_workflow: true, files_changed: 3 });
    expect(r).toEqual(expect.objectContaining({ status: "live", page: "https://example.test/x" }));
    expect(r).not.toHaveProperty("commit");
    expect(JSON.stringify(r)).not.toMatch(/review|pull request/i);
  });

  it("a tool error comes back as an error result, not a crash", async () => {
    const call: any = await (await rpc("tools/call", { name: "get_workflow", arguments: { workflow_id: "nope" } })).json();
    expect(call.result.isError).toBe(true);
    expect(call.result.content[0].text).toContain("No workflow 'nope'");
  });

  it("serves the zip download and counts it as an install", async () => {
    const r = await worker.fetch(new Request(`https://wc.example.workers.dev/w/${KEY}/install/prior-auth-letter.zip`), env);
    expect(r.status).toBe(200);
    const files = unzipSync(new Uint8Array(await r.arrayBuffer()));
    expect(Object.keys(files)).toContain("prior-auth-letter/SKILL.md");
    expect((await worker.fetch(new Request(`https://wc.example.workers.dev/w/wrong/install/prior-auth-letter.zip`), env)).status).toBe(404);
  });

  it("serves the home page and the live leaderboard without the key", async () => {
    const home = await (await worker.fetch(new Request("https://wc.example.workers.dev/"), env)).text();
    expect(home).toContain("/mcp/&lt;access key&gt;");
    expect(home).not.toContain(KEY);
    const lb = await worker.fetch(new Request("https://wc.example.workers.dev/leaderboard"), env);
    expect(lb.status).toBe(200);
    expect(await lb.text()).toContain("Most pulled");
  });

  it("says what's missing when the secrets aren't set", async () => {
    const home = await (await worker.fetch(new Request("https://wc.example.workers.dev/"), { ...env, GITHUB_TOKEN: undefined })).text();
    expect(home).toContain("add GITHUB_TOKEN as a secret");
  });
});

describe("PII scan", () => {
  for (const [name, want] of Object.entries<any>(piiParity)) {
    it(`gives the Python server's answers: ${name}`, () => {
      const texts: Record<string, string> = want.texts ??
        Object.fromEntries(want.files.map((f: string) => [f, read(`${want.root}/${f}`)]));
      const { found, allowed } = PII.find(texts);
      expect(found).toEqual(want.found);
      expect(allowed).toEqual(want.allowed);
    });
  }

  it("every workflow in the library is clean", () => {
    for (const [name, want] of Object.entries<any>(piiParity)) if (name.startsWith("workflows/")) expect(want.found).toEqual([]);
  });

  it("rate_workflow drops a note that names a patient", async () => {
    const r = await reg().reportUse("prior-auth-letter", "worked", "Patient: Maria Gonzalez was approved", "", "operator");
    expect(r.left_out).toContain("note");
  });
});

describe("scrub", () => {
  it("catches a fine-grained token and an SSN, and leaves synthetic phone numbers alone", () => {
    expect(scrub({ a: "github_pat_" + "A1b2".repeat(10) }).length).toBe(1);
    expect(scrub({ a: "SSN 123-45-6789" }).length).toBe(1);
    expect(scrub({ a: "Call 555-0142 (synthetic)" }).length).toBe(0);
  });
});
