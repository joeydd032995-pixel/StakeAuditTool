// POST /api/publish  { payload, turnstile_token }   (+ optional Authorization: Bearer <supabase user token>)
// Verifies Cloudflare Turnstile, validates/recomputes the aggregate payload, then calls the
// publish_audit() database function, which rate-limits and de-duplicates. Direct inserts to the
// table are disabled, so this function is the only way in.
const crypto = require("crypto");

const INTS = ["records_kept", "records_dropped", "sc_bets", "gc_bets", "seed_groups", "below_100_observed",
  "below_100_reps_ge_observed", "gated_groups", "gated_below_100_observed", "catalog_t31_missing_nonces"];
const FLOATS = ["sc_wager", "sc_payout", "sc_rtp_pct", "sc_net", "below_100_null_mean", "below_100_null_sd",
  "below_100_z", "gated_below_100_z"];
const NONNEG = ["sc_wager", "sc_payout", "below_100_null_mean", "below_100_null_sd"];
const HEX64 = /^[0-9a-f]{64}$/, HEX16 = /^[0-9a-f]{16}$/;

// Returns { clean } or { error }. Unknown keys are dropped; derived values are recomputed.
function validate(p) {
  if (!p || typeof p !== "object" || Array.isArray(p)) return { error: "invalid_payload" };
  const c = { schema_version: 1 };
  for (const k of INTS) {
    const v = p[k];
    if (v == null) { c[k] = null; continue; }
    if (typeof v !== "number" || !Number.isFinite(v) || v < 0 || v > 1e12) return { error: "invalid_" + k };
    c[k] = Math.trunc(v);
  }
  for (const k of FLOATS) {
    const v = p[k];
    if (v == null) { c[k] = null; continue; }
    if (typeof v !== "number" || !Number.isFinite(v) || Math.abs(v) > 1e15) return { error: "invalid_" + k };
    if (NONNEG.includes(k) && v < 0) return { error: "invalid_" + k };
    c[k] = v;
  }
  if (typeof p.catalog_t32_exact_pairing === "boolean") c.catalog_t32_exact_pairing = p.catalog_t32_exact_pairing;
  else c.catalog_t32_exact_pairing = null;
  c.pipeline_version = String(p.pipeline_version || "unknown").slice(0, 32).replace(/[^\w.\-+]/g, "");
  // recompute derived figures from the primary ones
  if (c.sc_wager != null && c.sc_payout != null) {
    c.sc_net = c.sc_payout - c.sc_wager;
    c.sc_rtp_pct = c.sc_wager > 0 ? (c.sc_payout / c.sc_wager) * 100 : null;
  }
  // internal consistency
  if (c.records_kept == null || c.records_kept < 1) return { error: "empty_archive" };
  if (c.sc_bets != null && c.sc_bets > c.records_kept) return { error: "inconsistent_counts" };
  if (c.seed_groups != null) {
    if (c.below_100_observed != null && c.below_100_observed > c.seed_groups) return { error: "inconsistent_counts" };
    if (c.gated_groups != null && c.gated_groups > c.seed_groups) return { error: "inconsistent_counts" };
  }
  if (c.gated_groups != null && c.gated_below_100_observed != null && c.gated_below_100_observed > c.gated_groups)
    return { error: "inconsistent_counts" };
  // duplicate-detection keys: format only (the archive itself never leaves the browser)
  if (!HEX64.test(p.archive_fingerprint || "") || !HEX64.test(p.account_key || "")) return { error: "invalid_keys" };
  if (!Array.isArray(p.minhash) || p.minhash.length !== 64 || !p.minhash.every((h) => HEX16.test(h)))
    return { error: "invalid_keys" };
  if (new Set(p.minhash).size < 2 && c.records_kept > 1) return { error: "invalid_keys" };
  c.archive_fingerprint = p.archive_fingerprint; c.account_key = p.account_key; c.minhash = p.minhash;
  return { clean: c };
}

const STATUS = { sign_in_required: 401,  forbidden: 500, rate_limited: 429, duplicate_archive: 409, already_have_larger_or_equal: 409, invalid_keys: 400 };

async function handler(req, res) {
  res.setHeader("Cache-Control", "no-store");
  if (req.method !== "POST") { res.setHeader("Allow", "POST"); return res.status(405).json({ error: "method_not_allowed" }); }
  const env = process.env;
  const URL_ = (env.SUPABASE_URL || "").replace(/\/$/, ""), KEY = env.SUPABASE_ANON_KEY;
  if (!URL_ || !KEY || !env.TURNSTILE_SECRET || !env.PUBLISH_SECRET) return res.status(503).json({ error: "not_configured" });

  let body = req.body;
  if (typeof body === "string") { try { body = JSON.parse(body); } catch (e) { body = null; } }
  if (!body || typeof body !== "object") return res.status(400).json({ error: "invalid_body" });
  if (JSON.stringify(body).length > 20000) return res.status(413).json({ error: "too_large" });

  const v = validate(body.payload);
  if (v.error) return res.status(400).json({ error: v.error });

  const ip = String((req.headers["x-forwarded-for"] || "").split(",")[0] || req.headers["x-real-ip"] || "unknown").trim();
  const token = typeof body.turnstile_token === "string" ? body.turnstile_token : "";
  if (!token || token.length > 4096) return res.status(400).json({ error: "captcha_required" });
  const tv = await fetch("https://challenges.cloudflare.com/turnstile/v0/siteverify", { method: "POST",
    body: new URLSearchParams({ secret: env.TURNSTILE_SECRET, response: token, remoteip: ip }) })
    .then((r) => r.json()).catch(() => null);
  if (!tv || !tv.success) return res.status(403).json({ error: "captcha_failed" });

  let userId = null;
  const auth = req.headers.authorization || "";
  if (!auth.startsWith("Bearer ")) return res.status(401).json({ error: "sign_in_required" });
  {
    const u = await fetch(URL_ + "/auth/v1/user", { headers: { apikey: KEY, Authorization: auth } })
      .then((r) => (r.ok ? r.json() : null)).catch(() => null);
    if (!u || !u.id) return res.status(401).json({ error: "invalid_session" });
    userId = u.id;
  }

  const ipHash = crypto.createHash("sha256").update(ip + "|" + env.PUBLISH_SECRET).digest("hex");
  const r = await fetch(URL_ + "/rest/v1/rpc/publish_audit", { method: "POST",
    headers: { apikey: KEY, Authorization: "Bearer " + KEY, "Content-Type": "application/json" },
    body: JSON.stringify({ p_secret: env.PUBLISH_SECRET, p_ip_hash: ipHash, p_user_id: userId, p_payload: v.clean }) })
    .catch(() => null);
  if (!r || !r.ok) return res.status(502).json({ error: "database_unavailable" });
  const out = await r.json();
  if (!out.ok) return res.status(STATUS[out.error] || 400).json({ error: out.error });
  return res.status(201).json({ ok: true, id: out.id, merged_with_existing: !!out.merged_with_existing });
}

module.exports = handler;
module.exports.validate = validate;
