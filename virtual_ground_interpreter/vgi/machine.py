"""Deterministic signal-state machine and interpreter runtime."""
from __future__ import annotations

from dataclasses import dataclass
import hashlib
import json
from types import MappingProxyType
from typing import TYPE_CHECKING, Any, Callable, Mapping, Sequence

if TYPE_CHECKING:
    from .compiler import TaskSpec
    from .proof import ProofGround

from .belnap import (
    BELNAP_CONFLICT,
    BELNAP_FALSE,
    BELNAP_NEITHER,
    BELNAP_TRUE,
    AndGuard,
    BelnapEvidence,
    ConsensusGuard,
    ConstantEvidenceGuard,
    GuardEvaluation,
    JoinGuard,
    Kleene3,
    MultiObserverEqualityGuard,
    MultiObserverIdentityGuard,
    NotGuard,
    OrGuard,
    ProofObligationGuard,
    RefusalReason,
    StepOutcome,
)
from .ground import GroundSpec, SIGNAL8_GROUND, GroundError
from .ir import Program, Instruction
from .values import Signal8Backend, SignalValue, EqualityDecision


class RuntimeErrorVGI(RuntimeError):
    pass


class MissingRegister(RuntimeErrorVGI):
    pass


class MissingMemoryCell(RuntimeErrorVGI):
    pass


class AmbiguousBranchError(RuntimeErrorVGI):
    """Fail-closed branch trap carrying lossless 4-valued Belnap-Dunn diagnostics."""

    def __init__(
        self,
        pc: int,
        decision: EqualityDecision,
        *,
        refusal_reason: RefusalReason | None = None,
        evidence: BelnapEvidence | None = None,
        detail: str = "",
    ):
        self.pc = pc
        self.decision = decision
        if evidence is not None:
            resolved_evidence = evidence
        elif refusal_reason is RefusalReason.CONFLICT:
            resolved_evidence = BELNAP_CONFLICT
        elif refusal_reason is RefusalReason.REFUTED:
            resolved_evidence = BELNAP_FALSE
        elif refusal_reason is RefusalReason.NEITHER:
            resolved_evidence = BELNAP_NEITHER
        else:
            resolved_evidence = decision.belnap_evidence
        self.evidence = resolved_evidence
        self.refusal_reason = (
            refusal_reason
            if refusal_reason is not None
            else (resolved_evidence.refusal_reason() or RefusalReason.NEITHER)
        )
        self.detail = detail
        reason_label = (
            "contradictory"
            if self.refusal_reason is RefusalReason.CONFLICT
            else "indeterminate"
        )
        suffix = f" ({detail})" if detail else ""
        super().__init__(
            f"branch at pc={pc} is {reason_label} [{self.refusal_reason.value}]: "
            f"distance={decision.distance_rad:.6g}, "
            f"uncertainty={decision.uncertainty_rad:.6g}, "
            f"tolerance={decision.tolerance_rad:.6g} rad{suffix}"
        )

    @property
    def is_conflict(self) -> bool:
        return self.refusal_reason is RefusalReason.CONFLICT

    @property
    def is_neither(self) -> bool:
        return self.refusal_reason is RefusalReason.NEITHER

    @property
    def kleene3_with_conflict(self) -> tuple[Kleene3, bool]:
        return self.evidence.to_kleene3_with_conflict()


class UnderdeterminedBranchError(AmbiguousBranchError):
    """Branch refused due to absence of decisive evidence (`RefusalReason.NEITHER`)."""

    def __init__(self, pc: int, decision: EqualityDecision, *, detail: str = ""):
        neither_decision = (
            decision
            if decision.belnap_evidence.is_neither
            else EqualityDecision(
                None,
                decision.distance_rad,
                decision.uncertainty_rad,
                decision.tolerance_rad,
                evidence=BELNAP_NEITHER,
            )
        )
        super().__init__(
            pc,
            neither_decision,
            refusal_reason=RefusalReason.NEITHER,
            evidence=BELNAP_NEITHER,
            detail=detail,
        )


class ConflictingBranchError(AmbiguousBranchError):
    """Branch refused due to contradictory guard evidence (`RefusalReason.CONFLICT`)."""

    def __init__(self, pc: int, decision: EqualityDecision, *, detail: str = ""):
        conflict_decision = (
            decision
            if decision.is_conflict
            else EqualityDecision(
                None,
                decision.distance_rad,
                decision.uncertainty_rad,
                decision.tolerance_rad,
                evidence=BELNAP_CONFLICT,
            )
        )
        super().__init__(
            pc,
            conflict_decision,
            refusal_reason=RefusalReason.CONFLICT,
            evidence=BELNAP_CONFLICT,
            detail=detail,
        )


class GuardRefusalError(RuntimeErrorVGI):
    """Fail-closed refusal when a ProofGround or Belnap guard blocks a step."""

    def __init__(
        self,
        pc: int,
        evidence: BelnapEvidence,
        refusal_reason: RefusalReason,
        detail: str = "",
    ):
        self.pc = pc
        self.evidence = evidence
        self.refusal_reason = refusal_reason
        self.detail = detail
        suffix = f": {detail}" if detail else ""
        super().__init__(f"step at pc={pc} refused [{refusal_reason.value}]{suffix}")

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


class _NonClassicalSignalGuard(Exception):
    """Internal control-flow signal when an inner conditional guard is non-classical."""

    def __init__(self, evaluation: GuardEvaluation):
        self.evaluation = evaluation
        super().__init__(evaluation.detail)


class StepLimitExceeded(RuntimeErrorVGI):
    pass


