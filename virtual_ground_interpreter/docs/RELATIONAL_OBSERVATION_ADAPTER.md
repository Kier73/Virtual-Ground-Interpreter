# State-preserving relational observer adapter

The adapter turns a finite family of symbolic observers into executable VGI
actions without mutating the underlying Ground state.

## Model

Each observer supplies one symbolic label for each state. Its action is named
observe/<observer-id>. The action returns to the same state and emits a
fixed-width base-8 encoding of the observer's symbol through Signal8 output
channels.

Executing a sequence of observer actions therefore accumulates an output
trace while preserving the original state between observations. This avoids
the destructive quotienting error in which the first observer collapses
states before later observers can inspect them.

The encoding is deterministic and accompanied by a per-observer codebook,
source digest, and evidence reference in Ground metadata. None is an explicit
symbol, not an unknown transition.

## Example

    from vgi import FiniteObserverStage, ground_from_observers

    observer_a = FiniteObserverStage("a", ("0", "0", "1", "1"))
    observer_b = FiniteObserverStage("b", ("0", "1", "0", "1"))
    ground = ground_from_observers((observer_a, observer_b))
    run = ground.run(("observe/a", "observe/b"))

Each observer alone has two equivalence classes. Their combined output trace
distinguishes all four states, and each action leaves the state unchanged.

The Ground can be compiled to the existing Signal8 IR; the test suite compares
compiled execution with direct interpretation.

## Scope

This is a finite symbolic execution bridge. It does not establish that an
external communication path physically emitted the labels. Evidence strings
are provenance references, not authentication. The adapter explicitly marks
physical realization as unclaimed.


## E-CPU interchange contract

FiniteObserverStage accepts and emits the same strict JSON manifest as
E-CPU's FiniteObservation: mailcpu.finite-observation.v1. The schema binds
the observer identifier, ordered label vector, and canonical SHA-256 digest.
The VGI tests pin the same known-answer digest as the E-CPU tests and reject
tampered labels. This provides a concrete cross-repository handoff format.
