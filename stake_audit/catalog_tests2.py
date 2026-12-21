"""Catalog tests T18, T20, T22, T23, T26, T33, T35, T48.

All deterministic. T33 reuses the stratified machinery on gold bets.
"""

from __future__ import annotations

import collections
import datetime
import math
from statistics import NormalDist

import numpy as np

from .model import GC, SC, stratum_of
from .stats import GATE_BETS, GATE_WAGER, stratified_null

STATED_RTP = {}
for _g in ("dice", "limbo", "crash", "mines", "plinko", "keno", "hilo",
           "wheel", "video poker", "primedice"):
    STATED_RTP[_g] = 0.99
for _g in ("dragon tower", "chicken", "slide", "pump", "flip", "drill",
           "moles", "snakes", "darts", "cases", "bars", "packs",
           "rock paper scissors"):
    STATED_RTP[_g] = 0.98
STATED_RTP.update({"diamonds": 0.9829, "baccarat": 0.9890,
                   "roulette": 0.9730, "blackjack": 0.9943})


def _seeded_sc_by_group(bets):
    groups = collections.defaultdict(list)
    for b in bets:
        if b["currency"] == SC and b["server_seed_hash"]:
            groups[b["server_seed_hash"]].append(b)
    for group in groups.values():
        group.sort(key=lambda b: (b["ts"] is None, b["ts"] or 0))
    return groups


def _group_rtps(group_bets):
    wager = sum(b["amount"] for b in group_bets)
    payout = sum(b["payout"] for b in group_bets)
    return wager, payout


# --------------------------------------------------------------------- T20
STOP_RULES = {
    "stop_hot_105": ("hot", 105.0),
    "stop_hot_110": ("hot", 110.0),
    "stop_cold_95": ("cold", 95.0),
    "stop_cold_90": ("cold", 90.0),
}


def _apply_stop_rule(group_bets, kind, threshold, min_wager=20.0):
    wager = payout = 0.0
    kept = []
    for b in group_bets:
        kept.append(b)
        wager += b["amount"]
        payout += b["payout"]
        if wager >= min_wager:
            rtp = 100 * payout / wager if wager else 0
            if kind == "hot" and rtp >= threshold:
                break
            if kind == "cold" and rtp <= threshold:
                break
    return kept


def stopping_rules(bets, null_lt100_mean=None):
    """T20: stop-hot/stop-cold rules on the player's own stream."""
    groups = _seeded_sc_by_group(bets)

    def count(group_map, game=None):
        qualifying = below = 0
        for group in group_map.values():
            subset = [b for b in group
                      if game is None or b["game"] == game]
            wager, payout = _group_rtps(subset)
            if len(subset) >= GATE_BETS and wager >= GATE_WAGER:
                qualifying += 1
                if wager and payout / wager < 1:
                    below += 1
        return qualifying, below

    obs_q, obs_below = count(groups)
    obs_limbo_q, obs_limbo_below = count(groups, game="limbo")
    rules = {}
    for name, (kind, threshold) in STOP_RULES.items():
        truncated = {h: _apply_stop_rule(g, kind, threshold)
                     for h, g in groups.items()}
        q, below = count(truncated)
        lq, lbelow = count(truncated, game="limbo")
        rules[name] = {
            "qualifying_groups": q, "below100": below,
            "limbo_qualifying_groups": lq, "limbo_below100": lbelow,
        }
    return {
        "test": "T20 stopping rules (seed-level)",
        "definition": ("per seed group, chronological SC stream; stop "
                       "once cumulative RTP crosses the threshold "
                       "after >=20 SC wagered; recount gated groups "
                       "below 100% on the truncated stream"),
        "observed": {"qualifying_groups": obs_q, "below100": obs_below,
                     "limbo_qualifying_groups": obs_limbo_q,
                     "limbo_below100": obs_limbo_below},
        "stratified_null_below100_mean": null_lt100_mean,
        "rules": rules,
    }


