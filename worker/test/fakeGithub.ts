// An in-memory GitHub with the handful of REST endpoints the Worker uses (git data, refs, pulls), seeded from this
// checkout. Pass `fake.fetch` as the GitHub client's fetcher, or install it as globalThis.fetch.
import { readdirSync, readFileSync, statSync } from "node:fs";
import { join, relative } from "node:path";
import { fileURLToPath } from "node:url";
import { b64, gitBlobSha, unb64 } from "../src/github";

type Commit = { tree: string; parents: string[]; message: string; date: string };

export class FakeGitHub {
  blobs = new Map<string, Uint8Array>();
  trees = new Map<string, Record<string, string>>();
  commits = new Map<string, Commit>();
  refs = new Map<string, string>();
  pulls: any[] = [];
  requests: string[] = [];
  now: () => Date = () => new Date();
  private n = 0;

  constructor(public owner = "F-takehome-POC", public repo = "workflow_cards", public api = "https://api.github.test") {}

  private id(): string { return (++this.n).toString(16).padStart(40, "0"); }

  /** Make `branch` a single commit holding every given file. */
  async seed(files: Record<string, Uint8Array>, branch = "main"): Promise<void> {
    const tree: Record<string, string> = {};
    for (const [p, c] of Object.entries(files)) {
      const sha = await gitBlobSha(c);
      this.blobs.set(sha, c);
      tree[p] = sha;
    }
    const t = this.id();
    this.trees.set(t, tree);
    const c = this.id();
    this.commits.set(c, { tree: t, parents: [], message: "seed", date: "2000-01-01T00:00:00Z" });
    this.refs.set(branch, c);
  }

  /** Files on a branch, path -> text. */
  files(branch = "main"): Record<string, string> {
    const tree = this.trees.get(this.commits.get(this.refs.get(branch)!)!.tree)!;
    return Object.fromEntries(Object.entries(tree).map(([p, s]) => [p, new TextDecoder().decode(this.blobs.get(s)!)]));
  }

  fetch = async (url: string | URL | Request, init: RequestInit = {}): Promise<Response> => {
    const u = new URL(typeof url === "string" ? url : url instanceof URL ? url.href : url.url);
    if (!u.href.startsWith(this.api)) return new Response("not the fake GitHub", { status: 599 });
    const method = (init.method ?? "GET").toUpperCase();
    const auth = new Headers(init.headers).get("authorization");
    if (!auth?.startsWith("Bearer ")) return json(401, { message: "Requires authentication" });
    const path = u.pathname;
    this.requests.push(`${method} ${path}`);
    const base = `/repos/${this.owner}/${this.repo}`;
    if (!path.startsWith(base)) return json(404, { message: "Not Found" });
    const rest = path.slice(base.length);
    const body = init.body ? JSON.parse(String(init.body)) : {};
    let m: RegExpMatchArray | null;

    if (method === "GET" && (m = rest.match(/^\/git\/trees\/(.+)$/))) {
      const c = this.refs.get(m[1]) ?? m[1];
      const commit = this.commits.get(c);
      if (!commit) return json(404, { message: "Not Found" });
      const tree = this.trees.get(commit.tree)!;
      return json(200, { tree: Object.entries(tree).map(([p, s]) => ({ path: p, type: "blob", sha: s })) });
    }
    if (method === "GET" && (m = rest.match(/^\/git\/blobs\/(\w+)$/))) {
      const b = this.blobs.get(m[1]);
      return b ? json(200, { content: b64(b), encoding: "base64" }) : json(404, { message: "Not Found" });
    }
    if (method === "GET" && (m = rest.match(/^\/git\/ref\/heads\/(.+)$/))) {
      const c = this.refs.get(m[1]);
      return c ? json(200, { object: { sha: c } }) : json(404, { message: "Not Found" });
    }
    if (method === "GET" && (m = rest.match(/^\/git\/commits\/(\w+)$/))) {
      const c = this.commits.get(m[1]);
      return c ? json(200, { tree: { sha: c.tree } }) : json(404, { message: "Not Found" });
    }
    if (method === "POST" && rest === "/git/blobs") {
      const bytes = unb64(body.content);
      const sha = await gitBlobSha(bytes);
      this.blobs.set(sha, bytes);
      return json(201, { sha });
    }
    if (method === "POST" && rest === "/git/trees") {
      const tree = { ...(this.trees.get(body.base_tree) ?? {}) };
      for (const e of body.tree) {
        if (e.sha === null) delete tree[e.path];
        else tree[e.path] = e.sha;
      }
      const t = this.id();
      this.trees.set(t, tree);
      return json(201, { sha: t });
    }
    if (method === "POST" && rest === "/git/commits") {
      const c = this.id();
      this.commits.set(c, { tree: body.tree, parents: body.parents, message: body.message, date: this.now().toISOString().replace(/\.\d{3}Z$/, "Z") });
      return json(201, { sha: c });
    }
    if (method === "PATCH" && (m = rest.match(/^\/git\/refs\/heads\/(.+)$/))) {
      const cur = this.refs.get(m[1]);
      if (cur && !this.commits.get(body.sha)?.parents.includes(cur)) return json(422, { message: "Update is not a fast forward" });
      this.refs.set(m[1], body.sha);
      return json(200, { object: { sha: body.sha } });
    }
    if (method === "POST" && rest === "/git/refs") {
      const name = String(body.ref).replace(/^refs\/heads\//, "");
      if (this.refs.has(name)) return json(422, { message: "Reference already exists" });
      this.refs.set(name, body.sha);
      return json(201, { ref: body.ref });
    }
    if (method === "POST" && rest === "/pulls") {
      const number = this.pulls.length + 1;
      const pr = { number, html_url: `https://github.com/${this.owner}/${this.repo}/pull/${number}`, head: { ref: body.head }, base: { ref: body.base },
        title: body.title, body: body.body, created_at: this.now().toISOString().replace(/\.\d{3}Z$/, "Z") };
      this.pulls.push(pr);
      return json(201, pr);
    }
    if (method === "GET" && rest === "/pulls") return json(200, [...this.pulls].reverse());
    if (method === "GET" && rest === "/commits") {
      const since = u.searchParams.get("since") ?? "";
      const out: any[] = [];
      for (let c = this.refs.get(u.searchParams.get("sha") ?? "main"); c; c = this.commits.get(c)?.parents[0]) {
        const commit = this.commits.get(c)!;
        if (commit.date >= since) out.push({ sha: c, commit: { message: commit.message, committer: { date: commit.date } } });
      }
      return json(200, out);
    }
    return json(404, { message: `fake GitHub has no ${method} ${rest}` });
  };
}

function json(status: number, data: unknown): Response {
  return new Response(JSON.stringify(data), { status, headers: { "content-type": "application/json" } });
}

/** The registry files from this checkout: workflows/, spec/ and usage/. */
export function checkoutFiles(root = fileURLToPath(new URL("../..", import.meta.url))): Record<string, Uint8Array> {
  const out: Record<string, Uint8Array> = {};
  const walk = (dir: string) => {
    for (const name of readdirSync(dir)) {
      if (name === "__pycache__" || name.startsWith(".")) continue;
      const p = join(dir, name);
      if (statSync(p).isDirectory()) walk(p);
      else out[relative(root, p)] = new Uint8Array(readFileSync(p));
    }
  };
  for (const d of ["workflows", "spec", "usage"]) walk(join(root, d));
  return out;
}
