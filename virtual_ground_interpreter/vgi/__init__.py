"""Virtual Ground Interpreter: a bounded signal-state execution reference."""
from .belnap import (
    AndGuard, BELNAP_CONFLICT, BELNAP_FALSE, BELNAP_NEITHER, BELNAP_TRUE,
    BELNAP_VALUES, BelnapError, BelnapEvidence, BelnapGuardExpr, ConsensusGuard,
    ConstantEvidenceGuard, EvidenceStatus, GuardEvaluation, JoinGuard, Kleene3,
    MultiObserverEqualityGuard, MultiObserverIdentityGuard, NotGuard, OrGuard,
    ProofObligationGuard, RefusalReason, StepOutcome, belnap_and, belnap_not,
    belnap_oplus, belnap_or, belnap_otimes, from_kleene3_with_conflict,
    to_kleene3, to_kleene3_with_conflict,
)
from .ground import GroundSpec, SIGNAL8_GROUND
from .compiler import (AddExpr, ConditionalExpr, EqualityGuard, IdentityGuard, InputExpr,
                       OutputSpec, ReframeExpr, SubExpr, TaskCompileError, TaskCompiler, TaskSpec)
from .ir import Instruction, Program, ProgramError
from .machine import (
    AmbiguousBranchError, ConflictingBranchError, ExecutionResult,
    GuardRefusalError, GuardedExecutionResult, MissingMemoryCell, MissingRegister,
    RuntimeErrorVGI, SignalStateMachine, StepLimitExceeded,
    UnderdeterminedBranchError, VirtualGroundInterpreter,
)
from .values import (AmbiguousSymbolObservation, EqualityDecision, OBSERVERS,
                     Signal8Backend, SignalValue, ValueErrorVGI)
from .relational_observation import (
    FiniteObserverStage, RelationalObservationAdapterError, ground_from_observers,
)
from .relational_path import (
    FinitePathStage, RelationalPathAdapterError, ground_from_relational_path,
)
from .transitions import (
    AmbiguousTransitionError, CompiledTransitionProgram, CompiledTransitionRun,
    GroundTransitionSystem, TransitionCompileError, TransitionCompiler,
    TransitionObservation, TransitionOutcome, TransitionRun, TransitionStep,
    TransitionSystemError, UnknownTransitionError, differential_verify,
)
from .relational import (
    ContextualQuotient, ObserverContext, PartialContextualComparison,
    PartialPairBlocker, QuotientEdge,
    RelationalError, behavioral_distance, contextual_quotient,
    partial_contextual_comparison, partial_refinement_series, quotient_map,
    quotient_transition_table, refinement_series,
)
from .attention import (
    AttentionCandidate, AttentionError, AttentionPlan, AttentionScore,
    exhaustive_attention_plan, greedy_attention_plan, rank_attention_probes,
    unresolved_pair_count,
)
from .joint_attention import (
    AttentionRouteStep, AttentionSearchRecord, JointAttentionPlan,
    beam_attention_plan,
)
from .inquiry import (
    BlockedTransition, DistinguishingWitness, InquiryError, OpenWorldBoundary,
    PairInquiry, PerceptionInquiryReport, inquire_unresolved_pairs,
)
from .encounters import (
    AssociationAssessment, AssociationError, AssociationHypothesis,
    AssociationLedger, Encounter, EncounterError, EncounterLedger,
    EncounterProvenance,
)
from .channels import (
    ChannelAdapter, ChannelContract, ChannelError, ChannelExchangeLedger,
    ChannelMessage, PredictiveGroundAdapter,
)
from .signal8_trace import (
    SIGNAL8_EXECUTION_CONTRACT,
    Signal8ExecutionAdapter as LegacySignal8ExecutionAdapter,
    Signal8ExecutionCapture, Signal8TraceError, runtime_configuration,
    runtime_state_id, runtime_state_id_from_configuration,
)
from .evidence import (
    EvidenceError, GroundReconstructionCertificate, GroundReconstructionVerifier,
    ObservedOutcome, TransitionEvidence, TransitionEvidenceDecision,
    TransitionEvidenceFinalization, TransitionEvidenceLedger, TransitionEvidencePolicy,
    TransportFrameReceipt,
)
from .execution import (
    ExecutionReplayReport, ExecutionTraceError, ExecutionTraceFrame,
    ExecutionTransitionObservation, ExecutionTransitionProjection,
    Signal8ExecutionAdapter, Signal8ExecutionTrace,
    project_execution_transitions, verify_execution_replay,
)
from .reference import (
    ReferenceExecutionError, ReferenceExecutionReport, verify_execution_reference,
)
from .orbit import (
    ExecutionOrbitAdapter, ExecutionOrbitIngestion, EventToken,
    FrameDeliveryRecord, OrbitError, OrbitIndex, OrbitNavigationResult,
    OrbitNavigator, OrbitPathStep, OrbitPolicy, OrbitTimeCoordinate,
    TraceDeliverySummary,
)
from .affine import (
    AffineFastForwardError, AffineFastForwardResult, AffineOrbitCertificate,
    ModularAffineMap,
)