@dataclass(frozen=True, slots=True)
class ExecutionEvent:
    step: int
    pc_before: int
    opcode: str
    pc_after: int
    branch_result: bool | None = None
    branch_distance_rad: float | None = None
    branch_uncertainty_rad: float | None = None
    branch_lower_bound_rad: float | None = None
    branch_upper_bound_rad: float | None = None
    branch_tolerance_rad: float | None = None
    branch_observer: int | None = None
    branch_operands: tuple[SignalValue, ...] = ()
    writes: tuple[str, ...] = ()
    write_values: tuple[tuple[str, SignalValue], ...] = ()

    @property
    def branch_evidence(self) -> BelnapEvidence | None:
        if self.branch_result is None:
            return None
        return BelnapEvidence.of_bool(self.branch_result)

    @property
    def branch_kleene3_with_conflict(self) -> tuple[Kleene3, bool] | None:
        ev = self.branch_evidence
        return None if ev is None else ev.to_kleene3_with_conflict()

    def to_dict(self) -> dict[str, Any]:
        return {
            "step": self.step, "pc_before": self.pc_before, "opcode": self.opcode,
            "pc_after": self.pc_after, "branch_result": self.branch_result,
            "branch_distance_rad": self.branch_distance_rad,
            "branch_uncertainty_rad": self.branch_uncertainty_rad,
            "branch_lower_bound_rad": self.branch_lower_bound_rad,
            "branch_upper_bound_rad": self.branch_upper_bound_rad,
            "branch_tolerance_rad": self.branch_tolerance_rad,
            "branch_observer": self.branch_observer,
            "branch_operands": [v.to_dict() for v in self.branch_operands],
            "writes": list(self.writes),
            "write_values": [{"location": key, "value": value.to_dict()}
                             for key, value in self.write_values],
        }


@dataclass(frozen=True, slots=True)
class Emission:
    label: str
    value: SignalValue


