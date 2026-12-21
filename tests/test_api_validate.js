const assert = require("assert");
const { validate } = require("../api/publish.js");
const ok = { records_kept: 100, sc_bets: 90, sc_wager: 10, sc_payout: 9, sc_rtp_pct: 999, sc_net: 5, seed_groups: 4,
  below_100_observed: 2, gated_groups: 1, gated_below_100_observed: 1, archive_fingerprint: "a".repeat(64),
  account_key: "b".repeat(64), minhash: Array.from({ length: 64 }, (_, i) => i.toString(16).padStart(16, "0")),
  email: "x@y.z", user_id: "u", evil: 1 };
let r = validate(ok);
assert(r.clean); assert.strictEqual(r.clean.sc_net, -1); assert(Math.abs(r.clean.sc_rtp_pct - 90) < 1e-9, "rtp recomputed");
assert(!("email" in r.clean) && !("user_id" in r.clean) && !("evil" in r.clean), "unknown keys dropped");
assert.strictEqual(validate({ ...ok, sc_bets: 101 }).error, "inconsistent_counts");
assert.strictEqual(validate({ ...ok, below_100_observed: 9 }).error, "inconsistent_counts");
assert.strictEqual(validate({ ...ok, archive_fingerprint: "zz" }).error, "invalid_keys");
assert.strictEqual(validate({ ...ok, minhash: ok.minhash.slice(1) }).error, "invalid_keys");
assert.strictEqual(validate({ ...ok, sc_wager: -1 }).error, "invalid_sc_wager");
assert.strictEqual(validate({ ...ok, records_kept: "5" }).error, "invalid_records_kept");
assert.strictEqual(validate(null).error, "invalid_payload");
console.log("API VALIDATE OK");
