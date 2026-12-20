"""Fresh-server-seed counterfactual.

Same client seeds, nonces, games, configs, wagers and recorded
decisions; each seed group is re-dealt a fresh random 256-bit server
seed per batch and every covered bet is replayed through the verified
mappings. If seed assignment were random, the observed group-RTP
distribution should look like a typical batch.

Primary estimate keeps recorded blackjack payouts (blind replay of
hit counts onto fresh cards is not the strategy the player would have
used); a sensitivity variant simulates blackjack too. Games without a
validated mapping keep recorded payouts in both variants. The
no-seed group is excluded from group counts (it has no seed to
re-deal) but included in the all-time net framing.

Fresh seeds are derived deterministically from the recorded RNG seed
(sha256 of "stake-audit-fresh:{rng_seed}:{batch}:{group_hash}") so a
run is exactly reproducible; they are uniform 256-bit values.

Validation gate: before any fresh batch, covered bets under revealed
seeds are replayed with the real seeds and must reproduce recorded
payouts exactly (tolerance 0.01). Any mismatch aborts this stage.
"""

from __future__ import annotations

import collections
import hashlib

import numpy as np

from .games import (NotCovered, SeedKey, check_outcome, make_plan,
                    payout_from_plan)
from .model import SC
from .stats import GATE_BETS, GATE_WAGER, _summ

TOLERANCE = 0.01


def _fresh_seed_hex(rng_seed, batch, group_hash):
    return hashlib.sha256(
        f"stake-audit-fresh:{rng_seed}:{batch}:{group_hash}".encode()
    ).hexdigest()