from .sparse import (
    SparsePartialComparison, SparsePartialError,
    sparse_partial_contextual_comparison, sparse_partial_refinement_series,
)
from .partial_attention import (
    PartialAttentionError, PartialProbeScore, ProbeScenario, ProbeScenarioScore,
    TransitionProbe, counterfactual_probe_ground,
    rank_partial_probes, score_partial_probe,
)
from .partial_policy import (
    PartialProbePolicyBranch, PartialProbePolicyError,
    PartialProbePolicyNode, PartialProbePolicyPlan,
    plan_partial_probe_policy,
)
from .exact import (
    ExactObservable, ExactObservableFrame, ExactPolynomial, ExactValueError,
    RationalValue, rational_mean, rational_sum, rational_variance,
    rational_weighted_sum,
)
from .proof import (
    ProofEnvironment, ProofGround, ProofGroundAdapter, ProofGroundError,
    ProofHyperTransition, ProofObligation, VerifiedKernelReceipt,
)
from .neural_topology import (
    ADAPTER_ID as NEURAL_TOPOLOGY_ADAPTER_ID,
    ADAPTER_VERSION as NEURAL_TOPOLOGY_ADAPTER_VERSION,
    NeuralTopologyProofError,
    NeuralTopologyProofPackage,
    build_neural_topology_proof_ground,
)

from .linear_quotients import (
    FiniteDimensionalSpace, InvariantSubspaceCertificate, LinearAlgebraError,
    LinearMap, LinearSubspace, PrimeField, QuotientConstruction,
    certify_invariant_subspace, construct_quotient_operator,
    observability_matrix, unobservable_subspace,
    verify_invariant_subspace_certificate, verify_quotient_operator,
)

from .invariant_basis import (
    BasisChangeCertificate, BasisDiscoveryError, JointEigenspace,
    JointEigenspaceDiscovery, certify_common_block_diagonalization,
    discover_joint_eigenspace_blocks, verify_common_block_diagonalization,
    verify_joint_eigenspace_discovery,
)

from .invariant_modules import (
    CommonInvariantModuleDecomposition, InvariantModuleError,
    discover_common_invariant_decomposition,
    verify_common_invariant_module_decomposition,
)

from .certified_reduction import (
    Edge, FiniteGround, ReductionCertificate, ReductionError,
    discover_reduction, verify_reduction,
)

from .symbolic_reduction import (
    AdmittedSymbolicGround, AffineAction, AffineGround,
    SymbolicReductionError, admit_symbolic_reduction,
    discover_symbolic_reduction,
)

