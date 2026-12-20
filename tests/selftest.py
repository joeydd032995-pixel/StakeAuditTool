#!/usr/bin/env python3
"""Self-test on the bundled synthetic fixtures (no real player data).

  python tests/selftest.py            # fair + cold + determinism
  python tests/selftest.py --fair     # fair fixture only
  python tests/selftest.py --cold     # cold fixture only

Fair fixture: uniform random server seeds, fair by construction.
A correct run shows no anomaly (headline |z| small, verification
clean) — the pipeline must not cry wolf.

Cold fixture: seed assignment deliberately filtered toward
below-100% group RTPs (see stake_audit/synthetic.py generate_cold),
outcomes otherwise produced by the verified mappings. A correct run
must detect it (headline z strongly positive, ~0 reps >= observed,
on both nulls) while verification stays clean — detection power
without any real player's data.

Determinism: the fair fixture is run twice; report.json must be
identical except the run timestamp.

Exit code 0 = all checks passed.
"""

import argparse
import copy
import json
import os
import sys
import tempfile

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from stake_audit.cli import run_pipeline  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
EXPECTED = json.load(open(os.path.join(HERE, "expected_outputs.json")))
FAILURES = []

CATALOG_KEYS = ("T18_ordering", "T20_stopping_rules",
                "T22_stop_cold_decile", "T23_stake_weighting",
                "T26_hour_dow", "T31_nonce_completeness",
                "T32_seed_pairing", "T33_gc_slice",
                "T34_seed_uniformity", "T35_account_vs_stated_edge",
                "T48_seed_end_truncation")


def check(label, condition, detail=""):
    status = "PASS" if condition else "FAIL"
    print(f"[{status}] {label}" + (f" — {detail}" if detail else ""))
    if not condition:
        FAILURES.append(label)


def run_fixture(name, batches=50):
    archive = os.path.join(HERE, "..", "fixtures",
                           f"synthetic_{name}_archive"
                           if name == "cold" else "synthetic_archive")
    seeds = os.path.join(
        HERE, "..", "fixtures",
        "synthetic_cold_revealed_seeds.json" if name == "cold"
        else "synthetic_revealed_seeds.json")
    with tempfile.TemporaryDirectory() as tmp:
        report, paths = run_pipeline([archive], tmp, seeds_path=seeds,
                                     batches=batches)
        with open(paths["report_txt"], encoding="utf-8") as fh:
            report_txt = fh.read()
    return report, report_txt


def check_common(label, report, report_txt, exp):
    check(f"{label} records",
          report["ingest"]["records_kept"] == exp["records"],
          str(report["ingest"]["records_kept"]))
    strat = report["stratified_null"]
    check(f"{label} seed groups", strat["groups"] == exp["groups"],
          str(strat["groups"]))
    check(f"{label} observed below-100% exact",
          strat["whole"]["lt100"]["observed"]
          == exp["observed_below100"],
          str(strat["whole"]["lt100"]["observed"]))
    ver = report["verification"]
    check(f"{label} verified exact, zero mismatches",
          ver["sc"]["bets_verified"] == exp["verified_sc_bets"]
          and ver["mismatches_total"] == exp["mismatches"]
          and len(ver["commitment_failures"]) == 0,
          f"{ver['sc']['bets_verified']} verified, "
          f"{ver['mismatches_total']} mismatches")
    catalog = report.get("catalog_tests") or {}
    check(f"{label} all catalog tests present",
          all(k in catalog for k in CATALOG_KEYS))
    check(f"{label} T31 no missing nonces",
          (catalog.get("T31_nonce_completeness") or {})
          .get("interior_missing_nonces") == 0)
    check(f"{label} T32 exact 1:1 pairing",
          (catalog.get("T32_seed_pairing") or {})
          .get("exact_1_to_1") is True)
    t35 = catalog.get("T35_account_vs_stated_edge") or {}
    check(f"{label} T35 plain statement present",
          "ordinary variance" in t35.get("plain_statement", ""))
    check(f"{label} plain-language verdict in report.txt",
          "Verdict (uploaded data vs fair dealing):" in report_txt)
    check(f"{label} no reference_* fields in report",
          "reference_" not in json.dumps(report))


