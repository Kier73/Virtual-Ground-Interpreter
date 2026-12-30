import hashlib
import json

import pytest

from vgi.belnap_adapter import ground_ecpu_receipt


def receipt(*, audit_verified: bool, dag_complete: bool, quarantined=None) -> str:
    audit = "true" if audit_verified else "false"
    complete = "true" if dag_complete else "false"
    quarantined_json = json.dumps(quarantined or [], separators=(",", ":"))
    return (
        '{"schema":"vl.contract.v1",'
        '"status":"audited",'
        '"audit_verified":' + audit + ","
        '"dag_complete":' + complete + ","
        '"dag_digest":"' + ("a" * 64) + '",'
        '"audit_receipt_sha256":"' + ("b" * 64) + '",'
        '"quarantined_peers":' + quarantined_json + ","
        '"stalled_neither_peers":["peer-z"],"
        '"observation_ratio":0.625,'
        '"total_elapsed_ms":12.750,'
        '"byzantine_detection_latencies_ms":{"peer-a":3.125},'
        '"honest_peers":["peer-a","peer-b"]}'
    )


@pytest.mark.parametrize(
    ("audit_verified", "dag_complete", "quarantined", "expected"),
    [
        (True, True, [], "TRUE"),
        (False, False, ["peer-x"], "FALSE"),
        (False, False, [], "NEITHER"),
        (True, True, ["peer-x"], "CONFLICT"),
    ],
)
def test_all_four_belnap_states_are_preserved(audit_verified, dag_complete, quarantined, expected):
    raw = receipt(
        audit_verified=audit_verified,
        dag_complete=dag_complete,
        quarantined=quarantined,
    )
    result = ground_ecpu_receipt(raw, hashlib.sha256(raw.encode()).hexdigest())
    assert result["belnap_status"] == expected
    assert result["supports"] is (expected in {"TRUE", "CONFLICT"})
    assert result["refutes"] is (expected in {"FALSE", "CONFLICT"})
    assert len(result["steps"]) == 4
    assert result["run_adversarial_audit"] is True


def test_decimal_lexemes_are_preserved_without_float_conversion():
    raw = receipt(audit_verified=True, dag_complete=True)
    result = ground_ecpu_receipt(raw, hashlib.sha256(raw.encode()).hexdigest())
    assert result["metric_decimal_lexemes"]["$.observation_ratio"] == "0.625"
    assert result["metric_decimal_lexemes"]["$.total_elapsed_ms"] == "12.750"
    assert result["metric_decimal_lexemes"]["$.byzantine_detection_latencies_ms.peer-a"] == "3.125"


def test_digest_and_byte_budget_fail_closed():
    raw = receipt(audit_verified=True, dag_complete=True)
    with pytest.raises(ValueError, match="SHA-256"):
        ground_ecpu_receipt(raw, "0" * 64)
    with pytest.raises(ValueError, match="byte budget"):
        ground_ecpu_receipt(raw, hashlib.sha256(raw.encode()).hexdigest(), max_bytes=8)
