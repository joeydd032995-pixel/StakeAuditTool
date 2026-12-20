"""Synthetic fixture generators (smoke test data).

Fair fixture: a small Stake.us-shaped archive whose outcomes are
produced by the verified mappings from uniformly random server
seeds — fair by construction. A correct pipeline run on it should
show no significant seed-distribution anomaly.

Cold fixture (``--mode cold``): same bet shapes, but seed assignment
is deliberately filtered toward below-100% group RTPs (see
``generate_cold``). Verification stays clean; a correct pipeline run
must detect the biased assignment. Together the two fixtures prove
the pipeline neither cries wolf on fair data nor misses a planted
cold distribution — no real player data is needed for either check.

Deterministic for a given generator seed.

    python -m stake_audit.synthetic OUT_DIR [--seed N] [--mode fair|cold]
"""

from __future__ import annotations

import argparse
import datetime
import hashlib
import json
import os
import random
import sys

from .games import SeedKey, make_plan, payout_from_plan

GENERATOR_SEED = 20261220


def generate(out_dir, seed=GENERATOR_SEED, groups=16, bets_per_group=700):
    rng = random.Random(seed)
    os.makedirs(out_dir, exist_ok=True)
    revealed = {}
    records = []
    start = datetime.datetime(2026, 1, 5, tzinfo=datetime.timezone.utc)
    nonce_counter = 0
    for g in range(groups):
        server_seed = hashlib.sha256(
            f"synthetic-server-seed:{seed}:{g}".encode()).hexdigest()
        seed_hash = hashlib.sha256(server_seed.encode()).hexdigest()
        revealed[seed_hash] = server_seed
        client_seed = f"SYNTH{g:03d}CLIENT"
        key = SeedKey(server_seed)
        for i in range(bets_per_group):
            nonce_counter += 1
            ts = start + datetime.timedelta(
                days=g * 3, minutes=i * 7)
            game = rng.choice(["dice", "dice", "limbo", "mines"])
            amount = rng.choice([0.1, 0.25, 0.5, 1.0])
            if game == "dice":
                target = rng.choice([25.5, 50.5, 75.5])
                state = {"target": target, "condition": "above",
                         "result": 0}
                state_field = "stateDice"
            elif game == "limbo":
                target = rng.choice([1.5, 2.0, 3.0, 5.0])
                state = {"multiplierTarget": target, "result": 0}
                state_field = "stateLimbo"
            else:
                mines_count = rng.choice([3, 5, 10])
                picks = rng.sample(range(25), 3)
                state = {"minesCount": mines_count,
                         "rounds": [{"field": p} for p in picks]}
                state_field = "stateMines"
            bet = {"game": game, "state": state, "amount": amount,
                   "payout": 0.0, "client_seed": client_seed,
                   "nonce": nonce_counter,
                   "ts": ts.timestamp()}
            payout = round(payout_from_plan(
                make_plan(bet), key, client_seed, nonce_counter), 2)
            data = {
                "id": f"synthetic-{nonce_counter:08d}",
                "gameName": game, "currency": "sweeps",
                "amount": amount, "payout": payout,
                "payoutMultiplier": (payout / amount) if amount else 0,
                "clientSeed": client_seed, "nonce": nonce_counter,
                "serverSeedHash": seed_hash,
                "createdAt": int(ts.timestamp() * 1000),
                state_field: state,
            }
            records.append({
                "id": data["id"],
                "created_at": ts.strftime("%Y-%m-%dT%H:%M:%S.000Z"),
                "data": data,
            })
    # split into "daily" files of 2000 records
    for i in range(0, len(records), 2000):
        path = os.path.join(out_dir, f"synthetic-day-{i // 2000 + 1:02d}.json")
        with open(path, "w", encoding="utf-8") as fh:
            json.dump(records[i:i + 2000], fh)
    with open(os.path.join(out_dir, "revealed_seeds.json"), "w",
              encoding="utf-8") as fh:
        json.dump(revealed, fh, indent=1, sort_keys=True)
    return {"records": len(records), "groups": groups,
            "generator_seed": seed}


def main(argv=None):
    parser = argparse.ArgumentParser(prog="stake_audit.synthetic")
    parser.add_argument("out_dir")
    parser.add_argument("--seed", type=int, default=None,
                        help="generator seed (default: fair "
                             f"{GENERATOR_SEED}, cold "
                             f"{COLD_GENERATOR_SEED})")
    parser.add_argument("--mode", choices=("fair", "cold"),
                        default="fair")
    parser.add_argument("--groups", type=int, default=None)
    parser.add_argument("--bets-per-group", type=int, default=None)
    args = parser.parse_args(argv)
    kwargs = {}
    if args.groups is not None:
        kwargs["groups"] = args.groups
    if args.bets_per_group is not None:
        kwargs["bets_per_group"] = args.bets_per_group
    if args.mode == "cold":
        seed = COLD_GENERATOR_SEED if args.seed is None else args.seed
        print(generate_cold(args.out_dir, seed=seed, **kwargs))
    else:
        seed = GENERATOR_SEED if args.seed is None else args.seed
        print(generate(args.out_dir, seed=seed, **kwargs))
    return 0



