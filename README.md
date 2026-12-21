# Stake.us Seed-Distribution Audit Pipeline

A clean, deterministic, local-only seed-distribution audit tool.
Plug in a player's Stake.us archive, run one command, and get a
structured report of the uploaded data vs fair dealing: how the
dealt seed groups actually returned, against what uniform random
seed assignment would produce. It contains no player's data or
results — every figure in a report comes from the archive supplied
to that run.

**Version 1.3.0.** Python 3.10+, one dependency: `numpy`.
No network calls. Nothing leaves the machine.

## Quick start

```bash
pip install -r requirements.txt

# Primary input: directory of daily archive JSON files as downloaded
# from stake.us/my-bets/archive (no server seeds needed)
python -m stake_audit \
    --input path/to/archive-json-dir \
    --out path/to/output-dir

# Or a pre-parsed CSV (see input spec below)
python -m stake_audit --input bets.csv --out path/to/output-dir

# Self-test on the bundled synthetic fixtures (fair + planted-cold;
# no real player data involved)
python tests/selftest.py
```

Outputs in `--out`:

- `report.json` — every figure, machine-readable, with pipeline
  version, RNG seeds, input file SHA-256 hashes and run timestamp.
  Same input + same seeds → identical `report.json` except timestamp.
- `report.txt` — human-readable Account Seed Distribution Report
  for the uploaded archive, opening with a plain-language verdict:
  uploaded data vs fair dealing.
- `seed_groups.csv` — per-seed-group table (8-char hash prefixes only).

## Inputs

### Archive JSON (primary)

One JSON file per archive day, exactly as downloaded from
`stake.us/my-bets/archive`. Each file is a JSON array of records with
a `data` object (`gameName`, `currency`, `amount`, `payout`,
`clientSeed`, `nonce`, `serverSeedHash`, per-game `state…`) and a
`created_at` timestamp. `--input` accepts directories (all `*.json`
inside), individual files, and can be repeated to combine download
sessions. Records are deduplicated on record id, so overlapping
downloads are safe.

### CSV

Header row required:

```
created_at,game,currency,amount,payout,clientSeed,nonce,serverSeedHash
```

Optional columns: `id`, `cfg`, `state_json`.

- `cfg` — exact config/target stratum, e.g. `dice:above:50.5`,
  `limbo:3`, `mines:5`, `Moles:3`, `plinko:high:16`, `keno:classic:10`.
  When absent it is derived from `state_json` when possible; bets with
  neither are stratified by game alone (headline count still exact,
  null slightly less sharp).
- `state_json` — JSON object: the bare per-game state
  (`{"target": 50.5, "condition": "above", ...}`) or wrapped
  (`{"stateDice": {...}}`).

### Currency and data rules

`currency` values are `sweeps` (SC) and `gold` (GC). They are **never
mixed**: seed-distribution analysis is SC-only, GC is summarized
separately. Bets with no server-seed hash form the no-seed group (included
in whole-archive counts).
Zero-amount bets are handled; row order is never assumed
chronological.

## Pipeline stages

1. **Ingest + validate** — record count, date range, dedupe on record
   id, schema/data-quality report (missing fields, nonce interior
   gaps and duplicates per seed pair, distinct seeds).
2. **Archive totals** — games, SC bets/wager/payout/RTP/net, per-game
   table, GC summary.
3. **Seed-group table** — per server-seed-hash group (8-char prefix in
   reports): bets/wager/payout/RTP, gated subset (≥20 bets + ≥20 SC).
4. **Stratified shuffle null** (default 200 reps) — permute payout
   multipliers within each exact game+config/target stratum, aggregate
   by group. Below-100/98/97.75% counts vs null mean ± SD, z, reps
   ≥ observed; gated variant; band distribution; per-game
   below-100% z (gated per game); threshold z-scan 100% → 85%.
