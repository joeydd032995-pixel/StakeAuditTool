"""Cryptographic verification against revealed server seeds.

Checks SHA-256 commitments (sha256(seed) == serverSeedHash) and
replays every covered bet under its revealed seed, comparing the
replayed payout with the recorded payout (tolerance 0.01 for cent
rounding). Games without a validated mapping, bets without state,
and bets under unrevealed / no-seed groups are counted, not verified.
"""

from __future__ import annotations

import collections
import hashlib

from .games import (NotCovered, SeedKey, check_outcome, make_plan,
                    payout_from_plan)
from .model import GC, SC

TOLERANCE = 0.01
MAX_MISMATCHES_LISTED = 50


def verify(bets, revealed):
    """revealed: {serverSeedHash: serverSeed}. Returns report dict."""
    commitment_failures = [
        h[:8] for h, seed in revealed.items()
        if hashlib.sha256(seed.encode()).hexdigest() != h
    ]
    seed_keys = {h: SeedKey(s) for h, s in revealed.items()
                 if hashlib.sha256(s.encode()).hexdigest() == h}

    per_game = collections.defaultdict(
        lambda: {"checked": 0, "matched": 0, "wager_checked": 0.0,
                 "wager_matched": 0.0})
    not_covered = collections.Counter()
    not_covered_wager = collections.Counter()
    unverified_reason = collections.Counter()
    mismatches = []
    totals = {SC: {"checked": 0, "matched": 0, "wager_matched": 0.0},
              GC: {"checked": 0, "matched": 0, "wager_matched": 0.0}}

    for bet in bets:
        h = bet["server_seed_hash"]
        if not h:
            unverified_reason["no_seed_group"] += 1
            continue
        if h not in revealed:
            unverified_reason["seed_not_revealed"] += 1
            continue
        if h not in seed_keys:
            unverified_reason["commitment_failure"] += 1
            continue
        try:
            plan = make_plan(bet)
        except NotCovered as exc:
            not_covered[bet["game"]] += 1
            not_covered_wager[bet["game"]] += bet["amount"]
            continue
        if plan[0] == "reel_stops":
            replayed = bet["payout"] if check_outcome(
                plan, seed_keys[h], bet["client_seed"],
                bet["nonce"]) else -1.0
        else:
            replayed = payout_from_plan(plan, seed_keys[h],
                                        bet["client_seed"], bet["nonce"])
        entry = per_game[(bet["game"], bet["currency"])]
        entry["checked"] += 1
        entry["wager_checked"] += bet["amount"]
        cur = totals.get(bet["currency"])
        if cur is not None:
            cur["checked"] += 1
        if abs(replayed - bet["payout"]) <= TOLERANCE:
            entry["matched"] += 1
            entry["wager_matched"] += bet["amount"]
            if cur is not None:
                cur["matched"] += 1
                cur["wager_matched"] += bet["amount"]
        elif len(mismatches) < MAX_MISMATCHES_LISTED:
            mismatches.append({
                "game": bet["game"], "currency": bet["currency"],
                "hash_prefix": h[:8], "nonce": bet["nonce"],
                "created_at": bet["created_at"],
                "recorded_payout": bet["payout"],
                "replayed_payout": round(replayed, 4),
            })

    mismatch_total = sum(e["checked"] - e["matched"]
                         for e in per_game.values())
    return {
        "status": "ok",
        "revealed_seeds_supplied": len(revealed),
        "commitments_checked": len(revealed),
        "commitment_failures": commitment_failures,
        "sc": {"bets_verified": totals[SC]["matched"],
               "bets_checked": totals[SC]["checked"],
               "wager_verified": round(totals[SC]["wager_matched"], 2)},
        "gc": {"bets_verified": totals[GC]["matched"],
               "bets_checked": totals[GC]["checked"],
               "wager_verified": round(totals[GC]["wager_matched"], 2)},
        "mismatches_total": mismatch_total,
        "mismatches_listed": mismatches,
        "per_game": {
            f"{game}|{cur}": {
                "checked": e["checked"], "matched": e["matched"],
                "wager_checked": round(e["wager_checked"], 2),
                "wager_matched": round(e["wager_matched"], 2),
            } for (game, cur), e in sorted(per_game.items())
        },
        "not_covered_by_game": {
            g: {"bets": not_covered[g],
                "wager": round(not_covered_wager[g], 2)}
            for g in sorted(not_covered)
        },
        "unverified_reasons": {k: v for k, v in
                               sorted(unverified_reason.items()) if v},
        "tolerance": TOLERANCE,
        "note": ("Verification proves recorded outcomes match the "
                 "committed seeds under the published constructions. "
                 "It does not test how seeds were selected or assigned."),
    }