from .guarded_reduction import (
    AdmittedGuardedGround, GuardedAction, GuardedGround, MigrationPlan,
    QuotientGuardedAction, admit_guarded_reduction, apply_migration,
    discover_guarded_reduction, observe_migration_probes, plan_migration,
    run_guarded, verify_guarded_receipt,
)

__version__ = "0.2.0"

__all__ = [
    "__version__", "GroundSpec", "SIGNAL8_GROUND", "Instruction", "Program", "ProgramError",
    "AddExpr", "ConditionalExpr", "EqualityGuard", "IdentityGuard", "InputExpr",
    "OutputSpec", "ReframeExpr", "SubExpr", "TaskCompileError", "TaskCompiler", "TaskSpec",
    "AmbiguousBranchError", "UnderdeterminedBranchError", "ConflictingBranchError",
    "GuardRefusalError", "GuardedExecutionResult",
    "ExecutionResult", "MissingMemoryCell", "MissingRegister",
    "RuntimeErrorVGI", "SignalStateMachine", "StepLimitExceeded", "VirtualGroundInterpreter",
    "BelnapError", "Kleene3", "EvidenceStatus", "RefusalReason", "BelnapEvidence",
    "BELNAP_NEITHER", "BELNAP_TRUE", "BELNAP_FALSE", "BELNAP_CONFLICT", "BELNAP_VALUES",
    "GuardEvaluation", "StepOutcome",
    "ConstantEvidenceGuard", "ProofObligationGuard",
    "MultiObserverIdentityGuard", "MultiObserverEqualityGuard",
    "NotGuard", "AndGuard", "OrGuard", "JoinGuard", "ConsensusGuard", "BelnapGuardExpr",
    "belnap_not", "belnap_and", "belnap_or", "belnap_oplus", "belnap_otimes",
    "to_kleene3", "to_kleene3_with_conflict", "from_kleene3_with_conflict",
    "EqualityDecision", "OBSERVERS", "Signal8Backend", "SignalValue", "ValueErrorVGI",
    "AmbiguousSymbolObservation", "GroundTransitionSystem", "TransitionObservation",
    "TransitionOutcome", "TransitionStep", "TransitionRun", "TransitionSystemError",
    "UnknownTransitionError", "AmbiguousTransitionError", "TransitionCompileError",
    "TransitionCompiler", "CompiledTransitionProgram", "CompiledTransitionRun",
    "differential_verify", "RelationalError", "ObserverContext", "ContextualQuotient",
    "PartialContextualComparison", "PartialPairBlocker", "partial_refinement_series",
    "partial_contextual_comparison", "QuotientEdge", "refinement_series",
    "contextual_quotient", "quotient_map",
    "quotient_transition_table", "behavioral_distance",
    "AttentionError", "AttentionCandidate", "AttentionScore", "AttentionPlan",
    "unresolved_pair_count", "rank_attention_probes", "greedy_attention_plan",
    "exhaustive_attention_plan", "AttentionRouteStep", "AttentionSearchRecord",
    "JointAttentionPlan", "beam_attention_plan",
    "InquiryError", "BlockedTransition", "DistinguishingWitness", "PairInquiry",
    "OpenWorldBoundary", "PerceptionInquiryReport", "inquire_unresolved_pairs",
    "EncounterError", "EncounterProvenance", "Encounter", "EncounterLedger",
    "AssociationError", "AssociationHypothesis", "AssociationAssessment", "AssociationLedger",
    "ChannelError", "ChannelContract", "ChannelMessage", "ChannelAdapter",
    "ChannelExchangeLedger", "PredictiveGroundAdapter",
    "EvidenceError", "ObservedOutcome", "TransitionEvidencePolicy", "TransitionEvidence",
    "TransitionEvidenceDecision", "TransitionEvidenceFinalization", "TransitionEvidenceLedger",
    "TransportFrameReceipt", "GroundReconstructionCertificate", "GroundReconstructionVerifier",
    "SIGNAL8_EXECUTION_CONTRACT", "LegacySignal8ExecutionAdapter",
    "Signal8ExecutionCapture", "Signal8TraceError", "runtime_configuration",
    "runtime_state_id", "runtime_state_id_from_configuration",
    "ExecutionTraceError", "ExecutionTraceFrame", "Signal8ExecutionTrace",
    "Signal8ExecutionAdapter", "ExecutionReplayReport",
    "ExecutionTransitionObservation", "ExecutionTransitionProjection",
    "project_execution_transitions", "verify_execution_replay",
    "ReferenceExecutionError", "ReferenceExecutionReport", "verify_execution_reference",
    "OrbitError", "OrbitTimeCoordinate", "EventToken", "FrameDeliveryRecord",
    "TraceDeliverySummary", "ExecutionOrbitIngestion", "ExecutionOrbitAdapter",
    "OrbitPolicy", "OrbitPathStep", "OrbitNavigationResult", "OrbitIndex",
    "OrbitNavigator",
    "AffineFastForwardError", "ModularAffineMap",
    "AffineFastForwardResult", "AffineOrbitCertificate",
    "SparsePartialError", "SparsePartialComparison",
    "sparse_partial_refinement_series", "sparse_partial_contextual_comparison",
    "PartialAttentionError", "ProbeScenario", "TransitionProbe",
    "ProbeScenarioScore", "PartialProbeScore", "score_partial_probe", "rank_partial_probes",
    "counterfactual_probe_ground", "PartialProbePolicyError",
    "PartialProbePolicyBranch", "PartialProbePolicyNode", "PartialProbePolicyPlan",
    "plan_partial_probe_policy",
    "ExactValueError", "RationalValue", "ExactPolynomial",
    "ExactObservable", "ExactObservableFrame", "rational_sum", "rational_mean",
    "rational_variance", "rational_weighted_sum",
    "ProofGroundError", "ProofEnvironment", "ProofGround", "ProofGroundAdapter",
    "ProofHyperTransition", "ProofObligation", "VerifiedKernelReceipt",
    "NEURAL_TOPOLOGY_ADAPTER_ID", "NEURAL_TOPOLOGY_ADAPTER_VERSION",
    "NeuralTopologyProofError", "NeuralTopologyProofPackage", "build_neural_topology_proof_ground",
    "LinearAlgebraError", "PrimeField", "FiniteDimensionalSpace", "LinearMap",
    "LinearSubspace", "InvariantSubspaceCertificate", "QuotientConstruction",
    "certify_invariant_subspace", "verify_invariant_subspace_certificate",
    "construct_quotient_operator", "verify_quotient_operator",
    "observability_matrix", "unobservable_subspace",
    "BasisDiscoveryError", "BasisChangeCertificate", "JointEigenspace",
    "JointEigenspaceDiscovery", "certify_common_block_diagonalization",
    "verify_common_block_diagonalization", "discover_joint_eigenspace_blocks",
    "verify_joint_eigenspace_discovery",
    "InvariantModuleError", "CommonInvariantModuleDecomposition",
    "discover_common_invariant_decomposition",
    "verify_common_invariant_module_decomposition",
    "ReductionError", "Edge", "FiniteGround", "ReductionCertificate",
    "discover_reduction", "verify_reduction",
    "SymbolicReductionError", "AffineAction", "AffineGround",
    "AdmittedSymbolicGround", "discover_symbolic_reduction",
    "admit_symbolic_reduction",
    "GuardedAction", "GuardedGround", "QuotientGuardedAction",
    "AdmittedGuardedGround", "MigrationPlan", "discover_guarded_reduction",
    "admit_guarded_reduction", "run_guarded", "verify_guarded_receipt",
    "plan_migration", "apply_migration", "observe_migration_probes",
    "FiniteObserverStage", "RelationalObservationAdapterError", "ground_from_observers",
]