def check_fair(report, report_txt):
    exp = EXPECTED["fair_fixture"]
    check_common("fair", report, report_txt, exp)
    head = report["stratified_null"]["whole"]["lt100"]
    check("fair stratified |z| small (no false alarm)",
          head["z"] is not None
          and abs(head["z"]) <= exp["stratified_lt100_z_abs_max"],
          f"z={head['z']}, {head['observed']} observed vs null "
          f"{head['null_mean']} ± {head['null_sd']}")
    gof = (report["stratified_null"].get("goodness_of_fit_T16")
           or {}).get("whole") or {}
    check("fair T16 MC p not tiny",
          gof.get("ks_mc_p", 0) > exp["t16_ks_mc_p_min"],
          str(gof.get("ks_mc_p")))
    fresh = report["fresh_seed"]
    check("fair fresh stage ok", fresh["status"] == "ok",
          fresh.get("status", ""))
    if fresh["status"] == "ok":
        zf = fresh["primary_recorded_blackjack"]["lt100"]["z"]
        check("fair fresh |z| small",
              zf is not None and abs(zf) <= exp["fresh_lt100_z_abs_max"],
              f"z={zf}")


def check_cold(report, report_txt):
    exp = EXPECTED["cold_fixture"]
    check_common("cold", report, report_txt, exp)
    head = report["stratified_null"]["whole"]["lt100"]
    check("cold stratified z strongly positive (detected)",
          head["z"] is not None
          and head["z"] >= exp["stratified_lt100_z_min"],
          f"z={head['z']}, {head['observed']} observed vs null "
          f"{head['null_mean']} ± {head['null_sd']}")
    check("cold stratified reps >= observed ~0",
          head["reps_ge_observed"]
          <= exp["stratified_reps_ge_observed_max"],
          f"{head['reps_ge_observed']}/{head['reps']}")
    gof = (report["stratified_null"].get("goodness_of_fit_T16")
           or {}).get("whole") or {}
    check("cold T16 MC p tiny",
          gof.get("ks_mc_p", 1) <= exp["t16_ks_mc_p_max"],
          str(gof.get("ks_mc_p")))
    fresh = report["fresh_seed"]
    check("cold fresh stage ok", fresh["status"] == "ok",
          fresh.get("status", ""))
    if fresh["status"] == "ok":
        p = fresh["primary_recorded_blackjack"]
        check("cold fresh z strongly positive (detected)",
              p["lt100"]["z"] is not None
              and p["lt100"]["z"] >= exp["fresh_lt100_z_min"],
              f"z={p['lt100']['z']}, {p['lt100']['observed']} observed "
              f"vs null {p['lt100']['null_mean']} ± "
              f"{p['lt100']['null_sd']}")
        check("cold fresh batches >= observed ~0",
              p["lt100"]["reps_ge_observed"]
              <= exp["fresh_reps_ge_observed_max"],
              f"{p['lt100']['reps_ge_observed']}/{fresh['batches']}")
        check("cold fresh money gap positive",
              p["gap_sc_per_batch"]
              > exp["fresh_gap_sc_per_batch_min"],
              f"{p['gap_sc_per_batch']:+.2f} SC/batch")


def check_determinism(first_report):
    second, _ = run_fixture("fair")
    a, b = copy.deepcopy(first_report), copy.deepcopy(second)
    a["metadata"].pop("run_timestamp_utc", None)
    b["metadata"].pop("run_timestamp_utc", None)
    check("determinism: identical report.json except timestamp",
          json.dumps(a, sort_keys=True) == json.dumps(b, sort_keys=True))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--fair", action="store_true")
    parser.add_argument("--cold", action="store_true")
    parser.add_argument("--synthetic", action="store_true",
                        help="alias for the full synthetic self-test")
    args = parser.parse_args()
    run_all = not (args.fair or args.cold)
    if run_all or args.fair:
        report, report_txt = run_fixture("fair")
        check_fair(report, report_txt)
        if run_all:
            check_determinism(report)
    if run_all or args.cold:
        report, report_txt = run_fixture("cold")
        check_cold(report, report_txt)
    print("SELFTEST", "FAILED: " + ", ".join(FAILURES) if FAILURES
          else "ALL CHECKS PASSED")
    return 1 if FAILURES else 0


if __name__ == "__main__":
    sys.exit(main())
