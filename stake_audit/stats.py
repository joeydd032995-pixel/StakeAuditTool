"""Archive totals, seed-group table, stratified shuffle null, temporal
patterns and threshold scan.

Headline method: permute payout multipliers within
each exact game+config/target stratum (bets with no known config are
stratified by game alone), re-aggregate payouts by seed group, and
count groups below RTP thresholds. The no-seed group is included in
the whole-archive count; a gated variant restricts to groups with
>= 20 bets and >= 20 SC wager. Per-game counts use the same gate on
that game. All analysis is SC ('sweeps') only.
"""

from __future__ import annotations

import collections

import numpy as np

from .model import GC, SC, group_key, stratum_of

BINS = [(0, 90), (90, 95), (95, 97.75), (97.75, 100), (100, 102),
        (102, 105), (105, 110), (110, 150), (150, float("inf"))]
GATE_BETS = 20
GATE_WAGER = 20.0
THRESHOLDS = (100.0, 98.0, 97.75)


def _rtp(payout, wager):
    return round(100.0 * payout / wager, 2) if wager else None


def totals(bets):
    out = {}
    for label, subset in (
            ("all", bets),
            ("sc", [b for b in bets if b["currency"] == SC]),
            ("gc", [b for b in bets if b["currency"] == GC])):
        wager = sum(b["amount"] for b in subset)
        payout = sum(b["payout"] for b in subset)
        out[label] = {
            "bets": len(subset),
            "wager": round(wager, 2),
            "payout": round(payout, 2),
            "rtp_pct": _rtp(payout, wager),
            "net": round(payout - wager, 2),
        }
    by_game = collections.defaultdict(list)
    for b in bets:
        if b["currency"] == SC:
            by_game[b["game"]].append(b)
    out["per_game_sc"] = []
    for game, subset in sorted(by_game.items(),
                               key=lambda kv: -sum(b["amount"]
                                                   for b in kv[1])):
        wager = sum(b["amount"] for b in subset)
        payout = sum(b["payout"] for b in subset)
        out["per_game_sc"].append({
            "game": game, "bets": len(subset),
            "wager": round(wager, 2), "payout": round(payout, 2),
            "rtp_pct": _rtp(payout, wager),
            "net": round(payout - wager, 2),
        })
    return out


def seed_groups(bets):
    """Per-group SC table, chronological by first bet. Hash prefix only."""
    groups = {}
    for b in bets:
        if b["currency"] != SC:
            continue
        key = group_key(b)
        g = groups.setdefault(key, {
            "hash_prefix": key[:8] if key else "(no seed)",
            "seeded": bool(key), "bets": 0, "wager": 0.0, "payout": 0.0,
            "first": None, "last": None, "games": set(),
        })
        g["bets"] += 1
        g["wager"] += b["amount"]
        g["payout"] += b["payout"]
        ts = b["created_at"]
        if ts:
            g["first"] = ts if g["first"] is None or ts < g["first"] else g["first"]
            g["last"] = ts if g["last"] is None or ts > g["last"] else g["last"]
        g["games"].add(b["game"])
    rows = []
    for g in sorted(groups.values(), key=lambda g: (g["first"] or "")):
        rows.append({
            "hash_prefix": g["hash_prefix"], "seeded": g["seeded"],
            "bets": g["bets"], "wager": round(g["wager"], 2),
            "payout": round(g["payout"], 2),
            "rtp_pct": _rtp(g["payout"], g["wager"]),
            "first": g["first"], "last": g["last"],
            "games": len(g["games"]),
            "gated": g["bets"] >= GATE_BETS and g["wager"] >= GATE_WAGER,
        })
    return rows


def _summ(obs, reps):
    reps = np.asarray(reps, dtype=float)
    sd = float(reps.std())
    return {
        "observed": int(obs),
        "null_mean": round(float(reps.mean()), 2),
        "null_sd": round(sd, 2),
        "null_min": int(reps.min()), "null_max": int(reps.max()),
        "z": round((obs - reps.mean()) / sd, 2) if sd else None,
        "reps_ge_observed": int((reps >= obs).sum()),
        "reps": int(len(reps)),
    }


def _bands(rtp_values):
    counts = [0] * len(BINS)
    for v in rtp_values:
        if v is None or (isinstance(v, float) and np.isnan(v)):
            continue
        for i, (lo, hi) in enumerate(BINS):
            if lo <= v < hi:
                counts[i] += 1
                break
    return counts



