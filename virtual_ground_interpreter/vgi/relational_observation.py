"""Compile finite symbolic observers into state-preserving VGI actions.

Each observer becomes an executable action that leaves the Ground state
unchanged and emits a bounded base-8 symbol code. Sequential observation
actions accumulate an output trace, so later observers do not operate on a
state destructively collapsed by earlier observers.
"""
from __future__ import annotations

from dataclasses import dataclass
from hashlib import sha256
import json
import re
from typing import TypeAlias

from .transitions import (
    GroundTransitionSystem,
    TransitionObservation,
    TransitionOutcome,
    TransitionSystemError,
)

ObserverSymbol: TypeAlias = str | int | bool | None
_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:/-]{0,127}\Z")
_MAX_STATES = 256
_MAX_OBSERVERS = 64


class RelationalObservationAdapterError(ValueError):
    """A symbolic observer family cannot be faithfully encoded as VGI actions."""


def _canonical(value: object) -> bytes:
    try:
        return json.dumps(
            value, sort_keys=True, separators=(",", ":"),
            ensure_ascii=False, allow_nan=False,
        ).encode("utf-8")
    except (TypeError, ValueError, UnicodeError) as exc:
        raise RelationalObservationAdapterError(
            "observer symbol is not canonically representable"
        ) from exc


@dataclass(frozen=True, slots=True)
class FiniteObserverStage:
    """A symbolic observer assigning one finite label to each Ground state."""
    observer_id: str
    labels: tuple[ObserverSymbol, ...]

    def __post_init__(self) -> None:
        if type(self.observer_id) is not str or _ID.fullmatch(self.observer_id) is None:
            raise RelationalObservationAdapterError("observer_id must be a bounded identifier")
        if type(self.labels) is not tuple or not 2 <= len(self.labels) <= _MAX_STATES:
            raise RelationalObservationAdapterError("labels must cover a Ground of size 2..256")
        for label in self.labels:
            if label is not None and type(label) not in (str, int, bool):
                raise RelationalObservationAdapterError(
                    "labels must be strings, integers, booleans, or None"
                )
            _canonical(label)

    @property
    def ground_size(self) -> int:
        return len(self.labels)

    @property
    def digest(self) -> str:
        return sha256(_canonical({
            "schema": "mailcpu.finite-observation.v1",
            "observer_id": self.observer_id,
            "labels": list(self.labels),
        })).hexdigest()

    def to_manifest(self) -> dict[str, object]:
        """Return the shared observer contract used by E-CPU and VGI."""
        return {
            "schema": "mailcpu.finite-observation.v1",
            "observer_id": self.observer_id,
            "labels": list(self.labels),
            "digest": self.digest,
        }

    @classmethod
    def from_manifest(cls, manifest: object) -> "FiniteObserverStage":
        """Load only an exact shared-schema manifest with a valid digest."""
        required = {"schema", "observer_id", "labels", "digest"}
        if type(manifest) is not dict or set(manifest) != required:
            raise RelationalObservationAdapterError("observer manifest has an invalid field set")
        if manifest["schema"] != "mailcpu.finite-observation.v1":
            raise RelationalObservationAdapterError("unsupported observer manifest schema")
        if type(manifest["labels"]) is not list or type(manifest["digest"]) is not str:
            raise RelationalObservationAdapterError("observer manifest has invalid label or digest fields")
        observer = cls(manifest["observer_id"], tuple(manifest["labels"]))
        if manifest["digest"] != observer.digest:
            raise RelationalObservationAdapterError("observer manifest digest mismatch")
        return observer


def ground_from_observers(
    observers: tuple[FiniteObserverStage, ...],
    *,
    initial_state: int = 0,
    state_prefix: str = "q",
    evidence_prefix: str = "relational-observation",
) -> GroundTransitionSystem:
    """Build one state-preserving VGI action per observer.

    Every action emits a fixed-width base-8 encoding of that observer's symbol
    while returning to the same Ground state. Running multiple actions
    therefore accumulates a joint observation trace without collapsing or
    mutating the state between observers. None is encoded as an explicit
    symbol, not treated as an unknown transition.
    """
    if type(observers) is not tuple or not 2 <= len(observers) <= _MAX_OBSERVERS:
        raise RelationalObservationAdapterError("observers must be a tuple of 2..64 stages")
    if any(not isinstance(item, FiniteObserverStage) for item in observers):
        raise RelationalObservationAdapterError("all stages must be FiniteObserverStage values")
    ids = tuple(item.observer_id for item in observers)
    if len(set(ids)) != len(ids):
        raise RelationalObservationAdapterError("observer identifiers must be unique")
    sizes = {item.ground_size for item in observers}
    if len(sizes) != 1:
        raise RelationalObservationAdapterError("observers do not share one Ground")
    n = observers[0].ground_size
    if type(initial_state) is not int or not 0 <= initial_state < n:
        raise RelationalObservationAdapterError("initial_state lies outside Ground")
    if type(state_prefix) is not str or not state_prefix or len(state_prefix) > 32:
        raise RelationalObservationAdapterError("state_prefix must be a short nonempty string")
    if type(evidence_prefix) is not str or not evidence_prefix or len(evidence_prefix) > 96:
        raise RelationalObservationAdapterError("evidence_prefix must be a short nonempty string")

    encoded_stages = []
    max_width = 1
    for observer in observers:
        action = f"observe/{observer.observer_id}"
        symbols = sorted({_canonical(label) for label in observer.labels})
        width, capacity = 1, 8
        while capacity < len(symbols):
            width += 1
            capacity *= 8
        max_width = max(max_width, width)
        codebook = {}
        for index, symbol in enumerate(symbols):
            digits = [0] * width
            value = index
            for position in range(width - 1, -1, -1):
                digits[position] = value % 8
                value //= 8
            codebook[symbol] = tuple(digits)
        encoded_stages.append((observer, action, codebook))

    states = tuple(f"{state_prefix}{index}" for index in range(n))
    actions = tuple(f"observe/{item.observer_id}" for item in observers)
    channels = tuple(f"symbol:{index}" for index in range(max_width))
    observations = []
    codebook_metadata = []
    for observer, action, codebook in encoded_stages:
        padded = {
            symbol: digits + (0,) * (max_width - len(digits))
            for symbol, digits in codebook.items()
        }
        for index, symbol in enumerate(observer.labels):
            output = padded[_canonical(symbol)]
            observations.append(TransitionObservation(
                source=states[index],
                action=action,
                outcomes=(TransitionOutcome(target=states[index], output=output),),
                support_count=1,
                evidence=(f"{evidence_prefix}:{observer.observer_id}:{observer.digest}",),
            ))
        codebook_metadata.append({
            "observer_id": observer.observer_id,
            "action": action,
            "digest": observer.digest,
            "symbols": [
                {"symbol": json.loads(key.decode("utf-8")), "output": list(padded[key])}
                for key in sorted(padded)
            ],
        })

    try:
        return GroundTransitionSystem(
            states=states,
            actions=actions,
            initial_state=states[initial_state],
            channels=channels,
            observations=tuple(observations),
            metadata={
                "schema": "vgi.relational-observation-ground.v1",
                "observation_only": True,
                "state_preserving": True,
                "physical_realization_claim": False,
                "observer_codebooks": codebook_metadata,
            },
        )
    except TransitionSystemError as exc:
        raise RelationalObservationAdapterError(
            "observer family violates VGI Ground invariants"
        ) from exc