def stop_cold_decile(bets, observed_decile=None):
    """T22: decile below-100% curve under stop-cold rules."""
    groups = _seeded_sc_by_group(bets)

    def decile_curve(group_map):
        cells = collections.defaultdict(lambda: [0, 0.0, 0.0])
        for h, group in group_map.items():
            n = len(group)
            for pos, b in enumerate(group):
                d = min(9, pos * 10 // n) if n else 0
                cell = cells[(h, d)]
                cell[0] += 1
                cell[1] += b["amount"]
                cell[2] += b["payout"]
        curve = []
        for d in range(10):
            qual = below = 0
            for (h, dd), (n, wager, payout) in cells.items():
                if dd == d and n >= GATE_BETS and wager >= GATE_WAGER:
                    qual += 1
                    if payout / wager < 1:
                        below += 1
            curve.append({"decile": d + 1, "qualifying_groups": qual,
                          "below100": below})
        return curve

    out = {
        "test": "T22 stop-cold decile signature",
        "observed_decile": observed_decile,
        "rules": {},
    }
    for name in ("stop_cold_95", "stop_cold_90", "stop_hot_105"):
        kind, threshold = STOP_RULES[name]
        truncated = {h: _apply_stop_rule(g, kind, threshold)
                     for h, g in groups.items()}
        out["rules"][name] = decile_curve(truncated)
    return out


# --------------------------------------------------------------------- T35
def account_total_vs_stated_edge(bets, sigma_override=None):
    """T35: expected vs actual loss at per-game stated RTPs."""
    sc = [b for b in bets if b["currency"] == SC]
    wager = expected_payout = actual_payout = 0.0
    covered_wager = 0.0
    total_wager = sum(b["amount"] for b in sc)
    by_game = collections.defaultdict(lambda: [0.0, 0.0])
    for b in sc:
        rtp = STATED_RTP.get(str(b["game"]).lower())
        if rtp is None:
            continue
        covered_wager += b["amount"]
        expected_payout += b["amount"] * rtp
        actual_payout += b["payout"]
        by_game[b["game"]][0] += b["amount"]
        by_game[b["game"]][1] += b["payout"]
    wager = covered_wager
    # sigma: bet-level payout variance, multiplier variance within stratum
    strata = collections.defaultdict(list)
    for b in sc:
        if str(b["game"]).lower() in STATED_RTP and b["amount"] > 0:
            strata[stratum_of(b)].append(b["payout"] / b["amount"])
    stratum_var = {}
    for key, mults in strata.items():
        arr = np.asarray(mults)
        stratum_var[key] = float(arr.var()) if len(arr) > 1 else 0.0
    variance = sum(b["amount"] ** 2 * stratum_var.get(stratum_of(b), 0.0)
                   for b in sc
                   if str(b["game"]).lower() in STATED_RTP)
    sigma = sigma_override if sigma_override else math.sqrt(variance)
    game_var = collections.defaultdict(float)
    for b in sc:
        if str(b["game"]).lower() in STATED_RTP:
            game_var[b["game"]] += (b["amount"] ** 2
                                    * stratum_var.get(stratum_of(b), 0.0))
    per_game = []
    for g, (gw, gp) in sorted(by_game.items()):
        sg = math.sqrt(game_var[g])
        st = STATED_RTP[str(g).lower()]
        per_game.append({
            "game": g, "wager_sc": round(gw, 2),
            "rtp_pct": round(100 * gp / gw, 2) if gw else None,
            "stated_rtp_pct": round(100 * st, 2),
            "excess_loss_sc": round(gw * st - gp, 2),
            "z_vs_stated": round((gp - gw * st) / sg, 2) if sg else None})
    expected_loss = wager - expected_payout
    actual_loss = wager - actual_payout
    excess = actual_loss - expected_loss
    z = excess / sigma if sigma else None
    return {
        "test": "T35 account total vs stated edge",
        "covered_wager_sc": round(wager, 2),
        "covered_share_of_sc_wager": (round(wager / total_wager, 4)
                                      if total_wager else None),
        "expected_loss_sc": round(expected_loss, 2),
        "actual_loss_sc": round(actual_loss, 2),
        "excess_loss_sc": round(excess, 2),
        "sigma_sc": round(sigma, 2),
        "z": round(z, 2) if z is not None else None,
        "per_game": per_game,
        "plain_statement": (
            "The money total is within ordinary variance at these bet "
            "sizes (|z| < 2), so it neither supports nor contradicts the "
            "seed-group results."
            if z is not None and abs(z) < 2 else
            "The money total itself is outside ordinary variance "
            "(|z| >= 2) on this archive."),
        "sigma_method": ("fresh-seed batch SD of total payout "
                         "(empirical)" if sigma_override else
                         "sqrt of sum over covered bets of amount^2 x "
                         "multiplier variance within game+config stratum "
                         "(fallback; overstates sigma when high-target "
                         "bets dominate)"),
    }


# --------------------------------------------------------------------- T33
def gc_slice(bets, reps=200, rng_seed=20261205):
    """T33: stratified below-100% count on gold-currency bets."""
    gc = [b for b in bets if b["currency"] == GC]
    if not gc:
        return {"test": "T33 GC slice", "status": "skipped",
                "reason": "no gold-currency bets"}
    result = stratified_null(bets, reps=reps, rng_seed=rng_seed,
                             currency=GC)
    if result.get("status") != "ok":
        return {"test": "T33 GC slice", "status": "skipped",
                "reason": result.get("reason", "")}
    return {
        "test": "T33 GC slice",
        "status": "ok",
        "gc_bets": len(gc),
        "groups_touched": result["groups"],
        "seeded_groups": result["seeded_groups"],
        "gated_groups": result["gated_groups"],
        "whole_lt100": result["whole"]["lt100"],
        "gated_lt100": result["whole_gated"]["lt100"],
    }


# --------------------------------------------------------------------- T48
def seed_end_truncation(bets, null_lt100_mean=None):
    """T48: trim last 10 bets / last 10% per seed, recount."""
    groups = _seeded_sc_by_group(bets)
    # include no-seed group in whole count, trimmed the same way
    noseed = sorted([b for b in bets
                     if b["currency"] == SC and not b["server_seed_hash"]],
                    key=lambda b: (b["ts"] is None, b["ts"] or 0))
    if noseed:
        groups = dict(groups)
        groups[""] = noseed

    def count(trim_fn):
        below = gated_below = gated = 0
        for group in groups.values():
            kept = trim_fn(group)
            wager, payout = _group_rtps(kept)
            if wager > 0 and payout / wager < 1:
                below += 1
            if len(kept) >= GATE_BETS and wager >= GATE_WAGER:
                gated += 1
                if payout / wager < 1:
                    gated_below += 1
        return {"groups": len(groups), "below100": below,
                "gated_groups": gated, "gated_below100": gated_below}

    return {
        "test": "T48 seed-end truncation",
        "observed": count(lambda g: g),
        "trim_last_10_bets": count(lambda g: g[:-10] if len(g) > 10
                                   else g[:0]),
        "trim_last_10pct": count(
            lambda g: g[:len(g) - max(1, len(g) // 10)] if g else g),
        "stratified_null_below100_mean": null_lt100_mean,
    }


# --------------------------------------------------------------------- T18
def ordering_tests(bets, rng_seed=20261208):
    """T18: runs / Mann-Kendall / changepoint on seed RTP series."""
    groups = _seeded_sc_by_group(bets)
    series = []
    for h, group in groups.items():
        wager, payout = _group_rtps(group)
        if wager > 0:
            first_ts = group[0]["ts"] or 0
            series.append((first_ts, 100 * payout / wager))
    series.sort()
    x = np.array([v for _, v in series])
    n = len(x)
    if n < 10:
        return {"test": "T18 ordering tests", "status": "skipped",
                "reason": "fewer than 10 seeded groups"}
    nd = NormalDist()
    # Wald-Wolfowitz runs above/below median
    median = float(np.median(x))
    signs = [1 if v > median else 0 for v in x if v != median]
    n1, n0 = sum(signs), len(signs) - sum(signs)
    runs = 1 + sum(1 for a, b in zip(signs, signs[1:]) if a != b)
    if n1 and n0:
        mu = 2 * n1 * n0 / (n1 + n0) + 1
        var = (2 * n1 * n0 * (2 * n1 * n0 - n1 - n0)
               / ((n1 + n0) ** 2 * (n1 + n0 - 1)))
        z_runs = (runs - mu) / math.sqrt(var) if var > 0 else 0.0
        p_runs = 2 * (1 - nd.cdf(abs(z_runs)))
    else:
        z_runs, p_runs = 0.0, 1.0
    # Mann-Kendall
    s_stat = 0
    for i in range(n):
        s_stat += int(np.sign(x[i + 1:] - x[i]).sum())
    tau = s_stat / (n * (n - 1) / 2)
    tie_counts = collections.Counter(x.tolist())
    tie_term = sum(t * (t - 1) * (2 * t + 5) for t in tie_counts.values())
    var_s = (n * (n - 1) * (2 * n + 5) - tie_term) / 18
    z_mk = ((s_stat - 1) / math.sqrt(var_s) if s_stat > 0 else
            (s_stat + 1) / math.sqrt(var_s) if s_stat < 0 else 0.0)
    p_mk = 2 * (1 - nd.cdf(abs(z_mk)))
    # changepoint: max mean-difference split, permutation p
    def max_split_stat(values):
        best, best_k = 0.0, None
        total = values.sum()
        left = 0.0
        min_seg = max(2, min(10, len(values) // 4))
        for k in range(min_seg, len(values) - min_seg + 1):
            left = values[:k].sum()
            stat = abs(left / k - (total - left) / (len(values) - k))
            if stat > best:
                best, best_k = stat, k
        return best, best_k

    obs_stat, obs_k = max_split_stat(x)
    rng = np.random.default_rng(rng_seed)
    perms = 999
    ge = sum(1 for _ in range(perms)
             if max_split_stat(rng.permutation(x))[0] >= obs_stat)
    return {
        "test": "T18 ordering tests",
        "status": "ok",
        "seeded_groups": n,
        "series": "group RTP % chronological by first SC bet",
        "runs": {"runs": runs, "z": round(z_runs, 2),
                 "p": round(p_runs, 3)},
        "mann_kendall": {"tau": round(float(tau), 3),
                         "z": round(z_mk, 2), "p": round(p_mk, 3)},
        "changepoint": {"after_seed_index": obs_k,
                        "permutation_p": round((ge + 1) / (perms + 1), 3),
                        "permutations": perms, "rng_seed": rng_seed},
    }


# --------------------------------------------------------------------- T23
def stake_weighting(bets):
    """T23: does stake size explain coldness?"""
    groups = _seeded_sc_by_group(bets)
    first_amounts, second_amounts = [], []
    log_mean, rtps = [], []
    for group in groups.values():
        wager, payout = _group_rtps(group)
        half = (len(group) + 1) // 2
        first_amounts += [b["amount"] for b in group[:half]]
        second_amounts += [b["amount"] for b in group[half:]]
        if len(group) >= GATE_BETS and wager >= GATE_WAGER:
            log_mean.append(math.log(wager / len(group)))
            rtps.append(100 * payout / wager)
    corr = (float(np.corrcoef(log_mean, rtps)[0, 1])
            if len(log_mean) > 2 else None)
    sc = [b for b in bets if b["currency"] == SC and b["amount"] > 0]
    amounts = np.array([b["amount"] for b in sc])
    payouts = np.array([b["payout"] for b in sc])
    if len(amounts):
        cutoff = np.quantile(amounts, 0.9)
        top = amounts >= cutoff
        top_rtp = 100 * payouts[top].sum() / amounts[top].sum()
        rest_rtp = 100 * payouts[~top].sum() / amounts[~top].sum()
    else:
        top_rtp = rest_rtp = None
    return {
        "test": "T23 stake-weighting drag",
        "mean_stake_first_half": round(float(np.mean(first_amounts)), 4)
        if first_amounts else None,
        "mean_stake_second_half": round(float(np.mean(second_amounts)), 4)
        if second_amounts else None,
        "second_to_first_stake_ratio": (
            round(float(np.mean(second_amounts) / np.mean(first_amounts)), 3)
            if first_amounts and second_amounts else None),
        "corr_log_mean_bet_vs_group_rtp": (round(corr, 3)
                                           if corr is not None else None),
        "top_amount_decile_rtp_pct": (round(float(top_rtp), 2)
                                      if top_rtp is not None else None),
        "rest_rtp_pct": (round(float(rest_rtp), 2)
                         if rest_rtp is not None else None),
    }


# --------------------------------------------------------------------- T26
def hour_dow_confound(bets, observed_below100=None, null_mean=None,
                      reps=200, rng_seed=20261205):
    """T26: hour/DOW share of gap via bucket-stratified shuffle.

    Re-run the stratified shuffle with strata refined by hour (resp.
    day-of-week). If time-of-day confounded the result, the refined
    null mean moves toward the observed count; the share explained is
    that movement as a fraction of the observed-minus-null gap.
    """
    from .stats import _SCFrame
    fr = _SCFrame(bets)
    if fr.n == 0 or observed_below100 is None or null_mean is None:
        return {"test": "T26 hour/day-of-week confound",
                "status": "skipped",
                "reason": "needs SC bets and stratified null"}
    stamps = [datetime.datetime.fromtimestamp(t, datetime.timezone.utc)
              if not np.isnan(t) else None for t in fr.ts]
    rng = np.random.default_rng(rng_seed)

    def refined_null_mean(bucket_values):
        strata = {}
        codes = np.empty(fr.n, dtype=int)
        for i in range(fr.n):
            key = (fr.scode[i], bucket_values[i])
            if key not in strata:
                strata[key] = len(strata)
            codes[i] = strata[key]
        ord_s = np.argsort(codes, kind="stable")
        counts = []
        for _ in range(reps):
            keys = rng.random(fr.n)
            perm_src = ord_s[np.lexsort((keys[ord_s], codes[ord_s]))]
            mult = np.empty(fr.n)
            mult[ord_s] = fr.mult[perm_src]
            counts.append(int((fr.group_rtp(mult) < 100).sum()))
        return float(np.mean(counts)), float(np.std(counts))

    out = {"test": "T26 hour/day-of-week confound",
           "method": ("stratified shuffle with strata refined by "
                      "bucket; share = null-mean movement / gap"),
           "reps": reps}
    gap = observed_below100 - null_mean
    for label, values in (
            ("hour_of_day_utc",
             [t.hour if t else -1 for t in stamps]),
            ("day_of_week_utc",
             [t.weekday() if t else -1 for t in stamps])):
        mean, sd = refined_null_mean(values)
        entry = {"refined_null_mean": round(mean, 2),
                 "refined_null_sd": round(sd, 2)}
        if abs(gap) >= 5:
            entry["share_of_gap_explained_pct"] = round(
                100 * (mean - null_mean) / gap, 2)
        out[label] = entry
    return out