def fresh_seed_counterfactual(bets, revealed, batches=100,
                              rng_seed=20261219, progress=None):
    sc = [b for b in bets if b["currency"] == SC]
    seeded = [b for b in sc if b["server_seed_hash"]]
    groups = sorted(set(b["server_seed_hash"] for b in seeded))
    gindex = {h: i for i, h in enumerate(groups)}
    ngroups = len(groups)
    if ngroups == 0:
        return {"status": "skipped", "reason": "no seeded SC groups"}

    wager_g = np.zeros(ngroups)
    payout_g = np.zeros(ngroups)
    n_g = np.zeros(ngroups, dtype=int)
    # per-group replay items: (plan, client_seed, nonce, game)
    replay_items = [[] for _ in range(ngroups)]
    constant_primary = np.zeros(ngroups)   # recorded payout kept
    constant_sens = np.zeros(ngroups)
    blackjack_items = [[] for _ in range(ngroups)]
    not_covered = collections.Counter()
    game_wager = collections.defaultdict(lambda: np.zeros(ngroups))
    game_n = collections.defaultdict(lambda: np.zeros(ngroups, dtype=int))
    game_payout_obs = collections.defaultdict(lambda: np.zeros(ngroups))

    for bet in seeded:
        gi = gindex[bet["server_seed_hash"]]
        wager_g[gi] += bet["amount"]
        payout_g[gi] += bet["payout"]
        n_g[gi] += 1
        game_wager[bet["game"]][gi] += bet["amount"]
        game_n[bet["game"]][gi] += 1
        game_payout_obs[bet["game"]][gi] += bet["payout"]
        try:
            plan = make_plan(bet)
        except NotCovered:
            not_covered[bet["game"]] += 1
            constant_primary[gi] += bet["payout"]
            constant_sens[gi] += bet["payout"]
            continue
        item = (plan, bet["client_seed"], bet["nonce"], bet["game"])
        if plan[0] == "reel_stops":
            constant_primary[gi] += bet["payout"]
            constant_sens[gi] += bet["payout"]
        elif bet["game"] == "blackjack":
            constant_primary[gi] += bet["payout"]
            blackjack_items[gi].append(item)
        else:
            replay_items[gi].append(item)

    # ---- validation gate: real-seed replay must be exact ----
    seed_keys = {h: SeedKey(revealed[h]) for h in groups if h in revealed}
    checked = matched = 0
    mismatch_examples = []
    items_by_group = collections.defaultdict(list)
    for bet in seeded:
        items_by_group[bet["server_seed_hash"]].append(bet)
    for h, group_bets in items_by_group.items():
        if h not in seed_keys:
            continue
        for bet in group_bets:
            try:
                plan = make_plan(bet)
            except NotCovered:
                continue
            if plan[0] == "reel_stops":
                replayed = bet["payout"] if check_outcome(
                    plan, seed_keys[h], bet["client_seed"],
                    bet["nonce"]) else -1.0
            else:
                replayed = payout_from_plan(plan, seed_keys[h],
                                            bet["client_seed"],
                                            bet["nonce"])
            checked += 1
            if abs(replayed - bet["payout"]) <= TOLERANCE:
                matched += 1
            elif len(mismatch_examples) < 10:
                mismatch_examples.append({
                    "game": bet["game"], "hash_prefix": h[:8],
                    "nonce": bet["nonce"],
                    "recorded_payout": bet["payout"],
                    "replayed_payout": round(replayed, 4)})
    validation = {"bets_checked": checked, "bets_matched": matched,
                  "mismatches": checked - matched,
                  "mismatch_examples": mismatch_examples}
    if checked and matched != checked:
        return {"status": "aborted",
                "reason": ("real-seed replay validation failed; fresh "
                           "batches not run"),
                "validation": validation}
    if not checked:
        return {"status": "skipped",
                "reason": ("no covered bets under revealed seeds to "
                           "validate mappings (state and revealed seeds "
                           "are required)"),
                "validation": validation}

    # ---- fresh batches ----
    batch_payout_primary = np.zeros((batches, ngroups))
    batch_payout_sens = np.zeros((batches, ngroups))
    game_batch_payout = {g: np.zeros((batches, ngroups))
                         for g in game_wager}
    for batch in range(batches):
        for gi, h in enumerate(groups):
            key = SeedKey(_fresh_seed_hex(rng_seed, batch, h))
            total = constant_primary[gi]
            total_sens = constant_sens[gi]
            for plan, cs, nonce, game in replay_items[gi]:
                pay = payout_from_plan(plan, key, cs, nonce)
                total += pay
                total_sens += pay
                game_batch_payout[game][batch, gi] += pay
            for plan, cs, nonce, game in blackjack_items[gi]:
                pay = payout_from_plan(plan, key, cs, nonce)
                total_sens += pay
                game_batch_payout[game][batch, gi] += pay
            batch_payout_primary[batch, gi] = total
            batch_payout_sens[batch, gi] = total_sens
        if progress:
            progress(batch + 1, batches)

    def summarize(batch_payout):
        rtp = np.where(wager_g > 0,
                       batch_payout / np.where(wager_g > 0, wager_g, 1)
                       * 100, np.nan)
        obs_rtp = np.where(wager_g > 0,
                           payout_g / np.where(wager_g > 0, wager_g, 1)
                           * 100, np.nan)
        total_per_batch = batch_payout.sum(axis=1)
        seeded_wager = float(wager_g.sum())
        recorded_payout = float(payout_g.sum())
        mean_payout = float(total_per_batch.mean())
        return {
            "lt100": _summ(int((obs_rtp < 100).sum()),
                           (rtp < 100).sum(axis=1)),
            "lt98": _summ(int((obs_rtp < 98).sum()),
                          (rtp < 98).sum(axis=1)),
            "lt97.75": _summ(int((obs_rtp < 97.75).sum()),
                             (rtp < 97.75).sum(axis=1)),
            "band95_100": _summ(int(((obs_rtp >= 95) & (obs_rtp < 100)).sum()),
                                ((rtp >= 95) & (rtp < 100)).sum(axis=1)),
            "band105_150": _summ(
                int(((obs_rtp >= 105) & (obs_rtp < 150)).sum()),
                ((rtp >= 105) & (rtp < 150)).sum(axis=1)),
            "mean_sim_payout": round(mean_payout, 2),
            "sim_payout_sd": round(float(total_per_batch.std()), 2),
            "recorded_payout": round(recorded_payout, 2),
            "gap_sc_per_batch": round(mean_payout - recorded_payout, 2),
            "mean_sim_rtp_pct": round(100 * mean_payout / seeded_wager, 2)
            if seeded_wager else None,
            "recorded_rtp_pct": round(100 * recorded_payout / seeded_wager, 2)
            if seeded_wager else None,
            "recorded_seeded_net": round(recorded_payout - seeded_wager, 2),
            "mean_sim_seeded_net": round(mean_payout - seeded_wager, 2),
            "sim_seeded_net_sd": round(float(total_per_batch.std()), 2),
            "sim_seeded_net_min": round(
                float(total_per_batch.min() - seeded_wager), 2),
            "sim_seeded_net_max": round(
                float(total_per_batch.max() - seeded_wager), 2),
        }

    primary = summarize(batch_payout_primary)
    sensitivity = summarize(batch_payout_sens)

    all_sc_wager = sum(b["amount"] for b in sc)
    all_sc_payout = sum(b["payout"] for b in sc)
    recorded_all_net = all_sc_payout - all_sc_wager
    primary["recorded_all_sc_net"] = round(recorded_all_net, 2)
    primary["implied_all_sc_net_under_random_assignment"] = round(
        recorded_all_net + primary["gap_sc_per_batch"], 2)

    per_game = _per_game_fresh(
        seeded, groups, gindex, game_wager, game_n,
        game_payout_obs, game_batch_payout)

    return {
        "status": "ok",
        "batches": batches,
        "rng_seed": rng_seed,
        "seeded_groups": ngroups,
        "seeded_wager": round(float(wager_g.sum()), 2),
        "validation": validation,
        "not_covered_kept_recorded": dict(sorted(not_covered.items())),
        "primary_recorded_blackjack": primary,
        "sensitivity_simulated_blackjack": sensitivity,
        "per_game_lt100": per_game,
        "note": ("Primary keeps recorded blackjack payouts; sensitivity "
                 "simulates blackjack by blind action replay. Uncovered "
                 "games keep recorded payouts in both. Batch spread is "
                 "wide: the mean gap is an expectation, not a guarantee "
                 "for any single dealing."),
    }


