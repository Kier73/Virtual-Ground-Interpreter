"""Lossless 4-valued Belnap-Dunn bilattice and operational guard algebra.

Aligns with `VLMath.Core.OperationalLogic` and `VLMath.Core.OperationalLTS`:
an epistemic evidence value carries independent positive (`supports`) and
negative (`refutes`) Boolean bits:

    (False, False) -> neither   (absence of evidence; K3=unknown, conflict=False)
    (True,  False) -> true      (support only;        K3=true,    conflict=False)
    (False, True)  -> false     (refutation only;     K3=false,   conflict=False)
    (True,  True)  -> conflict  (contradiction;       K3=unknown, conflict=True)

The lossy projection `to_kleene3` collapses `neither` and `conflict` into
`Kleene3.UNKNOWN`. The lossless pairing `to_kleene3_with_conflict` is injective
with exact inverse `from_kleene3_with_conflict`, so underdetermined grounds and
contradictory grounds never collapse.
"""
from __future__ import annotations

import math
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
from enum import Enum
from typing import Any, Generic, TypeAlias, TypeVar

T = TypeVar("T")


class BelnapError(ValueError):
    """Invalid Belnap-Dunn evidence value, projection pair, or guard composition."""


class Kleene3(str, Enum):
    """Three-valued Kleene truth values (`K3`), matching `VLMath.Kleene3`."""

    FALSE = "false"
    UNKNOWN = "unknown"
    TRUE = "true"

    def to_bool_or_none(self) -> bool | None:
        """Project to Python's three-valued `bool | None` convention."""
        if self is Kleene3.TRUE:
            return True
        if self is Kleene3.FALSE:
            return False
        return None

    @classmethod
    def from_bool_or_none(cls, value: bool | None) -> Kleene3:
        """Construct `Kleene3` from `True`, `False`, or `None`."""
        if value is True:
            return cls.TRUE
        if value is False:
            return cls.FALSE
        if value is None:
            return cls.UNKNOWN
        raise BelnapError(f"expected bool or None for Kleene3, got {type(value).__name__}")


class EvidenceStatus(str, Enum):
    """Four distinct epistemic statuses of Belnap-Dunn evidence."""

    NEITHER = "neither"
    TRUE = "true"
    FALSE = "false"
    CONFLICT = "conflict"

    @property
    def vlmath_name(self) -> str:
        """Return the matching `VLMath.Evidence.Status` constructor name."""
        return _STATUS_TO_VLMATH[self]


_STATUS_TO_VLMATH: dict[EvidenceStatus, str] = {
    EvidenceStatus.NEITHER: "neither",
    EvidenceStatus.TRUE: "supportOnly",
    EvidenceStatus.FALSE: "refutationOnly",
    EvidenceStatus.CONFLICT: "conflict",
}


class RefusalReason(str, Enum):
    """Explicit refusal reasons for an evidence-guarded step (`VLMath.RefusalReason`)."""

    REFUTED = "refuted"
    NEITHER = "neither"
    CONFLICT = "conflict"


def _require_bool(value: Any, name: str) -> bool:
    if type(value) is not bool:
        raise BelnapError(f"{name} must be a bool, got {type(value).__name__}")
    return value


def _require_evidence(value: Any, name: str = "operand") -> BelnapEvidence:
    if not isinstance(value, BelnapEvidence):
        raise BelnapError(f"{name} must be a BelnapEvidence, got {type(value).__name__}")
    return value