5. **Temporal patterns** — split-half by bet count and by wager;
   per-seed chronological deciles (below-100% counts + median RTP);
   multi-day first/second clock-time halves. All against the same
   permutation reps. Plus tests **T15** cumulative crossings
   (cumulative below-100% count vs chronological seed order, z=2/z=3
   crossing points, peak z), **T16** formal goodness-of-fit (K-S D,
   Anderson-Darling A², band chi-square, Monte Carlo p from the same
   reps, gated variant too) and **T17** Fisher combined per-game
   p-values (limbo+dice+Moles and all games; shared-seeds
   non-independence caveat printed in the report).
5b. **Elimination and confound tests T18/T20/T22/T23/T26/T31/T32/T33/T35/T48** —
   ordering tests (runs, Mann-Kendall, changepoint); stopping-rule
   simulations and stop-cold decile signature; stake-weighting and
   hour/day-of-week confound checks; GC-currency slice; account
   total vs stated edge (expected vs actual loss, excess, sigma, z —
   stated plainly either way); seed-end truncation recounts; plus
   nonce completeness per seed pair
   (interior missing nonces, max gap, coverage, all-win/all-loss
   sensitivity on the below-100% count); client/server seed pairing
   structure (counts, 1:1 check, mid-server-seed client changes);
6. **Report** — `report.json` + `report.txt` + `seed_groups.csv`.

Useful flags: `--reps`, `--rng-seed` (shuffle, default 20261205),
`--strip-personal`. Runs reproduce exactly.

Runtime: a several-hundred-thousand-record archive takes about a minute.

## Test coverage

The pipeline runs the following tests (no server seeds required):

- **Seed distribution** — T6 stratified headline, T7 band shape,
  T8 per-game z, T9 split-half, T10 decile cliff, T11 clock-time
  split, T15 cumulative crossings, T16 goodness-of-fit,
  T17 Fisher combined.
- **Elimination and confounds** — T18 ordering, T20 stopping rules,
  T22 stop-cold decile signature, T23 stake weighting, T26 hour /
  day-of-week, T31 nonce completeness, T32 client/server pairing,
  T33 GC slice, T35 account total vs stated edge, T48 seed-end
  truncation.

(T1, T2, T3, T19 and T34 were removed: they needed revealed server seeds.)

Game-mix (T28) is answered by design: the stratified null permutes
within exact game+config strata, so config mix cannot manufacture
the headline count.

Additional analyses: threshold z-scan 100% → 85% and the gated-group variant.

| Tests | Where |
|---|---|
| T6–T11 | core battery: totals, seed groups, stratified null, per-game, temporal stages |
| T15 cumulative crossings | stage 5, `stratified_null.cumulative_crossings_T15` |
| T16 goodness-of-fit | stage 5, `stratified_null.goodness_of_fit_T16` |
| T17 Fisher combined | stage 5, `stratified_null.fisher_combined_T17` |
| T18 ordering, T20 stopping rules, T22 stop-cold decile, T23 stake weighting, T26 hour/DOW, T33 GC slice, T35 account vs stated edge, T48 seed-end truncation | stage 5b, `catalog_tests.*` |
| T31 nonce completeness | stage 5b, `catalog_tests.T31_nonce_completeness` |
| T32 seed pairing | stage 5b, `catalog_tests.T32_seed_pairing` |
| + threshold scan, gated variant | stage 4 |

## What the tests mean

- **Group-count tests are the headline.** If server seeds were dealt
  uniformly at random, the number of seed groups returning below
  100% RTP has a known distribution under the shuffle null. A large positive z means far more cold groups than
  random dealing produces.
- **Count ≠ money.** The overall net can sit inside ordinary variance
  while the group distribution is decisively anomalous, especially at
  small bet sizes. Report both; neither substitutes for the other.
- **Selection is unobserved.** The tests work from archive data only
  and cannot show how seeds were selected or assigned. The statistics
  are the case; no test catches a mechanism.
