// Cloudflare Worker entry point for the hosted workflow-cards MCP server.
//
//   /                              what this is, and how to connect (no key shown)
//   /leaderboard                   the live leaderboard page, read from the registry repo
//   /mcp/<ACCESS_KEY>              the remote MCP endpoint (Streamable HTTP); add this URL to Claude as a connector
//   /w/<ACCESS_KEY>/install/<id>.zip   a workflow as a zip, ready to upload as a skill
//
// Secrets (set in Cloudflare, never in the repo): GITHUB_TOKEN, ACCESS_KEY.

import { WebStandardStreamableHTTPServerTransport } from "@modelcontextprotocol/sdk/server/webStandardStreamableHttp.js";
import { GitHub, GitHubError } from "./github";
import { Registry, ToolError } from "./registry";
import { buildServer } from "./server";

export interface Env {
  GITHUB_TOKEN?: string;
  ACCESS_KEY?: string;
  OWNER: string;
  REPO: string;
  BRANCH: string;
  GITHUB_API?: string;
  DAILY_EVENT_LIMIT?: string;
  DAILY_PUBLISH_LIMIT?: string;
}

function registry(env: Env, url: URL, key: string): Registry {
  return new Registry({
    gh: new GitHub(env.GITHUB_TOKEN ?? "", env.GITHUB_API || "https://api.github.com", (u, i) => fetch(u, i)),
    owner: env.OWNER, repo: env.REPO, branch: env.BRANCH || "main",
    baseUrl: url.origin, key,
    dailyEventLimit: Number(env.DAILY_EVENT_LIMIT) || 200,
    dailyPublishLimit: Number(env.DAILY_PUBLISH_LIMIT) || 10,
  });
}

/** Compares two strings in time that doesn't depend on where they differ. */
function sameKey(a: string, b: string): boolean {
  const x = new TextEncoder().encode(a), y = new TextEncoder().encode(b);
  let diff = x.length ^ y.length;
  for (let i = 0; i < Math.max(x.length, y.length); i++) diff |= (x[i] ?? 0) ^ (y[i] ?? 0);
  return diff === 0;
}

const notFound = () => new Response("Not found", { status: 404 });
const html = (body: string, status = 200) => new Response(body, { status, headers: { "content-type": "text/html; charset=utf-8" } });

function setupProblem(env: Env): string | null {
  const missing = [!env.GITHUB_TOKEN && "GITHUB_TOKEN", !env.ACCESS_KEY && "ACCESS_KEY"].filter(Boolean);
  return missing.length ? `This server isn't set up yet: add ${missing.join(" and ")} as a secret in the Worker's settings.` : null;
}

function homePage(env: Env, url: URL, problem: string | null): string {
  return `<!doctype html><html lang=en><meta charset=utf-8><meta name=viewport content="width=device-width,initial-scale=1">
<title>Workflow cards</title>
<style>body{font:16px/1.55 system-ui,sans-serif;max-width:720px;margin:48px auto;padding:0 16px;color:#1d1d1f}code{background:#f3f3f3;padding:2px 5px;border-radius:4px}a{color:#0a58ca}</style>
<h1>Workflow cards</h1>
<p>A remote MCP server that lets a teammate find, check, run and rate an AI workflow someone else wrote.
Every workflow lives in <a href="https://github.com/${env.OWNER}/${env.REPO}">${env.OWNER}/${env.REPO}</a>.</p>
${problem ? `<p><b>${problem}</b></p>` : ""}
<p><b>Connect:</b> in Claude, open Settings, then Plugins (Connectors in older Claude apps), and add a custom connector with the URL
<code>${url.origin}/mcp/&lt;access key&gt;</code>. The access key comes from whoever runs this demo. If you copied the address from an
email, check it starts with <code>${url.origin}</code>: some mail apps wrap links in a redirect.</p>
<p><a href="/leaderboard">Leaderboard</a></p>
<p>Demo only, with synthetic data. Don't send real patient information.</p></html>`;
}

export default {
  async fetch(request: Request, env: Env): Promise<Response> {
    const url = new URL(request.url);
    const parts = url.pathname.split("/").filter(Boolean);
    const problem = setupProblem(env);

    if (parts.length === 0) return html(homePage(env, url, problem));

    if (parts[0] === "leaderboard" && parts.length === 1) {
      if (!env.GITHUB_TOKEN) return html(homePage(env, url, problem), 503);
      try {
        const reg = registry(env, url, "");
        return html(reg.render(await reg.leaderboard(), "the usage/ folder, read live")[1]);
      } catch (e) {
        return html(`<p>Couldn't read the registry: ${String((e as Error).message).replace(/</g, "&lt;")}</p>`, 502);
      }
    }

    // Everything else needs the access key in the path. With no key set, nothing past here answers.
    if (parts[0] === "mcp" && parts.length === 2) {
      if (!env.ACCESS_KEY || !sameKey(decodeURIComponent(parts[1]), env.ACCESS_KEY)) return notFound();
      if (problem) return Response.json({ error: problem }, { status: 503 });
      if (request.method === "GET" || request.method === "DELETE") {
        // Stateless server: no event stream to resume and no session to end.
        return new Response(null, { status: 405, headers: { allow: "POST" } });
      }
      const transport = new WebStandardStreamableHTTPServerTransport({ sessionIdGenerator: undefined, enableJsonResponse: true });
      const server = buildServer(registry(env, url, env.ACCESS_KEY));
      await server.connect(transport);
      return transport.handleRequest(request);
    }

    if (parts[0] === "w" && parts.length === 4 && parts[2] === "install" && parts[3].endsWith(".zip")) {
      if (!env.ACCESS_KEY || !sameKey(decodeURIComponent(parts[1]), env.ACCESS_KEY)) return notFound();
      if (problem) return new Response(problem, { status: 503 });
      const wid = parts[3].slice(0, -4);
      if (!/^[a-z0-9][a-z0-9-]*$/.test(wid)) return notFound();
      try {
        const zip = await registry(env, url, env.ACCESS_KEY).zip(wid);
        return new Response(zip, { headers: { "content-type": "application/zip", "content-disposition": `attachment; filename="${wid}.zip"` } });
      } catch (e) {
        if (e instanceof ToolError) return new Response(e.message, { status: 404 });
        if (e instanceof GitHubError) return new Response(e.message, { status: 502 });
        throw e;
      }
    }

    return notFound();
  },
};