# ------------------------------------------------------- catalog T15-T17
def _gammaincc(a, x):
    """Regularized upper incomplete gamma Q(a, x) (Numerical Recipes)."""
    import math
    if x < 0 or a <= 0:
        return float("nan")
    if x == 0:
        return 1.0
    gln = math.lgamma(a)
    if x < a + 1.0:  # series for P, return 1-P
        ap, total, delta = a, 1.0 / a, 1.0 / a
        for _ in range(1000):
            ap += 1.0
            delta *= x / ap
            total += delta
            if abs(delta) < abs(total) * 1e-15:
                break
        return 1.0 - total * math.exp(-x + a * math.log(x) - gln)
    # continued fraction for Q
    tiny = 1e-300
    b, c, d = x + 1.0 - a, 1.0 / tiny, 1.0 / (x + 1.0 - a)
    h = d
    for i in range(1, 1000):
        an = -i * (i - a)
        b += 2.0
        d = an * d + b
        if abs(d) < tiny:
            d = tiny
        c = b + an / c
        if abs(c) < tiny:
            c = tiny
        d = 1.0 / d
        delta = d * c
        h *= delta
        if abs(delta - 1.0) < 1e-15:
            break
    return math.exp(-x + a * math.log(x) - gln) * h


def _chi2_sf(x, df):
    return _gammaincc(df / 2.0, x / 2.0)


def _cumulative_crossings(fr, obs_rtp, rep_rtp):
    """T15: cumulative below-100% count vs chronological seed order."""
    import datetime
    order = np.argsort(np.nan_to_num(fr.first_ts, nan=np.inf),
                       kind="stable")
    obs_below = (obs_rtp[order] < 100).astype(float)
    rep_below = (rep_rtp[:, order] < 100).astype(float)
    obs_cum = np.cumsum(obs_below)
    rep_cum = np.cumsum(rep_below, axis=1)
    mean = rep_cum.mean(axis=0)
    sd = rep_cum.std(axis=0)
    z = np.where(sd > 0, (obs_cum - mean) / np.where(sd > 0, sd, 1), 0.0)

    def stamp(k):
        ts = fr.first_ts[order[k]]
        if np.isnan(ts):
            return None
        return datetime.datetime.fromtimestamp(
            ts, datetime.timezone.utc).strftime("%Y-%m-%d")

    def crossing(threshold):
        above = z >= threshold
        if not above.any():
            return {"crossed": False}
        first = int(np.argmax(above))
        # sustained: first index from which z never drops below threshold
        sustained = None
        for k in range(len(z)):
            if above[k:].all():
                sustained = k
                break
        return {
            "crossed": True,
            "first_seed_index": first + 1,
            "first_date": stamp(first),
            "sustained_from_seed_index": (sustained + 1
                                          if sustained is not None else None),
            "sustained_from_date": (stamp(sustained)
                                    if sustained is not None else None),
        }

    peak = int(np.argmax(z))
    return {
        "test": "T15 cumulative crossings",
        "order": "seed groups chronological by first SC bet "
                 "(no-seed group at its first-bet position)",
        "groups": int(fr.ngroups),
        "z2_crossing": crossing(2.0),
        "z3_crossing": crossing(3.0),
        "peak_z": round(float(z[peak]), 2),
        "peak_seed_index": peak + 1,
        "peak_date": stamp(peak),
        "final_z": round(float(z[-1]), 2),
        "curve": [{"seed_index": int(k + 1), "date": stamp(k),
                   "observed_cum_below100": int(obs_cum[k]),
                   "null_mean": round(float(mean[k]), 2),
                   "null_sd": round(float(sd[k]), 2),
                   "z": round(float(z[k]), 2)}
                  for k in range(len(z))],
    }


