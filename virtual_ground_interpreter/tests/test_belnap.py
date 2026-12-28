"""Exhaustive algebraic property, ProofGround, and end-to-end interpreter tests
for lossless 4-valued Belnap-Dunn evidence (`vgi.belnap`).
"""
from __future__ import annotations

import math
import unittest
from itertools import product
from unittest.mock import patch

from vgi import (
    BELNAP_CONFLICT,
    BELNAP_FALSE,
    BELNAP_NEITHER,
    BELNAP_TRUE,
    BELNAP_VALUES,
    AddExpr,
    AmbiguousBranchError,
    AndGuard,
    BelnapError,
    BelnapEvidence,
    ConditionalExpr,
    ConflictingBranchError,
    ConsensusGuard,
    ConstantEvidenceGuard,
    EqualityDecision,
    EqualityGuard,
    EvidenceStatus,
    GroundReconstructionVerifier,
    GroundTransitionSystem,
    GuardedExecutionResult,
    GuardEvaluation,
    GuardRefusalError,
    IdentityGuard,
    InputExpr,
    Instruction,
    JoinGuard,
    Kleene3,
    MultiObserverEqualityGuard,
    MultiObserverIdentityGuard,
    NotGuard,
    OrGuard,
    Program,
    ProofEnvironment,
    ProofGround,
    ProofGroundAdapter,
    ProofGroundError,
    ProofHyperTransition,
    ProofObligation,
    ProofObligationGuard,
    ReframeExpr,
    RefusalReason,
    RuntimeErrorVGI,
    Signal8Backend,
    SignalValue,
    StepOutcome,
    SubExpr,
    TransitionEvidenceLedger,
    TransitionEvidencePolicy,
    TransitionObservation,
    TransitionOutcome,
    TransportFrameReceipt,
    UnderdeterminedBranchError,
    ValueErrorVGI,
    VerifiedKernelReceipt,
    VirtualGroundInterpreter,
    belnap_and,
    belnap_not,
    belnap_oplus,
    belnap_or,
    belnap_otimes,
    from_kleene3_with_conflict,
    to_kleene3,
    to_kleene3_with_conflict,
)
from vgi.channels import ChannelContract, ChannelExchangeLedger, ChannelMessage
from vgi.encounters import EncounterProvenance

ENV_DICT = {
    "assistant": "Lean",
    "assistant_version": "4.36.0",
    "environment_fingerprint": "env-belnap-sha256",
    "imports_fingerprint": "imports-belnap-sha256",
    "options_fingerprint": "options-belnap-sha256",
}


def make_proof_trace() -> dict:
    return {
        "format": "VGI-LeanProofTrace-1",
        "environment": ENV_DICT,
        "obligations": [
            {"key": "root", "goal": {"kind": "theorem", "name": "main"}},
            {"key": "left", "goal": {"kind": "lemma", "name": "base"}},
            {"key": "right", "goal": {"kind": "lemma", "name": "step"}},
            {"key": "alt", "goal": {"kind": "lemma", "name": "direct"}},
        ],
        "transitions": [
            {
                "source": "root",
                "tactic": "split_induction",
                "subgoals": ["left", "right"],
                "attempt_status": "elaborated",
                "evidence_ref": "trace-1",
            },
            {
                "source": "root",
                "tactic": "direct_route",
                "subgoals": ["alt"],
                "attempt_status": "elaborated",
                "evidence_ref": "trace-2",
            },
            {
                "source": "left",
                "tactic": "trivial_candidate",
                "subgoals": [],
                "attempt_status": "elaborated",
                "evidence_ref": "trace-3",
            },
            {
                "source": "right",
                "tactic": "failed_tactic",
                "subgoals": [],
                "attempt_status": "rejected",
                "evidence_ref": "trace-4",
            },
        ],
        "kernel_claims": ["root", "left"],
    }


def make_receipt(
    obligation_id: str,
    result: str,
    *,
    checker_id: str = "Lean.kernel",
    proof_term: str = "term-sha",
    receipt_ref: str = "run-1",
    env_fp: str = ENV_DICT["environment_fingerprint"],
) -> VerifiedKernelReceipt:
    return VerifiedKernelReceipt(
        obligation_id=obligation_id,
        proof_term_fingerprint=proof_term,
        environment_fingerprint=env_fp,
        checker_id=checker_id,
        checker_version="4.36.0",
        result=result,
        receipt_ref=receipt_ref,
    )


def conditional_select_program(tolerance_rad: float = 0.02) -> Program:
    return Program(
        "belnap-conditional-select",
        (
            Instruction("LOAD", {"dst": "a", "address": "input.a"}),
            Instruction("LOAD", {"dst": "b", "address": "input.b"}),
            Instruction(
                "BRANCH_EQ",
                {"left": "a", "right": "b", "target": 5, "tolerance_rad": tolerance_rad},
            ),
            Instruction("MOVE", {"dst": "selected", "src": "a"}),
            Instruction("JUMP", {"target": 6}),
            Instruction("MOVE", {"dst": "selected", "src": "b"}),
            Instruction("EMIT", {"src": "selected", "label": "selected"}),
            Instruction("HALT"),
        ),
    )


