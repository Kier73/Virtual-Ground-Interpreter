import hashlib
import unittest

from vgi.belnap_adapter import ground_ecpu_receipt


def receipt(*, audit_verified: bool, dag_complete: bool, quarantined=None) -> str:
    audit = "true" if audit_verified else "false"
    complete = "true" if dag_complete else "false"
    quarantined_json = "[" + ",".join('"' + item + '"' for item in (quarantined or [])) + "]"
    return (
        '{"schema":"vl.contract.v1",'
        '"status":"audited",'
        '"audit_verified":' + audit + ","
        '"dag_complete":' + complete + ","
        '"dag_digest":"' + ("a" * 64) + '",'
        '"audit_receipt_sha256":"' + ("b" * 64) + '",'
        '"quarantined_peers":' + quarantined_json + ","
        '"stalled_neither_peers":["peer-z"],'
        '"observation_ratio":0.625,'
        '"total_elapsed_ms":12.750,'
        '"byzantine_detection_latencies_ms":{"peer-a":3.125},'
        '"honest_peers":["peer-a","peer-b"]}'
    )


class BelnapAdapterTests(unittest.TestCase):
    def test_all_four_belnap_states_are_preserved(self):
        cases = [
            (True, True, [], "TRUE"),
            (False, False, ["peer-x"], "FALSE"),
            (False, False, [], "NEITHER"),
            (True, True, ["peer-x"], "CONFLICT"),
        ]
        for audit_verified, dag_complete, quarantined, expected in cases:
            with self.subTest(expected=expected):
                raw = receipt(
                    audit_verified=audit_verified,
                    dag_complete=dag_complete,
                    quarantined=quarantined,
                )
                result = ground_ecpu_receipt(raw, hashlib.sha256(raw.encode()).hexdigest())
                self.assertEqual(len(result["steps"]), 4)
                self.assertTrue(result["run_adversarial_audit"])
                self.assertEqual(result["supports"], expected in {"TRUE", "CONFLICT"})
                self.assertEqual(result["refutes"], expected in {"FALSE", "CONFLICT"})
                self.assertEqual(result["steps"][2]["step_tag"], {"NEITHER": 0, "TRUE": 1, "FALSE": 2, "CONFLICT": 3}[expected])

    def test_decimal_lexemes_are_preserved_without_float_conversion(self):
        raw = receipt(audit_verified=True, dag_complete=True)
        result = ground_ecpu_receipt(raw, hashlib.sha256(raw.encode()).hexdigest())
        self.assertEqual(result["metric_decimal_lexemes"]["$.observation_ratio"], "0.625")
        self.assertEqual(result["metric_decimal_lexemes"]["$.total_elapsed_ms"], "12.750")
        self.assertEqual(
            result["metric_decimal_lexemes"]["$.byzantine_detection_latencies_ms.peer-a"],
            "3.125",
        )

    def test_digest_and_byte_budget_fail_closed(self):
        raw = receipt(audit_verified=True, dag_complete=True)
        with self.assertRaisesRegex(ValueError, "SHA-256"):
            ground_ecpu_receipt(raw, "0" * 64)
        with self.assertRaisesRegex(ValueError, "byte budget"):
            ground_ecpu_receipt(raw, hashlib.sha256(raw.encode()).hexdigest(), max_bytes=8)


if __name__ == "__main__":
    unittest.main()
