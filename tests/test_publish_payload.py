"""Offline tests for the public aggregate allow-list."""
import unittest
from stake_audit.publish import aggregate_payload


class PublishPayloadTests(unittest.TestCase):
    def test_only_allow_list_metrics_are_emitted(self):
        report = {
            "metadata": {"pipeline_version": "1.2.0", "input_files": ["private.json"]},
            "ingest": {"records_kept": 4, "records_dropped": 0},
            "totals": {
                "sc": {"bets": 3, "wager": 2, "payout": 1, "rtp_pct": 50, "net": -1},
                "gc": {"bets": 1},
            },
            "seed_groups": [{"hash_prefix": "DEADBEEF", "bets": 3}],
            "transactions": [{"path": "/private/deposits.csv"}],
            "stratified_null": {
                "groups": 1, "gated_groups": 0,
                "whole": {"lt100": {"observed": 1, "null_mean": 0.5,
                                    "null_sd": 0.2, "z": 2.5,
                                    "reps_ge_observed": 1}},
                "whole_gated": {"lt100": {}},
            },
            "catalog_tests": {
                "T31_nonce_completeness": {"interior_missing_nonces": 0},
                "T32_seed_pairing": {"exact_1_to_1": True},
            },
            "archive_keys": {"archive_fingerprint": "a" * 64, "account_key": "b" * 64,
                             "minhash": ["0" * 16] * 64},
            "client_seed": "must-not-leak",
            "email": "must-not-leak@example.com",
        }
        payload = aggregate_payload(report)
        self.assertEqual(payload["sc_bets"], 3)
        self.assertEqual(payload["below_100_z"], 2.5)
        self.assertEqual(payload["archive_fingerprint"], "a" * 64)
        self.assertEqual(len(payload["minhash"]), 64)
        forbidden = ("email", "client_seed", "server_seed", "hash_prefix",
                     "input_files", "transactions", "account_id", "path")
        for key in payload:
            self.assertFalse(any(token in key for token in forbidden), key)


if __name__ == "__main__":
    unittest.main()