class BelnapBilatticeAlgebraTests(unittest.TestCase):
    """Exhaustive truth-table and bilattice law checks over all 4x4 and 4x4x4 tuples."""

    def test_canonical_four_elements_and_distinctness(self):
        self.assertEqual(len(BELNAP_VALUES), 4)
        self.assertEqual(len(set(BELNAP_VALUES)), 4)
        self.assertNotEqual(BELNAP_NEITHER, BELNAP_CONFLICT)
        self.assertEqual((BELNAP_NEITHER.supports, BELNAP_NEITHER.refutes), (False, False))
        self.assertEqual((BELNAP_TRUE.supports, BELNAP_TRUE.refutes), (True, False))
        self.assertEqual((BELNAP_FALSE.supports, BELNAP_FALSE.refutes), (False, True))
        self.assertEqual((BELNAP_CONFLICT.supports, BELNAP_CONFLICT.refutes), (True, True))
        self.assertEqual(BELNAP_NEITHER.status, EvidenceStatus.NEITHER)
        self.assertEqual(BELNAP_TRUE.status, EvidenceStatus.TRUE)
        self.assertEqual(BELNAP_FALSE.status, EvidenceStatus.FALSE)
        self.assertEqual(BELNAP_CONFLICT.status, EvidenceStatus.CONFLICT)
        self.assertEqual(BELNAP_TRUE.vlmath_status, "supportOnly")
        self.assertEqual(BELNAP_FALSE.vlmath_status, "refutationOnly")
        self.assertEqual(BELNAP_NEITHER.vlmath_status, "neither")
        self.assertEqual(BELNAP_CONFLICT.vlmath_status, "conflict")

    def test_exhaustive_truth_tables_match_vlmath_operational_logic(self):
        N, F, T, C = BELNAP_NEITHER, BELNAP_FALSE, BELNAP_TRUE, BELNAP_CONFLICT

        expected_not = {N: N, F: T, T: F, C: C}
        for a, want in expected_not.items():
            self.assertEqual(a.not_(), want)
            self.assertEqual(~a, want)
            self.assertEqual(belnap_not(a), want)

        expected_and = {
            (N, N): N, (N, F): F, (N, T): N, (N, C): F,
            (F, N): F, (F, F): F, (F, T): F, (F, C): F,
            (T, N): N, (T, F): F, (T, T): T, (T, C): C,
            (C, N): F, (C, F): F, (C, T): C, (C, C): C,
        }
        expected_or = {
            (N, N): N, (N, F): N, (N, T): T, (N, C): T,
            (F, N): N, (F, F): F, (F, T): T, (F, C): C,
            (T, N): T, (T, F): T, (T, T): T, (T, C): T,
            (C, N): T, (C, F): C, (C, T): T, (C, C): C,
        }
        expected_oplus = {
            (N, N): N, (N, F): F, (N, T): T, (N, C): C,
            (F, N): F, (F, F): F, (F, T): C, (F, C): C,
            (T, N): T, (T, F): C, (T, T): T, (T, C): C,
            (C, N): C, (C, F): C, (C, T): C, (C, C): C,
        }
        expected_otimes = {
            (N, N): N, (N, F): N, (N, T): N, (N, C): N,
            (F, N): N, (F, F): F, (F, T): N, (F, C): F,
            (T, N): N, (T, F): N, (T, T): T, (T, C): T,
            (C, N): N, (C, F): F, (C, T): T, (C, C): C,
        }

        for a, b in product(BELNAP_VALUES, repeat=2):
            self.assertEqual(a.and_(b), expected_and[(a, b)])
            self.assertEqual(a & b, expected_and[(a, b)])
            self.assertEqual(belnap_and(a, b), expected_and[(a, b)])
            self.assertEqual(a.or_(b), expected_or[(a, b)])
            self.assertEqual(a | b, expected_or[(a, b)])
            self.assertEqual(belnap_or(a, b), expected_or[(a, b)])
            self.assertEqual(a.oplus(b), expected_oplus[(a, b)])
            self.assertEqual(belnap_oplus(a, b), expected_oplus[(a, b)])
            self.assertEqual(a.otimes(b), expected_otimes[(a, b)])
            self.assertEqual(belnap_otimes(a, b), expected_otimes[(a, b)])

    def test_exhaustive_bilattice_commutativity_associativity_idempotence_absorption(self):
        binary_ops = (
            lambda x, y: x.and_(y),
            lambda x, y: x.or_(y),
            lambda x, y: x.oplus(y),
            lambda x, y: x.otimes(y),
        )
        for op in binary_ops:
            for a in BELNAP_VALUES:
                self.assertEqual(op(a, a), a)
            for a, b in product(BELNAP_VALUES, repeat=2):
                self.assertEqual(op(a, b), op(b, a))
            for a, b, c in product(BELNAP_VALUES, repeat=3):
                self.assertEqual(op(op(a, b), c), op(a, op(b, c)))

        # Absorption laws for both truth lattice (and, or) and info lattice (otimes, oplus)
        for a, b in product(BELNAP_VALUES, repeat=2):
            self.assertEqual(a.and_(a.or_(b)), a)
            self.assertEqual(a.or_(a.and_(b)), a)
            self.assertEqual(a.otimes(a.oplus(b)), a)
            self.assertEqual(a.oplus(a.otimes(b)), a)

        # Bounded lattice identities & absorbing elements
        for a in BELNAP_VALUES:
            self.assertEqual(a.and_(BELNAP_TRUE), a)
            self.assertEqual(a.and_(BELNAP_FALSE), BELNAP_FALSE)
            self.assertEqual(a.or_(BELNAP_FALSE), a)
            self.assertEqual(a.or_(BELNAP_TRUE), BELNAP_TRUE)
            self.assertEqual(a.oplus(BELNAP_NEITHER), a)
            self.assertEqual(a.oplus(BELNAP_CONFLICT), BELNAP_CONFLICT)
            self.assertEqual(a.otimes(BELNAP_CONFLICT), a)
            self.assertEqual(a.otimes(BELNAP_NEITHER), BELNAP_NEITHER)

    def test_exhaustive_12_distributive_bilattice_laws(self):
        ops = (
            ("and", lambda x, y: x.and_(y)),
            ("or", lambda x, y: x.or_(y)),
            ("oplus", lambda x, y: x.oplus(y)),
            ("otimes", lambda x, y: x.otimes(y)),
        )
        for name1, op1 in ops:
            for name2, op2 in ops:
                if name1 == name2:
                    continue
                for a, b, c in product(BELNAP_VALUES, repeat=3):
                    self.assertEqual(
                        op1(a, op2(b, c)),
                        op2(op1(a, b), op1(a, c)),
                        f"failed distributivity {name1} over {name2} for {(a, b, c)}",
                    )

    def test_exhaustive_de_morgan_and_involution_laws(self):
        for a in BELNAP_VALUES:
            self.assertEqual(a.not_().not_(), a)
        for a, b in product(BELNAP_VALUES, repeat=2):
            self.assertEqual(a.and_(b).not_(), a.not_().or_(b.not_()))
            self.assertEqual(a.or_(b).not_(), a.not_().and_(b.not_()))
            # Negation is an info-lattice automorphism (preserves oplus and otimes)
            self.assertEqual(a.oplus(b).not_(), a.not_().oplus(b.not_()))
            self.assertEqual(a.otimes(b).not_(), a.not_().otimes(b.not_()))

    def test_exhaustive_partial_orders_and_monotonicity(self):
        # Partial order axioms & lattice consistency
        for a in BELNAP_VALUES:
            self.assertTrue(a.truth_leq(a))
            self.assertTrue(a.info_leq(a))
        for a, b in product(BELNAP_VALUES, repeat=2):
            self.assertEqual(a.truth_leq(b), a.and_(b) == a)
            self.assertEqual(a.truth_leq(b), a.or_(b) == b)
            self.assertEqual(a.info_leq(b), a.otimes(b) == a)
            self.assertEqual(a.info_leq(b), a.oplus(b) == b)
            if a.truth_leq(b) and b.truth_leq(a):
                self.assertEqual(a, b)
            if a.info_leq(b) and b.info_leq(a):
                self.assertEqual(a, b)
        for a, b, c in product(BELNAP_VALUES, repeat=3):
            if a.truth_leq(b) and b.truth_leq(c):
                self.assertTrue(a.truth_leq(c))
            if a.info_leq(b) and b.info_leq(c):
                self.assertTrue(a.info_leq(c))

        # Monotonicity in information order <=_k across all 4^4 = 256 quadruples
        for a, a2, b, b2 in product(BELNAP_VALUES, repeat=4):
            if a.info_leq(a2):
                self.assertTrue(a.not_().info_leq(a2.not_()))
            if a.info_leq(a2) and b.info_leq(b2):
                self.assertTrue(a.and_(b).info_leq(a2.and_(b2)))
                self.assertTrue(a.or_(b).info_leq(a2.or_(b2)))
                self.assertTrue(a.oplus(b).info_leq(a2.oplus(b2)))
                self.assertTrue(a.otimes(b).info_leq(a2.otimes(b2)))
                self.assertTrue(a.guard_and(b).info_leq(a2.guard_and(b2)))
                self.assertTrue(a.guard_or(b).info_leq(a2.guard_or(b2)))

        # Monotonicity in truth order <=_t (and antitonicity of negation)
        for a, a2, b, b2 in product(BELNAP_VALUES, repeat=4):
            if a.truth_leq(a2):
                self.assertTrue(a2.not_().truth_leq(a.not_()))
            if a.truth_leq(a2) and b.truth_leq(b2):
                self.assertTrue(a.and_(b).truth_leq(a2.and_(b2)))
                self.assertTrue(a.or_(b).truth_leq(a2.or_(b2)))
                self.assertTrue(a.oplus(b).truth_leq(a2.oplus(b2)))
                self.assertTrue(a.otimes(b).truth_leq(a2.otimes(b2)))

    def test_conflict_preserving_guard_algebra_laws(self):
        # Conflict is strictly preserved when combined with NEITHER (unlike raw truth ops)
        self.assertEqual(BELNAP_NEITHER.guard_and(BELNAP_CONFLICT), BELNAP_CONFLICT)
        self.assertEqual(BELNAP_NEITHER.guard_or(BELNAP_CONFLICT), BELNAP_CONFLICT)
        self.assertEqual(BELNAP_FALSE.guard_and(BELNAP_CONFLICT), BELNAP_CONFLICT)
        self.assertEqual(BELNAP_TRUE.guard_or(BELNAP_CONFLICT), BELNAP_CONFLICT)
        # Contrast with raw Belnap truth meet/join
        self.assertEqual(BELNAP_NEITHER.and_(BELNAP_CONFLICT), BELNAP_FALSE)
        self.assertEqual(BELNAP_NEITHER.or_(BELNAP_CONFLICT), BELNAP_TRUE)

        # Algebraic laws over all 4x4 and 4x4x4 tuples
        for a in BELNAP_VALUES:
            self.assertEqual(a.guard_and(a), a)
            self.assertEqual(a.guard_or(a), a)
            self.assertEqual(a.guard_and(BELNAP_TRUE), a)
            self.assertEqual(a.guard_or(BELNAP_FALSE), a)
            self.assertEqual(a.guard_and(BELNAP_CONFLICT), BELNAP_CONFLICT)
            self.assertEqual(a.guard_or(BELNAP_CONFLICT), BELNAP_CONFLICT)
        for a, b in product(BELNAP_VALUES, repeat=2):
            self.assertEqual(a.guard_and(b), b.guard_and(a))
            self.assertEqual(a.guard_or(b), b.guard_or(a))
            self.assertEqual(a.guard_and(b).guard_not(), a.guard_not().guard_or(b.guard_not()))
            self.assertEqual(a.guard_or(b).guard_not(), a.guard_not().guard_and(b.guard_not()))
        for a, b, c in product(BELNAP_VALUES, repeat=3):
            self.assertEqual(a.guard_and(b).guard_and(c), a.guard_and(b.guard_and(c)))
            self.assertEqual(a.guard_or(b).guard_or(c), a.guard_or(b.guard_or(c)))
            self.assertEqual(
                a.guard_and(b.guard_or(c)),
                a.guard_and(b).guard_or(a.guard_and(c)),
            )
            self.assertEqual(
                a.guard_or(b.guard_and(c)),
                a.guard_or(b).guard_and(a.guard_or(c)),
            )

    def test_boolean_embedding_paraconsistency_and_nary_folds(self):
        for b in (False, True):
            ev = BelnapEvidence.of_bool(b)
            self.assertEqual(ev.legacy_projection(), b)
            self.assertEqual(ev.not_(), BelnapEvidence.of_bool(not b))
            for b2 in (False, True):
                ev2 = BelnapEvidence.of_bool(b2)
                self.assertEqual(ev.and_(ev2), BelnapEvidence.of_bool(b and b2))
                self.assertEqual(ev.or_(ev2), BelnapEvidence.of_bool(b or b2))
                if ev == ev2:
                    self.assertEqual(b, b2)

        # Paraconsistency: contradiction does not explode to FALSE; paracompleteness: neither != TRUE
        self.assertEqual(BELNAP_CONFLICT.and_(BELNAP_CONFLICT.not_()), BELNAP_CONFLICT)
        self.assertEqual(BELNAP_NEITHER.or_(BELNAP_NEITHER.not_()), BELNAP_NEITHER)

        # Empty-sequence fold identities
        self.assertEqual(BelnapEvidence.conjunction_all(()), BELNAP_TRUE)
        self.assertEqual(BelnapEvidence.disjunction_all(()), BELNAP_FALSE)
        self.assertEqual(BelnapEvidence.oplus_all(()), BELNAP_NEITHER)
        self.assertEqual(BelnapEvidence.otimes_all(()), BELNAP_CONFLICT)
        self.assertEqual(BelnapEvidence.guard_and_all(()), BELNAP_TRUE)
        self.assertEqual(BelnapEvidence.guard_or_all(()), BELNAP_FALSE)