class VirtualGroundInterpreter:
    """Interpreter for programs running against a declared executable Ground."""

    def __init__(self, ground: GroundSpec = SIGNAL8_GROUND,
                 backend: Signal8Backend | None = None):
        self.ground = ground
        self.backend = backend or Signal8Backend()
        if self.backend.domain_id != ground.domain_id:
            raise GroundError(f"backend domain {self.backend.domain_id!r} does not match ground {ground.domain_id!r}")
        if tuple(self.backend.observer_profiles) != tuple(ground.observer_profiles):
            raise GroundError("backend observer profiles do not match GroundSpec")

    def instantiate(
        self,
        program: Program,
        initial_memory: Mapping[str, SignalValue] | None = None,
        *,
        guard_observers: Sequence[int] | None = None,
        extra_guard: (
            BelnapEvidence
            | Mapping[int, BelnapEvidence]
            | Callable[[int, Instruction, EqualityDecision, "SignalStateMachine"], BelnapEvidence | GuardEvaluation]
            | None
        ) = None,
        proof_ground: "ProofGround | None" = None,
        step_obligations: Mapping[int, str] | None = None,
        include_and_or: bool = False,
        conflict_preserving: bool = True,
    ) -> "SignalStateMachine":
        unsupported = program.instruction_set - set(self.ground.instruction_set)
        if unsupported:
            raise GroundError(f"program uses instructions not declared by Ground: {sorted(unsupported)}")
        memory = dict(initial_memory or {})
        for address, value in memory.items():
            if not isinstance(address, str) or not address:
                raise RuntimeErrorVGI("memory addresses must be non-empty strings")
            self._validate_value(value)
        return SignalStateMachine(
            self,
            program,
            memory,
            guard_observers=guard_observers,
            extra_guard=extra_guard,
            proof_ground=proof_ground,
            step_obligations=step_obligations,
            include_and_or=include_and_or,
            conflict_preserving=conflict_preserving,
        )

    def _validate_value(self, value: SignalValue) -> None:
        if not isinstance(value, SignalValue):
            raise RuntimeErrorVGI("all memory values must be SignalValue instances")
        if value.observer not in self.ground.observer_profiles:
            raise RuntimeErrorVGI(f"observer {value.observer} is not allowed by this Ground")

    def compile_task(self, task: "TaskSpec") -> Program:
        """Lower a supported typed TaskSpec into this Ground's instruction IR."""
        from .compiler import TaskCompiler, TaskSpec
        if not isinstance(task, TaskSpec):
            raise TypeError("compile_task expects a TaskSpec")
        return TaskCompiler().compile(task)

    def interpret(self, task: "TaskSpec", initial_memory: Mapping[str, SignalValue] | None = None,
                  *, max_steps: int = 10_000) -> "ExecutionResult":
        """Compile a typed TaskSpec and execute it against this Ground."""
        program = self.compile_task(task)
        return self.execute(program, initial_memory, max_steps=max_steps)

    def execute(
        self,
        program: Program,
        initial_memory: Mapping[str, SignalValue] | None = None,
        *,
        max_steps: int = 10_000,
        guard_observers: Sequence[int] | None = None,
        extra_guard: (
            BelnapEvidence
            | Mapping[int, BelnapEvidence]
            | Callable[[int, Instruction, EqualityDecision, "SignalStateMachine"], BelnapEvidence | GuardEvaluation]
            | None
        ) = None,
        proof_ground: "ProofGround | None" = None,
        step_obligations: Mapping[int, str] | None = None,
        include_and_or: bool = False,
        conflict_preserving: bool = True,
    ) -> "ExecutionResult":
        machine = self.instantiate(
            program,
            initial_memory,
            guard_observers=guard_observers,
            extra_guard=extra_guard,
            proof_ground=proof_ground,
            step_obligations=step_obligations,
            include_and_or=include_and_or,
            conflict_preserving=conflict_preserving,
        )
        return machine.run(max_steps=max_steps)

    def _eval_signal_pair(
        self,
        left_expr: Any,
        right_expr: Any,
        memory: Mapping[str, SignalValue],
        *,
        proof_ground: "ProofGround | None",
        observers: Sequence[int] | None,
        conflict_preserving: bool,
    ) -> tuple[SignalValue, SignalValue]:
        """Evaluate both operands symmetrically, combining non-classical guards via `oplus`."""
        left_val: SignalValue | None = None
        left_nc: GuardEvaluation | None = None
        right_val: SignalValue | None = None
        right_nc: GuardEvaluation | None = None
        try:
            left_val = self._eval_signal_expr(
                left_expr, memory, proof_ground=proof_ground,
                observers=observers, conflict_preserving=conflict_preserving,
            )
        except _NonClassicalSignalGuard as exc:
            left_nc = exc.evaluation
        try:
            right_val = self._eval_signal_expr(
                right_expr, memory, proof_ground=proof_ground,
                observers=observers, conflict_preserving=conflict_preserving,
            )
        except _NonClassicalSignalGuard as exc:
            right_nc = exc.evaluation
        if left_nc is not None and right_nc is not None:
            merged = left_nc.evidence.oplus(right_nc.evidence)
            raise _NonClassicalSignalGuard(
                GuardEvaluation(
                    evidence=merged,
                    detail=f"oplus({left_nc.detail}, {right_nc.detail})",
                    sources=left_nc.sources + right_nc.sources,
                )
            )
        if left_nc is not None:
            raise _NonClassicalSignalGuard(left_nc)
        if right_nc is not None:
            raise _NonClassicalSignalGuard(right_nc)
        assert left_val is not None and right_val is not None
        return left_val, right_val

    def _eval_signal_expr(
        self,
        expr: Any,
        memory: Mapping[str, SignalValue],
        *,
        proof_ground: "ProofGround | None",
        observers: Sequence[int] | None,
        conflict_preserving: bool,
    ) -> SignalValue:
        from .compiler import AddExpr, ConditionalExpr, InputExpr, ReframeExpr, SubExpr

        if isinstance(expr, SignalValue):
            self._validate_value(expr)
            return expr
        if isinstance(expr, InputExpr):
            if expr.address not in memory:
                raise MissingMemoryCell(f"memory cell {expr.address!r} does not exist")
            value = memory[expr.address]
            self._validate_value(value)
            return value
        if isinstance(expr, AddExpr):
            left, right = self._eval_signal_pair(
                expr.left, expr.right, memory, proof_ground=proof_ground,
                observers=observers, conflict_preserving=conflict_preserving,
            )
            return self.backend.add(left, right)
        if isinstance(expr, SubExpr):
            left, right = self._eval_signal_pair(
                expr.left, expr.right, memory, proof_ground=proof_ground,
                observers=observers, conflict_preserving=conflict_preserving,
            )
            return self.backend.sub(left, right)
        if isinstance(expr, ReframeExpr):
            inner = self._eval_signal_expr(
                expr.value, memory, proof_ground=proof_ground,
                observers=observers, conflict_preserving=conflict_preserving,
            )
            reframed = self.backend.reframe(inner, expr.observer)
            self._validate_value(reframed)
            return reframed
        if isinstance(expr, ConditionalExpr):
            cond = self.evaluate_guard(
                expr.guard,
                memory,
                proof_ground=proof_ground,
                observers=observers,
                conflict_preserving=conflict_preserving,
            )
            if cond.evidence == BELNAP_TRUE:
                return self._eval_signal_expr(
                    expr.when_true, memory, proof_ground=proof_ground,
                    observers=observers, conflict_preserving=conflict_preserving,
                )
            if cond.evidence == BELNAP_FALSE:
                return self._eval_signal_expr(
                    expr.when_false, memory, proof_ground=proof_ground,
                    observers=observers, conflict_preserving=conflict_preserving,
                )
            raise _NonClassicalSignalGuard(cond)
        raise RuntimeErrorVGI(f"unsupported signal expression in guard: {type(expr).__name__}")

    def evaluate_guard(
        self,
        guard: Any,
        memory: Mapping[str, SignalValue] | None = None,
        *,
        proof_ground: "ProofGround | None" = None,
        observers: Sequence[int] | None = None,
        conflict_preserving: bool = True,
    ) -> GuardEvaluation:
        """Evaluate a signal, ProofGround, or compositional Belnap guard without decoding symbols."""
        from .compiler import EqualityGuard, IdentityGuard

        mem = memory or {}
        if isinstance(guard, BelnapEvidence):
            return GuardEvaluation(evidence=guard, detail="literal BelnapEvidence")
        if isinstance(guard, ConstantEvidenceGuard):
            return GuardEvaluation(
                evidence=guard.evidence,
                detail=f"constant guard {guard.label!r}",
                sources=(guard.label,),
            )
        if isinstance(guard, ProofObligationGuard):
            if proof_ground is None:
                raise RuntimeErrorVGI("ProofObligationGuard requires a ProofGround")
            return proof_ground.evaluate_guard(
                guard.obligation_id,
                include_and_or=guard.include_and_or,
                conflict_preserving=conflict_preserving,
            )
        if isinstance(guard, IdentityGuard):
            try:
                value = self._eval_signal_expr(
                    guard.value, mem, proof_ground=proof_ground,
                    observers=observers, conflict_preserving=conflict_preserving,
                )
            except _NonClassicalSignalGuard as non_classical:
                return non_classical.evaluation
            return self.backend.compare_identity_belnap(
                value, float(guard.tolerance_rad), observers=observers,
            )
        if isinstance(guard, EqualityGuard):
            try:
                left, right = self._eval_signal_pair(
                    guard.left, guard.right, mem, proof_ground=proof_ground,
                    observers=observers, conflict_preserving=conflict_preserving,
                )
            except _NonClassicalSignalGuard as non_classical:
                return non_classical.evaluation
            return self.backend.compare_equal_belnap(
                left, right, float(guard.tolerance_rad), observers=observers,
            )
        if isinstance(guard, MultiObserverIdentityGuard):
            try:
                value = self._eval_signal_expr(
                    guard.value, mem, proof_ground=proof_ground,
                    observers=observers, conflict_preserving=conflict_preserving,
                )
            except _NonClassicalSignalGuard as non_classical:
                return non_classical.evaluation
            return self.backend.compare_identity_belnap(
                value, guard.tolerance_rad, observers=guard.observers,
            )
        if isinstance(guard, MultiObserverEqualityGuard):
            try:
                left, right = self._eval_signal_pair(
                    guard.left, guard.right, mem, proof_ground=proof_ground,
                    observers=observers, conflict_preserving=conflict_preserving,
                )
            except _NonClassicalSignalGuard as non_classical:
                return non_classical.evaluation
            return self.backend.compare_equal_belnap(
                left, right, guard.tolerance_rad, observers=guard.observers,
            )
        if isinstance(guard, NotGuard):
            inner = self.evaluate_guard(
                guard.guard, mem, proof_ground=proof_ground,
                observers=observers, conflict_preserving=conflict_preserving,
            )
            return GuardEvaluation(
                evidence=inner.evidence.not_(),
                detail=f"not({inner.detail})",
                sources=inner.sources,
            )
        if isinstance(guard, (AndGuard, OrGuard, JoinGuard, ConsensusGuard)):
            left_eval = self.evaluate_guard(
                guard.left, mem, proof_ground=proof_ground,
                observers=observers, conflict_preserving=conflict_preserving,
            )
            right_eval = self.evaluate_guard(
                guard.right, mem, proof_ground=proof_ground,
                observers=observers, conflict_preserving=conflict_preserving,
            )
            sources = left_eval.sources + right_eval.sources
            if isinstance(guard, AndGuard):
                ev = (
                    left_eval.evidence.guard_and(right_eval.evidence)
                    if conflict_preserving
                    else left_eval.evidence.and_(right_eval.evidence)
                )
                op_name = "guard_and" if conflict_preserving else "and"
            elif isinstance(guard, OrGuard):
                ev = (
                    left_eval.evidence.guard_or(right_eval.evidence)
                    if conflict_preserving
                    else left_eval.evidence.or_(right_eval.evidence)
                )
                op_name = "guard_or" if conflict_preserving else "or"
            elif isinstance(guard, JoinGuard):
                ev = left_eval.evidence.oplus(right_eval.evidence)
                op_name = "oplus"
            else:
                ev = left_eval.evidence.otimes(right_eval.evidence)
                op_name = "otimes"
            return GuardEvaluation(
                evidence=ev,
                detail=f"{op_name}({left_eval.evidence.status.value}, {right_eval.evidence.status.value})",
                sources=sources,
            )
        raise RuntimeErrorVGI(f"unsupported guard node: {type(guard).__name__}")

    def execute_guarded(
        self,
        program: Program,
        initial_memory: Mapping[str, SignalValue] | None = None,
        *,
        max_steps: int = 10_000,
        guard_observers: Sequence[int] | None = None,
        extra_guard: (
            BelnapEvidence
            | Mapping[int, BelnapEvidence]
            | Callable[[int, Instruction, EqualityDecision, "SignalStateMachine"], BelnapEvidence | GuardEvaluation]
            | None
        ) = None,
        proof_ground: "ProofGround | None" = None,
        step_obligations: Mapping[int, str] | None = None,
        include_and_or: bool = False,
        conflict_preserving: bool = True,
    ) -> "GuardedExecutionResult":
        """Execute a program with outcome-typed 4-valued Belnap-Dunn guard refusal diagnostics."""
        if isinstance(max_steps, bool) or not isinstance(max_steps, int) or max_steps < 1:
            raise ValueError("max_steps must be a positive integer")
        machine = self.instantiate(
            program,
            initial_memory,
            guard_observers=guard_observers,
            extra_guard=extra_guard,
            proof_ground=proof_ground,
            step_obligations=step_obligations,
            include_and_or=include_and_or,
            conflict_preserving=conflict_preserving,
        )
        steps = 0
        while not machine.halted and steps < max_steps:
            pc_attempt = machine.pc
            outcome = machine.step_outcome()
            if not outcome.accepted:
                return GuardedExecutionResult(
                    status="refused",
                    evidence=outcome.evidence,
                    refusal_reason=outcome.refusal_reason,
                    execution=machine.result(),
                    refused_pc=pc_attempt,
                    detail=outcome.detail,
                )
            steps += 1
        if not machine.halted:
            raise StepLimitExceeded(f"execution paused after {steps} steps at pc={machine.pc}")
        return GuardedExecutionResult(
            status="accepted",
            evidence=BELNAP_TRUE,
            refusal_reason=None,
            execution=machine.result(),
            refused_pc=None,
            detail="program halted cleanly",
        )


