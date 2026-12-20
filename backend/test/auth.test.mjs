// End-to-end auth tests: real Express server, real Postgres, real RS256 tokens.
// Clerk, S3 and the AI service are faked by one local HTTP server.
// Run: TEST_DATABASE_URL=postgresql://localhost:PORT/DB npm run test:backend
// The database must be local and disposable: the tests insert and delete rows.
import { test, before, after } from "node:test";
import assert from "node:assert/strict";
import { spawn } from "node:child_process";
import { generateKeyPairSync } from "node:crypto";
import http from "node:http";
import os from "node:os";
import fs from "node:fs";
import path from "node:path";
import jwt from "jsonwebtoken";
import pg from "pg";

const DB = process.env.TEST_DATABASE_URL;
if (!DB) throw new Error("Set TEST_DATABASE_URL to a disposable local database.");
if (!["localhost", "127.0.0.1"].includes(new URL(DB).hostname)) {
  throw new Error("TEST_DATABASE_URL must be local.");
}

const PORT = 5999;
const BASE = `http://127.0.0.1:${PORT}`;
const pemOpts = {
  modulusLength: 2048,
  publicKeyEncoding: { type: "spki", format: "pem" },
  privateKeyEncoding: { type: "pkcs8", format: "pem" },
};
const good = generateKeyPairSync("rsa", pemOpts);
const attacker = generateKeyPairSync("rsa", pemOpts);

const token = (sub, { key = good.privateKey, exp = 300 } = {}) => {
  const now = Math.floor(Date.now() / 1000);
  return jwt.sign(
    { sub, sid: `sess_${sub}`, iss: "https://test.clerk.accounts.dev",
      iat: now - 400, nbf: now - 400, exp: now + exp, v: 2 },
    key, { algorithm: "RS256", keyid: "ins_test" });
};
const call = (method, url, { as, auth, body, form } = {}) => {
  const headers = {};
  if (as) headers.authorization = `Bearer ${token(as)}`;
  if (auth) headers.authorization = `Bearer ${auth}`;
  if (body) headers["content-type"] = "application/json";
  return fetch(BASE + url, { method, headers, body: form ?? (body && JSON.stringify(body)) });
};

const seen = [];
const ALICE = "user_alice", BOB = "user_bob";
let server, fake, pool, tmp, noteId, taskId;

before(async () => {
  fake = http.createServer((req, res) => {
    req.resume();
    req.on("end", () => {
      seen.push({ method: req.method, url: req.url, token: req.headers["x-ai-service-token"] });
      res.setHeader("content-type", "application/json");
      if (req.url.startsWith("/v1/users/")) {
        const id = req.url.split("/")[3].split("?")[0];
        return res.end(JSON.stringify({ object: "user", id, first_name: "Real", primary_email_address_id: "e1",
          email_addresses: [{ object: "email_address", id: "e1", email_address: `${id}@verified.test`, linked_to: [] }],
          phone_numbers: [], web3_wallets: [], external_accounts: [] }));
      }
      if (req.url === "/api/query/") return res.end('{"answer":"ok","sources":[]}');
      if (req.url === "/api/tasks/generate")
        return res.end('{"tasks":[{"title":"T","description":"D","due_date":"2030-01-01","priority":"low"}]}');
      res.end("{}");
    });
  });
  await new Promise((r) => fake.listen(0, "127.0.0.1", r));
  const fakeUrl = `http://127.0.0.1:${fake.address().port}`;

  tmp = fs.mkdtempSync(path.join(os.tmpdir(), "chronel-test-"));
  server = spawn(process.execPath, [path.resolve("backend/src/server.js")], {
    cwd: tmp, // no .env here, so real credentials are never loaded
    env: {
      PATH: process.env.PATH, PORT: String(PORT), DATABASE_URL: DB,
      CLERK_PUBLISHABLE_KEY: "pk_test_" + Buffer.from("test.clerk.accounts.dev$").toString("base64"),
      CLERK_SECRET_KEY: "sk_test_fake", CLERK_JWT_KEY: good.publicKey, CLERK_API_URL: fakeUrl,
      AI_SERVICE_URL: fakeUrl, AI_SERVICE_TOKEN: "test-token",
      AWS_ENDPOINT_URL: fakeUrl, AWS_ACCESS_KEY_ID: "x", AWS_SECRET_ACCESS_KEY: "x",
      AWS_BUCKET_NAME: "testbucket", AWS_REGION: "us-east-1",
    },
  });
  let log = "";
  server.stdout.on("data", (d) => (log += d));
  server.stderr.on("data", (d) => (log += d));
  for (let i = 0; ; i++) {
    if (await fetch(BASE).then((r) => r.ok, () => false)) break;
    if (i > 100 || server.exitCode !== null) throw new Error("server did not start:\n" + log);
    await new Promise((r) => setTimeout(r, 100));
  }
  pool = new pg.Pool({ connectionString: DB });
  for (const u of [ALICE, BOB]) {
    const r = await call("POST", "/api/users/sync", { as: u, body: { clerkId: "user_spoofed", email: "spoof@evil.test" } });
    assert.equal(r.status, 200, await r.text() + log);
  }
  const uid = (await pool.query("SELECT id FROM users WHERE clerk_id=$1", [ALICE])).rows[0].id;
  noteId = (await pool.query("INSERT INTO notes (user_id,title,file_key,file_url) VALUES ($1,'n','k.pdf','u') RETURNING id", [uid])).rows[0].id;
  taskId = (await pool.query("INSERT INTO tasks (user_id,title,status) VALUES ($1,'t','pending') RETURNING id", [uid])).rows[0].id;
});

