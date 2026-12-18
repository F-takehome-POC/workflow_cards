// The registry repo through the GitHub REST API: the same calls as workflow_cards/github.py, over fetch.
// The token is a Workers secret. It never comes from a tool call, so nothing a caller sends can change it.

export class GitHubError extends Error {}

export type Fetcher = (url: string, init: RequestInit) => Promise<Response>;

export type FileMap = Record<string, Uint8Array>;

const enc = new TextEncoder();

export function b64(bytes: Uint8Array): string {
  let s = "";
  for (let i = 0; i < bytes.length; i += 0x8000) s += String.fromCharCode(...bytes.subarray(i, i + 0x8000));
  return btoa(s);
}

export function unb64(s: string): Uint8Array {
  const bin = atob(s.replace(/\s/g, ""));
  const out = new Uint8Array(bin.length);
  for (let i = 0; i < bin.length; i++) out[i] = bin.charCodeAt(i);
  return out;
}

/** The sha git gives a file with these bytes, so unchanged files are skipped without uploading them. */
export async function gitBlobSha(content: Uint8Array): Promise<string> {
  const head = enc.encode(`blob ${content.length}\0`);
  const all = new Uint8Array(head.length + content.length);
  all.set(head);
  all.set(content, head.length);
  const d = new Uint8Array(await crypto.subtle.digest("SHA-1", all));
  return [...d].map((b) => b.toString(16).padStart(2, "0")).join("");
}

export class GitHub {
  calls = 0;
  constructor(private token: string, private api = "https://api.github.com", private fetcher: Fetcher = (u, i) => fetch(u, i)) {
    if (!token) throw new GitHubError("No GitHub token. Add GITHUB_TOKEN as a secret on the Worker.");
    this.api = api.replace(/\/$/, "");
  }

  async req(method: string, path: string, body?: unknown, ok = [200, 201]): Promise<any> {
    this.calls++;
    const r = await this.fetcher(this.api + path, {
      method,
      headers: {
        Authorization: `Bearer ${this.token}`,
        Accept: "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
        "User-Agent": "workflow-cards",
        ...(body !== undefined ? { "Content-Type": "application/json" } : {}),
      },
      body: body !== undefined ? JSON.stringify(body) : undefined,
    });
    const raw = await r.text();
    let data: any = {};
    try { data = raw ? JSON.parse(raw) : {}; } catch { data = { message: raw.slice(0, 300) }; }
    if (!ok.includes(r.status)) throw new GitHubError(explain(r.status, path, data));
    return data;
  }

  /** Every file under `prefix` on the branch, path -> blob sha, in one call ({} if the repo or branch is empty). */
  async listTree(owner: string, repo: string, branch: string, prefix = ""): Promise<Record<string, string>> {
    let d: any;
    try {
      d = await this.req("GET", `/repos/${owner}/${repo}/git/trees/${branch}?recursive=1`);
    } catch (e) {
      if (/GitHub (404|409)/.test(String(e))) return {};
      throw e;
    }
    const out: Record<string, string> = {};
    for (const t of d.tree ?? []) if (t.type === "blob" && t.path.startsWith(prefix)) out[t.path] = t.sha;
    return out;
  }

  async readBlobBytes(owner: string, repo: string, sha: string): Promise<Uint8Array> {
    const d = await this.req("GET", `/repos/${owner}/${repo}/git/blobs/${sha}`);
    return unb64(d.content ?? "");
  }

  async readBlob(owner: string, repo: string, sha: string): Promise<string> {
    return new TextDecoder().decode(await this.readBlobBytes(owner, repo, sha));
  }

  /** Add or replace a few files on top of the branch in one commit. `build` runs on every try, so files that
   *  depend on what's already there (the leaderboard pages) are worked out again if the branch moved. */
  async addFiles(owner: string, repo: string, build: () => Promise<FileMap>, message: string, branch = "main", tries = 4): Promise<string> {
    const base = `/repos/${owner}/${repo}`;
    let last: unknown;
    for (let attempt = 0; attempt < tries; attempt++) {
      const parent = (await this.req("GET", `${base}/git/ref/heads/${branch}`)).object.sha;
      const baseTree = (await this.req("GET", `${base}/git/commits/${parent}`)).tree.sha;
      const tree = [];
      for (const [path, content] of Object.entries(await build()).sort()) {
        const blob = await this.req("POST", `${base}/git/blobs`, { content: b64(content), encoding: "base64" });
        tree.push({ path, mode: "100644", type: "blob", sha: blob.sha });
      }
      const t = await this.req("POST", `${base}/git/trees`, { base_tree: baseTree, tree });
      const c = await this.req("POST", `${base}/git/commits`, { message, tree: t.sha, parents: [parent] });
      try {
        await this.req("PATCH", `${base}/git/refs/heads/${branch}`, { sha: c.sha, force: false });
        return c.sha;
      } catch (e) {
        if (!/GitHub (422|409)/.test(String(e))) throw e;
        last = e;
        await new Promise((r) => setTimeout(r, 300 * (attempt + 1)));
      }
    }
    throw new GitHubError(`Couldn't add to ${owner}/${repo} after ${tries} tries: ${last}`);
  }

