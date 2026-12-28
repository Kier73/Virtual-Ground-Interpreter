"""AND/OR proof-obligation graph and provenance-preserving Lean trace adapter.

VGI manages candidate proof exploration. It does not validate proof terms.
An accepted kernel status requires a separate upstream receipt whose
obligation and environment fingerprints match the imported proof state.
"""
from __future__ import annotations
from dataclasses import dataclass
import hashlib
import json
from types import MappingProxyType
from typing import Any, Callable, Mapping, Sequence, TypeVar

from .belnap import (
    BELNAP_CONFLICT,
    BELNAP_FALSE,
    BELNAP_NEITHER,
    BELNAP_TRUE,
    BelnapEvidence,
    GuardEvaluation,
    Kleene3,
    StepOutcome,
)

_T = TypeVar("_T")

class ProofGroundError(ValueError):
    """Invalid proof state, hyper-transition, trace, or kernel receipt."""

def _canonical(value):
    try:
        return json.dumps(value,sort_keys=True,separators=(",",":"),ensure_ascii=False,allow_nan=False)
    except (TypeError,ValueError) as exc:
        raise ProofGroundError(f"proof data must be finite canonical JSON: {exc}") from exc

def _freeze(value):
    if isinstance(value,Mapping):
        if any(not isinstance(k,str) for k in value): raise ProofGroundError("proof object keys must be strings")
        return MappingProxyType({k:_freeze(v) for k,v in value.items()})
    if isinstance(value,(tuple,list)): return tuple(_freeze(v) for v in value)
    if value is None or isinstance(value,(str,int,float,bool)): return value
    raise ProofGroundError(f"unsupported proof value {type(value).__name__}")

def _thaw(value):
    if isinstance(value,Mapping): return {k:_thaw(v) for k,v in value.items()}
    if isinstance(value,tuple): return [_thaw(v) for v in value]
    return value

def _hash(value):
    return hashlib.sha256(_canonical(value).encode("utf-8")).hexdigest()

@dataclass(frozen=True,slots=True)
class ProofEnvironment:
    assistant: str
    assistant_version: str
    environment_fingerprint: str
    imports_fingerprint: str
    options_fingerprint: str
    def __post_init__(self):
        for name in ("assistant","assistant_version","environment_fingerprint","imports_fingerprint","options_fingerprint"):
            if not isinstance(getattr(self,name),str) or not getattr(self,name):
                raise ProofGroundError(f"{name} must be non-empty")
    def to_dict(self):
        return {"assistant":self.assistant,"assistant_version":self.assistant_version,
                "environment_fingerprint":self.environment_fingerprint,
                "imports_fingerprint":self.imports_fingerprint,"options_fingerprint":self.options_fingerprint}

@dataclass(frozen=True,slots=True)
class ProofObligation:
    """Scope-sensitive obligation; surface goal text alone is never its identity."""
    environment: ProofEnvironment
    goal: Mapping[str,Any]
    local_context: tuple[Mapping[str,Any],...]=()
    metavariables: Mapping[str,Any]|None=None
    assumptions: tuple[Mapping[str,Any],...]=()
    def __post_init__(self):
        if not isinstance(self.environment,ProofEnvironment): raise ProofGroundError("ProofEnvironment required")
        if not isinstance(self.goal,Mapping): raise ProofGroundError("goal must be a structured expression object")
        goal=_freeze(self.goal); context=tuple(_freeze(x) for x in self.local_context)
        assumptions=tuple(_freeze(x) for x in self.assumptions); metas=_freeze(self.metavariables or {})
        if any(not isinstance(x,Mapping) for x in context+assumptions) or not isinstance(metas,Mapping):
            raise ProofGroundError("context, assumptions and metavariables must be structured objects")
        _canonical({"goal":_thaw(goal),"local_context":_thaw(context),"metavariables":_thaw(metas),"assumptions":_thaw(assumptions)})
        object.__setattr__(self,"goal",goal);object.__setattr__(self,"local_context",context)
        object.__setattr__(self,"metavariables",metas);object.__setattr__(self,"assumptions",assumptions)
    def to_dict(self):
        return {"environment":self.environment.to_dict(),"goal":_thaw(self.goal),
                "local_context":_thaw(self.local_context),"metavariables":_thaw(self.metavariables),
                "assumptions":_thaw(self.assumptions)}
    @property
    def fingerprint(self): return _hash(self.to_dict())

