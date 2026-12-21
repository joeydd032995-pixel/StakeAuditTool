const assert = require("assert");
process.env.SUPABASE_URL = "https://x.supabase.co"; process.env.SUPABASE_ANON_KEY = "k";
process.env.TURNSTILE_SECRET = "ts"; process.env.PUBLISH_SECRET = "ps";
const handler = require("../api/publish.js");
const payload = { records_kept: 10, sc_bets: 9, sc_wager: 10, sc_payout: 9, seed_groups: 2, below_100_observed: 1,
  archive_fingerprint: "a".repeat(64), account_key: "b".repeat(64),
  minhash: Array.from({ length: 64 }, (_, i) => i.toString(16).padStart(16, "0")) };
const mk = (body, headers = {}, method = "POST") => { const r = { status: 0, body: null, headers: {} };
  return [{ method, body, headers }, { setHeader() {}, status(c) { r.status = c; return this; }, json(b) { r.body = b; return this; } }, r]; };
let tsOk = true, rpc = { ok: true, id: 7 }, calls = [];
global.fetch = async (url, opts) => { calls.push(url);
  if (url.includes("turnstile")) return { json: async () => ({ success: tsOk }) };
  if (url.includes("/auth/v1/user")) return { ok: true, json: async () => ({ id: "uid-1" }) };
  if (url.includes("publish_audit")) { calls.rpcBody = JSON.parse(opts.body); return { ok: true, json: async () => rpc }; } };
(async () => {
  let [q, s, r] = mk({ payload, turnstile_token: "t" }, { "x-forwarded-for": "1.2.3.4, 5.6.7.8", authorization: "Bearer jwt" }); await handler(q, s);
  assert.strictEqual(r.status, 201); assert.strictEqual(calls.rpcBody.p_user_id, "uid-1");
  assert(calls.rpcBody.p_ip_hash.length === 64 && !JSON.stringify(calls.rpcBody).includes("1.2.3.4"), "ip hashed");
  [q, s, r] = mk({ payload, turnstile_token: "t" }, { authorization: "Bearer jwt" }); await handler(q, s);
  assert.strictEqual(calls.rpcBody.p_user_id, "uid-1");
  tsOk = false; [q, s, r] = mk({ payload, turnstile_token: "t" }, { authorization: "Bearer jwt" }); await handler(q, s); assert.strictEqual(r.status, 403);
  tsOk = true; [q, s, r] = mk({ payload }, { authorization: "Bearer jwt" }); await handler(q, s); assert.strictEqual(r.status, 400);
  [q, s, r] = mk({ payload, turnstile_token: "t" }); await handler(q, s); assert.strictEqual(r.status, 401);
  rpc = { ok: false, error: "duplicate_archive" }; [q, s, r] = mk({ payload, turnstile_token: "t" }, { authorization: "Bearer jwt" }); await handler(q, s);
  assert.strictEqual(r.status, 409); assert.strictEqual(r.body.error, "duplicate_archive");
  rpc = { ok: false, error: "rate_limited" }; [q, s, r] = mk({ payload, turnstile_token: "t" }, { authorization: "Bearer jwt" }); await handler(q, s); assert.strictEqual(r.status, 429);
  [q, s, r] = mk({ payload: { ...payload, minhash: [] }, turnstile_token: "t" }, { authorization: "Bearer jwt" }); await handler(q, s); assert.strictEqual(r.status, 400);
  [q, s, r] = mk(null, {}, "GET"); await handler(q, s); assert.strictEqual(r.status, 405);
  delete process.env.TURNSTILE_SECRET; [q, s, r] = mk({ payload, turnstile_token: "t" }, { authorization: "Bearer jwt" }); await handler(q, s); assert.strictEqual(r.status, 503);
  console.log("API HANDLER OK");
})();