  /** Workflow saves (commits that add or update a workflow) on `branch` since `since` (ISO time), for the daily limit. */
  async workflowSavesSince(owner: string, repo: string, branch: string, since: string): Promise<number> {
    const commits = await this.req("GET", `/repos/${owner}/${repo}/commits?sha=${branch}&since=${since}&per_page=100`);
    return (commits as any[]).filter((c) => /^(Add|Update) workflow:/.test(String(c.commit?.message ?? ""))).length;
  }
}

function explain(status: number, path: string, data: any): string {
  const hint: Record<number, string> = {
    401: "The token is invalid or expired.",
    403: "The token can't do this. It needs Contents read/write on the registry repo, and the organization may need to approve the token.",
    404: "Not found, or the token can't see it. Check the organization name and that the token's resource owner is that organization.",
    422: "GitHub rejected the request.",
  };
  return `GitHub ${status} on ${path.split("?")[0]}: ${data?.message ?? ""}. ${hint[status] ?? ""}`.trim();
}

/** Save workflows/<wid>/ = `files` straight onto `branch`: one commit that adds or replaces those files and removes
 *  the folder's files that are gone. Nothing outside the folder changes. If someone else committed first, it starts
 *  again from the new tip. If the branch already holds exactly this, nothing is written. */
export async function saveWorkflow(gh: GitHub, files: FileMap, wid: string, title: string, body: string,
  owner: string, repo: string, branch: string, tries = 4): Promise<Record<string, unknown>> {
  const prefix = `workflows/${wid}/`;
  const api = `/repos/${owner}/${repo}`;
  const after = `https://github.com/${owner}/${repo}/tree/${branch}/${prefix.replace(/\/$/, "")}`;
  let last: unknown;
  for (let attempt = 0; attempt < tries; attempt++) {
    const parent = (await gh.req("GET", `${api}/git/ref/heads/${branch}`)).object.sha;
    const baseTree = (await gh.req("GET", `${api}/git/commits/${parent}`)).tree.sha;
    const existing = await gh.listTree(owner, repo, parent, prefix);
    const entries: any[] = [];
    for (const [rel, content] of Object.entries(files).sort()) {
      if (existing[prefix + rel] === (await gitBlobSha(content))) continue;
      const blob = await gh.req("POST", `${api}/git/blobs`, { content: b64(content), encoding: "base64" });
      entries.push({ path: prefix + rel, mode: "100644", type: "blob", sha: blob.sha });
    }
    for (const path of Object.keys(existing).sort())
      if (!(path.slice(prefix.length) in files)) entries.push({ path, mode: "100644", type: "blob", sha: null });
    if (!entries.length)
      return { action: "unchanged", folder: after, note: `${owner}/${repo} already has exactly this version of ${wid}.` };
    const isNew = !Object.keys(existing).length;
    const tree = await gh.req("POST", `${api}/git/trees`, { base_tree: baseTree, tree: entries });
    const commit = await gh.req("POST", `${api}/git/commits`, { message: `${isNew ? "Add" : "Update"} workflow: ${title}\n\n${body}`, tree: tree.sha, parents: [parent] });
    try {
      await gh.req("PATCH", `${api}/git/refs/heads/${branch}`, { sha: commit.sha, force: false });
      return { action: "saved", commit: commit.sha, new_workflow: isNew, files_changed: entries.length, folder: after };
    } catch (e) {
      if (!/GitHub (422|409)/.test(String(e))) throw e;
      last = e;
      await new Promise((r) => setTimeout(r, 300 * (attempt + 1)));
    }
  }
  throw new GitHubError(`Couldn't save ${wid} to ${owner}/${repo} after ${tries} tries: ${last}`);
}