class SignalStateMachine:
    """Persistent memory, register file, control state, and reversible step journal."""

    def __init__(
        self,
        interpreter: VirtualGroundInterpreter,
        program: Program,
        initial_memory: Mapping[str, SignalValue],
        *,
        guard_observers: Sequence[int] | None = None,
        extra_guard: (
            BelnapEvidence
            | Mapping[int, BelnapEvidence]
            | Callable[[int, Instruction, EqualityDecision, "SignalStateMachine"], BelnapEvidence | GuardEvaluation]
            | None
        ) = None,
        proof_ground: "ProofGround | None" = None,
        step_obligations: Mapping[int, str] | None = None,
        include_and_or: bool = False,
        conflict_preserving: bool = True,
    ):
        self.interpreter = interpreter
        self.program = program
        self.initial_memory = dict(initial_memory)
        self.memory = dict(initial_memory)
        self.registers: dict[str, SignalValue] = {}
        self.pc = 0
        self.halted = False
        self.outputs: list[Emission] = []
        self.trace: list[ExecutionEvent] = []
        self._undo_stack: list[dict[str, Any]] = []
        self._program_fingerprint = hashlib.sha256(
            json.dumps(program.to_dict(), sort_keys=True, separators=(",", ":")).encode()
        ).hexdigest()
        if guard_observers is not None:
            obs_tuple = tuple(guard_observers)
            if not obs_tuple or any(
                type(u) is not int or u not in interpreter.ground.observer_profiles
                for u in obs_tuple
            ):
                raise RuntimeErrorVGI(
                    f"guard_observers must be a non-empty subset of {interpreter.ground.observer_profiles}"
                )
            self._guard_observers: tuple[int, ...] | None = obs_tuple
        else:
            self._guard_observers = None
        self._extra_guard = extra_guard
        self._proof_ground = proof_ground
        if step_obligations is not None:
            if proof_ground is None:
                raise RuntimeErrorVGI("step_obligations requires a ProofGround")
            validated_obligations: dict[int, str] = {}
            for pc_key, oid in step_obligations.items():
                if type(pc_key) is not int or not 0 <= pc_key < len(program.instructions):
                    raise RuntimeErrorVGI(f"step obligation pc {pc_key!r} is outside program bounds")
                proof_ground.obligation(oid)
                validated_obligations[pc_key] = oid
            self._step_obligations: Mapping[int, str] = MappingProxyType(validated_obligations)
        else:
            self._step_obligations = MappingProxyType({})
        self._include_and_or = bool(include_and_or)
        self._conflict_preserving = bool(conflict_preserving)

    def _resolve_extra_guard(
        self,
        pc: int,
        ins: Instruction,
        decision: EqualityDecision,
    ) -> BelnapEvidence:
        hook = self._extra_guard
        if hook is None:
            return BELNAP_NEITHER
        if isinstance(hook, BelnapEvidence):
            return hook
        if isinstance(hook, Mapping):
            raw = hook.get(pc, BELNAP_NEITHER)
            if isinstance(raw, GuardEvaluation):
                return raw.evidence
            if not isinstance(raw, BelnapEvidence):
                raise RuntimeErrorVGI("extra_guard mapping entries must be BelnapEvidence")
            return raw
        if callable(hook):
            raw = hook(pc, ins, decision, self)
            if isinstance(raw, GuardEvaluation):
                return raw.evidence
            if not isinstance(raw, BelnapEvidence):
                raise RuntimeErrorVGI("extra_guard callable must return BelnapEvidence or GuardEvaluation")
            return raw
        raise RuntimeErrorVGI(f"unsupported extra_guard type: {type(hook).__name__}")

    def _resolve_branch_decision(
        self,
        ins: Instruction,
        decision: EqualityDecision,
        *,
        left: SignalValue,
        right: SignalValue,
        tolerance_rad: float,
    ) -> bool:
        if self._guard_observers is None and self._extra_guard is None:
            if decision.result is None:
                raise AmbiguousBranchError(self.pc, decision)
            return decision.result

        detail_parts: list[str] = []
        if self._guard_observers is not None:
            multi_eval = self.interpreter.backend.compare_equal_belnap(
                left, right, tolerance_rad, observers=self._guard_observers,
            )
            evidence = multi_eval.evidence
            detail_parts.append(multi_eval.detail)
        else:
            evidence = decision.belnap_evidence

        if self._extra_guard is not None:
            extra_ev = self._resolve_extra_guard(self.pc, ins, decision)
            evidence = evidence.oplus(extra_ev)
            detail_parts.append(f"joined extra_guard={extra_ev.status.value}")

        detail = "; ".join(detail_parts)
        if evidence == BELNAP_TRUE:
            return True
        if evidence == BELNAP_FALSE:
            return False
        if evidence == BELNAP_CONFLICT:
            raise ConflictingBranchError(self.pc, decision, detail=detail)
        raise UnderdeterminedBranchError(self.pc, decision, detail=detail)

    def _reg(self, name: str) -> SignalValue:
        try:
            return self.registers[name]
        except KeyError as exc:
            raise MissingRegister(f"register {name!r} has not been initialized") from exc

    def _snapshot(self) -> dict[str, Any]:
        return {
            "memory": dict(self.memory), "registers": dict(self.registers),
            "pc": self.pc, "halted": self.halted,
            "outputs_len": len(self.outputs), "trace_len": len(self.trace),
        }

    def _restore(self, snapshot: Mapping[str, Any]) -> None:
        self.memory = dict(snapshot["memory"])
        self.registers = dict(snapshot["registers"])
        self.pc = int(snapshot["pc"])
        self.halted = bool(snapshot["halted"])
        del self.outputs[int(snapshot["outputs_len"]):]
        del self.trace[int(snapshot["trace_len"]):]

    def step(self) -> ExecutionEvent | None:
        if self.halted:
            return None
        if not 0 <= self.pc < len(self.program.instructions):
            raise RuntimeErrorVGI(f"program counter {self.pc} escaped the instruction stream without HALT")
        before = self._snapshot()
        pc_before = self.pc
        ins = self.program.instructions[self.pc]
        a = ins.args
        branch_result = None
        branch_distance = None
        branch_uncertainty = None
        branch_lower_bound = None
        branch_upper_bound = None
        branch_tolerance = None
        branch_observer = None
        branch_operands: tuple[SignalValue, ...] = ()
        writes: list[str] = []
        write_values: list[tuple[str, SignalValue]] = []
        try:
            if self._proof_ground is not None and self.pc in self._step_obligations:
                obligation_id = self._step_obligations[self.pc]
                guard_eval = self._proof_ground.evaluate_guard(
                    obligation_id,
                    include_and_or=self._include_and_or,
                    conflict_preserving=self._conflict_preserving,
                )
                if not guard_eval.admitted:
                    reason = guard_eval.refusal_reason or RefusalReason.NEITHER
                    raise GuardRefusalError(self.pc, guard_eval.evidence, reason, guard_eval.detail)
            op = ins.opcode
            next_pc = self.pc + 1
            if op == "LOAD":
                address, dst = a["address"], a["dst"]
                if address not in self.memory:
                    raise MissingMemoryCell(f"memory cell {address!r} does not exist")
                value = self.memory[address]
                self.registers[dst] = value
                writes.append(f"register:{dst}")
                write_values.append((f"register:{dst}", value))
            elif op == "STORE":
                address, src = a["address"], a["src"]
                value = self._reg(src)
                self.memory[address] = value
                writes.append(f"memory:{address}")
                write_values.append((f"memory:{address}", value))
            elif op == "MOVE":
                dst, src = a["dst"], a["src"]
                value = self._reg(src)
                self.registers[dst] = value
                writes.append(f"register:{dst}")
                write_values.append((f"register:{dst}", value))
            elif op == "REFRAME":
                dst, src = a["dst"], a["src"]
                value = self.interpreter.backend.reframe(self._reg(src), int(a["observer"]))
                self.interpreter._validate_value(value)
                self.registers[dst] = value
                writes.append(f"register:{dst}")
                write_values.append((f"register:{dst}", value))
            elif op in ("ADD", "SUB"):
                dst = a["dst"]
                left, right = self._reg(a["left"]), self._reg(a["right"])
                fn = self.interpreter.backend.add if op == "ADD" else self.interpreter.backend.sub
                value = fn(left, right)
                self.registers[dst] = value
                writes.append(f"register:{dst}")
                write_values.append((f"register:{dst}", value))
            elif op == "BRANCH_EQ":
                branch_left, branch_right = self._reg(a["left"]), self._reg(a["right"])
                tolerance_rad = float(a["tolerance_rad"])
                decision = self.interpreter.backend.compare_equal(
                    branch_left, branch_right, tolerance_rad)
                branch_operands = (branch_left, branch_right)
                branch_lower_bound = decision.lower_bound_rad
                branch_upper_bound = decision.upper_bound_rad
                branch_tolerance = decision.tolerance_rad
                branch_observer = branch_left.observer
                resolved = self._resolve_branch_decision(
                    ins, decision, left=branch_left, right=branch_right,
                    tolerance_rad=tolerance_rad,
                )
                branch_result = resolved
                branch_distance = decision.distance_rad
                branch_uncertainty = decision.uncertainty_rad
                if resolved:
                    next_pc = int(a["target"])
            elif op == "BRANCH_IDENTITY":
                branch_value = self._reg(a["src"])
                tolerance_rad = float(a["tolerance_rad"])
                identity = SignalValue(1.0 + 0.0j, branch_value.observer, 0.0)
                decision = self.interpreter.backend.compare_identity(
                    branch_value, tolerance_rad)
                branch_operands = (branch_value, identity)
                branch_lower_bound = decision.lower_bound_rad
                branch_upper_bound = decision.upper_bound_rad
                branch_tolerance = decision.tolerance_rad
                branch_observer = branch_value.observer
                resolved = self._resolve_branch_decision(
                    ins, decision, left=branch_value, right=identity,
                    tolerance_rad=tolerance_rad,
                )
                branch_result = resolved
                branch_distance = decision.distance_rad
                branch_uncertainty = decision.uncertainty_rad
                if resolved:
                    next_pc = int(a["target"])
            elif op == "JUMP":
                next_pc = int(a["target"])
            elif op == "EMIT":
                src = a["src"]
                label = str(a.get("label", src))
                value = self._reg(src)
                self.outputs.append(Emission(label, value))
                writes.append(f"output:{label}")
                write_values.append((f"output:{label}", value))
            elif op == "HALT":
                self.halted = True
            else:  # Program validation should make this unreachable.
                raise RuntimeErrorVGI(f"unsupported opcode at runtime: {op}")

            self.pc = next_pc
            event = ExecutionEvent(len(self.trace), pc_before, op, self.pc,
                                   branch_result, branch_distance, branch_uncertainty,
                                   branch_lower_bound, branch_upper_bound,
                                   branch_tolerance, branch_observer, branch_operands,
                                   tuple(writes), tuple(write_values))
            self.trace.append(event)
            self._undo_stack.append(before)
            return event
        except Exception:
            self._restore(before)
            raise

    def step_outcome(
        self,
        *,
        extra_guard: (
            BelnapEvidence
            | Mapping[int, BelnapEvidence]
            | Callable[[int, Instruction, EqualityDecision, "SignalStateMachine"], BelnapEvidence | GuardEvaluation]
            | None
        ) = None,
        obligation_id: str | None = None,
        proof_ground: "ProofGround | None" = None,
        include_and_or: bool | None = None,
        conflict_preserving: bool | None = None,
    ) -> StepOutcome[ExecutionEvent | None]:
        """Attempt one guarded step, returning a typed `StepOutcome` mirroring `VLMath.OperationalLTS.step`."""
        if self.halted:
            return StepOutcome.accept(None, detail="machine already halted")
        if obligation_id is not None:
            active_ground = proof_ground if proof_ground is not None else self._proof_ground
            if active_ground is None:
                raise RuntimeErrorVGI("obligation_id requires a ProofGround")
            step_eval = active_ground.evaluate_guard(
                obligation_id,
                include_and_or=self._include_and_or if include_and_or is None else include_and_or,
                conflict_preserving=(
                    self._conflict_preserving if conflict_preserving is None else conflict_preserving
                ),
            )
            if self._proof_ground is not None and self.pc in self._step_obligations:
                cfg_oid = self._step_obligations[self.pc]
                cfg_eval = self._proof_ground.evaluate_guard(
                    cfg_oid,
                    include_and_or=self._include_and_or,
                    conflict_preserving=self._conflict_preserving,
                )
                if obligation_id == cfg_oid and step_eval.evidence.oplus(cfg_eval.evidence).is_conflict:
                    combined_ev = BELNAP_CONFLICT
                else:
                    combined_ev = step_eval.evidence.guard_and(cfg_eval.evidence)
                if not combined_ev.legacy_projection():
                    reason = combined_ev.refusal_reason() or RefusalReason.NEITHER
                    return StepOutcome.refuse(
                        reason,
                        detail=f"{step_eval.detail}; {cfg_eval.detail}",
                        evidence=combined_ev,
                    )
            elif not step_eval.admitted:
                reason = step_eval.refusal_reason or RefusalReason.NEITHER
                return StepOutcome.refuse(reason, detail=step_eval.detail, evidence=step_eval.evidence)

        previous_extra = self._extra_guard
        if extra_guard is not None:
            if previous_extra is None:
                self._extra_guard = extra_guard
            else:
                def _combined(
                    pc: int,
                    ins: Instruction,
                    decision: EqualityDecision,
                    machine: "SignalStateMachine",
                ) -> BelnapEvidence:
                    saved = machine._extra_guard
                    try:
                        machine._extra_guard = previous_extra
                        first = machine._resolve_extra_guard(pc, ins, decision)
                        machine._extra_guard = extra_guard
                        second = machine._resolve_extra_guard(pc, ins, decision)
                    finally:
                        machine._extra_guard = saved
                    return first.oplus(second)

                self._extra_guard = _combined
        try:
            event = self.step()
            return StepOutcome.accept(event)
        except (GuardRefusalError, AmbiguousBranchError) as exc:
            return StepOutcome.refuse(
                exc.refusal_reason,
                detail=str(exc),
                evidence=exc.evidence,
            )
        finally:
            self._extra_guard = previous_extra

    def run(self, *, max_steps: int = 10_000) -> "ExecutionResult":
        if isinstance(max_steps, bool) or not isinstance(max_steps, int) or max_steps < 1:
            raise ValueError("max_steps must be a positive integer")
        steps = 0
        while not self.halted and steps < max_steps:
            self.step()
            steps += 1
        if not self.halted:
            raise StepLimitExceeded(f"execution paused after {steps} steps at pc={self.pc}")
        return self.result()

    def reset(self) -> None:
        """Return the machine to its initial memory and control state."""
        self.memory = dict(self.initial_memory)
        self.registers.clear()
        self.pc = 0
        self.halted = False
        self.outputs.clear()
        self.trace.clear()
        self._undo_stack.clear()

    def undo(self) -> ExecutionEvent:
        if not self._undo_stack:
            raise RuntimeErrorVGI("there is no execution step to undo")
        event = self.trace[-1]
        snapshot = self._undo_stack.pop()
        self._restore(snapshot)
        return event

    def result(self) -> "ExecutionResult":
        return ExecutionResult(tuple(self.outputs), tuple(self.trace), self.halted,
                               self.pc, self._program_fingerprint, self.interpreter.ground.fingerprint)

    def snapshot(self) -> dict[str, Any]:
        """Serialize a resumable machine checkpoint (program must be supplied on restore)."""
        payload = {
            "schema": "vgi.machine-snapshot.v1",
            "program_fingerprint": self._program_fingerprint,
            "ground_fingerprint": self.interpreter.ground.fingerprint,
            "pc": self.pc,
            "halted": self.halted,
            "initial_memory": {k: v.to_dict() for k, v in sorted(self.initial_memory.items())},
            "memory": {k: v.to_dict() for k, v in sorted(self.memory.items())},
            "registers": {k: v.to_dict() for k, v in sorted(self.registers.items())},
            "outputs": [{"label": x.label, "value": x.value.to_dict()} for x in self.outputs],
            "trace": [e.to_dict() for e in self.trace],
        }
        canonical = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()
        payload["state_digest"] = hashlib.sha256(canonical).hexdigest()
        return payload

    @classmethod
    def restore(cls, interpreter: VirtualGroundInterpreter, program: Program,
                snapshot: Mapping[str, Any]) -> "SignalStateMachine":
        machine = cls(interpreter, program, {})
        expected_program = machine._program_fingerprint
        if snapshot.get("schema") != "vgi.machine-snapshot.v1":
            raise RuntimeErrorVGI("unsupported snapshot schema")
        supplied_digest = snapshot.get("state_digest")
        payload = {k: v for k, v in snapshot.items() if k != "state_digest"}
        actual_digest = hashlib.sha256(json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
        if supplied_digest != actual_digest:
            raise RuntimeErrorVGI("snapshot state digest mismatch")
        if snapshot.get("program_fingerprint") != expected_program:
            raise RuntimeErrorVGI("snapshot belongs to a different program")
        if snapshot.get("ground_fingerprint") != interpreter.ground.fingerprint:
            raise RuntimeErrorVGI("snapshot belongs to a different Ground specification")
        try:
            machine.pc = int(snapshot["pc"])
            machine.halted = bool(snapshot["halted"])
            machine.initial_memory = {k: SignalValue.from_dict(v) for k, v in snapshot["initial_memory"].items()}
            machine.memory = {k: SignalValue.from_dict(v) for k, v in snapshot["memory"].items()}
            machine.registers = {k: SignalValue.from_dict(v) for k, v in snapshot["registers"].items()}
            machine.outputs = [Emission(x["label"], SignalValue.from_dict(x["value"]))
                               for x in snapshot["outputs"]]
            machine.trace = [ExecutionEvent(
                int(x["step"]), int(x["pc_before"]), str(x["opcode"]), int(x["pc_after"]),
                x.get("branch_result"), x.get("branch_distance_rad"),
                x.get("branch_uncertainty_rad"), x.get("branch_lower_bound_rad"),
                x.get("branch_upper_bound_rad"), x.get("branch_tolerance_rad"),
                x.get("branch_observer"),
                tuple(SignalValue.from_dict(v) for v in x.get("branch_operands", ())),
                tuple(x.get("writes", ())),
                tuple((item["location"], SignalValue.from_dict(item["value"]))
                      for item in x.get("write_values", ())))
                for x in snapshot["trace"]]
        except (KeyError, TypeError, ValueError) as exc:
            raise RuntimeErrorVGI(f"invalid machine snapshot: {exc}") from exc
        for value in [*machine.initial_memory.values(), *machine.memory.values(),
                      *machine.registers.values(), *(x.value for x in machine.outputs),
                      *(v for event in machine.trace for _, v in event.write_values),
                      *(v for event in machine.trace for v in event.branch_operands)]:
            interpreter._validate_value(value)
        if not 0 <= machine.pc <= len(program.instructions):
            raise RuntimeErrorVGI("snapshot program counter is invalid")
        # History before the snapshot is intentionally not synthesized; new steps remain undoable.
        return machine


@dataclass(frozen=True, slots=True)
class ExecutionResult:
    outputs: tuple[Emission, ...]
    trace: tuple[ExecutionEvent, ...]
    halted: bool
    final_pc: int
    program_fingerprint: str
    ground_fingerprint: str

    def observed_outputs(self, backend: Signal8Backend | None = None) -> dict[str, int]:
        observer = backend or Signal8Backend()
        return {item.label: observer.observe_symbol(item.value) for item in self.outputs}

    def trace_dicts(self) -> list[dict[str, Any]]:
        return [event.to_dict() for event in self.trace]


@dataclass(frozen=True, slots=True)
class GuardedExecutionResult:
    """Outcome-typed result of running a program under 4-valued Belnap-Dunn guards."""

    status: str
    evidence: BelnapEvidence
    refusal_reason: RefusalReason | None
    execution: ExecutionResult
    refused_pc: int | None = None
    detail: str = ""

    def __post_init__(self) -> None:
        if self.status not in ("accepted", "refused"):
            raise RuntimeErrorVGI("GuardedExecutionResult.status must be 'accepted' or 'refused'")
        if self.status == "accepted":
            if self.refusal_reason is not None or self.evidence != BELNAP_TRUE:
                raise RuntimeErrorVGI("accepted GuardedExecutionResult requires TRUE evidence and no refusal_reason")
        else:
            if self.refusal_reason is None or self.evidence.refusal_reason() != self.refusal_reason:
                raise RuntimeErrorVGI("refused GuardedExecutionResult requires matching refusal_reason and evidence")

    @property
    def accepted(self) -> bool:
        return self.status == "accepted"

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
    def kleene3(self) -> Kleene3:
        return self.evidence.to_kleene3()

    @property
    def kleene3_with_conflict(self) -> tuple[Kleene3, bool]:
        return self.evidence.to_kleene3_with_conflict()

    def to_dict(self) -> dict[str, Any]:
        k3, conflict = self.kleene3_with_conflict
        return {
            "status": self.status,
            "evidence": self.evidence.to_dict(),
            "kleene3": k3.value,
            "conflict": conflict,
            "refusal_reason": None if self.refusal_reason is None else self.refusal_reason.value,
            "refused_pc": self.refused_pc,
            "detail": self.detail,
            "halted": self.execution.halted,
            "final_pc": self.execution.final_pc,
            "program_fingerprint": self.execution.program_fingerprint,
            "ground_fingerprint": self.execution.ground_fingerprint,
        }