@dataclass(frozen=True,slots=True)
class ProofHyperTransition:
    """One OR alternative; all subgoals on this hyperedge are jointly required (AND)."""
    source_id: str
    tactic: str
    subgoal_ids: tuple[str,...]
    attempt_status: str="candidate"
    evidence_ref: str=""
    transition_id: str=""
    def __post_init__(self):
        allowed={"candidate","elaborated","timeout","rejected"}
        if not self.source_id or not self.tactic: raise ProofGroundError("source and tactic are required")
        subgoals=tuple(self.subgoal_ids)
        if len(set(subgoals))!=len(subgoals): raise ProofGroundError("hyperedge cannot repeat a subgoal")
        if self.attempt_status not in allowed: raise ProofGroundError(f"attempt_status must be one of {sorted(allowed)}")
        object.__setattr__(self,"subgoal_ids",subgoals)
        if not self.transition_id:
            object.__setattr__(self,"transition_id",_hash({
                "source":self.source_id,"tactic":self.tactic,"subgoals":list(subgoals),
                "status":self.attempt_status,"evidence_ref":self.evidence_ref
            }))

@dataclass(frozen=True,slots=True)
class VerifiedKernelReceipt:
    """Separately verified kernel result bound to obligation, term and environment."""
    obligation_id: str
    proof_term_fingerprint: str
    environment_fingerprint: str
    checker_id: str
    checker_version: str
    result: str
    receipt_ref: str
    def __post_init__(self):
        for name in ("obligation_id","proof_term_fingerprint","environment_fingerprint","checker_id","checker_version","receipt_ref"):
            if not getattr(self,name): raise ProofGroundError(f"kernel receipt {name} is required")
        if self.result not in ("accepted","rejected"): raise ProofGroundError("kernel receipt result must be accepted or rejected")