def _gof(obs_values, rep_values, obs_bands, rep_bands):
    """T16: KS D, Anderson-Darling A2, band chi-square vs null reps."""
    obs = np.sort(np.asarray(obs_values, dtype=float))
    obs = obs[~np.isnan(obs)]
    reps = np.asarray(rep_values, dtype=float)
    pooled = np.sort(reps[~np.isnan(reps)])

    def cdf_null(x):
        return np.searchsorted(pooled, x, side="right") / len(pooled)

    def ks_d(sample):
        sample = np.sort(sample[~np.isnan(sample)])
        n = len(sample)
        ecdf = np.arange(1, n + 1) / n
        return float(np.max(np.abs(ecdf - cdf_null(sample))))

    def ad_a2(sample):
        sample = np.sort(sample[~np.isnan(sample)])
        n = len(sample)
        f = np.clip(cdf_null(sample), 1e-12, 1 - 1e-12)
        i = np.arange(1, n + 1)
        return float(-n - np.sum((2 * i - 1) / n
                                 * (np.log(f) + np.log(1 - f[::-1]))))

    def band_chi2(bands, null_means):
        bands = np.asarray(bands, dtype=float)
        return float(np.sum((bands - null_means) ** 2
                            / np.where(null_means > 0, null_means, np.inf)))

    null_band_means = rep_bands.mean(axis=0)
    d_obs, a_obs = ks_d(obs), ad_a2(obs)
    chi_obs = band_chi2(obs_bands, null_band_means)
    d_reps = np.array([ks_d(reps[r]) for r in range(len(reps))])
    a_reps = np.array([ad_a2(reps[r]) for r in range(len(reps))])
    chi_reps = np.array([band_chi2(rep_bands[r], null_band_means)
                         for r in range(len(reps))])
    return {
        "n_groups": int(len(obs)),
        "ks_d": round(d_obs, 4),
        "ks_mc_p": round(float((d_reps >= d_obs).mean()), 4),
        "anderson_darling_a2": round(a_obs, 3),
        "ad_mc_p": round(float((a_reps >= a_obs).mean()), 4),
        "band_chi2": round(chi_obs, 2),
        "band_chi2_df": int(len(obs_bands) - 1),
        "band_chi2_mc_p": round(float((chi_reps >= chi_obs).mean()), 4),
        "band_chi2_asymptotic_p": _chi2_sf(chi_obs, len(obs_bands) - 1),
        "reps": int(len(reps)),
    }


def _fisher(per_game):
    """T17: Fisher combined per-game below-100% p-values."""
    import math
    from statistics import NormalDist
    nd = NormalDist()

    def combine(games):
        ps = {}
        for g in games:
            z = per_game[g]["lt100"]["z"]
            if z is None:
                continue
            ps[g] = max(1.0 - nd.cdf(z), 1e-300)
        if not ps:
            return None
        chi2 = -2.0 * sum(math.log(p) for p in ps.values())
        df = 2 * len(ps)
        return {"games": sorted(ps),
                "per_game_p_normal_approx": {g: ps[g] for g in sorted(ps)},
                "chi2": round(chi2, 2), "df": df,
                "p": _chi2_sf(chi2, df)}

    trio = [g for g in ("limbo", "dice", "Moles") if g in per_game]
    return {
        "test": "T17 Fisher combined per-game p-values",
        "limbo_dice_moles": combine(trio) if len(trio) == 3 else None,
        "all_games": combine(sorted(per_game)),
        "caveat": ("Per-game tests share the same physical seeds, so "
                   "they are not independent; Fisher's combined p is "
                   "approximate and overstated to that degree."),
    }