- **Thresholds and gates are fixed by the method** (100/98/97.75%,
  ≥20 bets + ≥20 SC), not chosen from the data. A single +2σ among
  many tests is weak (about 1-in-44, before multiple comparisons);
  judge the headline z and whether independent nulls converge.
- **Single-account limits.** Results describe one account's dealt
  seeds. Generalizing needs other players' archives run through the
  same pipeline — which is what this package is for.
- **Temporal patterns** (late-seed coldness, clock-time halves) are
  supporting structure, not standalone proof; they constrain what
  kind of mechanism could produce the headline result.

## Self-test (synthetic fixtures only)

Two bundled synthetic archives bracket the behaviour:

- **Fair fixture** (`fixtures/synthetic_archive`, 11,200 bets,
  16 groups): fair by construction. A correct run shows no anomaly
  (headline |z| small). The pipeline must not cry wolf.
- **Cold fixture** (`fixtures/synthetic_cold_archive`, 20,000 bets,
  80 groups): seed assignment deliberately filtered toward
  88–99.5% group RTP. A correct run must detect it (headline count
  far above the shuffle null).

```bash
python tests/selftest.py           # fair + cold + determinism
python tests/test_sanitize.py      # personal-info removal
PYTHONPATH=. python tests/test_publish_payload.py
python tests/test_fingerprint.py
node tests/test_api_validate.js && node tests/test_api_handler.js
```

`tests/expected_outputs.json` holds the expectations. The fixtures were
generated by `stake_audit/synthetic.py` (kept in the repo, not shipped
to the web app).

## Privacy

Audit computation runs locally. Reports contain aggregates and 8-char hash
prefixes only — no client seeds, full server-seed hashes, account
names or emails. Input file hashes in `report.json` let a reviewer
confirm exactly which files were audited without sharing them. The optional
v1.2.0 `--publish` feature is the only network operation and sends only the
separate aggregate allow-list documented below; it does not upload local
reports or source files.

## Layout

```
stake_audit/
  __main__.py / cli.py   entry point and orchestration
  sanitize.py            strips personal fields and file names
  fingerprint.py         duplicate-detection keys (fingerprint, account key, MinHash)
  ingest.py              archive JSON + CSV loading
  model.py               bet record, config/stratum derivation
  stats.py               totals, groups, stratified null, temporal, T15-T17
  catalog_tests.py       T31 nonce, T32 pairing
  catalog_tests2.py      T18/T20/T22/T23/T26/T33/T35/T48
  games.py               game mappings (used by the fixture generator only)
  report.py              report.json / .txt / seed_groups.csv writers
  synthetic.py           fair + cold fixture generators
fixtures/                synthetic fair + cold archives
tests/                   selftest.py + expected_outputs.json (synthetic only)
```


## Pooled public archive (web app only)

The CLI is local-only (it has no `--publish`). The web app adds a strict allow-list of aggregate
numbers through `api/publish.js`, a small Vercel function. Direct table inserts are disabled; the function
is the only way in:

1. **Cloudflare Turnstile** is verified server-side.
2. The payload is **validated and recomputed**: unknown keys dropped, numeric ranges checked, RTP and net
   recomputed from wager/payout, counts cross-checked, key formats checked. (Keys themselves cannot be
   recomputed server-side because the archive never leaves the browser.)
3. The database function `publish_audit()` (migration `006`) **rate-limits** (5/hour and 20/day per hashed
   IP, 1000/day overall; IPs are stored only as a salted hash and purged after a day) and **de-duplicates**.

### Duplicate detection (one-way hashes only, computed in the browser by `stake_audit/fingerprint.py`)

- `archive_fingerprint`: SHA-256 of the sorted bet ids: an exact re-upload is rejected (unique index).
- `account_key`: hash of the earliest bet id: the same player's growing archive keeps the same key.
- `minhash`: 64 MinHash minima over the bet ids: any shared bet between two archives shows up as matching
  positions, so partial overlaps are caught even when the earliest bet is missing.
