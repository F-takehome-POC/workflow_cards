// Calls a running server the way Claude does, with the official MCP client.
// npx tsx test/smoke.ts https://<worker>/mcp/<ACCESS_KEY>
import { Client } from "@modelcontextprotocol/sdk/client/index.js";
import { StreamableHTTPClientTransport } from "@modelcontextprotocol/sdk/client/streamableHttp.js";
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";

const url = process.argv[2];
if (!url) { console.error("usage: npx tsx test/smoke.ts <server url>"); process.exit(2); }
const root = fileURLToPath(new URL("../..", import.meta.url));
const client = new Client({ name: "smoke", version: "1" });
await client.connect(new StreamableHTTPClientTransport(new URL(url)));
const call = async (name: string, args: Record<string, unknown> = {}) => {
  const r: any = await client.callTool({ name, arguments: args });
  const out = JSON.parse(r.content[0].text);
  if (r.isError) throw new Error(`${name}: ${out.error}`);
  return out;
};
const tools = (await client.listTools()).tools.map((t) => t.name);
console.log("tools:", tools.length, tools.join(", "));
const hits = await call("search_workflows", { query: "prior auth letter for a biologic" });
console.log("search ->", hits[0].id, hits[0].track_record);
const card = await call("get_workflow", { workflow_id: "prior-auth-letter" });
console.log("get_workflow ->", card.card.name, card.logging ?? "(logged)");
const inputs = JSON.parse(readFileSync(root + "demo/cases/2-messy/inputs.json", "utf8"));
const chk = await call("check_case", { workflow_id: "prior-auth-letter", inputs, case_notes: readFileSync(root + "demo/cases/2-messy/case-notes.md", "utf8") });
console.log("check_case (messy) ->", chk.verdict, `${chk.findings.length} findings`);
const g = await call("grade_output", { workflow_id: "prior-auth-letter", inputs, output: readFileSync(root + "demo/cases/2-messy/naive-draft.md", "utf8") });
console.log("grade_output (naive draft) ->", g.machine_verdict);
const inst = await call("install_workflow", { workflow_id: "prior-auth-letter" });
console.log("install ->", inst.kind, Object.keys(inst.files).length, "files,", inst.download_zip.replace(/\/w\/[^/]+\//, "/w/<key>/"));
const rep = await call("rate_workflow", { workflow_id: "prior-auth-letter", outcome: "partly", note: "Caught the dose conflict", reported_by: "claude" });
console.log("rate_workflow ->", rep.recorded ? "recorded" : `not recorded: ${rep.not_recorded_because ?? rep.error}`);
const lb = await call("leaderboard");
console.log("leaderboard ->", lb.most_pulled.map((r: any) => `${r.id} ${r.pulls} pulls`).join("; "), "|", lb.best_feedback.map((r: any) => `${r.id} ${r.score}`).join("; "));
const zip = await fetch(inst.download_zip);
console.log("zip download ->", zip.status, (await zip.arrayBuffer()).byteLength, "bytes");
await client.close();