def _per_game_fresh(seeded, groups, gindex, game_wager,
                    game_n, game_payout_obs, game_batch_payout):
    ngroups = len(groups)
    # observed payout of replayed bets, per game per group
    replayed_obs = collections.defaultdict(lambda: np.zeros(ngroups))
    replayed_n = collections.Counter()
    for bet in seeded:
        if bet["game"] == "blackjack":
            continue
        try:
            plan = make_plan(bet)
        except NotCovered:
            continue
        if plan[0] == "reel_stops":
            continue
        replayed_n[bet["game"]] += 1
        replayed_obs[bet["game"]][gindex[bet["server_seed_hash"]]] += \
            bet["payout"]
    out = {}
    for game in sorted(game_wager):
        if game == "blackjack":
            continue
        qual = (game_n[game] >= GATE_BETS) & (game_wager[game] >= GATE_WAGER)
        if qual.sum() < 5 or not replayed_n.get(game):
            continue
        const_part = game_payout_obs[game] - replayed_obs[game]
        fresh_payout = game_batch_payout[game] + const_part
        w = game_wager[game]
        fresh_rtp = np.where(w > 0, fresh_payout / np.where(w > 0, w, 1)
                             * 100, np.nan)
        obs_rtp = np.where(w > 0, game_payout_obs[game]
                           / np.where(w > 0, w, 1) * 100, np.nan)
        out[game] = {
            "qualifying_groups": int(qual.sum()),
            "lt100": _summ(int((obs_rtp[qual] < 100).sum()),
                           (fresh_rtp[:, qual] < 100).sum(axis=1)),
        }
    return out