class _SCFrame:
    """Numpy view of SC bets with group/stratum/game codes."""

    def __init__(self, bets, currency=SC):
        self.currency = currency
        self.bets = [b for b in bets if b["currency"] == currency]
        self.n = len(self.bets)
        self.amt = np.array([b["amount"] for b in self.bets])
        self.pay = np.array([b["payout"] for b in self.bets])
        self.mult = np.where(self.amt > 0,
                             self.pay / np.where(self.amt > 0, self.amt, 1),
                             0.0)
        hashes = [group_key(b) for b in self.bets]
        self.group_keys = sorted(set(hashes),
                                 key=lambda h: (h != "", h))
        gindex = {h: i for i, h in enumerate(self.group_keys)}
        self.gcode = np.array([gindex[h] for h in hashes])
        self.ngroups = len(self.group_keys)
        self.seeded_group = np.array([bool(h) for h in self.group_keys])
        strata = [stratum_of(b) for b in self.bets]
        self.strata_names = sorted(set(strata))
        sindex = {s: i for i, s in enumerate(self.strata_names)}
        self.scode = np.array([sindex[s] for s in strata])
        games = [b["game"] for b in self.bets]
        self.game_names = sorted(set(games))
        game_index = {g: i for i, g in enumerate(self.game_names)}
        self.gamecode = np.array([game_index[g] for g in games])
        self.ts = np.array([b["ts"] if b["ts"] is not None else np.nan
                            for b in self.bets])
        self.wager_g = np.bincount(self.gcode, weights=self.amt,
                                    minlength=self.ngroups)
        self.first_ts = np.full(self.ngroups, np.inf)
        valid = ~np.isnan(self.ts)
        np.minimum.at(self.first_ts, self.gcode[valid], self.ts[valid])
        self.first_ts[np.isinf(self.first_ts)] = np.nan
        self.n_g = np.bincount(self.gcode, minlength=self.ngroups)
        self.gated_g = (self.n_g >= GATE_BETS) & (self.wager_g >= GATE_WAGER)
        self.exact_cfg_bets = sum(1 for b in self.bets if b["cfg"])

    def group_rtp(self, mult):
        payout = np.bincount(self.gcode, weights=self.amt * mult,
                              minlength=self.ngroups)
        return np.where(self.wager_g > 0,
                        payout / np.where(self.wager_g > 0, self.wager_g, 1)
                        * 100, np.nan)