COLD_GENERATOR_SEED = 20261221


def generate_cold(out_dir, seed=COLD_GENERATOR_SEED, groups=80,
                  bets_per_group=250, cold_fraction=0.85,
                  cold_band_pct=(88.0, 99.5), max_candidates=60):
    """Synthetic cold-archive fixture (detection-power smoke test).

    Same bet shapes as the fair fixture, but seed assignment is
    deliberately filtered: for a ``cold_fraction`` share of groups,
    candidate server seeds are simulated against that group's fixed
    bet plan (same client seed, nonces, configs and wagers) and the
    first candidate whose group RTP lands in ``cold_band_pct`` is
    dealt; if none lands in band within ``max_candidates`` tries, the
    coldest candidate is dealt. The remaining groups take the first
    candidate unfiltered. Outcomes are then produced by the verified
    mappings from the dealt seeds, so cryptographic verification is
    clean — only the assignment is biased. A correct pipeline run
    must detect this: headline below-100% count far above the
    fair-dealing null (strongly positive z, ~0 reps >= observed),
    on both the stratified shuffle and the fresh-seed counterfactual.

    Deterministic for a given generator seed.
    """
    rng = random.Random(seed)
    os.makedirs(out_dir, exist_ok=True)
    revealed = {}
    records = []
    start = datetime.datetime(2026, 1, 5, tzinfo=datetime.timezone.utc)
    nonce_counter = 0
    cold_groups = round(groups * cold_fraction)
    lo, hi = cold_band_pct
    for g in range(groups):
        client_seed = f"COLD{g:03d}CLIENT"
        plans = []
        metas = []
        for i in range(bets_per_group):
            nonce_counter += 1
            ts = start + datetime.timedelta(days=g * 2, minutes=i * 7)
            game = rng.choice(["dice", "dice", "limbo", "mines"])
            amount = rng.choice([0.1, 0.25, 0.5, 1.0])
            if game == "dice":
                state = {"target": rng.choice([25.5, 50.5, 75.5]),
                         "condition": "above", "result": 0}
                state_field = "stateDice"
            elif game == "limbo":
                state = {"multiplierTarget":
                         rng.choice([1.5, 2.0, 3.0, 5.0]),
                         "result": 0}
                state_field = "stateLimbo"
            else:
                state = {"minesCount": rng.choice([3, 5, 10]),
                         "rounds": [{"field": p}
                                    for p in rng.sample(range(25), 3)]}
                state_field = "stateMines"
            bet = {"game": game, "state": state, "amount": amount,
                   "payout": 0.0, "client_seed": client_seed,
                   "nonce": nonce_counter, "ts": ts.timestamp()}
            plans.append(make_plan(bet))
            metas.append((ts, game, amount, state, state_field,
                          nonce_counter))
        wager = sum(m[2] for m in metas)
        filtered = g < cold_groups
        best = None
        for c in range(max_candidates if filtered else 1):
            server_seed = hashlib.sha256(
                f"synthetic-cold-server-seed:{seed}:{g}:{c}"
                .encode()).hexdigest()
            key = SeedKey(server_seed)
            payouts = [round(payout_from_plan(plan, key, client_seed,
                                              meta[5]), 2)
                       for plan, meta in zip(plans, metas)]
            rtp_pct = 100.0 * sum(payouts) / wager
            if best is None or rtp_pct < best[0]:
                best = (rtp_pct, server_seed, payouts)
            if filtered and lo <= rtp_pct <= hi:
                best = (rtp_pct, server_seed, payouts)
                break
        _, server_seed, payouts = best
        seed_hash = hashlib.sha256(server_seed.encode()).hexdigest()
        revealed[seed_hash] = server_seed
        for (ts, game, amount, state, state_field, nonce), payout \
                in zip(metas, payouts):
            data = {
                "id": f"synthetic-cold-{nonce:08d}",
                "gameName": game, "currency": "sweeps",
                "amount": amount, "payout": payout,
                "payoutMultiplier": (payout / amount) if amount else 0,
                "clientSeed": client_seed, "nonce": nonce,
                "serverSeedHash": seed_hash,
                "createdAt": int(ts.timestamp() * 1000),
                state_field: state,
            }
            records.append({
                "id": data["id"],
                "created_at": ts.strftime("%Y-%m-%dT%H:%M:%S.000Z"),
                "data": data,
            })
    for i in range(0, len(records), 2000):
        path = os.path.join(
            out_dir, f"synthetic-cold-day-{i // 2000 + 1:02d}.json")
        with open(path, "w", encoding="utf-8") as fh:
            json.dump(records[i:i + 2000], fh)
    with open(os.path.join(out_dir, "revealed_seeds.json"), "w",
              encoding="utf-8") as fh:
        json.dump(revealed, fh, indent=1, sort_keys=True)
    return {"records": len(records), "groups": groups,
            "cold_filtered_groups": cold_groups,
            "generator_seed": seed, "mode": "cold"}


if __name__ == "__main__":
    sys.exit(main())