class ProofGround:
    """Finite AND/OR hypergraph of obligations and tactic attempts."""
    def __init__(
        self,
        environment,
        obligations,
        transitions,
        receipts=(),
        observed_kernel_claims=(),
        *,
        allow_conflicting_receipts: bool = False,
    ):
        if type(allow_conflicting_receipts) is not bool:
            raise ProofGroundError("allow_conflicting_receipts must be a bool")
        self.environment=environment;self.obligations=tuple(obligations)
        self.transitions=tuple(transitions);self.receipts=tuple(receipts)
        self.observed_kernel_claims=tuple(_freeze(item) for item in observed_kernel_claims)
        self.allow_conflicting_receipts=allow_conflicting_receipts
        by_id={item.fingerprint:item for item in self.obligations}
        if len(by_id)!=len(self.obligations): raise ProofGroundError("duplicate canonical proof obligations")
        if any(item.environment!=environment for item in self.obligations):
            raise ProofGroundError("obligations must share one trace environment")
        for edge in self.transitions:
            if edge.source_id not in by_id or any(x not in by_id for x in edge.subgoal_ids):
                raise ProofGroundError("hyper-transition references an undeclared obligation")
        receipt_map={}
        receipt_groups: dict[str, list[VerifiedKernelReceipt]] = {}
        for receipt in self.receipts:
            if not isinstance(receipt,VerifiedKernelReceipt) or receipt.obligation_id not in by_id:
                raise ProofGroundError("receipt references an undeclared obligation")
            if receipt.environment_fingerprint!=environment.environment_fingerprint:
                raise ProofGroundError("kernel receipt environment does not match trace")
            previous=receipt_map.get(receipt.obligation_id)
            if not allow_conflicting_receipts and previous is not None and previous!=receipt:
                raise ProofGroundError("conflicting kernel receipts for one obligation")
            if previous is None:
                receipt_map[receipt.obligation_id]=receipt
            group = receipt_groups.setdefault(receipt.obligation_id, [])
            if receipt not in group:
                group.append(receipt)
        self._by_id=MappingProxyType(by_id)
        self._receipts=MappingProxyType(receipt_map)
        self._receipt_groups=MappingProxyType({k: tuple(v) for k, v in receipt_groups.items()})

    @property
    def obligation_ids(self): return tuple(self._by_id)

    def obligation(self,obligation_id):
        try:return self._by_id[obligation_id]
        except KeyError as exc:raise ProofGroundError("unknown obligation") from exc

    def receipts_for(self, obligation_id: str) -> tuple[VerifiedKernelReceipt, ...]:
        """Return all verified kernel receipts retained for one declared obligation."""
        if obligation_id not in self._by_id:
            raise ProofGroundError("unknown obligation")
        return self._receipt_groups.get(obligation_id, ())

    def kernel_evidence(self, obligation_id: str) -> BelnapEvidence:
        """Direct 4-valued Belnap-Dunn evidence from verified kernel receipts only.

        Untrusted `observed_kernel_claims` never influence this result:
        - No receipt           -> NEITHER  (absence of evidence)
        - Accepted receipt(s)  -> TRUE     (support only)
        - Rejected receipt(s)  -> FALSE    (refutation only)
        - Accepted + Rejected  -> CONFLICT (active contradiction via `oplus`)
        """
        receipts = self.receipts_for(obligation_id)
        if not receipts:
            return BELNAP_NEITHER
        return BelnapEvidence.oplus_all(
            BelnapEvidence.of_bool(receipt.result == "accepted") for receipt in receipts
        )

    def kernel_kleene3_with_conflict(self, obligation_id: str) -> tuple[Kleene3, bool]:
        """Lossless `(Kleene3, conflict)` projection of direct kernel evidence."""
        return self.kernel_evidence(obligation_id).to_kleene3_with_conflict()

    def kernel_status(self,obligation_id):
        evidence = self.kernel_evidence(obligation_id)
        if evidence == BELNAP_NEITHER:
            return "unverified"
        if evidence == BELNAP_TRUE:
            return "kernel_accepted"
        if evidence == BELNAP_FALSE:
            return "kernel_rejected"
        return "kernel_conflict"

    def alternatives(self,source_id,tactic):
        if source_id not in self._by_id: raise ProofGroundError("unknown source obligation")
        return tuple(x for x in self.transitions if x.source_id==source_id and x.tactic==tactic)

    def unresolved_obligations(self):
        return tuple(key for key in self._by_id if self.kernel_evidence(key) == BELNAP_NEITHER)

    def conflicting_obligations(self) -> tuple[str, ...]:
        """Return obligations whose verified kernel receipts are contradictory (`CONFLICT`)."""
        return tuple(key for key in self._by_id if self.kernel_evidence(key) == BELNAP_CONFLICT)

    def with_receipts(
        self,
        receipts: Sequence[VerifiedKernelReceipt],
        *,
        allow_conflicting_receipts: bool = True,
    ) -> "ProofGround":
        """Return a new `ProofGround` combining retained receipts with additional verified receipts."""
        return ProofGround(
            self.environment,
            self.obligations,
            self.transitions,
            self.receipts + tuple(receipts),
            self.observed_kernel_claims,
            allow_conflicting_receipts=allow_conflicting_receipts,
        )

    def hyperedge_evidence(
        self,
        transition: ProofHyperTransition,
        valuation: Mapping[str, BelnapEvidence] | None = None,
        *,
        conflict_preserving: bool = True,
    ) -> BelnapEvidence:
        """Evaluate one AND-bundle hyperedge under 4-valued Belnap-Dunn semantics.

        An empty subgoal list on a candidate or elaborated tactic never forges
        kernel acceptance (`TRUE`); only verified kernel receipts admit truth.
        """
        if not isinstance(transition, ProofHyperTransition):
            raise ProofGroundError("transition must be a ProofHyperTransition")
        if transition.source_id not in self._by_id or any(
            subgoal not in self._by_id for subgoal in transition.subgoal_ids
        ):
            raise ProofGroundError("hyper-transition references an undeclared obligation")
        if transition.attempt_status == "rejected":
            return BELNAP_FALSE
        if transition.attempt_status != "elaborated" or not transition.subgoal_ids:
            return BELNAP_NEITHER
        lookup = (
            valuation
            if valuation is not None
            else {oid: self.kernel_evidence(oid) for oid in self._by_id}
        )
        subgoal_ev: list[BelnapEvidence] = []
        for subgoal in transition.subgoal_ids:
            if subgoal not in lookup:
                raise ProofGroundError(f"valuation missing subgoal obligation {subgoal!r}")
            item = lookup[subgoal]
            if not isinstance(item, BelnapEvidence):
                raise ProofGroundError(
                    f"valuation entry for {subgoal!r} must be a BelnapEvidence"
                )
            subgoal_ev.append(item)
        if conflict_preserving:
            return BelnapEvidence.guard_and_all(subgoal_ev)
        return BelnapEvidence.conjunction_all(subgoal_ev)

    def and_or_evidence_map(self, *, conflict_preserving: bool = True) -> dict[str, BelnapEvidence]:
        """Compute the information-order least fixed point across the AND/OR proof hypergraph.

        Starts from direct verified kernel receipts `E_0(o)` and iteratively merges
        elaborated non-empty AND/OR subgoal evidence via `oplus`. Because `and_`,
        `or_`, `guard_and`, `guard_or`, and `oplus` are all monotone in `<=_k`,
        iteration terminates monotonically in at most `2 * |O|` passes even on
        cyclic hypergraphs. Direct `kernel_status` is never mutated by this view.
        """
        direct = {oid: self.kernel_evidence(oid) for oid in self._by_id}
        elaborated_by_source: dict[str, list[ProofHyperTransition]] = {oid: [] for oid in self._by_id}
        for edge in self.transitions:
            if edge.attempt_status == "elaborated" and edge.subgoal_ids:
                elaborated_by_source[edge.source_id].append(edge)

        current = dict(direct)
        max_passes = 2 * len(self._by_id) + 1
        for _ in range(max_passes):
            updated: dict[str, BelnapEvidence] = {}
            changed = False
            for oid in self._by_id:
                edges = elaborated_by_source[oid]
                if not edges:
                    next_ev = direct[oid]
                else:
                    edge_values = [
                        self.hyperedge_evidence(edge, current, conflict_preserving=conflict_preserving)
                        for edge in edges
                    ]
                    or_value = (
                        BelnapEvidence.guard_or_all(edge_values)
                        if conflict_preserving
                        else BelnapEvidence.disjunction_all(edge_values)
                    )
                    next_ev = direct[oid].oplus(or_value)
                updated[oid] = next_ev
                if next_ev != current[oid]:
                    changed = True
            current = updated
            if not changed:
                break
        return current

    def and_or_evidence(
        self,
        obligation_id: str,
        *,
        conflict_preserving: bool = True,
    ) -> BelnapEvidence:
        """Return the AND/OR fixed-point 4-valued evidence for one declared obligation."""
        if obligation_id not in self._by_id:
            raise ProofGroundError("unknown obligation")
        return self.and_or_evidence_map(conflict_preserving=conflict_preserving)[obligation_id]

    def evaluate_guard(
        self,
        obligation_id: str,
        *,
        extra_evidence: BelnapEvidence | None = None,
        include_and_or: bool = False,
        conflict_preserving: bool = True,
    ) -> GuardEvaluation:
        """Evaluate an obligation as a lossless 4-valued operational guard."""
        if obligation_id not in self._by_id:
            raise ProofGroundError("unknown obligation")
        base = (
            self.and_or_evidence(obligation_id, conflict_preserving=conflict_preserving)
            if include_and_or
            else self.kernel_evidence(obligation_id)
        )
        if extra_evidence is not None:
            if not isinstance(extra_evidence, BelnapEvidence):
                raise ProofGroundError("extra_evidence must be a BelnapEvidence")
            evidence = base.oplus(extra_evidence)
        else:
            evidence = base
        receipt_refs = tuple(r.receipt_ref for r in self.receipts_for(obligation_id))
        if evidence == BELNAP_TRUE:
            detail = (
                "obligation supported by verified kernel receipt / AND-OR evidence"
                if include_and_or
                else "obligation admitted by verified kernel receipt"
            )
        elif evidence == BELNAP_FALSE:
            detail = "obligation refuted by kernel rejection evidence"
        elif evidence == BELNAP_CONFLICT:
            detail = "obligation contradictory: conflicting kernel receipts or joined evidence"
        else:
            detail = "obligation underdetermined: no verified kernel receipt"
        return GuardEvaluation(evidence=evidence, detail=detail, sources=receipt_refs)

    def step_obligation(
        self,
        obligation_id: str,
        action: Callable[[], _T],
        *,
        extra_evidence: BelnapEvidence | None = None,
        include_and_or: bool = False,
        conflict_preserving: bool = True,
    ) -> StepOutcome[_T]:
        """Execute `action` iff the obligation guard is admissible (`TRUE`); fail closed otherwise."""
        evaluation = self.evaluate_guard(
            obligation_id,
            extra_evidence=extra_evidence,
            include_and_or=include_and_or,
            conflict_preserving=conflict_preserving,
        )
        return StepOutcome.from_evidence(evaluation.evidence, action, detail=evaluation.detail)

    def summary(self):
        return {"format":"VGI-ProofGroundSummary-1","environment":self.environment.to_dict(),
                "obligation_count":len(self.obligations),"hyper_transition_count":len(self.transitions),
                "candidate_attempts":sum(x.attempt_status=="candidate" for x in self.transitions),
                "timed_out_attempts":sum(x.attempt_status=="timeout" for x in self.transitions),
                "rejected_attempts":sum(x.attempt_status=="rejected" for x in self.transitions),
                "kernel_accepted_obligations":sum(self.kernel_status(x)=="kernel_accepted" for x in self._by_id),
                "kernel_rejected_obligations":sum(self.kernel_status(x)=="kernel_rejected" for x in self._by_id),
                "kernel_conflict_obligations":len(self.conflicting_obligations()),
                "unverified_obligations":len(self.unresolved_obligations()),
                "observed_untrusted_kernel_claims":[_thaw(x) for x in self.observed_kernel_claims]}

    def belnap_summary(self, *, conflict_preserving: bool = True) -> dict[str, Any]:
        """Return a lossless 4-valued Belnap-Dunn summary over all declared obligations."""
        direct = {oid: self.kernel_evidence(oid) for oid in self._by_id}
        propagated = self.and_or_evidence_map(conflict_preserving=conflict_preserving)

        def counts(mapping: Mapping[str, BelnapEvidence]) -> dict[str, int]:
            return {
                "true": sum(v == BELNAP_TRUE for v in mapping.values()),
                "false": sum(v == BELNAP_FALSE for v in mapping.values()),
                "neither": sum(v == BELNAP_NEITHER for v in mapping.values()),
                "conflict": sum(v == BELNAP_CONFLICT for v in mapping.values()),
            }

        return {
            "format": "VGI-ProofGroundBelnapSummary-1",
            "environment": self.environment.to_dict(),
            "conflict_preserving": conflict_preserving,
            "obligation_count": len(self.obligations),
            "kernel_evidence_counts": counts(direct),
            "and_or_evidence_counts": counts(propagated),
            "obligations": {
                oid: {
                    "kernel_evidence": direct[oid].to_dict(),
                    "and_or_evidence": propagated[oid].to_dict(),
                    "refusal_reason": (
                        None
                        if direct[oid].refusal_reason() is None
                        else direct[oid].refusal_reason().value
                    ),
                }
                for oid in self._by_id
            },
            "observed_untrusted_kernel_claims": [_thaw(x) for x in self.observed_kernel_claims],
        }

