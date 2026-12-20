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


## v1.2.0 — optional anonymous aggregate publication

The audit remains **local-only by default**. The original invocation still works:

```bash
pip install -r requirements.txt
python -m stake_audit --input path/to/archive-json-dir --out output-dir
```

To publish the aggregate result after the local report has been written, add
`--publish`:

```bash
python -m stake_audit --input path/to/archive-json-dir --out output-dir --publish
```

### Supabase anonymous login configuration

This release uses Supabase Anonymous Auth. No email, password, username,
profile, or account details are requested or sent by the pipeline.

1. Create a Supabase project.
2. In **Authentication → Providers / Sign In**, enable **Anonymous Sign-Ins**.
3. Open the SQL Editor and run `supabase/migrations/001_public_audit_metrics.sql`.
4. Copy `.env.example` to `.env` (or export the values in your shell) and set:
   - `SUPABASE_URL`: project URL.
   - `SUPABASE_ANON_KEY`: publishable/legacy anon key (never a service-role key).
5. Export the variables into the shell before running with `--publish`:

```bash
# Option A: load the .env file in the current shell
set -a
. ./.env
set +a

# Or export the two variables directly:
export SUPABASE_URL="https://YOUR-PROJECT-REF.supabase.co"
export SUPABASE_ANON_KEY="YOUR_PUBLIC_ANON_KEY"
```

The CLI creates an anonymous Supabase Auth session and inserts one row into
`public.public_audit_metrics`. It does not require a user-facing login form.
The database is publicly readable for aggregate comparisons. Inserts require
an authenticated session, which can be anonymous. No update/delete policy is
created.

### What is and is not uploaded

The publisher uses a strict allow-list of aggregate numeric metrics and a
small number of status flags: record counts, SC/GC totals, aggregate seed-group
distribution statistics, and selected catalog-test
summaries.

It never uploads source JSON, server seeds, client seeds, full or partial
server-seed hashes, per-seed rows, per-game rows, account
names, email addresses, usernames, input file names, local paths, or input
file hashes. The publisher does not inspect or transmit those fields.

**Privacy boundary:** the database row contains no user profile fields. Supabase
Auth and infrastructure may still process ordinary network metadata (such as
IP address and request logs) outside the row; this client cannot promise that
the hosting provider collects no network metadata. Do not use a service-role
key in this client. For a public write endpoint, enable Supabase CAPTCHA /
abuse protections and review project rate limits before broad release.

### Publication failure behaviour

The local report is generated before publication is attempted. If publication
fails, the CLI exits with code 2 and leaves the local `report.json`,
`report.txt`, and `seed_groups.csv` intact. Runs without `--publish` make no
network calls.


## Web app (Vercel)

`public/` is a static site that runs this pipeline in the browser via Pyodide
(files never leave the machine). `vercel.json` serves `public/` with no build step.
To enable optional anonymous publication, fill `public/config.js` with the Supabase
project URL and anon (publishable) key after applying `supabase/migrations/001_public_audit_metrics.sql`.

### Data access model (v1.2.0 web app)

`supabase/migrations/002_owner_scoped.sql` makes the table owner-scoped: everyone can read the
aggregate columns (the owner id column is hidden); only the anonymous session that inserted a row
can delete it; nobody can update. The anonymous session
is kept in the publishing browser's localStorage, so a row can be deleted from that browser only.

### Optional accounts (delete from any device)

Publishing is anonymous. A user can optionally link an email (Supabase upgrades their anonymous
session in place, so the same user id keeps ownership) or sign in with an emailed link on another
device, then list/delete their own rows. In Supabase → Authentication → URL Configuration set the
**Site URL** to the deployed site and add it to **Redirect URLs**.

### Personal-information removal (`--strip-personal`, always on in the web app)

`stake_audit/sanitize.py` reduces uploaded files to the fields the audit needs before analysis and
discards original file names; reports only list removed field *names* and counts. Server seeds are never used or kept (`serverSeed` fields are dropped). Test: `python tests/test_sanitize.py`.
The web app's Python copy is bundled at build time by `scripts/build.js` (no demo generator shipped).