@dataclass(frozen=True, slots=True)
class BelnapEvidence:
    """Four-valued Belnap-Dunn bilattice element `(supports, refutes)`.

    Equipped with:
    - Truth order (`<=_t`): `FALSE <=_t {NEITHER, CONFLICT} <=_t TRUE`
      with meet `and_` (`&`), join `or_` (`|`), and involution `not_` (`~`).
    - Information / knowledge order (`<=_k`): `NEITHER <=_k {TRUE, FALSE} <=_k CONFLICT`
      with join `oplus` (merge) and meet `otimes` (consensus).
    - Conflict-preserving guard combinators (`guard_and`, `guard_or`, `guard_not`,
      `guard_join`, `guard_consensus`) that never downgrade or upgrade `CONFLICT`
      when paired with `NEITHER`.
    """

    supports: bool
    refutes: bool

    def __post_init__(self) -> None:
        _require_bool(self.supports, "supports")
        _require_bool(self.refutes, "refutes")

    # -- Constructors & serialization -----------------------------------------

    @classmethod
    def of_bool(cls, value: bool) -> BelnapEvidence:
        """Embed classical Boolean truth injectively into Belnap-Dunn evidence."""
        flag = _require_bool(value, "value")
        return BELNAP_TRUE if flag else BELNAP_FALSE

    @classmethod
    def from_status(cls, status: EvidenceStatus | str) -> BelnapEvidence:
        """Construct from an `EvidenceStatus`, VGI name, or `VLMath.Evidence.Status` name."""
        if isinstance(status, EvidenceStatus):
            key = status.value
        elif isinstance(status, str):
            key = status
        else:
            raise BelnapError(f"status must be EvidenceStatus or str, got {type(status).__name__}")
        mapping = {
            "neither": BELNAP_NEITHER,
            "true": BELNAP_TRUE,
            "supportOnly": BELNAP_TRUE,
            "false": BELNAP_FALSE,
            "refutationOnly": BELNAP_FALSE,
            "conflict": BELNAP_CONFLICT,
        }
        try:
            return mapping[key]
        except KeyError as exc:
            raise BelnapError(f"unsupported Belnap evidence status: {status!r}") from exc

    @classmethod
    def from_kleene3_with_conflict(
        cls,
        kleene3: Kleene3 | bool | None,
        conflict: bool,
    ) -> BelnapEvidence:
        """Lossless inverse of `to_kleene3_with_conflict`.

        Rejects impossible pairs `(Kleene3.TRUE, True)` and `(Kleene3.FALSE, True)`
        because a conflicted state always projects to `Kleene3.UNKNOWN`.
        """
        _require_bool(conflict, "conflict")
        if isinstance(kleene3, Kleene3):
            k3 = kleene3
        elif kleene3 is None or type(kleene3) is bool:
            k3 = Kleene3.from_bool_or_none(kleene3)
        else:
            raise BelnapError(
                f"kleene3 must be Kleene3, bool, or None, got {type(kleene3).__name__}"
            )
        if conflict:
            if k3 is not Kleene3.UNKNOWN:
                raise BelnapError(
                    f"inconsistent (Kleene3, conflict) pair: ({k3.value!r}, True); "
                    "conflicting evidence always projects to Kleene3.UNKNOWN"
                )
            return BELNAP_CONFLICT
        if k3 is Kleene3.TRUE:
            return BELNAP_TRUE
        if k3 is Kleene3.FALSE:
            return BELNAP_FALSE
        return BELNAP_NEITHER

    def to_dict(self) -> dict[str, Any]:
        k3, conflict = self.to_kleene3_with_conflict()
        return {
            "supports": self.supports,
            "refutes": self.refutes,
            "status": self.status.value,
            "vlmath_status": self.vlmath_status,
            "kleene3": k3.value,
            "conflict": conflict,
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> BelnapEvidence:
        if not isinstance(data, Mapping):
            raise BelnapError("serialized BelnapEvidence must be a mapping")
        if "supports" not in data or "refutes" not in data:
            raise BelnapError("serialized BelnapEvidence requires 'supports' and 'refutes'")
        value = cls(data["supports"], data["refutes"])
        if "status" in data and data["status"] != value.status.value:
            raise BelnapError("serialized BelnapEvidence 'status' conflicts with (supports, refutes)")
        if "vlmath_status" in data and data["vlmath_status"] != value.vlmath_status:
            raise BelnapError("serialized BelnapEvidence 'vlmath_status' conflicts with (supports, refutes)")
        if "kleene3" in data and data["kleene3"] != value.to_kleene3().value:
            raise BelnapError("serialized BelnapEvidence 'kleene3' conflicts with (supports, refutes)")
        if "conflict" in data:
            _require_bool(data["conflict"], "conflict")
            if data["conflict"] != value.is_conflict:
                raise BelnapError("serialized BelnapEvidence 'conflict' conflicts with (supports, refutes)")
        return value

    # -- Status & projections -------------------------------------------------

    @property
    def status(self) -> EvidenceStatus:
        if self.supports and self.refutes:
            return EvidenceStatus.CONFLICT
        if self.supports:
            return EvidenceStatus.TRUE
        if self.refutes:
            return EvidenceStatus.FALSE
        return EvidenceStatus.NEITHER

    @property
    def vlmath_status(self) -> str:
        return self.status.vlmath_name

    @property
    def is_true(self) -> bool:
        return self.supports and not self.refutes

    @property
    def is_false(self) -> bool:
        return not self.supports and self.refutes

    @property
    def is_neither(self) -> bool:
        return not self.supports and not self.refutes

    @property
    def is_conflict(self) -> bool:
        return self.supports and self.refutes

    @property
    def is_classical(self) -> bool:
        return self.supports != self.refutes

    @property
    def is_admissible(self) -> bool:
        """True iff positive support holds without refutation (`legacyProjection`)."""
        return self.supports and not self.refutes

    def to_kleene3(self) -> Kleene3:
        """Lossy projection to `Kleene3`; collapses `neither` and `conflict` to `UNKNOWN`."""
        if self.is_true:
            return Kleene3.TRUE
        if self.is_false:
            return Kleene3.FALSE
        return Kleene3.UNKNOWN

    def to_bool_or_none(self) -> bool | None:
        """Lossy projection to Python `bool | None` (`True`, `False`, `None`)."""
        return self.to_kleene3().to_bool_or_none()

    def to_kleene3_with_conflict(self) -> tuple[Kleene3, bool]:
        """Lossless injective projection `(to_kleene3, is_conflict)` (`VLMath.Evidence.toKleene3WithConflict`)."""
        return (self.to_kleene3(), self.is_conflict)

    def legacy_projection(self) -> bool:
        """Fail-closed Boolean projection (`supports and not refutes`), matching `VLMath.Evidence.legacyProjection`."""
        return self.supports and not self.refutes

    def refusal_reason(self) -> RefusalReason | None:
        """Map non-admissible evidence states to distinct refusal reasons (`VLMath.RefusalReason`)."""
        if self.is_true:
            return None
        if self.is_false:
            return RefusalReason.REFUTED
        if self.is_conflict:
            return RefusalReason.CONFLICT
        return RefusalReason.NEITHER

    # -- Truth-order (<=_t) bilattice operations ------------------------------

    def not_(self) -> BelnapEvidence:
        """Truth negation (involution exchanging support and refutation)."""
        return BelnapEvidence(self.refutes, self.supports)

    complement = not_

    def __invert__(self) -> BelnapEvidence:
        return self.not_()

    def and_(self, other: BelnapEvidence) -> BelnapEvidence:
        """Conjunction (meet) in the truth ordering (`<=_t`)."""
        rhs = _require_evidence(other, "other")
        return BelnapEvidence(self.supports and rhs.supports, self.refutes or rhs.refutes)

    conjunction = and_

    def __and__(self, other: BelnapEvidence) -> BelnapEvidence:
        if not isinstance(other, BelnapEvidence):
            return NotImplemented
        return self.and_(other)

    def or_(self, other: BelnapEvidence) -> BelnapEvidence:
        """Disjunction (join) in the truth ordering (`<=_t`)."""
        rhs = _require_evidence(other, "other")
        return BelnapEvidence(self.supports or rhs.supports, self.refutes and rhs.refutes)

    disjunction = or_

    def __or__(self, other: BelnapEvidence) -> BelnapEvidence:
        if not isinstance(other, BelnapEvidence):
            return NotImplemented
        return self.or_(other)

    def truth_leq(self, other: BelnapEvidence) -> bool:
        """Partial order `self <=_t other`: `(s1 <= s2) and (r2 <= r1)`."""
        rhs = _require_evidence(other, "other")
        return (self.supports <= rhs.supports) and (rhs.refutes <= self.refutes)

    # -- Information / knowledge-order (<=_k) bilattice operations ------------

    def oplus(self, other: BelnapEvidence) -> BelnapEvidence:
        """Information-order join / merge (`knowledgeJoin`): retain all evidence from either source."""
        rhs = _require_evidence(other, "other")
        return BelnapEvidence(self.supports or rhs.supports, self.refutes or rhs.refutes)

    knowledge_join = oplus
    merge = oplus

    def otimes(self, other: BelnapEvidence) -> BelnapEvidence:
        """Information-order meet / consensus (`knowledgeMeet`): retain only evidence common to both."""
        rhs = _require_evidence(other, "other")
        return BelnapEvidence(self.supports and rhs.supports, self.refutes and rhs.refutes)

    knowledge_meet = otimes
    consensus = otimes

    def info_leq(self, other: BelnapEvidence) -> bool:
        """Partial order `self <=_k other`: `(s1 <= s2) and (r1 <= r2)`."""
        rhs = _require_evidence(other, "other")
        return (self.supports <= rhs.supports) and (self.refutes <= rhs.refutes)

    knowledge_leq = info_leq

    # -- Conflict-preserving operational guard combinators --------------------

    def guard_not(self) -> BelnapEvidence:
        """Conflict-preserving guard negation (identical to bilattice `not_`)."""
        return self.not_()

    def guard_and(self, other: BelnapEvidence) -> BelnapEvidence:
        """Conflict-preserving guard conjunction.

        Unlike pure truth-meet (where `NEITHER & CONFLICT == FALSE`), any
        contradiction in an operand is preserved as `CONFLICT` so operational
        guards never silently downgrade a conflict to refutation.
        """
        rhs = _require_evidence(other, "other")
        if self.is_conflict or rhs.is_conflict:
            return BELNAP_CONFLICT
        return self.and_(rhs)

    def guard_or(self, other: BelnapEvidence) -> BelnapEvidence:
        """Conflict-preserving guard disjunction.

        Unlike pure truth-join (where `NEITHER | CONFLICT == TRUE`), any
        contradiction in an operand is preserved as `CONFLICT` so operational
        guards never silently promote a conflict paired with absence to truth.
        """
        rhs = _require_evidence(other, "other")
        if self.is_conflict or rhs.is_conflict:
            return BELNAP_CONFLICT
        return self.or_(rhs)

    def guard_join(self, other: BelnapEvidence) -> BelnapEvidence:
        """Combine independent guards for one proposition via `oplus` (`VLMath.OperationalLTS.joinGuards`)."""
        return self.oplus(other)

    def guard_consensus(self, other: BelnapEvidence) -> BelnapEvidence:
        """Retain only guard evidence agreed upon by both sources (`otimes`)."""
        return self.otimes(other)

    # -- N-ary folds with exact algebraic identities --------------------------

    @classmethod
    def conjunction_all(cls, items: Iterable[BelnapEvidence]) -> BelnapEvidence:
        acc = BELNAP_TRUE
        for item in items:
            acc = acc.and_(_require_evidence(item, "item"))
        return acc

    @classmethod
    def disjunction_all(cls, items: Iterable[BelnapEvidence]) -> BelnapEvidence:
        acc = BELNAP_FALSE
        for item in items:
            acc = acc.or_(_require_evidence(item, "item"))
        return acc

    @classmethod
    def oplus_all(cls, items: Iterable[BelnapEvidence]) -> BelnapEvidence:
        acc = BELNAP_NEITHER
        for item in items:
            acc = acc.oplus(_require_evidence(item, "item"))
        return acc

    merge_all = oplus_all
    knowledge_join_all = oplus_all

    @classmethod
    def otimes_all(cls, items: Iterable[BelnapEvidence]) -> BelnapEvidence:
        acc = BELNAP_CONFLICT
        for item in items:
            acc = acc.otimes(_require_evidence(item, "item"))
        return acc

    consensus_all = otimes_all
    knowledge_meet_all = otimes_all

    @classmethod
    def guard_and_all(cls, items: Iterable[BelnapEvidence]) -> BelnapEvidence:
        acc = BELNAP_TRUE
        for item in items:
            acc = acc.guard_and(_require_evidence(item, "item"))
        return acc

    @classmethod
    def guard_or_all(cls, items: Iterable[BelnapEvidence]) -> BelnapEvidence:
        acc = BELNAP_FALSE
        for item in items:
            acc = acc.guard_or(_require_evidence(item, "item"))
        return acc


BELNAP_NEITHER = BelnapEvidence(False, False)
BELNAP_TRUE = BelnapEvidence(True, False)
BELNAP_FALSE = BelnapEvidence(False, True)
BELNAP_CONFLICT = BelnapEvidence(True, True)
BELNAP_VALUES: tuple[BelnapEvidence, ...] = (
    BELNAP_NEITHER,
    BELNAP_FALSE,
    BELNAP_TRUE,
    BELNAP_CONFLICT,
)

# Attach canonical class constants for ergonomic access.
BelnapEvidence.NEITHER = BELNAP_NEITHER  # type: ignore[attr-defined]
BelnapEvidence.TRUE = BELNAP_TRUE  # type: ignore[attr-defined]
BelnapEvidence.FALSE = BELNAP_FALSE  # type: ignore[attr-defined]
BelnapEvidence.CONFLICT = BELNAP_CONFLICT  # type: ignore[attr-defined]
BelnapEvidence.ALL = BELNAP_VALUES  # type: ignore[attr-defined]


@dataclass(frozen=True, slots=True)
class GuardEvaluation:
    """Lossless four-valued guard evaluation record with distinct refusal semantics."""

    evidence: BelnapEvidence
    detail: str = ""
    sources: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        _require_evidence(self.evidence, "evidence")
        if not isinstance(self.detail, str):
            raise BelnapError("detail must be a string")
        sources = tuple(self.sources)
        if any(not isinstance(item, str) or not item for item in sources):
            raise BelnapError("sources must contain non-empty strings")
        object.__setattr__(self, "sources", sources)

    @property
    def status(self) -> EvidenceStatus:
        return self.evidence.status

    @property
    def vlmath_status(self) -> str:
        return self.evidence.vlmath_status

    @property
    def kleene3(self) -> Kleene3:
        return self.evidence.to_kleene3()

    @property
    def conflict(self) -> bool:
        return self.evidence.is_conflict

    @property
    def is_conflict(self) -> bool:
        return self.evidence.is_conflict

    @property
    def is_neither(self) -> bool:
        return self.evidence.is_neither

    @property
    def kleene3_with_conflict(self) -> tuple[Kleene3, bool]:
        return self.evidence.to_kleene3_with_conflict()

    @property
    def admitted(self) -> bool:
        return self.evidence.legacy_projection()

    @property
    def refusal_reason(self) -> RefusalReason | None:
        return self.evidence.refusal_reason()

    def to_dict(self) -> dict[str, Any]:
        k3, conflict = self.kleene3_with_conflict
        return {
            "evidence": self.evidence.to_dict(),
            "admitted": self.admitted,
            "kleene3": k3.value,
            "conflict": conflict,
            "refusal_reason": None if self.refusal_reason is None else self.refusal_reason.value,
            "detail": self.detail,
            "sources": list(self.sources),
        }


@dataclass(frozen=True, slots=True)
class StepOutcome(Generic[T]):
    """Outcome of one evidence-guarded step, mirroring `VLMath.StepOutcome`."""

    accepted: bool
    next_state: T | None
    refusal_reason: RefusalReason | None
    evidence: BelnapEvidence
    detail: str = ""

    def __post_init__(self) -> None:
        _require_bool(self.accepted, "accepted")
        _require_evidence(self.evidence, "evidence")
        if not isinstance(self.detail, str):
            raise BelnapError("detail must be a string")
        if self.accepted:
            if self.refusal_reason is not None:
                raise BelnapError("accepted StepOutcome cannot carry a refusal_reason")
            if self.evidence != BELNAP_TRUE:
                raise BelnapError("accepted StepOutcome requires BelnapEvidence.TRUE")
        else:
            if self.next_state is not None:
                raise BelnapError("refused StepOutcome cannot carry next_state")
            if not isinstance(self.refusal_reason, RefusalReason):
                raise BelnapError("refused StepOutcome requires a RefusalReason")
            if self.evidence.refusal_reason() != self.refusal_reason:
                raise BelnapError(
                    f"refusal_reason {self.refusal_reason.value!r} does not match "
                    f"evidence {self.evidence.status.value!r}"
                )

    @classmethod
    def accept(cls, next_state: T, *, detail: str = "") -> StepOutcome[T]:
        return cls(True, next_state, None, BELNAP_TRUE, detail)

    @classmethod
    def refuse(
        cls,
        reason: RefusalReason,
        *,
        detail: str = "",
        evidence: BelnapEvidence | None = None,
    ) -> StepOutcome[T]:
        if not isinstance(reason, RefusalReason):
            raise BelnapError(f"reason must be a RefusalReason, got {type(reason).__name__}")
        resolved = (
            evidence
            if evidence is not None
            else (
                BELNAP_FALSE
                if reason is RefusalReason.REFUTED
                else BELNAP_CONFLICT
                if reason is RefusalReason.CONFLICT
                else BELNAP_NEITHER
            )
        )
        return cls(False, None, reason, resolved, detail)

    @classmethod
    def from_evidence(
        cls,
        evidence: BelnapEvidence,
        next_state_fn: Callable[[], T],
        *,
        detail: str = "",
    ) -> StepOutcome[T]:
        """Execute `next_state_fn` iff `evidence` is admissible (`TRUE`); otherwise fail closed."""
        ev = _require_evidence(evidence, "evidence")
        if ev.legacy_projection():
            return cls.accept(next_state_fn(), detail=detail)
        reason = ev.refusal_reason()
        assert reason is not None
        return cls.refuse(reason, detail=detail, evidence=ev)

    @property
    def is_conflict(self) -> bool:
        return self.refusal_reason is RefusalReason.CONFLICT

    @property
    def is_neither(self) -> bool:
        return self.refusal_reason is RefusalReason.NEITHER

    @property
    def is_refuted(self) -> bool:
        return self.refusal_reason is RefusalReason.REFUTED

    @property
    def kleene3_with_conflict(self) -> tuple[Kleene3, bool]:
        return self.evidence.to_kleene3_with_conflict()

    def to_option(self) -> T | None:
        """Lossy projection to `next_state | None`, matching `VLMath.StepOutcome.toOption`."""
        return self.next_state if self.accepted else None

    def to_dict(self) -> dict[str, Any]:
        k3, conflict = self.kleene3_with_conflict
        return {
            "accepted": self.accepted,
            "refusal_reason": None if self.refusal_reason is None else self.refusal_reason.value,
            "evidence": self.evidence.to_dict(),
            "kleene3": k3.value,
            "conflict": conflict,
            "detail": self.detail,
        }


# -- Compositional Belnap guard AST nodes -------------------------------------


@dataclass(frozen=True, slots=True)
class ConstantEvidenceGuard:
    """Literal 4-valued Belnap-Dunn evidence guard."""

    evidence: BelnapEvidence
    label: str = "constant"

    def __post_init__(self) -> None:
        _require_evidence(self.evidence, "evidence")
        if not isinstance(self.label, str) or not self.label:
            raise BelnapError("label must be a non-empty string")


@dataclass(frozen=True, slots=True)
class ProofObligationGuard:
    """Guard evaluated against a declared `ProofGround` obligation."""

    obligation_id: str
    include_and_or: bool = False

    def __post_init__(self) -> None:
        if not isinstance(self.obligation_id, str) or not self.obligation_id:
            raise BelnapError("obligation_id must be a non-empty string")
        _require_bool(self.include_and_or, "include_and_or")


@dataclass(frozen=True, slots=True)
class MultiObserverIdentityGuard:
    """Signal identity guard evaluated across multiple Z/8Z observers via `oplus`."""

    value: Any
    tolerance_rad: float
    observers: tuple[int, ...] = (1, 3, 5, 7)

    def __post_init__(self) -> None:
        if isinstance(self.tolerance_rad, bool) or not isinstance(self.tolerance_rad, (int, float)):
            raise BelnapError("tolerance_rad must be numeric")
        tol = float(self.tolerance_rad)
        if not math.isfinite(tol) or not 0.0 <= tol <= math.pi:
            raise BelnapError("tolerance_rad must be finite and in [0, pi]")
        obs = tuple(self.observers)
        if not obs or any(type(u) is not int or u not in (1, 3, 5, 7) for u in obs):
            raise BelnapError("observers must be a non-empty sequence of odd Z/8Z units (1, 3, 5, 7)")
        object.__setattr__(self, "tolerance_rad", tol)
        object.__setattr__(self, "observers", obs)


@dataclass(frozen=True, slots=True)
class MultiObserverEqualityGuard:
    """Signal equality guard evaluated across multiple Z/8Z observers via `oplus`."""

    left: Any
    right: Any
    tolerance_rad: float
    observers: tuple[int, ...] = (1, 3, 5, 7)

    def __post_init__(self) -> None:
        if isinstance(self.tolerance_rad, bool) or not isinstance(self.tolerance_rad, (int, float)):
            raise BelnapError("tolerance_rad must be numeric")
        tol = float(self.tolerance_rad)
        if not math.isfinite(tol) or not 0.0 <= tol <= math.pi:
            raise BelnapError("tolerance_rad must be finite and in [0, pi]")
        obs = tuple(self.observers)
        if not obs or any(type(u) is not int or u not in (1, 3, 5, 7) for u in obs):
            raise BelnapError("observers must be a non-empty sequence of odd Z/8Z units (1, 3, 5, 7)")
        object.__setattr__(self, "tolerance_rad", tol)
        object.__setattr__(self, "observers", obs)


@dataclass(frozen=True, slots=True)
class NotGuard:
    """Truth negation of a guard (`not_`)."""

    guard: Any


@dataclass(frozen=True, slots=True)
class AndGuard:
    """Conjunction of two guards (`guard_and` in conflict-preserving mode, else `and_`)."""

    left: Any
    right: Any


@dataclass(frozen=True, slots=True)
class OrGuard:
    """Disjunction of two guards (`guard_or` in conflict-preserving mode, else `or_`)."""

    left: Any
    right: Any


@dataclass(frozen=True, slots=True)
class JoinGuard:
    """Information-order merge (`oplus` / `knowledgeJoin`) of two guards."""

    left: Any
    right: Any


@dataclass(frozen=True, slots=True)
class ConsensusGuard:
    """Information-order consensus (`otimes` / `knowledgeMeet`) of two guards."""

    left: Any
    right: Any


BelnapGuardExpr: TypeAlias = (
    ConstantEvidenceGuard
    | ProofObligationGuard
    | MultiObserverIdentityGuard
    | MultiObserverEqualityGuard
    | NotGuard
    | AndGuard
    | OrGuard
    | JoinGuard
    | ConsensusGuard
)


# -- Pure functional helpers --------------------------------------------------


def belnap_not(value: BelnapEvidence) -> BelnapEvidence:
    return _require_evidence(value, "value").not_()


def belnap_and(left: BelnapEvidence, right: BelnapEvidence) -> BelnapEvidence:
    return _require_evidence(left, "left").and_(right)


def belnap_or(left: BelnapEvidence, right: BelnapEvidence) -> BelnapEvidence:
    return _require_evidence(left, "left").or_(right)


def belnap_oplus(left: BelnapEvidence, right: BelnapEvidence) -> BelnapEvidence:
    return _require_evidence(left, "left").oplus(right)


def belnap_otimes(left: BelnapEvidence, right: BelnapEvidence) -> BelnapEvidence:
    return _require_evidence(left, "left").otimes(right)


def to_kleene3(value: BelnapEvidence) -> Kleene3:
    return _require_evidence(value, "value").to_kleene3()


def to_kleene3_with_conflict(value: BelnapEvidence) -> tuple[Kleene3, bool]:
    return _require_evidence(value, "value").to_kleene3_with_conflict()


def from_kleene3_with_conflict(
    kleene3: Kleene3 | bool | None,
    conflict: bool,
) -> BelnapEvidence:
    return BelnapEvidence.from_kleene3_with_conflict(kleene3, conflict)


__all__ = [
    "BELNAP_CONFLICT",
    "BELNAP_FALSE",
    "BELNAP_NEITHER",
    "BELNAP_TRUE",
    "BELNAP_VALUES",
    "AndGuard",
    "BelnapError",
    "BelnapEvidence",
    "BelnapGuardExpr",
    "ConsensusGuard",
    "ConstantEvidenceGuard",
    "EvidenceStatus",
    "GuardEvaluation",
    "JoinGuard",
    "Kleene3",
    "MultiObserverEqualityGuard",
    "MultiObserverIdentityGuard",
    "NotGuard",
    "OrGuard",
    "ProofObligationGuard",
    "RefusalReason",
    "StepOutcome",
    "belnap_and",
    "belnap_not",
    "belnap_oplus",
    "belnap_or",
    "belnap_otimes",
    "from_kleene3_with_conflict",
    "to_kleene3",
    "to_kleene3_with_conflict",
]