class LosslessProjectionAndOperationalLTSTests(unittest.TestCase):
    """Verify exact alignment with `VLMath.Core.OperationalLTS`."""

    def test_lossy_kleene3_vs_lossless_kleene3_with_conflict_round_trip(self):
        # Lossy K3 collapses neither and conflict to UNKNOWN
        self.assertEqual(to_kleene3(BELNAP_NEITHER), Kleene3.UNKNOWN)
        self.assertEqual(to_kleene3(BELNAP_CONFLICT), Kleene3.UNKNOWN)
        self.assertEqual(to_kleene3(BELNAP_TRUE), Kleene3.TRUE)
        self.assertEqual(to_kleene3(BELNAP_FALSE), Kleene3.FALSE)

        # Lossless (K3, conflict) is injective across all 4 states and round-trips exactly
        projected = [to_kleene3_with_conflict(ev) for ev in BELNAP_VALUES]
        self.assertEqual(len(set(projected)), 4)
        self.assertEqual(to_kleene3_with_conflict(BELNAP_NEITHER), (Kleene3.UNKNOWN, False))
        self.assertEqual(to_kleene3_with_conflict(BELNAP_CONFLICT), (Kleene3.UNKNOWN, True))
        self.assertEqual(to_kleene3_with_conflict(BELNAP_TRUE), (Kleene3.TRUE, False))
        self.assertEqual(to_kleene3_with_conflict(BELNAP_FALSE), (Kleene3.FALSE, False))
        for ev in BELNAP_VALUES:
            k3, conflict = ev.to_kleene3_with_conflict()
            self.assertEqual(from_kleene3_with_conflict(k3, conflict), ev)
            self.assertEqual(
                BelnapEvidence.from_kleene3_with_conflict(k3.to_bool_or_none(), conflict),
                ev,
            )

        # Impossible pairs (TRUE, True) and (FALSE, True) are rejected
        with self.assertRaises(BelnapError):
            from_kleene3_with_conflict(Kleene3.TRUE, True)
        with self.assertRaises(BelnapError):
            from_kleene3_with_conflict(Kleene3.FALSE, True)
        with self.assertRaises(BelnapError):
            from_kleene3_with_conflict(True, True)
        with self.assertRaises(BelnapError):
            from_kleene3_with_conflict(False, True)

    def test_serialization_validation_and_strict_typing(self):
        for ev in BELNAP_VALUES:
            restored = BelnapEvidence.from_dict(ev.to_dict())
            self.assertEqual(restored, ev)
            self.assertEqual(BelnapEvidence.from_status(ev.status), ev)
            self.assertEqual(BelnapEvidence.from_status(ev.vlmath_status), ev)

        with self.assertRaises(BelnapError):
            BelnapEvidence(1, 0)  # type: ignore[arg-type]
        with self.assertRaises(BelnapError):
            BelnapEvidence.of_bool(1)  # type: ignore[arg-type]
        with self.assertRaises(BelnapError):
            BelnapEvidence.from_dict({"supports": True, "refutes": True, "conflict": False})
        with self.assertRaises(BelnapError):
            BelnapEvidence.from_dict({"supports": False, "refutes": False, "status": "conflict"})

    def test_step_outcome_and_operational_lts_theorems(self):
        called = 0

        def next_state() -> str:
            nonlocal called
            called += 1
            return "s_next"

        # step_eq_accepted_iff & distinct refusal reasons
        o_true = StepOutcome.from_evidence(BELNAP_TRUE, next_state)
        self.assertTrue(o_true.accepted)
        self.assertEqual(o_true.to_option(), "s_next")
        self.assertIsNone(o_true.refusal_reason)
        self.assertEqual(o_true.to_dict()["kleene3"], "true")
        self.assertFalse(o_true.to_dict()["conflict"])
        self.assertEqual(called, 1)

        ge = GuardEvaluation(evidence=BELNAP_CONFLICT, detail="contradiction", sources=("a", "b"))
        self.assertEqual(ge.to_dict()["refusal_reason"], "conflict")
        self.assertTrue(ge.to_dict()["conflict"])
        self.assertEqual(ge.to_dict()["kleene3"], "unknown")

        o_false = StepOutcome.from_evidence(BELNAP_FALSE, next_state)
        self.assertFalse(o_false.accepted)
        self.assertIsNone(o_false.to_option())
        self.assertEqual(o_false.refusal_reason, RefusalReason.REFUTED)
        self.assertEqual(o_false.kleene3_with_conflict, (Kleene3.FALSE, False))

        o_neither = StepOutcome.from_evidence(BELNAP_NEITHER, next_state)
        self.assertFalse(o_neither.accepted)
        self.assertEqual(o_neither.refusal_reason, RefusalReason.NEITHER)
        self.assertEqual(o_neither.kleene3_with_conflict, (Kleene3.UNKNOWN, False))

        o_conflict = StepOutcome.from_evidence(BELNAP_CONFLICT, next_state)
        self.assertFalse(o_conflict.accepted)
        self.assertEqual(o_conflict.refusal_reason, RefusalReason.CONFLICT)
        self.assertEqual(o_conflict.kleene3_with_conflict, (Kleene3.UNKNOWN, True))
        self.assertEqual(called, 1)  # refused outcomes never execute transition thunk

        # Exhaustive VLMath.OperationalLTS joinGuards_conflict_veto & refutation_blocks_acceptance
        for base, extra in product(BELNAP_VALUES, repeat=2):
            joined = base.guard_join(extra)
            outcome = StepOutcome.from_evidence(joined, lambda: "ok")
            if base.supports and extra.refutes:
                self.assertEqual(outcome.refusal_reason, RefusalReason.CONFLICT)
            if base.refutes or extra.refutes:
                self.assertFalse(outcome.accepted)
            self.assertEqual(outcome.accepted, joined.legacy_projection())