def stratified_null(bets, reps=200, rng_seed=20261205, currency=SC):
    """Stratified shuffle null + split-half + decile + clock-half +
    threshold scan, all from the same permutation reps."""
    fr = _SCFrame(bets, currency=currency)
    if fr.n == 0 or fr.ngroups == 0:
        return {"status": "skipped", "reason": f"no {currency} bets"}
    rng = np.random.default_rng(rng_seed)

    obs_rtp = fr.group_rtp(fr.mult)
    obs_bands = _bands(obs_rtp)
    obs_bands_gated = _bands(obs_rtp[fr.gated_g])

    # per-game qualifying masks
    game_fix = {}
    for gi, game in enumerate(fr.game_names):
        idx = np.where(fr.gamecode == gi)[0]
        w = np.bincount(fr.gcode[idx], weights=fr.amt[idx],
                        minlength=fr.ngroups)
        n = np.bincount(fr.gcode[idx], minlength=fr.ngroups)
        qual = (n >= GATE_BETS) & (w >= GATE_WAGER)
        if qual.sum() >= 5:
            game_fix[game] = {"idx": idx, "wager": w, "qual": qual}

    def game_lt100(mult, fix):
        idx = fix["idx"]
        p = np.bincount(fr.gcode[idx], weights=fr.amt[idx] * mult[idx],
                        minlength=fr.ngroups)
        w = fix["wager"]
        rtp = np.where(w > 0, p / np.where(w > 0, w, 1) * 100, np.nan)
        return int((rtp[fix["qual"]] < 100).sum())

    # ---- temporal slice assignments (seeded bets only) ----
    seeded = fr.seeded_group[fr.gcode]
    sidx = np.where(seeded)[0]
    # chronological order within group (stable; ts ties keep input order)
    order = sidx[np.lexsort((sidx, np.nan_to_num(fr.ts[sidx]),
                             fr.gcode[sidx]))]
    pos_in_group = np.zeros(fr.n, dtype=int)
    count_in_group = np.zeros(fr.n, dtype=int)
    decile = np.full(fr.n, -1, dtype=int)
    half_count = np.full(fr.n, -1, dtype=int)
    half_wager = np.full(fr.n, -1, dtype=int)
    clock_half = np.full(fr.n, -1, dtype=int)
    multi_day_groups = set()
    by_group = collections.defaultdict(list)
    for i in order:
        by_group[fr.gcode[i]].append(i)
    for g, idxs in by_group.items():
        idxs = np.array(idxs)
        total_n = len(idxs)
        total_w = fr.amt[idxs].sum()
        cum_w = np.cumsum(fr.amt[idxs]) - fr.amt[idxs]
        for pos, i in enumerate(idxs):
            pos_in_group[i] = pos
            count_in_group[i] = total_n
            decile[i] = min(9, pos * 10 // total_n)
            half_count[i] = 0 if pos < (total_n + 1) // 2 else 1
            half_wager[i] = 0 if cum_w[pos] < total_w / 2 else 1
        stamps = fr.ts[idxs]
        stamps = stamps[~np.isnan(stamps)]
        if len(stamps) and (stamps.max() - stamps.min()) >= 86400:
            multi_day_groups.add(g)
            mid = (stamps.min() + stamps.max()) / 2
            for i in idxs:
                if not np.isnan(fr.ts[i]):
                    clock_half[i] = 0 if fr.ts[i] < mid else 1

    class SlicePrep:
        """Precomputed (group, slice) cells; per-rep cost is one bincount."""

        def __init__(self, assign, n_slices, group_mask=None):
            mask = assign >= 0
            if group_mask is not None:
                mask &= group_mask[fr.gcode]
            self.mask = mask
            self.n_slices = n_slices
            self.cell = fr.gcode[mask] * n_slices + assign[mask]
            ncells = fr.ngroups * n_slices
            self.wager = np.bincount(self.cell, weights=fr.amt[mask],
                                     minlength=ncells)
            n = np.bincount(self.cell, minlength=ncells)
            self.qual = (n >= GATE_BETS) & (self.wager >= GATE_WAGER)
            self.cells_by_slice = [
                np.arange(fr.ngroups) * n_slices + s
                for s in range(n_slices)]

        def stats(self, mult):
            payout = np.bincount(self.cell,
                                 weights=fr.amt[self.mask] * mult[self.mask],
                                 minlength=len(self.wager))
            rtp = np.where(self.wager > 0,
                           payout / np.where(self.wager > 0, self.wager, 1)
                           * 100, np.nan)
            out = []
            for cells in self.cells_by_slice:
                vals = rtp[cells][self.qual[cells]]
                out.append({"nqual": int(self.qual[cells].sum()),
                            "lt100": int((vals < 100).sum()),
                            "median_rtp": (round(float(np.median(vals)), 2)
                                           if len(vals) else None)})
            return out

    multi_mask = np.array([g in multi_day_groups
                           for g in range(fr.ngroups)])
    prep_half_count = SlicePrep(half_count, 2)
    prep_half_wager = SlicePrep(half_wager, 2)
    prep_decile = SlicePrep(decile, 10)
    prep_clock = SlicePrep(clock_half, 2, group_mask=multi_mask)
    obs_half_count = prep_half_count.stats(fr.mult)
    obs_half_wager = prep_half_wager.stats(fr.mult)
    obs_decile = prep_decile.stats(fr.mult)
    obs_clock = prep_clock.stats(fr.mult)

    # ---- permutation reps ----
    ord_s = np.argsort(fr.scode, kind="stable")
    rep_rtp = np.zeros((reps, fr.ngroups))
    rep_bands = np.zeros((reps, len(BINS)), dtype=int)
    rep_bands_gated = np.zeros((reps, len(BINS)), dtype=int)
    rep_game = {g: np.zeros(reps, dtype=int) for g in game_fix}
    rep_half_count = np.zeros((reps, 2), dtype=int)
    rep_half_wager = np.zeros((reps, 2), dtype=int)
    rep_decile = np.zeros((reps, 10), dtype=int)
    rep_clock = np.zeros((reps, 2), dtype=int)
    rep_seeded_rtp = np.zeros(reps)
    seeded_wager = fr.amt[seeded].sum()

    for rep in range(reps):
        keys = rng.random(fr.n)
        perm_src = ord_s[np.lexsort((keys[ord_s], fr.scode[ord_s]))]
        mult = np.empty(fr.n)
        mult[ord_s] = fr.mult[perm_src]
        rtp = fr.group_rtp(mult)
        rep_rtp[rep] = rtp
        rep_bands[rep] = _bands(rtp)
        rep_bands_gated[rep] = _bands(rtp[fr.gated_g])
        for game, fix in game_fix.items():
            rep_game[game][rep] = game_lt100(mult, fix)
        rep_half_count[rep] = [s["lt100"] for s in
                               prep_half_count.stats(mult)]
        rep_half_wager[rep] = [s["lt100"] for s in
                               prep_half_wager.stats(mult)]
        rep_decile[rep] = [s["lt100"] for s in prep_decile.stats(mult)]
        rep_clock[rep] = [s["lt100"] for s in prep_clock.stats(mult)]
        if seeded_wager:
            rep_seeded_rtp[rep] = (100 * (fr.amt[seeded] * mult[seeded]).sum()
                                   / seeded_wager)

    def cut(obs_values, rep_matrix_values):
        return {f"lt{int(t) if t == int(t) else t}":
                _summ(int((obs_values < t).sum()),
                      (rep_matrix_values < t).sum(axis=1))
                for t in THRESHOLDS}

    band_rows = []
    for i, (lo, hi) in enumerate(BINS):
        label = f"{lo:g}-{'inf' if hi == float('inf') else f'{hi:g}'}"
        band_rows.append({
            "band_pct": label,
            "observed": obs_bands[i],
            "null_mean": round(float(rep_bands[:, i].mean()), 2),
            "null_sd": round(float(rep_bands[:, i].std()), 2),
            "observed_gated": obs_bands_gated[i],
            "null_mean_gated": round(float(rep_bands_gated[:, i].mean()), 2),
        })

    threshold_scan = []
    for t in np.arange(100.0, 84.75, -0.25):
        entry = _summ(int((obs_rtp < t).sum()), (rep_rtp < t).sum(axis=1))
        entry["threshold_pct"] = round(float(t), 2)
        threshold_scan.append(entry)

    per_game = {}
    for game, fix in game_fix.items():
        per_game[game] = {
            "qualifying_groups": int(fix["qual"].sum()),
            "lt100": _summ(game_lt100(fr.mult, fix), rep_game[game]),
        }

    def temporal(obs, rep_matrix):
        return [{"slice": i, "qualifying_groups": obs[i]["nqual"],
                 "median_rtp_pct": obs[i]["median_rtp"],
                 "lt100": _summ(obs[i]["lt100"], rep_matrix[:, i])}
                for i in range(len(obs))]

    seeded_payout = fr.pay[seeded].sum()
    return {
        "status": "ok",
        "method": ("permute payout multipliers within exact game+config/"
                   "target stratum (game alone when config unknown), "
                   "aggregate by seed group"),
        "reps": reps,
        "rng_seed": rng_seed,
        "groups": int(fr.ngroups),
        "seeded_groups": int(fr.seeded_group.sum()),
        "no_seed_group_included": bool((~fr.seeded_group).any()),
        "gated_groups": int(fr.gated_g.sum()),
        "gate": f">= {GATE_BETS} bets and >= {GATE_WAGER:g} SC wager",
        "strata": len(fr.strata_names),
        "bets_exact_cfg": int(fr.exact_cfg_bets),
        "bets_game_alone_stratum": int(fr.n - fr.exact_cfg_bets),
        "whole": cut(obs_rtp, rep_rtp),
        "whole_gated": cut(obs_rtp[fr.gated_g], rep_rtp[:, fr.gated_g]),
        "bands": band_rows,
        "per_game_lt100": per_game,
        "threshold_scan": threshold_scan,
        "split_half_count": temporal(obs_half_count, rep_half_count),
        "split_half_wager": temporal(obs_half_wager, rep_half_wager),
        "decile": temporal(obs_decile, rep_decile),
        "clock_half_multiday": {
            "multi_day_groups": len(multi_day_groups),
            "definition": ("groups spanning >= 24h; bets split at the "
                           "midpoint of the group's first-to-last-bet "
                           "clock span"),
            "halves": temporal(obs_clock, rep_clock),
        },
        "cumulative_crossings_T15": _cumulative_crossings(
            fr, obs_rtp, rep_rtp),
        "goodness_of_fit_T16": {
            "test": "T16 formal goodness-of-fit vs stratified null",
            "whole": _gof(obs_rtp, rep_rtp, obs_bands, rep_bands),
            "gated": _gof(obs_rtp[fr.gated_g], rep_rtp[:, fr.gated_g],
                          obs_bands_gated, rep_bands_gated),
        },
        "fisher_combined_T17": _fisher(per_game),
        "level_check": {
            "observed_seeded_rtp_pct": _rtp(seeded_payout, seeded_wager),
            "null_implied_seeded_rtp_mean": round(
                float(rep_seeded_rtp.mean()), 2),
            "null_implied_seeded_rtp_sd": round(
                float(rep_seeded_rtp.std()), 2),
            "note": ("shuffle preserves total payout; this is the "
                     "wager-weighted seeded RTP under re-dealt "
                     "multipliers, a level check, not the headline"),
        },
    }
