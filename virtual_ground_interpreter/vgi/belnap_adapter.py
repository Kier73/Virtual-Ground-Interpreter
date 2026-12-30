"""Lossless, zero-float adapter from E-CPU DAG receipts to Belnap-4 and I_Star.

JSON decimal tokens are parsed as strings so no binary float is created.
"""
from __future__ import annotations

import hashlib
import json
from typing import Any


class DecimalLexeme(str):
    """Exact decimal token as it appeared in the source JSON."""


def _reject_constant(token: str) -> None:
    raise ValueError(f"non-finite JSON number is forbidden: {token}")


def _collect_decimal_lexemes(value: Any, path: str = "$") -> dict[str, str]:
    found: dict[str, str] = {}
    if isinstance(value, DecimalLexeme):
        found[path] = str(value)
    elif isinstance(value, dict):
        for key, child in value.items():
            found.update(_collect_decimal_lexemes(child, f"{path}.{key}"))
    elif isinstance(value, list):
        for index, child in enumerate(value):
            found.update(_collect_decimal_lexemes(child, f"{path}[{index}]"))
    return found


def _belnap_status(supports: bool, refutes: bool) -> str:
    if supports and refutes:
        return "CONFLICT"
    if supports:
        return "TRUE"
    if refutes:
        return "FALSE"
    return "NEITHER"


def ground_ecpu_receipt(
    receipt_json: str,
    expected_sha256: str,
    max_bytes: int = 1_048_576,
) -> dict[str, Any]:
    """Convert a serialized E-CPU DAG receipt into Belnap evidence and I_Star steps.

    The receipt is deliberately accepted as JSON text, not an already-decoded
    mapping: parse_float=DecimalLexeme preserves every decimal token exactly.
    """
    if not isinstance(receipt_json, str):
        raise TypeError("receipt_json must be UTF-8 JSON text")
    if not isinstance(expected_sha256, str) or len(expected_sha256) != 64:
        raise ValueError("expected_sha256 must be a 64-character SHA-256 digest")
    if type(max_bytes) is not int or max_bytes < 1:
        raise ValueError("max_bytes must be a positive integer")

    raw = receipt_json.encode("utf-8", errors="strict")
    if len(raw) > max_bytes:
        raise ValueError("receipt exceeds the configured byte budget")
    receipt_digest = hashlib.sha256(raw).hexdigest()
    if receipt_digest != expected_sha256.lower():
        raise ValueError("receipt SHA-256 does not match the pinned digest")

    receipt = json.loads(
        receipt_json,
        parse_float=DecimalLexeme,
        parse_int=int,
        parse_constant=_reject_constant,
    )
    if not isinstance(receipt, dict):
        raise ValueError("E-CPU receipt must be a JSON object")

    for field in ("audit_verified", "dag_complete"):
        if type(receipt.get(field)) is not bool:
            raise ValueError(f"{field} must be a JSON boolean")
    quarantined = receipt.get("quarantined_peers", [])
    stalled = receipt.get("stalled_neither_peers", [])
    if not isinstance(quarantined, list) or not all(isinstance(x, str) for x in quarantined):
        raise ValueError("quarantined_peers must be a list of strings")
    if not isinstance(stalled, list) or not all(isinstance(x, str) for x in stalled):
        raise ValueError("stalled_neither_peers must be a list of strings")

    # Positive DAG/audit evidence supports the proposition. Explicitly
    # quarantined peers refute it. Incomplete or absent evidence remains NEITHER.
    supports = receipt["audit_verified"] and receipt["dag_complete"]
    refutes = bool(quarantined)
    status = _belnap_status(supports, refutes)
    status_code = {"NEITHER": 0, "TRUE": 1, "FALSE": 2, "CONFLICT": 3}[status]
    digest_lane = int(receipt_digest[:8], 16)

    # Four deterministic, bounded steps commit the receipt digest and all
    # four Belnap states into the I_Star (2I)^8 holonomy input format.
    steps = [
        {"op": 0, "param": (digest_lane ^ status_code) & 0x7FFFFFFF, "step_tag": 0},
        {"op": 1, "param": (digest_lane ^ (status_code << 8)) & 0x7FFFFFFF, "step_tag": 1},
        {"op": 2, "param": (digest_lane ^ len(quarantined)) & 0x7FFFFFFF, "step_tag": 2},
        {"op": 3, "param": (digest_lane ^ len(stalled)) & 0x7FFFFFFF, "step_tag": 3},
    ]

    return {
        "schema": "vl.contract.v1",
        "steps": steps,
        "run_adversarial_audit": True,
        "receipt_sha256": receipt_digest,
        "belnap_status": status,
        "supports": supports,
        "refutes": refutes,
        "quarantined_peers": sorted(quarantined),
        "stalled_neither_peers": sorted(stalled),
        "metric_decimal_lexemes": _collect_decimal_lexemes(receipt),
    }
