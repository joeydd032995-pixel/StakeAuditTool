"""Command-line entry point.

    python -m stake_audit --input DIR_OR_CSV [--input ...] --out DIR
        [--reps 200] [--rng-seed 20261205] [--strip-personal] [--publish]

Input is archive data only: daily archive JSON files or a pre-parsed CSV.
Everything runs locally; no network calls unless --publish is given.
"""

from __future__ import annotations

import argparse
import datetime
import json
import os
import sys
import tempfile

from . import __version__
from .catalog_tests import nonce_completeness, seed_pairing
from .catalog_tests2 import (account_total_vs_stated_edge, gc_slice,
                             hour_dow_confound, ordering_tests,
                             seed_end_truncation, stake_weighting,
                             stop_cold_decile, stopping_rules)
from .ingest import load_inputs
from .report import write_outputs
from .sanitize import prepare
from .stats import seed_groups, stratified_null, totals


def run_pipeline(input_paths, out_dir, reps=200, rng_seed=20261205,
                 progress=None, strip_personal=False):
    privacy = None
    with tempfile.TemporaryDirectory() as tmp:
        if strip_personal:
            prep = prepare(list(input_paths), tmp)
            bets, ingest = load_inputs(prep["inputs"])
            privacy = prep["privacy"]
            for entry in ingest["input_files"]:
                entry["path"] = os.path.basename(entry["path"])
        else:
            bets, ingest = load_inputs(input_paths)

    report = {
        "metadata": {
            "pipeline_version": __version__,
            "run_timestamp_utc": datetime.datetime.now(
                datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "rng_seeds": {"stratified": rng_seed},
            "reps": reps,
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

    report["catalog_tests"]["T35_account_vs_stated_edge"] = \
        account_total_vs_stated_edge(bets)

    paths = write_outputs(report, out_dir)
    return report, paths


def main(argv=None):
    parser = argparse.ArgumentParser(
        prog="stake_audit",
        description="Seed-distribution audit pipeline for Stake.us-format archives "
                    "(local by default; optional aggregate publication).")
    parser.add_argument("--input", action="append", required=True,
                        metavar="PATH",
                        help="archive JSON directory/file or CSV; "
                             "repeatable")
    parser.add_argument("--out", required=True, metavar="DIR",
                        help="output directory for report.json/.txt "
                             "and seed_groups.csv")
    parser.add_argument("--strip-personal", action="store_true",
                        help="remove personal/unneeded fields and original "
                             "file names from inputs before analysis")
    parser.add_argument("--publish", action="store_true",
                        help="publish anonymous aggregate metrics to Supabase")
    parser.add_argument("--reps", type=int, default=200,
                        help="stratified shuffle reps (default 200)")
    parser.add_argument("--rng-seed", type=int, default=20261205,
                        help="stratified shuffle RNG seed")
    args = parser.parse_args(argv)

    report, paths = run_pipeline(
        args.input, args.out, reps=args.reps, rng_seed=args.rng_seed,
        strip_personal=args.strip_personal)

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
    for label, path in paths.items():
        print(f"{label}: {path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