after(async () => {
  server?.kill();
  await pool?.query("DELETE FROM tasks WHERE user_id IN (SELECT id FROM users WHERE clerk_id = ANY($1))", [[ALICE, BOB]]);
  await pool?.query("DELETE FROM users WHERE clerk_id = ANY($1)", [[ALICE, BOB]]);
  await pool?.end();
  fake?.closeAllConnections();
  fake?.close();
  if (tmp) fs.rmSync(tmp, { recursive: true });
});

const routes = () => [
  ["GET", "/api/notes"], ["GET", `/api/notes/${noteId}/url`], ["DELETE", `/api/notes/${noteId}`],
  ["POST", "/api/notes/upload"], ["GET", "/api/tasks"], ["POST", "/api/tasks"],
  ["PUT", `/api/tasks/${taskId}`], ["DELETE", `/api/tasks/${taskId}`],
  ["PATCH", `/api/tasks/${taskId}/status`], ["POST", "/api/users/sync"],
  ["POST", "/api/ai/query"], ["POST", "/api/ai/generate-tasks"],
];

test("every API route rejects missing, forged and expired tokens", async () => {
  const bad = { missing: undefined, garbage: "abc",
    forged: token(ALICE, { key: attacker.privateKey }), expired: token(ALICE, { exp: -120 }) };
  for (const [m, u] of routes())
    for (const [name, auth] of Object.entries(bad))
      assert.equal((await call(m, u, { auth })).status, 401, `${name} ${m} ${u}`);
});

test("a clerk_id in the query string is ignored", async () => {
  const r = await call("GET", `/api/notes?clerk_id=${ALICE}`, { as: BOB });
  assert.deepEqual(await r.json(), []);
});

test("another user cannot touch Alice's notes or tasks", async () => {
  const aiCalls = seen.length;
  const body = { note_id: noteId, question: "q", title: "x", status: "completed" };
  for (const [m, u] of routes().filter(([, u]) => /\d|\/ai\//.test(u)))
    assert.equal((await call(m, u, { as: BOB, body: m === "GET" ? undefined : body })).status, 404, `${m} ${u}`);
  assert.equal(seen.length, aiCalls, "no S3 or AI call may happen");
  assert.equal((await pool.query("SELECT status FROM tasks WHERE id=$1", [taskId])).rows[0].status, "pending");
});

test("malformed ids are 404", async () => {
  for (const id of ["abc", "0", "-1", "1.5", "99999999999"])
    assert.equal((await call("DELETE", `/api/notes/${id}`, { as: ALICE })).status, 404, id);
  for (const note_id of [null, {}, "x"])
    assert.equal((await call("POST", "/api/ai/query", { as: ALICE, body: { note_id, question: "q" } })).status, 404);
});

test("identity comes from Clerk, not the request body", async () => {
  const { rows } = await pool.query("SELECT email FROM users WHERE clerk_id=$1", [ALICE]);
  assert.equal(rows[0].email, `${ALICE}@verified.test`);
  assert.equal((await pool.query("SELECT 1 FROM users WHERE clerk_id='user_spoofed'")).rowCount, 0);
});

test("upload ignores a client-supplied S3 key", async () => {
  const form = new FormData();
  form.append("file", new Blob(["x"], { type: "application/pdf" }), "../My File.pdf");
  form.append("title", "t");
  form.append("s3Key", `${ALICE}/notes/stolen.pdf`);
  const r = await call("POST", "/api/notes/upload", { as: BOB, form });
  assert.equal(r.status, 201);
  assert.match((await r.json()).file_key, /^user_bob\/notes\/[0-9a-f-]{36}-[a-z0-9_-]+\.pdf$/);
});

test("the owner can use everything, and AI calls carry the token", async () => {
  assert.equal((await (await call("GET", "/api/notes", { as: ALICE })).json()).length, 1);
  assert.equal((await call("GET", `/api/notes/${noteId}/url`, { as: ALICE })).status, 200);
  const q = await call("POST", "/api/ai/query", { as: ALICE, body: { note_id: noteId, question: "q" } });
  assert.equal((await q.json()).answer, "ok");
  assert.equal((await call("POST", "/api/ai/generate-tasks", { as: ALICE, body: { note_id: noteId } })).status, 201);
  assert.equal((await call("POST", "/api/tasks", { as: ALICE, body: { title: "new" } })).status, 200);
  assert.equal((await call("PATCH", `/api/tasks/${taskId}/status`, { as: ALICE, body: { status: "completed" } })).status, 200);
  assert.equal((await call("PUT", `/api/tasks/${taskId}`, { as: ALICE, body: { title: "y", status: "pending" } })).status, 200);
  assert.equal((await call("DELETE", `/api/tasks/${taskId}`, { as: ALICE })).status, 204);
  assert.equal((await call("DELETE", `/api/notes/${noteId}`, { as: ALICE })).status, 204);
  const ai = seen.filter((s) => s.url.startsWith("/api/"));
  for (const u of ["/api/query/", "/api/tasks/generate", "/api/pdf/process", `/api/pdf/${noteId}`])
    assert.ok(ai.some((s) => s.url === u && s.token === "test-token"), u);
});