class ProofGroundBelnapTests(unittest.TestCase):
    """Verify lossless 4-valued Belnap-Dunn evidence inside ProofGround."""

    def test_direct_kernel_evidence_and_backwards_compatible_strict_default(self):
        base = ProofGroundAdapter.from_lean_trace(make_proof_trace())
        root, left, right, alt = base.obligation_ids

        # Untrusted observed kernel_claims never promote NEITHER to TRUE
        for oid in base.obligation_ids:
            self.assertEqual(base.kernel_evidence(oid), BELNAP_NEITHER)
            self.assertEqual(base.kernel_kleene3_with_conflict(oid), (Kleene3.UNKNOWN, False))
            self.assertEqual(base.kernel_status(oid), "unverified")

        # Strict default (allow_conflicting_receipts=False) still raises on conflicting receipts
        r_acc = make_receipt(root, "accepted", checker_id="Lean.A", receipt_ref="run-a")
        r_rej = make_receipt(root, "rejected", checker_id="Lean.B", receipt_ref="run-b")
        with self.assertRaises(ProofGroundError):
            ProofGroundAdapter.from_lean_trace(
                make_proof_trace(), verified_receipts=(r_acc, r_rej),
            )

        # Paraconsistent receipt retention distinguishes NEITHER vs CONFLICT vs TRUE vs FALSE
        paraconsistent = ProofGroundAdapter.from_lean_trace(
            make_proof_trace(),
            verified_receipts=(
                r_acc,
                r_rej,
                make_receipt(left, "accepted", checker_id="Lean.A", receipt_ref="run-l1"),
                make_receipt(left, "accepted", checker_id="Lean.B", receipt_ref="run-l2"),
                make_receipt(right, "rejected", checker_id="Lean.A", receipt_ref="run-r1"),
            ),
            allow_conflicting_receipts=True,
        )
        self.assertEqual(paraconsistent.kernel_evidence(root), BELNAP_CONFLICT)
        self.assertEqual(paraconsistent.kernel_status(root), "kernel_conflict")
        self.assertEqual(paraconsistent.kernel_kleene3_with_conflict(root), (Kleene3.UNKNOWN, True))

        self.assertEqual(paraconsistent.kernel_evidence(left), BELNAP_TRUE)
        self.assertEqual(paraconsistent.kernel_status(left), "kernel_accepted")
        self.assertEqual(len(paraconsistent.receipts_for(left)), 2)

        self.assertEqual(paraconsistent.kernel_evidence(right), BELNAP_FALSE)
        self.assertEqual(paraconsistent.kernel_status(right), "kernel_rejected")

        self.assertEqual(paraconsistent.kernel_evidence(alt), BELNAP_NEITHER)
        self.assertEqual(paraconsistent.kernel_status(alt), "unverified")
        self.assertEqual(paraconsistent.kernel_kleene3_with_conflict(alt), (Kleene3.UNKNOWN, False))

        self.assertEqual(paraconsistent.unresolved_obligations(), (alt,))
        self.assertEqual(paraconsistent.conflicting_obligations(), (root,))

        summary = paraconsistent.summary()
        self.assertEqual(summary["kernel_accepted_obligations"], 1)
        self.assertEqual(summary["kernel_rejected_obligations"], 1)
        self.assertEqual(summary["kernel_conflict_obligations"], 1)
        self.assertEqual(summary["unverified_obligations"], 1)
        self.assertEqual(
            summary["kernel_accepted_obligations"]
            + summary["kernel_rejected_obligations"]
            + summary["kernel_conflict_obligations"]
            + summary["unverified_obligations"],
            summary["obligation_count"],
        )

    def test_proofground_guard_and_step_obligation_distinguish_neither_vs_conflict(self):
        base = ProofGroundAdapter.from_lean_trace(make_proof_trace())
        root, left, right, alt = base.obligation_ids
        ground = base.with_receipts(
            (
                make_receipt(root, "accepted", checker_id="Lean.A", receipt_ref="r1"),
                make_receipt(root, "rejected", checker_id="Lean.B", receipt_ref="r2"),
                make_receipt(left, "accepted", checker_id="Lean.A", receipt_ref="r3"),
                make_receipt(right, "rejected", checker_id="Lean.A", receipt_ref="r4"),
            ),
            allow_conflicting_receipts=True,
        )

        executed: list[str] = []
        o_acc = ground.step_obligation(left, lambda: executed.append("left") or "ok")
        o_rej = ground.step_obligation(right, lambda: executed.append("right") or "bad")
        o_nei = ground.step_obligation(alt, lambda: executed.append("alt") or "bad")
        o_con = ground.step_obligation(root, lambda: executed.append("root") or "bad")

        self.assertTrue(o_acc.accepted)
        self.assertEqual(o_acc.next_state, "ok")
        self.assertEqual(o_rej.refusal_reason, RefusalReason.REFUTED)
        self.assertEqual(o_nei.refusal_reason, RefusalReason.NEITHER)
        self.assertEqual(o_con.refusal_reason, RefusalReason.CONFLICT)
        self.assertEqual(executed, ["left"])

        # Joining extra refuting evidence onto an accepted obligation yields CONFLICT veto
        veto = ground.evaluate_guard(left, extra_evidence=BELNAP_FALSE)
        self.assertFalse(veto.admitted)
        self.assertEqual(veto.evidence, BELNAP_CONFLICT)
        self.assertEqual(veto.refusal_reason, RefusalReason.CONFLICT)
        self.assertEqual(veto.kleene3_with_conflict, (Kleene3.UNKNOWN, True))

    def test_and_or_evidence_propagation_conflict_preservation_and_cycles(self):
        base = ProofGroundAdapter.from_lean_trace(make_proof_trace())
        root, left, right, _alt = base.obligation_ids

        # Empty-subgoal elaborated leaf (`left`) never forges TRUE
        self.assertEqual(base.and_or_evidence(left), BELNAP_NEITHER)
        self.assertEqual(base.and_or_evidence(root), BELNAP_NEITHER)

        # Subgoals (TRUE, NEITHER) + alt=NEITHER -> root stays NEITHER
        partial = base.with_receipts((make_receipt(left, "accepted", receipt_ref="l1"),))
        self.assertEqual(partial.and_or_evidence(root), BELNAP_NEITHER)
        self.assertEqual(partial.kernel_status(root), "unverified")

        # Subgoals (TRUE, TRUE) -> root structurally supported (TRUE), while direct kernel_status remains unverified
        subgoals_proved = base.with_receipts(
            (
                make_receipt(left, "accepted", receipt_ref="l1"),
                make_receipt(right, "accepted", receipt_ref="r1"),
            )
        )
        self.assertEqual(subgoals_proved.and_or_evidence(root), BELNAP_TRUE)
        self.assertEqual(subgoals_proved.kernel_status(root), "unverified")

        # Direct kernel REJECTED on root + accepted subgoals -> CONFLICT via oplus!
        contradicted_root = subgoals_proved.with_receipts(
            (make_receipt(root, "rejected", receipt_ref="root-rej"),),
        )
        self.assertEqual(contradicted_root.and_or_evidence(root), BELNAP_CONFLICT)
        self.assertEqual(
            contradicted_root.evaluate_guard(root, include_and_or=True).refusal_reason,
            RefusalReason.CONFLICT,
        )

        # Subgoals (NEITHER, CONFLICT): conflict_preserving=True preserves CONFLICT;
        # pure bilattice mode (conflict_preserving=False) computes NEITHER & CONFLICT = FALSE
        # then OR with alt=NEITHER gives NEITHER.
        conflicted_subgoal = base.with_receipts(
            (
                make_receipt(right, "accepted", checker_id="A", receipt_ref="ra"),
                make_receipt(right, "rejected", checker_id="B", receipt_ref="rb"),
            ),
            allow_conflicting_receipts=True,
        )
        self.assertEqual(conflicted_subgoal.and_or_evidence(root, conflict_preserving=True), BELNAP_CONFLICT)
        self.assertEqual(conflicted_subgoal.and_or_evidence(root, conflict_preserving=False), BELNAP_NEITHER)

        # Cyclic hypergraph terminates monotonically without hanging
        env = ProofEnvironment(**ENV_DICT)
        a = ProofObligation(env, {"kind": "goal", "name": "A"})
        b = ProofObligation(env, {"kind": "goal", "name": "B"})
        c = ProofObligation(env, {"kind": "goal", "name": "C"})
        cyclic = ProofGround(
            env,
            (a, b, c),
            (
                ProofHyperTransition(a.fingerprint, "t1", (b.fingerprint,), "elaborated"),
                ProofHyperTransition(b.fingerprint, "t2", (a.fingerprint,), "elaborated"),
                ProofHyperTransition(b.fingerprint, "t3", (c.fingerprint,), "elaborated"),
            ),
            receipts=(make_receipt(c.fingerprint, "accepted", receipt_ref="c1"),),
        )
        ev_map = cyclic.and_or_evidence_map()
        self.assertEqual(ev_map[c.fingerprint], BELNAP_TRUE)
        self.assertEqual(ev_map[b.fingerprint], BELNAP_TRUE)
        self.assertEqual(ev_map[a.fingerprint], BELNAP_TRUE)

        bsum = conflicted_subgoal.belnap_summary()
        self.assertEqual(bsum["format"], "VGI-ProofGroundBelnapSummary-1")
        self.assertEqual(bsum["kernel_evidence_counts"]["conflict"], 1)
        self.assertEqual(bsum["and_or_evidence_counts"]["conflict"], 2)

        # Direct hyperedge_evidence validation catches missing/invalid valuation entries
        edge = base.alternatives(root, "split_induction")[0]
        with self.assertRaises(ProofGroundError):
            base.hyperedge_evidence(edge, valuation={left: BELNAP_TRUE})
        with self.assertRaises(ProofGroundError):
            base.hyperedge_evidence(
                edge, valuation={left: BELNAP_TRUE, right: "bad"},  # type: ignore[dict-item]
            )
        # Rejected hyperedge directly reports FALSE
        rej_edge = base.alternatives(right, "failed_tactic")[0]
        self.assertEqual(base.hyperedge_evidence(rej_edge), BELNAP_FALSE)