- Overlapping archives form one group. A new upload is accepted only if it has more records than the group's
  largest published version; the view `pooled_audit_metrics` (used by the public table and for pooled
  statistics) keeps one row, the largest, per group.
- A browser-local hint warns before re-publishing something this device already published.
- Limits: the keys are self-reported, so a determined user can forge them; disjoint periods of one player
  look like different players. None of the hashes are exposed through the public API.

### Setup

Supabase: apply `supabase/migrations/001`-`006`. Then register the gate secret's hash (never the secret):
`insert into private.publish_gate(secret_hash) values ('<sha256 hex of PUBLISH_SECRET>');`

Vercel environment variables: `SUPABASE_URL`, `SUPABASE_ANON_KEY` (public), `PUBLISH_SECRET` (random,
matches the registered hash) and `TURNSTILE_SECRET` (Cloudflare Turnstile secret key). Put the Turnstile
**site** key in `public/config.js` (`TURNSTILE_SITEKEY`). Until both are set, publishing reports
"not configured". Anonymous Sign-Ins stay off; the Supabase CAPTCHA setting must stay off for email sign-in.

## Web app (Vercel)

`public/` is a static site that runs this pipeline in the browser via Pyodide
(files never leave the machine). `vercel.json` serves `public/` with no build step.
To enable optional anonymous publication, fill `public/config.js` with the Supabase
project URL and anon (publishable) key after applying `supabase/migrations/001_public_audit_metrics.sql`.

### Accounts and the private dashboard (v1.5 web app)

An account (email + password, or an emailed link) is required to run an audit. Anonymous Sign-Ins stay off.
Each audit is saved to a **private dashboard** (`public.user_audits`, migration `007`): the aggregate summary
numbers and the plain-text report, never the archive files. Row-level security means only the owner can read,
add or delete their rows; nobody can edit the saved report. Viewing and deleting happen from the dashboard;
deleting a dashboard record removes only the private copy.

Every audit's aggregate summary is also added to the **public log** automatically after the user ticks the
consent box (which states that public log entries are permanent: they cannot be deleted or edited through the
API, survive deletion of the dashboard record, and are kept, ownerless, if the account is closed; migration `008`) (Turnstile + duplicate checks apply; `/api/publish` requires a signed-in user). Everyone can read the
public aggregate columns (owner id hidden); nobody can update.

Supabase settings: set **Site URL**/**Redirect URLs** to the deployed site, keep CAPTCHA protection off, and
consider turning **Confirm email** off (Authentication → Sign In / Providers → Email) or configuring custom SMTP,
because the built-in email sender is heavily rate-limited.

### Personal-information removal (`--strip-personal`, always on in the web app)

`stake_audit/sanitize.py` reduces uploaded files to the fields the audit needs before analysis and
discards original file names; reports only list removed field *names* and counts. Server seeds are never used or kept (`serverSeed` fields are dropped). Test: `python tests/test_sanitize.py`.
The web app's Python copy is bundled at build time by `scripts/build.js` (no demo generator shipped).

## Tabs and charts

The page has three tabs: **New audit**, **My dashboard** (private, sign-in required) and **Public log** (read-only).
`public/charts.js` draws the charts from the audit's own numbers (plain SVG, no libraries): losing seed groups vs
expected, return bands, running count over time, per-game checks, stopping rules, seed-end trimming, and more, each with a
plain-language caption. A small chart-data object (`Charts.extract`) is saved with each dashboard record
(`user_audits.charts`, migration 009), so saved audits show their charts again. The public tab charts one bar per logged
audit from the public aggregates only.

The front page is the public log: summary tiles and pooled charts across every logged audit (losing seed groups vs
expected, how audit scores compare with fair dealing, return rates), then sign-in and the new-audit form, then the latest
entries. Older dashboard records that have no saved chart data are rebuilt on the fly from their saved summary
(`Charts.fromPayload`), so every record shows whatever charts its saved numbers support.
