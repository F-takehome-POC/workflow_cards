// Serves the fake GitHub over HTTP so `wrangler dev` can talk to it: npx tsx test/serveFake.ts [port]
import { createServer } from "node:http";
import { FakeGitHub, checkoutFiles } from "./fakeGithub";

const port = Number(process.argv[2] ?? 8788);
const fake = new FakeGitHub(undefined, undefined, `http://127.0.0.1:${port}`);
await fake.seed(checkoutFiles());
createServer(async (req, res) => {
  const chunks: Buffer[] = [];
  for await (const c of req) chunks.push(c as Buffer);
  const r = await fake.fetch(`http://127.0.0.1:${port}${req.url}`, {
    method: req.method, headers: req.headers as Record<string, string>, body: chunks.length ? Buffer.concat(chunks).toString() : undefined,
  });
  res.writeHead(r.status, { "content-type": "application/json" });
  res.end(await r.text());
}).listen(port, () => console.log(`fake GitHub on ${port}`));