class SignalGuardAndInterpreterEndToEndTests(unittest.TestCase):
    """End-to-end Z/8Z signal-state and interpreter guard execution tests."""

    def setUp(self):
        self.backend = Signal8Backend()
        self.interpreter = VirtualGroundInterpreter(backend=self.backend)

    def test_equality_decision_lossless_projection_and_validation(self):
        d_true = self.backend.compare_identity(self.backend.encode_symbol(0, 1), 0.02)
        d_false = self.backend.compare_identity(self.backend.encode_symbol(2, 1), 0.02)
        near = SignalValue(complex(math.cos(0.05), math.sin(0.05)), 1, 0.01)
        d_neither = self.backend.compare_identity(near, 0.05)
        d_conflict = EqualityDecision(None, 0.1, 0.0, 0.05, evidence=BELNAP_CONFLICT)

        self.assertEqual(d_true.kleene3_with_conflict, (Kleene3.TRUE, False))
        self.assertEqual(d_false.kleene3_with_conflict, (Kleene3.FALSE, False))
        self.assertEqual(d_neither.kleene3_with_conflict, (Kleene3.UNKNOWN, False))
        self.assertEqual(d_conflict.kleene3_with_conflict, (Kleene3.UNKNOWN, True))
        self.assertEqual(d_neither.refusal_reason, RefusalReason.NEITHER)
        self.assertEqual(d_conflict.refusal_reason, RefusalReason.CONFLICT)

        # Joining contradictory signal equality decisions yields CONFLICT; joining uncertain yields NEITHER
        joined_conflict = self.backend.join_equality_decisions(d_true, d_false)
        self.assertEqual(joined_conflict.evidence, BELNAP_CONFLICT)
        self.assertEqual(joined_conflict.refusal_reason, RefusalReason.CONFLICT)
        joined_recovery = self.backend.join_equality_decisions(d_true, d_neither)
        self.assertEqual(joined_recovery.evidence, BELNAP_TRUE)
        consensus_split = self.backend.consensus_equality_decisions(d_true, d_false)
        self.assertEqual(consensus_split.evidence, BELNAP_NEITHER)

        with self.assertRaises(ValueErrorVGI):
            EqualityDecision(True, 0.0, 0.0, 0.05, evidence=BELNAP_CONFLICT)

    def test_multi_observer_signal_guards_separate_underdetermination_from_contradiction(self):
        # Symbols 0 and 1 at tolerance pi/4: u=1 sees distance pi/4 (TRUE), u=3 sees 3*pi/4 (FALSE) -> CONFLICT!
        zero = self.backend.encode_symbol(0, observer=1)
        one = self.backend.encode_symbol(1, observer=1)
        conflict_eval = self.backend.compare_equal_belnap(
            zero, one, math.pi / 4, observers=(1, 3),
        )
        self.assertEqual(conflict_eval.evidence, BELNAP_CONFLICT)
        self.assertEqual(conflict_eval.kleene3_with_conflict, (Kleene3.UNKNOWN, True))
        self.assertEqual(conflict_eval.refusal_reason, RefusalReason.CONFLICT)

        # High phase uncertainty centered at 0 straddling tolerance on ALL observers -> NEITHER!
        noisy_centered = SignalValue(1.0 + 0.0j, 1, 0.06)
        neither_eval = self.backend.compare_identity_belnap(
            noisy_centered, 0.05, observers=(1, 3, 5, 7),
        )
        self.assertEqual(neither_eval.evidence, BELNAP_NEITHER)
        self.assertEqual(neither_eval.kleene3_with_conflict, (Kleene3.UNKNOWN, False))
        self.assertEqual(neither_eval.refusal_reason, RefusalReason.NEITHER)

        # Residual-amplified separation: u=1 is NEITHER ([0.03, 0.07] straddles 0.05),
        # while reframing to u=3 scales phase & bound by 3 -> [0.09, 0.21] > 0.05 (FALSE);
        # oplus(NEITHER, FALSE) = FALSE!
        amplified = SignalValue(complex(math.cos(0.05), math.sin(0.05)), 1, 0.02)
        amplified_eval = self.backend.compare_identity_belnap(
            amplified, 0.05, observers=(1, 3),
        )
        self.assertEqual(amplified_eval.evidence, BELNAP_FALSE)
        self.assertEqual(amplified_eval.refusal_reason, RefusalReason.REFUTED)

        # Asymmetric error growth: u=1 is certain TRUE (dist=0, bound=0.01 <= 0.02),
        # reframing to u=3 scales bound to 0.03 > 0.02 (NEITHER); oplus recovers TRUE!
        clean_enough_u1 = SignalValue(1.0 + 0.0j, 1, 0.01)
        recovered_eval = self.backend.compare_identity_belnap(
            clean_enough_u1, 0.02, observers=(1, 3),
        )
        self.assertEqual(recovered_eval.evidence, BELNAP_TRUE)
        self.assertTrue(recovered_eval.admitted)

    def test_compositional_evaluate_guard_without_integer_decode(self):
        base = ProofGroundAdapter.from_lean_trace(make_proof_trace())
        _root, left, right, alt = base.obligation_ids
        ground = base.with_receipts(
            (
                make_receipt(left, "accepted", receipt_ref="l1"),
                make_receipt(right, "accepted", checker_id="A", receipt_ref="r1"),
                make_receipt(right, "rejected", checker_id="B", receipt_ref="r2"),
            ),
            allow_conflicting_receipts=True,
        )
        memory = {
            "a": self.backend.encode_symbol(3, 1),
            "b": self.backend.encode_symbol(5, 3),
            "noisy": SignalValue(complex(math.cos(0.05), math.sin(0.05)), 1, 0.01),
            "s0": self.backend.encode_symbol(0, 1),
            "s1": self.backend.encode_symbol(1, 1),
        }

        with patch.object(self.backend, "observe_symbol", side_effect=AssertionError("decode called")):
            # Signal identity (3 + 5 == 0 mod 8) AND accepted obligation -> TRUE
            g_ok = AndGuard(
                IdentityGuard(AddExpr(InputExpr("a"), InputExpr("b")), 0.02),
                ProofObligationGuard(left),
            )
            ev_ok = self.interpreter.evaluate_guard(g_ok, memory, proof_ground=ground)
            self.assertEqual(ev_ok.evidence, BELNAP_TRUE)

            # Underdetermined signal AND unverified obligation -> NEITHER
            g_neither = AndGuard(
                IdentityGuard(InputExpr("noisy"), 0.05),
                ProofObligationGuard(alt),
            )
            ev_neither = self.interpreter.evaluate_guard(g_neither, memory, proof_ground=ground)
            self.assertEqual(ev_neither.evidence, BELNAP_NEITHER)
            self.assertEqual(ev_neither.refusal_reason, RefusalReason.NEITHER)

            # Underdetermined signal AND conflicting obligation -> CONFLICT (conflict-preserving!)
            g_conflict = AndGuard(
                IdentityGuard(InputExpr("noisy"), 0.05),
                ProofObligationGuard(right),
            )
            ev_conflict = self.interpreter.evaluate_guard(
                g_conflict, memory, proof_ground=ground, conflict_preserving=True,
            )
            self.assertEqual(ev_conflict.evidence, BELNAP_CONFLICT)
            self.assertEqual(ev_conflict.refusal_reason, RefusalReason.CONFLICT)

            # JoinGuard across opposing signal equality & literal FALSE -> CONFLICT
            g_join = JoinGuard(
                EqualityGuard(ReframeExpr(InputExpr("a"), 7), InputExpr("a"), 0.01),
                ConstantEvidenceGuard(BELNAP_FALSE, "external-veto"),
            )
            ev_join = self.interpreter.evaluate_guard(g_join, memory)
            self.assertEqual(ev_join.evidence, BELNAP_CONFLICT)

            # ConsensusGuard across TRUE and FALSE -> NEITHER
            g_cons = ConsensusGuard(
                ConstantEvidenceGuard(BELNAP_TRUE),
                ConstantEvidenceGuard(BELNAP_FALSE),
            )
            self.assertEqual(self.interpreter.evaluate_guard(g_cons, memory).evidence, BELNAP_NEITHER)

            # MultiObserverEqualityGuard & MultiObserverIdentityGuard detect cross-observer conflict
            g_multi = MultiObserverEqualityGuard(
                InputExpr("s0"), InputExpr("s1"), math.pi / 4, observers=(1, 3),
            )
            self.assertEqual(self.interpreter.evaluate_guard(g_multi, memory).evidence, BELNAP_CONFLICT)
            g_multi_id = MultiObserverIdentityGuard(
                InputExpr("s1"), math.pi / 4, observers=(1, 3),
            )
            self.assertEqual(self.interpreter.evaluate_guard(g_multi_id, memory).evidence, BELNAP_CONFLICT)

            # OrGuard: conflict_preserving=True keeps CONFLICT when paired with NEITHER,
            # while conflict_preserving=False uses raw bilattice OR (NEITHER | CONFLICT = TRUE).
            g_or = OrGuard(
                IdentityGuard(InputExpr("noisy"), 0.05),
                ProofObligationGuard(right),
            )
            self.assertEqual(
                self.interpreter.evaluate_guard(
                    g_or, memory, proof_ground=ground, conflict_preserving=True,
                ).evidence,
                BELNAP_CONFLICT,
            )
            self.assertEqual(
                self.interpreter.evaluate_guard(
                    g_or, memory, proof_ground=ground, conflict_preserving=False,
                ).evidence,
                BELNAP_TRUE,
            )

            # NotGuard flips TRUE <-> FALSE while preserving NEITHER and CONFLICT
            self.assertEqual(
                self.interpreter.evaluate_guard(NotGuard(g_ok), memory, proof_ground=ground).evidence,
                BELNAP_FALSE,
            )
            self.assertEqual(
                self.interpreter.evaluate_guard(NotGuard(g_multi), memory).evidence,
                BELNAP_CONFLICT,
            )

            # Nested ConditionalExpr propagates non-classical inner guard without collapsing
            g_nested_neither = IdentityGuard(
                ConditionalExpr(
                    IdentityGuard(InputExpr("noisy"), 0.05),
                    InputExpr("a"),
                    InputExpr("b"),
                ),
                0.02,
            )
            self.assertEqual(
                self.interpreter.evaluate_guard(g_nested_neither, memory).evidence,
                BELNAP_NEITHER,
            )
            g_nested_conflict = IdentityGuard(
                ConditionalExpr(
                    g_multi,  # type: ignore[arg-type]
                    InputExpr("a"),
                    InputExpr("b"),
                ),
                0.02,
            )
            self.assertEqual(
                self.interpreter.evaluate_guard(g_nested_conflict, memory).evidence,
                BELNAP_CONFLICT,
            )

    def test_end_to_end_interpreter_distinguishes_underdetermined_vs_contradictory_branches(self):
        # 1) Legacy plain execute on uncertain branch keeps exact AmbiguousBranchError type
        #    while exposing lossless NEITHER diagnostics.
        prog_uncertain = conditional_select_program(0.05)
        uncertain_mem = {
            "input.a": SignalValue(1.0 + 0.0j, 1, 0.06),
            "input.b": self.backend.encode_symbol(0, 1),
        }
        with self.assertRaises(AmbiguousBranchError) as legacy_caught:
            self.interpreter.execute(prog_uncertain, uncertain_mem)
        self.assertIs(type(legacy_caught.exception), AmbiguousBranchError)
        self.assertEqual(legacy_caught.exception.refusal_reason, RefusalReason.NEITHER)
        self.assertEqual(legacy_caught.exception.kleene3_with_conflict, (Kleene3.UNKNOWN, False))
        self.assertFalse(legacy_caught.exception.is_conflict)

        # 2) Guarded execution on underdetermined ground -> refused(NEITHER) atomically
        res_neither = self.interpreter.execute_guarded(
            prog_uncertain, uncertain_mem, guard_observers=(1, 3),
        )
        self.assertIsInstance(res_neither, GuardedExecutionResult)
        self.assertFalse(res_neither.accepted)
        self.assertTrue(res_neither.is_neither)
        self.assertFalse(res_neither.is_conflict)
        self.assertEqual(res_neither.refusal_reason, RefusalReason.NEITHER)
        self.assertEqual(res_neither.kleene3_with_conflict, (Kleene3.UNKNOWN, False))
        self.assertEqual(res_neither.refused_pc, 2)
        self.assertEqual(res_neither.execution.final_pc, 2)
        self.assertEqual(len(res_neither.execution.trace), 2)
        self.assertEqual(res_neither.to_dict()["refusal_reason"], "neither")
        self.assertFalse(res_neither.to_dict()["conflict"])

        with self.assertRaises(UnderdeterminedBranchError) as under_caught:
            self.interpreter.execute(prog_uncertain, uncertain_mem, guard_observers=(1, 3))
        self.assertEqual(under_caught.exception.refusal_reason, RefusalReason.NEITHER)

        # 3) Guarded execution on contradictory multi-observer ground -> refused(CONFLICT) atomically
        prog_boundary = conditional_select_program(math.pi / 4)
        conflict_mem = {
            "input.a": self.backend.encode_symbol(0, 1),
            "input.b": self.backend.encode_symbol(1, 1),
        }
        res_conflict = self.interpreter.execute_guarded(
            prog_boundary, conflict_mem, guard_observers=(1, 3),
        )
        self.assertFalse(res_conflict.accepted)
        self.assertTrue(res_conflict.is_conflict)
        self.assertFalse(res_conflict.is_neither)
        self.assertEqual(res_conflict.refusal_reason, RefusalReason.CONFLICT)
        self.assertEqual(res_conflict.kleene3_with_conflict, (Kleene3.UNKNOWN, True))
        self.assertEqual(res_conflict.refused_pc, 2)
        self.assertEqual(res_conflict.execution.final_pc, 2)
        self.assertEqual(len(res_conflict.execution.trace), 2)

        with self.assertRaises(ConflictingBranchError) as conf_caught:
            self.interpreter.execute(prog_boundary, conflict_mem, guard_observers=(1, 3))
        self.assertEqual(conf_caught.exception.refusal_reason, RefusalReason.CONFLICT)
        self.assertTrue(conf_caught.exception.is_conflict)

        # 4) Extra-guard conflict veto (signal says TRUE, extra_guard says FALSE -> CONFLICT)
        prog_exact = conditional_select_program(0.01)
        eq_mem = {
            "input.a": self.backend.encode_symbol(4, 1),
            "input.b": self.backend.encode_symbol(4, 7),
        }
        res_veto = self.interpreter.execute_guarded(
            prog_exact, eq_mem, extra_guard={2: BELNAP_FALSE},
        )
        self.assertFalse(res_veto.accepted)
        self.assertEqual(res_veto.refusal_reason, RefusalReason.CONFLICT)
        self.assertEqual(res_veto.refused_pc, 2)

        # 5) Clean corroborated execution succeeds across all 4 observers
        res_ok = self.interpreter.execute_guarded(
            prog_exact, eq_mem, guard_observers=(1, 3, 5, 7),
        )
        self.assertTrue(res_ok.accepted)
        self.assertIsNone(res_ok.refusal_reason)
        self.assertEqual(res_ok.execution.observed_outputs(self.backend), {"selected": 4})
        branch_ev = next(e for e in res_ok.execution.trace if e.opcode == "BRANCH_EQ")
        self.assertEqual(branch_ev.branch_evidence, BELNAP_TRUE)
        self.assertEqual(branch_ev.branch_kleene3_with_conflict, (Kleene3.TRUE, False))

    def test_end_to_end_proofground_gated_interpreter_execution(self):
        base = ProofGroundAdapter.from_lean_trace(make_proof_trace())
        root, left, right, alt = base.obligation_ids
        ground = base.with_receipts(
            (
                make_receipt(left, "accepted", checker_id="A", receipt_ref="l-ok"),
                make_receipt(right, "rejected", checker_id="A", receipt_ref="r-no"),
                make_receipt(root, "accepted", checker_id="A", receipt_ref="root-yes"),
                make_receipt(root, "rejected", checker_id="B", receipt_ref="root-no"),
            ),
            allow_conflicting_receipts=True,
        )
        prog = conditional_select_program(0.01)
        mem = {
            "input.a": self.backend.encode_symbol(2, 1),
            "input.b": self.backend.encode_symbol(2, 5),
        }

        # Accepted obligation permits execution to completion
        ok_res = self.interpreter.execute_guarded(
            prog, mem, proof_ground=ground, step_obligations={2: left},
        )
        self.assertTrue(ok_res.accepted)
        self.assertEqual(ok_res.execution.observed_outputs(self.backend), {"selected": 2})

        # Unverified obligation refuses with NEITHER
        nei_res = self.interpreter.execute_guarded(
            prog, mem, proof_ground=ground, step_obligations={2: alt},
        )
        self.assertFalse(nei_res.accepted)
        self.assertEqual(nei_res.refusal_reason, RefusalReason.NEITHER)
        self.assertEqual(nei_res.refused_pc, 2)
        self.assertEqual(nei_res.execution.final_pc, 2)

        # Rejected obligation refuses with REFUTED
        rej_res = self.interpreter.execute_guarded(
            prog, mem, proof_ground=ground, step_obligations={2: right},
        )
        self.assertFalse(rej_res.accepted)
        self.assertEqual(rej_res.refusal_reason, RefusalReason.REFUTED)
        self.assertEqual(rej_res.refused_pc, 2)

        # Contradictory obligation refuses with CONFLICT
        con_res = self.interpreter.execute_guarded(
            prog, mem, proof_ground=ground, step_obligations={2: root},
        )
        self.assertFalse(con_res.accepted)
        self.assertEqual(con_res.refusal_reason, RefusalReason.CONFLICT)
        self.assertEqual(con_res.kleene3_with_conflict, (Kleene3.UNKNOWN, True))
        self.assertEqual(con_res.refused_pc, 2)

        # Direct machine.step() raises GuardRefusalError atomically
        machine = self.interpreter.instantiate(
            prog, mem, proof_ground=ground, step_obligations={0: root},
        )
        with self.assertRaises(GuardRefusalError) as caught:
            machine.step()
        self.assertEqual(caught.exception.refusal_reason, RefusalReason.CONFLICT)
        self.assertEqual(machine.pc, 0)
        self.assertEqual(machine.trace, [])

        # step_outcome per-step obligation gate leaves machine state untouched on refusal
        plain_machine = self.interpreter.instantiate(prog, mem)
        outcome = plain_machine.step_outcome(proof_ground=ground, obligation_id=alt)
        self.assertFalse(outcome.accepted)
        self.assertEqual(outcome.refusal_reason, RefusalReason.NEITHER)
        self.assertEqual(plain_machine.pc, 0)

        # BRANCH_IDENTITY with guard_observers + extra_guard recovery & combined step_outcome
        id_prog = Program(
            "identity-branch-belnap",
            (
                Instruction("LOAD", {"dst": "x", "address": "x"}),
                Instruction("BRANCH_IDENTITY", {"src": "x", "target": 3, "tolerance_rad": 0.05}),
                Instruction("HALT"),
                Instruction("EMIT", {"src": "x", "label": "hit"}),
                Instruction("HALT"),
            ),
        )
        uncertain_x = SignalValue(1.0 + 0.0j, 1, 0.06)
        # Underdetermined signal + authoritative TRUE extra_guard recovers via NEITHER oplus TRUE = TRUE
        recovered = self.interpreter.execute_guarded(
            id_prog, {"x": uncertain_x}, extra_guard={1: BELNAP_TRUE},
        )
        self.assertTrue(recovered.accepted)
        self.assertEqual(len(recovered.execution.outputs), 1)

        # Combined machine extra_guard (TRUE) + per-step extra_guard (FALSE) -> CONFLICT via oplus
        combo_machine = self.interpreter.instantiate(
            id_prog, {"x": uncertain_x}, extra_guard={1: BELNAP_TRUE},
        )
        self.assertTrue(combo_machine.step_outcome().accepted)
        combo_refused = combo_machine.step_outcome(extra_guard={1: BELNAP_FALSE})
        self.assertFalse(combo_refused.accepted)
        self.assertEqual(combo_refused.refusal_reason, RefusalReason.CONFLICT)
        self.assertEqual(combo_machine.pc, 1)

        # SubExpr & ConditionalExpr true/false paths + missing proof_ground validation
        sub_guard = IdentityGuard(
            SubExpr(InputExpr("input.a"), InputExpr("input.b")), 0.01,
        )
        self.assertEqual(self.interpreter.evaluate_guard(sub_guard, mem).evidence, BELNAP_TRUE)
        with self.assertRaises(RuntimeErrorVGI):
            self.interpreter.evaluate_guard(ProofObligationGuard(left), mem)
        with self.assertRaises(RuntimeErrorVGI):
            self.interpreter.instantiate(prog, mem, step_obligations={0: left})
        with self.assertRaises(RuntimeErrorVGI):
            self.interpreter.instantiate(
                prog, mem, proof_ground=ground, step_obligations={99: left},
            )

    def test_transition_system_and_evidence_ledger_lossless_belnap_bridges(self):
        # GroundTransitionSystem: known -> TRUE, unknown -> NEITHER, ambiguous -> CONFLICT
        gts = GroundTransitionSystem(
            states=("s0", "s1", "s2"),
            actions=("A", "B", "C"),
            initial_state="s0",
            channels=("out",),
            observations=(
                TransitionObservation("s0", "A", (TransitionOutcome("s1", (1,)),)),
                TransitionObservation(
                    "s0",
                    "B",
                    (TransitionOutcome("s1", (1,)), TransitionOutcome("s2", (2,))),
                    support_count=2,
                ),
            ),
        )
        self.assertEqual(gts.evidence_status("s0", "A"), BELNAP_TRUE)
        self.assertEqual(gts.evidence_status("s0", "C"), BELNAP_NEITHER)
        self.assertEqual(gts.evidence_status("s0", "B"), BELNAP_CONFLICT)
        self.assertEqual(gts.kleene3_with_conflict("s0", "C"), (Kleene3.UNKNOWN, False))
        self.assertEqual(gts.kleene3_with_conflict("s0", "B"), (Kleene3.UNKNOWN, True))

        # TransitionEvidenceLedger: QUORUM -> TRUE, PENDING -> NEITHER, CONFLICT -> CONFLICT
        ctx = "a" * 64
        contract = ChannelContract(
            "bus", "frame/1", observation_schema="vgi.transition-observation/1",
        )
        policy = TransitionEvidencePolicy("g", ctx, ("sA", "sB"), quorum=2, strict=True)
        m1 = ChannelMessage(
            "m1", "bus", "frame/1", "observation",
            {"status": "known", "source_state": "s0", "action": "STEP", "target": "s1", "output": [1]},
            EncounterProvenance("sA", "cap://1", collector="test"),
        )
        m2 = ChannelMessage(
            "m2", "bus", "frame/1", "observation",
            {"status": "known", "source_state": "s0", "action": "STEP", "target": "s2", "output": [2]},
            EncounterProvenance("sB", "cap://2", collector="test"),
        )
        exchange = ChannelExchangeLedger().record_observation(contract, m1)
        encounters = exchange.to_encounter_ledger()
        ledger = TransitionEvidenceLedger(policy).ingest_channel_message(
            exchange, "m1", TransportFrameReceipt.capture(m1, transport_id="t", sequence=1), encounters,
        )
        pending = ledger.status("s0", "STEP")
        self.assertEqual(pending.belnap_evidence, BELNAP_NEITHER)
        self.assertEqual(pending.kleene3_with_conflict, (Kleene3.UNKNOWN, False))

        exchange2 = exchange.record_observation(contract, m2)
        encounters2 = exchange2.to_encounter_ledger()
        ledger2 = ledger.ingest_channel_message(
            exchange2, "m2", TransportFrameReceipt.capture(m2, transport_id="t", sequence=2), encounters2,
        )
        conflict = ledger2.status("s0", "STEP")
        self.assertEqual(conflict.belnap_evidence, BELNAP_CONFLICT)
        self.assertEqual(conflict.kleene3_with_conflict, (Kleene3.UNKNOWN, True))

        # Finalization exposes accurate Belnap view for REFUSED, CONFLICT, and AUTHORIZED
        fin_refused = ledger.finalize("s0", "STEP").finalizations[0]
        self.assertEqual(fin_refused.status, "REFUSED")
        self.assertEqual(fin_refused.belnap_evidence, BELNAP_NEITHER)
        self.assertEqual(fin_refused.kleene3_with_conflict, (Kleene3.UNKNOWN, False))

        fin_conflict = ledger2.finalize("s0", "STEP").finalizations[0]
        self.assertEqual(fin_conflict.status, "CONFLICT")
        self.assertEqual(fin_conflict.belnap_evidence, BELNAP_CONFLICT)
        self.assertEqual(fin_conflict.kleene3_with_conflict, (Kleene3.UNKNOWN, True))

        m2_agree = ChannelMessage(
            "m2-ok", "bus", "frame/1", "observation",
            {"status": "known", "source_state": "s0", "action": "STEP", "target": "s1", "output": [1]},
            EncounterProvenance("sB", "cap://2-ok", collector="test"),
        )
        exchange_ok = exchange.record_observation(contract, m2_agree)
        ledger_ok = ledger.ingest_channel_message(
            exchange_ok,
            "m2-ok",
            TransportFrameReceipt.capture(m2_agree, transport_id="t", sequence=2),
            exchange_ok.to_encounter_ledger(),
        ).finalize("s0", "STEP")
        self.assertEqual(ledger_ok.decision("s0", "STEP").belnap_evidence, BELNAP_TRUE)
        self.assertEqual(ledger_ok.finalizations[0].belnap_evidence, BELNAP_TRUE)

        # GroundReconstructionCertificate does not carry bogus Belnap properties
        complete_gts = GroundTransitionSystem(
            states=("s0", "s1"),
            actions=("STEP",),
            initial_state="s0",
            channels=("out",),
            observations=(
                TransitionObservation("s0", "STEP", (TransitionOutcome("s1", (1,)),)),
                TransitionObservation("s1", "STEP", (TransitionOutcome("s1", (2,)),)),
            ),
        )
        cert = GroundReconstructionVerifier().certify(complete_gts, (("STEP",),), context_digest=ctx)
        self.assertFalse(hasattr(cert, "belnap_evidence"))
        self.assertFalse(hasattr(cert, "kleene3_with_conflict"))

    def test_verifier_regressions_underdetermined_decision_order_symmetry_and_dual_obligations(self):
        # Regression 1: UnderdeterminedBranchError normalizes decision when guard_observers
        # excludes left.observer (u=1 is TRUE at tol=0.02, u=3 scales bound to 0.03 -> NEITHER).
        id_prog = Program(
            "observer-subset-underdetermined",
            (
                Instruction("LOAD", {"dst": "x", "address": "x"}),
                Instruction("BRANCH_IDENTITY", {"src": "x", "target": 3, "tolerance_rad": 0.02}),
                Instruction("HALT"),
                Instruction("HALT"),
            ),
        )
        clean_u1 = SignalValue(1.0 + 0.0j, 1, 0.01)
        with self.assertRaises(UnderdeterminedBranchError) as under_exc:
            self.interpreter.execute(id_prog, {"x": clean_u1}, guard_observers=(3,))
        self.assertEqual(under_exc.exception.evidence, BELNAP_NEITHER)
        self.assertIsNone(under_exc.exception.decision.result)
        self.assertEqual(under_exc.exception.decision.belnap_evidence, BELNAP_NEITHER)
        self.assertEqual(under_exc.exception.kleene3_with_conflict, (Kleene3.UNKNOWN, False))

        # Regression 2: Order-independent non-classical propagation across binary expressions/guards
        # (NEITHER + CONFLICT == CONFLICT regardless of operand order).
        mem = {
            "a": self.backend.encode_symbol(3, 1),
            "b": self.backend.encode_symbol(5, 3),
            "noisy": SignalValue(1.0 + 0.0j, 1, 0.06),
            "s0": self.backend.encode_symbol(0, 1),
            "s1": self.backend.encode_symbol(1, 1),
        }
        cond_neither = ConditionalExpr(
            IdentityGuard(InputExpr("noisy"), 0.05), InputExpr("a"), InputExpr("b"),
        )
        cond_conflict = ConditionalExpr(
            MultiObserverEqualityGuard(  # type: ignore[arg-type]
                InputExpr("s0"), InputExpr("s1"), math.pi / 4, observers=(1, 3),
            ),
            InputExpr("a"),
            InputExpr("b"),
        )
        for guard_pair in (
            (
                EqualityGuard(cond_neither, cond_conflict, 0.02),
                EqualityGuard(cond_conflict, cond_neither, 0.02),
            ),
            (
                MultiObserverEqualityGuard(cond_neither, cond_conflict, 0.02, observers=(1, 3)),
                MultiObserverEqualityGuard(cond_conflict, cond_neither, 0.02, observers=(1, 3)),
            ),
            (
                IdentityGuard(AddExpr(cond_neither, cond_conflict), 0.02),
                IdentityGuard(AddExpr(cond_conflict, cond_neither), 0.02),
            ),
            (
                IdentityGuard(SubExpr(cond_neither, cond_conflict), 0.02),
                IdentityGuard(SubExpr(cond_conflict, cond_neither), 0.02),
            ),
        ):
            ev_lr = self.interpreter.evaluate_guard(guard_pair[0], mem)
            ev_rl = self.interpreter.evaluate_guard(guard_pair[1], mem)
            self.assertEqual(ev_lr.evidence, BELNAP_CONFLICT)
            self.assertEqual(ev_rl.evidence, BELNAP_CONFLICT)

        # Regression 3: Dual obligation gates (per-step obligation_id + configured step_obligations)
        # combine symmetrically via conflict-preserving guard_and so NEITHER never shadows CONFLICT
        # and TRUE never bypasses an unverified or conflicting configured obligation.
        base = ProofGroundAdapter.from_lean_trace(make_proof_trace())
        root, left, right, alt = base.obligation_ids
        ground = base.with_receipts(
            (
                make_receipt(left, "accepted", checker_id="A", receipt_ref="l-ok"),
                make_receipt(right, "rejected", checker_id="A", receipt_ref="r-no"),
                make_receipt(root, "accepted", checker_id="A", receipt_ref="root-yes"),
                make_receipt(root, "rejected", checker_id="B", receipt_ref="root-no"),
            ),
            allow_conflicting_receipts=True,
        )
        prog = conditional_select_program(0.01)
        prog_mem = {
            "input.a": self.backend.encode_symbol(2, 1),
            "input.b": self.backend.encode_symbol(2, 5),
        }

        # Configured CONFLICT + per-step NEITHER -> CONFLICT (not shadowed!)
        m_cfg_conflict = self.interpreter.instantiate(
            prog, prog_mem, proof_ground=ground, step_obligations={0: root},
        )
        o1 = m_cfg_conflict.step_outcome(proof_ground=ground, obligation_id=alt)
        self.assertFalse(o1.accepted)
        self.assertEqual(o1.refusal_reason, RefusalReason.CONFLICT)
        self.assertEqual(m_cfg_conflict.pc, 0)

        # Swapped: configured NEITHER + per-step CONFLICT -> CONFLICT
        m_cfg_neither = self.interpreter.instantiate(
            prog, prog_mem, proof_ground=ground, step_obligations={0: alt},
        )
        o2 = m_cfg_neither.step_outcome(proof_ground=ground, obligation_id=root)
        self.assertFalse(o2.accepted)
        self.assertEqual(o2.refusal_reason, RefusalReason.CONFLICT)
        self.assertEqual(m_cfg_neither.pc, 0)

        # Configured NEITHER + per-step TRUE -> NEITHER (fail-closed, no bypass!)
        o3 = m_cfg_neither.step_outcome(proof_ground=ground, obligation_id=left)
        self.assertFalse(o3.accepted)
        self.assertEqual(o3.refusal_reason, RefusalReason.NEITHER)
        self.assertEqual(m_cfg_neither.pc, 0)

        # Same obligation ID across two opposing grounds (TRUE vs FALSE) -> CONFLICT!
        ground_alt_rej = base.with_receipts((make_receipt(left, "rejected", receipt_ref="l-no"),))
        m_cfg_acc = self.interpreter.instantiate(
            prog, prog_mem, proof_ground=ground, step_obligations={0: left},
        )
        o4 = m_cfg_acc.step_outcome(proof_ground=ground_alt_rej, obligation_id=left)
        self.assertFalse(o4.accepted)
        self.assertEqual(o4.refusal_reason, RefusalReason.CONFLICT)
        self.assertEqual(m_cfg_acc.pc, 0)


if __name__ == "__main__":
    unittest.main()
