"""Bridge finite relational path stages into VGI's partial transition Ground.

The adapter preserves missing and ambiguous transitions. It does not infer
unknown edges, admit external authority, or claim physical path realization.
"""
from __future__ import annotations

from dataclasses import dataclass
import re
from typing import TypeAlias

from .transitions import (
    GroundTransitionSystem,
    TransitionObservation,
    TransitionOutcome,
    TransitionSystemError,
)

TransitionEntry: TypeAlias = int | tuple[int, ...] | None
_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:/-]{0,127}\Z")
_MAX_STATES = 256


class RelationalPathAdapterError(ValueError):
    """A finite path cannot be represented faithfully as a VGI Ground."""


@dataclass(frozen=True, slots=True)
class FinitePathStage:
    """One stage over a finite state set.

    Each entry is a target-state index, None for unknown, or a tuple of two
    or more possible target indices for an ambiguous transition.
    """
    stage_id: str
    transitions: tuple[TransitionEntry, ...]

    def __post_init__(self) -> None:
        if type(self.stage_id) is not str or _ID.fullmatch(self.stage_id) is None:
            raise RelationalPathAdapterError("stage_id must be a bounded identifier")
        if type(self.transitions) is not tuple or not 2 <= len(self.transitions) <= _MAX_STATES:
            raise RelationalPathAdapterError("transitions must cover a Ground of size 2..256")
        size = len(self.transitions)
        for entry in self.transitions:
            if entry is None:
                continue
            if type(entry) is int:
                if not 0 <= entry < size:
                    raise RelationalPathAdapterError("transition target outside Ground")
                continue
            if type(entry) is tuple:
                if len(entry) < 2 or len(set(entry)) != len(entry):
                    raise RelationalPathAdapterError("ambiguous outcomes need distinct alternatives")
                if any(type(target) is not int or not 0 <= target < size for target in entry):
                    raise RelationalPathAdapterError("ambiguous target outside Ground")
                continue
            raise RelationalPathAdapterError("transition must be target, unknown, or alternatives")

    @property
    def size(self) -> int:
        return len(self.transitions)


def ground_from_relational_path(
    stages: tuple[FinitePathStage, ...],
    *,
    initial_state: int = 0,
    evidence_prefix: str = "relational-path",
) -> GroundTransitionSystem:
    """Build a VGI Ground with one action per path stage.

    Calling GroundTransitionSystem.run((stage_a, stage_b)) composes those
    stage relations in order. Unknown entries are omitted; ambiguous entries
    retain all alternatives. Only known singleton edges are executable.
    """
    if type(stages) is not tuple or not stages:
        raise RelationalPathAdapterError("stages must be a nonempty tuple")
    if any(not isinstance(stage, FinitePathStage) for stage in stages):
        raise RelationalPathAdapterError("all stages must be FinitePathStage values")
    size = stages[0].size
    if any(stage.size != size for stage in stages):
        raise RelationalPathAdapterError("all path stages must share one Ground")
    if len({stage.stage_id for stage in stages}) != len(stages):
        raise RelationalPathAdapterError("stage identifiers must be unique")
    if type(initial_state) is not int or not 0 <= initial_state < size:
        raise RelationalPathAdapterError("initial state lies outside Ground")
    if type(evidence_prefix) is not str or not evidence_prefix:
        raise RelationalPathAdapterError("evidence_prefix must be nonempty")

    states = tuple(f"q{index}" for index in range(size))
    actions = tuple(stage.stage_id for stage in stages)
    observations = []
    for stage in stages:
        for source, entry in enumerate(stage.transitions):
            if entry is None:
                continue
            targets = (entry,) if type(entry) is int else entry
            outcomes = tuple(TransitionOutcome(states[target], ()) for target in targets)
            observations.append(TransitionObservation(
                source=states[source],
                action=stage.stage_id,
                outcomes=outcomes,
                support_count=len(outcomes),
                evidence=(f"{evidence_prefix}:{stage.stage_id}:{source}",),
            ))
    return GroundTransitionSystem(
        states=states,
        actions=actions,
        initial_state=states[initial_state],
        channels=(),
        observations=tuple(observations),
        metadata={
            "adapter": "vgi.relational-path.v1",
            "claim_scope": "finite_observer_relative_transition_model",
            "stage_ids": list(actions),
            "ground_size": size,
            "unknown_and_ambiguous_preserved": True,
            "physical_realization_claim": False,
            "evidence_prefix": evidence_prefix,
        },
    )