class ProofGroundAdapter:
    """Import a normalized Lean trace; raw JSON kernel claims are never trusted."""
    FORMAT="VGI-LeanProofTrace-1"
    @classmethod
    def from_lean_trace(
        cls,
        payload:Mapping[str,Any],
        *,
        verified_receipts:Sequence[VerifiedKernelReceipt]=(),
        allow_conflicting_receipts: bool = False,
    ):
        if not isinstance(payload,Mapping) or payload.get("format")!=cls.FORMAT:
            raise ProofGroundError(f"expected {cls.FORMAT}")
        try:
            environment=ProofEnvironment(**payload["environment"])
            key_to_id={};obligations=[]
            for row in payload["obligations"]:
                item=ProofObligation(environment,row["goal"],tuple(row.get("local_context",())),
                                     row.get("metavariables",{}),tuple(row.get("assumptions",())))
                key=row["key"]
                if not isinstance(key,str) or not key or key in key_to_id:
                    raise ProofGroundError("obligation keys must be unique non-empty strings")
                key_to_id[key]=item.fingerprint;obligations.append(item)
            transitions=[]
            for row in payload.get("transitions",()):
                source=row["source"];subgoals=tuple(row.get("subgoals",()))
                if source not in key_to_id or any(key not in key_to_id for key in subgoals):
                    raise ProofGroundError("transition references unknown obligation key")
                transitions.append(ProofHyperTransition(
                    key_to_id[source],row["tactic"],tuple(key_to_id[key] for key in subgoals),
                    row.get("attempt_status","candidate"),row.get("evidence_ref","")))
        except (KeyError,TypeError) as exc:
            raise ProofGroundError(f"malformed Lean proof trace: {exc}") from exc
        # Raw claims are retained for audit but never promoted to kernel status.
        raw_claims = payload.get("kernel_claims", payload.get("kernel_accepted", ()))
        if not isinstance(raw_claims, (list, tuple)):
            raise ProofGroundError("observed kernel claims must be a list")
        return ProofGround(
            environment, obligations, transitions, tuple(verified_receipts),
            observed_kernel_claims=tuple(raw_claims),
            allow_conflicting_receipts=allow_conflicting_receipts,
        )

__all__=["ProofGroundError","ProofEnvironment","ProofObligation","ProofHyperTransition",
         "VerifiedKernelReceipt","ProofGround","ProofGroundAdapter"]
