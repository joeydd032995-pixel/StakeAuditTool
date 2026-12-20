"""Command-line entry point.

    python -m stake_audit --input DIR_OR_CSV [--input ...] --out DIR
        [--seeds revealed_seeds.json]
        [--reps 200] [--batches 100]
        [--rng-seed 20261205] [--fresh-rng-seed 20261219]
        [--fresh-seed | --no-fresh-seed]

Fresh-seed counterfactual defaults on when revealed seeds are
supplied and bet state is present; --fresh-seed forces the attempt,
--no-fresh-seed skips it. Everything runs locally; no network calls.
"""

from __future__ import annotations

import argparse
import datetime
import json
import os
import sys
import tempfile

from . import __version__
from .catalog_tests import nonce_completeness, seed_pairing, seed_uniformity
from .catalog_tests2 import (account_total_vs_stated_edge, gc_slice,
                             hour_dow_confound, ordering_tests,
                             seed_end_truncation, stake_weighting,
                             stop_cold_decile, stopping_rules)
from .fresh import fresh_seed_counterfactual
from .ingest import load_inputs, load_revealed_seeds
from .report import write_outputs
from .sanitize import prepare
from .stats import seed_groups, stratified_null, totals
from .verify import verify


def run_pipeline(input_paths, out_dir, seeds_path=None,
                 reps=200, batches=100,
                 rng_seed=20261205, fresh_rng_seed=20261219,
                 fresh_mode="auto", progress=None, strip_personal=False):
    privacy = None
    with tempfile.TemporaryDirectory() as tmp:
        if strip_personal:
            extra = [seeds_path] if seeds_path else []
            prep = prepare(list(input_paths) + extra, tmp)
            bets, ingest = load_inputs(prep["inputs"])
            revealed = dict(prep["seeds"]) or None
            privacy = prep["privacy"]
            for entry in ingest["input_files"]:
                entry["path"] = os.path.basename(entry["path"])
        else:
            bets, ingest = load_inputs(input_paths)
            revealed = (load_revealed_seeds(seeds_path)
                        if seeds_path else None)

    report = {
        "metadata": {
            "pipeline_version": __version__,
            "run_timestamp_utc": datetime.datetime.now(
                datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "rng_seeds": {"stratified": rng_seed, "fresh": fresh_rng_seed},
            "reps": reps, "batches": batches,
            "input_files": ingest["input_files"],
        },
        "ingest": {k: v for k, v in ingest.items() if k != "input_files"},
        "privacy": privacy,
        "totals": totals(bets),
        "seed_groups": seed_groups(bets),
    }
    report["stratified_null"] = stratified_null(
        bets, reps=reps, rng_seed=rng_seed)
    report["catalog_tests"] = {
        "T31_nonce_completeness": nonce_completeness(bets),
        "T32_seed_pairing": seed_pairing(bets),
        "T34_seed_uniformity": (seed_uniformity(revealed)
                                if revealed is not None else {
                                    "test": "T34 seed-value uniformity",
                                    "status": "skipped",
                                    "reason": "no revealed seeds supplied"}),
    }
    strat = report["stratified_null"]
    null_mean = (strat["whole"]["lt100"]["null_mean"]
                 if strat.get("status") == "ok" else None)
    observed_below = (strat["whole"]["lt100"]["observed"]
                      if strat.get("status") == "ok" else None)
    observed_decile = None
    if strat.get("status") == "ok":
        observed_decile = [{"decile": d["slice"] + 1,
                            "qualifying_groups": d["qualifying_groups"],
                            "below100": d["lt100"]["observed"]}
                           for d in strat["decile"]]
    report["catalog_tests"].update({
        "T18_ordering": ordering_tests(bets),
        "T20_stopping_rules": stopping_rules(bets, null_mean),
        "T22_stop_cold_decile": stop_cold_decile(bets, observed_decile),
        "T23_stake_weighting": stake_weighting(bets),
        "T26_hour_dow": hour_dow_confound(bets, observed_below, null_mean,
                                          reps=reps, rng_seed=rng_seed),
        "T33_gc_slice": gc_slice(bets, reps=reps, rng_seed=rng_seed),
        "T48_seed_end_truncation": seed_end_truncation(bets, null_mean),
    })

    if revealed is not None:
        report["verification"] = verify(bets, revealed)
    else:
        report["verification"] = {
            "status": "skipped",
            "reason": "no revealed-seeds file supplied (--seeds)"}

    want_fresh = fresh_mode == "on" or (
        fresh_mode == "auto" and revealed is not None)
    if want_fresh:
        if revealed is None:
            report["fresh_seed"] = {
                "status": "skipped",
                "reason": "fresh-seed stage requires revealed seeds "
                          "for the validation gate (--seeds)"}
        else:
            report["fresh_seed"] = fresh_seed_counterfactual(
                bets, revealed, batches=batches, rng_seed=fresh_rng_seed,
                progress=progress)
    else:
        report["fresh_seed"] = {
            "status": "skipped",
            "reason": "disabled or no revealed seeds supplied"}

    fresh_rep = report["fresh_seed"]
    sigma = None
    if fresh_rep.get("status") == "ok":
        sigma = fresh_rep["primary_recorded_blackjack"]["sim_payout_sd"]
    report["catalog_tests"]["T35_account_vs_stated_edge"] = \
        account_total_vs_stated_edge(bets, sigma_override=sigma)

    paths = write_outputs(report, out_dir)
    return report, paths


def main(argv=None):
    parser = argparse.ArgumentParser(
        prog="stake_audit",
        description="Stake.us seed-distribution audit pipeline "
                    "(local by default; optional aggregate publication).")
    parser.add_argument("--input", action="append", required=True,
                        metavar="PATH",
                        help="archive JSON directory/file or CSV; "
                             "repeatable")
    parser.add_argument("--out", required=True, metavar="DIR",
                        help="output directory for report.json/.txt "
                             "and seed_groups.csv")
    parser.add_argument("--seeds", metavar="PATH",
                        help="revealed-seeds JSON "
                             "{serverSeedHash: serverSeed}")
    parser.add_argument("--strip-personal", action="store_true",
                        help="remove personal/unneeded fields and original "
                             "file names from inputs before analysis; "
                             "auto-detect revealed seeds in the inputs")
    parser.add_argument("--publish", action="store_true",
                        help="publish anonymous aggregate metrics to Supabase")
    parser.add_argument("--reps", type=int, default=200,
                        help="stratified shuffle reps (default 200)")
    parser.add_argument("--batches", type=int, default=100,
                        help="fresh-seed batches (default 100)")
    parser.add_argument("--rng-seed", type=int, default=20261205,
                        help="stratified shuffle RNG seed")
    parser.add_argument("--fresh-rng-seed", type=int, default=20261219,
                        help="fresh-seed derivation RNG seed")
    fresh = parser.add_mutually_exclusive_group()
    fresh.add_argument("--fresh-seed", dest="fresh_mode",
                       action="store_const", const="on",
                       help="force fresh-seed counterfactual")
    fresh.add_argument("--no-fresh-seed", dest="fresh_mode",
                       action="store_const", const="off",
                       help="skip fresh-seed counterfactual")
    parser.set_defaults(fresh_mode="auto")
    args = parser.parse_args(argv)

    def progress(done, total):
        if done % 10 == 0 or done == total:
            print(f"fresh-seed batch {done}/{total}", flush=True)

    report, paths = run_pipeline(
        args.input, args.out, seeds_path=args.seeds,
        reps=args.reps,
        batches=args.batches, rng_seed=args.rng_seed,
        fresh_rng_seed=args.fresh_rng_seed, fresh_mode=args.fresh_mode,
        progress=progress, strip_personal=args.strip_personal)

    if args.publish:
        from .publish import publish_report
        try:
            result = publish_report(paths["report_json"])
            print("anonymous aggregate publication: success "
                  f"({result['uploaded_fields']} allow-listed fields)")
        except Exception as exc:
            print(f"anonymous aggregate publication failed: {exc}",
                  file=sys.stderr)
            return 2

    strat = report["stratified_null"]
    print(f"records: {report['ingest']['records_kept']:,}  "
          f"SC bets: {report['totals']['sc']['bets']:,}  "
          f"SC net: {report['totals']['sc']['net']:+,.2f}")
    if strat.get("status") == "ok":
        head = strat["whole"]["lt100"]
        print(f"groups below 100% RTP: {head['observed']}/"
              f"{strat['groups']} vs null {head['null_mean']} ± "
              f"{head['null_sd']} (z = {head['z']:+.2f}, "
              f"{head['reps_ge_observed']}/{head['reps']} reps >= obs)")
    ver = report["verification"]
    if ver.get("status") == "ok":
        print(f"verified SC bets: {ver['sc']['bets_verified']:,} "
              f"mismatches: {ver['mismatches_total']}")
    fresh_rep = report["fresh_seed"]
    if fresh_rep.get("status") == "ok":
        p = fresh_rep["primary_recorded_blackjack"]
        print(f"fresh-seed below-100%: {p['lt100']['observed']}/"
              f"{fresh_rep['seeded_groups']} vs "
              f"{p['lt100']['null_mean']} ± {p['lt100']['null_sd']} "
              f"(z = {p['lt100']['z']:+.2f}); gap "
              f"{p['gap_sc_per_batch']:+,.2f} SC/batch")
    elif fresh_rep.get("status") in ("skipped", "aborted"):
        print(f"fresh-seed stage {fresh_rep['status']}: "
              f"{fresh_rep.get('reason', '')}")
    for label, path in paths.items():
        print(f"{label}: {path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
