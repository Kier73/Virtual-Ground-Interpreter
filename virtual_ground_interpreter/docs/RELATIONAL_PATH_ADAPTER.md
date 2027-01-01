# Finite relational path adapter

The adapter connects finite path-stage descriptions to VGI's existing
GroundTransitionSystem contract.

## Representation

A FinitePathStage has a unique action name and one transition entry per
Ground state:

- an integer target denotes a known deterministic transition;
- None denotes an unknown transition;
- a tuple of two or more target indices denotes an ambiguous transition.

The adapter creates one VGI action per path stage. Running a sequence of
actions composes the stage relations in order. No unknown edge is invented,
and ambiguous edges remain non-executable under the existing VGI semantics.

## Example

    from vgi import FinitePathStage, ground_from_relational_path

    rotate = FinitePathStage(
        "rotate", tuple(((x << 1) & 7) | (x >> 2) for x in range(8))
    )
    flip = FinitePathStage("flip", tuple(x ^ 1 for x in range(8)))
    ground = ground_from_relational_path((rotate, flip))
    result = ground.run(("rotate", "flip"))

The Ground retains adapter metadata, stage identifiers, and evidence
references. It explicitly records that the adapter has not established
physical realization.

## Scope

This is a representation bridge, not a proof that the stages were observed
from a real communication path. Evidence references are provenance labels
supplied by the caller; they do not authenticate the source. The adapter
preserves the VGI distinction between known, unknown, and ambiguous edges.
