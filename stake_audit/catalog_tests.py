"""Catalog tests T31 (nonce completeness), T32 (client/server seed
pairing) and T34 (seed-value uniformity).

T15/T16/T17 live in stats.py because they consume the stratified-null
reps directly.
"""

from __future__ import annotations

import collections
import math
from statistics import NormalDist

from .model import SC
from .stats import _chi2_sf


def nonce_completeness(bets):
    """T31: per seed-pair nonce sequence check + sensitivity bound.

    Nonce is a counter shared per (server seed, client seed) pair
    across games and currencies, so the sequence check uses all bets.
    Sensitivity: interior missing nonces are added back to their SC
    group as hypothetical bets at the group's mean SC amount, either
    all losses (payout 0) or all wins at the group's maximum observed
    multiplier; the below-100% group count is recomputed both ways.
    """
    by_pair = collections.defaultdict(list)
    for b in bets:
        if b["server_seed_hash"] and b["nonce"] is not None:
            by_pair[(b["server_seed_hash"], b["client_seed"])].append(
                b["nonce"])
    total_missing = 0
    max_gap = 0
    pairs_with_gaps = 0
    seeded_rows = 0
    missing_by_hash = collections.Counter()
    for (h, _cs), nonces in by_pair.items():
        seeded_rows += len(nonces)
        unique = sorted(set(nonces))
        if not unique:
            continue
        missing = (unique[-1] - unique[0] + 1) - len(unique)
        if missing:
            pairs_with_gaps += 1
            total_missing += missing
            missing_by_hash[h] += missing
            gaps = [b - a - 1 for a, b in zip(unique, unique[1:])]
            max_gap = max(max_gap, max(gaps) if gaps else 0)
    span = sum((max(set(n)) - min(set(n)) + 1)
               for n in by_pair.values() if n)
    coverage = (1 - total_missing / span) if span else None

    # sensitivity on SC groups
    groups = {}
    for b in bets:
        if b["currency"] != SC:
            continue
        key = b["server_seed_hash"] or ""
        g = groups.setdefault(key, {"bets": 0, "wager": 0.0,
                                    "payout": 0.0, "max_mult": 0.0})
        g["bets"] += 1
        g["wager"] += b["amount"]
        g["payout"] += b["payout"]
        if b["amount"] > 0:
            g["max_mult"] = max(g["max_mult"], b["payout"] / b["amount"])

    def below100(extra):
        count = 0
        for key, g in groups.items():
            wager, payout = g["wager"], g["payout"]
            missing = missing_by_hash.get(key, 0)
            if missing and g["bets"]:
                mean_amt = wager / g["bets"]
                wager += missing * mean_amt
                payout += extra(missing, mean_amt, g)
            if wager > 0 and payout / wager * 100 < 100:
                count += 1
        return count

    observed = below100(lambda m, a, g: 0.0)  # no missing added yet
    # observed without any hypothetical bets:
    observed = sum(1 for g in groups.values()
                   if g["wager"] > 0 and g["payout"] / g["wager"] < 1)
    all_loss = below100(lambda m, a, g: 0.0)
    all_win = below100(lambda m, a, g: m * a * g["max_mult"])
    return {
        "test": "T31 nonce completeness",
        "seed_pairs": len(by_pair),
        "seeded_rows": seeded_rows,
        "interior_missing_nonces": total_missing,
        "pairs_with_gaps": pairs_with_gaps,
        "max_gap": max_gap,
        "coverage": round(coverage, 6) if coverage is not None else None,
        "sensitivity": {
            "observed_below100_groups": observed,
            "if_missing_all_losses": all_loss,
            "if_missing_all_wins_at_group_max_multiplier": all_win,
            "assumptions": ("missing bets at group mean SC amount; "
                            "wins pay group maximum observed multiplier"),
        },
    }


def seed_pairing(bets):
    """T32: client/server seed mapping structure."""
    hash_to_clients = collections.defaultdict(set)
    client_to_hashes = collections.defaultdict(set)
    group_bets = collections.defaultdict(list)
    for b in bets:
        h, cs = b["server_seed_hash"], b["client_seed"]
        if h and cs:
            hash_to_clients[h].add(cs)
            client_to_hashes[cs].add(h)
            group_bets[h].append(b)
    mid_changes = 0
    groups_with_change = 0
    for h, group in group_bets.items():
        ordered = sorted(group, key=lambda b: (b["ts"] is None,
                                               b["ts"] or 0))
        clients = [b["client_seed"] for b in ordered]
        changes = sum(1 for a, b in zip(clients, clients[1:]) if a != b)
        mid_changes += changes
        if changes:
            groups_with_change += 1
    multi_client_hashes = {h[:8]: sorted(c) for h, c in
                           hash_to_clients.items() if len(c) > 1}
    multi_hash_clients = sum(1 for hs in client_to_hashes.values()
                             if len(hs) > 1)
    return {
        "test": "T32 client/server seed pairing",
        "client_seeds": len(client_to_hashes),
        "server_seeds": len(hash_to_clients),
        "exact_1_to_1": (len(multi_client_hashes) == 0
                         and multi_hash_clients == 0),
        "server_seeds_with_multiple_clients": len(multi_client_hashes),
        "clients_with_multiple_server_seeds": multi_hash_clients,
        "mid_server_seed_client_changes": mid_changes,
        "groups_with_client_change": groups_with_change,
    }


def seed_uniformity(revealed):
    """T34: revealed seed values as uniform 256-bit strings.

    Tests generator uniformity only. Selection on simulated EV leaves
    seed bits uniform, so a pass here does not test selection.
    """
    seeds = []
    skipped = 0
    for seed in revealed.values():
        try:
            raw = bytes.fromhex(seed)
        except ValueError:
            skipped += 1
            continue
        if len(raw) != 32:
            skipped += 1
            continue
        seeds.append(raw)
    if not seeds:
        return {"test": "T34 seed-value uniformity", "status": "skipped",
                "reason": "no 32-byte hex revealed seeds"}
    n = len(seeds)
    total_bits = n * 256
    ones = sum(bin(byte).count("1") for raw in seeds for byte in raw)
    bit_z = (ones - total_bits / 2) / math.sqrt(total_bits / 4)
    # per-bit-position
    position_ones = [0] * 256
    for raw in seeds:
        for byte_i, byte in enumerate(raw):
            for bit in range(8):
                if byte >> (7 - bit) & 1:
                    position_ones[byte_i * 8 + bit] += 1
    sd = math.sqrt(n / 4)
    position_z = [(c - n / 2) / sd for c in position_ones]
    max_abs_z = max(abs(z) for z in position_z)
    bonferroni_z = NormalDist().inv_cdf(1 - 0.05 / (2 * 256))
    # byte distribution chi-square
    byte_counts = collections.Counter(
        byte for raw in seeds for byte in raw)
    expected = n * 32 / 256
    chi2 = sum((byte_counts.get(v, 0) - expected) ** 2 / expected
               for v in range(256))
    return {
        "test": "T34 seed-value uniformity",
        "status": "ok",
        "seeds": n,
        "skipped_non_256bit": skipped,
        "bit_balance_ones_fraction": round(ones / total_bits, 6),
        "bit_balance_z": round(bit_z, 2),
        "max_abs_per_position_z": round(max_abs_z, 2),
        "bonferroni_bound_z_alpha_0.05": round(bonferroni_z, 2),
        "positions_beyond_bonferroni": sum(
            1 for z in position_z if abs(z) > bonferroni_z),
        "byte_chi2": round(chi2, 2),
        "byte_chi2_df": 255,
        "byte_chi2_p": _chi2_sf(chi2, 255),
        "note": ("This tests generator uniformity, not selection: "
                 "selecting seeds on simulated EV leaves the seed "
                 "bits themselves uniform."),
    }
